"""S02 zero-start local development pilot, 150 s on 18207 only.

Pass --official ROOT --peer-official PEER --seed 18207 to launch, or --verify
RUN to check a closed copy. Both modes require --zip, --weights and --code.
"""
import argparse
from contextlib import ExitStack
from datetime import datetime, timedelta
import fcntl
import json
import math
import os
from pathlib import Path
import re
import shutil
import tarfile
from tempfile import TemporaryDirectory
from uuid import uuid4
from zoneinfo import ZoneInfo

import numpy as np

from . import check_zip, offline_publish, offline_trial, performance, pilot, recovery_package, sampler, sleeve_score
from .check_zip import digest
from .offline_trial import RUNNER, canonical, write


STEPS = {18207: 3000}
RELEASE = dict(release="S02", model="mlp", variant="s02")
FIELDS = set(RELEASE) | {
    "run", "version", "purpose", "seed", "steps", "command", "cp3", "image", "image_id", "started_kst",
    "runner_sha256", "launcher_sha256", "zip_sha256", "files", "s02_sha256", "code", "weights_sha256",
}
REQUIRED = {"policy.py", "wrist_control/recovery_entry.py", "wrist_control/submission_entry.py",
            "wrist_control/advisor_weights.py", "wrist_control/measured_entry.py"}
SHA = re.compile("[a-f0-9]{64}")


def _read(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"Missing or unsafe {path.name}")
    data = json.loads(path.read_bytes(), object_pairs_hook=offline_trial._unique)
    if not isinstance(data, dict):
        raise ValueError(f"Invalid {path.name}")
    canonical(data)
    return data


def validate(launch):
    """S02 has its own launch identity so legacy S01 recordings remain immutable."""
    if (set(launch) != FIELDS or any(launch[k] != v for k, v in RELEASE.items())
            or launch["purpose"] != "development" or launch["version"] != "s02"
            or type(launch["seed"]) is not int or type(launch["steps"]) is not int
            or STEPS.get(launch["seed"]) != launch["steps"]
            or not re.fullmatch(r"dev18207_[0-9a-f]{12}", launch["run"])
            or not re.fullmatch("[0-9a-f]{40}", launch["code"])
            or launch["cp3"] != check_zip.CP3 or launch["image"] != check_zip.BASE
            or not re.fullmatch(r"sha256:[a-f0-9]{64}", launch["image_id"])
            or datetime.fromisoformat(launch["started_kst"]).utcoffset() != timedelta(hours=9)
            or launch["s02_sha256"] != digest(Path(__file__)) or launch["launcher_sha256"] != launch["s02_sha256"]
            or launch["runner_sha256"] != digest(RUNNER)
            or launch["weights_sha256"] != recovery_package.WEIGHTS_SHA256):
        raise ValueError("Unexpected S02 pilot identity")
    name, command = pilot.runner_args(launch["seed"], launch["steps"])
    if launch["command"] != [arg.replace(name, launch["run"]) for arg in command] + ["--record-rgbd"]:
        raise ValueError("S02 requires a 150 s fresh RGB-D pilot")
    files = launch["files"]
    if (not isinstance(files, dict) or not REQUIRED.issubset(files)
            or any(not re.fullmatch(r"(?:wrist_control/)?[a-zA-Z0-9_]+\.py", name) for name in files)
            or any(not isinstance(h, str) or not SHA.fullmatch(h) for h in (launch["zip_sha256"], *files.values()))):
        raise ValueError("Invalid S02 ZIP contents")


def rebuild(dest, archive, weights, code):
    if not re.fullmatch("[a-f0-9]{40}", code):
        raise ValueError("Expected an S02 source revision")
    rebuilt = recovery_package.build(dest, weights)
    if rebuilt != digest(dest) or rebuilt != digest(archive):
        raise ValueError("S02 ZIP differs from the local sources or weights")
    return dict(**RELEASE, code=code, weights_sha256=digest(weights), s02_sha256=digest(Path(__file__)))


def _files(folder):
    if folder.is_symlink() or any(p.is_symlink() for p in folder.rglob("*")):
        raise ValueError("Linked S02 input")
    return {p.relative_to(folder).as_posix(): digest(p) for p in sorted(folder.rglob("*")) if p.is_file()}


def _image(root):
    return check_zip.capture(root, "docker", "image", "inspect", "--format", "{{.Id}}", check_zip.BASE)


