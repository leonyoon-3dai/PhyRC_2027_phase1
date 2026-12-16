"""One 60-second restored CP3 policy practice. Only public observations reach the policy."""
import json
import os
from pathlib import Path
import re
import sys
import time

import numpy as np

if __package__:
    from . import approach_sim as bridge
else:
    import bridge_tools as bridge


STEPS = 1200
VARIANTS = tuple(f"advance-{i:02d}" for i in range(34))
CONTINUOUS = (*VARIANTS[26:30], "advance-32")
RECOVERY_SOURCES = {"advance-30": "r80", "advance-31": "r82", "advance-32": "r70", "advance-33": "r82"}
LEFT_LAUNCH_SHA256 = "b5a8720c637d06e6222bf0d1c9670023e4bf83a1a5ff2de94c63babf04202eac"
REFERENCE_SHA256 = "22d403b4693b0c98dc6a68a32fe9d3025daab313e66d2d0351a4c9174f80c45e"
# Each manifest binds the public boundary, R12 calibration, trial launch, and
# private slot receipt. The slot itself is hashed but only CP3 interprets it.
WRISTS = {
    "r82": ("approach-184461d98e37", 800, "67aebd22f092032264bbd81dc7330bdd498c54d777d77802a53c845fd62a08bc"),
    "r80": ("approach-9c1fe5aef52d", 951, "e999ea06654de5502e7f3d0ef6a2b9b48401338475012d90cacd5f5d718d7348"),
}
SLOT_FILES = {"manifest.json", "slot_wrist.npz", "receipt.json", "boundary.npz"}
SOURCE_KEYS = ("source", "source_run", "source_variant", "parent", "parent_step", "kind",
               "parent_launch_sha256", "receipt_sha256", "reference_sha256", "manifest_sha256", "boundary_sha256")
CONTEXT = ("ordinal", "variant", "source", "source_run", "kind", "parent", "parent_step",
           "parent_launch_sha256", "manifest_sha256")


def check_profile(meta):
    """Continuous trials begin only at the R70 single-wrist boundary used by R82."""
    required = RECOVERY_SOURCES.get(meta["variant"])
    if required is not None and meta["source"] != required:
        raise ValueError("Recovery profile and saved observation do not match")
    active = meta["variant"] in CONTINUOUS
    if active or meta["source"] == "r70" or meta["kind"] == "left":
        if (not active or meta["source"] != "r70" or meta["kind"] != "left"
                or meta["source_run"] != bridge.R70 or meta["source_variant"] != "bridge-twin1"
                or meta["parent_step"] != 420 or meta["parent"] != bridge.milestone_parent(bridge.R70, "left")
                or meta["parent_launch_sha256"] != LEFT_LAUNCH_SHA256
                or meta["manifest_sha256"] != bridge.R70_LEFT or meta["reference_sha256"] != REFERENCE_SHA256):
            raise ValueError("Expected the frozen R70 single-wrist practice input")


