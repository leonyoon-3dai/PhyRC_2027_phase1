"""Paired rise under scripted public readings and CPU kinematics only."""
import json

import numpy as np
import pytest

from participant.score_first import policy, tip_sections
from participant.score_first.center_entry import CenterEntry, _gap
from test_low_entry import section
from test_offline_entry import Bench, side
from test_upper_entry import readings


def approach(monkeypatch, reverse=False):
    b = Bench(reverse)
    limbs = b.entry.limbs
    b.entry = CenterEntry(limbs[:, 0], limbs, b.entry.front, policy)
    b.reading = section()

    def public(obs, step):
        b.support.depth.sides[0] = side(exposed=True)
        return b.current

    b.support.depth.update = public
    monkeypatch.setattr(tip_sections, "observe", lambda *a: dict(left=b.reading, right=b.reading))
    b.until("align", exposed=True)
    return b


def test_gap_requires_a_tip_section_with_independent_or_adjacent_support():
    row = section(agree=0)
    assert _gap(row) is None
    row["nearby20"] = [[20, -23, -71, 88, -50, 0]]
    np.testing.assert_allclose(_gap(row), [-20, -75, 90, -50])
    row["nearby20"] = [[20, -23, -71, 88, -4, 1]]
    assert _gap(row) is None
    window = row["at_tip20"]
    row.update(at_tip20=None, nearest_40_80=window)
    window.update(edge_minus_tip_x_W=0, two_robot_fraction=.5)
    for point in window["lips_minus_tip_W"]:
        point[0] = 18
    assert _gap(row) is not None
    window["edge_minus_tip_x_W"] = 3
    assert _gap(row) is None


@pytest.mark.parametrize("reverse", [False, True])
def test_center_then_raise_both_and_require_fresh_tests_before_arm_draw(monkeypatch, reverse, capsys):
    b = approach(monkeypatch, reverse)
    e = b.entry
    b.until("center_shift", exposed=True)
    assert e.lifts == 0
    np.testing.assert_allclose(e.goal-e.pos, [[0, -.024, 0]]*2, atol=1e-7)
    b.reading = section(-38, -71, 54, -60)
    b.until("center_rise", exposed=True)
    np.testing.assert_allclose(e.goal-e.pos, [[0, 0, .024], [0, 0, .028]], atol=1e-7)
    for n, height in enumerate((-35, -14), 2):
        b.reading = section(-42, -67, 48, height)
        for _ in range(60):
            b.step(exposed=True)
            if e.lifts == n:
                break
        assert e.phase == "center_rise" and e.lifts == n
    b.reading = section(-48, -65, 39, 9)
    b.until("center_wrap", exposed=True)
    np.testing.assert_allclose(e.goal-e.pos, [[0, -.019, 0]]*2, atol=1e-7)
    assert not b.support.tests and not any(e.tested)
    events = [json.loads(line.removeprefix("WristCenter ")) for line in capsys.readouterr().out.splitlines()
              if line.startswith("WristCenter ")]
    assert [event["phase"] for event in events] == ["center_shift"] + ["center_rise"]*3 + ["center_wrap"]
    assert events[0]["lips_mm"] == [-20, -75, 90, -50]
    assert events[1]["delta_mm"] == [[0, 0, 24], [0, 0, 28]]
    assert b.step(probe=True) == "follow"
    assert not e.upper and not b.support.tests
    b.until("test", left=True)
    for _ in range(4):
        b.step(left=True, move=False)
    assert not b.support.tests
    b.until("lower", left=True)
    b.until("align", left=True)
    b.until("verify", left=True, right=True)
    assert all(5 <= t["inward_mm"] <= 10 for t in b.support.tests.values())
    assert len(b.support.tests) == 2 and b.support.started is None
    b.until("elbow", left=True, right=True, sustained=True)
    monkeypatch.setattr(e, "_measure_arms", lambda *a: readings())
    b.until("forearm_draw", left=True, right=True)
    assert e.upper
    b.support.tests.pop("right")
    assert b.step(left=True, right=True) == "verify" and not e.upper


@pytest.mark.parametrize("reverse", [False, True])
def test_opposite_headroom_is_measured_in_physical_robot_order(monkeypatch, reverse):
    b = approach(monkeypatch, reverse)
    b.reading = section(-35, -72, 44, -55)
    b.until("center_check", exposed=True)
    e = b.entry
    b.obs["controller_target"][e.order[1], 0] = 1.183
    assert b.step(exposed=True, move=False) == "center_rise"
    np.testing.assert_allclose((e.goal-e.pos)[:, 2], [.024, .012])
    assert e.shifts == 0
    b.obs["controller_target"][e.order[1], 0] = .70
    e.pos[1, 2] = 1.2+.1782205-.295358*np.sin(.22)-e.origin[2]
    assert e._room(b.obs)[1] == 0


