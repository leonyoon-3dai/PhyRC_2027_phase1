"""Add extra-01 to an unmodified restore_first destination. Never start services."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

from rsi50 import recovery_check as checks, restore_first as first
from rsi50.restore_first import require

EXTRA_PIN = "ba8ed794f495e69c172fb92fbbd181496bd28cbc99339b2ad7ac1849f79865e2"
THROUGH = {"A": 44, "B": 58}


def verify_extra(root):
    verify_records(root, {lane: range(checks.LANES[lane][0] + 1, end + 1)
                          for lane, end in THROUGH.items()})


def verify_records(root, spans):
    """Check recorded observations and physical slots, without granting restore credit."""
    base = Path(root) / "data/phyrc-ultra-ab"
    for lane, span in spans.items():
        where = base if lane == "A" else base / "parallel"
        for i in span:
            job = where / "runs" / f"{i:06d}"
            v = checks.read(job / "verified.json")
            for key, name in (("launch", "launch.json"), ("commands", "commands.jsonl"),
                              ("decisions", "decisions.jsonl")):
                checks.verify(job / name, v[key])
            m = checks.read(job / "launch.json")
            run = m["run"]
            require(v["valid"] and v["closed_valid"] and v["run"] == run and
                    Path(run).name == run and run not in ("", "..") and
                    (m["lane"], m["id"], m["cp3"], m["image"], m["seed"], m["friction"]) ==
                    (lane, i, checks.CP3, checks.IMAGE, 18207, 0.5), f"Invalid record {job}")
            output = where / lane / "output/rsi50" / run
            checks.verify(output / "result/rgbd.hdf5", v["trace"])
            slots = checks.read(job / "checkpoints.json")
            require(slots, f"Missing checkpoints {job}")
            for s in slots:
                tick = s["at"]
                require(type(tick) is int and 0 <= tick <= v["steps"] and
                        (s["run"], s["id"]) == (run, i), f"Wrong checkpoint {job}")
                slot = output / "slots" / str(tick)
                checks.verify(slot / "receipt.json", s["digest"])
                r = checks.read(slot / "receipt.json")
                require((r["cp3"], r["parent"], r["step"], r["observation_sha256"]) ==
                        (checks.CP3, run, tick, s["frame"]), f"Invalid receipt {slot}")
                checks.verify(slot / "slot_wrist.npz", r["slot_sha256"])
            print(f"OK  {lane}{i:03d} trace and {len(slots)} slots")


def install(root, dest):
    # Check all intersections before linking anything. Never replace an existing
    # file or descend into a symlink, even a dangling one.
    dirs, files = [], []
    for src in root.rglob("*"):
        dst = dest / src.relative_to(root)
        if src.is_dir():
            require(not dst.is_symlink() and (not dst.exists() or dst.is_dir()), f"Unsafe parent {dst}")
            if not dst.exists():
                dirs.append(dst)
        else:
            require(src.is_file() and not src.is_symlink() and not os.path.lexists(dst), f"Conflict {dst}")
            files.append((src, dst))
    made, linked = [], []
    try:
        for dst in sorted(dirs, key=lambda p: len(p.parts)):
            dst.mkdir(mode=0o700)
            made.append(dst)
        for src, dst in files:
            os.link(src, dst)
            linked.append(dst)
    except BaseException:
        for dst in reversed(linked):
            dst.unlink()
        for dst in reversed(made):
            dst.rmdir()
        raise


def restore(dest, local=None):
    dest = Path(dest).absolute()
    require(dest.is_dir() and not dest.is_symlink(), "Restore the first snapshot here first")
    checks.offline_checks(dest)
    fetch = first.fetcher(local)
    raw = fetch("extra-01/manifest.json").read_bytes()
    require(hashlib.sha256(raw).hexdigest() == EXTRA_PIN, "Wrong extra-01 manifest")
    m = json.loads(raw)
    require(m["format"] == "phyrc-20261224-extra-01" and m["through"] == THROUGH and
            m["base_sha256"] == first.PIN, "Wrong base or increment")
    total = 0
    with tempfile.TemporaryDirectory(dir=dest, prefix=".phyrc-extra-") as tmp:
        root = Path(tmp)
        for part in m["volumes"]:
            name = part["path"]
            require(Path(name).parent == Path("extra-01") and name.endswith(".tar.zst"), name)
            print("Checking", name, flush=True)
            path = fetch(name)
            require(path.stat().st_size == part["bytes"], f"Incorrect size {name}")
            with path.open("rb") as f:
                require(hashlib.file_digest(f, "sha256").hexdigest() == part["sha256"],
                        f"Digest mismatch {name}")
            count = first.unpack(path, root)
            require(count == part["count"], f"Incorrect file count {name}")
            total += count
        require(total == m["files"], "Incomplete increment")
        verify_extra(root)
        install(root, dest)
    print(f"Added {total} files through A044/B058. Base plans unchanged. No services started.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dest", required=True, type=Path)
    cli.add_argument("--local", type=Path, help="Offline snapshot directory containing extra-01/")
    args = cli.parse_args()
    os.umask(0o077)
    restore(args.dest, args.local)