def source_info(folder, source, slot, pilot):
    """Validate a milestone as recorded or as copied into the next run."""
    name = folder / "manifest.json"
    if name.is_symlink() or not name.is_file() or not re.fullmatch(r"r[1-9][0-9]{1,5}", source):
        raise ValueError("Expected a recorded development source")
    manifest = json.loads(name.read_bytes())
    run, step, kind = manifest["run"], manifest["step"], manifest["name"]
    digest = pilot.sha256(name)
    if source == "r70":
        if (kind != "left" or manifest["schema"] != "cp3-bridge-v1" or run != bridge.R70
                or step != 420 or manifest["variant"] != "bridge-twin1" or manifest["source_step"] != 884
                or digest != bridge.R70_LEFT or manifest["launch_sha256"] != LEFT_LAUNCH_SHA256):
            raise ValueError("Changed R70 single-wrist source")
        # Validate the observed left test but never import it as fresh evidence.
        bridge._proof("left", step, manifest["proof"], None)
    elif source in WRISTS:
        if (kind != "wrists" or manifest["schema"] != "cp3-bridge-v1"
                or (run, step, digest) != WRISTS[source]):
            raise ValueError("Changed original wrist source")
        bridge._proof(kind, step, manifest["proof"], None)
    else:
        if (int(source[1:]) < 87 or kind != "elbows" or manifest["schema"] != "cp3-advance-v1"
                or manifest["ordinal"] != int(source[1:]) or manifest["variant"] not in VARIANTS):
            raise ValueError("Expected a verified continuation elbow source")
        bridge._proof("wrists", manifest["wrists"]["step"], manifest["wrists"], None)
        bridge._proof(kind, step, manifest["proof"], manifest["wrists"]["step"])
    alias = bridge.milestone_parent(run, kind)
    receipt = slot.verify_slot(folder / "slot_wrist.npz", parent=alias)
    if (alias != manifest["slot_parent"] or manifest["reference_sha256"] != REFERENCE_SHA256
            or manifest["receipt_sha256"] != pilot.sha256(folder / "receipt.json")
            or manifest["boundary_sha256"] != pilot.sha256(folder / "boundary.npz")
            or receipt["step"] != step or receipt["observation_sha256"] != manifest["observation_sha256"]
            or receipt["simulation_time_s"] != manifest["simulation_time_s"]):
        raise ValueError("Unbound milestone receipt, reference or boundary")
    return dict(source=source, source_run=run, source_variant=manifest["variant"], kind=kind, parent=alias,
                parent_step=step, parent_launch_sha256=manifest["launch_sha256"], manifest_sha256=digest,
                receipt_sha256=manifest["receipt_sha256"], reference_sha256=REFERENCE_SHA256,
                boundary_sha256=manifest["boundary_sha256"])


def observations(folder, calibration, meta, slot, pilot):
    """Expose the R12 camera calibration and the chosen fresh boundary as separate public inputs."""
    if any(p.is_symlink() or not p.is_file() for p in (calibration, *(folder / k for k in SLOT_FILES))):
        raise ValueError("Missing or linked source file")
    info = source_info(folder, meta["source"], slot, pilot)
    if any(meta[k] != info[k] for k in SOURCE_KEYS) or pilot.sha256(calibration) != REFERENCE_SHA256:
        raise ValueError("Unexpected restore lineage")
    with np.load(calibration, allow_pickle=False) as data:
        reference = dict(data)
    with np.load(folder / "boundary.npz", allow_pickle=False) as data:
        boundary = dict(data)
    if set(reference) != {"steps", *pilot.RGBD_FIELDS} or set(boundary) != set(pilot.RGBD_FIELDS):
        raise ValueError("Unexpected public calibration fields")
    steps = reference["steps"]
    if steps.dtype != np.int64 or not np.array_equal(steps, [0, *range(804, 885, 10)]):
        raise ValueError("Unexpected R12 reference steps")
    for key, (dtype, shape) in pilot.RGBD_FIELDS.items():
        for value, expected in ((reference[key], (len(steps), *shape)), (boundary[key], shape)):
            if value.shape != expected or value.dtype != dtype or not np.isfinite(value).all():
                raise ValueError(f"Invalid public source field {key}")
    clock = reference["simulation_time_s"]
    manifest = json.loads((folder / "manifest.json").read_bytes())
    if (np.any(abs(clock-clock[0]-steps/20) > steps*1e-7)
            or slot.obs_hash(boundary) != manifest["observation_sha256"]
            or abs(float(boundary["simulation_time_s"])-manifest["simulation_time_s"]) > 1e-9):
        raise ValueError("Changed public boundary or calibration clock")
    return reference, boundary


def inputs(here, run, slot, pilot):
    setup = here / "setup.json"
    meta = json.loads(setup.read_bytes())
    if (not re.fullmatch(r"approach-[0-9a-f]{12}", run.name) or run.name != here.name or meta["run"] != run.name
            or meta["local_sleeve_diagnostic"] is not True or meta["steps"] != STEPS
            or meta["variant"] not in VARIANTS
            or any(p.is_symlink() or p.stat().st_mode & 0o222 for p in
                   (setup, run / "reference.npz", *(run / "slot" / k for k in SLOT_FILES)))):
        raise ValueError("Unsafe S02 continuation input")
    check_profile(meta)
    reference, boundary = observations(run / "slot", run / "reference.npz", meta, slot, pilot)
    return meta, reference, boundary


