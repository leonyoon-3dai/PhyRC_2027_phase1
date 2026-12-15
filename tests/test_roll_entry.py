"""CPU action integration with scripted public sensor readings."""
import json

import numpy as np
import pytest

from participant.score_first import offline_entry, policy, tip_sections
from participant.score_first.offline_policy import WristPolicy
from participant.score_first.roll_entry import RollEntry, _angles, _section
from test_low_entry import section
from test_offline_entry import Bench, side
from test_upper_entry import readings


def approach(monkeypatch, reverse=False):
    b = Bench(reverse)
    limbs = b.entry.limbs
    b.entry = RollEntry(limbs[:, 0], limbs, b.entry.front, policy)
    b.reading = section()
    b.opposite = side(exposed=True)
    b.actual = None
    b.tilt = None
    b.missing = False
    b.actions = []
    original = b.entry._act

    def act(obs):
        a = original(obs)
        b.actions.append(a.copy())
        return a

    b.entry._act = act

    def public(obs, step):
        b.support.depth.sides[0] = b.opposite
        if b.missing:
            obs.pop("joint_position", None)
            return b.current
        obs["joint_position"] = np.zeros((2, 13))
        measured = obs["controller_target"][:, 4].copy()
        if b.actual is not None:
            measured[int(reverse)] = np.deg2rad(b.actual)
        obs["joint_position"][:, 10] = measured
        for_tilt = np.minimum(abs(measured), np.deg2rad(75))
        if b.tilt is not None:
            for_tilt[int(reverse)] = np.deg2rad(b.tilt)
        fingers = np.zeros((2, 2, 3))
        fingers[:, 0, 1] = .03*np.cos(for_tilt)
        fingers[:, 0, 2] = .03*np.sin(for_tilt)
        obs["fingertip_position_base"] = fingers
        return b.current

    b.support.depth.update = public
    monkeypatch.setattr(tip_sections, "observe", lambda *a: dict(left=b.reading, right=None))
    b.until("align", exposed=True)
    return b


def events(capsys):
    return [json.loads(line[len("WristRoll "):]) for line in capsys.readouterr().out.splitlines()
            if line.startswith("WristRoll ")]


def test_controller_opt_in_and_direct_strip_required():
    p = WristPolicy()
    assert p.entry_factory is offline_entry.Entry
    p.entry_factory = RollEntry
    p.reset()
    assert p.entry_factory is RollEntry and WristPolicy().entry_factory is offline_entry.Entry
    row = section(agree=0)
    assert not _section(row)[1]
    row["nearby20"] = [[20, -18, -71, 87, -54, 0]]
    np.testing.assert_allclose(_section(row)[0], [-20, -75, 90, -50])
    assert _section(row)[1]
    row.update(nearest_40_80=row["at_tip20"], at_tip20=None)
    assert _section(row) == (None, False)


@pytest.mark.parametrize("reverse", [False, True])
def test_single_joint_probe_coupled_lift_and_fresh_tests(monkeypatch, reverse, capsys):
    b = approach(monkeypatch, reverse)
    b.until("roll_set", exposed=True)
    e = b.entry
    start = b.support.step
    assert e.order[0] == int(reverse)
    assert e.spent and e.turns == 1
    for _ in range(32):
        if e.phase != "roll_set":
            break
        a = b.actions[-1]
        assert a[int(reverse), 7] < 0
        assert np.all(a[:, 8] == 1)
        assert np.count_nonzero(a[:, :8]) == 1
        np.testing.assert_allclose(e.pos, e.anchor)
        assert np.rad2deg(e.roll[1]) == pytest.approx(-64.)
        b.step(exposed=True)
    assert e.phase == "roll_lift" and e.turns == 3
    assert 20 <= b.support.step-start <= 30
    np.testing.assert_allclose(e.goal-e.pos, [[0, 0, .048], [0, 0, 0]], atol=1e-7)
    b.reading = section(-40, -75, 60, -30)
    for _ in range(20):
        if e.phase != "roll_lift" or e.sampled:
            break
        b.step(exposed=True)
    assert e.sampled and not e.extended
    b.reading = section(-40, -75, 60, -15)
    for _ in range(20):
        if e.phase != "roll_lift" or e.extended:
            break
        b.step(exposed=True)
    assert e.extended
    np.testing.assert_allclose(e.goal-e.pos, [[0, 0, .024], [0, 0, 0]], atol=1e-7)
    b.reading = section(-45, -78, 45, 6)
    b.until("roll_check", exposed=True)
    assert not any(e.tested) and not b.support.tests and not b.support.pending
    log = events(capsys)
    assert [r["event"] for r in log] == ["start", "turned", "turned", "turned", "lift",
                                          "partial", "continue", "crossing"]
    assert all(r["robot"] == int(reverse) and r["side"] == "left" for r in log)
    assert log[0]["measured_deg"] == 85 and log[0]["tilt_deg"] == 75
    assert [r["target_deg"] for r in log[1:4]] == [77, 69, 61]
    assert log[3]["controller_deg"] == log[3]["measured_deg"] == 61
    assert log[3]["delta_mm"] == [[0]*3, [0]*3]
    assert log[-1]["lift_mm"] >= 48 and log[-1]["far_dz_mm"] == 56
    assert log[-1]["coupling"] == pytest.approx(56/log[-1]["lift_mm"], abs=.001)
    assert b.step(probe=True) == "diagnose"
    b.until("follow", probe=True)
    b.until("test", left=True)
    for _ in range(4):
        b.step(left=True, move=False)
    assert not b.support.tests
    b.until("lower", left=True)
    b.until("align", left=True)
    b.until("verify", left=True, right=True)
    assert len(b.support.tests) == 2 and b.support.started is None
    assert b.support.tests["left"]["jaw"] == f"R{int(not reverse)}"
    b.until("elbow", left=True, right=True, sustained=True)
    monkeypatch.setattr(e, "_measure_arms", lambda *a: readings())
    b.until("forearm_draw", left=True, right=True)
    assert e.upper
    b.support.tests.pop("left")
    assert b.step(left=True, right=True) == "verify" and not e.upper


