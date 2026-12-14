"""One isolated GPT-6.3 Astra T3 development trial. No training or queue changes."""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
from time import monotonic, sleep
from uuid import uuid4
from zoneinfo import ZoneInfo

import numpy as np

from participant.initial_experiment.clean_host import PRIMARY, ROOT
from participant.initial_experiment.measure_trial import measure
from participant.score_first import astra63
from participant.score_first.check_zip import BASE, CP3, capture, check_source, digest, read


REPO = Path(__file__).resolve().parents[2]
PILOT = REPO / "participant/table_pickup_pilot"
EXAMPLES = astra63.BASE / "examples-A.json"
STARTS = REPO / "docs/initial-experiment/start-states.json"
BASELINE = PRIMARY / "output/initial-runs/initial_A_astra_t3_s18207_6d532fc74847/launch.json"
LANE = "score-first-runs"


def write(path, record):
    with path.open("x") as f:
        json.dump(record, f, allow_nan=False, indent=2)


def prefix_for(seed, prefix=None):
    row, = [r for r in read(STARTS)["atlas_cp3_probes"]
            if r["eligible_development_start"] and (r["task"], r["seed"]) == (3, seed)]
    prefix = prefix or ROOT / "prefixes" / row["prefix_file"]
    expected = astra63.DEV_PREFIXES[seed]
    if (row["cp3"] != CP3 or row["prefix_sha256"] != expected or digest(prefix) != expected):
        raise ValueError("Wrong T3 action prefix for this seed")
    commands = np.load(prefix, allow_pickle=False)
    if (row["interval"] != [0, len(commands)] or commands.shape != (len(commands), 2, 9)
            or commands.dtype != np.float32 or not np.isfinite(commands).all()
            or np.abs(commands).max() > 1):
        raise ValueError("Malformed public action prefix")
    return prefix, len(commands)


def stage(official, seed, probe, binary, prefix):
    check_source(official)
    prefix, count = prefix_for(seed, prefix)
    binary_sha = digest(binary)
    astra63.verify_probe(probe, binary_sha)
    baseline = read(BASELINE)
    image_id = capture(official, "docker", "image", "inspect", "--format", "{{.Id}}", BASE)
    if (baseline["instruction"] != astra63.INSTRUCTION or image_id != baseline["image_id"]
            or baseline["prefix_sha256"] != astra63.DEV_PREFIXES[18207]
            or baseline["examples_sha256"] != digest(EXAMPLES) or digest(EXAMPLES) != astra63.EXAMPLES_SHA256
            or digest(Path(astra63.astra.__file__)) != astra63.HARNESS_SHA256):
        raise ValueError("Mismatch against the original Astra T3 configuration")
    run = f"score_first_A_astra63_t3_s{seed}_{uuid4().hex[:12]}"
    entry = official / "participant" / run
    path = official / "output" / LANE / run
    mount = Path("/output") / LANE / run
    inside = Path("/project/participant") / run
    bundle = entry / "bundle"
    bundle.mkdir(parents=True)
    entry.parent.chmod(entry.parent.stat().st_mode | 0o010)
    (path / "mailbox").mkdir(parents=True)
    path.parent.chmod(0o750)
    path.chmod(0o770)
    (path / "mailbox").chmod(0o770)
    for source in (PILOT / "eval_isaac.py", PILOT / "eval_visibility.py", astra63.BASE / "probe_starts.py"):
        shutil.copyfile(source, entry / source.name)
    shutil.copyfile(prefix, entry / "prefix.npy")
    shutil.copyfile(astra63.BASE / "bridge_policy.py", bundle / "policy.py")
    write(bundle / "bridge.json", {"mailbox": str(mount / "mailbox")})
    for item in (entry, *entry.rglob("*")):
        item.chmod(0o750 if item.is_dir() else 0o640)
    cmd = ["./run.sh", "python", str(inside / "eval_isaac.py"), "--bundle", str(inside / "bundle"),
           "--output", str(mount / "result"), "--steps", "1200", "--seed", str(seed),
           "--instruction", astra63.INSTRUCTION, "--stage", "3", "--prefix", str(inside / "prefix.npy")]
    launch = dict(run=run, purpose="evaluation", scope="development", condition="A", model="astra63",
                  requested_model=astra63.MODEL, effort=astra63.EFFORT, cli_version=astra63.CLI[binary_sha],
                  seed=seed, stage=3, instruction=astra63.INSTRUCTION, steps=1200, cp3=CP3,
                  command=cmd, image_id=image_id, prefix_steps=count, prefix_sha256=digest(entry / "prefix.npy"),
                  actor_sha256=digest(Path(astra63.__file__)), binary_sha256=binary_sha,
                  probe_sha256=digest(probe / "probe.json"), examples_sha256=digest(EXAMPLES),
                  runner_sha256=digest(entry / "eval_isaac.py"),
                  start_gate_sha256={name: digest(entry / name) for name in ("probe_starts.py", "eval_visibility.py")},
                  bundle_files={f.name: digest(f) for f in bundle.iterdir()},
                  started_kst=datetime.now(ZoneInfo("Asia/Seoul")).isoformat())
    # The archived CP3 baseline predates optional public RGB-D and collector provenance.
    runner_pair = baseline["runner_sha256"], launch["runner_sha256"]
    updated_runner = runner_pair == (
        "2fbdb0114be4afd74ac67254e97da5fbc758af0642547a704cf64fe26c899a76",
        "2ed1f38704989683b7b26db5ecc4ee84b019bce203db31765589807adf4cf60e")
    if ((runner_pair[0] != runner_pair[1] and not updated_runner)
            or launch["start_gate_sha256"] != baseline["start_gate_sha256"]
            or launch["bundle_files"]["policy.py"] != baseline["bundle_files"]["policy.py"]
            or launch["prefix_sha256"] != astra63.DEV_PREFIXES[seed]):
        raise ValueError("Changed CP3 runner, bridge, start gate or prefix")
    write(path / "launch.json", launch)
    return path, launch


