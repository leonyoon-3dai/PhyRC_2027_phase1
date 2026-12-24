"""Verify the A041/B053 snapshot without starting any service.

Use --root to check a restored archive before installing the simulator.
Run without arguments from the new server with CP3 and Docker prepared.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from rsi50 import prepare_cp3


CP3 = "2d949c3addc9c224342bf4b9cafbf164d4dcc4cb"
IMAGE = "sha256:e29bb5bd2a8b9ea2cdda31597ae8bb1a03f79f599dc67b35c285079535a69051"
READY = "582ba68badf23cbf80b461d3f44293382edb9ee2273ecc1aef94380c8208e329"
ROOT_TRACE = "01ac4897162360097bfa2c163bc2f334dbe9727d8b2c42f96dbcf176da205f46"
LANES = {
    "A": (41, 27, "a3fb85851ef85b45a5aea357b13ef8e46ff37ae63b23420137b268991994d0e9",
          "3ccd790bd02159de6bdbe5347bb5f9dca5073c13f080b3c010729d0a9265f375"),
    "B": (53, 89, "d7f3543a745b15ecd53a627f9cc4607e5a3af05618cd547d4744922d067df00b",
          "0d9f12c9526d80e5fcefa86f261ec2861ae95a69c9f2181e55e0f5de164cbbf6"),
}


def require(test, message):
    if not test:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify(path, expected):
    require(path.is_file() and not path.is_symlink(), f"Missing or indirect file {path}")
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(block)
    require(h.hexdigest() == expected, f"Digest mismatch {path}")


def check_package(base):
    code = base / "code-v31"
    verify(code / "READY", READY)
    pin = read(code / "READY")
    require(pin["series"] == "ab-20261222", "Unexpected deployment series")
    for name, digest in pin["sha"].items():
        verify(code / name, digest)
    print(f"OK  {len(pin['sha'])} sealed v31 files")


def check_lane(base, lane):
    parent, tick, plan_sha, trace_sha = LANES[lane]
    where = base if lane == "A" else base / "parallel"
    project = where / lane
    for flag in ("STOP", "pid", "now.json"):
        require(not (where / flag).exists(), f"Inspect existing service state {where / flag}")
    jobs = where / "runs"
    ids = [int(p.name) for p in jobs.iterdir() if p.name.isdecimal() and p.is_dir()]
    require(sorted(ids) == list(range(1, parent + 1)), f"{lane} requires a snapshot ending at {parent}")
    job = jobs / f"{parent:06d}"
    require((job / "closed.json").is_file() and not any((job / f).exists() for f in
            ("runtime-fault.json", "error.json", "quarantine.json")), f"Unready parent {job}")
    verify(where / "next.json", plan_sha)
    plan = read(where / "next.json")
    source = plan["source"]
    run = source["run"]
    require((source["id"], source["at"]) == (parent, tick) and
            plan["lessons"][0]["direct_release"] == [parent + 1, parent, tick] and
            source in read(job / "checkpoints.json"), f"Wrong origin for {lane}")
    verdict = read(job / "verified.json")
    require(verdict["valid"] and verdict["closed_valid"] and verdict["trace"] == trace_sha and
            verdict["run"] == run, f"Unverified parent {job}")
    for key, name in (("launch", "launch.json"), ("commands", "commands.jsonl"), ("decisions", "decisions.jsonl")):
        verify(job / name, verdict[key])
    m = read(job / "launch.json")
    require((m["cp3"], m["image"], m["seed"], m["friction"], m["lane"], m["run"]) ==
            (CP3, IMAGE, 18207, 0.5, lane, run), f"CP3 manifest mismatch {job}")
    output = project / "output/rsi50"
    slot = output / run / "slots" / str(tick)
    verify(slot / "receipt.json", source["digest"])
    r = read(slot / "receipt.json")
    require((r["cp3"], r["parent"], r["step"], r["observation_sha256"]) ==
            (CP3, run, tick, source["frame"]), f"Invalid receipt {slot}")
    verify(slot / "slot_wrist.npz", r["slot_sha256"])
    for key, expected in ((run, trace_sha), (source["root"], ROOT_TRACE)):
        path = output / key / "result/rgbd.hdf5"
        verify(path, expected)
    print(f"OK  {lane}{parent:03d}@{tick} physical slot, traces and plan for {lane}{parent + 1:03d}")
    return project


def offline_checks(root):
    base = root / "data/phyrc-ultra-ab"
    check_package(base)
    return [check_lane(base, lane) for lane in LANES]


def run(*args, cwd=None, timeout=120, env=None):
    proc = subprocess.run(args, cwd=cwd, env=env, text=True, stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=timeout)
    require(proc.returncode == 0, f"{args[0]} failed in {cwd or Path.cwd()} {proc.stderr.strip()[:300]}")
    return proc.stdout.strip()


def live_checks(base, projects):
    package = base / "code-v31"
    for project in projects:
        prepare_cp3.verify(project)
    require(shutil.disk_usage(base).free >= 16 * 1024**3, "Runner requires 16 GiB free")
    require(run("docker", "image", "inspect", "--format", "{{.Id}}", IMAGE) == IMAGE,
            "Load the pinned CP3 Docker archive")
    require(run("nvidia-smi", "--query-gpu=name", "--format=csv,noheader"), "No NVIDIA GPU")
    print("OK  Docker image and host GPU detected")
    # Run only pure package checks in distinct interpreter processes. Imports bind
    # the lane at startup. No policy, service or simulator is launched.
    check = """
import os
from rsi50 import ab_launch, astra, common, elbow_launch, runner
ab_launch.check()
if common.LANE == 'A':
    astra.preflight()
plan = common.read(common.BASE/'next.json')
slot = plan['source']
child = common.RUNS / ('%06d' % (slot['id'] + 1))
if elbow_launch.direct_initial(child,common.LANE) != plan:
    raise ValueError('Pinned plan rejected by the restored v31 package')
runner.validated(slot)
"""
    for lane in LANES:
        env = dict(os.environ, PHYRC_ULTRA_AB="1", PHYRC_LANE=lane, PHYRC_WRIST_PLAN="08",
                   PHYRC_STRATEGY="09", OPENBLAS_NUM_THREADS="1", PYTHONPATH=str(package),
                   PYTHONDONTWRITEBYTECODE="1")
        run(sys.executable, "-B", "-c", check, cwd=package, env=env)
        print(f"OK  {lane} v31 validator and plan")
    print("Preflight passed. No services started. Recheck each restored observation before moving.")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, help="Offline snapshot directory containing data/ and home/")
    args = cli.parse_args()
    root = args.root or Path("/")
    projects = offline_checks(root)
    if args.root:
        print("Static checks passed. No Docker, credential or service checks performed.")
    else:
        live_checks(root / "data/phyrc-ultra-ab", projects)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError) as exc:
        sys.exit(f"CHECK FAILED  {exc}")