@pytest.mark.parametrize("case", ["steep_target_only", "missing", "too_shallow", "opposite",
                                   "first_switched", "recovery", "no_center", "near_high"])
def test_nonqualifying_alignment_keeps_original_lift(monkeypatch, case):
    b = approach(monkeypatch)
    if case == "steep_target_only":
        b.actual = 61
    elif case == "missing":
        b.missing = True
    elif case == "too_shallow":
        b.tilt = 63
    elif case == "opposite":
        b.opposite = None
    elif case == "first_switched":
        b.entry.active = 1
        monkeypatch.setattr(tip_sections, "observe", lambda *a: dict(right=b.reading))
    elif case == "recovery":
        b.entry.recovering = True
    elif case == "no_center":
        b.reading["nearest_40_80"] = dict(b.reading["at_tip20"], inclined_gap=60)
        b.reading["at_tip20"] = None
    elif case == "near_high":
        b.reading = section(-42, -15, 48, -18)
    for _ in range(100):
        phase = b.step(exposed=True)
        assert not phase.startswith("roll_")
        if phase == "lift":
            break
    assert phase == "lift"
    assert b.entry.goal[b.entry.active, 2]-b.entry.pos[b.entry.active, 2] == pytest.approx(.048)


@pytest.mark.parametrize("reason", ["timeout", "drift", "no_angle", "unresolved", "edge_moved",
                                     "no_opening", "edge_high", "weak_lift", "limit"])
def test_failure_gates_and_no_oscillation(monkeypatch, reason, capsys):
    b = approach(monkeypatch)
    b.until("roll_set", exposed=True)
    if reason == "timeout":
        b.actual = 85
    elif reason == "drift":
        b.obs["base_pose_world"][1, 0] += .009
    elif reason == "no_angle":
        b.missing = True
    elif reason == "unresolved":
        b.reading = None
    elif reason == "edge_moved":
        b.reading = section(z=-10)
    elif reason == "no_opening":
        b.tilt = 75
    elif reason == "edge_high":
        b.reading = section(zz=-7)
    else:
        b.until("roll_lift", exposed=True)
        if reason == "limit":
            b.reading = section(zz=-12)
    b.until("roll_check", exposed=True)
    assert not np.any(b.actions[-1][:, :8])
    event = events(capsys)[-1]
    assert event["event"] == reason
    if reason == "unresolved":
        assert event["lips_mm"] is event["coupling"] is None
    elif reason == "weak_lift":
        assert event["coupling"] == 0 and event["lift_mm"] >= 20
    elif reason == "limit":
        assert b.entry.extended and event["lift_mm"] >= 48
    b.reading = section()
    b.actual = b.tilt = None
    b.missing = False
    for _ in range(2):
        assert b.step(exposed=True) == "roll_check"
        assert not np.any(b.actions[-1][:, :8])
    assert b.step(exposed=True) == "open"
    b.until("lift", exposed=True)
    assert not events(capsys)
    assert b.entry.spent and not b.support.tests
    b.obs["gripper_close_command"][0] = False
    assert b.step(exposed=True) == "present" and b.entry.spent
    b.entry.reset()
    assert not b.entry.spent


@pytest.mark.parametrize("stage", ["roll_set", "roll_lift"])
def test_preserve_contacts_then_test_simultaneous_support(monkeypatch, stage):
    b = approach(monkeypatch)
    b.until(stage, exposed=True)
    for _ in range(4):
        assert b.step(right=True, exposed=True) == "roll_check"
        assert not np.any(b.actions[-1][:, :8])
    assert b.step(left=True, right=True) == "roll_check"
    assert b.step(left=True, right=True) == "test"
    b.until("verify", left=True, right=True)
    assert set(b.support.tests) == {"left", "right"}
    assert b.support.tests["left"]["end"] <= b.support.tests["right"]["start"]
    assert b.support.started is None


