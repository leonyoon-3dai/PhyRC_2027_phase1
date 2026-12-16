"""Run one unscored 18207 practice on the second CP3 checkout.

The scheduler checks the official source and holds the secondary score-first.lock
across reserve and execute. The parent can still be running. Only its immutable
launch record, committed slot and matching public reference are needed.
"""
from contextlib import ExitStack
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4
from zipfile import ZipFile
from zoneinfo import ZoneInfo

import h5py
import numpy as np

from participant.table_pickup_pilot import eval_isaac as pilot
from . import approach_sim, check_zip, offline_trial, performance, sampler, wrist_slot, wrist_verify
from .check_zip import digest


HERE = Path(__file__).resolve().parent
RUNS = Path("output/approach-practice")
KINDS = ("before-entry", "after-turn")
VARIANTS = approach_sim.VARIANTS
RUNNERS = {"pilot.py": offline_trial.RUNNER, "wrist_slot.py": offline_trial.SLOT_HELPER,
           "hold_entry.py": HERE/"hold_entry.py",
           "bridge_profiles.py": HERE/"bridge_profiles.py",
           "approach_sim.py": HERE/"approach_sim.py", "approach_start.py": HERE/"approach_start.py"}
KST = ZoneInfo("Asia/Seoul")


def _command(name):
    return ["./run.sh", "python", f"/project/participant/{name}/approach_sim.py"]


def _copy(source, dest):
    if source.is_symlink() or not source.is_file() or source.stat().st_nlink != 1:
        raise ValueError(f"Unsafe input {source.name}")
    shutil.copyfile(source, dest)
    dest.chmod(0o440)


def _install(entry, candidate, parent):
    """Unpack only the approved R12 modules, without importing the ZIP entry point."""
    files = parent["files"]
    offline_trial._wrist_policy(files, installed=True)
    for folder in (entry, entry/"bundle", entry/"bundle/wrist_control"):
        folder.mkdir()
        folder.chmod(0o750)
    with ZipFile(candidate) as archive:
        if sorted(archive.namelist()) != sorted(files):
            raise ValueError("Wrong practice ZIP contents")
        for key in files:
            if key == "policy.py":
                continue
            path = entry/"bundle"/key
            path.write_bytes(archive.read(key))
            path.chmod(0o440)
            if digest(path) != files[key]:
                raise ValueError("Parent policy module changed")
    if digest(candidate) != parent["zip_sha256"]:
        raise ValueError("Practice ZIP changed")
    for name, source in RUNNERS.items():
        _copy(source, entry/name)


def _manifest(entry):
    files = {}
    for path in sorted(entry.rglob("*")):
        if "__pycache__" in path.parts:
            continue
        if path.is_symlink() or not path.is_dir() and path.stat().st_mode & 0o222:
            raise ValueError("Unsafe practice entry")
        if path.is_file():
            files[path.relative_to(entry).as_posix()] = digest(path)
    return files


def _install_comparison(entry, candidate, comparison):
    entry.mkdir(mode=0o750)
    entry.chmod(0o750)
    with TemporaryDirectory(dir=entry.parent) as tmp:
        rebuilt = Path(tmp)/"comparison.zip"
        sha = comparison.rebuild(rebuilt, candidate)
        check_zip.extract(rebuilt, entry/"bundle")
    for path in (entry/"bundle").rglob("*"):
        path.chmod(0o750 if path.is_dir() else 0o440)
    for name, source in RUNNERS.items():
        _copy(source, entry/name)
    return sha


def _left_source(source, variant):
    """Resolve the committed R70 checkpoint separately from its R12 calibration."""
    from .measured_trial import PARENTS
    left = PARENTS["r70"]
    folder = source/"milestones/left"
    if (source.name != approach_sim.R70 or folder.resolve(strict=True) != folder.absolute()
            or digest(source/"launch.json") != left["parent_launch_sha256"]
            or digest(folder/"reference.npz") != left["reference_sha256"]):
        raise ValueError("R70 left checkpoint identity mismatch")
    approach_sim.left_boundary(folder, dict(left, variant=variant), wrist_slot, pilot)
    return folder