def elbow_manifest(run, folder, wrists, proof, slot, pilot):
    launch = json.loads((run / "launch.json").read_bytes())
    alias = bridge.milestone_parent(run.name, "elbows")
    receipt = slot.verify_slot(folder / "slot_wrist.npz", parent=alias)
    if (launch["run"] != run.name or launch["cp3"] != slot.CP3 or launch["steps"] != STEPS
            or receipt["step"] != proof["step"] or pilot.sha256(folder / "reference.npz") != REFERENCE_SHA256):
        raise ValueError("Unbound elbow milestone")
    return dict(schema="cp3-advance-v1", name="elbows", ordinal=launch["ordinal"], run=run.name,
                variant=launch["variant"], slot_parent=alias, source_parent=launch["parent"],
                source_step=launch["parent_step"], source_receipt_sha256=launch["receipt_sha256"],
                launch_sha256=pilot.sha256(run / "launch.json"), step=receipt["step"],
                simulation_time_s=receipt["simulation_time_s"], observation_sha256=receipt["observation_sha256"],
                receipt_sha256=pilot.sha256(folder / "receipt.json"), reference_sha256=REFERENCE_SHA256,
                boundary_sha256=pilot.sha256(folder / "boundary.npz"), wrists=wrists, proof=proof)


def _capture(env, run, agent, slot, pilot, trace, step, obs, seen):
    """Capture only the first stable elbow state, before applying its action."""
    proofs = agent.milestones()
    if not isinstance(proofs, dict) or not proofs.keys() <= {"wrists", "elbows"}:
        raise ValueError("Invalid continuation milestones")
    for name, proof in proofs.items():
        if name in seen:
            raise ValueError("Repeated milestone")
        wrist_step = seen["wrists"]["step"] if "wrists" in seen else None
        start = bridge._proof(name, step, proof, wrist_step)
        seen[name] = proof
        if name != "elbows":
            continue
        current = agent.summary()
        boundary = {k: trace[k][step] for k in pilot.RGBD_FIELDS}
        digest = slot.obs_hash(boundary)
        if (current["elbows_stable"] is not True or current["first_elbows"] != step
                or not trace["gripper_close_command"][start:step+1].all() or digest != slot.obs_hash(obs)):
            raise ValueError("Unconfirmed elbow capture")
        folder = run / "milestones/elbows"
        slot.save_slot(env, folder, step=step, parent=bridge.milestone_parent(run.name, name),
                       observation_sha256=digest)
        bridge._write(folder / "reference.npz", lambda f: f.write((run / "reference.npz").read_bytes()))
        bridge._write(folder / "boundary.npz", lambda f: np.savez_compressed(f, **boundary))
        record = elbow_manifest(run, folder, seen["wrists"], proof, slot, pilot)
        path = folder / "manifest.json"
        bridge._write(path, lambda f: f.write(bridge._encoded(record)))
        print("BridgeMilestone", json.dumps(dict(name=name, step=step, manifest_sha256=pilot.sha256(path))), flush=True)


def run_trial(env, result, agent, slot, pilot, *, session, meta):
    """The scorer is simulator-owned. The policy sees no metadata or scoring data."""
    if (meta["run"] != result.parent.name or meta["variant"] != agent.variant
            or meta["local_sleeve_diagnostic"] is not True or session.active):
        raise ValueError("Unexpected continuation identity or session")
    try:
        _trial(env, result, agent, slot, pilot, session, meta)
    finally:
        if session.active:
            session.finish(reason="development_approach_aborted", valid=False, take_final=False)


