"""Fit a pretrained OpenPI π0.5 on the table-pickup clip manifest and select on held-out actions."""

import argparse
import dataclasses
from datetime import datetime, timezone
from functools import partial
import hashlib
import importlib.util
import json
import platform
import subprocess
from pathlib import Path
import time
from types import SimpleNamespace

import flax.nnx as nnx
import h5py
import jax
import numpy as np
from openpi import transforms
from openpi.models.model import Observation
from openpi.shared import nnx_utils, normalize
from openpi.training import checkpoints, optimizer, sharding

from participant.pi05 import config as pi05
from participant.pi05.local_tokenizer import install
from participant.pi05.preprocessing import pack_actions, SLOTS

HORIZON = 10
EXECUTE = 2
PROMPT = "Approach the shirt on the table, grasp its edge and lift it."


class Clips:
    def __init__(self, manifest, split, prompt=PROMPT):
        self.prompt = prompt
        self.files = []
        self.indices = []
        self.evaluation_rows = []
        self.actions = []
        self.states = []
        self.names = []
        for record in json.loads(manifest.read_text())["episodes"]:
            if record["split"] != split:
                continue
            path = (manifest.parent / record["path"]).resolve()
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != record["sha256"]:
                    raise ValueError(f"Selected clip hash changed {path}")
            if record["instruction"] != self.prompt:
                raise ValueError("The runtime task prompt differs from the training objective")
            source = h5py.File(path, "r")
            states = source["state32"][:]
            actions = source["actions"][:]
            n = len(actions)
            if (
                n != record["transitions"]
                or not np.array_equal(
                    source["step"][:], np.arange(record["source_start"], record["source_stop"])
                )
                or n < 1
                or actions.shape != (n, 18)
                or states.shape != (n, 32)
                or source["rgb"].shape != (n, 5, 224, 224, 3)
                or not np.isfinite(states).all()
                or not np.isfinite(actions).all()
                or np.abs(actions).max() > 1
            ):
                raise ValueError(f"Invalid clip {path}")
            self.names.append(record["id"])
            clip_index = len(self.files)
            self.indices.extend((clip_index, row) for row in range(n))
            self.evaluation_rows.extend((clip_index, row) for row in range(0, n, EXECUTE))
            self.files.append(source)
            self.actions.append(actions)
            self.states.append(states)
        if not self.indices:
            raise ValueError(f"No clips for {split}")

    def input(self, clip, row):
        rgb = self.files[clip]["rgb"][row, :3]
        sample = dict(
            state=self.states[clip][row],
            image=dict(zip(SLOTS, rgb)),
            image_mask={key: np.True_ for key in SLOTS},
            prompt=self.prompt,
        )
        stop = len(self.actions[clip])
        offsets = np.minimum(row + np.arange(HORIZON), stop - 1)
        sample["actions"] = pack_actions(self.actions[clip][offsets])
        return sample

    def batch(self, rows, transform):
        samples = [transform(self.input(*index)) for index in rows]
        batch = jax.tree.map(lambda *x: np.stack(x), *samples)
        return Observation.from_dict(batch), batch["actions"]


def normalizers(data):
    state = np.concatenate(data.states)
    acts = np.concatenate(data.actions)
    # An absent 1%/99% quantile is common for sparse gripper commands. Use
    # symmetric action ranges fitted on the training split and known gripper bounds.
    scale = np.maximum(np.max(np.abs(acts), axis=0), 0.02)
    scale[8::9] = 1.0
    scale = np.pad(scale, (0, 14), constant_values=1)
    low, high = np.quantile(state, [0.01, 0.99], axis=0)
    center = (low + high) / 2
    spread = np.maximum((high - low) / 2, 0.01)
    return dict(
        state=normalize.NormStats(
            mean=state.mean(0), std=state.std(0), q01=center - spread, q99=center + spread
        ),
        actions=normalize.NormStats(mean=np.zeros(32), std=scale, q01=-scale, q99=scale),
    )


