"""Create the offline SmolVLA bundle and a reproducible stored archive."""

import argparse
import hashlib
import json
import math
import shutil
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def package(args):
    run = args.run
    metrics_path = run / "metrics.json"
    metrics = json.loads(metrics_path.read_bytes())
    with (run / "best.safetensors").open("rb") as stream:
        fields = json.loads(stream.read(int.from_bytes(stream.read(8), "little")))
    dtypes = {}
    for key, field in fields.items():
        if key == "__metadata__":
            continue
        group = "frozen_vlm" if ".vlm." in key else "trainable_expert_and_projections"
        group_counts = dtypes.setdefault(group, {})
        dtype = field["dtype"]
        group_counts[dtype] = group_counts.get(dtype, 0) + math.prod(field["shape"])
    if (
        sum(dtypes["trainable_expert_and_projections"].values())
        != metrics["trainable_params"]
    ):
        raise ValueError(
            "Trainable tensor counts disagree with serialized dtype inventory"
        )
    metrics["checkpoint_dtypes_parameter_counts"] = dtypes
    metrics["precision"] = (
        "bf16 autocast, native mixed BF16/FP32 trainable parameters and AdamW"
    )
    executed = run / "trainer-executed.py"
    if executed.exists() and digest(executed) != metrics["trainer_sha256"]:
        raise ValueError("Executed trainer source checksum mismatch")
    tmp = metrics_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(metrics, indent=2, allow_nan=False) + "\n")
    tmp.replace(metrics_path)
    checkpoint = run / "best.safetensors"
    if (
        metrics.get("row_exposures", metrics["unique_train_rows_seen"]) != metrics.get("requested_row_exposures", 6002)
        or not metrics["best_step"]
        or not metrics["training_finished_utc"]
        or digest(checkpoint) != metrics["checkpoint_sha256"]
    ):
        raise ValueError("Incomplete or changed checkpoint")
    out = args.out
    out.mkdir(exist_ok=False, parents=True)
    here = Path(__file__).resolve().parent
    for name, target in [
        ("smol_policy.py", "policy.py"),
        ("smol_model.py", "smol_model.py"),
        ("smol_worker.py", "smol_worker.py"),
        ("smol.Dockerfile", "Dockerfile"),
        ("smol-requirements.txt", "smol-requirements.txt"),
    ]:
        shutil.copy2(here / name, out / target)
    shutil.copy2(args.base / "config.json", out / "config.json")
    shutil.copy2(args.base / "README.md", out / "base-model-card.md")
    shutil.copytree(
        args.processor, out / "processor", ignore=shutil.ignore_patterns(".cache")
    )
    shutil.copy2(run / "norm.json", out / "norm.json")
    shutil.copy2(checkpoint, out / "model.safetensors")
    info = {
        k: metrics[k]
        for k in (
            "manifest_sha256",
            "base_revision",
            "processor_revision",
            "upstream_lerobot_revision",
            "prompt",
            "horizon",
            "execute_steps",
            "best_step",
            "checkpoint_sha256",
            "trainer_sha256",
            "model_adapter_sha256",
            "image_preprocessing",
            "training_normalization",
            "trainable_params",
            "total_params",
            "num_denoising_steps",
        )
    }
    info.update(
        source_train_metrics_sha256=digest(run / "metrics.json"),
        runtime_image=args.image,
        policy_input=[
            "overview RGB",
            "R0 wrist RGB",
            "R1 wrist RGB",
            "32-dimensional public state",
        ],
    )
    (out / "bundle.json").write_text(json.dumps(info, indent=2) + "\n")
    inventory = {
        str(p.relative_to(out)): digest(p)
        for p in sorted(out.rglob("*"))
        if p.is_file()
    }
    (out / "SHA256.json").write_text(json.dumps(inventory, indent=2) + "\n")
    archive = out.with_suffix(".zip")
    with ZipFile(archive, "x", compression=ZIP_STORED, allowZip64=True) as z:
        for p in sorted(out.rglob("*")):
            if p.is_file():
                entry = ZipInfo(p.relative_to(out).as_posix())
                entry.external_attr = 0o100644 << 16
                with (
                    p.open("rb") as stream,
                    z.open(entry, "w", force_zip64=True) as target,
                ):
                    shutil.copyfileobj(stream, target, length=8 << 20)
    sha = digest(archive)
    archive.with_suffix(".zip.sha256").write_text(sha + "  " + archive.name + "\n")
    print(
        json.dumps(
            {"zip": str(archive), "bytes": archive.stat().st_size, "sha256": sha}
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("run", "base", "processor", "out"):
        p.add_argument("--" + name, required=True, type=Path)
    p.add_argument("--image", required=True)
    package(p.parse_args())
