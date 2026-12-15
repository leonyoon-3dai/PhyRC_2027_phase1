"""Local SmolVLA wrist support from three RGB views and public depth features."""
import hashlib
import json
import os
from pathlib import Path

# Set these before importing the processor, including in the packaged worker.
os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", TOKENIZERS_PARALLELISM="false")

import numpy as np
import torch

from participant.table_pickup_pilot import smol_model


PROMPT = "Guide the shirt opening over both hands and keep it around both wrists."
HORIZON = smol_model.HORIZON
IMAGE_SHAPE = (3, 224, 224, 3)
CAMERAS = ["overview", "robot_0_wrist", "robot_1_wrist"]


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_norm(norm):
    for key, width in (("state_center", 32), ("state_spread", 32), ("action_scale", 18)):
        values = np.asarray(norm[key], np.float32)
        if (values.shape != (width,) or not np.isfinite(values).all()
                or (key != "state_center" and (values <= 0).any())):
            raise ValueError(f"Invalid normalization for {key}")


class Predictor:
    """One independent ten-step prediction per call. Reset for each new episode."""

    def __init__(self, folder, device="cuda"):
        root = Path(folder)
        self.device = torch.device(device)
        bundle = json.loads((root / "bundle.json").read_bytes())
        if (bundle["prompt"] != PROMPT or bundle["horizon"] != HORIZON
                or bundle["cameras"] != CAMERAS or bundle["action_dim"] != 18 or bundle["state_dim"] != 32
                or digest(root / "model.safetensors") != bundle["checkpoint_sha256"]
                or digest(root / "norm.json") != bundle["norm_sha256"]):
            raise ValueError("Mismatched wrist model bundle")
        norm = json.loads((root / "norm.json").read_bytes())
        check_norm(norm)
        self.policy = smol_model.load_network(root / "config.json", root / "processor",
                                              root / "model.safetensors", str(self.device)).eval()
        self.inputs = smol_model.TaskInputs(self.policy, norm, self.device, PROMPT)
        self.rng = torch.Generator(device="cpu")
        self.reset()

    def reset(self):
        self.policy.reset()
        self.rng.manual_seed(0)

    @torch.inference_mode()
    def predict(self, images, state):
        images = np.asarray(images)
        state = np.asarray(state, np.float32)
        if (images.shape != IMAGE_SHAPE or images.dtype != np.uint8
                or state.shape != (32,) or not np.isfinite(state).all()):
            raise ValueError("Expected three uint8 RGB views and 32 finite state features")
        batch = self.inputs.batch(images[None], state[None])
        noise = smol_model.noise(1, self.rng).to(self.device)
        # TaskInputs.predict returns only the first two actions of the pickup task.
        with torch.autocast(self.device.type, dtype=torch.bfloat16):
            chunk = self.policy.predict_action_chunk(batch, noise=noise)
        actions = (chunk.float() * self.inputs.scale).cpu().numpy()
        if actions.shape != (1, HORIZON, 18) or not np.isfinite(actions).all():
            raise ValueError("Invalid wrist action chunk")
        return np.ascontiguousarray(smol_model.physical(actions[0]))


# TRAINING_ONLY
import argparse
from datetime import UTC, datetime
import math
import resource
import shutil
from time import perf_counter

from safetensors.torch import save_model


SEED = 42


