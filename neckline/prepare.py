"""Prepare two independent clean CP3 lanes and a shared, verified replay. Never run a trial."""
import argparse
import csv
from functools import cache
import fcntl
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tempfile

import h5py
import numpy as np

from participant.score_first import check_zip as cp
from participant.score_first.v9_service import obs_hash
from participant.score_first.wrist_recheck import supported_start
from participant.score_first.wrist_verify import _trace

PARENT = "dev18207_c48139b8bb64"
CAPTURE = "wrist-capture-79ec4d983d7b"
ADVANCE = "wrist-advance-58a8e35f0fc6"
SPLIT, PREFIX = 2895, 767
STATE = ("base_pose_world", "grasp_pose_base", "gripper_close_command", "fingertip_origin_distance")


def require(ok, message):
    if not ok:
        raise ValueError(message)


@cache
def gallery_proofs():
    """Read the two anchors from the checked-out public index, without its videos."""
    path = "docs/initial-experiment/cp3-dec14/latest.json"
    content = subprocess.check_output(["git", "show", "HEAD:" + path], cwd=Path(__file__).parent)
    rows = json.loads(content)["runs"]
    selected = {r["id"]: r["verified_sha256"] for r in rows
                if r.get("id") in (CAPTURE, ADVANCE) and r.get("verified") is True
                and r.get("parent") == PARENT and r.get("seed") == 18207}
    require(set(selected) == {CAPTURE, ADVANCE}
            and all(re.fullmatch("[a-f0-9]{64}", x) for x in selected.values()),
            "Public wrist source index is missing or inconsistent")
    return selected


def select(manifest, name):
    """Identify the run by pinned proof, independent of snapshot or lane names."""
    rows = manifest["files"]
    roots = [PurePosixPath(r["path"]).parent for r in rows
             if PurePosixPath(r["path"]).name == "verified.json" and r["sha256"] == gallery_proofs()[name]]
    if not roots:
        return {}
    require(len(roots) == 1, "Ambiguous run in snapshot")
    paths = {PurePosixPath(r["path"]).relative_to(roots[0]).as_posix(): r for r in rows
             if PurePosixPath(r["path"]).is_relative_to(roots[0])}
    wanted = {"verified.json", "launch.json", "result/rgbd.hdf5"}
    if name == CAPTURE:
        wanted.add(f"events/{SPLIT:04d}.json")
    else:
        wanted.update({"events/0000.json", "events/0024.json"})
        wanted.update(k for k in paths if re.fullmatch(r"events/[0-9]{4}\.json", k)
                      and int(Path(k).stem) <= 400)
    if not wanted <= paths.keys():
        return {}
    return {k: paths[k] for k in sorted(wanted)}


def unpack(source, entries):
    """Keep only selected members of an already verified content-addressed object."""
    with source.open("rb") as src:
        for target, row in entries:
            target.parent.mkdir(parents=True, exist_ok=True)
            src.seek(row["offset"])
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
                tmp = Path(out.name)
                try:
                    remaining = row["size"]
                    while remaining:
                        chunk = src.read(min(remaining, 4 * 1024**2))
                        require(chunk, "Truncated HF object")
                        out.write(chunk)
                        remaining -= len(chunk)
                    out.flush()
                    require(cp.digest(tmp) == row["sha256"], f"Bad HF member: {target.name}")
                    os.link(tmp, target)  # never replace different data
                finally:
                    tmp.unlink(missing_ok=True)


def fetch(store, revision, manifest, rows, root, object_path):
    pending = {}
    for rel, row in rows.items():
        target = root/rel
        require(target.resolve() == target, "Symlinks not allowed in records")
        if target.exists():
            require(cp.digest(target) == row["sha256"], f"Existing file differs: {target}")
        else:
            pending.setdefault(row["object"], []).append((target, row))
    for key, entries in pending.items():
        with tempfile.TemporaryDirectory(dir=root) as cache:
            blob = store.download(object_path(key), revision, cache)
            require(blob.stat().st_size == manifest["objects"][key] and cp.digest(blob) == key,
                    "Bad HF object")
            unpack(blob, entries)


