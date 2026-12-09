"""Probe the frozen policy under a read-only bundle and record per-action and replan latency."""

import argparse
import hashlib
import importlib.util
import json
import subprocess
import time
from pathlib import Path

import h5py
import numpy as np


def prep(manifest, studio, destination):
    records = json.loads(manifest.read_bytes())["episodes"]
    (rec,) = [r for r in records if r["split"] == "val"]
    rows = [
        rec["source_start"],
        (rec["source_start"] + rec["source_stop"]) // 2,
        rec["source_stop"] - 1,
    ]
    keys = [
        "joint_position",
        "fingertip_origin_distance",
        "gripper_close_command",
        "previous_action",
    ]
    cameras = [
        "overview",
        "robot_0_wrist",
        "robot_1_wrist",
        "robot_0_head",
        "robot_1_head",
    ]
    from participant.table_pickup_pilot.smol_policy import observation

    with (
        h5py.File(studio / rec["source_path"]) as f,
        h5py.File(manifest.parent / rec["path"]) as compact,
    ):
        source = f["data/demo_0/obs"]
        sample = {k: source[k][rows] for k in keys}
        sample["rgb"] = np.stack([source[k + "_rgb"][rows] for k in cameras], axis=1)
        for i, raw in enumerate(rows):
            images, state = observation({k: x[i] for k, x in sample.items()})
            row = raw - rec["source_start"]
            if not np.array_equal(
                compact["rgb"][row, :3], images
            ) or not np.array_equal(compact["state32"][row], state):
                raise ValueError(f"Train/deploy input mismatch at {row}")
        np.savez_compressed(destination, **sample)
    print(
        json.dumps(
            {
                "source": rec["id"],
                "checked_source_rows": rows,
                "rgb_views": 3,
                "state_dim": 32,
                "packed_runtime_equals_compact": True,
            }
        )
    )


def run(bundle, samples, device, count):
    spec = importlib.util.spec_from_file_location(
        "smol_bundle_policy", bundle / "policy.py"
    )
    policy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(policy)
    with np.load(samples) as a:
        observations = [{k: a[k][i] for k in a.files} for i in range(len(a["rgb"]))]
    start = time.perf_counter()
    agent = policy.SmolPolicy(bundle, device=device)
    elapsed = time.perf_counter() - start
    agent.reset()
    timings = []
    outputs = []
    try:
        for i in range(count):
            start = time.perf_counter()
            action = agent(observations[i % len(observations)])
            timings.append((time.perf_counter() - start) * 1000)
            if (
                action.shape != (2, 9)
                or action.dtype != np.float32
                or not np.isfinite(action).all()
                or np.abs(action).max() > 1
            ):
                raise ValueError("Invalid policy inference")
            outputs.append(action.copy())
        agent.reset()
        repeat = agent(observations[0])
        if not np.array_equal(repeat, outputs[0]):
            raise ValueError("Policy reset changed deterministic action")
        agent.child.stdin.write(b"I")
        agent.child.stdin.flush()
        info = json.loads(agent.reply(int.from_bytes(agent.reply(4), "little")))
    finally:
        agent.close()

    def summary(x):
        return {
            "n": len(x),
            "mean_ms": float(np.mean(x)),
            "p50_ms": float(np.median(x)),
            "p95_ms": float(np.percentile(x, 95)),
            "max_ms": float(np.max(x)),
        }

    print(
        json.dumps(
            dict(
                policy_load_s=elapsed,
                cold_first_call_ms=timings[0],
                second_call_cached_ms=timings[1],
                warm_all=summary(timings[2:]),
                warm_replan=summary(timings[2::2]),
                warm_cached=summary(timings[3::2]),
                valid_actions=len(timings),
                reset_repeats_first_action=True,
                first_action=outputs[0].tolist(),
                **info,
            )
        )
    )


def host(bundle, samples, image, output):
    for name, expected in json.loads((bundle / "SHA256.json").read_bytes()).items():
        with (bundle / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError(f"Changed packed file {name}")

    def smi(query):
        return subprocess.check_output(
            ["nvidia-smi", query, "--format=csv,noheader,nounits"], text=True
        ).strip()

    if smi("--query-compute-apps=pid"):
        raise RuntimeError("GPU is occupied for the isolated profile")
    baseline = float(smi("--query-gpu=memory.used"))
    image_id = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", image], text=True
    ).strip()
    cmd = [
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--user",
        "1234",
        "--gpus",
        "all",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,size=256m",
        "--entrypoint",
        "/opt/phyrc-smol/env/bin/python",
        "-e",
        "HOME=/tmp",
        "-e",
        "OMP_NUM_THREADS=2",
        "-v",
        f"{bundle.resolve()}:/bundle:ro",
        "-v",
        f"{Path(__file__).resolve()}:/probe.py:ro",
        "-v",
        f"{samples.resolve()}:/ob.npz:ro",
        image_id,
        "-I",
        "-B",
        "/probe.py",
        "run",
        "--bundle",
        "/bundle",
        "--samples",
        "/ob.npz",
        "--count",
        "22",
    ]
    dev, processes = [], []
    with output.with_suffix(".log").open("x") as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
        while proc.poll() is None:
            dev.append(float(smi("--query-gpu=memory.used")))
            used = smi("--query-compute-apps=used_memory")
            if used:
                processes.append(sum(float(x) for x in used.splitlines()))
            time.sleep(0.4)
    lines = output.with_suffix(".log").read_text().splitlines()
    if proc.returncode:
        raise RuntimeError("\n".join(lines[-18:]))
    stats = json.loads(
        next(l for l in reversed(lines) if l.startswith("{") and "warm_all" in l)
    )
    stats.update(
        image_id=image_id,
        container_user=1234,
        source="studio-c506fee1",
        source_rows=[0, 1000, 1999],
        mode="standalone immutable local worker, no Isaac scene, network disabled, read-only filesystem",
        bundle_inventory_sha256=hashlib.sha256(
            (bundle / "SHA256.json").read_bytes()
        ).hexdigest(),
        idle_device_mib=baseline,
        max_device_mib=max(dev),
        peak_device_delta_mib=max(dev) - baseline,
        peak_compute_process_mib=max(processes, default=None),
        memory_samples=len(dev),
        memory_poll_interval_s_approx=0.5,
    )
    with output.open("x") as f:
        json.dump(stats, f, allow_nan=False, indent=2)
        f.write("\n")
    print(json.dumps(stats))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    for k in ("manifest", "studio", "destination"):
        p.add_argument("--" + k, type=Path, required=True)
    p = sub.add_parser("run")
    p.add_argument("--bundle", type=Path, required=True)
    p.add_argument("--samples", type=Path, required=True)
    p.add_argument("--device", choices=["cpu", "cuda"], default="cuda")
    p.add_argument("--count", type=int, default=22)
    p = sub.add_parser("host")
    for k in ("bundle", "samples", "output"):
        p.add_argument("--" + k, type=Path, required=True)
    p.add_argument("--image", required=True)
    a = vars(parser.parse_args())
    function = {"prepare": prep, "run": run, "host": host}[a.pop("command")]
    function(**a)