def reserve(root, peer, archive, seed, weights, code):
    """Commit the frozen launch once, under the same two ledger locks as other pilots."""
    if (type(seed) is not int or seed not in STEPS or not peer or
            (root / "output").samefile(peer / "output")):
        raise ValueError("Expected two separate CP3 trees and development seed 18207")
    name, command = pilot.runner_args(seed, STEPS[seed])
    command.append("--record-rgbd")
    entry = root / "participant" / name
    run = root / "output/score-first" / name
    entry.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=entry.parent) as tmp, ExitStack() as locks:
        bundle, candidate = Path(tmp) / "bundle", Path(tmp) / "rebuilt.zip"
        release = rebuild(candidate, archive, weights, code)
        check_zip.extract(candidate, bundle)
        files, sha = _files(bundle), digest(candidate)
        launch = dict(**release, run=name, seed=seed, steps=STEPS[seed], command=command,
                      version="s02", purpose="development", cp3=check_zip.CP3, image=check_zip.BASE,
                      image_id=_image(root), started_kst=datetime.now(ZoneInfo("Asia/Seoul")).isoformat(),
                      runner_sha256=digest(RUNNER), launcher_sha256=digest(Path(__file__)),
                      zip_sha256=sha, files=files)
        validate(launch)
        offline_publish._match_zip(candidate, sha, archive, launch)
        trees = sorted((root, peer))
        for tree in trees:
            guard = locks.enter_context((tree / "output/score-first-reserve.lock").open("a"))
            fcntl.flock(guard, fcntl.LOCK_EX)
        for tree in trees:
            for folder in ("score-first", "approach-practice"):
                for path in (tree / "output" / folder).glob("*/launch.json"):
                    prior = _read(path)
                    if (prior.get("release") == "S02" or prior.get("zip_sha256") == sha
                            or prior.get("files") == files):
                        raise FileExistsError(f"Already reserved at {path.parent}")
        entry.mkdir()
        entry.chmod(0o750)
        bundle.rename(entry / "bundle")
        shutil.copyfile(RUNNER, entry / "pilot.py")
        (entry / "pilot.py").chmod(0o640)
        run.mkdir(parents=True)
        run.chmod(0o770)
        pending = run / "launch.json.tmp"
        write(pending, launch)
        pending.rename(run / "launch.json")
    return run, command


def check_bundle(entry, launch):
    if (_files(entry / "bundle") != launch["files"] or (entry / "pilot.py").is_symlink()
            or digest(entry / "pilot.py") != launch["runner_sha256"]):
        raise ValueError("Changed S02 runner or policy bundle")


def _episode(run):
    folder, = (run / "result/episodes").iterdir()
    if folder.is_symlink() or {p.name for p in folder.iterdir()} != {"result.json", "samples.jsonl"}:
        raise ValueError("Expected a single complete CP3 episode")
    return folder


def evidence(run):
    episode = _episode(run)
    return dict(launch_sha256=digest(run / "launch.json"), actions_sha256=digest(run / "result/actions.npz"),
                timing_sha256=digest(run / "result/timing.json"), log_sha256=digest(run / "sim.log"),
                quantitative_sha256=digest(run / "quantitative.json"), result_sha256=digest(episode / "result.json"),
                samples_sha256=digest(episode / "samples.jsonl"))


def _summary(run, launch):
    timing = _read(run / "result/timing.json")
    n = launch["steps"]
    if (type(timing["actions"]) is not int or timing["actions"] != n or timing["seed"] != launch["seed"]
            or type(timing["prefix_steps"]) is not int or timing["prefix_steps"] != 0
            or timing["stage_instruction"] is not None or timing.get("prefix_sha256") is not None
            or "wrist_review" in timing or any(type(timing[k]) not in (int, float) or timing[k] < 0
                                               for k in ("policy_load_s", "loop_wall_s", "inference_s"))):
        raise ValueError("Invalid S02 timing or prefix")
    with np.load(run / "result/actions.npz", allow_pickle=False) as data:
        inference = data["inference_s"]
    total = float(inference.sum())
    if (inference.shape != (n,) or not np.isfinite(inference).all() or inference.min() < 0
            or not math.isclose(total, timing["inference_s"], rel_tol=1e-9, abs_tol=1e-8)):
        raise ValueError("Runner timing and policy trace disagree")
    resources = _read(run / "resources.json")
    if datetime.fromisoformat(resources["finished_kst"]).utcoffset() != timedelta(hours=9):
        raise ValueError("Missing completion time in KST")
    return dict(complete=True, steps=n, sim_s=n/20, inference_s=performance.summary(map(float, inference)),
                inference_total_s=total, sim_plus_inference_s=n/20+total,
                policy_load_s=timing["policy_load_s"], loop_wall_s=timing["loop_wall_s"],
                **resources, **evidence(run))


def execute(root, run, command):
    """Use the existing standalone CP3 runner with the same resource sampler."""
    print(run, flush=True)
    status = dict(complete=False)
    try:
        launch = _read(run / "launch.json")
        validate(launch)
        if launch["run"] != run.name or launch["command"] != command or run.parent != root / "output/score-first":
            raise ValueError("Changed S02 command or run")
        entry = root / "participant" / run.name
        check_bundle(entry, launch)
        if _image(root) != launch["image_id"]:
            raise ValueError("S02 image changed before launch")
        with TemporaryDirectory(dir=run) as tmp:
            scratch = Path(tmp)
            token = uuid4().hex
            (scratch / "port.txt").write_text(token)
            (scratch / ("v9port-" + token)).mkdir()
            with sampler.monitor(run, scratch, scratch):
                pilot.simulate(root, run, command, launch["image"])
        if _image(root) != launch["image_id"] or _read(run / "launch.json") != launch:
            raise ValueError("S02 image or launch changed during execution")
        status = _summary(run, launch)
    except BaseException as exc:
        status.update(complete=False, error=type(exc).__name__)
        raise
    finally:
        try:
            write(run / "performance.json", performance.analyze(run))
        except Exception as exc:
            status["telemetry_error"] = type(exc).__name__
        write(run / "trial.json", status)