def restore(records):
    from participant.initial_experiment import continuity as c

    from participant.initial_experiment.continuity_snapshot import REPOSITORY
    store = c.Store(REPOSITORY)
    rev = store.head()  # Pin the private tree before reading any bytes.
    found = {}
    with tempfile.TemporaryDirectory(dir=records) as cache:
        names = [p.path for p in store.api.list_repo_tree(
            **store.repo_args, path_in_repo=c.PREFIX+"/snapshots", revision=rev)
            if p.path.endswith(".json")]
        index = "preservation/20261216/catalog.csv"
        hints = []
        if store.paths([index], rev):
            with store.download(index, rev, cache).open(encoding="utf-8-sig") as f:
                hints = [row for row in csv.reader(f) if any(name in str(row) for name in gallery_proofs())]

        def order(path):
            tag = PurePosixPath(path).stem
            return (not any(tag in row for row in hints), not any(k[-12:] in tag for k in gallery_proofs()),
                    "wrist" not in tag.lower(), "20261215" not in tag, tag)

        for filename in sorted(names, key=order):
            tag = PurePosixPath(filename).stem
            data = store.download(filename, rev, cache).read_bytes()
            for name, pin in gallery_proofs().items():
                if name in found or pin.encode() not in data:
                    continue
                manifest = json.loads(data)
                c.contents(manifest, tag)
                selected = select(manifest, name)
                if selected:
                    print(f"{name}  {tag}  {len(selected)} selected files", flush=True)
                    root = records/name
                    require(root.resolve() == root, "Symlink in archive path")
                    root.mkdir(exist_ok=True)
                    fetch(store, rev, manifest, selected, root, c.object_path)
                    found[name] = dict(snapshot=tag, manifest_sha256=c.sha(data))
            if len(found) == 2:
                return dict(revision=rev, snapshots=found)
    raise ValueError(f"Missing complete pinned records: {sorted(gallery_proofs().keys()-found.keys())}")


def segment(records, name):
    root = records/name
    require(cp.digest(root/"verified.json") == gallery_proofs()[name], f"Wrong {name} proof")
    qc = cp.read(root/"verified.json")
    for rel, field in [("launch.json", "launch_sha256"), ("result/rgbd.hdf5", "trace_sha256")]:
        require(cp.digest(root/rel) == qc[field], f"{name} changed: {rel}")
    launch = cp.read(root/"launch.json")
    meta = launch["meta"]
    capture = name == CAPTURE
    n, count = (SPLIT, SPLIT) if capture else (1824, PREFIX)
    require(launch["run"] == name and launch["cp3"] == cp.CP3 and meta["parent"] == PARENT
            and meta["mode"] == ("capture" if capture else "advance")
            and qc["verified"] is True and qc["steps"] == n
            and qc["status"] == ("save" if capture else "complete"), "Wrong CP3 run")
    result = {}
    with h5py.File(root/"result/rgbd.hdf5", "r") as trace:
        fields, actions = _trace(trace, n, meta["limit"])
        result["actions"] = actions[:count]
        for key in STATE:
            result[key] = fields[key][0 if capture else 1:count+1]
            require(np.isfinite(result[key]).all(), f"Non-finite {key}")
        if capture:
            path = root/f"events/{SPLIT:04d}.json"
            require(cp.digest(path) == qc["boundary_sha256"], "Changed capture boundary")
            event = cp.read(path)
            state = event["support_20hz"]
            refs = state["reference_steps"]
            require(event["absolute_step"] == SPLIT and event["stop"] == "save"
                    and supported_start(state) and 3 <= len(refs) <= 8
                    and all(type(k) is int and 0 <= k < SPLIT-10 for k in refs)
                    and min(np.diff(refs)) >= 10, "Invalid hand calibration")
            result["reference_steps"] = np.array(refs, np.int64)
        else:
            require(meta["capture"] == CAPTURE and qc["advance_at"] == 24
                    and launch["proof"]["capture_verification_sha256"] == gallery_proofs()[CAPTURE]
                    and fields["gripper_close_command"][:count+1].all()
                    and not (actions[:count, :, 8] < -.5).any(), "Wrong source or lost grip")
            step = 0
            while step <= 400:
                event = cp.read(root/f"events/{step:04d}.json")
                require(event["absolute_step"] == step and event["observation_sha256"] ==
                        obs_hash({k: v[step] for k, v in fields.items()}), "Wrong event frame")
                if event["decision"]["stage"] == "elbow":
                    break
                length = event["executed"]
                require(type(length) is int and 1 <= length <= 80, "Invalid decision length")
                step += length
            else:
                raise ValueError("Missing elbow dispatch")
    return result


