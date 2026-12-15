"""Unscored CP3 practice from a verified development slot, with public RGB-D only."""
import json
import os
from pathlib import Path
import re
import sys
import time

import numpy as np


LIMIT = 1800
FIXED = 1200
MEASURED = ("measured", "measured-low", "measured-roll", "measured-wide")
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


def inputs(here, run, slot, pilot):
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
    steps = reference["steps"]
    if steps.dtype != np.int64 or not np.array_equal(steps, [0, *range(step-80, step+1, 10)]):
        raise ValueError("Invalid reference steps")
    for key, (dtype, shape) in pilot.RGBD_FIELDS.items():
        value = reference[key]
        if value.dtype != dtype or value.shape != (len(steps), *shape) or not np.isfinite(value).all():
            raise ValueError(f"Invalid public reference {key}")
    before = {key: reference[key][-1] for key in pilot.RGBD_FIELDS}
    clock = reference["simulation_time_s"]
    if (slot.obs_hash(before) != receipt["observation_sha256"]
            or abs(clock[-1] - receipt["simulation_time_s"]) > 1e-9
            or np.any(abs(clock - clock[0] - steps/20) > steps*1e-7)):
        raise ValueError("Parent observation or clock mismatch")
    return path, reference, meta["variant"], meta["kind"]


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


def run_trial(env, result, agent, slot, pilot):
    from PIL import Image

    result.mkdir()
    frames = result / "frames"
    frames.mkdir()
    started = time.monotonic()
    variant = getattr(agent, "variant", "nominal")
    boundaries = review_steps(variant, getattr(agent, "kind", "before-entry"))
    reviews = []
    limit = horizon(variant)
    actions = np.empty((limit, 2, 9), np.float32)
    inference = np.empty(limit, np.float64)
    with pilot.rgbd_file(result / "rgbd.hdf5", limit) as trace:
        obs, _ = env.reset(seed=18207)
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
            actions[step] = action
            obs, _, done, truncated, _ = env.step(action)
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
    path, reference, variant, kind = inputs(here, run, slot, pilot)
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
            run_trial(env, run / "result", agent, slot, pilot)
        finally:
            env.close()
    finally:
        predictor = getattr(controller, "predictor", None)
        if predictor is not None:
            predictor.close()


if __name__ == "__main__":
    main()
