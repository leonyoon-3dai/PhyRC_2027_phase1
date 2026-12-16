"""Run one autonomous policy ZIP locally for 90 or 150 simulated seconds from reset.

Use --steps 3000 --review-wrists for a conditional extension at 90 seconds.
Use a prepared official CP3 checkout. This is a development diagnostic,
without a guide, replay prefix, training, publication or submission. The stock
CP3 launcher controls Docker networking.
"""

import argparse
from contextlib import ExitStack
from datetime import datetime
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from uuid import uuid4
from zoneinfo import ZoneInfo

import numpy as np

from participant.score_first import check_zip, performance, pilot, sampler
from participant.score_first.check_zip import digest, read


STEPS = 3000
REVIEW = 1800
RUNNER = Path(__file__).resolve().parents[1] / "table_pickup_pilot/eval_isaac.py"
SLOT_HELPER = Path(__file__).with_name("wrist_slot.py")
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


def _wrist_policy(files, *, installed=False):
    """Recognize only the model-free WristPolicy adapters, without loading candidate code."""
    from participant.score_first import center_package, feed_package, hold_package, low_package, offline_package
    from participant.score_first import presentation_package, roll_package, settled_package, tracked_package, trajectory_package

    def sha(text):
        return hashlib.sha256(text.encode()).hexdigest()

    for package in (offline_package, low_package, center_package, roll_package,
                    feed_package, tracked_package, settled_package, trajectory_package,
                    presentation_package, hold_package):
        if files.get("policy.py") != sha(package.ENTRY):
            continue
        modules = (*offline_package.MODULES, *getattr(package, "EXTRA", ()))
        paths = {f"wrist_control/{name}.py": name for name in modules}
        if (set(files) == {"policy.py", "wrist_control/__init__.py", *paths}
                and files["wrist_control/__init__.py"] == sha("")
                and (not installed or all(files[path] == sha(offline_package.module(name))
                                          for path, name in paths.items()))):
            return
    raise ValueError("Wrist review requires a model-free WristPolicy ZIP")


def validate_launch(run, launch):
    """Match the exact simulator command, including the *maximum* horizon."""
    seed, steps = launch.get("seed"), launch.get("steps")
    review = launch.get("review_wrists", False)
    kind = launch.get("chunk")
    s01 = "release" in launch or "wrist_control/submission_entry.py" in launch.get("files", {})
    if type(steps) is not int or type(seed) is not int or not s01 and steps not in (REVIEW, STEPS):
        raise ValueError("Invalid offline launch steps or seed")
    if "review_wrists" in launch and (review is not True or steps != STEPS or "chunk" in launch
                                      or "checkpoint" in launch or not isinstance(launch.get("files"), dict)):
        raise ValueError("Invalid offline horizon or wrist review")
    if s01:
        from . import s01_trial
        s01_trial.validate(launch)
    elif "ordinal" in launch or "wrist_control/measured_entry.py" in launch.get("files", {}):
        from .measured_trial import validate
        validate(launch, practice=False)
    name, template = pilot.runner_args(seed, steps)
    command = [arg.replace(name, run.name) for arg in template] + ["--record-rgbd"]
    if review:
        _wrist_policy(launch["files"])
        command.append("--review-wrists")
    capture = review and seed == 18207 and "wrist_control/presentation_entry.py" in launch["files"]
    if capture:
        if launch.get("slot_helper_sha256") != digest(SLOT_HELPER):
            raise ValueError("Unexpected presentation capture helper")
        command.append("--save-approach")
    elif "slot_helper_sha256" in launch:
        raise ValueError("Unexpected slot capture")
    image = CHUNK_IMAGE if kind is not None else check_zip.BASE
    if (launch.get("version") != "offline" or launch.get("purpose") != "development"
            or launch.get("run") != run.name or not re.fullmatch(f"dev{seed}_[a-f0-9]{{12}}", run.name)
            or launch.get("cp3") != check_zip.CP3 or launch.get("image") != image
            or launch.get("command") != command or "operator" in launch or "guide_model" in launch):
        raise ValueError("Expected a fresh autonomous development launch")


