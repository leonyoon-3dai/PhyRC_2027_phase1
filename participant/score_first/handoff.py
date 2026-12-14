"""Private V9 additions to the pinned full V8 recovery snapshot.

Example: python -m participant.score_first.handoff --snapshot 20261214-v9-01
    --run dev18207_0123456789ab=direct-v9-01 [--run ...] [--stage-only]

Restore the full V8 parent first. Restore this snapshot via continuity restore
into a new empty directory. Its two subtrees use paths relative to /data.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from zipfile import ZipFile

from participant.initial_experiment import continuity as c
from participant.initial_experiment.continuity_snapshot import OFFICIAL, REPOSITORY, SECRET
from participant.score_first.check_zip import V9_STEPS


PARENT = {
    "snapshot": "20261214-CP3-v8-handoff",
    "revision": "79d03b2c15bfe0a64a95fa6a671185ef43246264",
    "manifest_sha256": "d58bf81440a4705f53367a47173849c4354b787764e2d336838765c0fe059d4b",
}
LANE = Path("phyrc-cp3-secondary/output/score-first")
LANES = (LANE, Path("phyrc-cp3/output/score-first"))
CANDIDATES = Path("phyrc-score/candidates")
MODULES = {"entry.txt", "policy.py", "pickup.py", "hands.py", "hem.py", "wrist.py", "guide.py", "facing.py", "v9_port.py"}
ENTRY_FILES = {
    b"v9-operator": {"v9_port.py"},
    b"v9-upper": {"top_grip.py"},
    b"v9-diagonal": {"diagonal.py"},
    b"v9-scoop": {"diagonal.py"},
    b"v9-middle": {"middle.py", "diagonal.py"},
}
REQUIRED = {"launch.json", "resources.json", "gpu.csv", "sim.log"}
RUN_FILES = {
    "quantitative.json", "guide-decisions.json",
    "performance-samples.jsonl", "performance-gpu.csv", "performance.json", "operator-timing.json",
    "independent.json", "wrist.json", "aperture.json", "approach.json", "result/actions.npz", "result/timing.json",
    "result/rgbd.hdf5", "publication/row.json",
}
FRAME = re.compile(r"result/frames/[0-9]{4}\.jpg")
EPISODE = re.compile(r"result/episodes/[0-9]{8}T[0-9]{6}_[0-9]{6}Z_[0-9a-f]{6}/(?:samples.jsonl|result.json)")


def inventory(root):
    return {name: c.local_hash(path) for name, path, _ in c.tree_files(root)}


def stage(data, source, runs):
    """Only closed development pilots and their exact, launch-verified bundles."""
    receipt = json.loads((data / "restore-receipt.json").read_bytes())
    if any(receipt.get(k) != v for k, v in PARENT.items()):
        raise ValueError("Expected pinned V8 recovery receipt")
    source.mkdir(mode=0o700)
    records = {}

    def add(path):
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Expected a regular file with no symlink ancestors: {path}")
        dest = source / path.relative_to(data)
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
            if dest.suffix not in (".jpg", ".hdf5", ".npz", ".zip") and SECRET.search(dest.read_bytes()):
                raise ValueError(f"Credential material in {path.name}")
        if c.local_hash(path) != c.local_hash(dest):
            raise ValueError(f"Source changed during staging: {path}")
        return dest

    for spec in runs:
        match = re.fullmatch(r"(dev(42|18207|26385)_[0-9a-f]{12})=(direct-v9-[0-9]{2,})", spec)
        if not match or match[1] in records:
            raise ValueError("Expected unique development run=candidate pairs")
        name, seed, candidate = match.groups()
        lanes = [p for p in LANES if (data / p / name).exists()]
        if len(lanes) != 1:
            raise ValueError("Missing or ambiguous development run across CP3 trees")
        lane, = lanes
        run = data / lane / name
        for rel in REQUIRED:
            add(run / rel)
        launch = json.loads((source / lane / name / "launch.json").read_bytes())
        if (launch["run"] != name or launch["purpose"] != "development" or
                launch["version"] != candidate.removeprefix("direct-") or
                launch["steps"] not in V9_STEPS or launch["cp3"] != OFFICIAL or
                launch["seed"] != int(seed) or "--record-rgbd" not in launch["command"]):
            raise ValueError("Wrong pilot launch")
        bundle = data / CANDIDATES / candidate
        archive = add(bundle.with_suffix(".zip"))
        if launch["zip_sha256"] != c.local_hash(archive):
            raise ValueError("Candidate archive differs from launch")
        with ZipFile(archive) as z:
            names = z.namelist()
            entry = z.read("entry.txt") if names.count("entry.txt") == 1 else b""
            extra = ENTRY_FILES.get(entry, set())
            if (len(set(names)) != len(names) or set(names) != set(launch["files"]) or
                    not ({"policy.py", "entry.txt"} | extra) <= set(names) <= (MODULES | extra) or
                    not entry.startswith(b"v9-")):
                raise ValueError("Unexpected candidate members")
            for member in names:
                digest = c.local_hash(add(bundle / member))
                if digest != c.sha(z.read(member)) or digest != launch["files"][member]:
                    raise ValueError(f"Candidate mismatch: {member}")
        # Preserve partial artifacts of aborted simulations as well as normal runs.
        for path in run.rglob("*"):
            rel = path.relative_to(run).as_posix()
            if rel in RUN_FILES or FRAME.fullmatch(rel) or EPISODE.fullmatch(rel):
                add(path)
        staged = source / lane / name
        if (staged / "quantitative.json").exists():
            episode = list((staged / "result/episodes").glob("*/result.json"))
            if len(episode) != 1 or not episode[0].with_name("samples.jsonl").is_file():
                raise ValueError("Missing or ambiguous episode")
            frames = {(staged / "result/frames" / f"{step:04d}.jpg") for step in range(0, launch["steps"] + 1, 4)}
            if set((staged / "result/frames").glob("*.jpg")) != frames:
                raise ValueError("Incomplete 5 Hz source frames")
            for rel in ("result/actions.npz", "result/timing.json", "result/rgbd.hdf5"):
                if not (staged / rel).is_file():
                    raise ValueError(f"Missing {rel} for measured pilot")
        records[name] = {"candidate": candidate, "zip_sha256": c.local_hash(archive)}
    return {"parent": PARENT, "runs": records}


def handoff(data, work, tag, runs, stage_only=False):
    c.validate_tag(tag)
    if tag == PARENT["snapshot"] or not runs:
        raise ValueError("Expected a fresh V9 snapshot with at least one run")
    work.mkdir(mode=0o700, parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix=tag + "-", dir=work)).resolve()
    print(out, flush=True)
    source, metadata = out / "source", out / "metadata.json"
    metadata.write_bytes(c.encode(stage(data, source, runs)))
    hashes = inventory(source)
    (out / "sha256.json").write_bytes(c.encode(hashes))
    if stage_only:
        return out
    common = ["--repo", REPOSITORY, "--snapshot", tag, "--scratch", str(out)]
    backup, restore = out / "backup.json", out / "restore.json"
    c.main(["backup", *common, "--no-latest", "--source", str(source),
            "--metadata", str(metadata), "--receipt", str(backup)])
    saved = json.loads(backup.read_bytes())
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        dest = Path(tmp) / "restored"
        c.main(["restore", *common, "--revision", saved["revision"], "--dest", str(dest),
                "--receipt", str(restore)])
        got = json.loads(restore.read_bytes())
        if (any(got[k] != saved[k] for k in ("snapshot", "revision", "manifest_sha256", "objects", "files"))
                or got["readback_objects"] != saved["objects"] or inventory(dest) != hashes):
            raise ValueError("V9 snapshot readback mismatch")
    shutil.rmtree(source)
    print(f"Verified {len(hashes)} V9 files in {tag}", flush=True)
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", required=True)
    parser.add_argument("--run", action="append", required=True, metavar="RUN=CANDIDATE")
    parser.add_argument("--work", type=Path, default=Path("/var/tmp/phyrc-v9-backups"))
    parser.add_argument("--stage-only", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    handoff(Path("/data"), args.work, args.snapshot, args.run, args.stage_only)