def reserve(root, parent_dir, kind, variant, candidate, code, *, comparison=None, reservation_peer=None,
            local_sleeve_diagnostic=False):
    """Check both ledgers under their shared lock order and commit a fresh launch."""
    root = root.resolve(strict=True)
    approach_sim.review_steps(variant, kind)
    if type(local_sleeve_diagnostic) is not bool or (local_sleeve_diagnostic and (
            comparison is None or variant not in approach_sim.CARRY or kind != "before-entry")):
        raise ValueError("Local sleeve diagnostics require a measured elbow practice")
    if ((comparison is not None) != (variant in approach_sim.MEASURED)
            or comparison and (comparison.variant, comparison.code) != (variant, code)):
        raise ValueError("Practice and comparison release disagree")
    if (not re.fullmatch("[0-9a-f]{40}", code)
            or parent_dir.resolve(strict=True) != parent_dir.absolute() or parent_dir.parent.name != "score-first"
            or parent_dir.parent.parent.name != "output"
            or not re.fullmatch("dev18207_[a-f0-9]{12}", parent_dir.name)):
        raise ValueError("Expected a development approach, variant and code revision")
    parent_dir = parent_dir.absolute()
    peer = parent_dir.parents[2]
    if reservation_peer is not None:
        # Both independent lanes can now run practice. When the parent is
        # local, include the *other* ledger under exactly the same two locks.
        if (root != peer or comparison is None or variant not in approach_sim.BRIDGES
                or comparison.model != "mlp" or comparison.ordinal < 29):
            raise ValueError("Unexpected local practice parent")
        peer = reservation_peer.resolve(strict=True)
    if (root/"output").samefile(peer/"output"):
        raise ValueError("Practice requires an independent CP3 checkout")
    parent_path = parent_dir/"launch.json"
    parent_hash = digest(parent_path)
    parent = wrist_verify._read(parent_dir/"launch.json")
    offline_trial.validate_launch(parent_dir, parent)
    if ("--save-approach" not in parent["command"] or not comparison and parent["zip_sha256"] != digest(candidate)
            or parent["runner_sha256"] != digest(offline_trial.RUNNER) or not parent["image_id"]):
        raise ValueError("Expected the parent R12 ZIP and capture runner")
    slot = parent_dir/kind
    receipt = wrist_slot.verify_slot(slot/"slot_wrist.npz", parent=parent_dir.name)
    reference = parent_dir/(kind+".npz")
    if reference.is_symlink() or not reference.is_file():
        raise ValueError("Missing or unsafe public reference")
    name = "approach-"+uuid4().hex[:12]
    setup = dict(run=name, parent=parent_dir.name, kind=kind, variant=variant, code=code,
                 receipt_sha256=digest(slot/"receipt.json"), reference_sha256=digest(reference),
                 parent_step=receipt["step"], zip_sha256=parent["zip_sha256"],
                 started_kst=datetime.now(KST).isoformat())
    if local_sleeve_diagnostic:
        setup["local_sleeve_diagnostic"] = True
    image, image_id = parent["image"], parent["image_id"]
    restored = variant in approach_sim.CARRY[1::2]
    if comparison:
        from .measured_trial import PARENTS
        identity = dict(**setup, parent_launch_sha256=parent_hash)
        if not any(all(identity[k] == v for k, v in PARENTS[key].items()) for key in ("r12", "r13")):
            raise ValueError("Practice parent, receipt or public calibration mismatch")
        if restored:
            if any(identity[k] != v for k, v in PARENTS["r12"].items()):
                raise ValueError("R70 requires the original R12 calibration")
            source = parent_dir.parents[2]/RUNS/approach_sim.R70
            slot = _left_source(source, variant)
            parent_path = source/"launch.json"
            parent_hash = PARENTS["r70"]["parent_launch_sha256"]
            setup.update(parent=PARENTS["r70"]["parent"], parent_step=420,
                         receipt_sha256=digest(slot/"receipt.json"))
        setup.update(comparison.metadata(), zip_sha256=digest(candidate))
        if comparison.chunk:
            image = comparison.image
            image_id = check_zip.capture(root, "docker", "image", "inspect", "--format", "{{.Id}}", image)
    # CP3's container shares the host group, including under a private host umask.
    for folder in (root/"participant", root/RUNS):
        folder.mkdir(exist_ok=True, mode=0o750)
        mode = folder.stat().st_mode
        if mode & 0o050 != 0o050:
            folder.chmod(mode | 0o050)
    with ExitStack() as stack:
        trees = sorted((root, peer))
        for tree in trees:
            guard = stack.enter_context((tree/"output/score-first-reserve.lock").open("a"))
            fcntl.flock(guard, fcntl.LOCK_EX)
        if comparison:
            comparison.check_ledgers(trees, setup["zip_sha256"], setup["parent"])
        else:
            for tree in trees:
                for path in (tree/RUNS).glob("approach-*/launch.json"):
                    old = wrist_verify._read(path)
                    if all(old[k] == setup[k] for k in ("receipt_sha256", "variant")):
                        raise FileExistsError(f"Already reserved {path.parent.name}")

        # Stage privately. A bad reference must not consume the slot/variant pair.
        entry = Path(stack.enter_context(TemporaryDirectory(dir=root/"participant")))/name
        run = Path(stack.enter_context(TemporaryDirectory(dir=root/RUNS)))/name
        if comparison:
            if _install_comparison(entry, candidate, comparison) != setup["zip_sha256"]:
                raise ValueError("Candidate changed during practice reservation")
        else:
            _install(entry, candidate, parent)
        offline_trial.write(entry/"setup.json", setup)
        (entry/"setup.json").chmod(0o440)
        run.mkdir()
        run.chmod(0o770)
        (run/"slot").mkdir()
        (run/"slot").chmod(0o750)
        for key in ("receipt.json", "slot_wrist.npz"):
            _copy(slot/key, run/"slot"/key)
        if restored:
            for key in ("manifest.json", "boundary.npz"):
                _copy(slot/key, run/"slot"/key)
        _copy(reference, run/"reference.npz")
        approach_sim.inputs(entry, run, wrist_slot, pilot)
        if parent_hash != digest(parent_path):
            raise ValueError("Parent launch changed")
        launch = dict(**setup, purpose="development-approach", cp3=wrist_slot.CP3, command=_command(name),
                      steps=approach_sim.horizon(variant), image=image, image_id=image_id,
                      parent_launch_sha256=parent_hash, launcher_sha256=digest(Path(__file__)), files=_manifest(entry))
        if comparison:
            from .measured_trial import validate
            validate(launch, practice=True)
        offline_trial.write(run/"launch.json", launch)
        (run/"launch.json").chmod(0o440)
        entry.rename(root/"participant"/name)
        return run.rename(root/RUNS/name)