def canonical(value):
    """Compare JSON without equating booleans to integers or allowing nonfinite numbers."""
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))


def _unique(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("Duplicate timing field")
    return record


def _review_steps(result, review):
    """Reapply the runner's public wrist rule and cross-check the closed-grip observations."""
    import h5py
    from participant.table_pickup_pilot.eval_isaac import wrist_review
    try:
        evidence = review["diagnostics"]
        samples, boundary = evidence["samples"], evidence["boundary_closed"]
        expected = wrist_review(samples, boundary)
        if (canonical(expected) != canonical(review) or type(review["step"]) is not int
                or review["step"] != REVIEW or type(review["extend"]) is not bool
                or not isinstance(review["reason"], str) or not review["reason"].strip()):
            raise ValueError("Inconsistent wrist review")
        with h5py.File(result / "rgbd.hdf5", "r") as trace:
            if trace["previous_action"][0].any():
                raise ValueError("Expected an offline trial from reset")
            grips = trace["gripper_close_command"][REVIEW-len(samples):REVIEW+1]
        if (grips.dtype != bool or grips.shape != (len(samples)+1, 2, 1)
                or grips.all(axis=(1, 2)).tolist() != [row[0] for row in samples] + [boundary]):
            raise ValueError("Wrist review differs from public grip observations")
    except (TypeError, KeyError, AttributeError, IndexError, OSError) as exc:
        raise ValueError("Malformed wrist review or public trace") from exc
    return STEPS if review["extend"] else REVIEW


def checked_timing(run, launch, *, required=True):
    """Return the effective action count and the validated runner record."""
    validate_launch(run, launch)
    result = run / "result"
    path = result / "timing.json"
    adaptive = launch.get("review_wrists", False)
    if not path.is_file():
        if required or adaptive:
            raise ValueError("Missing offline timing")
        return launch["steps"], None
    timing = json.loads(path.read_bytes(), object_pairs_hook=_unique)
    if not isinstance(timing, dict) or ("wrist_review" in timing) != adaptive:
        raise ValueError("Unexpected or missing wrist review")
    steps = _review_steps(result, timing["wrist_review"]) if adaptive else launch["steps"]
    if (type(timing.get("actions")) is not int or timing["actions"] != steps
            or type(timing.get("seed", launch["seed"])) is not int
            or timing.get("seed", launch["seed"]) != launch["seed"]
            or type(timing.get("prefix_steps")) is not int or timing["prefix_steps"] != 0
            or timing.get("prefix_sha256") is not None or timing.get("stage_instruction", False) is not None
            or any(type(timing.get(k)) not in (int, float) or not math.isfinite(timing[k]) or timing[k] < 0
                   for k in ("inference_s", "policy_load_s", "loop_wall_s"))):
        raise ValueError("Runner timing and offline horizon disagree")
    return steps, timing


def reserve(root, peer, archive, seed, *, chunk=None, checkpoint=None, steps=STEPS, review_wrists=False,
            comparison=None, s01=None):
    """Freeze the extracted files and check both pilot ledgers before launching."""
    if s01 is not None:
        from . import s01_trial
        if (not peer or (root / "output").samefile(peer / "output") or type(seed) is not int
                or s01_trial.STEPS.get(seed) != steps or any(
                    value is not None for value in (chunk, checkpoint, comparison)) or review_wrists):
            raise ValueError("Expected an independent fixed S01 pilot")
    if (type(steps) is not int or s01 is None and steps not in (REVIEW, STEPS) or type(review_wrists) is not bool
            or review_wrists and (steps != STEPS or chunk is not None or checkpoint is not None)):
        raise ValueError("Wrist review requires 3000 steps and a model-free policy")
    name, command = pilot.runner_args(seed, steps)
    command.append("--record-rgbd")
    if review_wrists:
        command.append("--review-wrists")
    entry = root / "participant" / name
    run = root / "output/score-first" / name
    entry.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=entry.parent) as tmp, ExitStack() as locks:
        bundle = Path(tmp) / "bundle"
        sha = digest(archive)
        image = check_zip.BASE
        candidate = archive
        if s01 is not None:
            candidate = Path(tmp) / "rebuilt.zip"
            release = s01_trial.rebuild(candidate, archive, *s01)
        elif comparison is not None:
            if seed != 18207 or steps != REVIEW or not peer or chunk or checkpoint or review_wrists:
                raise ValueError("Fixed comparison requires a 90 second reset and a peer tree")
            candidate = Path(tmp) / "rebuilt.zip"
            if comparison.rebuild(candidate, archive) != sha:
                raise ValueError("Candidate changed during comparison rebuild")
            image, chunk = comparison.image, comparison.chunk
        elif chunk is not None:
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
        if ("wrist_control/submission_entry.py" in files) != (s01 is not None):
            raise ValueError("S01 requires the verified release and dedicated launcher")
        if chunk is None and any(not path.endswith(".py") or path.startswith("checkpoint.") for path in files):
            raise ValueError("Expected a Python-only policy ZIP without checkpoints or Dockerfile")
        if review_wrists:
            _wrist_policy(files, installed=True)
        image_id = check_zip.capture(root, "docker", "image", "inspect", "--format", "{{.Id}}", image)

        # Match pilot.main's lock order so two prepared trees can check each other.
        trees = sorted([root, peer] if peer else [root])
        for tree in trees:
            guard = locks.enter_context((tree / "output/score-first-reserve.lock").open("a"))
            fcntl.flock(guard, fcntl.LOCK_EX)
        if comparison is not None:
            comparison.check_ledgers(trees, sha)
        if s01 is not None:
            s01_trial.check_ledgers(trees, release, sha, seed)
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
        launch = dict(run=name, version="offline", purpose="development", seed=seed, steps=steps,
                      command=command, cp3=check_zip.CP3, image=image, image_id=image_id,
                      started_kst=datetime.now(ZoneInfo("Asia/Seoul")).isoformat(),
                      runner_sha256=digest(entry / "pilot.py"), launcher_sha256=digest(Path(__file__)),
                      zip_sha256=sha, files=files)
        if chunk is not None:
            launch["chunk"] = chunk
        if review_wrists:
            launch["review_wrists"] = True
        if review_wrists and seed == 18207 and "wrist_control/presentation_entry.py" in files:
            command.append("--save-approach")
            helper = entry / "wrist_slot.py"
            shutil.copyfile(SLOT_HELPER, helper)
            helper.chmod(0o640)
            launch["slot_helper_sha256"] = digest(helper)
        if comparison is not None:
            launch.update(comparison.metadata())
        if s01 is not None:
            launch.update(release)
        if comparison is not None or s01 is not None:
            validate_launch(run, launch)
        pending = run / "launch.json.tmp"
        write(pending, launch)
        pending.rename(run / "launch.json")
    return run, command


