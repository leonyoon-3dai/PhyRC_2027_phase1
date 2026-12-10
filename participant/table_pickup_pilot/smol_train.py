"""Train the released SmolVLA expert on one permutation of the verified table-pickup rows."""

import argparse
import hashlib
import json
import math
import time
from datetime import UTC, datetime
from pathlib import Path

import h5py
import numpy as np
import torch
from safetensors.torch import save_model

from participant.first_submission.train import action_metrics, activity_weights
from participant.table_pickup_pilot.cnn import read_clips
from participant.table_pickup_pilot.smol_model import (
    BASE_SHA256,
    DATA_SHA256,
    EXECUTE,
    HORIZON,
    LEROBOT_REVISION,
    MODEL_REVISION,
    PROCESSOR_REVISION,
    PROMPT,
    TaskInputs,
    load_network,
    noise,
    physical,
)


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def utc():
    return datetime.now(UTC).isoformat()


def write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    tmp.replace(path)


class Split:
    def __init__(self, manifest, split, prompt=PROMPT):
        records = [
            r
            for r in json.loads(manifest.read_bytes())["episodes"]
            if r["split"] == split
        ]
        n = sum(r["transitions"] for r in records)
        self.rgb = np.empty((n, 3, 224, 224, 3), np.uint8)
        self.states = np.empty((n, 32), np.float32)
        self.actions = np.empty((n, 18), np.float32)
        self.source_steps = np.empty(n, np.int64)
        self.clips = []
        self.names = []
        self.ends = np.empty(n, np.int64)
        start = 0
        for row in records:
            path = manifest.parent / row["path"]
            if row["instruction"] != prompt or digest(path) != row["sha256"]:
                raise ValueError(f"Prompt or hash mismatch for {path}")
            end = start + row["transitions"]
            with h5py.File(path) as f:
                source_steps = f["step"][:]
                if not np.array_equal(
                    source_steps, np.arange(row["source_start"], row["source_stop"])
                ):
                    raise ValueError(f"Discontinuous source rows: {path}")
                if (
                    f["rgb"].shape != (end - start, 5, 224, 224, 3)
                    or f["rgb"].dtype != np.uint8
                ):
                    raise ValueError(f"Invalid images: {path}")
                for pos in range(start, end, 32):
                    last = min(pos + 32, end)
                    self.rgb[pos:last] = f["rgb"][pos - start : last - start, :3]
                self.states[start:end] = f["state32"][:]
                self.actions[start:end] = f["actions"][:]
                self.source_steps[start:end] = source_steps
            self.names.append(row["id"])
            self.clips.append((start, end))
            self.ends[start:end] = end
            start = end
        if (
            not np.isfinite(self.states).all()
            or not np.isfinite(self.actions).all()
            or np.abs(self.actions).max() > 1
        ):
            raise ValueError("Invalid state or action")
        self.decisions = np.concatenate(
            [np.arange(s, e, EXECUTE) for s, e in self.clips]
        )
        self.clip_ids = np.concatenate(
            [np.repeat(k, e - s) for k, (s, e) in zip(self.names, self.clips)]
        )

    def batch(self, rows, transform, targets):
        if not targets:
            return transform.batch(self.rgb[rows], self.states[rows])
        end = self.ends[rows, None]
        ids = rows[:, None] + np.arange(HORIZON)
        return transform.batch(
            self.rgb[rows],
            self.states[rows],
            self.actions[np.minimum(ids, end - 1)],
            ids < end,
        )


def normalizer(data):
    low, high = np.quantile(data.states, [0.01, 0.99], axis=0)
    scale = np.maximum(np.abs(data.actions).max(0), 0.02)
    scale[8::9] = 1
    return {
        "state_center": ((low + high) / 2).astype("f4").tolist(),
        "state_spread": np.maximum((high - low) / 2, 0.01).astype("f4").tolist(),
        "action_scale": scale.tolist(),
    }


