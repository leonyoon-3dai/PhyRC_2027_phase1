"""Synthetic left-only capture and its independent host checks. CPU only."""
import json
from types import SimpleNamespace

import h5py
import numpy as np
import pytest

from participant.score_first import approach_sim as sim, approach_start, measured_trial
from participant.score_first.entry_stages import StageEvidence
from test_score_bridge_capture import FakeEnv, PublicPractice, exercise, pilot, practice, wrists, wrist_slot


def left():
    return dict(step=14, hold_intervals=10, tests={"left": dict(start=1, end=4, jaw="R1", inward_mm=6.)})


@pytest.mark.parametrize("interruption", ["occlusion", "skipped", "open", "invalidated", "retest", "unconfirmed"])
def test_left_only_needs_eleven_fresh_boundaries(interruption):
    e = SimpleNamespace(bridge_variant=sim.TWIN[0], tested=[True, False])
    s = SimpleNamespace(closed=True, current={"left": True}, tests=left()["tests"], started=None)
    q = StageEvidence()
    for k in range(4, 40):
        if k == 12 and interruption == "skipped":
            continue
        s.step = k
        s.closed = not (k == 12 and interruption == "open")
        s.current["left"] = not (k == 12 and interruption == "occlusion")
        e.tested[0] = not (k == 12 and interruption == "unconfirmed")
        if k == 12 and interruption == "invalidated":
            s.tests = {}
        if k == 13 and interruption in ("invalidated", "retest"):
            s.tests = {"left": dict(start=10, end=k, jaw="R1", inward_mm=5.1)}
        q.observe(e, s, None)
        assert q.wrists is None and not q.ready
        if k == 23:
            assert q.pending == {"left": dict(left(), tests=s.tests, step=23)}
        else:
            assert not q.pending
    assert q.saved == {"left"}


def test_unilateral_evidence_does_not_change_other_profiles():
    e = SimpleNamespace(bridge_variant="bridge-anchor0", tested=[True, False])
    s = SimpleNamespace(closed=True, current={"left": True}, tests=left()["tests"], started=None)
    q = StageEvidence()
    for k in range(4, 21):
        s.step = k
        q.observe(e, s, None)
        assert not q.pending
    with pytest.raises(ValueError):
        sim._capture(None, None, None, None, "bridge", None, 14, None, {"left": left()}, {})


@pytest.mark.parametrize("change", ["missing", "late", "wrong", "short", "distance", "bilateral"])
def test_malformed_left_proof(change):
    proof = left()
    if change == "missing": proof["tests"] = {}
    if change == "late": proof["tests"]["left"]["end"] = 5
    if change == "wrong": proof["tests"]["left"]["jaw"] = "R0"
    if change == "short": proof["hold_intervals"] = 9
    if change == "distance": proof["tests"]["left"]["inward_mm"] = 10.1
    with pytest.raises(ValueError):
        sim._proof("left", 14, proof, 10 if change == "bilateral" else None)


def test_twin_capture_continues_and_verifies_left_replay(exercise, monkeypatch):
    call = PublicPractice.__call__

    def act(agent, obs):
        k = agent.tick
        action = call(agent, obs)
        if 1 <= k < 4:
            action[1, 0] = -.2
        if k == 4:
            print("WristEvidence", json.dumps(dict(steps=k+1, event="left_passed", tests=left()["tests"])))
        if k == 14:
            print("WristStage", json.dumps(dict(stage="left", **left())))
        return action

    monkeypatch.setattr(PublicPractice, "__call__", act)
    env = FakeEnv()
    run = exercise(sim.TWIN[0], {14: {"left": left()}, 32: {"wrists": wrists(32, start=15)}}, env)
    assert len(env.actions) == 1200
    launch = json.loads((run/"launch.json").read_bytes())
    source = {k: launch[k] for k in ("parent", "parent_step", "reference_sha256")}
    monkeypatch.setitem(measured_trial.PARENTS, "r12", source)
    hidden = set()
    depth = SimpleNamespace(_profiles=True, _measure=lambda frame, k: ("tracking", False, k not in hidden))
    calibration = SimpleNamespace(support=SimpleNamespace(axis=np.array([1., 0., 0.]), depth=depth),
                                  check=lambda obs: {"accepted": True})
    monkeypatch.setattr(approach_start, "Practice", lambda *args: calibration)
    marks = sim.verify_milestones(run, wrist_slot, pilot)
    assert set(marks) == {"left", "wrists"} and "left" not in sim.MILESTONES
    assert marks["left"] == pilot.sha256(run/"milestones/left/manifest.json")
    assert sim.milestone_parent(run.name, "left") != sim.milestone_parent(run.name, "wrists")
    hidden.add(9)
    with pytest.raises(ValueError, match="not sustained"):
        sim.verify_milestones(run, wrist_slot, pilot)
    hidden.clear()
    log = run/"sim.log"
    raw = log.read_bytes()
    for label in (b"WristEvidence", b"WristStage"):
        log.write_bytes(raw.replace(label, b"MISSING"))
        with pytest.raises(ValueError):
            sim.verify_milestones(run, wrist_slot, pilot)
    log.write_bytes(raw)
    with h5py.File(run/"result/rgbd.hdf5", "r+") as trace:
        trace["grasp_pose_base"][4, 1, 0] += .01
    with pytest.raises(ValueError, match="jaw travel"):
        sim.verify_milestones(run, wrist_slot, pilot)