def _trial(env, result, agent, slot, pilot, session, meta):
    from PIL import Image

    result.mkdir()
    frames = result / "frames"
    frames.mkdir()
    started = time.monotonic()
    actions = np.empty((STEPS, 2, 9), np.float32)
    inference = np.empty(STEPS, np.float64)
    seen = {}
    with pilot.rgbd_file(result / "rgbd.hdf5", STEPS) as trace:
        obs, _ = env.reset(seed=18207)
        context = {k: meta[k] for k in CONTEXT}
        session.start(dict(context, run=result.parent.name, mode="policy", source_commit=slot.CP3,
                           purpose="approach_sleeve_diagnostic", leaderboard_eligible=False,
                           local_sleeve_diagnostic=True))
        slot._held(env, 0, slot.obs_hash(obs))
        if not session.active or np.any(obs["previous_action"]):
            raise ValueError("Missing initial scoring sample or stale action")
        for step in range(STEPS+1):
            if obs.keys() != pilot.RGBD_FIELDS.keys():
                raise ValueError("Unexpected public observation")
            pilot.record_boundary(trace, step, obs, actions[step-1] if step else None)
            if step % 4 == 0:
                strip = Image.fromarray(np.concatenate(obs["rgb"], axis=1))
                strip.save(frames / f"{step:04d}.jpg", quality=92)
            if step % 100 == 0:
                print("Approach progress", step, "elapsed", round(time.monotonic()-started, 1), flush=True)
            if step == 0:
                check = agent.check(obs)
                if (not isinstance(check, dict) or type(check.get("accepted")) is not bool
                        or not isinstance(check.get("reasons"), list)):
                    raise ValueError("Malformed restore decision")
                if not check["accepted"]:
                    break
            if step == STEPS:
                break
            start = time.perf_counter()
            action = np.asarray(agent(obs))
            inference[step] = time.perf_counter() - start
            if (action.dtype != np.float32 or action.shape != (2, 9) or not np.isfinite(action).all()
                    or np.any(abs(action) > 1)):
                raise ValueError("Invalid continuation action")
            _capture(env, result.parent, agent, slot, pilot, trace, step, obs, seen)
            actions[step] = action
            obs, _, done, truncated, _ = env.step(action)
            if done or truncated or not session.active:
                raise RuntimeError("Unexpected environment or scorer termination")
        digest = slot.obs_hash(obs)
        slot._held(env, step, digest)
        status = "complete" if check["accepted"] else "rejected"
        report = dict(status=status, steps=step, sim_s=step/20, elapsed_s=time.monotonic()-started,
                      observation_sha256=digest, check=check, summary=agent.summary())
        payload = json.dumps(report, allow_nan=False)
        diagnostic = session.finish(reason="development_approach_"+status)
        if session.active or diagnostic["valid"] is not (step > 0):
            raise ValueError("Invalid continuation score")
        bridge.finish(trace, step, STEPS)
    with (result / "actions.npz").open("xb") as stream:
        np.savez_compressed(stream, actions=actions[:step], inference_s=inference[:step])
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
    from Policy.evaluation_live import EvaluationSession
    from importlib.util import module_from_spec, spec_from_file_location

    if (os.environ.get("PHYRC_SOURCE_COMMIT") != slot.CP3
            or os.environ.get("PHYRC_SOURCE_DIRTY") != "0" or not spawn_randomization_enabled()):
        raise ValueError("Requires official CP3 with spawn randomization")
    run = Path("/output/approach-practice") / here.name
    meta, reference, boundary = inputs(here, run, slot, pilot)
    spec = spec_from_file_location("phyrc_pilot_policy", here / "bundle/policy.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    agent = module.load_policy(None, None, None)
    agent.reset()
    agent.restore(reference, boundary)
    path = run / "slot/slot_wrist.npz"
    slot.verify_slot(path, parent=meta["parent"])
    env = DressingEnv(profile="actor_rgbd", initial_slot=path, max_episode_steps=STEPS+1)
    try:
        session = EvaluationSession.for_policy(env, run / "result/episodes")
        run_trial(env, run / "result", agent, slot, pilot, session=session, meta=meta)
    finally:
        env.close()


if __name__ == "__main__":
    main()
