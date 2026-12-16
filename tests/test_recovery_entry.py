"""CPU-only S02 checks with public observations and integrated jaw motion."""
import numpy as np
import pytest

from participant.score_first import policy, tip_sections, trajectory_refs
from participant.score_first.recovery_entry import RecoveryEntry, RecoveryPolicy, _lip
from participant.score_first.submission_entry import SubmissionPolicy
from participant.score_first.wrist_mlp import WristMLP
from test_measured_trial import model_input
from test_offline_entry import Bench, side
from test_submission_entry import setup


@pytest.mark.parametrize("reverse", [False, True])
def test_presentation_and_first_left_path_identical_to_s01(tmp_path, reverse):
    model = WristMLP.load(model_input(tmp_path, "mlp"))
    old, new = SubmissionPolicy(model=model), RecoveryPolicy(model=model)
    a, b = setup(old, reverse), setup(new, reverse)
    for _ in range(600):
        phase = a.step()
        assert phase == b.step()
        np.testing.assert_array_equal(a.action, b.action)
        if phase == "bridge_left":
            break
    assert phase == "bridge_left" and new.entry.point == 20
    assert isinstance(new.entry, RecoveryEntry) and new.entry.retries == 0
    assert new.entry.model is model and new.entry.evidence is new.evidence
    assert not new.support.tests and new.entry.stages.wrists is None
    new.reset()
    assert new.entry is None and new.support.step == -1


def ready():
    b = Bench()
    old = b.entry
    b.entry = e = RecoveryEntry(old.limbs[:, 0], old.limbs, old.front, policy, variant="bridge-twin1")
    b.step()
    e._begin("LEFT")
    e.point = 20
    e._target()
    e.pos = e.goal.copy()
    e.heading, e.angles = e.yaw.copy(), e.roll.copy()
    e.state = ["tip", "outside"]
    e.contact = e.tick, e.pos.copy()
    e._move("recheck", e.pos)
    return b, e


def advance(e, b, n=1):
    for _ in range(n):
        e.age += 1
        e.tick += 1
        e._advance(b.obs, e.pos+e.origin, dict(left=False, right=False, tests={}, testing_mm={}))


def test_first_failed_tip_reenters_short_tail_then_changes_route(monkeypatch):
    b, e = ready()
    monkeypatch.setattr(tip_sections, "observe", lambda *args: None)
    advance(e, b, 2)
    assert e.phase == "recovery_view"
    a = e._act(b.obs)
    assert a[0, 2] and not a[1, :8].any() and not a[0, 3:8].any()
    assert a[:, 8].all()
    advance(e, b, 7)
    assert e.route == "LEFT" and e.point == 18 and e.phase == "trajectory_pivot"
    assert e.retries == 1 and not b.support.tests and not any(e.tested)
    assert np.linalg.norm(e.goal-e.pos, axis=1).max() < .08
    for k in (18, 19, 20):
        assert e.point == k
        e.pos, e.heading, e.angles = e.goal.copy(), e.yaw.copy(), e.roll.copy()
        advance(e, b)
    assert e.phase == "recovery_view"
    advance(e, b, 7)
    assert e.route == "OTHER_LEFT" and e.point == len(trajectory_refs.OTHER_LEFT)-1 and e.retries == 2
    assert not b.support.tests and not e.stages.wrists


def test_hidden_or_stale_partial_cannot_replay_the_last_seat(monkeypatch):
    b, e = ready()
    e.state[0] = "unknown"
    e.contact = e.tick-60, e.pos.copy()
    monkeypatch.setattr(tip_sections, "observe", lambda *args: None)
    e._retry()
    advance(e, b, 21)
    assert e.route == "OTHER_LEFT" and e.looks_left == 3
    assert not b.support.tests and not e.stages.wrists


def test_observed_displacement_and_failed_pose_both_change_next_line(monkeypatch):
    def target(x, failed=0.):
        b, e = ready()
        row = dict(at_tip20=None, nearby20=[[x, -42, -30, 36, -29, 1],
                                            [2*x, -46, -31, 39, -28, 1]])
        monkeypatch.setattr(tip_sections, "observe", lambda *args: {"left": row})
        e.pos[0, 0] += failed
        e._retry()
        advance(e, b, 7)
        return e.goal
    assert target(-20)[0, 0] > target(20)[0, 0]
    assert target(-20, .01)[0, 0] < target(-20)[0, 0]


def test_lip_cue_requires_pair_and_cannot_confer_retention():
    section = side()
    assert _lip(section).tolist() == [0, 29, 71]
    section["patches"][1]["overlap"] = []
    assert _lip(section) is None and _lip(None) is None


def test_failed_angles_avoid_the_roll_stop_and_continue_changing(monkeypatch):
    b, e = ready()
    e.state[0] = "outside"
    e.exposed[0] = 5
    monkeypatch.setattr(tip_sections, "observe", lambda *args: None)
    goals, rolls = [], []
    for i in range(7):
        e._retry()
        advance(e, b, 7)
        assert e.phase == "trajectory_spread" and e.route == "OTHER_LEFT"
        assert np.linalg.norm(e.goal[1]-e.goal[0]) <= .440001
        rolls.append(round(float(np.rad2deg(e.roll[1]))))
        goals.append(e.goal.copy())
        assert not any(e.tested) and e.retries == i+1
    assert len(set(rolls[:6])) == 6 and min(rolls) > -65
    assert all(not np.allclose(a, b) for a, b in zip(goals, goals[1:]))
    e.reset()
    assert e.line is e.contact is None and not e.retries


def test_opposite_jaw_motion_and_full_hold_required_from_recovery():
    b, e = ready()
    e._retry()
    b.until("test", left=True)
    for _ in range(7):
        b.step(left=True, move=False)
        assert not b.support.tests and not any(e.tested)
    b.until("trajectory_pivot", left=True)
    assert e.route == "RIGHT" and e.line is None
    np.testing.assert_allclose(e.goal-e.tip, np.array(trajectory_refs.RIGHT[0][1:3])*.001)
    assert 5 <= b.support.tests["left"]["inward_mm"] <= 10
    b.until("test", left=True, right=True)
    b.until("verify", left=True, right=True)
    assert b.support.tests["right"]["jaw"] != b.support.tests["left"]["jaw"]
    last = b.support.tests["right"]["end"]
    while b.support.step-last < 9:
        assert b.step(left=True, right=True, sustained=True) == "verify"
        assert b.support.started is None and e.stages.wrists is None
    assert b.step(left=True, right=True, sustained=True) == "elbow"
    assert b.support.started == last+10 and e.stages.wrists["hold_intervals"] == 10
