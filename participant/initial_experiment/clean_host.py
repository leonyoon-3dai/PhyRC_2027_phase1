"""Inspect a restored experiment and restart its workers on a fresh, prepared host."""

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

DATA = Path("/data")
ROOT = DATA / "phyrc-initial"
REPO = Path("/home/shadeform/PhyRC_2027_phase1")
ACTOR_BIN = Path(__file__).resolve().parents[2] / ".runtime/codex-0.177.4/node_modules/.bin"
HERE = ROOT / "continuity-runtime"
PRIMARY = DATA / "phyrc-cp3"
SECONDARY = DATA / "phyrc-cp3-secondary"
FIXTURES = DATA / "phyrc-cp3-fixtures"
CP3 = "2d949c3addc9c224342bf4b9cafbf164d4dcc4cb"
KEY = re.compile(r"(smolvla|pi05)(?:-t([2356]))?-(\d+)$")
ASTRA_KEY = re.compile(r"(?:dev-t([23])-18207|seed-(80131|92821))(?:\.attempt-2)?$")


def read(path):
    return json.loads(path.read_bytes())


def put(path, value):
    tmp = path.with_name(path.name + ".clean-tmp")
    tmp.write_text(json.dumps(value, indent=2) + "\n")
    tmp.replace(path)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def status(data):
    root = data / "phyrc-initial"
    state = read(root / "round-transition/state.json")
    a = read(root / "A-pi05/metrics.json")
    return {
        "as_of_kst": state["updated_kst"],
        "phase": state["phase"],
        "dev_reviews": state["dev_A_independent_reviews"],
        "formal_A": state["round_A_complete"],
        "formal_B": state["round_B_complete"],
        "sealed_starts": state["detected_fixture_starts"],
        "B_cache": state["cache_B"],
        "pi05_last_validated_best": a.get("best_step"),
        "pi05_training_complete": bool(a.get("training_finished_utc")),
        "Smol_A_bundle": (root / "bundle-A-smol.zip.sha256").is_file(),
    }


def fresh_host():
    current = hashlib.sha256(Path("/proc/sys/kernel/random/boot_id").read_bytes().strip()).hexdigest()
    saved = DATA / "runtime/state.json"
    source = (
        read(saved)["boot_id_sha256"]
        if saved.is_file()
        else read(HERE / "runtime.json")["source_boot_sha256"]
    )
    if current == source:
        raise RuntimeError("Active source boot; use status for read-only inspection.")
    return current


