"""Run or independently verify a 150 s, zero-start CP3 development candidate.

Launch on the main tree with --official, --peer-official and --seed 18207.
For a closed, copied run use --verify RUN. Supply the frozen ZIP, MLP v3 and
code revision for both operations. A launch also requires --release and
--variant. Verification can compare them to the planned values independently.
"""
import argparse
from contextlib import ExitStack
from datetime import datetime, timedelta
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tarfile
from tempfile import TemporaryDirectory
from uuid import uuid4
from zoneinfo import ZoneInfo

from participant.initial_experiment import clean_host
from . import advance_package, check_zip, offline_publish, performance, pilot, recovery_package
from . import recovery_trial, sampler, sleeve_score
from .check_zip import digest
from .offline_trial import RUNNER, canonical, write
from .recovery_trial import _episode, _files, _image, _read, _summary, check_bundle, evidence


PRIMARY, SECONDARY = clean_host.PRIMARY, clean_host.SECONDARY
STEPS = {18207: 3000}
# Preserve the original S03–S16 candidate scope when new practice profiles are added.
VARIANTS = advance_package.VARIANTS[:14]
RELEASES = tuple(f"S{i:02d}" for i in range(3, 3+len(VARIANTS)))
FIELDS = (recovery_trial.FIELDS - {"s02_sha256"}) | {"candidate_sha256"}
REQUIRED = recovery_trial.REQUIRED | {"wrist_control/advance_entry.py", "wrist_control/entry_carry.py"}


def identity(release, variant):
    if release not in RELEASES or variant not in VARIANTS:
        raise ValueError("Unknown full-start release or motion profile")
    return dict(release=release, version=release.lower(), model="mlp", variant=variant)


def validate(launch):
    """Check the exact unprefixed command, source, image and full-start entry point."""
    expected = identity(launch.get("release"), launch.get("variant"))
    if (set(launch) != FIELDS or any(launch[k] != v for k, v in expected.items())
            or launch["purpose"] != "development" or launch["cp3"] != check_zip.CP3
            or type(launch["seed"]) is not int or type(launch["steps"]) is not int
            or STEPS.get(launch["seed"]) != launch["steps"]
            or not re.fullmatch(r"dev18207_[0-9a-f]{12}", launch["run"])
            or not re.fullmatch("[0-9a-f]{40}", launch["code"])
            or launch["image"] != check_zip.BASE or not re.fullmatch(r"sha256:[a-f0-9]{64}", launch["image_id"])
            or datetime.fromisoformat(launch["started_kst"]).utcoffset() != timedelta(hours=9)
            or launch["candidate_sha256"] != digest(Path(__file__))
            or launch["launcher_sha256"] != launch["candidate_sha256"]
            or launch["runner_sha256"] != digest(RUNNER)
            or launch["weights_sha256"] != recovery_package.WEIGHTS_SHA256):
        raise ValueError("Unexpected full-start candidate identity")
    name, command = pilot.runner_args(launch["seed"], launch["steps"])
    if launch["command"] != [arg.replace(name, launch["run"]) for arg in command] + ["--record-rgbd"]:
        raise ValueError("Expected a fresh 150 s public RGB-D pilot")
    files = launch["files"]
    loader = advance_package.ENTRY.format(controller="AdvancePolicy", variant=launch["variant"])
    if (not isinstance(files, dict) or not REQUIRED.issubset(files)
            or files["policy.py"] != hashlib.sha256(loader.encode()).hexdigest()
            or any(not re.fullmatch(r"(?:wrist_control/)?[a-zA-Z0-9_]+\.py", name) for name in files)
            or any(not isinstance(h, str) or not recovery_trial.SHA.fullmatch(h)
                   for h in (launch["zip_sha256"], *files.values()))):
        raise ValueError("Wrong motion profile or full-start ZIP contents")


