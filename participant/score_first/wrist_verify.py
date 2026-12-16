"""Verify a closed wrist branch without running the actor or simulator.

Recompute the public 20 Hz evidence in order. Only the trusted slot verifier
hashes a private archive on save. No archive content is used for decisions.
"""
import hashlib
import json
import math
from pathlib import Path
import re

import h5py
import numpy as np

from . import direct, operator_host, v9_service, wrist_recheck, wrist_slot, wrist_stream
from .operator_progress import OperatorProgress
from .v9_host import RGBD_FIELDS, _observation


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _unique(items):
    data = dict(items)
    _check(len(data) == len(items), "Duplicate JSON fields")
    return data


def _canonical(data):
    return json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":"))


def _read(path):
    _check(path.is_file() and not path.is_symlink(), f"Missing or unsafe {path.name}")
    data = json.loads(path.read_bytes(), object_pairs_hook=_unique)
    _check(type(data) is dict, f"Invalid {path.name}")
    _canonical(data)
    return data


def _seconds(value):
    _check(type(value) in (float, int) and math.isfinite(value) and value >= 0, "Invalid branch timing")
    return float(value)


def _trace(f, n, limit):
    expected = dict(complete=True, branch=True, capacity=limit, n_obs=n+1, n_actions=n, policy_hz=20)
    for name, value in expected.items():
        actual = f.attrs.get(name)
        if isinstance(actual, np.generic):
            actual = actual.item()
        _check(type(actual) is type(value) and actual == value, "Incomplete branch trace")
    fields = dict(RGBD_FIELDS, actions=("float32", (2, 9)))
    _check(set(f) == set(fields), "Unexpected branch datasets")
    arrays = {}
    for name, (dtype, shape) in fields.items():
        _check(isinstance(f.get(name, getlink=True), h5py.HardLink), "Linked trace field")
        value = f[name]
        count = n if name == "actions" else n+1
        _check(isinstance(value, h5py.Dataset) and not value.is_virtual and not value.external
               and value.shape == (count, *shape) and value.dtype == dtype, f"Invalid trace field {name}")
        arrays[name] = value
    actions = arrays.pop("actions")[:]
    previous = arrays["previous_action"][:]
    clock = arrays["simulation_time_s"][:]
    _check(np.isfinite(actions).all() and np.all(abs(actions) <= 1)
           and not previous[0].any() and previous[1:].tobytes() == actions.tobytes()
           and np.allclose(np.diff(clock), .05, rtol=0, atol=1e-7), "Action history or clock mismatch")
    return arrays, actions


def _actor(event, state, count, relative, usage, horizon):
    for key in ("step", "ticks", "window", "index", "horizon_cut"):
        _check(type(event.get(key)) is int, f"Invalid actor {key}")
    _check(_canonical(state) == _canonical(event["support_20hz"]), "Actor support evidence differs")
    choice = direct.validate_live(event["decision"])
    schema = operator_host.schema_for(state)
    _check(set(choice) == set(schema["required"]) and choice["stage"] in schema["properties"]["stage"]["enum"],
           "Actor stage outside public evidence")
    v9_service.check_decision_identity(event)
    return v9_service.validate_dispatch(event, count, relative, usage, horizon)


