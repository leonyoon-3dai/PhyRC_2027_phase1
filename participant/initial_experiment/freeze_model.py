"""Freeze completed model artifacts, training caches and resumable optimizer states.

Run with --output NEW_DIRECTORY to create a private immutable staging tree.
After restoring files/phyrc-initial to the runtime directory, --materialize
expands verified policy ZIPs, including the weight file used by Smol reporting.
"""

import argparse
import hashlib
import json
import os
import shutil
import stat
import tempfile
from datetime import UTC, datetime, timezone
from pathlib import Path
from zipfile import ZipFile


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def relative(name):
    path = Path(name)
    if path.is_absolute() or not path.parts or ".." in path.parts:
        raise ValueError(f"Expected relative artifact path: {name}")
    return path


class Snapshot:
    def __init__(self, source, stage):
        self.source = source
        self.files = stage / "files" / "phyrc-initial"
        self.entries = []

    def copy(self, path, expected=None):
        src = self.source / relative(path)
        if src.is_symlink() or not src.is_file():
            raise ValueError(f"Missing regular artifact: {path}")
        dst = self.files / path
        dst.parent.mkdir(parents=True, exist_ok=True)
        h = hashlib.sha256()
        with src.open("rb") as r, dst.open("xb") as w:
            before = os.fstat(r.fileno())
            for block in iter(lambda: r.read(4 << 20), b""):
                h.update(block)
                w.write(block)
            after = os.fstat(r.fileno())
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError(f"Source changed while reading {src}")
        actual = h.hexdigest()
        if expected and actual != expected:
            raise ValueError(f"Checksum changed for {src}")
        dst.chmod(0o700 if before.st_mode & stat.S_IXUSR else 0o600)
        self.entries.append(
            {
                "path": str(Path("phyrc-initial") / path),
                "bytes": before.st_size,
                "sha256": actual,
            }
        )
        return dst

    def tree(self, path):
        for entry in sorted((self.source / path).rglob("*")):
            if entry.is_symlink():
                raise ValueError(f"Symlink in checkpoint: {entry}")
            if entry.is_file():
                self.copy(entry.relative_to(self.source))

    def optional(self, path):
        if (self.source / path).is_file():
            return self.copy(path)
        return None

    def cache(self, label):
        prefix = Path(f"cache-{label}")
        saved = self.copy(prefix / "manifest.json")
        manifest = json.loads(saved.read_bytes())
        for clip in manifest["episodes"]:
            self.copy(prefix / relative(clip["path"]), clip["sha256"])
        return digest(saved)

    def model(self, label, model, cache_hash):
        prefix = Path(f"{label}-{model}")
        metrics = self.optional(prefix / "metrics.json")
        if not metrics:
            return {"status": "no_recorded_updates"}
        data = json.loads(metrics.read_bytes())
        if data["manifest_sha256"] != cache_hash:
            raise ValueError(f"{prefix} used a different data manifest")
        best = data.get("best_step")
        info = {
            "observed_update": len(data["history"]),
            "selected_update": best,
            "planned_updates": data["steps"],
            "finished": bool(data.get("training_finished_utc")),
            "manifest_sha256": cache_hash,
        }
        if label == "B" and not info["finished"]:
            # The frozen B dispatcher starts a new output directory. The A-only
            # recovery driver is bound to its original 9,600-step history.
            info["automatic_restart_from_update"] = 0
            info["interrupted_artifacts"] = (
                "preserved separately during cold-host reconciliation"
            )
        if best:
            archive = Path(f"bundle-{label}-{model}.zip")
            complete = self.optional(Path(str(archive) + ".sha256"))
            if complete:
                checksum, filename = complete.read_text().strip().split()
                if filename != archive.name:
                    raise ValueError(f"Unexpected policy filename: {filename}")
                self.copy(archive, checksum)
                info.update(bundle=str(archive), bundle_sha256=checksum)
            heldout = self.copy(prefix / "best-heldout.npz")
            with ZipFile(heldout) as predictions:
                if (
                    not {"predicted.npy", "target.npy"} <= set(predictions.namelist())
                    or predictions.testzip()
                ):
                    raise ValueError(f"Incomplete held-out predictions: {heldout}")
            if model == "smol":
                self.copy(prefix / "norm.json")
                if not complete:
                    self.copy(
                        prefix / "best.safetensors", data.get("checkpoint_sha256")
                    )
                info.update(
                    base_revision=data["base_revision"],
                    processor_revision=data["processor_revision"],
                    upstream_lerobot_revision=data["upstream_lerobot_revision"],
                    selected_weights_sha256=data.get("checkpoint_sha256"),
                    optimizer_checkpoint=None,
                )
            else:
                cp = Path(data["checkpoint"])
                if cp.name != str(best) or cp.parent.name != "pipeline":
                    raise ValueError(f"Checkpoint and selected update disagree: {cp}")
                folder = prefix / "phyrc_pi05_lora" / "pipeline" / str(best)
                marker = json.loads(
                    (self.source / folder / "_CHECKPOINT_METADATA").read_bytes()
                )
                if (
                    not marker.get("commit_timestamp_nsecs")
                    or not {"params", "train_state"} <= marker["item_handlers"].keys()
                ):
                    raise ValueError(f"Uncommitted optimizer checkpoint: {cp}")
                for member in (
                    "assets/phyrc/norm_stats.json",
                    "params/manifest.ocdbt",
                    "train_state/manifest.ocdbt",
                ):
                    if not (self.source / folder / member).is_file():
                        raise ValueError(f"Missing {folder / member}")
                self.tree(folder)
                info.update(
                    optimizer_checkpoint=str(folder),
                    restorable_update=best,
                    openpi_commit=data["openpi_commit"],
                    base_inventory_sha256=data["base_inventory_sha256"],
                )
        # Each trainer commits the selected update after the checkpoint is durable.
        # Ignore new training rows but retry if a different best is now on disk.
        latest = json.loads((self.source / prefix / "metrics.json").read_bytes())
        if (best, info["finished"]) != (
            latest.get("best_step"),
            bool(latest.get("training_finished_utc")),
        ):
            raise ValueError(f"Selection changed while staging {prefix}; retry")
        return info


