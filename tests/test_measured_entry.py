"""Checks for the common geometry, tests and optional wrist-only corrections."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from participant.score_first import approach_start, chunk_data, measured_entry as control
from participant.score_first import policy, tip_sections, wrist_mlp
from test_chunk_entry import Stub
from test_offline_entry import Bench


def entry(**options):
    limb = Bench().entry.limbs
    e = control.MeasuredPolicy(**options).entry_factory(
        limb[:, 0], limb, np.array([0., 1., 0.]), policy)
    e.active, e.adjusted = 1, 3
    e.state = ["wrist", "outside"]
    e.order = [1, 0]
    e.heading = e.angles = np.zeros(2)
    e.tested[0] = e.left_held = e.protected = True
    e.pos = e.tip + [[.096, -.122, -.171], [.072, .057, -.095]]
    e.seat = e.pos[0]-e.tip[0]
    e._move("align", e.pos)
    return e


def split(z=-60., y=-75., far=39.):
    return dict(at_tip20=dict(lips_minus_tip_W=[[0, y, -134], [0, far, z]],
                              two_robot_fraction=1., signed_gap_30deg=-60.),
                nearby20=[[-20, y-5, -133, far-5, z+3, 1]], nearest_40_80=None)


@pytest.mark.parametrize("far,y,z", [(39, -75.5, -59.6), (24.8, -62.1, -62.8)])
@pytest.mark.parametrize("variant", control.PROFILES)
def test_two_consecutive_sections_before_fourth_alignment(monkeypatch, variant, far, y, z):
    e = entry(variant=variant)
    row = split(z, y, far)
    monkeypatch.setattr(tip_sections, "observe", lambda *a: dict(right=row))
    visible = dict(left=True, tests={"left": {}})
    e.goal[1, 1] += .012
    e._advance({}, None, visible)
    assert e.phase == "align"
    e.goal[1, 1] -= .012
    e._advance({}, None, visible)
    assert e.phase == "measured_lift"
    rise, roll, shift = control.PROFILES[variant]
    np.testing.assert_allclose(e.goal-e.pos, [[0., 0., 0.], [shift, 0., rise]])
    np.testing.assert_allclose(np.rad2deg(e.roll), [0., roll])
    assert e.lifts == 1 and not e.tested[1]
    command = e._act(Bench().obs)
    assert command[1, 3] == 0 < command[0, 3]


def test_missing_corroboration_or_hidden_left_never_authorizes_probe():
    for change in (dict(at_tip20=None), dict(nearby20=[]),
                   dict(nearby20=[[40, -70, -134, 39, -60, 1]]),
                   dict(nearby20=[[-20, -70, -134, 39, -60, 0]])):
        assert control.edges(dict(split(), **change)) is None
    assert control.edges(split(far=-10)) is None
    for held, prev in ((True, None), (False, split()), (True, split(-100))):
        e = entry()
        e.left_held, e.previous_edges = held, control.edges(prev)
        e._align(split())
        assert e.phase == "align" and e.adjusted == 4
        e.attempted.add("RIGHT")
        e._align(dict(at_tip20=None, nearby20=[], nearest_40_80=None))
        assert e.phase == "lower"


@pytest.mark.parametrize("visible,row,phase", [
    (True, split(-49.), "measured_lift"), (True, split(-57.), "measured_pause"),
    (False, split(-49.), "measured_pause"), (True, None, "measured_pause"),
    (True, split(19.), "capture")])
def test_new_lift_requires_response_and_support(monkeypatch, visible, row, phase):
    e = entry()
    e._lift(control.edges(split()))
    e.pos = e.goal.copy()
    monkeypatch.setattr(tip_sections, "observe", lambda *a: dict(right=row))
    e._advance({}, None, dict(left=visible, tests={"left": {}}))
    assert e.phase == phase and not e.tested[1]
    if phase == "measured_pause":
        np.testing.assert_array_equal(e.goal, e.pos)
        assert e.tested[0]
        action = e._act(Bench().obs)
        assert np.all(action[:, :8] == 0) and np.all(action[:, 8] == 1)
    if phase == "measured_lift":
        assert e.lifts == 2
        e.age = 21
        e._advance({}, None, dict(left=True, tests={"left": {}}))
        assert e.phase == "measured_pause"


def test_real_slip_interrupts_right_and_requires_retest():
    b = Bench()
    e = b.entry = entry()
    e.order = [0, 1]
    b.support.lead = "left"
    b.support.tests["left"] = dict(start=0, end=1, inward_mm=6.)
    e._move("align", e.pos+.05)
    for _ in range(2):
        b.step(exposed=True, move=False)
        assert e.tested[0] and e.active == 1
    b.step(exposed=True, move=False)
    assert not any(e.tested) and not b.support.tests and e.active == 0
    assert e.seat is None and e.recovering
    b.until("test", left=True)
    assert not e.tested[0]
    b.until("trajectory_pivot", left=True)
    assert e.tested[0] and b.support.tests["left"]["inward_mm"] >= 5
    assert e.evidence.test_count == [2, 0] and e.evidence.losses == [1, 0]


@pytest.mark.parametrize("kind", ["act", "smol"])
@pytest.mark.parametrize("phase", ["trajectory_under", "trajectory_pocket", "trajectory_rise",
                                    "trajectory_draw", "measured_lift"])
def test_actions_preserve_other_jaw_and_clear_queue_on_transition(monkeypatch, capsys, kind, phase):
    model = Stub(kind)
    e = entry(predictor=model)
    monkeypatch.setattr(chunk_data, "observation", lambda *a: (None, None))
    obs = Bench().obs
    base = np.zeros((2, 9), np.float32)
    base[:, 8] = 1
    base[0, 3] = .030
    e._move(phase, e.pos+.022)
    for _ in range(2):
        action = e._correct(obs, base)
        np.testing.assert_array_equal(action[1], base[1])
        assert np.all(action[:, 8] == 1)
        assert action[0, 3] > 0 and abs(action-base).max() < .032
    assert len(e.queue) == 1 and model.calls == 1
    e._move(phase, e.pos+.020)
    assert not e.queue
    e._correct(obs, base)
    assert model.calls == 2
    e.state[1] = "wrist"
    np.testing.assert_array_equal(e._correct(obs, base), base)
    assert not e.queue
    events = [json.loads(line.removeprefix("WristCorrection "))
              for line in capsys.readouterr().out.splitlines()]
    assert [r["called"] for r in events] == [True, False, True]
    assert all(r["used"] and r["applied"] for r in events)


def mlp(intent):
    logits = np.zeros(4)
    logits[wrist_mlp.INTENTS.index(intent)] = 10
    return wrist_mlp.WristMLP(np.zeros((61, 16)), np.zeros(16), np.zeros((16, 4)), logits)


@pytest.mark.parametrize("phase,intent,used", [
    ("trajectory_under", "align", True), ("trajectory_pocket", "lift", False),
    ("trajectory_rise", "lift", True), ("trajectory_draw", "preserve", True),
    ("align", "recover", True)])
def test_intent_must_be_admitted_by_current_geometry(capsys, phase, intent, used):
    e = entry(model=mlp(intent))
    e.features = np.ones(wrist_mlp.INPUTS)
    e._move(phase, e.pos+.02)
    base = np.full((2, 9), .02, np.float32)
    base[:, 8] = 1
    action = e._correct(Bench().obs, base)
    assert np.array_equal(base, action) != used
    np.testing.assert_array_equal(action[1], base[1])
    event = json.loads(capsys.readouterr().out.removeprefix("WristCorrection "))
    assert event["called"] and event["used"] == used == event["applied"]


@pytest.mark.parametrize("phase", ["test", "diagnose", "verify", "hold", "elbow",
                                   "trajectory_seat", "trajectory_present", "trajectory_lower"])
def test_models_cannot_modify_test_and_approach_commands(phase):
    for e in (entry(model=mlp("preserve")), entry(predictor=Stub())):
        e._move(phase, e.pos+.03)
        e.queue.append(np.zeros(18))
        a = Bench().obs
        base = super(control.MeasuredEntry, e)._act(a)
        np.testing.assert_array_equal(e._act(a), base)
        assert not e.queue


def test_evidence_separates_untested_visibility_and_retest(capsys):
    s = SimpleNamespace(closed=True, current=dict(left=True, right=True), tests={}, started=None)
    stats = control.Evidence()
    for k in range(1180, 1200):
        s.step = k
        if k == 1188:
            s.tests = dict(left=dict(end=k-3), right=dict(end=k))
        stats.observe(s)
    event = json.loads(capsys.readouterr().out.splitlines()[-1].removeprefix("WristEvidence "))
    assert event["steps"] == 1200 and event["test_count"] == [1, 1]
    assert event["max_visible_intervals"] == [19]*3 and event["max_tested_intervals"] == [11]*3
    assert event["event"] == "boundary"


def test_invalid_injection_or_combination_rejected():
    with pytest.raises(ValueError):
        approach_start.Practice({}, "measured", "before-entry")
    with pytest.raises(ValueError):
        approach_start.Practice({}, "retain", "before-entry", entry_factory=entry)
    with pytest.raises(ValueError):
        control.MeasuredPolicy(model=mlp("align"), predictor=Stub())
    with pytest.raises(ValueError):
        control.MeasuredPolicy(variant="nominal")


def test_occlusion_pauses_right_ascent_and_limits_retries():
    e = entry()
    e.attempted.add("RIGHT")
    e._move("trajectory_rise", e.pos+.012)
    evidence = dict(left=False, tests={"left": {}})
    e._advance({}, None, evidence)
    assert e.phase == "measured_pause" and e.tested[0]
    e.age = 11
    e._advance({}, None, evidence)
    assert e.phase == "measured_pause"
    e.age = 12
    e._advance({}, None, evidence)
    assert e.phase == "lower" and e.tested[0]


def test_measured_segment_limits():
    e = entry()
    e.lifts = 8
    e._lift(control.edges(split()))
    assert e.phase == "measured_pause"
    e.pos[1, 2] = e.tip[1, 2]+.018
    e._lift(control.edges(split()))
    assert e.phase == "measured_pause"


def test_hidden_left_blocks_first_right_lift_command():
    e = entry()
    e.left_held = False
    e._move("lift", e.pos+.020)
    assert e.phase == "measured_pause"
    action = e._act(Bench().obs)
    assert not action[:, :8].any()