def required():
    from participant.collection.codex_actor import ACTOR_IMAGE, SUPPORTED_CLI

    # Read-only V8 preflight verifies its own pinned binary. No worker uses this path.
    archived = SUPPORTED_CLI == "codex-cli 0.166.0" and Path(__file__).resolve().parents[2] == REPO
    verify_bin = ROOT / "actor/node_modules/.bin" if archived else ACTOR_BIN
    failures = []

    def check(test, name):
        if not test:
            failures.append(name)

    for exe in ("tmux", "flock", "git", "docker", "nvidia-smi", "gh", "ffmpeg"):
        check(shutil.which(exe), exe)
    py = REPO / ".venv/bin/python"
    for p in [
        py,
        ROOT / "cache-env/bin/python",
        ROOT / "env-smol/bin/python",
        ROOT / "openpi/.venv/bin/python",
        ROOT / "formal-fixtures/pose-env/bin/python",
        verify_bin / "codex",
        ROOT / "cache-A/manifest.json",
        ROOT / "bundle-A-smol/bundle.json",
        ROOT / "actor/A-heldout-t1/manifest.json",
        ROOT / "formal-fixtures/pose-assets/pose_landmarker_lite.task",
        FIXTURES / "participant/formal-setup-01/collect.py",
        ROOT / "daily/continue.sh",
        ROOT / "actor/score-A-watch.py",
    ]:
        check(p.is_file(), str(p))

    def output(cmd):
        try:
            return subprocess.check_output(cmd, stderr=subprocess.DEVNULL, text=True).strip()
        except (OSError, subprocess.CalledProcessError):
            return None

    for lane in (PRIMARY, SECONDARY, FIXTURES):
        check(output(["git", "-C", str(lane), "rev-parse", "HEAD"]) == CP3, str(lane / "HEAD"))
        check(
            output(["git", "-C", str(lane), "status", "--porcelain", "--untracked-files=no"]) == "",
            str(lane / "tracked-files"),
        )
        check((lane / ".runtime/PhyRC_Sim/Policy").is_dir(), str(lane / "prepared assets"))
    for tag, expected in read(HERE / "runtime.json")["images"].items():
        check(output(["docker", "image", "inspect", "--format", "{{.Id}}", tag]) == expected, tag)
    check(output(["docker", "image", "inspect", "--format", "{{.Id}}", ACTOR_IMAGE]), ACTOR_IMAGE)
    check(
        output([str(verify_bin / "codex"), "--version"]) == SUPPORTED_CLI,
        "actor CLI version",
    )
    check(
        (Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")) / "auth.json").is_file(),
        "Codex host login",
    )
    for p in (ROOT / "formal-fixtures/verified").glob("*.json"):
        rec = read(p)
        refs = {**rec["receipt_sha256"], rec["prefix_file"]: rec["prefix_sha256"]}
        for rel, h in refs.items():
            f = Path(rel)
            check(f.is_file() and sha(f) == h, str(f))
    check(output(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"]), "GPU")
    print(json.dumps({"missing": failures}, ensure_ascii=False, indent=2))
    if failures:
        raise RuntimeError("Prepare the listed dependencies before launching workers")


def active_workers():
    active = []
    for proc in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            args = proc.read_bytes().split(b"\0")
        except (OSError, PermissionError):
            continue
        if any(
            a.endswith(
                (
                    b"/actor/run-A-t1.py",
                    b"/run-A-stages.sh",
                    b"/round-transition/advance.py",
                    b"/vla-operations/formal.py",
                    b"/formal-fixtures/retries.py",
                    b"/resume-A-pi05-9600/resume.py",
                )
            )
            or a in (b"participant.initial_experiment.trial", b"participant.table_pickup_pilot.vla_train")
            for a in args
        ):
            active.append(proc.parent.name)
    return active


def archive(paths, dest, data):
    for path in paths:
        if path.exists():
            target = dest / path.relative_to(data)
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                raise RuntimeError(f"Historical record already present: {target}")
            path.rename(target)


def trial_from_log(log, lane, identity):
    if not log.is_file():
        return None
    lines = log.read_text(errors="replace").splitlines()
    if not lines or not lines[0].startswith(str(lane / "output") + "/"):
        return None
    run = Path(lines[0])
    if run.parent not in (
        lane / "output/initial-runs",
        lane / "output/initial-collection",
    ) or not run.name.startswith("initial_"):
        raise ValueError(f"Unexpected trial path in {log}")
    if not (run / "launch.json").is_file():
        return None
    launch = read(run / "launch.json")
    if tuple(launch[k] for k in ("condition", "model", "stage", "seed")) != identity:
        raise ValueError(f"Queue key and launch differ: {log}")
    return run


def quantified(run, lane):
    if not run or not (run / "result/timing.json").is_file():
        return None
    reports = list((run / "result/episodes").glob("*/result.json"))
    if not reports or not read(reports[0]).get("valid"):
        return None
    # A model score of zero is a completed physical experiment.
    from participant.initial_experiment.measure_trial import measure

    launch = read(run / "launch.json")
    if launch["stage"] != 1:
        gate = read(run / "result/start-check.json")
        if gate.get("eligible") is not True or gate.get("prefix_sha256") != launch["prefix_sha256"]:
            raise ValueError(f"Inconsistent verified stage start: {run}")
    return measure(run, lane)


def reconcile(data, dest):
    root = data / "phyrc-initial"
    primary = data / "phyrc-cp3"
    secondary = data / "phyrc-cp3-secondary"
    for suffix in ("smol", "pi05"):
        folder = root / f"B-{suffix}"
        metrics = folder / "metrics.json"
        if folder.is_dir() and not (metrics.is_file() and read(metrics).get("training_finished_utc")):
            if (root / f"bundle-B-{suffix}.zip.sha256").exists():
                raise ValueError(f"Completed B bundle and incomplete training ledger: {folder}")
            archive([folder], dest, data)
    queue = root / "actor/A-heldout-t1"
    for receipt in sorted(queue.glob("*.json")):
        if not ASTRA_KEY.fullmatch(receipt.stem):
            continue
        rec = read(receipt)
        if rec.get("status") in ("complete", "invalid"):
            continue
        log = receipt.with_suffix(".log")
        run = trial_from_log(log, primary, (rec["condition"], "astra", rec["stage"], rec["seed"]))
        gate = run / "result/start-check.json" if run else None
        if gate and gate.is_file() and read(gate).get("eligible") is False:
            rec.update(status="invalid", run=str(run), end_reason="stage_start_ineligible")
            put(receipt, rec)
        elif quantified(run, primary):
            rec.update(
                status="complete",
                run=str(run),
                actions_saved=True,
                result_files=[str(p) for p in (run / "result/episodes").glob("*/result.json")],
            )
            put(receipt, rec)
        else:
            archive([receipt, log], dest, data)
    for d, condition in [("queue-A-t1", "A"), ("queue-A-formal", "A"), ("queue-B-formal", "B")]:
        folder = root / d
        stems = {
            p.stem
            for pattern in ("*.log", "*.started")
            for p in folder.glob(pattern)
            if KEY.fullmatch(p.stem)
        }
        for stem in sorted(stems):
            model, stage, seed = KEY.fullmatch(stem).groups()
            base = folder / stem
            if any(base.with_suffix(ext).exists() for ext in (".completed", ".technical", ".ineligible")):
                continue
            log = base.with_suffix(".log")
            identity = condition, model, int(stage or 1), int(seed)
            run = trial_from_log(log, secondary, identity)
            measured = quantified(run, secondary)
            gate = run / "result/start-check.json" if run else None
            if measured:
                if condition == "B":
                    ref = (
                        (
                            root
                            / ("queue-A-t1" if int(stage or 1) == 1 else "queue-A-formal")
                            / (stem + ".completed")
                        )
                        .read_text()
                        .splitlines()[0]
                    )
                    a = read(root / "actor/private-A-reviews" / Path(ref).name / "quantitative.json")
                    if any(
                        measured[k] != a[k]
                        for k in ("spawn_sha256", "prefix_sha256", "sim_s", "video_boundaries")
                    ):
                        raise ValueError(f"Unmatched B trial: {run}")
                put(base.with_suffix(".measure.json"), measured)
                base.with_suffix(".completed").write_text(str(run) + "\n")
            elif gate and gate.is_file() and read(gate).get("eligible") is False:
                put(base.with_suffix(".ineligible"), {"run": str(run), "stage_entry": False})
            else:
                archive([log, base.with_suffix(".started"), base.with_suffix(".error.json")], dest, data)
    jobs = root / "round-transition/jobs"
    for specfile in jobs.glob("*.spec.json"):
        name = specfile.name.removesuffix(".spec.json")
        end = jobs / (name + ".result.json")
        if end.exists():
            continue
        spec = read(specfile)
        log = jobs / (name + ".log")
        run = trial_from_log(log, primary, (spec["condition"], "astra", spec["stage"], spec["seed"]))
        completed = quantified(run, primary)
        if completed and spec["purpose"] == "training_collection":
            completed = all(
                (run / "capture" / filename).is_file()
                and read(run / "capture" / filename).get(key) is True
                for filename, key in [("qc.json", "quality_passed"), ("capture.json", "complete")]
            )
        gate = run / "result/start-check.json" if run else None
        if gate and gate.is_file() and read(gate).get("eligible") is False:
            put(
                end,
                {
                    **spec,
                    "run": str(run),
                    "status": "invalid",
                    "error": "stage start ineligible",
                    "time_utc": datetime.now(UTC).isoformat(),
                },
            )
        elif completed:
            put(
                end,
                {
                    **spec,
                    "run": str(run),
                    "status": "complete",
                    "time_utc": datetime.now(UTC).isoformat(),
                },
            )
        else:
            archive(
                [
                    specfile,
                    log,
                    *[jobs / (name + s) for s in (".active.json", ".worker.json", ".worker.log")],
                ],
                dest,
                data,
            )
    # Fixed-name fixture collectors require an empty output directory on first reset.
    # Verified fixture source files must remain at their recorded paths.
    fx = data / "phyrc-cp3-fixtures/output"
    refs = {
        Path(s)
        for p in (root / "formal-fixtures/verified").glob("*.json")
        for s in read(p).get("receipt_files", [])
    }
    for p in (fx / "formal-setup").glob("*"):
        if (
            p.is_dir()
            and not (p / "supervisor/completion.json").is_file()
            and not any(p in s.parents for s in refs)
        ):
            archive([p], dest, data)
    for p in (fx / "formal-verification").glob("*"):
        if p.is_dir() and not list(p.glob("*/replay.json")) and not any(p in s.parents for s in refs):
            archive([p], dest, data)


def require_current_actor():
    # V8 restoration overlays archived research code but keeps this recovery tool.
    from participant.collection import codex_actor
    if (codex_actor.SUPPORTED_CLI != "codex-cli 0.177.4"
            or codex_actor.SUPPORTED_MODEL_EFFORTS != {("gpt-6.3-astra", "ultra")}):
        raise RuntimeError("Archived actor is for restore verification only. Use the current development worktree.")


def worker(name):
    if name == "astra":
        require_current_actor()
        # The legacy pid is meaningful only on the host where this fixture was acquired.
        path = ROOT / "actor/run-A-t1.py"
        module = load("heldout_queue", path)
        if quantified(module.dev, PRIMARY) is None:
            raise RuntimeError("Verified seed-42 development T1 is required by this saved queue")
        module.alive = lambda pid: False
        module.main()
        return
    # Retry in a fresh directory, preserving original geometry measurements and blind reviews.
    fx = ROOT / "formal-fixtures"
    sys.path.insert(0, str(fx))
    import retries

    original = retries.late

    def late(seed, tag, sup, t):
        if (fx / "verified" / f"seed-{seed}-t{t}.json").is_file():
            return
        base = FIXTURES / "output/formal-late-verification"
        saved = sorted(base.glob(f"{tag}*-t{t}"))
        for prev in saved:
            check = prev / "result/start-check.json"
            if (
                check.exists()
                and read(check).get("eligible") is False
                and read(check).get("prefix_sha256") == sha(sup / f"seed-{seed}-t{t}.npy")
            ):
                return
        fresh = tag
        if saved:
            fresh = tag + "-host-" + os.urandom(6).hex()
        original(seed, fresh, sup, t)

    retries.late = late
    if name == "fixtures":
        retries.main()
    else:
        import wristfollow

        wristfollow.main()


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def service_commands():
    py = REPO / ".venv/bin/python"
    cpu = ROOT / "cache-env/bin/python"
    return {
        "astra": [py, "-m", __spec__.name, "worker", "astra"],
        "vla": ["bash", ROOT / "run-A-stages.sh"],
        "judge": [py, "-u", ROOT / "actor/score-A-watch.py"],
        "formal": [cpu, "-u", ROOT / "vla-operations/formal.py"],
        "train-b": [cpu, "-u", ROOT / "vla-operations/train-b.py"],
        "transition": [py, "-u", ROOT / "round-transition/advance.py"],
        "corrections": [cpu, "-u", ROOT / "B-review/worker.py"],
        "prefixes": [cpu, "-u", ROOT / "B-review/prefixes.py"],
        "fixtures": [py, "-m", __spec__.name, "worker", "fixtures"],
        "wrists": [py, "-m", __spec__.name, "worker", "wrists"],
        "measure": ["bash", ROOT / "measure-A-t1.sh"],
        "reports": ["bash", ROOT / "export-A-reports.sh"],
        "publish": [cpu, "-u", ROOT / "publication/publish.py"],
        "status-page": ["/usr/bin/python3", "-u", ROOT / "round-transition/publish-status.py"],
        "paired-page": [cpu, "-u", ROOT / "paired-publication/watch.py"],
        "checkpoint": ["/usr/bin/python3", "-u", ROOT / "checkpoint-2305/checkpoint.py", "--watch"],
    }


def services():
    cmd = service_commands()
    if not (ROOT / "bundle-A-pi05.zip.sha256").is_file():
        if read(ROOT / "A-pi05/metrics.json").get("training_finished_utc"):
            cmd["model-a"] = [
                REPO / ".venv/bin/python",
                "-m",
                "participant.table_pickup_pilot.vla_bundle",
                "--run",
                ROOT / "A-pi05",
                "--base",
                ROOT / "pi-assets",
                "--openpi",
                ROOT / "openpi",
                "--dest",
                ROOT / "bundle-A-pi05",
            ]
        else:
            cmd["model-a"] = ["bash", ROOT / "resume-A-pi05-9600/run.sh"]
    return cmd


def install_schedules():
    tab = subprocess.run(["crontab", "-l"], capture_output=True, text=True, check=False)
    if tab.returncode and (tab.returncode != 1 or "no crontab" not in tab.stderr.lower()):
        raise RuntimeError("Could not read existing user crontab")
    existing = tab.stdout.splitlines()
    kst = ZoneInfo("Asia/Seoul")

    def wall(day, hour, minute=0):
        return datetime(2026, 12, day, hour, minute, tzinfo=kst).astimezone()

    daily = wall(11, 9)
    last = wall(16, 9)
    deadline = wall(10, 23, 5)
    retry_end = wall(11, 23, 5)
    daily_run = "/data/phyrc-initial/daily/continue.sh # PhyRC Dec 11-16 2026 KST"
    check = "/usr/bin/python3 /data/phyrc-initial/checkpoint-2305/checkpoint.py --due >> /data/phyrc-initial/checkpoint-2305/cron.log 2>&1"
    lines = [
        f"{daily.minute} {daily.hour} {daily.day}-{last.day} 12 * {daily_run}",
        f"{deadline.minute} {deadline.hour} {deadline.day} 12 * {check}",
        f"*/10 * {deadline.day},{retry_end.day} 12 * {check}",
    ]
    # Older snapshots predate the bounded 80131 turn continuation. Only re-arm
    # a registered, unfinished job; its own lock also covers manual starts.
    turn = ROOT / "formal-fixtures/t5-80131-from-verified-t3"
    if (turn / "job.json").is_file() and (turn / "job.py").is_file() and not (turn / "terminal.json").exists():
        command = shlex.join([str(REPO / ".venv/bin/python"), "-u", str(turn / "job.py"), "worker"])
        lines.append(
            f"*/2 * * * * test -f {shlex.quote(str(turn / 'terminal.json'))} || "
            f"{command} >> {shlex.quote(str(turn / 'worker.log'))} 2>&1 # phyrc-80131-t5-registered"
        )
    missing = [line for line in lines if line not in existing]
    if missing:
        subprocess.run(
            ["crontab", "-"], input="\n".join(existing + missing) + "\n", text=True, check=True
        )
    subprocess.run(
        ["bash", str(REPO / "participant/initial_experiment/backup_timer.sh"), "install"], check=True
    )


def launch():
    require_current_actor()
    boot = fresh_host()
    required()
    if REPO != Path(__file__).resolve().parents[2]:
        raise RuntimeError(f"Workers expect {REPO}")
    logs = ROOT / "clean-host-workers"
    logs.mkdir(exist_ok=True, mode=0o700)
    with (logs / "launch.lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        marker = logs / (boot + ".json")
        if not marker.exists():
            active = active_workers()
            if active:
                raise RuntimeError(f"Experiment workers are already running: {active}")
            name = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
            dest = ROOT / "restored-interruptions" / name
            for d in [
                "round-transition/jobs",
                "formal-fixtures/unavailable",
                "formal-fixtures/verified",
                "formal-fixtures/prefixes",
                "training-prefixes",
                "actor/private-A-reviews",
                "queue-A-formal",
                "queue-B-formal",
                "publication/assets",
                "B-review",
            ]:
                (ROOT / d).mkdir(parents=True, exist_ok=True)
            reconcile(DATA, dest)
            put(marker, {"reconciled": True, "interrupted": str(dest)})
        install_schedules()
        env = {
            **os.environ,
            "PYTHONPATH": str(REPO),
            "PATH": str(ACTOR_BIN)
            + ":"
            + str(REPO / ".venv/bin")
            + ":"
            + os.environ["PATH"],
        }
        for name, cmd in services().items():
            session = "phyrc-restored-" + name
            if (
                subprocess.run(
                    ["tmux", "has-session", "-t", "=" + session], stderr=subprocess.DEVNULL, check=False
                ).returncode
                == 0
            ):
                continue
            args = (
                "exec "
                + shlex.join(list(map(str, cmd)))
                + " >> "
                + shlex.quote(str(logs / (name + ".log")))
                + " 2>&1"
            )
            subprocess.run(
                [
                    "tmux",
                    "new-session",
                    "-d",
                    "-s",
                    session,
                    "-c",
                    str(REPO),
                    "env",
                    "PYTHONPATH=" + env["PYTHONPATH"],
                    "PATH=" + env["PATH"],
                    "bash",
                    "-c",
                    args,
                ],
                check=True,
                env=env,
            )
            print(session)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    status_parser = sub.add_parser("status")
    status_parser.add_argument("--data-root", type=Path, default=DATA)
    sub.add_parser("preflight")
    sub.add_parser("launch")
    p = sub.add_parser("worker")
    p.add_argument("name", choices=["astra", "fixtures", "wrists"])
    opts = parser.parse_args()
    if opts.cmd == "status":
        print(json.dumps(status(opts.data_root), ensure_ascii=False, indent=2))
    elif opts.cmd == "preflight":
        required()
    elif opts.cmd == "launch":
        launch()
    else:
        worker(opts.name)


if __name__ == "__main__":
    main()
