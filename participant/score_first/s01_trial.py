"""Fresh CP3 development pilots of one frozen S01 ZIP. No restore or upload.

Use --official and --peer-official with --seed to launch. Use only --verify RUN
with the same --zip, --weights and --code to check a local copy after a run.
"""
import argparse
from datetime import datetime, timedelta
import fcntl
import json
import os
from pathlib import Path
import re
import tarfile
from tempfile import TemporaryDirectory

from . import check_zip, offline_publish, offline_trial, submission_package
from .check_zip import digest


STEPS = {42: 600, 26385: 600, 18207: 3000}
RELEASE = dict(release="S01", model="mlp", variant="s01")
FIELDS = set(RELEASE) | {
    "run", "version", "purpose", "seed", "steps", "command", "cp3", "image", "image_id", "started_kst",
    "runner_sha256", "launcher_sha256", "zip_sha256", "files", "s01_sha256", "code", "weights_sha256",
}
REQUIRED = {"policy.py", "wrist_control/submission_entry.py", "wrist_control/advisor_weights.py",
            "wrist_control/measured_entry.py"}
SHA = re.compile("[0-9a-f]{64}")


def _read(path):
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"Missing or unsafe {path.name}")
    data = json.loads(path.read_bytes(), object_pairs_hook=offline_trial._unique)
    if not isinstance(data, dict):
        raise ValueError(f"Invalid {path.name}")
    offline_trial.canonical(data)
    return data


def validate(launch):
    """Additional S01 identity checks. offline_trial also checks the exact simulator command."""
    if (set(launch) != FIELDS or any(launch[k] != v for k, v in RELEASE.items())
            or type(launch["seed"]) is not int or type(launch["steps"]) is not int
            or launch["steps"] != STEPS.get(launch["seed"])
            or not isinstance(launch["code"], str) or not re.fullmatch("[0-9a-f]{40}", launch["code"])
            or not isinstance(launch["image_id"], str) or not launch["image_id"]
            or not isinstance(launch["started_kst"], str)
            or datetime.fromisoformat(launch["started_kst"]).utcoffset() != timedelta(hours=9)
            or launch["s01_sha256"] != digest(Path(__file__))
            or launch["launcher_sha256"] != digest(Path(offline_trial.__file__))
            or launch["runner_sha256"] != digest(offline_trial.RUNNER)):
        raise ValueError("Invalid S01 release, horizon or launcher")
    files = launch["files"]
    if (not isinstance(files, dict) or not REQUIRED.issubset(files)
            or any(not re.fullmatch(r"(?:wrist_control/)?[a-zA-Z0-9_]+\.py", name) for name in files)
            or any(not isinstance(h, str) or not SHA.fullmatch(h)
                   for h in (launch["zip_sha256"], launch["weights_sha256"], *files.values()))):
        raise ValueError("Invalid S01 package inventory")


def rebuild(dest, archive, weights, code):
    """Only use the installed packager. Weights are embedded in Python in the candidate."""
    if not re.fullmatch("[a-f0-9]{40}", code) or not weights.is_file():
        raise ValueError("Expected S01 release revision and weights")
    original = digest(weights)
    rebuilt = submission_package.build(dest, weights)
    if digest(weights) != original or rebuilt != digest(dest) or rebuilt != digest(archive):
        raise ValueError("S01 ZIP differs from the frozen sources or weights")
    return dict(**RELEASE, code=code, weights_sha256=original, s01_sha256=digest(Path(__file__)))


def check_ledgers(trees, release, sha, seed):
    """Called while both reservation locks are held. S01 binds all seeds to one ZIP."""
    for tree in trees:
        for path in (tree / "output/score-first").glob("dev*/launch.json"):
            prior = _read(path)
            if prior.get("release") == "S01":
                if (prior.get("seed") == seed or prior.get("zip_sha256") != sha
                        or any(prior.get(k) != v for k, v in release.items())):
                    raise FileExistsError(f"S01 already bound at {path.parent}")
                offline_trial.validate_launch(path.parent, prior)