def rebuild(dest, archive, weights, code, release, variant):
    fields = identity(release, variant)
    if not re.fullmatch("[a-f0-9]{40}", code):
        raise ValueError("Expected a frozen source revision")
    rebuilt = advance_package.build(dest, weights, variant, practice=False)
    if rebuilt != digest(dest) or rebuilt != digest(archive):
        raise ValueError("Full-start ZIP differs from the selected policy, profile or weights")
    return dict(**fields, code=code, weights_sha256=digest(weights), candidate_sha256=digest(Path(__file__)))


def reserve(root, peer, archive, seed, weights, code, release, variant):
    """Reserve each full-start motion and release once across both development trees."""
    if (type(seed) is not int or seed not in STEPS or not peer or
            (root / "output").samefile(peer / "output")):
        raise ValueError("Expected two separate CP3 trees and development seed 18207")
    name, command = pilot.runner_args(seed, STEPS[seed])
    command.append("--record-rgbd")
    entry = root / "participant" / name
    run = root / "output/score-first" / name
    entry.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=entry.parent) as tmp, ExitStack() as locks:
        bundle, rebuilt = Path(tmp) / "bundle", Path(tmp) / "rebuilt.zip"
        fields = rebuild(rebuilt, archive, weights, code, release, variant)
        check_zip.extract(rebuilt, bundle)
        files, sha = _files(bundle), digest(rebuilt)
        launch = dict(**fields, run=name, seed=seed, steps=STEPS[seed], command=command,
                      purpose="development", cp3=check_zip.CP3, image=check_zip.BASE,
                      image_id=_image(root), started_kst=datetime.now(ZoneInfo("Asia/Seoul")).isoformat(),
                      runner_sha256=digest(RUNNER), launcher_sha256=digest(Path(__file__)),
                      zip_sha256=sha, files=files)
        validate(launch)
        offline_publish._match_zip(rebuilt, sha, archive, launch)
        trees = sorted((root, peer))
        for tree in trees:
            guard = locks.enter_context((tree / "output/score-first-reserve.lock").open("a"))
            fcntl.flock(guard, fcntl.LOCK_EX)
        for tree in trees:
            for folder in ("score-first", "approach-practice"):
                for path in (tree / "output" / folder).glob("*/launch.json"):
                    prior = _read(path)
                    # A may study this motion on a saved pose. Its loader and ZIP
                    # must differ and its outcome never qualifies as a full trial.
                    repeated = (prior.get("release") == release or prior.get("version") == release.lower()
                                or prior.get("variant") == variant)
                    if (prior.get("zip_sha256") == sha or prior.get("files") == files
                            or folder == "score-first" and repeated):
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


def execute(root, run, command):
    """Only a newly reserved, unstarted run can enter the simulator."""
    if {p.name for p in run.iterdir()} != {"launch.json"}:
        raise FileExistsError("Use --verify for an existing candidate")
    print(run, flush=True)
    status = dict(complete=False)
    try:
        launch = _read(run / "launch.json")
        validate(launch)
        if launch["run"] != run.name or launch["command"] != command or run.parent != root / "output/score-first":
            raise ValueError("Changed full-start command or run")
        entry = root / "participant" / run.name
        check_bundle(entry, launch)
        if _image(root) != launch["image_id"]:
            raise ValueError("Candidate image changed before launch")
        with TemporaryDirectory(dir=run) as tmp:
            scratch = Path(tmp)
            token = uuid4().hex
            (scratch / "port.txt").write_text(token)
            (scratch / ("v9port-" + token)).mkdir()
            with sampler.monitor(run, scratch, scratch):
                pilot.simulate(root, run, command, launch["image"])
        if _image(root) != launch["image_id"] or _read(run / "launch.json") != launch:
            raise ValueError("Candidate image or launch changed during execution")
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
    """Frozen compiler, simulator runner, telemetry and score verification inputs."""
    return sorted({*recovery_trial.sources(), *advance_package.sources(),
                   Path(__file__), Path(clean_host.__file__)})