def _verify_inputs(root, run, launch):
    entry = root/"participant"/run.name
    setup = wrist_verify._read(entry/"setup.json")
    if launch.get("local_sleeve_diagnostic") is not setup.get("local_sleeve_diagnostic"):
        raise ValueError("Changed local diagnostic setting")
    if launch["variant"] in approach_sim.MEASURED or "ordinal" in launch:
        from .measured_trial import validate
        validate(launch, practice=True)
    elif launch["image"] != check_zip.BASE:
        raise ValueError("Unexpected CP3 image")
    if (launch["run"] != run.name or launch["cp3"] != wrist_slot.CP3 or launch["purpose"] != "development-approach"
            or launch["command"] != _command(run.name)
            or launch["steps"] != approach_sim.horizon(launch["variant"]) or launch != wrist_verify._read(run/"launch.json")
            or any(launch[k] != value for k, value in setup.items()) or _manifest(entry) != launch["files"]):
        raise ValueError("Practice launch or frozen files changed")
    image = check_zip.capture(root, "docker", "image", "inspect", "--format", "{{.Id}}", launch["image"])
    if image != launch["image_id"]:
        raise ValueError("CP3 image differs from the parent")
    approach_sim.inputs(entry, run, wrist_slot, pilot)


def _left_observations(reference, trace, proof):
    """Rebuild the public calibration, measured jaw test, then the 0.5 s hold."""
    from . import approach_start, forearm_review, policy

    def observation(k):
        frame = forearm_review._read(trace, k)
        frame["gripper_close_command"] = trace["gripper_close_command"][k]
        return frame

    # The checker uses the reset geometry only. No policy call or slot access.
    check = approach_start.Practice(reference, "nominal", "before-entry")
    if not check.check(observation(0))["accepted"]:
        raise ValueError("Unverified public left reference")
    test = proof["tests"]["left"]
    start, end = test["start"], test["end"]
    axis = check.support.axis
    projection = []
    for k in range(start, end+1):
        poses = zip(trace["grasp_pose_base"][k], trace["base_pose_world"][k])
        jaws = [policy.world(g[:3].astype(float), b.astype(float)) for g, b in poses]
        projection.append(np.asarray(jaws) @ axis * 1000)
    x = np.array(projection)
    inward = x[0, 1]-x[:, 1]
    if (not np.isfinite(x).all() or x[0, 1] <= x[0, 0]
            or not 5 <= inward[-1] <= 10 or round(float(inward[-1]), 2) != test["inward_mm"]
            or ((5 <= inward[:-1]) & (inward[:-1] <= 10)).any()):
        raise ValueError("Left test differs from the opposite jaw travel")
    depth = check.support.depth
    step = proof["step"]
    # Until calibrated, every pre-contact frame can affect the learned surface.
    # After calibration each reading is independent of the preceding frames.
    for k in range(step+1):
        if depth._profiles is None or k >= step-10:
            _, _, left = depth._measure(observation(k), k)
            if k >= step-10 and not left:
                raise ValueError("Left support not sustained in public RGB-D")


