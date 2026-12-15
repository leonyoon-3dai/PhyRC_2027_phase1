"""Run one autonomous policy ZIP locally for 150 simulated seconds from reset.

Use a prepared official CP3 checkout. This is a fixed-step development diagnostic,
without a guide, replay prefix, training, publication or submission. The stock
CP3 launcher controls Docker networking.
"""

import argparse
from contextlib import ExitStack
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from uuid import uuid4
from zoneinfo import ZoneInfo

import numpy as np

from participant.score_first import check_zip, performance, pilot, sampler
from participant.score_first.check_zip import digest, read


STEPS = 3000
RUNNER = Path(__file__).resolve().parents[1] / "table_pickup_pilot/eval_isaac.py"
CHUNK_IMAGE = "phyrc-initial-smol:cp3"
CHUNKS = {"offline-03": "act", "offline-04": "smol"}


def write(path, data):
    with path.open("x") as file:
        json.dump(data, file, indent=2, allow_nan=False)
        file.write("\n")


def rebuild_chunk(dest, kind, checkpoint):
    """Build only with the installed packager. Never load code from a submitted ZIP."""
    if kind not in CHUNKS.values() or checkpoint is None or not Path(checkpoint).is_dir():
        raise ValueError("Expected act or smol with a checkpoint folder")
    from participant.score_first import chunk_package
    sha = chunk_package.build(dest, kind, Path(checkpoint))
    if sha != digest(dest):
        raise ValueError("Chunk builder hash mismatch")
    return sha


def reserve(root, peer, archive, seed, *, chunk=None, checkpoint=None):
    """Freeze the extracted files and check both pilot ledgers before launching."""
    name, command = pilot.runner_args(seed, STEPS)
    command.append("--record-rgbd")
    entry = root / "participant" / name
    run = root / "output/score-first" / name
    entry.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=entry.parent) as tmp, ExitStack() as locks:
        bundle = Path(tmp) / "bundle"
        sha = digest(archive)
        image = check_zip.BASE
        candidate = archive
        if chunk is not None:
            candidate = Path(tmp) / "rebuilt.zip"
            if rebuild_chunk(candidate, chunk, checkpoint) != sha:
                raise ValueError("Candidate ZIP differs from the chunk checkpoint or sources")
            image = CHUNK_IMAGE
        elif checkpoint is not None:
            raise ValueError("A checkpoint folder requires --chunk")
        check_zip.extract(candidate, bundle)
        if digest(archive) != sha:
            raise ValueError("Candidate ZIP changed during extraction")
        files = {p.relative_to(bundle).as_posix(): digest(p) for p in sorted(bundle.rglob("*")) if p.is_file()}
        if chunk is None and any(not path.endswith(".py") or path.startswith("checkpoint.") for path in files):
            raise ValueError("Expected a Python-only policy ZIP without checkpoints or Dockerfile")
        image_id = check_zip.capture(root, "docker", "image", "inspect", "--format", "{{.Id}}", image)

        # Match pilot.main's lock order so two prepared trees can check each other.
        trees = sorted([root, peer] if peer else [root])
        for tree in trees:
            guard = locks.enter_context((tree / "output/score-first-reserve.lock").open("a"))
            fcntl.flock(guard, fcntl.LOCK_EX)
        for tree in trees:
            for path in (tree / "output/score-first").glob(f"dev{seed}_*/launch.json"):
                previous = read(path)
                if previous.get("zip_sha256") == sha or previous.get("files") == files:
                    raise FileExistsError(f"Already launched {path.parent}")
        entry.mkdir()
        entry.chmod(0o750)
        bundle.rename(entry / "bundle")
        shutil.copyfile(RUNNER, entry / "pilot.py")
        (entry / "pilot.py").chmod(0o640)
        run.mkdir(parents=True)
        run.chmod(0o770)
        launch = dict(run=name, version="offline", purpose="development", seed=seed, steps=STEPS,
                      command=command, cp3=check_zip.CP3, image=image, image_id=image_id,
                      started_kst=datetime.now(ZoneInfo("Asia/Seoul")).isoformat(),
                      runner_sha256=digest(entry / "pilot.py"), launcher_sha256=digest(Path(__file__)),
                      zip_sha256=sha, files=files)
        if chunk is not None:
            launch["chunk"] = chunk
        pending = run / "launch.json.tmp"
        write(pending, launch)
        pending.rename(run / "launch.json")
    return run, command


