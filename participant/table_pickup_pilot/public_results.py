"""Export the measured pilot results without local paths, raw observations or model weights."""

import argparse
import csv
import json
import statistics
from datetime import datetime
from pathlib import Path


def read(path):
    return json.loads(path.read_text())


def resource_interval(path, start, end):
    a, b = (datetime.fromisoformat(t) for t in (start, end))
    with path.open() as stream:
        rows = [r for r in csv.DictReader(stream) if a <= datetime.fromisoformat(r["utc"]) <= b]
    data = {}
    for key in ("cpu_pct", "host_ram_used_gib", "gpu_pct", "gpu_memory_mib", "gpu_power_w"):
        values = [float(r[key]) for r in rows if r[key] and r[key] != "[N/A]"]
        if values:
            data[key] = {"mean": statistics.fmean(values), "peak": max(values), "samples": len(values)}
    return data


def export(run, out):
    monitor = run / "monitor/run.csv"
    cnn = read(run / "cnn/metrics.json")
    btime = read(run / "cnn/timing.json")
    val = read(run / "heldout/common-validation.json")
    models = {k: read(run / path / "train/metrics.json") for k, path in (("C","vla"), ("D","smol"))}
    if len({cnn["index_sha256"], val["manifest_sha256"], *(m["manifest_sha256"] for m in models.values())}) != 1:
        raise ValueError("Data manifests differ")
    training = {
        "B": {
            **btime, "train_rows": cnn["train_transitions"], "val_rows": cnn["val_transitions"],
            "epochs": cnn["epochs"], "batch_size": cnn["batch_size"],
            "history": [{"epoch": d["epoch"], "train_loss": d["train_loss"],
                         "val_weighted_mse": d["val"]["weighted_mse"]} for d in cnn["history"]],
            "resources": resource_interval(monitor, btime["started_utc"], btime["finished_utc"]),
        },
    }
    common = {k: val[k] for k in ("A", "B")}
    isolated = {}
    for label, model in models.items():
        training[label] = {k: model[k] for k in ("train_rows", "val_rows", "best_step", "batch_size",
                           "trainable_params", "total_params", "training_started_utc", "training_finished_utc",
                           "unique_train_rows_seen", "prompt")}
        start, end = model["training_started_utc"], model["training_finished_utc"]
        training[label].update(
            performed_updates=model["history"][-1]["step"],
            wall_s=(datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds(),
            resources=resource_interval(monitor, start, end),
            validations=[{k: x for k, x in r.items() if k != "examples"} for r in model["validations"]],
        )
        common[label] = next(r for r in training[label]["validations"] if r["step"] == model["best_step"])
        profile = read(run / {"C": "vla", "D": "smol"}[label] / "standalone.json")
        isolated[label] = {k: profile[k] for k in (
            "policy_load_s", "cold_first_call_ms", "warm_all", "warm_replan", "warm_cached",
            "idle_device_mib", "max_device_mib", "peak_device_delta_mib",
            "peak_compute_process_mib", "memory_samples", "memory_poll_interval_s_approx",
            "bundle_inventory_sha256", "image_id",
        )}
        training[label]["trainer_sha256"] = model["trainer_sha256"]
        training[label]["checkpoint_selection"] = model["selection"]
    sessions = {label: read(run / "evaluations" / label / "summary.json") for label in ("A", "B", "C", "D")}
    for label, s in sessions.items():
        if (s["seed"], s["sim_seconds"], s["rows"], s["actions"]) != (42, 73, 1461, 1460):
            raise ValueError(f"Incorrect horizon for {label}")
        if not s["matches_A_spawn"]:
            raise ValueError("Mismatched spawn")
        if label != "A":
            folder = run / "evaluations" / label
            launch, perf = read(folder / "launch.json"), read(folder / "performance.json")
            s["runtime"] = {
                "policy_manifest_sha256": launch["policy_manifest_sha256"],
                "runner_sha256": launch["simulator_entry_sha256"],
                "image_id": launch["image_id"], "start_utc": launch["started_utc"],
                "end_utc": perf["completed_utc"], "wall_s": perf["command_wall_s"],
                "sampled": perf["sampled"], "sample_interval": perf["sample_interval"],
            }
    bundles = {}
    for label, receipt in (("C", "vla/zip-verification.json"), ("D", "smol/bundle-receipt.json")):
        packed = read(run / receipt)
        bundles[label] = {"zip_sha256": packed["sha256"], "zip_bytes": packed["bytes"],
                          "bundle_inventory_sha256": isolated[label]["bundle_inventory_sha256"]}
    report = dict(data_manifest_sha256=val["manifest_sha256"], training=training,
                  common_validation=common, evaluations=sessions, isolated_policy_profiles=isolated,
                  archived_vla_bundles=bundles)
    out.write_text(json.dumps(report, indent=2, allow_nan=False)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    export(args.run, args.out)