def build_replay(records):
    first, second = (segment(records, name) for name in (CAPTURE, ADVANCE))
    # No synthetic slot. Boundary 2895 is the final capture observation. Do not repeat it.
    arrays = {k: np.concatenate((first[k], second[k])) for k in ("actions", *STATE)}
    return dict(arrays, reference_steps=first["reference_steps"])


def lanes(base):
    require(not any(k.startswith(cp.OVERRIDES) for k in os.environ), "Clear CP3 overrides first")
    subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"], check=True)
    subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv"], check=True)
    for key in ("A", "B"):
        lane = base/key
        if not lane.exists():
            with tempfile.TemporaryDirectory(dir=base) as tmp:
                src = Path(tmp)/"official"
                src.mkdir(mode=0o750)
                for args in (["init", "-q"], ["remote", "add", "origin", cp.ORIGIN],
                             ["fetch", "--depth=1", "origin", cp.CP3], ["checkout", "--detach", cp.CP3]):
                    subprocess.run(["git", *args], cwd=src, check=True,
                                   env=dict(os.environ, GIT_LFS_SKIP_SMUDGE="1"))
                src.rename(lane)
        require(lane.resolve() == lane, "Official lane may not be a symlink")
        cp.check_source(lane)
        if key == "A":
            if subprocess.run(["docker", "image", "inspect", cp.BASE],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
                subprocess.run(["./run.sh", "build"], cwd=lane, check=True)
        else:
            for row in cp.read(lane/"config/assets.lock.json")["assets"]:
                rel = row["path"]
                if rel.startswith("assets/downloads/") and not (lane/rel).exists():
                    (lane/rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(base/"A"/rel, lane/rel)
        subprocess.run(["./run.sh", "prepare"], cwd=lane, check=True)
        (lane/"participant").mkdir(exist_ok=True)
        (lane/"participant").chmod(0o750)
        cp.check_source(lane)
        require((lane/".runtime/PhyRC_Sim/Assets/Garment/Tops/Modelink/t_shirt_short.usd").is_file(),
                "Incomplete CP3 assets")
    return cp.capture(base, "docker", "image", "inspect", "--format", "{{.Id}}", cp.BASE)


def receipt_file(path, data):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as f:
        json.dump(data, f, indent=2)
    Path(f.name).rename(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=Path("/data/phyrc-neckline"))
    parser.add_argument("--records-only", action="store_true", help="Download and verify without Docker")
    args = parser.parse_args(argv)
    base = args.base.resolve()
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (base/"prepare.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        records = base/"records"
        records.mkdir(mode=0o700, exist_ok=True)
        require(records.resolve() == records, "Use a private records directory")
        receipt, target = base/"recovery.json", base/"replay.npz"
        if not receipt.exists():
            archive = restore(records)
            arrays = build_replay(records)
            with tempfile.NamedTemporaryFile(dir=base, delete=False) as out:
                np.savez(out, **arrays)
                tmp = Path(out.name)
            if target.exists():
                require(cp.digest(target) == cp.digest(tmp), "Conflicting prior replay")
                tmp.unlink()
            else:
                tmp.rename(target)
            info = dict(archive, cp3=cp.CP3, seed=18207, capture=CAPTURE, advance=ADVANCE,
                        capture_steps=SPLIT, prefix_steps=PREFIX, replay_sha256=cp.digest(target))
            receipt_file(receipt, info)
        info = cp.read(receipt)
        require(cp.digest(target) == info["replay_sha256"] and info["cp3"] == cp.CP3,
                "Replay mismatch; preserve this folder and select a fresh --base")
        if args.records_only:
            print(receipt)
            return
        ready = base/"ready.json"
        if not ready.exists():
            # Docker uses uid 1234 and the caller's group. Keep private data outside the lanes.
            old_umask = os.umask(0o027)
            try:
                image = lanes(base)
            finally:
                os.umask(old_umask)
            receipt_file(ready, dict(info, image_id=image))
        for key in ("A", "B"):
            cp.check_source(base/key)
        require(cp.read(ready)["replay_sha256"] == info["replay_sha256"], "Wrong lane receipt")
        print(ready)


if __name__ == "__main__":
    main()