def execute(root, run, command, *, chunk=None):
    print(run, flush=True)
    status = dict(complete=False)
    try:
        image = check_zip.BASE
        if chunk is not None:
            launch = read(run / "launch.json")
            image = CHUNK_IMAGE
            if (chunk not in CHUNKS.values() or launch.get("chunk") != chunk
                    or launch["image"] != image or not launch["image_id"]):
                raise ValueError("Chunk launch image changed")
            status.update(chunk=chunk, image=image, image_id=launch["image_id"])
        # sampler expects a mailbox to count actor requests. Use an empty,
        # host-only directory on the output filesystem. No actor is started.
        with TemporaryDirectory(dir=run) as tmp:
            scratch = Path(tmp)
            token = uuid4().hex
            (scratch / "port.txt").write_text(token)
            (scratch / ("v9port-" + token)).mkdir()
            with sampler.monitor(run, scratch, scratch):
                pilot.simulate(root, run, command, image)
        if chunk is not None and check_zip.capture(
                root, "docker", "image", "inspect", "--format", "{{.Id}}", image) != status["image_id"]:
            raise ValueError("Chunk image changed during execution")
        # pilot.simulate has checked every action, frame index and RGB-D boundary.
        timing = read(run / "result/timing.json")
        with np.load(run / "result/actions.npz", allow_pickle=False) as trace:
            inference = trace["inference_s"]
        total = float(inference.sum())
        if (timing["actions"] != STEPS or timing["prefix_steps"] or timing["stage_instruction"]
                or not np.isclose(total, timing["inference_s"], rtol=1e-9, atol=1e-8)):
            raise ValueError("Runner timing and policy trace disagree")
        status.update(complete=True, steps=STEPS, sim_s=STEPS / 20,
                      inference_s=performance.summary(map(float, inference)),
                      inference_total_s=total, sim_plus_inference_s=STEPS / 20 + total,
                      policy_load_s=timing["policy_load_s"], loop_wall_s=timing["loop_wall_s"],
                      **read(run / "resources.json"))
    except BaseException as exc:
        status["error"] = type(exc).__name__
        raise
    finally:
        try:
            write(run / "performance.json", performance.analyze(run))
        except Exception as exc:
            status["telemetry_error"] = type(exc).__name__
        write(run / "trial.json", status)
        print(json.dumps(status, allow_nan=False), flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official", required=True, type=Path)
    parser.add_argument("--peer-official", type=Path, help="Check another local CP3 launch ledger too")
    parser.add_argument("--zip", required=True, type=Path)
    parser.add_argument("--seed", required=True, choices=pilot.DEV_SEEDS, type=int)
    parser.add_argument("--chunk", choices=tuple(CHUNKS.values()))
    parser.add_argument("--checkpoint", type=Path, help="Private ACT or SmolVLA checkpoint folder")
    args = parser.parse_args(argv)
    if (args.chunk is None) != (args.checkpoint is None):
        parser.error("--chunk and --checkpoint must be given together")
    root = args.official.resolve(strict=True)
    peer = args.peer_official and args.peer_official.resolve(strict=True)
    if peer and (root / "output").samefile(peer / "output"):
        parser.error("Expected separate official output directories")
    if any(key.startswith(check_zip.OVERRIDES) for key in os.environ):
        raise ValueError("Use a clean shell without simulator overrides")
    check_zip.check_source(root)
    with (root / "output/score-first.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run, command = reserve(root, peer, args.zip, args.seed, chunk=args.chunk, checkpoint=args.checkpoint)
        execute(root, run, command, chunk=args.chunk)


if __name__ == "__main__":
    main()
