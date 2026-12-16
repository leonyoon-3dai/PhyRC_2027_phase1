"""Read a sealed wrist advance as a public action prefix for a new practice."""
import hashlib
from pathlib import Path
import re

import h5py
import numpy as np

from . import astra63, wrist_recheck, wrist_slot, wrist_verify
from .check_zip import digest
from .cuff_search import guard_entry
from .v9_service import obs_hash
from .wrist_verify import _canonical, _check, _read


def _dispatches(run, steps, inputs, fields, prefix, advance, horizon):
    """Recompute the wrist proof before retaining any of the original intents."""
    from .wrist_branch import _frame

    progress, check = wrist_recheck.restored_progress(
        inputs["initial"], inputs["refs"], inputs["before"], _frame(fields, 0))
    _check(check["accepted"] and _canonical(check) == _canonical(_read(run/"restore-check.json")),
           "Unverified wrist restore")
    progress.entry_guard = guard_entry
    choices = {}
    first = None
    step, count, usage = 0, 0, {}
    while step < steps:
        event = _read(run/"events"/f"{step:04d}.json")
        phase = "recheck" if step < advance else "advance"
        _check(event["phase"] == phase and event["absolute_step"] == step,
               "Wrong prefix phase or boundary")
        if step == advance:
            count, usage = 0, {}
        decision = event["decision"]
        if first is None:
            # Recheck the entire observation stream, not only decision frames.
            for tick in range(progress.step+1, step+1):
                progress.observe(_frame(fields, tick), tick)
            state = progress.report()
            _check(event["observation_sha256"] == obs_hash(progress.obs)
                   and "dressing" not in decision, "Changed recheck observation or early dressing")
            if step <= advance:
                _check(wrist_recheck.supported_start(state) == (step == advance),
                       "Unexpected first bilateral wrist proof")
            progress.command(decision, state)
            choices[step] = decision
            if decision["stage"] == "elbow":
                _check(step >= advance and progress.started == step, "Unverified first elbow")
                first = step
        else:
            # Check archived command bytes without feeding old reports into progress.
            state = event["support_20hz"]
            _check(state["elbow_started"] == first, "Interrupted wrist advance")
        chunk, usage = wrist_verify._actor(event, state, count, step if step < advance else step-advance,
                                           usage, 1800 if step < advance else horizon)
        end = step+len(chunk)
        _check(type(event["executed"]) is int and event["executed"] == len(chunk)
               and step < end <= steps and chunk.tobytes() == prefix[step:end].tobytes(),
               "Changed prefix action or split decision boundary")
        step, count = end, count+1

    end = _read(run/"events"/f"{steps:04d}.json")
    _check(first is not None and end["phase"] == "advance" and end["absolute_step"] == steps
           and end["step"] == steps-advance and end["support_20hz"]["elbow_started"] == first
           and end["decision"]["first_hand"] == end["decision"]["second_hand"] == "retained"
           and end["observation_sha256"] == obs_hash(_frame(fields, steps)),
           "Unverified elbow resume boundary")
    return first, choices


def extend(run, steps, meta, inputs, proof):
    """Keep the existing capture calibration and expose only public replay inputs."""
    from .wrist_branch import GRASP
    from .wrist_stream import FOCUS

    run = Path(run)
    path = run/"result/rgbd.hdf5"
    _check(type(steps) is int and steps > 0 and re.fullmatch("wrist-advance-[0-9a-f]{12}", run.name)
           and run.resolve() == run.absolute() and path.is_file() and path.resolve() == path.absolute()
           and (run/"events").is_dir() and not (run/"events").is_symlink(),
           "Expected a local wrist advance and positive prefix length")
    launch = _read(run/"launch.json")
    verified = _read(run/"verified.json")
    source = launch["meta"]
    _check(meta["variant"] in FOCUS and source["mode"] == "advance"
           and all(source[k] == meta[k] for k in ("mode", "parent", "capture", "lead", "receipt_sha256"))
           and launch["proof"] == proof and set(proof) == {"capture_verification_sha256"}
           and launch["run"] == run.name and launch["purpose"] == "development-wrist-reset"
           and launch["cp3"] == wrist_slot.CP3 and launch["guide_model"] == astra63.MODEL
           and launch["guide_effort"] == astra63.EFFORT, "Wrong source launch or wrist capture")
    advance, n = verified["advance_at"], verified["steps"]
    horizon = source["limit"]-400
    _check(verified["verified"] is True and verified["status"] == "complete"
           and verified["launch_sha256"] == digest(run/"launch.json")
           and type(advance) is int and type(n) is int and 0 <= advance <= 400
           and advance < steps < n and n-advance in (1800, 2400, 3000)
           and horizon in (1800, 3000) and n-advance <= horizon
           and verified["trace_sha256"] == digest(path), "Unverified wrist advance")
    with h5py.File(path, "r") as trace:
        fields, actions = wrist_verify._trace(trace, n, source["limit"])
        prefix = actions[:steps].copy()
        _check(not np.any(prefix[:, :, 8] < -.5) and fields["gripper_close_command"][:steps+1].all(),
               "Opening or lost grip in elbow prefix")
        first, choices = _dispatches(run, steps, inputs, fields, prefix, advance, horizon)
        arrays = {key: fields[key][:steps+1] for key in GRASP}

    def reference(step):
        if type(step) is not int or not 0 <= step <= steps:
            raise ValueError("Outside verified elbow prefix")
        return {key: value[step].copy() for key, value in arrays.items()}

    return (dict(meta, resume=run.name, prefix_steps=steps, limit=steps+400+2400),
            dict(inputs, prefix=prefix, reference=reference, recheck_choices=choices, first_elbow=first),
            dict(proof, resume_verified_sha256=digest(run/"verified.json"),
                 resume_prefix_sha256=hashlib.sha256(prefix.tobytes()).hexdigest()))
