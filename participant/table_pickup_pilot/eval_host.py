"""Stage an offline policy, execute one pilot, sample resources and encode the public recording."""

import argparse
import csv
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import time
from datetime import datetime, timezone
from uuid import uuid4

import psutil

if __package__:
    from .eval_media import render
    from .eval_records import record, save, digest, OFFICIAL_SHA
else:
    from eval_media import render
    from eval_records import record, save, digest, OFFICIAL_SHA

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def run(*args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs).strip()


def tree_manifest(folder):
    return {
        str(path.relative_to(folder)): digest(path) for path in sorted(folder.rglob("*")) if path.is_file()
    }


def resources(container):
    row = {
        "utc": datetime.now(timezone.utc).isoformat(),
        "host_cpu_pct": psutil.cpu_percent(),
        "host_ram_used_gib": (psutil.virtual_memory().total - psutil.virtual_memory().available) / 2**30,
    }
    values = (
        run(
            "nvidia-smi",
            "--query-gpu=utilization.gpu,memory.used,power.draw",
            "--format=csv,noheader,nounits",
        )
        .splitlines()[0]
        .split(",")
    )
    row.update(gpu_pct=float(values[0]), gpu_vram_mib=float(values[1]), gpu_power_w=float(values[2]))
    if container:
        # Docker CPU is percent of one logical core and can exceed 100. Linux Docker memory
        # excludes inactive file cache; retain Docker units alongside normalized MiB.
        try:
            stats = json.loads(
                run(
                    "docker",
                    "stats",
                    "--no-stream",
                    "--format",
                    "{{json .}}",
                    container,
                    stderr=subprocess.DEVNULL,
                )
            )
            used = stats["MemUsage"].split("/")[0].strip()
            for unit, factor in [("GiB", 1024), ("MiB", 1), ("KiB", 1 / 1024), ("B", 1 / 2**20)]:
                if used.endswith(unit):
                    row["container_ram_mib"] = float(used[: -len(unit)]) * factor
                    break
            row["container_cpu_pct"] = float(stats["CPUPerc"].strip("%"))
        except (subprocess.CalledProcessError, ValueError, KeyError):
            pass
    return row