def confirm_gate(path, launch):
    gate = read(path / "result/start-check.json")
    if (gate["eligible"] is not True or gate["checked_before_first_policy_action"] is not True
            or gate["boundary"] != launch["prefix_steps"]
            or any(gate[k] != launch[k] for k in ("stage", "seed", "prefix_sha256"))):
        raise ValueError("T3 entry was not verified")


def stop_actor(actor, private):
    try:
        if actor is not None and actor.poll() is None:
            actor.terminate()
            try:
                actor.wait(timeout=105)  # Allow actor container, proxy and network cleanup.
            except subprocess.TimeoutExpired:
                actor.kill()
                actor.wait()
    finally:
        (private / "actor/codex_home/auth.json").unlink(missing_ok=True)


def simulate(official, path, launch, probe, binary, private):
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("PHYRC_", "STRETCH4_", "HUMAN_", "BOX_", "ROBOT_", "ROBOT1_", "ROBOT2_", "GARMENT_X_OFFSETS"))}
    env["PHYRC_IMAGE"] = BASE
    box = path / "mailbox"
    command = [sys.executable, "-m", "participant.score_first.astra63", "--mailbox", str(box),
               "--private", str(private), "--binary", str(binary), "--serve-after-probe", str(probe)]
    with (path / "sim.log").open("xb") as log, (private.parent / "actor.log").open("xb") as actor_log:
        sim = subprocess.Popen(launch["command"], cwd=official, env=env, stdout=log,
                               stderr=subprocess.STDOUT, start_new_session=True)
        actor = None
        try:
            # No actor or credentials until replay and the bilateral start check both pass.
            while not (box / "0000.npz").is_file():
                if sim.poll() is not None:
                    raise RuntimeError("Simulator stopped before the first public observation")
                sleep(0.2)
            confirm_gate(path, launch)
            # Isaac's UID 1234 reads group-visible mailbox replies. The actor's
            # private tree is outside the checkout and its root is mode 0700.
            actor = subprocess.Popen(command, cwd=REPO, stdout=actor_log,
                                     stderr=subprocess.STDOUT, umask=0o027)
            while sim.poll() is None:
                if actor.poll() not in (None, 0):
                    raise RuntimeError("Astra actor failed")
                sleep(0.5)
            if sim.returncode or actor.wait(timeout=105):
                raise RuntimeError("Simulator or actor failed")
        finally:
            try:
                if sim.poll() is None:
                    os.killpg(sim.pid, signal.SIGTERM)
                    sim.wait(timeout=45)
            finally:
                stop_actor(actor, private)


def run(official, seed, probe, binary, prefix=None):
    path, launch = stage(official, seed, probe, binary, prefix)
    print(path, flush=True)
    private = Path.home() / ".local/state/phyrc-astra63" / path.name / "private"
    private.parent.mkdir(mode=0o700, parents=True)
    report = dict(valid=False, private_dir=str(private))
    started = monotonic()
    with (path / "gpu.csv").open("x") as gpu:
        monitor = subprocess.Popen(["stdbuf", "-oL", "nvidia-smi", "--query-gpu=timestamp,name,memory.used",
                                    "--format=csv,noheader,nounits", "-l", "1"], stdout=gpu)
        try:
            simulate(official, path, launch, probe, binary, private)
            quantitative = measure(path, official)
            write(path / "quantitative.json", quantitative)
            report["valid"] = True
            print(json.dumps(quantitative, allow_nan=False))
        except BaseException as error:
            report["error"] = repr(error)
            raise
        finally:
            report["wall_s"] = monotonic() - started
            monitor.terminate()
            monitor.wait()
            usage = [line.rsplit(",", 1)[-1].strip() for line in (path / "gpu.csv").read_text().splitlines()]
            report["gpu_peak_mib"] = max((int(m) for m in usage if m.isdigit()), default=None)
            report["credentials_removed"] = not (private / "actor/codex_home/auth.json").exists()
            write(path / "execution.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official", required=True, type=Path)
    parser.add_argument("--seed", required=True, type=int, choices=tuple(astra63.DEV_PREFIXES))
    parser.add_argument("--probe", required=True, type=Path, help="Verified 3-turn probe directory")
    parser.add_argument("--binary", required=True, type=Path, help="Native CLI binary used for the probe")
    parser.add_argument("--prefix", type=Path, help="Defaults to the restored, approved seed-specific prefix")
    args = parser.parse_args()

    def stop(signum, frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, stop)
    os.umask(0o077)
    run(args.official.resolve(), args.seed, args.probe.resolve(), args.binary.resolve(), args.prefix)