def verify_left_retention(run, launch, trace, proof):
    """Check the left-only training pose against the same verified R12 episode."""
    from .measured_trial import PARENTS

    if (launch["variant"] not in approach_sim.TWIN
            or any(launch.get(k) != value for k, value in PARENTS["r12"].items())
            or digest(run/"reference.npz") != launch["reference_sha256"]):
        raise ValueError("Wrong left practice source")
    test = proof["tests"]["left"]
    passed = False
    with (run/"sim.log").open("rb") as log:
        for line in log:
            if not line.startswith(b"WristEvidence "):
                continue
            event = json.loads(line.split(b" ", 1)[1], object_pairs_hook=offline_trial._unique)
            k = event["steps"]-1
            if test["end"] <= k <= proof["step"]:
                if event["tests"] != proof["tests"] or "left_invalidated" in event["event"].split("+"):
                    raise ValueError("Stale or changed left test")
                if k == test["end"] and "left_passed" in event["event"].split("+"):
                    passed = True
    if not passed:
        raise ValueError("No left pass at the recorded step")
    with np.load(run/"reference.npz", allow_pickle=False) as reference:
        _left_observations(dict(reference), trace, proof)


def _candidate_observations(reference, trace, proof, variant):
    """Recompute both tests and three public readings, with no policy calls."""
    from . import approach_start, entry_stages, forearm_review, policy

    def frame(k):
        obs = forearm_review._read(trace, k)
        obs["gripper_close_command"] = trace["gripper_close_command"][k]
        return obs

    def geometry(*args):
        entry = approach_start.PracticeEntry(*args)
        entry.profile, entry.bridge_variant = "bridge-soft", variant
        entry.length = np.linalg.norm(entry.limbs[::-1, 2]-entry.limbs[::-1, 0], axis=1)
        entry.wrist = np.linalg.norm(entry.limbs[::-1, 1]-entry.limbs[::-1, 0], axis=1)
        return entry

    check = approach_start.Practice(reference, variant, "before-entry", entry_factory=geometry)
    if not check.check(frame(0))["accepted"]:
        raise ValueError("Unverified candidate calibration")
    for side, test in proof["tests"].items():
        positions = []
        for k in range(test["start"], test["end"]+1):
            poses = zip(trace["grasp_pose_base"][k], trace["base_pose_world"][k])
            jaws = [policy.world(g[:3].astype(float), b.astype(float)) for g, b in poses]
            positions.append(np.asarray(jaws) @ check.support.axis * 1000)
        x = np.array(positions)
        jaw = int(np.argmax(x[0]) if side == "left" else np.argmin(x[0]))
        inward = (x[:, jaw]-x[0, jaw]) * (-1 if side == "left" else 1)
        if (not np.isfinite(x).all() or test["jaw"] != f"R{jaw}"
                or round(float(inward[-1]), 2) != test["inward_mm"] or not 5 <= inward[-1] <= 10
                or ((5 <= inward[:-1]) & (inward[:-1] <= 10)).any()):
            raise ValueError("Changed candidate jaw motion")
    step = proof["step"]
    if proof["cue"] == "forearm":
        rows = [entry_stages.forearm_candidate(check.entry, frame(k)) for k in range(step-2, step+1)]
        if any(m is None for m in rows) or np.max(np.ptp(rows, axis=0)) > 35:
            raise ValueError("Missing bilateral forearm cue")
    else:
        depth = check.support.depth
        for k in range(step+1):
            if depth._profiles is None or k >= step-2:
                _, right, left = depth._measure(frame(k), k)
                if k >= step-2 and not (left and right):
                    raise ValueError("Missing visible candidate")


