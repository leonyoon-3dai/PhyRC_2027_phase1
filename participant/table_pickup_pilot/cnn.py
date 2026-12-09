"""Fit candidate B with the BC-001 trainer on the shared curated B/C intervals."""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import h5py
import numpy as np
import torch

from participant.first_submission import policy
from participant.first_submission.cache import Episode, sha256
from participant.first_submission.train import train


def read_clips(root):
    manifest = root / "manifest.json"
    splits = {"train": [], "val": []}
    groups = {}
    seen = set()
    intervals = {}
    for row in json.loads(manifest.read_text())["episodes"]:
        split = row["split"]
        source = row["source_group"]
        if groups.setdefault(source, split) != split:
            raise ValueError(f"Source {source} crosses the split")
        path = (root / row["path"]).resolve()
        if not path.is_relative_to(root.resolve()) or path in seen:
            raise ValueError(f"Nonlocal or duplicated clip {row['id']}")
        seen.add(path)
        start, stop = row["source_start"], row["source_stop"]
        n = row["transitions"]
        if n != stop - start or n < 1:
            raise ValueError(f"Invalid interval for {row['id']}")
        spans = intervals.setdefault(row["source_id"], [])
        if any(start < previous_stop and previous_start < stop for previous_start, previous_stop in spans):
            raise ValueError(f"Overlapping samples in source {row['source_id']}")
        spans.append((start, stop))
        splits[split].append(Episode(path, n, row["sha256"]))
    if not all(splits.values()):
        raise ValueError("A training split and a held-out validation split are required")
    return splits, sha256(manifest)


def read_arrays(episode, _cache_dir, _policy_hash):
    if sha256(episode.path) != episode.digest:
        raise ValueError(f"Changed clip {episode.path.name}")
    n = episode.transitions
    with h5py.File(episode.path, "r") as f:
        rgb, state, actions = (f[name][:] for name in ("rgb32", "state76", "actions"))
        if not np.all(np.diff(f["step"][:]) == 1):
            raise ValueError("Clip must be continuous")
    if rgb.shape != (n, 5, 3, 32, 32) or rgb.dtype != np.uint8:
        raise ValueError("Invalid RGB tensor for BC-001")
    if state.shape != (n, policy.STATE_DIM) or state.dtype != np.float32 or not np.isfinite(state).all():
        raise ValueError("Invalid robot-state tensor")
    if actions.shape != (n, 18) or actions.dtype != np.float32 or not np.isfinite(actions).all() or (np.abs(actions) > 1).any():
        raise ValueError("Invalid applied action")
    return rgb, state, actions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=40)
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--lr", type=float, default=0.001)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--device", choices=["cuda", "cpu"], default="cuda")
    args = parser.parse_args()
    if args.device == "cuda" and not torch.cuda.is_available():
        parser.error("CUDA unavailable")
    if args.epochs < 1 or args.batch_size < 1 or args.lr <= 0:
        parser.error("Positive epochs, batch size and learning rate required")
    args.cache_dir = None
    started = datetime.now(timezone.utc)
    metrics = train(args, index_reader=read_clips, episode_reader=read_arrays)
    finished = datetime.now(timezone.utc)
    provenance = {
        "started_utc": started.isoformat(), "finished_utc": finished.isoformat(),
        "wall_s": (finished - started).total_seconds(), "manifest_sha256": metrics["index_sha256"],
        "gpu_model": metrics["gpu"], "best_epoch": metrics["best_epoch"],
        "train_adapter_sha256": sha256(Path(__file__)),
    }
    if args.device == "cuda":
        provenance["pytorch_peak_allocated_mib"] = torch.cuda.max_memory_allocated() / 2**20
        provenance["pytorch_peak_reserved_mib"] = torch.cuda.max_memory_reserved() / 2**20
    (args.out / "timing.json").write_text(json.dumps(provenance, indent=2) + "\n")


if __name__ == "__main__":
    main()