def test_ambiguous_contact_and_pending_test_do_not_rotate(monkeypatch):
    b = approach(monkeypatch)
    b.until("roll_set", exposed=True)
    b.support.tests["right"] = dict(end=b.support.step)
    b.entry.tested[1] = True
    for n in range(10):
        assert b.step(right=True) == ("roll_check" if not n else "roll_blocked")
        assert not np.any(b.actions[-1][:, :8])
    assert "right" in b.support.tests
    assert b.entry.tested == [False, True]
    assert _angles(dict(), 0, policy) is None


def test_interrupted_roll_waits_for_new_outside_readings(monkeypatch):
    b = approach(monkeypatch)
    b.until("roll_set", exposed=True)
    b.opposite = None
    for _ in range(4):
        assert b.step(exposed=True) == "roll_check"
        assert not np.any(b.actions[-1][:, :8])
    b.opposite = side(exposed=True)
    for _ in range(2):
        assert b.step(exposed=True) == "roll_check"
    assert b.step(exposed=True) == "open"
    assert b.entry.spent


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("move", [False, True])
def test_ambiguous_two_views_and_a_single_outboard_exit(monkeypatch, reverse, move, capsys):
    b = approach(monkeypatch, reverse)
    b.until("roll_set", exposed=True)
    b.opposite = None
    b.until("roll_check")
    e = b.entry
    start = e.pos.copy()
    for t in range(1, 57):
        phase = b.step(move=move)
        a = b.actions[-1]
        assert np.all(a[:, 8] == 1) and not np.any(a[:, 3:8])
        if t < 6:
            assert phase == "roll_check" and not np.any(a[:, :3])
        if t == 6:
            assert phase == "roll_view" and abs(a[int(reverse), 2]) > .01
        if phase == "roll_view":
            assert not np.any(a[e.order[1-e.camera], :8])
            np.testing.assert_allclose(e.pos, start, atol=.001)
        elif phase == "roll_retreat":
            assert e.goal[0, 0] < start[0, 0]-.010
            assert not np.any(a[e.order[1], :8])
        elif phase == "roll_blocked":
            break
    assert phase == "roll_blocked" and t <= 54
    assert not b.support.tests and not b.support.pending
    ev = events(capsys)
    assert [r["camera_robot"] for r in ev if r["event"] == "inspect"] == [int(reverse), int(not reverse)]
    assert sum(r["event"] == "withdraw" for r in ev) == 1
    assert ev[-1]["event"] == "no_safe_path"
    if move:
        assert -.014 <= e.pos[0, 0]-start[0, 0] <= -.008
    else:
        assert t == 54 and sum(r["event"] == "view_timeout" for r in ev) == 3
    for _ in range(30):
        assert b.step() == "roll_blocked"
        assert not np.any(b.actions[-1][:, :8])
    assert not events(capsys)
    b.opposite = side(exposed=True)
    for _ in range(2):
        assert b.step(exposed=True) == "roll_blocked"
    assert b.step(exposed=True) == "open"
    assert e.spent and e.tries[0] == 1


@pytest.mark.parametrize("reverse", [False, True])
def test_right_only_preserves_its_grasp_then_recovers_left(monkeypatch, reverse, capsys):
    b = approach(monkeypatch, reverse)
    b.until("roll_lift", exposed=True)
    e = b.entry
    b.until("roll_check", right=True, exposed=True)
    anchor = e.pos[1].copy()
    start = b.support.step
    b.until("align", right=True, exposed=True)
    assert b.support.step-start == 6
    assert e.hold_right and e.recovering and e.active == 0 and e.realignments == 1
    assert e.goal[0, 0] < e.tip[0, 0]-.055
    assert not b.support.tests
    for _ in range(100):
        phase = b.step(right=True, exposed=True)
        np.testing.assert_allclose(e.pos[1], anchor)
        np.testing.assert_allclose(e.goal[1], anchor)
        assert not np.any(b.actions[-1][e.order[1], :8])
        assert np.all(b.actions[-1][:, 8] == 1)
        assert phase not in ("lower", "cross")
        if phase == "lift":
            break
    assert phase == "lift"
    assert b.step(right=True, left=True) == "roll_check"
    assert b.step(right=True, left=True) == "test"
    assert not e.hold_right
    b.until("verify", left=True, right=True)
    assert set(b.support.tests) == {"left", "right"}
    assert b.support.tests["left"]["end"] <= b.support.tests["right"]["start"]
    assert sum(r["event"] == "recover_left" for r in events(capsys)) == 1


