"""Restore the interrupted A045/B059 runs after extra-01. No service is started."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

from rsi50 import recovery_check as checks, restore_extra as prev, restore_first as first
from rsi50.restore_first import require

PIN = "276dba5e317bfe54a6194a45a1c1abe418fc70f66f280e68ab07863a8b1ff88f"
READY = "01742efa60737b5f1a6ee375b6574fd755cd43d74e0d4b142bf48483e6c2895c"
BASE = Path("data/phyrc-ultra-ab")
HANDOFF = "handoff-20261224"
# Final job, local tick, parent job, parent tick
FINAL = {"A": (45, 45, 42, 163), "B": (59, 20, 56, 307)}


def lane_dir(base, lane):
    return base if lane == "A" else base / "parallel"


def verify_final(root, previous):
    base = root / BASE
    package = base / "code-v37"
    checks.verify(package / "READY", READY)
    pin = checks.read(package / "READY")
    require(pin["series"] == "ab-20261222", "Unexpected series")
    for name, digest in pin["sha"].items():
        checks.verify(package / name, digest)
    print(f"OK  {len(pin['sha'])} sealed v37 files")
    prev.verify_records(root, {lane: [row[0]] for lane, row in FINAL.items()})
    excluded = checks.read(previous / BASE / "web/archived.json")
    for lane, (number, step, parent, tick) in FINAL.items():
        job = lane_dir(base, lane) / "runs" / f"{number:06d}"
        old = lane_dir(previous / BASE, lane) / "runs" / f"{parent:06d}"
        handoff = checks.read(base / HANDOFF / f"{lane}.json")
        launch = checks.read(job / "launch.json")
        stop = checks.read(job / "interrupted.json")
        end = checks.read(job / "end.json")
        saved = checks.read(job / "checkpoints.json")
        v = checks.read(job / "verified.json")
        plan = checks.read(base / HANDOFF / f"{lane}-consumed.json")
        source = plan["source"]
        recorded = {k: v for k, v in launch["source"].items() if k not in ("trace", "root_trace")}
        require(plan == checks.read(job / "start-plan.json") and source == recorded
                and (source["id"], source["at"]) == (parent, tick)
                and source in checks.read(old / "checkpoints.json"), f"Invalid parent {job}")
        require((end["id"], end["step"], end["parent"], end["at"]) == (number, step, parent, tick)
                and stop == dict(type="user_stop", at=step, run=v["run"])
                and end["run"] == v["run"] and v["steps"] == step == saved[-1]["at"]
                and handoff["slots"] == [s["at"] for s in saved]
                and handoff["frames"] == step + 1 and handoff["trace"] == v["trace"]
                and handoff["review_pending"] and not handoff["approved"]
                and not any((job / f).exists() for f in ("closed.json", "quarantine.json"))
                and not any((r["lane"], r["id"], r["start"]) == (lane, number, end["start"])
                            for r in excluded), f"Unexpected review state {job}")
        checks.verify(job / "episode.mp4", handoff["sha256"])
        print(f"OK  {lane}{number:03d}@{step} interrupted. Review pending.")


def verify_history(dest, installed):
    base = dest / BASE
    checks.check_package(base)
    for lane, row in FINAL.items():
        where = lane_dir(base, lane)
        jobs = sorted(p.name for p in (where / "runs").iterdir() if p.name.isdigit())
        count = row[0] if installed else prev.THROUGH[lane]
        require(jobs == [f"{i:06d}" for i in range(1, count + 1)], f"Unexpected runs in {where}")
        if installed:
            require(not os.path.lexists(where / "next.json"), f"Unexpected active plan {where}")
            checks.verify(base / HANDOFF / f"{lane}-base.json", checks.LANES[lane][2])
        else:
            checks.verify(where / "next.json", checks.LANES[lane][2])
    prev.verify_extra(dest)


def restore(dest, local=None):
    require(dest.is_dir() and not dest.is_symlink(), "Restore base and extra-01 first")
    verify_history(dest, False)
    fetch = first.fetcher(local)
    raw = fetch("extra-02/manifest.json").read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN, "Wrong extra-02 manifest")
    m = json.loads(raw)
    require(m["previous_sha256"] == prev.EXTRA_PIN and m["format"] == "phyrc-20261224-extra-02",
            "Wrong predecessor")
    part, = m["volumes"]
    require(part["path"] == "extra-02/final.tar.zst", "Unexpected volume")
    path = fetch(part["path"])
    require(path.stat().st_size == part["bytes"], "Incorrect volume size")
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == part["sha256"], "Bad volume digest")
    with tempfile.TemporaryDirectory(dir=dest, prefix=".phyrc-final-") as tmp:
        root = Path(tmp)
        require(first.unpack(path, root) == part["count"] == m["files"], "Incomplete volume")
        verify_final(root, dest)
        # Keep the two first-snapshot plans as history only. Roll back on conflict.
        moved = []
        try:
            for lane in FINAL:
                old = lane_dir(dest / BASE, lane) / "next.json"
                archived = root / BASE / HANDOFF / f"{lane}-base.json"
                require(not os.path.lexists(archived), "Duplicate plan")
                old.rename(archived)
                moved.append((old, archived))
            prev.install(root, dest)
        except BaseException:
            for old, archived in reversed(moved):
                archived.rename(old)
            raise
    print("Restored through A045/B059. Consumed plans archived. No services started.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dest", required=True, type=Path)
    cli.add_argument("--local", type=Path, help="Offline directory containing extra-02/")
    cli.add_argument("--check-only", action="store_true", help="Verify the paused snapshot offline")
    args = cli.parse_args()
    os.umask(0o077)
    dest = args.dest.absolute()
    if args.check_only:
        verify_history(dest, True)
        verify_final(dest, dest)
    else:
        restore(dest, args.local)