def _reconstruct(run, meta, inputs, fields, actions, completion):
    n, limit = len(actions), meta["limit"]
    capture = meta["mode"] == "capture"
    clock = wrist_stream.AdvanceTime() if not capture and meta["variant"] == "cuff-balance" else None
    resume = None
    if meta["variant"] in wrist_stream.FOCUS:
        from .elbow_resume import ElbowResume
        resume = ElbowResume(meta, inputs)
    progress = OperatorProgress()
    events = set((run / "events").iterdir())
    previous, boundary, advance_at = None, 0, None
    phase_start = count = total = 0
    seconds, usage = 0., {}
    samples = hashlib.sha256()
    for step in range(n+1):
        obs = _observation({k: field[step] for k, field in fields.items()})
        digest = v9_service.obs_hash(obs)
        if step == n:
            _check(completion["observation_sha256"] == digest, "Final public observation differs")
        if not step and not capture:
            progress, check = wrist_recheck.restored_progress(
                inputs["initial"], inputs["refs"], inputs["before"], obs)
            _check(_canonical(check) == _canonical(_read(run/"restore-check.json")), "Restore evidence differs")
            if not check["accepted"]:
                _check(n == 0 and not events and completion["status"] == "rejected",
                       "Refused restore must end before dispatch")
                break
            wrist_stream.configure_advance(progress, meta["variant"])

        progress.observe(obs, step)
        if step != boundary:
            samples.update(bytes.fromhex(digest))
            continue
        path = run/"events"/f"{step:04d}.json"
        _check(path in events, f"Missing decision at {step}")
        events.remove(path)
        event = _read(path)
        base = dict(absolute_step=step, observation_sha256=digest, sample_sha256=samples.hexdigest())
        _check(type(event["absolute_step"]) is int and all(event[k] == v for k, v in base.items()),
               f"Boundary or intervening public observations differ at {step}")
        samples = hashlib.sha256()
        state = progress.report()
        proof = wrist_recheck.supported_start(state)
        if resume is None and not capture and advance_at is None and proof:
            _check(step <= wrist_stream.TEST, "Late wrist recheck")
            advance_at = step

        if clock is not None and advance_at is not None:
            state = wrist_stream.review_time(clock, state, step-advance_at)
        duration = clock.until if clock else wrist_stream.ADVANCE

        stop = chunk = None
        if resume is not None:
            state, chunk, stop = resume.visit(progress, state, obs, step)
            advance_at = resume.start
        elif capture:
            stop = "save" if proof else ("miss" if step == limit else None)
        elif advance_at is None:
            if step == wrist_stream.TEST:
                stop = "rejected"
        elif step == advance_at + duration:
            stop = "complete"
        if stop:
            expected = dict(base, stop=stop, lead=progress.lead, support_20hz=state)
            _check(step == n and completion["status"] == stop and _canonical(expected) == _canonical(event),
                   "Branch ended at the wrong boundary or with different support")
            if stop == "save":
                slot = wrist_slot.verify_slot(run/"slot/slot_wrist.npz", parent=meta["parent"])
                _check(slot["step"] == step and slot["observation_sha256"] == digest
                       and abs(slot["simulation_time_s"] - float(obs["simulation_time_s"])) <= 1e-9,
                       "Saved slot belongs to a different public boundary")
            break

        _check(step < n and "stop" not in event, "Premature branch stop")
        if capture and previous in (None, "prefix"):
            chunk = wrist_stream.source_step(step, inputs["prefix"], obs, inputs["reference"](step))
        until = limit
        if chunk is not None:
            phase = "prefix"
            expected = dict(base, phase=phase, ticks=len(chunk), executed=min(len(chunk), limit-step),
                            commanded_sha256=hashlib.sha256(chunk.tobytes()).hexdigest())
            _check(_canonical(expected) == _canonical(event), "Recorded prefix differs")
        else:
            phase = "capture" if capture else ("recheck" if advance_at is None else "advance")
            _check(event["phase"] == phase, f"Unexpected actor phase at {step}")
            if previous != phase:
                phase_start, count, usage = step, 0, {}
            horizon = wrist_stream.CAPTURE if capture else wrist_stream.ADVANCE
            if phase == "advance":
                horizon = wrist_stream.horizon(meta["variant"])
            chunk, usage = _actor(event, state, count, step-phase_start, usage, horizon)
            if resume is not None:
                _check(event.get("requested_service_tier") == "standard", "Expected standard request")
                _check((resume.free is not None) == (phase == "advance" and meta["variant"] in wrist_stream.FREE),
                       "Unexpected free sleeve transition")
            if resume is not None and resume.free is not None:
                # Reapply the release and regrasp guards against the recorded
                # public observation. Never inherit a hold from the approach.
                resume.free.command(event["decision"], obs, step)
            else:
                progress.command(event["decision"], state)
            seconds += _seconds(event["actor_seconds"])
            count += 1
            total += 1
            if resume is not None:
                until = resume.until
            elif not capture:
                until = wrist_stream.TEST if advance_at is None else advance_at+duration
        executed = chunk[:until-step]
        boundary = step + len(executed)
        _check(type(event["executed"]) is int and 0 < event["executed"] == len(executed)
               and boundary <= n and actions[step:boundary].tobytes() == executed.tobytes(),
               f"Executed command differs at {step}")
        previous = phase
    _check(not events and boundary == n, "Unexpected events or incomplete dispatch")
    _check(seconds <= _seconds(completion["elapsed_s"]), "Actor duration exceeds run")
    extra = {"replay_steps": resume.replayed or 0} if resume is not None else {}
    return dict(verified=True, status=completion["status"], steps=n, actors=total, **extra,
                advance_at=advance_at, actor_seconds=seconds)


def verify_branch(run: Path, meta: dict, inputs: dict) -> dict:
    """Check a private, closed run against its trusted launch and public parent inputs."""
    run = Path(run)
    result = run/"result"
    path = result/"rgbd.hdf5"
    _check(all(p.is_dir() and not p.is_symlink() for p in (run, result, run/"events"))
           and path.is_file() and not path.is_symlink(), "Unsafe or incomplete branch")
    try:
        completion = _read(result/"completion.json")
        n, limit = completion["steps"], meta["limit"]
        _check(type(n) is int and type(limit) is int and 0 <= n <= limit
               and _seconds(completion["sim_s"]) == n/20, "Invalid branch duration")
        if completion["status"] != "save":
            _check(not (run/"slot").exists() and not (run/"slot").is_symlink(), "Unexpected slot")
        _check(meta["lead"] in ("left", "right") and isinstance(meta["variant"], str)
               and meta["variant"], "Missing branch strategy")
        _check(re.fullmatch(r"dev18207_[0-9a-f]{12}", meta["parent"]), "Invalid branch parent")
        if meta["mode"] == "capture":
            prefix = inputs["prefix"]
            _check(0 < limit <= wrist_stream.CAPTURE and prefix.dtype == np.float32
                   and prefix.shape == (len(prefix), 2, 9) and np.isfinite(prefix).all()
                   and np.all(abs(prefix) <= 1), "Invalid public preconditioning prefix")
        else:
            _check(meta["mode"] == "advance" and meta["variant"] in wrist_stream.VARIANTS
                   and (meta["variant"] in wrist_stream.FOCUS or
                        limit == wrist_stream.TEST+wrist_stream.horizon(meta["variant"]))
                   and re.fullmatch("[0-9a-f]{64}", meta["receipt_sha256"])
                   and re.fullmatch("[a-zA-Z0-9_-]+", meta["capture"]), "Invalid restore launch")
        with h5py.File(path, "r") as trace:
            fields, actions = _trace(trace, n, limit)
            return _reconstruct(run, meta, inputs, fields, actions, completion)
    except (KeyError, TypeError, AttributeError, OverflowError, OSError) as exc:
        raise ValueError("Malformed branch evidence") from exc