def freeze(source, output):
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    working = Path(tempfile.mkdtemp(prefix=".model-freeze-", dir=output.parent))
    try:
        snap = Snapshot(source, working)
        models, caches = {}, {}
        for label in ("A", "B"):
            if not (source / f"cache-{label}/manifest.json").is_file():
                continue
            caches[label] = snap.cache(label)
            for model in ("smol", "pi05"):
                models[f"{label}-{model}"] = snap.model(label, model, caches[label])
        if "A" not in caches:
            raise ValueError("Missing selected A data manifest")
        inventory = snap.optional(Path("pi-assets/source-objects.json"))
        if inventory:
            inventory_sha = digest(inventory)
            if any(
                m.get("base_inventory_sha256", inventory_sha) != inventory_sha
                for m in models.values()
            ):
                raise ValueError("Base weight inventory differs from training record")
        snap.optional(Path("pi-assets/tokenizer.model"))
        for build_file in (
            "build-pi/vla.Dockerfile",
            "build-pi/requirements-additions.txt",
            "build-pi/requirements-extra.txt",
            "build-smol/smol.Dockerfile",
            "build-smol/smol-requirements.txt",
        ):
            snap.optional(Path(build_file))
        for resume in sorted(source.glob("resume-*-pi05-*")):
            for filename in (
                "resume.py",
                "run.sh",
                "original-metrics.json",
                "original-best-heldout.npz",
                "original-training.log",
                "done",
            ):
                snap.optional(Path(resume.name) / filename)
        # A fresh host can tell observed progress from a fully durable optimizer state.
        report = {
            "schema": "phyrc-model-checkpoint-set-v1",
            "created_utc": datetime.now(UTC).isoformat(),
            "restore_files_to": "/data",
            "cache_manifest_sha256": caches,
            "models": models,
            "interrupted_B_policy": {
                "applies_to": ["B-smol", "B-pi05"],
                "action": "Archive interrupted output and restart the frozen B trainer from original "
                "pretrained weights, seed 42 and the verified B manifest.",
                "partial_optimizer": "A selected Orbax state, when present, is retained as historical "
                "evidence. The automatic B dispatcher replays the full training schedule. "
                "The SmolVLA trainer saves selected weights without optimizer state.",
                "finished": "Reuse completed training and its verified bundle; package completed "
                "weights if the ZIP had not yet been published.",
            },
            "files": snap.entries,
        }
        evidence = working / "model-state.json"
        evidence.write_text(json.dumps(report, indent=2) + "\n")
        evidence.chmod(0o600)
        working.rename(output)
    finally:
        if working.exists():
            shutil.rmtree(working)
    return report


def materialize(root):
    for name in ("A-smol", "A-pi05", "B-smol", "B-pi05"):
        archive = root / f"bundle-{name}.zip"
        if not archive.exists():
            continue
        digest_file = Path(str(archive) + ".sha256")
        expected, filename = digest_file.read_text().split()
        if filename != archive.name or digest(archive) != expected:
            raise ValueError(f"Invalid bundle: {archive}")
        target = archive.with_suffix("")
        if target.is_symlink():
            raise ValueError(f"Unexpected bundle symlink: {target}")
        with ZipFile(archive) as zipped:
            if not target.exists():
                with tempfile.TemporaryDirectory(dir=root) as temporary:
                    unpack = Path(temporary) / "bundle"
                    unpack.mkdir()
                    for item in zipped.infolist():
                        member = unpack / relative(item.filename)
                        if item.is_dir():
                            member.mkdir(parents=True, exist_ok=True)
                            continue
                        member.parent.mkdir(parents=True, exist_ok=True)
                        with zipped.open(item) as src, member.open("xb") as dst:
                            shutil.copyfileobj(src, dst, 4 << 20)
                    unpack.rename(target)
            # Validate existing target too; a partial prior extraction must not launch.
            inventory = json.loads(zipped.read("SHA256.json"))
            if json.loads((target / "SHA256.json").read_bytes()) != inventory:
                raise ValueError(f"Unexpected inventory in {target}")
            for name, checksum in inventory.items():
                if digest(target / relative(name)) != checksum:
                    raise ValueError(f"Wrong restored bundle member {name}")
        if archive.stem.endswith("-smol"):
            label = archive.stem.split("-")[1]
            train_dir = root / f"{label}-smol"
            expected = json.loads((train_dir / "metrics.json").read_bytes())[
                "checkpoint_sha256"
            ]
            weights = target / "model.safetensors"
            if digest(weights) != expected:
                raise ValueError(
                    "SmolVLA execution weights differ from selected training weights"
                )
            checkpoint = train_dir / "best.safetensors"
            if not checkpoint.exists():
                os.link(weights, checkpoint)
            elif digest(checkpoint) != expected:
                raise ValueError(f"Conflicting training checkpoint at {checkpoint}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/data/phyrc-initial"))
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--output", type=Path)
    operation.add_argument("--materialize", action="store_true")
    args = parser.parse_args()
    if args.materialize:
        materialize(args.root)
    else:
        snapshot = freeze(args.root, args.output)
        print(
            json.dumps(
                {"output": str(args.output), "models": snapshot["models"]}, indent=2
            )
        )