def evaluate(model, val, transform, eps, weights, batch_size):
    predictions = np.empty_like(val.actions)
    model.eval()
    for i in range(0, len(val.decisions), batch_size):
        rows = val.decisions[i : i + batch_size]
        chunk = transform.predict(
            model, val.batch(rows, transform, False), eps[i : i + len(rows)]
        )
        for row, a in zip(rows, chunk):
            count = min(EXECUTE, val.ends[row] - row)
            predictions[row : row + count] = a[:count]
    if not np.isfinite(predictions).all():
        raise ValueError("Nonfinite heldout prediction")
    target = physical(val.actions)
    return (
        action_metrics(
            torch.from_numpy(predictions), torch.from_numpy(target), weights
        ),
        predictions,
        target,
    )


def train(args):
    if args.device == "cuda" and not torch.cuda.is_available():
        raise ValueError("CUDA unavailable")
    from participant.initial_experiment.training_plan import initial_schedule, SCHEMA, PROMPT as DRESSING_PROMPT

    _, manifest_digest = read_clips(args.manifest.parent)
    if args.manifest.name != "manifest.json":
        raise ValueError("Expected manifest.json in the cache directory")
    manifest = json.loads(args.manifest.read_bytes())
    initial = manifest["schema"] == SCHEMA
    prompt = DRESSING_PROMPT if initial else PROMPT
    if not initial and manifest_digest != DATA_SHA256:
        raise ValueError("Unknown source manifest")
    if digest(args.base / "model.safetensors") != BASE_SHA256:
        raise ValueError("Released SmolVLA LFS object checksum mismatch")
    args.out.mkdir(parents=True, exist_ok=False)
    launched = utc()
    torch.manual_seed(42)
    train_data = Split(args.manifest, "train", prompt)
    val = Split(args.manifest, "val", prompt)
    if not initial and (len(train_data.actions) != 6002 or len(val.actions) != 2000):
        raise ValueError("Changed input split")
    norm = normalizer(train_data)
    write_json(args.out / "norm.json", norm)
    model = load_network(
        args.base / "config.json",
        args.processor,
        args.base / "model.safetensors",
        args.device,
    )
    transform = TaskInputs(model, norm, args.device, prompt)
    selection_actions = train_data.actions
    if initial:
        base_ids = [r["id"] for r in manifest["episodes"] if r["origin"] == "selected-existing"]
        selection_actions = selection_actions[np.isin(train_data.clip_ids, base_ids)]
    weights = activity_weights(torch.from_numpy(physical(selection_actions)))
    eps = torch.cat(
        [
            noise(
                (end - start + EXECUTE - 1) // EXECUTE, torch.Generator().manual_seed(0)
            )
            for start, end in val.clips
        ]
    )
    n = len(train_data.actions)
    if initial:
        order, validations = initial_schedule(manifest, n, args.batch)
    else:
        order = np.random.default_rng(42).permutation(n)
    steps = (len(order) + args.batch - 1) // args.batch
    if not initial:
        validations = {0, max(1, steps // 4), max(1, steps // 2), steps}
    peak_lr, floor_lr = 1e-4, 1e-5
    warm = min(32, steps)
    step_lr = lambda s: (
        peak_lr * s / warm
        if s < warm
        else floor_lr
        + (peak_lr - floor_lr)
        * (1 + math.cos(math.pi * (s - warm) / max(1, steps - warm)))
        / 2
    )
    params = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(
        params, lr=peak_lr, betas=(0.9, 0.95), eps=1e-8, weight_decay=1e-10
    )
    exposed = np.zeros(n, dtype=bool)
    result = {
        "seed": 42,
        "prompt": prompt,
        "horizon": HORIZON,
        "execute_steps": EXECUTE,
        "train_rows": n,
        "val_rows": len(val.actions),
        "train_clips": train_data.names,
        "val_clips": val.names,
        "manifest_sha256": manifest_digest,
        "base_revision": MODEL_REVISION,
        "processor_revision": PROCESSOR_REVISION,
        "upstream_lerobot_revision": LEROBOT_REVISION,
        "base_safetensors_sha256": BASE_SHA256,
        "trainer_sha256": digest(Path(__file__)),
        "model_adapter_sha256": digest(Path(__file__).with_name("smol_model.py")),
        "total_params": sum(p.numel() for p in model.parameters()),
        "trainable_params": sum(p.numel() for p in params),
        "trainable": "released SmolVLA action expert, state/action/time projections; frozen VLM and vision encoder",
        "image_preprocessing": "original 256x256 RGB, shared 224x224 Pillow bilinear, native model bilinear 256x256 for 4x4 patch shuffle",
        "cameras": ["overview", "robot_0_wrist", "robot_1_wrist"],
        "state_dim": 32,
        "action_dim": 18,
        "training_normalization": "train-only 1st/99th percentile state midpoint/range (min .01); symmetric per-action maximum absolute magnitude (min .02); unit gripper scale",
        "optimizer": "AdamW betas (.9,.95), eps 1e-8, weight decay 1e-10, gradient norm clip 10",
        "lr_schedule": {
            "warmup_steps": warm,
            "peak_lr": peak_lr,
            "decay_steps": steps,
            "decay_lr": floor_lr,
        },
        "batch_size": args.batch,
        "validation_batch_size": args.val_batch,
        "steps": steps,
        "history": [],
        "validations": [],
        "requested_row_exposures": len(order),
        "row_exposures": 0,
        "training_sampling": ("4 seeded blocks of 6400 distinct starts" if initial else "one seeded permutation without replacement, final short batch retained"),
        "selection": "minimum full-heldout decoded weighted MSE among updated checkpoints",
        "completed_updates": 0,
        "unique_train_rows_seen": 0,
        "validation_noise_seed": 0,
        "num_denoising_steps": model.config.num_steps,
        "precision": "bf16 autocast, native mixed BF16/FP32 trainable parameters and AdamW",
        "pytorch": torch.__version__,
        "device": args.device,
        "training_started_utc": launched,
    }
    if args.device == "cuda":
        result["gpu"] = torch.cuda.get_device_name()
    started = time.perf_counter()
    best = np.inf
    for step in range(steps + 1):
        if step:
            model.train()
            tic = time.perf_counter()
            rows = order[(step - 1) * args.batch : step * args.batch]
            batch = train_data.batch(rows, transform, True)
            rate = step_lr(step)
            optimizer.param_groups[0]["lr"] = rate
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast(args.device, dtype=torch.bfloat16):
                loss, _ = model(batch)
            loss.backward()
            gn = torch.nn.utils.clip_grad_norm_(params, 10, error_if_nonfinite=True)
            optimizer.step()
            entry = {
                "step": step,
                "loss": float(loss.detach()),
                "grad_norm": float(gn),
                "lr": rate,
                "seconds": time.perf_counter() - tic,
            }
            if not np.isfinite(entry["loss"]):
                raise ValueError("Nonfinite training loss")
            result["history"].append(entry)
            result["completed_updates"] = step
            exposed[rows] = True
            result["unique_train_rows_seen"] = int(exposed.sum())
            result["row_exposures"] += len(rows)
            if step % 10 == 0:
                write_json(args.out / "metrics.json", result)
                print(entry, flush=True)
        if step in validations:
            tic = time.perf_counter()
            metrics, predicted, target = evaluate(
                model, val, transform, eps, weights, args.val_batch
            )
            result["validations"].append(
                dict(step=step, seconds=time.perf_counter() - tic, **metrics)
            )
            if step and metrics["weighted_mse"] < best:
                best = metrics["weighted_mse"]
                tmp = args.out / "best.tmp"
                save_model(model, str(tmp))
                tmp.replace(args.out / "best.safetensors")
                np.savez_compressed(
                    args.out / "best-heldout.npz",
                    predicted=predicted,
                    target=target,
                    clip_id=val.clip_ids,
                    source_step=val.source_steps,
                )
                result.update(
                    best_step=step,
                    checkpoint=str((args.out / "best.safetensors").resolve()),
                )
            write_json(args.out / "metrics.json", result)
            print("Validation", step, metrics, flush=True)
    result.update(
        training_finished_utc=utc(),
        elapsed_s=time.perf_counter() - started,
        checkpoint_sha256=digest(args.out / "best.safetensors"),
    )
    if args.device == "cuda":
        result["pytorch_peak_allocated_mib"] = torch.cuda.max_memory_allocated() / 2**20
        result["pytorch_peak_reserved_mib"] = torch.cuda.max_memory_reserved() / 2**20
    write_json(args.out / "metrics.json", result)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for key in ("manifest", "out", "base", "processor"):
        ap.add_argument("--" + key, type=Path, required=True)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--val-batch", type=int, default=16)
    ap.add_argument("--device", choices=["cpu", "cuda"], default="cuda")
    train(ap.parse_args())