def test_right_support_and_unseen_left_never_cross(monkeypatch, capsys):
    b = approach(monkeypatch)
    b.until("roll_set", exposed=True)
    e = b.entry
    for t in range(42):
        phase = b.step(right=True)
        assert not np.any(b.actions[-1][e.order[1], :8])
        assert not np.any(b.actions[-1][:, 3:8])
        assert phase in ("roll_check", "roll_view", "roll_blocked")
        if phase == "roll_blocked":
            break
    assert phase == "roll_blocked" and t <= 38
    assert e.views == 2 and not e.retreated
    assert not b.support.tests and not e.realignments
    ev = [r for r in events(capsys) if r["event"] == "inspect"]
    assert [r["camera_robot"] for r in ev] == [0, 0]
    assert ev[0]["yaw_deg"]-ev[1]["yaw_deg"] == pytest.approx(12)
    for _ in range(2):
        assert b.step(right=True, exposed=True) == "roll_blocked"
    assert b.step(right=True, exposed=True) == "align"
    assert e.hold_right
    assert b.step(right=True) == "roll_check"
    assert not np.any(b.actions[-1][:, :8])
    assert not b.support.tests


def test_on_support_inspection_switches_off_that_robot(monkeypatch):
    b = approach(monkeypatch)
    b.until("roll_set", exposed=True)
    b.opposite = None
    b.until("roll_view")
    assert b.entry.camera == 0
    assert b.step(left=True) == "roll_view"
    assert b.entry.camera == 1 and not np.any(b.actions[-1][0, :8])
    assert not b.support.tests
    b.opposite = side(exposed=True)
    assert b.step(left=True) == "test"


def test_right_only_recovery_misses_are_bounded_and_distinct(monkeypatch, capsys):
    b = approach(monkeypatch)
    b.until("roll_set", exposed=True)
    e = b.entry
    targets = []
    for _ in range(250):
        phase = b.step(right=True, exposed=True)
        assert phase not in ("lower", "cross", "open", "roll_set", "roll_lift")
        assert not np.any(b.actions[-1][e.order[1], :8])
        if phase == "align" and e.age == 0:
            targets.append(e.goal[0].copy())
        if phase == "roll_blocked":
            break
    assert phase == "roll_blocked"
    assert e.realignments == len(targets) == 2
    assert np.linalg.norm(targets[0]-targets[1]) > .02
    ev = events(capsys)
    assert sum(r["event"] == "start" for r in ev) == 1
    assert sum(r["event"] == "recovery_miss" for r in ev) == 2
    assert not b.support.tests
    # Fresh evidence of a covered fingertip remains actionable even after
    # the budget for repeating low alignments is exhausted.
    assert b.step(right=True, probe=True) == "follow"
    assert e.hold_right and not np.any(b.actions[-1][e.order[1], :8])
    assert not b.support.tests


def test_right_wrist_occlusion_cannot_release_or_rotate_that_grasp(monkeypatch):
    b = approach(monkeypatch)
    b.until("roll_set", exposed=True)
    b.until("align", right=True, exposed=True)
    assert b.entry.hold_right and b.entry.contact[1]
    b.opposite = None
    for _ in range(45):
        phase = b.step()
        assert phase in ("roll_check", "roll_view", "roll_blocked")
        assert not np.any(b.actions[-1][1, :8])
        if phase == "roll_blocked":
            break
    assert phase == "roll_blocked"
    assert b.entry.views == 2 and not b.entry.retreated and b.entry.contact[1]
    b.opposite = side(exposed=True)
    b.until("open", exposed=True)
    assert not b.entry.contact[1]


def test_failed_realign_cannot_proceed_to_lift(monkeypatch, capsys):
    b = approach(monkeypatch)
    b.until("roll_set", exposed=True)
    for t in range(170):
        phase = b.step(right=True, exposed=True, move=False)
        assert phase in ("roll_check", "align", "roll_view", "roll_blocked")
        assert not np.any(b.actions[-1][1, :8])
        if phase == "roll_blocked":
            break
    assert phase == "roll_blocked" and t <= 150
    ev = events(capsys)
    assert sum(r["event"] == "recovery_timeout" for r in ev) == 2
    assert not b.support.tests


def test_view_drift_cancels_further_camera_motion(monkeypatch, capsys):
    b = approach(monkeypatch)
    b.until("roll_set", exposed=True)
    b.opposite = None
    b.until("roll_view")
    b.obs["base_pose_world"][0, 1] += .009
    assert b.step() == "roll_blocked"
    assert not np.any(b.actions[-1][:, :8])
    assert events(capsys)[-1]["event"] == "view_drift"
    for _ in range(20):
        assert b.step() == "roll_blocked"
        assert not np.any(b.actions[-1][:, :8])
    assert not events(capsys)
