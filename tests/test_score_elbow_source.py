"""CPU-only source checks using a sparse public trace and synthetic wrist evidence."""
import hashlib
import json

import h5py
import numpy as np
import pytest

from participant.initial_experiment.training_capture import ACTOR_CONFIG
from participant.score_first import elbow_source as source, wrist_branch as host
from participant.score_first import direct


def put(path, value):
    path.write_text(json.dumps(value))


def state(k):
    tests = dict(left=dict(start=0, end=1, inward_mm=6, jaw="R1"),
                 right=dict(start=1, end=2, inward_mm=7, jaw="R0"))
    data = dict(status="tracking", elbow_started=None, elbow_allowed=k >= 12,
                right=True, left=True, sustained=k >= 12, tests=tests, both_since=2, intervals=k-2)
    if k > 12:
        data.update(elbow_started=12, dressing=dict(allowed=["elbow"], release_options=[]))
    return data


class Recheck:
    step = -1
    started = None

    def observe(self, obs, step):
        assert step == self.step+1
        self.obs, self.step = obs, step

    def report(self):
        return state(self.step)

    def command(self, decision, evidence):
        assert "dressing" not in decision
        self.entry_guard(decision, evidence)
        if decision["stage"] == "elbow":
            self.started = self.step


@pytest.fixture
def saved(tmp_path, monkeypatch):
    run = tmp_path/"wrist-advance-012345abcdef"
    (run/"events").mkdir(parents=True)
    (run/"result").mkdir()
    meta = dict(mode="advance", variant="cuff", lead="left", parent="dev18207_012345abcdef",
                receipt_sha256="a"*64, capture="wrist-capture-012345abcdef", limit=2200)
    proof = dict(capture_verification_sha256="b"*64)
    put(run/"launch.json", dict(run=run.name, purpose="development-wrist-reset", cp3=source.wrist_slot.CP3,
                               meta=meta, proof=proof, guide_model=source.astra63.MODEL,
                               guide_effort=source.astra63.EFFORT))
    put(run/"restore-check.json", dict(accepted=True))
    path = run/"result/rgbd.hdf5"
    with h5py.File(path, "w") as f:
        f.attrs.update(complete=True, branch=True, capacity=2200, n_obs=1813, n_actions=1812, policy_hz=20)
        for name, (dtype, shape) in host.RGBD_FIELDS.items():
            f.create_dataset(name, (1813, *shape), dtype=dtype)
        f["simulation_time_s"][:] = np.arange(1813)/20
        f["gripper_close_command"][:] = True
        f.create_dataset("actions", (1812, 2, 9), dtype="float32")
    put(run/"verified.json", dict(verified=True, status="complete", steps=1812, advance_at=12,
                                 launch_sha256=source.digest(run/"launch.json"), trace_sha256=source.digest(path)))
    monkeypatch.setattr(host, "_frame", lambda fields, step: step)
    monkeypatch.setattr(source, "obs_hash", str)
    monkeypatch.setattr(source.wrist_recheck, "restored_progress", lambda *a: (Recheck(), dict(accepted=True)))
    for k in (0, 12, 24, 36):
        row = np.zeros((12, 2, 9), dtype=np.float32)
        cmd = dict(stage="elbow" if k else "retain", lead="left", first_hand="retained", second_hand="retained",
                   observation="Synthetic.", intent="Test.", check="Check both.",
                   segments=[dict(steps=12, action=row[0].tolist())])
        if k > 12:
            cmd["dressing"] = {key: values[0] for key, values in direct.DRESSING.items()}
            cmd["dressing"].update({key: [] for key in direct.VIEWS})
        index = max(0, k//12-1)
        put(run/"events"/f"{k:04d}.json", dict(
            **ACTOR_CONFIG, cli_usage_model=ACTOR_CONFIG["model"], window=0, index=index,
            step=index*12, absolute_step=k, phase="advance" if k else "recheck", executed=12,
            decision=cmd, usage=dict(input_tokens=10+index, output_tokens=1+index),
            binary_sha256=next(iter(source.astra63.CLI)), prompt_sha256="0"*64, events_sha256="1"*64,
            ticks=12, horizon_cut=0, commanded_sha256=hashlib.sha256(row.tobytes()).hexdigest(),
            observation_sha256=str(k), support_20hz=state(k)))
    return run, dict(meta, variant="exit-left"), dict(initial={}, refs=[], before={}), proof


def test_only_pre_elbow_intents_and_public_grasp_reference(saved):
    run, old, initial, before = saved
    meta, inputs, proof = source.extend(run, 36, old, initial, before)
    assert meta == dict(old, resume=run.name, prefix_steps=36, limit=1636)
    assert inputs.keys()-initial.keys() == {"prefix", "reference", "recheck_choices", "first_elbow"}
    assert inputs["first_elbow"] == 12 and list(inputs["recheck_choices"]) == [0, 12]
    assert all("dressing" not in cmd for cmd in inputs["recheck_choices"].values())
    prefix = inputs["prefix"]
    assert prefix.shape == (36, 2, 9) and prefix.dtype == np.float32
    assert proof == dict(before, resume_verified_sha256=source.digest(run/"verified.json"),
                         resume_prefix_sha256=hashlib.sha256(prefix.tobytes()).hexdigest())
    for step in (0, 1, 36):
        assert set(inputs["reference"](step)) == set(host.GRASP)
    for step in (-1, 37):
        with pytest.raises(ValueError):
            inputs["reference"](step)


@pytest.mark.parametrize("steps", [True, -1, 12, 18, 35, 1812])
def test_invalid_or_partial_boundary(saved, steps):
    run, *args = saved
    with pytest.raises(ValueError):
        source.extend(run, steps, *args)


@pytest.mark.parametrize("fault", ["launch", "verified", "capture", "proof", "history", "boundary",
                                    "recheck", "handoff", "open", "command", "lost_grip", "trace"])
def test_reject_changed_source_or_evidence(saved, fault):
    run, meta, inputs, proof = saved
    if fault in ("launch", "verified"):
        path = run/(fault+".json")
        put(path, dict(json.loads(path.read_bytes()), verified=False))
    elif fault == "capture":
        meta["receipt_sha256"] = "9"*64
    elif fault == "proof":
        proof["capture_verification_sha256"] = "d"*64
    elif fault in ("history", "boundary", "recheck", "handoff"):
        path = run/"events"/("0036.json" if fault == "boundary" else "0012.json")
        event = json.loads(path.read_bytes())
        if fault == "history":
            event["decision"]["dressing"] = {}
        elif fault == "boundary":
            event["observation_sha256"] = "wrong"
        elif fault == "recheck":
            event["support_20hz"]["sustained"] = False
        else:
            event["decision"]["second_hand"] = "unknown"
        put(path, event)
    else:
        path = run/"result/rgbd.hdf5"
        with h5py.File(path, "r+") as f:
            if fault == "lost_grip":
                f["gripper_close_command"][36, 0, 0] = False
            else:
                j = 8 if fault == "open" else 1
                f["actions"][25, 0, j] = f["previous_action"][26, 0, j] = -1.
        if fault != "trace":
            qc = run/"verified.json"
            put(qc, dict(json.loads(qc.read_bytes()), trace_sha256=source.digest(path)))
    with pytest.raises(ValueError):
        source.extend(run, 36, meta, inputs, proof)
