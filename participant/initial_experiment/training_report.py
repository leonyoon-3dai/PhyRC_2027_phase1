"""Export aggregate metrics from a completed A or B fit and its offline bundle."""

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path

from participant.initial_experiment.training_plan import BLOCK_ROWS, BLOCKS, PROMPT


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def export(run, cache, bundle, out):
    metrics_path = run / "metrics.json"
    metrics = json.loads(metrics_path.read_bytes())
    manifest = json.loads((cache / "manifest.json").read_bytes())
    zip_path = bundle.with_suffix(".zip")
    elapsed = (datetime.fromisoformat(metrics["training_finished_utc"])
               - datetime.fromisoformat(metrics["training_started_utc"])).total_seconds()
    info = json.loads((bundle / "bundle.json").read_bytes())
    total = metrics["row_exposures"]
    if (total != BLOCK_ROWS * BLOCKS or metrics["manifest_sha256"] != digest(cache / "manifest.json")
            or info["manifest_sha256"] != metrics["manifest_sha256"] or metrics["prompt"] != PROMPT):
        raise ValueError("Training completion, prompt or data hash mismatch")
    bundle_sha = digest(zip_path)
    if bundle_sha != zip_path.with_suffix(".zip.sha256").read_text().split()[0]:
        raise ValueError("Bundle checksum mismatch")
    fields = ("transitions", "weighted_mse", "zero_weighted_mse", "mae", "active_motion_mae",
              "gripper_events", "gripper_event_recall", "false_gripper_commands")
    validations = [{k: row[k] for k in ("step", *fields)} for row in metrics["validations"]]
    if len(validations) != BLOCKS + 1 or validations[-1]["step"] != metrics["completed_updates"]:
        raise ValueError("Missing pretraining or block-end validation")
    best = min(validations[1:], key=lambda val: val["weighted_mse"])
    if best["step"] != metrics["best_step"]:
        raise ValueError("Selected checkpoint disagrees with validation records")
    report = {
        "round": manifest["round"],
        "model": "SmolVLA" if "base_safetensors_sha256" in metrics else "π0.5",
        "metric_scope": "Supervised predictions on held-out Studio actions. No new task rollout or official score.",
        "gpu": metrics.get("gpu", metrics.get("device")),
        "training_started_utc": metrics["training_started_utc"],
        "training_finished_utc": metrics["training_finished_utc"],
        "wall_s": round(elapsed, 2),
        **{k: metrics[k] for k in ("train_rows", "val_rows", "unique_train_rows_seen", "row_exposures",
                                    "completed_updates", "best_step", "batch_size", "trainable_params",
                                    "total_params", "manifest_sha256", "trainer_sha256", "prompt")},
        "validation": validations,
        "training_metrics_sha256": digest(metrics_path),
        "bundle_sha256": bundle_sha,
        "bundle_bytes": zip_path.stat().st_size,
    }
    out.parent.mkdir(exist_ok=True, parents=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(json.dumps({k: report[k] for k in ("model", "round", "best_step", "wall_s", "bundle_sha256")}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("run", "cache", "bundle", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    export(**vars(parser.parse_args()))
