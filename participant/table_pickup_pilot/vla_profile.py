"""Measure the isolated trained C policy with real public RGB/state on the official runtime."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace


def worker():
    # Normally enabled by Isaac startup. Standalone profiling loads the same in-image Torch.
    sys.path.append("/isaac-sim/extsDeprecated/omni.isaac.ml_archive/pip_prebundle")
    import numpy as np

    folder = Path("/policy")
    spec = importlib.util.spec_from_file_location("phyrc_submitted_policy", folder / "policy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with np.load("/input/public.npz", allow_pickle=False) as data:
        observations = [{key: data[key][row] for key in data.files} for row in range(len(data["rgb"]))]
    start = time.perf_counter()
    agent = module.load_policy(None, None, SimpleNamespace(shape=(2, 9)))
    import jax

    device = jax.devices()[0]
    if device.platform != "gpu":
        raise RuntimeError(f"Expected GPU inference; got {device}")
    # Include loading completion and any asynchronous restore copies.
    jax.effects_barrier()
    load_s = time.perf_counter() - start
    agent.reset()
    timings = []
    for i in range(102):
        t = time.perf_counter()
        action = agent(observations[i % len(observations)])
        timings.append((time.perf_counter() - t) * 1000)
        if (
            action.shape != (2, 9)
            or action.dtype != np.float32
            or not np.isfinite(action).all()
            or (np.abs(action) > 1).any()
        ):
            raise ValueError("Invalid isolated action")

    def summarize(values):
        return dict(
            n=len(values),
            mean_ms=np.mean(values),
            p50_ms=np.median(values),
            p95_ms=np.percentile(values, 95),
            max_ms=np.max(values),
        )

    print(
        json.dumps(
            dict(
                policy_load_s=load_s,
                cold_first_call_ms=timings[0],
                second_call_cached_ms=timings[1],
                warm_all=summarize(timings[2:]),
                warm_replan=summarize(timings[2::2]),
                warm_cached=summarize(timings[3::2]),
                gpu=device.device_kind,
                jax=jax.__version__,
                allocator=device.memory_stats(),
                valid_actions=len(timings),
            )
        ),
        flush=True,
    )


def host(args):
    import h5py
    import numpy as np

    manifest = json.loads(args.manifest.read_bytes())
    clip = next(r for r in manifest["episodes"] if r["split"] == "val" and r["source"].startswith("studio-"))
    source = args.studio / clip["source_path"]
    rows = [clip["source_start"], clip["source_start"] + clip["transitions"] // 2, clip["source_stop"] - 1]
    expected = json.loads((args.bundle / "SHA256.json").read_bytes())
    for name, checksum in expected.items():
        with (args.bundle / name).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != checksum:
                raise ValueError(f"Profile bundle file differs: {name}")

    def smi(query):
        return subprocess.check_output(
            ["nvidia-smi", query, "--format=csv,noheader,nounits"], text=True
        ).strip()

    idle = smi("--query-compute-apps=pid")
    if idle:
        raise RuntimeError(f"Isolated GPU check needs a free device, found {idle}")
    base_mib = float(smi("--query-gpu=memory.used").splitlines()[0])
    dev_samples = []
    proc_samples = []
    args.output.parent.mkdir(parents=True, exist_ok=True)
    image = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", args.image], text=True
    ).strip()
    with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
        tmp = Path(tmp).resolve()
        with h5py.File(source, "r") as f:
            obs = f["data/demo_0/obs"]
            fields = {
                key: obs[key][rows]
                for key in (
                    "joint_position",
                    "gripper_close_command",
                    "fingertip_origin_distance",
                    "previous_action",
                )
            }
            views = ("overview", "robot_0_wrist", "robot_1_wrist", "robot_0_head", "robot_1_head")
            fields["rgb"] = np.stack([obs[key + "_rgb"][rows] for key in views], axis=1)
            np.savez(tmp / "public.npz", **fields)
        # The local private source bundle stays owner-only. Read it as root on a read-only mount.
        cmd = [
            "docker",
            "run",
            "--rm",
            "--user",
            "0",
            "--gpus",
            "all",
            "--network",
            "none",
            "-e",
            "OMP_NUM_THREADS=1",
            "-e",
            "JAX_PLATFORMS=cuda",
            "-e",
            "HOME=/tmp",
            "--mount",
            f"type=bind,source={args.bundle.resolve()},target=/policy,readonly",
            "--mount",
            f"type=bind,source={tmp},target=/input,readonly",
            "--mount",
            f"type=bind,source={Path(__file__).resolve()},target=/probe.py,readonly",
            image,
            "/probe.py",
            "--worker",
        ]
        with (tmp / "runtime.log").open("w") as log:
            process = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
            while process.poll() is None:
                dev_samples.append(float(smi("--query-gpu=memory.used").splitlines()[0]))
                proc = smi("--query-compute-apps=used_memory")
                if proc:
                    proc_samples.append(sum(float(v) for v in proc.splitlines()))
                time.sleep(0.4)
        lines = (tmp / "runtime.log").read_text().splitlines()
        if process.returncode:
            raise RuntimeError("\n".join(lines[-18:]))
        stats = json.loads(
            next(line for line in reversed(lines) if line.startswith("{") and "cold_first_call_ms" in line)
        )
    stats.update(
        image_id=image,
        episode=clip["id"],
        source_rows=rows,
        container_user="root",
        mode="offline policy alone, official image with bundled ML extension enabled, no Isaac scene",
        bundle_inventory_sha256=hashlib.sha256((args.bundle / "SHA256.json").read_bytes()).hexdigest(),
        idle_device_mib=base_mib,
        max_device_mib=max(dev_samples),
        peak_device_delta_mib=max(dev_samples) - base_mib,
        peak_compute_process_mib=max(proc_samples, default=None),
        memory_samples=len(dev_samples),
        memory_poll_interval_s_approx=0.5,
    )
    with args.output.open("x") as f:
        json.dump(stats, f, indent=2, allow_nan=False)
        f.write("\n")
    print(json.dumps(stats, allow_nan=False))


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        worker()
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        for arg in ("bundle", "studio", "manifest", "output"):
            parser.add_argument("--" + arg, type=Path, required=True)
        parser.add_argument("--image", required=True)
        host(parser.parse_args())