def check_bundle(entry, launch):
    """Check the actual files immediately before dispatch, without importing the bundle."""
    bundle = entry / "bundle"
    files = {p.relative_to(bundle).as_posix(): digest(p) for p in bundle.rglob("*") if p.is_file()}
    if (files != launch["files"] or digest(entry / "pilot.py") != launch["runner_sha256"]
            or any(p.is_symlink() for p in entry.rglob("*"))):
        raise ValueError("Changed S01 runner or policy bundle")


def evidence(run):
    return dict(launch_sha256=digest(run / "launch.json"), actions_sha256=digest(run / "result/actions.npz"),
                timing_sha256=digest(run / "result/timing.json"), log_sha256=digest(run / "sim.log"),
                quantitative_sha256=digest(run / "quantitative.json"))


def _verify_zip(launch, archive, weights, code):
    validate(launch)
    with TemporaryDirectory() as temp:
        expected = Path(temp) / "expected.zip"
        release = rebuild(expected, archive, weights, code)
        if any(launch[k] != v for k, v in release.items()):
            raise ValueError("Requested S01 release differs from the launch")
        offline_publish._match_zip(expected, digest(expected), archive, launch)


def verify_source(launch, revision, source_archive, candidate, checkpoint):
    """Bind the local compiler, host and pilot to git archive without executing archived code."""
    root = Path(__file__).resolve().parents[2]
    paths = {*submission_package.sources(), Path(__file__), Path(offline_trial.__file__), offline_trial.RUNNER}
    with tarfile.open(source_archive) as archive:
        if archive.pax_headers.get("comment") != revision:
            raise ValueError("S01 source archive revision mismatch")
        for path in paths:
            name = path.resolve().relative_to(root).as_posix()
            try:
                entry = archive.getmember(name)
            except KeyError as exc:
                raise ValueError(f"Missing S01 release source {name}") from exc
            if not entry.isfile() or archive.extractfile(entry).read() != path.read_bytes():
                raise ValueError(f"Changed S01 release source {name}")
    _verify_zip(launch, candidate, checkpoint, revision)


def verify(run, archive, weights, code):
    """Independently recheck the CP3 result on a host without simulator or Docker."""
    import h5py

    launch = _read(run / "launch.json")
    _verify_zip(launch, archive, weights, code)
    trial = _read(run / "trial.json")
    if any(trial.get(k) != v for k, v in evidence(run).items()):
        raise ValueError("Changed S01 launch, timing, result, log or actions")
    report, _ = offline_publish.check_run(run, launch)
    result = run / "result"
    episode, = (result / "episodes").glob("*/result.json")
    recorded = _read(episode)
    timing = _read(result / "timing.json")
    with h5py.File(result / "rgbd.hdf5", "r") as trace:
        if (trace["previous_action"][0].any() or timing.get("seed") != launch["seed"]
                or recorded.get("reason") != f"fixed_{launch['steps']}_action_horizon"
                or recorded["metadata"].get("prefix_sha256") is not None
                or recorded["metadata"].get("checkpoint_sha256") is not None):
            raise ValueError("S01 requires an unprefixed fixed-length CP3 episode")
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
            parser.error("Specify --official, --peer-official and --seed to launch S01")
        root, peer = args.official.resolve(strict=True), args.peer_official.resolve(strict=True)
        if any(key.startswith(check_zip.OVERRIDES) for key in os.environ):
            raise ValueError("Use a clean shell without simulator overrides")
        check_zip.check_source(root)
        check_zip.check_source(peer)
        with (root / "output/score-first.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run, command = offline_trial.reserve(root, peer, args.zip, args.seed, steps=STEPS[args.seed],
                                                 s01=(args.weights, args.code))
            offline_trial.execute(root, run, command)
    report = verify(run, args.zip, args.weights, args.code)
    print(json.dumps(dict(run=run.name, valid=report["valid"], raw_points=report["raw_points"],
                          success=report["success"]), allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
