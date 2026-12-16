"""Public RGB-D practice from a development slot, with optional local CP3 diagnostics."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import time

import numpy as np

if __package__:
    from .bridge_profiles import BRIDGES, CARRY, MEASURED, TWIN
else:
    from bridge_profiles import BRIDGES, CARRY, MEASURED, TWIN


LIMIT = 1800
FIXED = 1200
# Only bilateral milestones can promote the existing bridge-selection study.
MILESTONES = ("wrists", "elbows")
TWIN_MARKS = ("left", *MILESTONES)
CARRY_MARKS = ("candidate", *MILESTONES)
R70 = "approach-5391bc929c98"
R70_LEFT = "a05ee62176be0033948150d2393482b73b9e4d62b8386c2ba5cb3237f4a71a85"

REVIEWS = (600, 900, 1200, 1500)
RETENTION = ("retain", "retain-low")
VARIANTS = ("nominal", "lower", "wide", "slower", "alternate", *RETENTION)


def horizon(variant):
    return FIXED if variant in MEASURED else LIMIT


def review_steps(variant, kind):
    if variant in MEASURED and kind == "before-entry":
        return ()  # One final diagnostic window, never an extension decision.
    if (variant not in VARIANTS or kind not in ("before-entry", "after-turn")
            or variant in RETENTION and kind != "before-entry"):
        raise ValueError("Invalid practice setting")
    return (1200, 1500) if variant in RETENTION else REVIEWS


def _review(pilot, step, samples, boundary_closed):
    decision = pilot.wrist_review(samples, boundary_closed)
    return dict(step=step, samples=samples, boundary_closed=boundary_closed,
                rule=decision["rule"], sides=decision["sides"], extend=decision["extend"])


def verify_reviews(pilot, launch, report, grips):
    """Require the exact local review sequence and reproduce each new decision."""
    variant, steps = launch["variant"], report["steps"]
    boundaries = review_steps(variant, launch["kind"])
    measured = variant in MEASURED
    if steps not in (*boundaries, horizon(variant)):
        raise ValueError("Invalid practice duration")
    if measured:
        boundaries = (FIXED,)
    elif variant not in RETENTION:
        return  # Older runs did not store the 100-sample windows.
    summary = report["summary"]
    reviews = summary.get("reviews")
    due = [step for step in boundaries if step <= steps]
    if (type(summary.get("steps")) is not int or summary["steps"] != steps
            or not isinstance(reviews, list) or len(reviews) != len(due)):
        raise ValueError("Missing practice review")
    for step, review in zip(due, reviews):
        samples = review.get("samples") if isinstance(review, dict) else None
        closed = grips[step-100:step+1].reshape(101, -1).all(axis=1)
        expected = _review(pilot, step, samples, bool(closed[-1]))
        if (review != expected or type(review["step"]) is not int
                or not measured and review["extend"] is not (step < steps)
                or review["boundary_closed"] is not expected["boundary_closed"]
                or [row[0] for row in samples] != closed[:-1].tolist()):
            raise ValueError("Inconsistent practice review")


def left_boundary(folder, meta, slot, pilot):
    """Read only the pinned R70 public boundary. Its reset clock is independent of R12."""
    path = folder/"manifest.json"
    boundary = folder/"boundary.npz"
    if (path.is_symlink() or boundary.is_symlink() or pilot.sha256(path) != R70_LEFT):
        raise ValueError("Changed R70 left milestone")
    manifest = json.loads(path.read_bytes())
    receipt = slot.verify_slot(folder/"slot_wrist.npz", parent=meta["parent"])
    if (meta["variant"] not in CARRY[1::2] or manifest["name"] != "left"
            or manifest["run"] != R70 or meta["parent"] != manifest["slot_parent"]
            or manifest["source_step"] != 884 or meta["parent_step"] != manifest["step"]
            or manifest["step"] != receipt["step"] or manifest["step"] != 420
            or manifest["receipt_sha256"] != meta["receipt_sha256"]
            or manifest["receipt_sha256"] != pilot.sha256(folder/"receipt.json")
            or manifest["reference_sha256"] != meta["reference_sha256"]
            or pilot.sha256(boundary) != manifest["boundary_sha256"]):
        raise ValueError("Unverified R70 left source")
    with np.load(boundary, allow_pickle=False) as archive:
        if sorted(archive.files) != sorted(pilot.RGBD_FIELDS):
            raise ValueError("Unexpected left boundary fields")
        frame = dict(archive)
    for key, (dtype, shape) in pilot.RGBD_FIELDS.items():
        if frame[key].shape != shape or frame[key].dtype != dtype or not np.isfinite(frame[key]).all():
            raise ValueError("Invalid left boundary observation")
    if (slot.obs_hash(frame) != receipt["observation_sha256"]
            or abs(float(frame["simulation_time_s"])-receipt["simulation_time_s"]) > 1e-9):
        raise ValueError("Left boundary or clock differs from its receipt")
    return frame


def _diagnostic(meta):
    flag = meta.get("local_sleeve_diagnostic", False)
    if type(flag) is not bool:
        raise ValueError("Expected an explicit boolean for the local sleeve diagnostic")
    return flag


def inputs(here, run, slot, pilot, *, include_setup=False):
    """Match the public reference to the opaque slot before starting Isaac."""
    setup = here / "setup.json"
    archive = run / "reference.npz"
    path = run / "slot/slot_wrist.npz"
    if not re.fullmatch("approach-[0-9a-f]{12}", here.name) or here.name != run.name:
        raise ValueError("Invalid practice run identity")
    for file in (setup, archive):
        if file.is_symlink() or not file.is_file() or file.stat().st_mode & 0o222:
            raise ValueError(f"Expected read-only {file.name}")
    meta = json.loads(setup.read_bytes())
    _diagnostic(meta)
    review_steps(meta.get("variant"), meta.get("kind"))
    if (meta.get("run") != here.name
            or type(meta.get("parent_step")) is not int or not 80 < meta["parent_step"] <= 3000):
        raise ValueError("Invalid practice setup")
    receipt = slot.verify_slot(path, parent=meta["parent"])
    step = meta["parent_step"]
    if (receipt["step"] != step or pilot.sha256(path.with_name("receipt.json")) != meta["receipt_sha256"]
            or pilot.sha256(archive) != meta["reference_sha256"]):
        raise ValueError("Practice input identity mismatch")
    with np.load(archive, allow_pickle=False) as data:
        if sorted(data.files) != sorted([*pilot.RGBD_FIELDS, "steps"]):
            raise ValueError("Expected only public reference fields")
        reference = dict(data)
    restored = meta["variant"] in CARRY[1::2]
    # The R12 public samples calibrate the static hands. Never splice R70
    # coordinates or its clock into the calibration sequence.
    if restored:
        step = 884
    steps = reference["steps"]
    if steps.dtype != np.int64 or not np.array_equal(steps, [0, *range(step-80, step+1, 10)]):
        raise ValueError("Invalid reference steps")
    for key, (dtype, shape) in pilot.RGBD_FIELDS.items():
        value = reference[key]
        if value.dtype != dtype or value.shape != (len(steps), *shape) or not np.isfinite(value).all():
            raise ValueError(f"Invalid public reference {key}")
    before = {key: reference[key][-1] for key in pilot.RGBD_FIELDS}
    clock = reference["simulation_time_s"]
    if np.any(abs(clock - clock[0] - steps/20) > steps*1e-7):
        raise ValueError("Parent observation or clock mismatch")
    if restored:
        reference["boundary"] = left_boundary(path.parent, meta, slot, pilot)
    elif (slot.obs_hash(before) != receipt["observation_sha256"]
          or abs(clock[-1] - receipt["simulation_time_s"]) > 1e-9):
        raise ValueError("Parent observation or clock mismatch")
    result = path, reference, meta["variant"], meta["kind"]
    return (*result, meta) if include_setup else result


def finish(trace, step, limit=LIMIT):
    """Keep every boundary through the terminal image, even for a rejected reset."""
    if trace.attrs["n_actions"] != step or trace.attrs["n_obs"] != step+1:
        raise ValueError("Incomplete practice trace")
    if step < limit:
        for key in list(trace):
            size = step if key == "actions" else step+1
            if trace[key].chunks:
                trace[key].resize(size, axis=0)
            else:
                data = trace[key][:size]
                del trace[key]
                trace.create_dataset(key, data=data)
    trace.attrs.update(complete=True, capacity=limit, branch=True)


def milestone_parent(run_name, name):
    """A distinct CP3-compatible slot alias, never an independent development run."""
    if not re.fullmatch("approach-[0-9a-f]{12}", run_name) or name not in (*TWIN_MARKS, "candidate"):
        raise ValueError("Invalid practice milestone identity")
    key = f"cp3-bridge-v1/{run_name}/{name}".encode()
    return "dev18207_" + hashlib.sha256(key).hexdigest()[:12]


def _proof(name, step, proof, wrists):
    hands = {"left"} if name == "left" else {"left", "right"}
    fields = {"step", "tests", "hold_intervals"}
    if name == "candidate":
        fields.update(("cue", "observations"))
    if name == "elbows":
        fields.update(("elbow_started", "hem_mm", "blue_mm", "observations"))
    if (name not in (*TWIN_MARKS, "candidate") or type(step) is not int or not isinstance(proof, dict)
            or set(proof) != fields or type(proof["step"]) is not int
            or not 0 < proof["step"] == step < FIXED or type(proof["hold_intervals"]) is not int
            or not isinstance(proof["tests"], dict) or set(proof["tests"]) != hands):
        raise ValueError("Invalid public milestone evidence")
    bound = step
    if name == "elbows":
        bound, count = proof["elbow_started"], proof["observations"]
        if (type(wrists) is not int or type(bound) is not int or not wrists <= bound < step
                or type(count) is not int or count < 4 or 4*count > step-bound or (step-bound) % 4):
            raise ValueError("Missing fresh elbow observation window")
        for key, threshold in (("hem_mm", -90), ("blue_mm", -130)):
            values = proof[key]
            if (not isinstance(values, (tuple, list)) or len(values) != 2
                    or any(type(v) not in (float, int) or not math.isfinite(v) or v < threshold for v in values)):
                raise ValueError("Invalid bilateral elbow measurements")
    minimum = 2 if name == "candidate" else 10
    tests = list(proof["tests"].values())
    for test in tests:
        if (not isinstance(test, dict) or set(test) != {"start", "end", "jaw", "inward_mm"}
                or type(test["start"]) is not int or type(test["end"]) is not int
                or not 0 <= test["start"] < test["end"] <= bound-minimum
                or test["jaw"] not in ("R0", "R1")
                or type(test["inward_mm"]) not in (int, float) or not 5 <= test["inward_mm"] <= 10):
            raise ValueError("Missing completed pre-elbow test")
    if name == "left":
        if wrists is not None or tests[0]["jaw"] != "R1" or proof["hold_intervals"] != 10:
            raise ValueError("Invalid first-left retention boundary")
        return tests[0]["start"]
    first, second = sorted(tests, key=lambda t: t["start"])
    if name == "candidate":
        if (wrists is not None or type(proof["observations"]) is not int or proof["observations"] != 3
                or proof["cue"] not in ("forearm", "visible")
                or proof["hold_intervals"] != (2 if proof["cue"] == "visible" else 0)):
            raise ValueError("Invalid pre-wrist candidate")
    if (first["end"] > second["start"]
            or name != "candidate" and not 10 <= proof["hold_intervals"] <= bound-second["end"]
            or {first["jaw"], second["jaw"]} != {"R0", "R1"}):
        raise ValueError("Expected two sequential jaw tests and a fresh hold")
    return first["start"]


def _manifest(run, folder, name, variant, proof, slot, pilot):
    launch = json.loads((run/"launch.json").read_bytes())
    alias = milestone_parent(run.name, name)
    receipt = slot.verify_slot(folder/"slot_wrist.npz", parent=alias)
    if (launch["run"] != run.name or launch["cp3"] != slot.CP3 or launch["variant"] != variant
            or variant not in BRIDGES or launch["kind"] != "before-entry"
            or launch["purpose"] != "development-approach" or launch["steps"] != FIXED
            or launch["parent"] == alias or receipt["step"] != proof["step"]
            or pilot.sha256(folder/"reference.npz") != launch["reference_sha256"]):
        raise ValueError("Mismatched milestone launch, calibration or slot")
    return dict(schema="cp3-bridge-v1", run=run.name, variant=variant, name=name, slot_parent=alias,
                source_parent=launch["parent"], source_step=launch["parent_step"],
                source_receipt_sha256=launch["receipt_sha256"], launch_sha256=pilot.sha256(run/"launch.json"),
                step=receipt["step"], simulation_time_s=receipt["simulation_time_s"],
                observation_sha256=receipt["observation_sha256"], receipt_sha256=pilot.sha256(folder/"receipt.json"),
                reference_sha256=launch["reference_sha256"], boundary_sha256=pilot.sha256(folder/"boundary.npz"),
                proof=proof)


def _write(path, write):
    with path.open("xb") as out:
        os.fchmod(out.fileno(), 0o640)
        write(out)
        out.flush()
        os.fsync(out.fileno())


def _encoded(record):
    return (json.dumps(record, allow_nan=False, sort_keys=True, separators=(",", ":"))+"\n").encode()


def _capture(env, run, slot, pilot, variant, trace, step, obs, proofs, saved):
    """Save between a public decision and the action, with no return path to the policy."""
    allowed = CARRY_MARKS if variant in CARRY else TWIN_MARKS if variant in TWIN else MILESTONES
    if not isinstance(proofs, dict) or not proofs.keys() <= set(allowed):
        raise ValueError("Invalid milestone request")
    for name, proof in proofs.items():
        if name in saved:
            raise ValueError("Repeated milestone request")
        start = _proof(name, step, proof, saved.get("wrists"))
        boundary = {key: trace[key][step] for key in pilot.RGBD_FIELDS}
        digest = slot.obs_hash(boundary)
        if digest != slot.obs_hash(obs) or not trace["gripper_close_command"][start:step+1].all():
            raise ValueError("Milestone boundary changed or grip opened")
        folder = run/"milestones"/name
        slot.save_slot(env, folder, step=step, parent=milestone_parent(run.name, name), observation_sha256=digest)
        # The initial reference carries the original calibration clock. The
        # fresh boundary belongs to the restored episode's independent clock.
        _write(folder/"reference.npz", lambda out: out.write((run/"reference.npz").read_bytes()))
        _write(folder/"boundary.npz", lambda out: np.savez_compressed(out, **boundary))
        manifest = _manifest(run, folder, name, variant, proof, slot, pilot)
        path = folder/"manifest.json"
        _write(path, lambda out: out.write(_encoded(manifest)))
        saved[name] = step
        notice = dict(name=name, step=step, manifest_sha256=pilot.sha256(path))
        print("BridgeMilestone "+json.dumps(notice, allow_nan=False), flush=True)


def verify_milestones(run, slot, pilot):
    """Verify opaque slots and public evidence against the closed run and its pinned log."""
    import h5py

    run = Path(run).absolute()
    launch = json.loads((run/"launch.json").read_bytes())
    if launch["variant"] not in BRIDGES:
        raise ValueError("Not a bridge practice")
    records = {}
    variant = launch["variant"]
    allowed = CARRY_MARKS if variant in CARRY else TWIN_MARKS if variant in TWIN else MILESTONES
    marker = "candidate" if variant in CARRY else "left"
    logged = None
    with (run/"sim.log").open("rb") as log:
        for line in log:
            if variant in (*TWIN, *CARRY) and line.startswith(b"WristStage "):
                notice = json.loads(line.split(b" ", 1)[1])
                if notice.pop("stage") == marker:
                    if logged is not None:
                        raise ValueError("Duplicate " + marker + " retention marker")
                    logged = notice
            if line.startswith(b"BridgeMilestone "):
                notice = json.loads(line.split(b" ", 1)[1])
                name = notice["name"]
                if name not in allowed or name in records:
                    raise ValueError("Unknown or repeated milestone log")
                records[name] = notice
    if (marker in records) != (logged is not None):
        raise ValueError(marker.capitalize() + " retention marker and capture disagree")
    root = run/"milestones"
    if not records and not root.exists() and not root.is_symlink():
        return {}
    if (not records or root.resolve() != root or not root.is_dir()
            or {p.name for p in root.iterdir()} != records.keys()):
        raise ValueError("Milestone inventory differs from log")
    expected = {"receipt.json", "slot_wrist.npz", "manifest.json", "reference.npz", "boundary.npz"}
    result = {}
    with h5py.File(run/"result/rgbd.hdf5", "r") as trace:
        if not trace.attrs["complete"] or trace.attrs["n_actions"] != FIXED or trace.attrs["n_obs"] != FIXED+1:
            raise ValueError("Incomplete milestone trace")
        for name, notice in records.items():
            folder = root/name
            if (folder.is_symlink() or not folder.is_dir() or {p.name for p in folder.iterdir()} != expected
                    or any(p.is_symlink() or not p.is_file() or p.stat().st_nlink != 1 for p in folder.iterdir())):
                raise ValueError("Unsafe or incomplete milestone folder")
            path = folder/"manifest.json"
            raw = path.read_bytes()
            proof = json.loads(raw)["proof"]
            step = notice["step"]
            prior = records.get("wrists", {}).get("step")
            start = _proof(name, step, proof, None if name in ("left", "candidate") else prior)
            if name == "candidate":
                if logged != proof or prior is not None and step >= prior:
                    raise ValueError("Changed or late training candidate")
                from .approach_host import verify_candidate
                verify_candidate(run, launch, trace, proof)
            if name == "left":
                if logged != proof or prior is not None and step >= prior:
                    raise ValueError("Changed or late left retention marker")
                from .approach_host import verify_left_retention
                verify_left_retention(run, launch, trace, proof)
            manifest = _manifest(run, folder, name, launch["variant"], proof, slot, pilot)
            result[name] = hashlib.sha256(raw).hexdigest()
            if (raw != _encoded(manifest) or notice != dict(name=name, step=step, manifest_sha256=result[name])
                    or not trace["gripper_close_command"][start:step+1].all()):
                raise ValueError("Changed milestone evidence")
            with np.load(folder/"boundary.npz", allow_pickle=False) as data:
                if sorted(data.files) != sorted(pilot.RGBD_FIELDS):
                    raise ValueError("Unexpected public milestone fields")
                frame = dict(data)
            for key, (dtype, shape) in pilot.RGBD_FIELDS.items():
                if (frame[key].dtype != dtype or frame[key].shape != shape
                        or not np.array_equal(frame[key], trace[key][step])):
                    raise ValueError("Milestone differs from public trace")
            if (slot.obs_hash(frame) != manifest["observation_sha256"]
                    or abs(float(frame["simulation_time_s"])-manifest["simulation_time_s"]) > 1e-9):
                raise ValueError("Milestone receipt differs from public boundary")
    return result


def run_trial(env, result, agent, slot, pilot, *, session=None, meta=None):
    """Keep scorer data in the simulator, outside the practice controller and trace."""
    enabled = _diagnostic(meta) if meta is not None else False
    if enabled != (session is not None):
        raise ValueError("Diagnostic setup and EvaluationSession disagree")
    context = None
    if enabled:
        if (meta["run"] != result.parent.name or meta["variant"] != agent.variant
                or session.active):
            raise ValueError("Unexpected diagnostic run or active EvaluationSession")
        context = dict(mode="policy", run=result.parent.name, source_commit=slot.CP3,
                       purpose="approach_sleeve_diagnostic", leaderboard_eligible=False,
                       parent=meta["parent"], parent_step=meta["parent_step"],
                       variant=meta["variant"], local_sleeve_diagnostic=True)
    try:
        _trial(env, result, agent, slot, pilot, session, context)
    finally:
        if session is not None and session.active:
            session.finish(reason="development_approach_aborted", valid=False, take_final=False)


def _trial(env, result, agent, slot, pilot, session, context):
    from PIL import Image

    result.mkdir()
    frames = result / "frames"
    frames.mkdir()
    started = time.monotonic()
    variant = getattr(agent, "variant", "nominal")
    boundaries = review_steps(variant, getattr(agent, "kind", "before-entry"))
    reviews = []
    saved = {}
    limit = horizon(variant)
    actions = np.empty((limit, 2, 9), np.float32)
    inference = np.empty(limit, np.float64)
    with pilot.rgbd_file(result / "rgbd.hdf5", limit) as trace:
        obs, _ = env.reset(seed=18207)
        if session is not None:
            # Include the restored pose at t=0. An existing sleeve is not a new exit.
            session.start(context)
            if not session.active:
                raise RuntimeError("Approach diagnostic failed to start")
        slot._held(env, 0, slot.obs_hash(obs))
        if np.any(obs["previous_action"]):
            raise ValueError("Stale reset action")
        for step in range(limit+1):
            if obs.keys() != pilot.RGBD_FIELDS.keys():
                raise ValueError("Unexpected public observation fields")
            pilot.record_boundary(trace, step, obs, actions[step-1] if step else None)
            if step % 4 == 0:
                Image.fromarray(np.concatenate(obs["rgb"], axis=1)).save(frames / f"{step:04d}.jpg", quality=92)
            if step % 100 == 0:
                print("Approach progress", step, "elapsed", round(time.monotonic()-started, 1), flush=True)
            if step == 0:
                check = agent.check(obs)
                if (not isinstance(check, dict) or type(check.get("accepted")) is not bool
                        or not isinstance(check.get("reasons"), list)):
                    raise ValueError("Malformed restore decision")
                if not check["accepted"]:
                    break
            if step == limit:
                if variant in MEASURED:
                    reviews.append(_review(pilot, step, list(agent.window), bool(obs["gripper_close_command"].all())))
                break
            if step in boundaries:
                if variant in RETENTION:
                    # The agent has consumed through step-1. Check the actual
                    # boundary grips without requesting an additional action.
                    review = _review(pilot, step, list(agent.window), bool(obs["gripper_close_command"].all()))
                    reviews.append(review)
                    extend = review["extend"]
                else:
                    extend = agent.extend()
                if type(extend) is not bool:
                    raise ValueError("Malformed extension decision")
                print("Approach review", step, "extend", extend, flush=True)
                if not extend:
                    break
            start = time.perf_counter()
            action = np.asarray(agent(obs))
            inference[step] = time.perf_counter()-start
            if (action.dtype != np.float32 or action.shape != (2, 9)
                    or not np.isfinite(action).all() or np.any(abs(action) > 1)):
                raise ValueError("Invalid practice action")
            if variant in BRIDGES:
                _capture(env, result.parent, slot, pilot, variant, trace, step, obs, agent.milestones(), saved)
            actions[step] = action
            obs, _, done, truncated, _ = env.step(action)
            if session is not None and not session.active:
                raise RuntimeError("Approach diagnostic measurement failed")
            if done or truncated:
                raise RuntimeError("Unexpected practice termination")
        digest = slot.obs_hash(obs)
        slot._held(env, step, digest)
        status = "complete" if check["accepted"] else "rejected"
        report = dict(status=status, steps=step, sim_s=step/20, elapsed_s=time.monotonic()-started,
                      observation_sha256=digest, check=check, summary=agent.summary())
        if not isinstance(report["summary"], dict):
            raise ValueError("Malformed practice summary")
        if variant in (*RETENTION, *MEASURED):
            report["summary"]["reviews"] = reviews
        payload = json.dumps(report, allow_nan=False)
        if session is not None:
            diagnostic = session.finish(reason="development_approach_"+status)
            # CP3 cannot score a rejected reset with only its initial sample.
            if (session.active or diagnostic["valid"] is not (step > 0)
                    or (step == 0 and status != "rejected")):
                raise ValueError("Invalid final approach diagnostic")
        finish(trace, step, limit)
    with (result / "actions.npz").open("xb") as stream:
        extra = dict(inference_s=inference[:step]) if variant in MEASURED else {}
        np.savez_compressed(stream, actions=actions[:step], **extra)
    with (result / "completion.json").open("x") as stream:
        stream.write(payload + "\n")
    print("Approach", status, "steps", step, flush=True)


def main():
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here), str(here / "bundle"), "/project/src/PhyRC_Sim", "/scripts"]
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    from policy_cli import install_failure_handler
    install_failure_handler()
    import pilot
    import wrist_slot as slot
    from Env_Config.Randomization import spawn_randomization_enabled
    from Policy.environment import DressingEnv

    if (os.environ.get("PHYRC_SOURCE_COMMIT") != slot.CP3
            or os.environ.get("PHYRC_SOURCE_DIRTY") != "0" or not spawn_randomization_enabled()):
        raise ValueError("Requires clean official CP3 with spawn randomization")
    run = Path("/output/approach-practice") / here.name
    path, reference, variant, kind, meta = inputs(here, run, slot, pilot, include_setup=True)
    from approach_start import Practice
    controller = None
    try:
        options = {}
        if variant in MEASURED:
            # The host rebuilt this exact bundle for both arms of the comparison.
            # Only its public entry factory crosses into the restore adapter.
            from importlib.util import spec_from_file_location, module_from_spec
            spec = spec_from_file_location("phyrc_pilot_policy", here / "bundle/policy.py")
            module = module_from_spec(spec)
            spec.loader.exec_module(module)
            controller = module.load_policy(None, None, None)
            controller.reset()
            options["entry_factory"] = controller.entry_factory
        agent = Practice(reference, variant, kind, **options)
        env = DressingEnv(profile="actor_rgbd", initial_slot=path, max_episode_steps=horizon(variant)+1)
        try:
            if _diagnostic(meta):
                from Policy.evaluation_live import EvaluationSession
                session = EvaluationSession.for_policy(env, run / "result" / "episodes")
                run_trial(env, run / "result", agent, slot, pilot, session=session, meta=meta)
            else:
                run_trial(env, run / "result", agent, slot, pilot)
        finally:
            env.close()
    finally:
        predictor = getattr(controller, "predictor", None)
        if predictor is not None:
            predictor.close()


if __name__ == "__main__":
    main()
