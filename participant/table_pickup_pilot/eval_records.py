"""Validate and independently score the matched 73-second CP3 pilot traces."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

OFFICIAL_SHA = "2d949c3addc9c224342bf4b9cafbf164d4dcc4cb"
# Canonical JSON digest of A's two supervisor-side seed-42 placement records.
BASELINE_SPAWN_SHA = "e763f8ecba2187703c7cdcc9886f38767e4eaaad3d9aaca739faa72ba1c2b10a"
BASELINE_RECEIPT = Path(__file__).resolve().parents[2] / "output/bc-001/bc_900s_12d7853d05/completion.json"
STEPS = 1460
SEED = 42


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def save(path, obj):
    with path.open("x") as stream:
        json.dump(obj, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")


def durations(samples, predicate):
    first, start, longest = None, None, 0.0
    for sample in samples:
        t = sample["time_s"]
        if predicate(sample):
            if start is None:
                start = t
                if first is None:
                    first = t
            longest = max(longest, t - start)
        else:
            start = None
    return dict(first_s=first, longest_s=round(longest, 5))


def record(result_dir, dest, label, official, baseline_receipt=BASELINE_RECEIPT):
    import subprocess

    if (
        subprocess.check_output(["git", "-C", str(official), "rev-parse", "HEAD"], text=True).strip()
        != OFFICIAL_SHA
    ):
        raise ValueError("Wrong scoring checkout")
    sys.path.insert(0, str(official / "src/PhyRC_Sim"))
    from Policy.evaluation import evaluate_submissions

    (result_file,) = result_dir.glob("episodes/*/result.json")
    trace_file = result_file.with_name("samples.jsonl")
    result = read(result_file)
    meta = result["metadata"]
    if (
        not result["valid"]
        or meta["seed"] != SEED
        or meta["source_commit"] != OFFICIAL_SHA
        or meta["profile"] != "actor_rgbd"
    ):
        raise ValueError("Invalid run, seed or source")
    all_rows = trace_file.read_bytes().splitlines(keepends=True)
    if label == "A":
        receipt = read(baseline_receipt)
        if (
            digest(result_file) != receipt["official_result_sha256"]
            or len(all_rows) != receipt["logged_samples"]
        ):
            raise ValueError("Baseline source mismatch")
        (measurements,) = result_dir.glob("summary_*/measurements.json")
        if digest(measurements) != receipt["official_measurements_sha256"]:
            raise ValueError("Baseline measurements changed")
        evidence = read(measurements)["submissions"][0]["episodes"][0]
        if evidence["seed"] != SEED or evidence["samples"][: STEPS + 1] != [
            json.loads(r) for r in all_rows[: STEPS + 1]
        ]:
            raise ValueError("Source prefix differs")
    elif len(all_rows) != STEPS + 1 or result["reason"] != "fixed_1460_action_horizon":
        raise ValueError("Incomplete pilot")
    rows = all_rows[: STEPS + 1]
    samples = [json.loads(r) for r in rows]
    if len(rows) != STEPS + 1 or any(
        s["physics_tick"] != i * 12 or abs(s["time_s"] - i / 20) > 1e-8 for i, s in enumerate(samples)
    ):
        raise ValueError("Expected initial state plus every 20 Hz measurement through 73 s")
    scores = evaluate_submissions(
        dict(
            schema_version="phase1-measurements-v7",
            submissions=[dict(submission_id=label, episodes=[dict(seed=SEED, samples=samples)])],
        )
    )
    episode = scores["submissions"][0]["episodes"][0]
    if label != "A":
        for key in ("raw_points", "breakdown", "success", "elapsed_episode_time_s", "sample_count"):
            if episode[key] != result["result"][key]:
                raise ValueError("Live and post-hoc scoring disagree: " + key)
    summary = dict(
        condition=label,
        seed=SEED,
        actions=STEPS,
        rows=len(samples),
        sim_seconds=73,
        official_commit=OFFICIAL_SHA,
        source_type="verified full-run prefix" if label == "A" else "fresh fixed-horizon rollout",
        source_result_sha256=digest(result_file),
        trace_sha256=hashlib.sha256(b"".join(rows)).hexdigest(),
        policy_sha256=meta["policy_sha256"],
        checkpoint_sha256=meta["checkpoint_sha256"],
        raw_points=episode["raw_points"],
        success=episode["success"],
        breakdown=episode["breakdown"],
        milestone_times_s=episode["milestone_times_s"],
        first_garment_manikin_contact_s=samples[-1]["first_contact_time_s"],
        robots=[],
    )
    summary["spawn_sha256"] = hashlib.sha256(
        json.dumps([meta["human_spawn"], meta["garment_spawn"]], sort_keys=True).encode()
    ).hexdigest()
    if summary["spawn_sha256"] != BASELINE_SPAWN_SHA:
        raise ValueError("Human or garment placement differs from the verified BC-001 prefix")
    summary["matches_A_spawn"] = True
    summary["both_healthy_hold"] = durations(samples, lambda s: all(s["gripper_holding"]))
    summary["both_qualifying_lift"] = durations(
        samples, lambda s: all(s["gripper_holding"]) and all(s["gripper_lifted"])
    )
    for i in range(2):
        summary["robots"].append(
            dict(
                robot=i,
                attachment=durations(samples, lambda s: s["pickup_diagnostics"][i]["attached"]),
                healthy_hold=durations(samples, lambda s: s["gripper_holding"][i]),
                qualifying_lift=durations(
                    samples, lambda s: s["gripper_lifted"][i] and s["gripper_holding"][i]
                ),
                max_held_anchor_rise_m=max(
                    (
                        s["pickup_diagnostics"][i]["anchor_median_rise_m"]
                        for s in samples
                        if s["pickup_diagnostics"][i]["attached"]
                    ),
                    default=None,
                ),
            )
        )
    if label != "A":
        import numpy as np

        with np.load(result_dir / "actions.npz") as raw:
            if raw["actions"].shape != (STEPS, 2, 9) or raw["inference_s"].shape != (STEPS,):
                raise ValueError("Actions or latencies do not cover the full trace")
            actions = raw["actions"]
            summary["nonzero_actions"] = int(np.any(actions != 0, axis=(1, 2)).sum())
            for robot, details in enumerate(summary["robots"]):
                intent = actions[:, robot, 8]
                base_xy = raw["base_pose_world"][:, robot, :2]
                previous_closed = raw["gripper_close_command"][:-1, robot, 0].astype(bool)
                opening = intent < -0.5
                closing = intent > 0.5
                details.update(
                    open_command_steps=int(opening.sum()),
                    close_command_steps=int(closing.sum()),
                    requested_close_transitions=int(np.count_nonzero(closing & ~previous_closed)),
                    requested_open_transitions=int(np.count_nonzero(opening & previous_closed)),
                    base_path_length_m=float(np.linalg.norm(np.diff(base_xy, axis=0), axis=1).sum()),
                    base_net_displacement_m=float(np.linalg.norm(base_xy[-1] - base_xy[0])),
                )
            summary["first_call_ms"] = float(raw["inference_s"][0] * 1000)
            summary["median_inference_ms"] = float(np.median(raw["inference_s"]) * 1000)
            summary["sim_plus_inference_s"] = 73.0 + float(raw["inference_s"].sum())
            summary["mean_inference_ms"] = float(np.mean(raw["inference_s"]) * 1000)
            summary["p95_inference_ms"] = float(np.quantile(raw["inference_s"], 0.95) * 1000)
        summary.update(read(result_dir / "timing.json"))
    dest.mkdir(exist_ok=True, parents=True)
    with (dest / "samples.jsonl").open("xb") as trace_output:
        trace_output.write(b"".join(rows))
    save(dest / "scores.json", scores)
    save(dest / "summary.json", summary)
    print(f"{label}: 73 s, {len(rows)} rows, {episode['raw_points']}/50", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("condition", choices=["A", "B", "C", "D"])
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--dest", type=Path, required=True)
    parser.add_argument("--official", type=Path, required=True)
    parser.add_argument("--baseline-receipt", type=Path, default=BASELINE_RECEIPT)
    args = parser.parse_args()
    record(args.source, args.dest.resolve(), args.condition, args.official.resolve(), args.baseline_receipt)