def verify_candidate(run, launch, trace, proof):
    from .measured_trial import PARENTS
    variant = launch["variant"]
    restored = variant in approach_sim.CARRY[1::2]
    parent = PARENTS["r70" if restored else "r12"]
    if (variant not in approach_sim.CARRY or any(launch.get(k) != v for k, v in parent.items())
            or digest(run/"reference.npz") != launch["reference_sha256"]):
        raise ValueError("Wrong candidate source")
    passed = set()
    with (run/"sim.log").open("rb") as log:
        for line in log:
            if not line.startswith(b"WristEvidence "):
                continue
            event = json.loads(line.split(b" ", 1)[1], object_pairs_hook=offline_trial._unique)
            k = event["steps"]-1
            for side, test in proof["tests"].items():
                if test["end"] <= k <= proof["step"]:
                    if event["tests"].get(side) != test:
                        raise ValueError("Stale candidate test")
                    if k == test["end"] and side+"_passed" in event["event"].split("+"):
                        passed.add(side)
    if passed != {"left", "right"}:
        raise ValueError("Missing candidate travel tests")
    with np.load(run/"reference.npz", allow_pickle=False) as data:
        reference = dict(data)
    if restored:
        reference["boundary"] = approach_sim.left_boundary(run/"slot", launch, wrist_slot, pilot)
    _candidate_observations(reference, trace, proof, variant)