def write(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")
    tmp.replace(path)


class Dataset:
    """Keep time and run IDs for sampling diagnostics only."""

    def __init__(self, path):
        with np.load(path, allow_pickle=False) as z:
            self.states, self.actions, self.valid = z["states"], z["actions"], z["valid"]
            self.weights, self.run_index, self.steps = z["weights"], z["run_index"], z["steps"]
            self.images = z["images"]
        n = len(self.states)
        for key, shape, dtype in (("images", (n, *IMAGE_SHAPE), np.uint8), ("states", (n, 32), np.float32),
                                  ("actions", (n, HORIZON, 18), np.float32),
                                  ("valid", (n, HORIZON), np.bool_), ("weights", (n,), np.float32)):
            x = getattr(self, key)
            if x.shape != shape or x.dtype != dtype:
                raise ValueError(f"Unexpected {key} shape or dtype")
        for x in (self.steps, self.run_index):
            if x.shape != (n,) or x.dtype.kind not in "iu" or (x < 0).any():
                raise ValueError("Invalid source step or run index")
        if not n or not self.valid.any(axis=1).all():
            raise ValueError("Each chunk needs a valid action")
        # Never pass padding sentinels to the flow model, even as noisy inputs.
        self.actions[~self.valid] = 0.
        if (not np.isfinite(self.states).all() or not np.isfinite(self.actions).all()
                or np.abs(self.actions).max() > 1 or not np.isfinite(self.weights).all()
                or (self.weights <= 0).any()):
            raise ValueError("Expected finite states, bounded actions and positive sampling weights")

    def normalizer(self):
        low, high = np.quantile(self.states, [.01, .99], axis=0)
        scale = np.maximum(np.abs(self.actions[self.valid]).max(0), .02)
        scale[8::9] = 1.
        norm = dict(state_center=((low + high) / 2).astype("f4").tolist(),
                    state_spread=np.maximum((high - low) / 2, .01).astype("f4").tolist(),
                    action_scale=scale.tolist())
        check_norm(norm)
        return norm

    def sample(self, steps, batch_size):
        p = self.weights.astype(np.float64)
        return np.random.default_rng(SEED).choice(len(p), (steps, batch_size), replace=True, p=p / p.sum())

    def batch(self, transform, rows):
        return transform.batch(self.images[rows], self.states[rows], self.actions[rows], self.valid[rows])


def flow_loss(policy, batch):
    """Use the pinned unreduced LeRobot loss. A short chunk has one sample's weight."""
    images, image_masks = policy.prepare_images(batch)
    losses = policy.model(images, image_masks, batch[smol_model.OBS_LANGUAGE_TOKENS],
                          batch[smol_model.OBS_LANGUAGE_ATTENTION_MASK], policy.prepare_state(batch),
                          policy.prepare_action(batch))
    pad = batch["actions_id_pad"]
    # The upstream scalar loss averages 32 motors and all 10 times, including pads.
    physical = losses[:, :, :18].float().masked_fill(pad.unsqueeze(-1), 0.)
    return (physical.sum((1, 2)) / ((~pad).sum(1) * 18)).mean()


def learning_rate(step, steps):
    warmup = min(32, steps)
    if step <= warmup:
        return 1e-4 * step / warmup
    progress = (step - warmup) / (steps - warmup)
    return 1e-5 + 4.5e-5 * (1 + math.cos(math.pi * progress))


def train(args):
    start = perf_counter()
    launched = datetime.now(UTC).isoformat()
    if args.steps < 1 or args.batch_size < 1:
        raise ValueError("Expected positive steps and batch size")
    if args.out.exists():
        raise FileExistsError(args.out)
    if args.device == "cuda":
        if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
            raise RuntimeError("CUDA with bfloat16 support required")
        torch.cuda.reset_peak_memory_stats()
    base = args.assets / "base"
    weights = base / "model.safetensors"
    if digest(weights) != smol_model.BASE_SHA256:
        raise ValueError("Pretrained SmolVLA checksum mismatch")
    torch.manual_seed(SEED)
    dataset_sha = digest(args.data)
    data = Dataset(args.data)
    norm = data.normalizer()
    order = data.sample(args.steps, args.batch_size)
    out = args.out
    out.mkdir(parents=True)
    write(out / "norm.json", norm)
    shutil.copyfile(base / "config.json", out / "config.json")
    shutil.copytree(args.assets / "vlm", out / "processor", ignore=shutil.ignore_patterns(".cache"))
    policy = smol_model.load_network(out / "config.json", out / "processor", weights, args.device)
    if policy.config.adapt_to_pi_aloha or not policy.config.train_expert_only:
        raise ValueError("Expected the frozen SmolVLA backbone and native robot actions")
    transform = smol_model.TaskInputs(policy, norm, args.device, PROMPT)
    params = [p for p in policy.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(params, lr=1e-4, betas=(.9, .95), eps=1e-8, weight_decay=1e-10)
    bundle = dict(prompt=PROMPT, horizon=HORIZON, cameras=CAMERAS, state_dim=32, action_dim=18,
                  base_revision=smol_model.MODEL_REVISION, processor_revision=smol_model.PROCESSOR_REVISION,
                  upstream_lerobot_revision=smol_model.LEROBOT_REVISION, base_sha256=smol_model.BASE_SHA256,
                  norm_sha256=digest(out / "norm.json"), model_adapter_sha256=digest(smol_model.__file__),
                  num_denoising_steps=policy.config.num_steps)
    metrics = dict(**bundle, seed=SEED, training_started_utc=launched, data_sha256=dataset_sha,
                   trainer_sha256=digest(__file__), pytorch=torch.__version__, device=args.device,
                   total_params=sum(p.numel() for p in policy.parameters()),
                   trainable_params=sum(p.numel() for p in params), batch_size=args.batch_size,
                   steps=args.steps, completed_updates=0, train_rows=len(data.states),
                   valid_actions=int(data.valid.sum()), unique_train_rows_seen=0, row_exposures=0,
                   sampling="weighted draws with replacement", sample_sha256=hashlib.sha256(order.tobytes()).hexdigest(),
                   loss="mean per-chunk flow MSE over valid times and 18 physical channels",
                   selection="final update", history=[])
    if args.device == "cuda":
        metrics["gpu"] = torch.cuda.get_device_name()
    seen = np.zeros(len(data.states), bool)
    begin = perf_counter()
    policy.train()
    for step, rows in enumerate(order, 1):
        tic = perf_counter()
        batch = data.batch(transform, rows)
        lr = learning_rate(step, args.steps)
        optimizer.param_groups[0]["lr"] = lr
        optimizer.zero_grad(set_to_none=True)
        with torch.autocast(args.device, dtype=torch.bfloat16):
            loss = flow_loss(policy, batch)
        value = loss.detach().item()
        if not math.isfinite(value):
            raise FloatingPointError(f"Nonfinite loss at step {step}")
        loss.backward()
        grad = torch.nn.utils.clip_grad_norm_(params, 10., error_if_nonfinite=True)
        optimizer.step()
        seen[rows] = True
        entry = dict(step=step, loss=value, grad_norm=float(grad), lr=lr, seconds=perf_counter() - tic)
        metrics["history"].append(entry)
        if step == 1 or step % 20 == 0 or step == args.steps:
            metrics.update(completed_updates=step, unique_train_rows_seen=int(seen.sum()),
                           row_exposures=step * args.batch_size, train_elapsed_s=perf_counter() - begin,
                           peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
            if args.device == "cuda":
                metrics.update(pytorch_peak_allocated_mib=torch.cuda.max_memory_allocated() / 2**20,
                               pytorch_peak_reserved_mib=torch.cuda.max_memory_reserved() / 2**20)
            write(out / "metrics.json", metrics)
            print(json.dumps(entry, allow_nan=False), flush=True)
    if not all(torch.isfinite(p.detach()).all().item() for p in params):
        raise FloatingPointError("Nonfinite trainable parameters")
    tmp = out / "model.tmp"
    save_model(policy, str(tmp))
    checkpoint = out / "model.safetensors"
    tmp.replace(checkpoint)
    bundle["checkpoint_sha256"] = digest(checkpoint)
    ids, counts = np.unique(data.run_index[order], return_counts=True)
    metrics.update(checkpoint_sha256=bundle["checkpoint_sha256"],
                   run_exposures={str(k): int(n) for k, n in zip(ids, counts)},
                   elapsed_s=perf_counter() - start, training_finished_utc=datetime.now(UTC).isoformat())
    write(out / "metrics.json", metrics)
    write(out / "bundle.json", bundle)
    print(json.dumps({k: v for k, v in metrics.items() if k != "history"}, allow_nan=False), flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("data", "assets", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--steps", type=int, default=1600)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    train(parser.parse_args(argv))


if __name__ == "__main__":
    main()