def sources():
    """Compiler, closed-loop runner, and reanalysis sources in git archive."""
    return sorted({*recovery_package.sources(), Path(__file__), RUNNER,
                   *(Path(m.__file__) for m in (offline_trial, check_zip, pilot, offline_publish,
                                                sampler, performance, sleeve_score))})


def _verify_zip(launch, archive, weights, code):
    validate(launch)
    with TemporaryDirectory() as temp:
        expected = Path(temp) / "expected.zip"
        release = rebuild(expected, archive, weights, code)
        if any(launch[k] != v for k, v in release.items()):
            raise ValueError("Requested S02 revision or weights differ")
        offline_publish._match_zip(expected, digest(expected), archive, launch)


def verify_source(launch, revision, source_archive, candidate, checkpoint):
    root = Path(__file__).resolve().parents[2]
    with tarfile.open(source_archive) as archive:
        if archive.pax_headers.get("comment") != revision:
            raise ValueError("S02 source archive revision mismatch")
        members = archive.getmembers()
        for path in sources():
            name = path.resolve().relative_to(root).as_posix()
            matching = [m for m in members if m.name == name]
            if len(matching) != 1 or not matching[0].isfile() or archive.extractfile(matching[0]).read() != path.read_bytes():
                raise ValueError(f"Missing or changed S02 release source {name}")
    _verify_zip(launch, candidate, checkpoint, revision)


def verify(run, archive, weights, code):
    """Recompute trajectory checks and the official score through boundary 3000."""
    import h5py

    launch = _read(run / "launch.json")
    _verify_zip(launch, archive, weights, code)
    status = _read(run / "trial.json")
    if launch["run"] != run.name or any(status.get(k) != v for k, v in evidence(run).items()):
        raise ValueError("Changed S02 launch or evidence")
    status.pop("telemetry_error", None)
    if canonical(_summary(run, launch)) != canonical(status):
        raise ValueError("Inconsistent S02 timing or trial")
    report = _read(run / "quantitative.json")
    if report["valid"] is not True or canonical(pilot.analyze(run)) != canonical(report):
        raise ValueError("Inconsistent CP3 measurements or quantitative summary")
    with h5py.File(run / "result/rgbd.hdf5", "r") as trace:
        # CP3 settles the cloth before reset returns. The physics clock already
        # advanced during settling, while the scoring clock starts at boundary 0.
        if trace["previous_action"][0].any():
            raise ValueError("S02 must start at zero")
    folder = _episode(run)
    episode = _read(folder / "result.json")
    meta = episode["metadata"]
    n = launch["steps"]
    if (episode.get("schema_version") != "phase1-live-v4" or episode.get("reason") != f"fixed_{n}_action_horizon"
            or meta["mode"] != "policy" or meta["profile"] != "actor_rgbd" or meta["zero_policy"] is not False
            or meta.get("prefix_sha256") is not None or meta.get("checkpoint_sha256") is not None):
        raise ValueError("Expected a fresh fixed-length CP3 pilot")
    clock = dict(steps=n, replay_steps=0, advance_at=0)
    sleeve_score._replay(folder / "samples.jsonl", episode, clock, sleeve_score._official(run))
    if clock["samples_sha256"] != status["samples_sha256"] or clock["sample_count"] != n+1:
        raise ValueError("Changed S02 samples")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official", type=Path)
    parser.add_argument("--peer-official", type=Path)
    parser.add_argument("--seed", type=int, choices=tuple(STEPS))
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--code", required=True)
    args = parser.parse_args(argv)
    if args.verify:
        if any(v is not None for v in (args.official, args.peer_official, args.seed)):
            parser.error("--verify reads only the archived run and release files")
        run = args.verify
    else:
        if not (args.official and args.peer_official and args.seed):
            parser.error("Specify --official, --peer-official and --seed to launch S02")
        root, peer = args.official.resolve(strict=True), args.peer_official.resolve(strict=True)
        if any(key.startswith(check_zip.OVERRIDES) for key in os.environ):
            raise ValueError("Use a clean shell without simulator overrides")
        check_zip.check_source(root)
        check_zip.check_source(peer)
        with (root / "output/score-first.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run, command = reserve(root, peer, args.zip, args.seed, args.weights, args.code)
            execute(root, run, command)
    report = verify(run, args.zip, args.weights, args.code)
    print(json.dumps(dict(run=run.name, valid=report["valid"], raw_points=report["raw_points"],
                          success=report["success"]), allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
