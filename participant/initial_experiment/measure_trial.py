"""Export quantitative evidence after a completed CP3 trial. Never import from a policy."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image

from participant.table_pickup_pilot.eval_records import OFFICIAL_SHA, digest, durations
from participant.table_pickup_pilot.eval_visibility import blue_patch


def measure(folder, official):
    launch = json.loads((folder / "launch.json").read_bytes())
    result = folder / "result"
    report_file, = result.glob("episodes/*/result.json")
    report = json.loads(report_file.read_bytes())
    meta = report["metadata"]
    if (not report["valid"] or meta["source_commit"] != OFFICIAL_SHA or meta["seed"] != launch["seed"]
            or launch["steps"] != 1200 or launch["prefix_sha256"] != meta.get("prefix_sha256")):
        raise ValueError("A valid matching fixed-horizon trial is required")
    samples = [json.loads(line) for line in report_file.with_name("samples.jsonl").read_bytes().splitlines()]
    if len(samples) != 1201 or not np.allclose([s["time_s"] for s in samples], np.arange(1201) / 20,
                                                  rtol=0, atol=1e-7):
        raise ValueError("Missing measurement boundaries")
    sys.path.insert(0, str(official.resolve() / "src/PhyRC_Sim"))
    from Policy.state import rotation
    with np.load(result / "actions.npz", allow_pickle=False) as trace:
        base, grasp = trace["base_pose_world"], trace["grasp_pose_base"]
        latency = trace["inference_s"]
        if base.shape != (1201, 2, 7) or grasp.shape != (1201, 2, 7) or latency.shape != (1200,):
            raise ValueError("Incomplete pose or latency trace")
        xyz = np.array([[b[:3] + rotation(b[3:]) @ g[:3] for b, g in zip(br, gr)]
                        for br, gr in zip(base, grasp)])
    target = meta["garment_spawn"]
    center, half = np.array(target["table_center_world_m"]), np.array(target["table_size_m"]) / 2
    dxy = np.linalg.norm(np.maximum(abs(xyz[:, :, :2] - center[:2]) - half[:2], 0), axis=-1)
    dz = xyz[:, :, 2] - (center[2] + half[2])
    approach = ((dxy <= 0.20) & (abs(dz) <= 0.20)).any(axis=1)
    first = np.flatnonzero(approach)
    frames = sorted((result / "frames").glob("*.jpg"))
    if [int(f.stem) for f in frames] != list(range(0, 1201, 4)):
        raise ValueError("Missing 5 Hz camera observations")
    wrist = []
    for path in frames:
        with Image.open(path) as im:
            image = np.array(im.convert("RGB"))
        wrist.append(any(blue_patch(image[:, i*256:(i+1)*256])[0] for i in (1, 2)))
    sides = ("left", "right")
    def count_wrists(s):
        return sum(s["wrist_in_sleeve"][side] for side in sides)
    output = dict(
        run=launch["run"], condition=launch["condition"], model=launch["model"], stage=launch["stage"],
        seed=launch["seed"], prefix_sha256=launch["prefix_sha256"], result_sha256=digest(report_file),
        spawn_sha256=hashlib.sha256(json.dumps([meta["human_spawn"], meta["garment_spawn"]],
                                               sort_keys=True).encode()).hexdigest(),
        sim_s=60.0, inference_total_s=float(sum(latency)), inference_p95_s=float(np.quantile(latency, .95)),
        official_raw_points=report["result"]["raw_points"], official_success=report["result"]["success"],
        first_in_reach_s=float(first[0]/20) if len(first) else None,
        any_wrist_blue_boundaries=sum(wrist), video_boundaries=len(frames),
        attached_grippers=sum(any(s["pickup_diagnostics"][i]["attached"] for s in samples) for i in (0, 1)),
        simultaneous_hold=durations(samples, lambda s: all(s["gripper_holding"])),
        simultaneous_lift=durations(samples, lambda s: all(s["gripper_holding"]) and all(s["gripper_lifted"])),
        wrists_ever_simultaneously=max(map(count_wrists, samples)), wrists_at_end=count_wrists(samples[-1]),
        upper_arm_coverage_end=samples[-1]["upper_arm_sleeve_covered"],
        evidence_note="Visibility proxy and reach are separate. Verify garment identity, distinct grasp sites, flip and elbow contact in the independent review.",
    )
    return output


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--official", required=True, type=Path)
    args = cli.parse_args()
    print(json.dumps(measure(args.folder, args.official), indent=2, allow_nan=False))