def execute(root, run, command, *, chunk=None):
    print(run, flush=True)
    status = dict(complete=False)
    try:
        launch = read(run / "launch.json")
        validate_launch(run, launch)
        if command != launch["command"] or chunk != launch.get("chunk"):
            raise ValueError("Offline command or policy changed")
        image = check_zip.BASE
        if chunk is not None:
            image = CHUNK_IMAGE
            if (chunk not in CHUNKS.values() or launch.get("chunk") != chunk
                    or launch["image"] != image or not launch["image_id"]):
                raise ValueError("Chunk launch image changed")
            status.update(chunk=chunk, image=image, image_id=launch["image_id"])
        if "release" in launch:
            from . import s01_trial
            s01_trial.check_bundle(root / "participant" / run.name, launch)
        if ("ordinal" in launch or "release" in launch) and check_zip.capture(
                root, "docker", "image", "inspect", "--format", "{{.Id}}", image) != launch["image_id"]:
            raise ValueError("Comparison image changed before execution")
        # sampler expects a mailbox to count actor requests. Use an empty,
        # host-only directory on the output filesystem. No actor is started.
        with TemporaryDirectory(dir=run) as tmp:
            scratch = Path(tmp)
            token = uuid4().hex
            (scratch / "port.txt").write_text(token)
            (scratch / ("v9port-" + token)).mkdir()
            with sampler.monitor(run, scratch, scratch):
                pilot.simulate(root, run, command, image)
        if (chunk is not None or "ordinal" in launch or "release" in launch) and check_zip.capture(
                root, "docker", "image", "inspect", "--format", "{{.Id}}", image) != launch["image_id"]:
            raise ValueError("Chunk image changed during execution")
        # pilot.simulate has checked every action, frame index and RGB-D boundary.
        steps, timing = checked_timing(run, launch)
        with np.load(run / "result/actions.npz", allow_pickle=False) as trace:
            inference = trace["inference_s"]
        total = float(inference.sum())
        if (inference.shape != (steps,) or not np.isfinite(inference).all() or inference.min() < 0
                or not np.isclose(total, timing["inference_s"], rtol=1e-9, atol=1e-8)):
            raise ValueError("Runner timing and policy trace disagree")
        if "ordinal" in launch:
            from .measured_trial import evidence
            status.update(evidence(run))
        if "release" in launch:
            if read(run / "launch.json") != launch:
                raise ValueError("S01 launch changed during execution")
            status.update(s01_trial.evidence(run))
        status.update(complete=True, steps=steps, sim_s=steps / 20,
                      inference_s=performance.summary(map(float, inference)),
                      inference_total_s=total, sim_plus_inference_s=steps / 20 + total,
                      policy_load_s=timing["policy_load_s"], loop_wall_s=timing["loop_wall_s"],
                      **read(run / "resources.json"))
        if "wrist_review" in timing:
            status.update(wrist_review=timing["wrist_review"], timing_sha256=digest(run / "result/timing.json"))
    except BaseException as exc:
        status.update(complete=False, error=type(exc).__name__)
        raise
    finally:
        try:
            if status.get("wrist_review") and status.get("steps") == REVIEW:
                # performance.analyze uses the launch ceiling, which is longer than this recording.
                samples = [json.loads(line) for line in (run/"performance-samples.jsonl").read_bytes().splitlines()]
                with (run/"performance-gpu.csv").open() as f:
                    metrics = performance.summarize(samples, performance.gpu_rows(f), REVIEW)
            else:
                metrics = performance.analyze(run)
            write(run / "performance.json", metrics)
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
    parser.add_argument("--steps", type=int, choices=(REVIEW, STEPS), default=STEPS)
    parser.add_argument("--review-wrists", action="store_true",
                        help="At 90 seconds, extend a model-free WristPolicy run only on public wrist evidence")
    parser.add_argument("--chunk", choices=tuple(CHUNKS.values()))
    parser.add_argument("--checkpoint", type=Path, help="Private ACT or SmolVLA checkpoint folder")
    args = parser.parse_args(argv)
    if (args.chunk is None) != (args.checkpoint is None):
        parser.error("--chunk and --checkpoint must be given together")
    if args.review_wrists and (args.steps != STEPS or args.chunk is not None):
        parser.error("--review-wrists requires --steps 3000 and a model-free WristPolicy ZIP")
    root = args.official.resolve(strict=True)
    peer = args.peer_official and args.peer_official.resolve(strict=True)
    if peer and (root / "output").samefile(peer / "output"):
        parser.error("Expected separate official output directories")
    if any(key.startswith(check_zip.OVERRIDES) for key in os.environ):
        raise ValueError("Use a clean shell without simulator overrides")
    check_zip.check_source(root)
    with (root / "output/score-first.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run, command = reserve(root, peer, args.zip, args.seed, chunk=args.chunk, checkpoint=args.checkpoint,
                               steps=args.steps, review_wrists=args.review_wrists)
        execute(root, run, command, chunk=args.chunk)


if __name__ == "__main__":
    main()