def _completion(run):
    result = run/"result"
    launch = wrist_verify._read(run/"launch.json")
    report = wrist_verify._read(result/"completion.json")
    if set(report) != {"status", "steps", "sim_s", "elapsed_s", "check", "summary", "observation_sha256"}:
        raise ValueError("Unexpected practice completion fields")
    steps, check = report["steps"], report["check"]
    limit = approach_sim.horizon(launch["variant"])
    accepted = report["status"] == "complete"
    if (report["status"] not in ("complete", "rejected") or type(steps) is not int
            or not 0 <= steps <= limit or (steps > 0) != accepted or not isinstance(check, dict)
            or wrist_verify._seconds(report["sim_s"]) != steps/20 or check["accepted"] is not accepted
            or not isinstance(check["reasons"], list) or not isinstance(report["summary"], dict)):
        raise ValueError("Inconsistent practice completion")
    wrist_verify._seconds(report["elapsed_s"])
    with h5py.File(result/"rgbd.hdf5", "r") as trace, np.load(result/"actions.npz", allow_pickle=False) as data:
        fields, actions = wrist_verify._trace(trace, steps, limit)
        if launch["variant"] in approach_sim.MEASURED:
            timing = data["inference_s"]
            if (timing.shape != (steps,) or timing.dtype != np.float64
                    or not np.isfinite(timing).all() or np.any(timing < 0)):
                raise ValueError("Invalid practice inference timing")
        if accepted:
            approach_sim.verify_reviews(pilot, launch, report, fields["gripper_close_command"])
        terminal = wrist_slot.obs_hash({k: value[steps] for k, value in fields.items()})
        dispatched = data["actions"]
        if (terminal != report["observation_sha256"] or dispatched.dtype != np.float32
                or not np.array_equal(dispatched, actions)):
            raise ValueError("Practice action or terminal observation mismatch")
    images = {p.name for p in (result/"frames").glob("*.jpg") if p.is_file() and not p.is_symlink()}
    if images != {f"{i:04d}.jpg" for i in range(0, steps+1, 4)}:
        raise ValueError("Incomplete practice frames")
    return report


def execute(root, run):
    """Block until a complete or rejected restore is verified. Never retry a simulator run."""
    root = root.resolve(strict=True)
    if (run.parent != root/RUNS or run.is_symlink() or not re.fullmatch("approach-[0-9a-f]{12}", run.name)
            or any(k.startswith(check_zip.OVERRIDES) for k in os.environ)):
        raise ValueError("Expected a clean secondary practice run")
    launch = wrist_verify._read(run/"launch.json")
    status = dict(complete=False, status="failed", launch_sha256=digest(run/"launch.json"))
    start = monotonic()
    with (run/"sim.log").open("x") as log:
        try:
            _verify_inputs(root, run, launch)
            # Empty actor mailbox for the shared sampler. No actor is started.
            with TemporaryDirectory(dir=run) as tmp:
                scratch, token = Path(tmp), uuid4().hex
                (scratch/"port.txt").write_text(token)
                (scratch/("v9port-"+token)).mkdir()
                with sampler.monitor(run, scratch, scratch):
                    subprocess.run(_command(run.name), cwd=root, env=dict(os.environ, PHYRC_IMAGE=launch["image"]),
                                   stdout=log, stderr=subprocess.STDOUT, check=True)
            _verify_inputs(root, run, launch)
            report = _completion(run)
            if "ordinal" in launch:
                from .measured_trial import evidence
                status.update(evidence(run))
            status.update(complete=True, **report, completion_sha256=digest(run/"result/completion.json"),
                          trace_sha256=digest(run/"result/rgbd.hdf5"))
            return report
        except BaseException as exc:
            status["error"] = type(exc).__name__
            raise
        finally:
            status.update(wall_s=monotonic()-start, finished_kst=datetime.now(KST).isoformat())
            try:
                samples = [json.loads(line) for line in (run/"performance-samples.jsonl").read_bytes().splitlines()]
                with (run/"performance-gpu.csv").open() as gpu:
                    metrics = performance.summarize(samples, performance.gpu_rows(gpu),
                                                    status.get("steps", launch["steps"]))
                offline_trial.write(run/"performance.json", metrics)
            except Exception as exc:
                status["telemetry_error"] = type(exc).__name__
            offline_trial.write(run/"trial.json", status)