@pytest.mark.parametrize("cause", ["shift", "no_rise", "blind", "near_up", "opposite_limit", "stalled"])
def test_stall_changes_to_right_first_after_vertical_clearance(monkeypatch, cause):
    b = approach(monkeypatch)
    e = b.entry
    if cause != "shift":
        b.reading = section(-33, -73, 38, -52)
    b.until("center_check", exposed=True)
    if cause == "opposite_limit":
        b.obs["controller_target"][e.order[1], 0] = 1.194
    phases = []
    for _ in range(350):
        if e.phase == "center_rise":
            if cause == "blind":
                b.reading = None
            if cause == "near_up":
                b.reading = section(-33, -14, 38, -24)
        phase = b.step(exposed=True, move=cause != "stalled" or e.phase != "center_rise")
        if not phases or phase != phases[-1]:
            phases.append(phase)
        if phase == "lower":
            break
    assert phases[-4:] == ["center_recheck", "center_view", "center_lower", "lower"]
    assert phases.count("center_view") == 1 and e.done and e.active == 1
    assert np.all(e.pos[:, 2] <= e.tip[:, 2]-[.125, .155])
    assert e.draws == 0 and e.lifts == dict(shift=0, no_rise=2, opposite_limit=0).get(cause, 1)
    assert not b.support.tests and not any(e.tested)


def test_opposite_support_and_ambiguous_recheck_prevent_sweep(monkeypatch):
    b = approach(monkeypatch)
    b.until("center_shift", exposed=True)
    for _ in range(20):
        assert b.step(right=True) == "center_recheck"
    np.testing.assert_allclose(b.entry.goal, b.entry.pos)
    b.until("center_view")
    b.until("center_recheck")
    for _ in range(20):
        assert b.step() == "center_recheck"
    b.until("lower", exposed=True)
    assert b.entry.active == 1


def test_stale_pair_never_allows_first_lift(monkeypatch):
    b = approach(monkeypatch)
    b.reading = section(-30, -80, 42, -65)
    b.until("center_check", exposed=True)
    b.reading = None
    for _ in range(3):
        assert b.step(exposed=True) == "center_check"
    b.reading = section(-30, -80, 42, -65)
    assert b.step(exposed=True) == "center_check"
    assert b.step(exposed=True) == "center_rise"


def test_fold_after_translation_cannot_be_lifted(monkeypatch):
    b = approach(monkeypatch)
    b.until("center_shift", exposed=True)
    b.reading = section(-27, -90, 40, -55)
    b.reading["at_tip20"]["signed_gap_30deg"] = -5
    b.until("center_recheck", exposed=True)
    assert b.entry.lifts == 0


def test_pending_test_preserves_two_jaw_positions(monkeypatch):
    b = approach(monkeypatch)
    b.until("center_shift", exposed=True)
    e = b.entry
    e.tested[1] = True
    b.support.tests["right"] = dict(end=b.support.step)
    assert b.step(right=True) == "center_recheck"
    np.testing.assert_allclose(e.goal, e.pos)
    assert e.tested == [False, True] and "right" in b.support.tests


def test_missed_search_changes_side_without_a_speculative_lift(monkeypatch):
    b = approach(monkeypatch)
    b.reading = dict(at_tip20=None, nearest_40_80=None, nearby20=[])
    for _ in range(550):
        phase = b.step(exposed=True)
        assert phase not in ("lift", "center_rise")
        if phase == "lower":
            break
    assert b.entry.active == 1 and b.entry.done and b.entry.tries[0] == 1


def test_shallow_margin_guides_depth_without_lifting(monkeypatch):
    b = approach(monkeypatch)
    b.reading = section(-4, -82, 65, -88)
    b.until("center_shift", exposed=True)
    np.testing.assert_allclose(b.entry.goal-b.entry.pos, [[0, -.024, 0]]*2, atol=1e-7)
    b.reading = section(-25, -82, 32, -88)
    b.until("center_rise", exposed=True)
    assert b.entry.shifts == 1 and b.entry.lifts == 1


def test_simultaneous_wrist_evidence_requires_both_tests_without_a_transfer(monkeypatch):
    b = approach(monkeypatch)
    b.until("center_shift", exposed=True)
    for _ in range(65):
        phase = b.step(left=True, right=True)
        assert phase not in ("lower", "cross", "elbow")
        if phase == "verify":
            break
    assert phase == "verify"
    assert set(b.support.tests) == {"left", "right"} and b.support.started is None
    assert b.support.tests["left"]["end"] <= b.support.tests["right"]["start"]
