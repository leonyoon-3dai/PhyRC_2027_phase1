"""Export aggregate metrics from a completed A or B fit and its offline bundle."""

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path

from participant.initial_experiment.training_plan import BLOCK_ROWS, BLOCKS, PROMPT, initial_schedule


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def plot_validation(report, destination):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    vals = report["validation"]
    xs = [v["step"] * report["batch_size"] for v in vals]
    best = next(v for v in vals if v["step"] == report["best_step"])
    fig, (loss, grip) = plt.subplots(1, 2, figsize=(10, 3.9), constrained_layout=True)
    fig.suptitle(f'{report["model"]} · Round {report["round"]} · held-out action prediction',
                 fontsize=15, fontweight="bold")
    line = "#22649c"
    loss.plot(xs, [v["weighted_mse"] for v in vals], color=line, marker="o", label="Policy")
    loss.scatter([best["step"] * report["batch_size"]], [best["weighted_mse"]], s=80,
                 facecolor="white", edgecolor=line, linewidth=2.2, zorder=3, label="Selected")
    loss.axhline(best["zero_weighted_mse"], color="#656a72", linestyle="--", label="Neutral action")
    loss.set(ylabel="Weighted MSE", ylim=(0, None), xlabel="Training starts processed")
    loss.set_xticks(xs, ["0", "6,400", "12,800", "19,200", "25,600"], fontsize=8)
    loss.legend(loc="best", fontsize=8)
    count = best["gripper_events"]
    hits = round(best["gripper_event_recall"] * count) if count else 0
    labels = ["Correct active", "Missed / wrong sign", "False on idle"]
    counts = [hits, count - hits, best["false_gripper_commands"]]
    bars = grip.barh(labels, counts, color=["#318c79", "#dd9d43", "#ba6255"])
    grip.bar_label(bars, padding=3)
    grip.margins(x=0.17)
    grip.invert_yaxis()
    grip.set(xlabel="Robot–transition count",
             title=f"Selected checkpoint · {count} active gripper labels")
    for ax in (loss, grip):
        ax.spines[["top", "right"]].set_visible(False)
    fig.savefig(destination, dpi=145, facecolor="white")
    plt.close(fig)


def export(run, cache, bundle, out, figure=None):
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
    import numpy as np
    train = [r for r in manifest["episodes"] if r["split"] == "train"]
    order, _ = initial_schedule(manifest, metrics["train_rows"], metrics["batch_size"])
    ends = np.cumsum([r["transitions"] for r in train])
    indices = np.searchsorted(ends, order, side="right")
    per_source = dict(zip([r["id"] for r in train], np.bincount(indices, minlength=len(train)).tolist()))
    if "seen_rows_per_source" in metrics and metrics["seen_rows_per_source"] != per_source:
        raise ValueError("Executed row exposure differs from the seeded schedule")
    per_origin = {}
    for r in train:
        per_origin[r["origin"]] = per_origin.get(r["origin"], 0) + per_source[r["id"]]
    report = {
        "start_exposures_by_origin": per_origin,
        "start_exposures_by_clip_from_schedule": per_source,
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
    if figure:
        plot_validation(report, figure)
    print(json.dumps({k: report[k] for k in ("model", "round", "best_step", "wall_s", "bundle_sha256")}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("run", "cache", "bundle", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--figure", type=Path, help="Optional Matplotlib PNG of supervised validation")
    export(**vars(parser.parse_args()))