def _verify_zip(launch, archive, weights, code):
    validate(launch)
    with TemporaryDirectory() as temp:
        expected = Path(temp) / "expected.zip"
        fields = rebuild(expected, archive, weights, code, launch["release"], launch["variant"])
        if any(launch[k] != v for k, v in fields.items()):
            raise ValueError("Requested candidate revision or weights differ")
        offline_publish._match_zip(expected, digest(expected), archive, launch)


def verify_source(launch, revision, source_archive, candidate, checkpoint):
    """Require one exact copy of each source. Archived code is never executed."""
    root = Path(__file__).resolve().parents[2]
    with tarfile.open(source_archive) as archive:
        if archive.pax_headers.get("comment") != revision:
            raise ValueError("Candidate source archive revision mismatch")
        members = archive.getmembers()
        for path in sources():
            name = path.resolve().relative_to(root).as_posix()
            matching = [m for m in members if m.name == name]
            if len(matching) != 1 or not matching[0].isfile() or archive.extractfile(matching[0]).read() != path.read_bytes():
                raise ValueError(f"Missing or changed candidate source {name}")
    _verify_zip(launch, candidate, checkpoint, revision)


def verify(run, archive, weights, code, *, release=None, variant=None):
    """Independently recompute the CP3 score from all 3,001 samples."""
    import h5py

    launch = _read(run / "launch.json")
    if ((release is not None and launch.get("release") != release)
            or (variant is not None and launch.get("variant") != variant)):
        raise ValueError("Candidate differs from the requested release or variant")
    _verify_zip(launch, archive, weights, code)
    status = _read(run / "trial.json")
    if launch["run"] != run.name or any(status.get(k) != v for k, v in evidence(run).items()):
        raise ValueError("Changed candidate launch or evidence")
    status.pop("telemetry_error", None)
    if (canonical(_summary(run, launch)) != canonical(status)
            or datetime.fromisoformat(status["finished_kst"]) < datetime.fromisoformat(launch["started_kst"])):
        raise ValueError("Inconsistent candidate timing or trial")
    report = _read(run / "quantitative.json")
    if report["valid"] is not True or canonical(pilot.analyze(run)) != canonical(report):
        raise ValueError("Inconsistent CP3 measurements or quantitative summary")
    with h5py.File(run / "result/rgbd.hdf5", "r") as trace:
        # CP3 advances the physics clock while settling the cloth before reset.
        if trace["previous_action"][0].any():
            raise ValueError("A fresh candidate cannot inherit a command")
    folder = _episode(run)
    if (folder / "samples.jsonl").is_symlink():
        raise ValueError("Linked candidate measurement file")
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
        raise ValueError("Changed candidate samples")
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
    parser.add_argument("--release", choices=RELEASES)
    parser.add_argument("--variant", choices=VARIANTS)
    args = parser.parse_args(argv)
    if args.verify:
        if any(v is not None for v in (args.official, args.peer_official, args.seed)):
            parser.error("--verify reads only the archived run and release files")
        run = args.verify
    else:
        if not (args.official and args.peer_official and args.seed and args.release and args.variant):
            parser.error("Specify both official trees, the seed, release and variant to launch")
        root, peer = args.official.resolve(strict=True), args.peer_official.resolve(strict=True)
        if (root, peer) != (PRIMARY, SECONDARY):
            raise ValueError("Use the main CP3 tree for a full-start trial")
        if any(key.startswith(check_zip.OVERRIDES) for key in os.environ):
            raise ValueError("Use a clean shell without simulator overrides")
        check_zip.check_source(root)
        check_zip.check_source(peer)
        with (root / "output/score-first.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run, command = reserve(root, peer, args.zip, args.seed, args.weights, args.code, args.release, args.variant)
            execute(root, run, command)
    report = verify(run, args.zip, args.weights, args.code, release=args.release, variant=args.variant)
    print(json.dumps(dict(run=run.name, valid=report["valid"], raw_points=report["raw_points"],
                          success=report["success"]), allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