def evaluate(label, official, adapter, checkpoint, bundle_dir, image, output, media):
    if run("git", "-C", str(official), "rev-parse", "HEAD") != OFFICIAL_SHA or run(
        "git", "-C", str(official), "status", "--porcelain", "--untracked-files=no"
    ):
        raise ValueError("Use the clean official checkpoint-3 checkout")
    ident = f"table_{label.lower()}_{uuid4().hex[:10]}"
    project = official / "participant" / ident
    policy = project / "bundle"
    staged = official / "output/evaluation" / ident
    output.mkdir(exist_ok=False, parents=True)
    project.mkdir()
    policy.mkdir()
    if bundle_dir:
        subprocess.run(["cp", "-aL", "--reflink=auto", str(bundle_dir) + "/.", str(policy)], check=True)
    shutil.copyfile(adapter, policy / "policy.py")
    if checkpoint:
        target = policy / "checkpoint.pt"
        shutil.copyfile(checkpoint, target)
    shutil.copyfile(HERE / "eval_isaac.py", project / "eval_isaac.py")
    for path in [project, policy, *project.rglob("*")]:
        path.chmod(path.stat().st_mode | (0o050 if path.is_dir() else 0o040))
    shutil.copyfile(project / "eval_isaac.py", output / "eval_isaac.py")
    manifest = tree_manifest(policy)
    save(output / "policy-manifest.json", manifest)
    cmd = [
        "./run.sh",
        "python",
        f"/project/participant/{ident}/eval_isaac.py",
        "--bundle",
        f"/project/participant/{ident}/bundle",
        "--output",
        f"/output/evaluation/{ident}",
    ]
    if checkpoint:
        cmd.extend(["--checkpoint", f"/project/participant/{ident}/bundle/checkpoint.pt"])
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            ("STRETCH4_", "HUMAN_", "BOX_", "ROBOT_", "ROBOT1_", "ROBOT2_", "GARMENT_X_OFFSETS", "PHYRC_")
        )
    }
    env["PHYRC_IMAGE"] = image
    image_id = run("docker", "image", "inspect", "--format", "{{.Id}}", image)
    save(
        output / "launch.json",
        dict(
            command=cmd,
            official=str(official),
            source_commit=OFFICIAL_SHA,
            image=image,
            image_id=image_id,
            simulator_entry_sha256=digest(project / "eval_isaac.py"),
            policy_manifest_sha256=digest(output / "policy-manifest.json"),
            host_cpu=psutil.cpu_count(),
            host_ram_gib=psutil.virtual_memory().total / 2**30,
            gpu=run("nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"),
            started_utc=datetime.now(timezone.utc).isoformat(),
            official_output=str(staged),
        ),
    )
    samples = []
    started = time.perf_counter()
    container = None
    with (output / "runner.log").open("x") as log, (output / "resources.csv").open("x") as csv_file:
        fields = (
            "utc",
            "host_cpu_pct",
            "host_ram_used_gib",
            "gpu_pct",
            "gpu_vram_mib",
            "gpu_power_w",
            "container_cpu_pct",
            "container_ram_mib",
        )
        writer = csv.DictWriter(csv_file, fieldnames=fields)
        writer.writeheader()
        proc = subprocess.Popen(cmd, cwd=official, env=env, stdout=log, stderr=subprocess.STDOUT)
        while proc.poll() is None:
            if not container:
                for cid in run(
                    "docker", "ps", "--filter", "label=phyrc.project=PhyRC_2027", "--format", "{{.ID}}"
                ).splitlines():
                    try:
                        if cmd[2] in json.loads(
                            run("docker", "inspect", "--format", "{{json .Args}}", cid)
                        ):
                            container = cid
                            break
                    except subprocess.CalledProcessError:
                        pass
            sample = resources(container)
            writer.writerow(sample)
            samples.append(sample)
            csv_file.flush()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                pass
        if proc.returncode:
            raise RuntimeError(f"Simulator exited {proc.returncode}: see {log.name}")
    wall = time.perf_counter() - started
    peaks = {}
    for key in fields[1:]:
        values = [row[key] for row in samples if key in row]
        if values:
            peaks[key] = dict(max=max(values), mean=statistics.fmean(values), n=len(values))
    if not container or "container_ram_mib" not in peaks:
        raise RuntimeError("Missing container resource measurements")
    save(
        output / "performance.json",
        dict(
            command_wall_s=wall,
            container_id=container,
            sampled=peaks,
            sample_interval="approximately 5 s including docker stats",
            completed_utc=datetime.now(timezone.utc).isoformat(),
        ),
    )
    if tree_manifest(policy) != manifest:
        raise RuntimeError("Policy tree mutated")
    record(staged, output, label, official)
    shutil.copyfile(staged / "actions.npz", output / "actions.npz")
    summary = json.loads((output / "summary.json").read_bytes())
    observed = [
        r["attachment"]["first_s"] for r in summary["robots"] if r["attachment"]["first_s"] is not None
    ]
    render(staged / "frames", media, label, min(observed, default=73.0))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("condition", choices=["B", "C", "D"])
    p.add_argument("--official", type=Path, required=True)
    p.add_argument("--adapter", type=Path, required=True)
    p.add_argument("--checkpoint", type=Path)
    p.add_argument("--bundle-dir", type=Path)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--media", type=Path, default=ROOT / "docs/table-pickup-pilot/media")
    p.add_argument("--image", default="phyrc-2027:isaac-6.0.1")
    a = p.parse_args()
    evaluate(
        a.condition,
        a.official.resolve(),
        a.adapter,
        a.checkpoint,
        a.bundle_dir,
        a.image,
        a.output.resolve(),
        a.media.resolve(),
    )