def physical_commands(values):
    values = np.clip(values, -1.0, 1.0).copy()
    grip = values[..., 8::9]
    grip[:] = np.where(np.abs(grip) > 0.5, np.sign(grip), 0.0)
    return values


def inference_noise(count):
    """Generate the same per-episode sampling noise as OpenpiPolicy after reset()."""

    def draw(key, _):
        next_key, sample_key = jax.random.split(key)
        return next_key, jax.random.normal(sample_key, (1, HORIZON, 32))[0]

    _, samples = jax.lax.scan(draw, jax.random.key(0), None, length=count)
    return np.asarray(samples)


def evaluate(state, sampler, data, transform, stats, weights, batch_size):
    predictions, targets, examples = [], [], []
    # Fix policy random draws and row order across all checkpoint comparisons.
    noise = [inference_noise((len(actions) + EXECUTE - 1) // EXECUTE) for actions in data.actions]
    for start in range(0, len(data.evaluation_rows), batch_size):
        rows = data.evaluation_rows[start : start + batch_size]
        padded = rows + [rows[-1]] * (batch_size - len(rows))
        obs, _ = data.batch(padded, transform)
        fixed_noise = np.stack([noise[clip][row // EXECUTE] for clip, row in padded])
        sampled = np.asarray(sampler(state.params, obs, fixed_noise))
        if not np.isfinite(sampled).all():
            raise ValueError("nonfinite denoised action")
        values = (sampled + 1.0) / 2.0 * (stats.q99 - stats.q01 + 1e-6) + stats.q01
        for (clip, row), a in zip(rows, values):
            target = data.actions[clip][row : row + EXECUTE]
            pred = physical_commands(a[: len(target), :18])
            predictions.append(pred)
            targets.append(physical_commands(target))
            if row in (
                0,
                (len(data.actions[clip]) // 3) // EXECUTE * EXECUTE,
                (2 * len(data.actions[clip]) // 3) // EXECUTE * EXECUTE,
                (len(data.actions[clip]) - 1) // EXECUTE * EXECUTE,
            ):
                examples.append(
                    dict(
                        clip=data.names[clip],
                        row=row,
                        target=target[0].tolist(),
                        prediction=pred[0].tolist(),
                    )
                )
    pred, target = np.concatenate(predictions), np.concatenate(targets)
    if not np.isfinite(pred).all():
        raise ValueError("nonfinite held-out actions")
    importance = np.where(target != 0, weights[None, :], 1.0)
    err = pred - target
    moving = target.reshape(-1, 2, 9)[:, :, :8] != 0
    motion_error = np.abs(err.reshape(-1, 2, 9)[:, :, :8])
    active = target[:, 8::9] != 0
    return (
        dict(
            transitions=len(target),
            weighted_mse=float(np.average(err**2, weights=importance)),
            zero_weighted_mse=float(np.average(target**2, weights=importance)),
            mae=float(np.abs(err).mean()),
            zero_mae=float(np.abs(target).mean()),
            active_motion_mae=float(motion_error[moving].mean()) if moving.any() else None,
            gripper_events=int(active.sum()),
            gripper_event_recall=float((pred[:, 8::9][active] == target[:, 8::9][active]).mean())
            if active.any()
            else None,
            false_gripper_commands=int(((pred[:, 8::9] != 0) & ~active).sum()),
            examples=examples,
        ),
        pred,
        target,
    )


def train(args):
    launched = datetime.now(timezone.utc)
    install(args.base / "tokenizer.model")
    from participant.table_pickup_pilot.cnn import read_clips

    from participant.initial_experiment.training_plan import initial_schedule, SCHEMA, PROMPT as DRESSING_PROMPT

    _, manifest_digest = read_clips(args.manifest.parent)
    if args.manifest.name != "manifest.json":
        raise ValueError("Expected manifest.json in the cache directory")
    manifest = json.loads(args.manifest.read_bytes())
    initial = manifest["schema"] == SCHEMA
    prompt = DRESSING_PROMPT if initial else PROMPT
    args.out.mkdir(parents=True, exist_ok=False)
    train_data, val_data = (Clips(args.manifest, split, prompt) for split in ("train", "val"))
    if not initial and len(train_data.indices) % args.batch:
        raise ValueError("Use a batch size that divides the training set for one complete pass")
    if initial:
        order, validations = initial_schedule(manifest, len(train_data.indices), args.batch)
    else:
        order = np.random.default_rng(42).permutation(len(train_data.indices))
    steps = len(order) // args.batch
    if not initial:
        validations = {0, min(160, steps), steps // 2, steps}
    stats = normalizers(train_data)
    transform = transforms.compose(
        [transforms.Normalize(stats, use_quantiles=True), *pi05.model_transforms().inputs]
    )
    spec = importlib.util.spec_from_file_location("openpi_trainer", args.openpi / "scripts/train.py")
    upstream = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(upstream)
    # Train the actual low-rank Gemma and action expert parameters plus the two
    # small action projections; keep the vision encoder and base weights frozen.
    cfg = pi05.train_config((args.base / "params").resolve(), args.out.resolve(), steps, args.batch)
    cfg = dataclasses.replace(
        cfg,
        seed=42,
        freeze_filter=nnx.Not(nnx_utils.PathRegex(".*lora.*|action_(in|out)_proj/.*")),
        lr_schedule=optimizer.CosineDecaySchedule(
            warmup_steps=64, peak_lr=2e-4, decay_steps=steps, decay_lr=2e-5
        ),
    )
    mesh = sharding.make_mesh(1)
    replicated = jax.sharding.NamedSharding(mesh, jax.sharding.PartitionSpec())
    batched = jax.sharding.NamedSharding(mesh, jax.sharding.PartitionSpec(sharding.DATA_AXIS))
    state, state_sharding = upstream.init_train_state(cfg, jax.random.key(42), mesh, resume=False)
    jax.block_until_ready(state)
    step_fn = jax.jit(
        partial(upstream.train_step, cfg),
        donate_argnums=(1,),
        in_shardings=(replicated, state_sharding, batched),
        out_shardings=(state_sharding, replicated),
    )
    graph = state.model_def

    @jax.jit
    def sample(params, obs, noise):
        inference_params = jax.tree.map(
            lambda x: x.astype("bfloat16") if x.dtype == np.float32 else x, params
        )
        model = nnx.merge(graph, inference_params)
        model.eval()
        return model.sample_actions(jax.random.key(0), obs, num_steps=10, noise=noise)

    manager, _ = checkpoints.initialize_checkpoint_dir(
        cfg.checkpoint_dir, keep_period=None, overwrite=False, resume=False
    )
    asset_config = SimpleNamespace(asset_id="phyrc", norm_stats=stats)
    loader = SimpleNamespace(data_config=lambda: asset_config)
    selection_actions = train_data.actions
    if initial:
        base_ids = {r["id"] for r in manifest["episodes"] if r["origin"] == "selected-existing"}
        selection_actions = [a for name, a in zip(train_data.names, train_data.actions) if name in base_ids]
    all_actions = physical_commands(np.concatenate(selection_actions))
    rate = np.maximum((all_actions != 0).mean(0), 1 / len(all_actions))
    odds = (1 - rate) / rate
    weights = np.clip(np.sqrt(odds), 1, 8)
    weights[8::9] = np.clip(odds[8::9], 1, 64)
    exposed = np.zeros(len(train_data.indices), dtype=bool)
    seen = np.zeros(len(train_data.files), dtype=int)
    final_step = steps
    result = dict(
        seed=42,
        prompt=prompt,
        steps=steps,
        batch_size=args.batch,
        horizon=HORIZON,
        execute_steps=EXECUTE,
        train_rows=len(train_data.indices),
        val_rows=len(val_data.indices),
        train_clips=train_data.names,
        val_clips=val_data.names,
        manifest_sha256=manifest_digest,
        trainer_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        base_inventory_sha256=hashlib.sha256((args.base / "source-objects.json").read_bytes()).hexdigest(),
        openpi_commit=subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=args.openpi, text=True
        ).strip(),
        trainable_params=sum(x.size for x in jax.tree.leaves(state.params.filter(cfg.trainable_filter))),
        total_params=sum(x.size for x in jax.tree.leaves(state.params)),
        history=[],
        validations=[],
        selection="lowest held-out decoded weighted MSE among trained checkpoints",
        training_started_utc=launched.isoformat(),
        device=str(jax.devices()[0]),
        jax_version=jax.__version__,
        python=platform.python_version(),
        lr_schedule=dict(warmup_steps=64, peak_lr=2e-4, decay_steps=steps, decay_lr=2e-5),
        validation_noise_seed=0,
        requested_row_exposures=len(order),
        training_sampling=("4 seeded blocks of 6400 distinct starts" if initial else "one seeded permutation without replacement"),
    )

    def write():
        tmp = args.out / "metrics.tmp"
        tmp.write_text(json.dumps(result, allow_nan=False, indent=2) + "\n")
        tmp.replace(args.out / "metrics.json")

    best = np.inf
    started = time.monotonic()
    for step in range(steps + 1):
        if step:
            choices = order[(step - 1) * args.batch : step * args.batch]
            rows = [train_data.indices[i] for i in choices]
            seen += np.bincount([clip for clip, _ in rows], minlength=len(seen))
            t0 = time.monotonic()
            batch = jax.device_put(train_data.batch(rows, transform), batched)
            with sharding.set_mesh(mesh):
                state, info = step_fn(jax.random.key(43), state, batch)
            entry = dict(step=step, **{k: float(v) for k, v in jax.device_get(info).items()})
            if not np.isfinite(entry["loss"]):
                raise ValueError("nonfinite train loss")
            entry["seconds"] = time.monotonic() - t0
            result["history"].append(entry)
            if not initial and step == min(160, steps):
                timings = [e["seconds"] for e in result["history"][10:]]
                if timings and (typical := float(np.mean(timings))) * steps > 3 * 3600:
                    final_step = min(steps, max(step, int(2 * 3600 / typical)))
                    validations = {0, step, max(step, final_step // 2), final_step}
                    result["runtime_cap"] = dict(
                        estimated_update_seconds=typical,
                        planned_updates=steps,
                        limited_to=final_step,
                        schedule="retained original cosine schedule",
                    )
            exposed[choices] = True
            result["unique_train_rows_seen"] = int(exposed.sum())
            result["row_exposures"] = int(seen.sum())
            result["seen_rows_per_source"] = dict(zip(train_data.names, seen.tolist()))
            if step % 10 == 0:
                print(entry, flush=True)
                write()
        if step in validations:
            t0 = time.monotonic()
            val, pred, target = evaluate(
                state, sample, val_data, transform, stats["actions"], weights, args.batch
            )
            result["validations"].append(dict(step=step, seconds=time.monotonic() - t0, **val))
            if step and val["weighted_mse"] < best:
                best = val["weighted_mse"]
                np.savez_compressed(
                    args.out / "best-heldout.npz",
                    predicted=pred.astype(np.float32),
                    target=target.astype(np.float32),
                    clip_id=np.concatenate(
                        [
                            np.repeat(name, len(actions))
                            for name, actions in zip(val_data.names, val_data.actions)
                        ]
                    ),
                    source_step=np.concatenate([f["step"][:] for f in val_data.files]),
                )
                checkpoints.save_state(manager, state, loader, step)
                manager.wait_until_finished()
                result.update(best_step=step, checkpoint=str((cfg.checkpoint_dir / str(step)).resolve()))
            result["elapsed_s"] = time.monotonic() - started
            result["latest_validation_utc"] = datetime.now(timezone.utc).isoformat()
            print("Validation", step, {k: v for k, v in val.items() if k != "examples"}, flush=True)
            write()
        if step == final_step:
            break
    result["completed_updates"] = final_step
    result["training_finished_utc"] = datetime.now(timezone.utc).isoformat()
    write()
    manager.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("manifest", "out", "openpi", "base"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--batch", type=int, default=2)
    train(p.parse_args())
