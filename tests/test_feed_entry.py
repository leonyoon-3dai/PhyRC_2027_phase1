"""Scripted public sensor readings and CPU velocity integration, no cloth model."""
import json

import numpy as np
import pytest

from participant.score_first import offline_entry, policy, tip_sections
from participant.score_first.feed_entry import FeedEntry, _opening, _rank
from participant.score_first.offline_policy import WristPolicy
from test_low_entry import section
from test_offline_entry import Bench, side
from test_upper_entry import readings


def band(y=-42, z=-78, yy=53, zz=-65, gap=12, agree=1):
    row = section(y, z, yy, zz, agree)
    row["at_tip20"]["signed_gap_30deg"] = gap
    row["nearby20"] = [[s, y-1, z+1, yy+2, zz+1, 1] for s in (-20, 20)]
    return row


def bench(monkeypatch, reverse=False, lower=1):
    b = Bench(reverse)
    limbs = b.entry.limbs
    b.entry = FeedEntry(limbs[:, 0], limbs, b.entry.front, policy)
    b.rows = dict(left=None, right=None)
    b.other = side(exposed=True)
    b.actions = []
    selected = lower if not reverse else 1-lower
    b.obs["grasp_pose_base"][selected, 2] -= .048
    b.obs["controller_target"][selected, 0] -= .048
    act = b.entry._act

    def record(obs):
        a = act(obs)
        b.actions.append(a.copy())
        return a

    def public(obs, step):
        b.support.depth.sides[0] = b.other
        return b.current

    b.entry._act = record
    b.support.depth.update = public
    monkeypatch.setattr(tip_sections, "observe", lambda *a: b.rows)
    return b


def events(capsys):
    return [json.loads(line[len("WristFeed "):]) for line in capsys.readouterr().out.splitlines()
            if line.startswith("WristFeed ")]


def test_multi_camera_and_coherent_neighbor_are_distinct_from_positive_clearance():
    p = WristPolicy()
    assert p.entry_factory is offline_entry.Entry
    p.entry_factory = FeedEntry
    p.reset()
    assert p.entry_factory is FeedEntry
    assert _rank(None) == 0
    assert _opening(band()) and _rank(band()) == 3
    assert not _opening(band(gap=-12)) and _rank(band(gap=-12)) == 2
    assert not _opening(band(agree=0))
    assert not _opening(band(y=-5))
    assert not _opening(band(zz=1))
    row = band()
    row["nearby20"] = [[20, -30, -75, 54, -10, 1]]
    assert not _opening(row)
    row = band()
    row["at_tip20"] = None
    assert _rank(row) == 1 and not _opening(row)


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("lead", [0, 1])
def test_optical_choice_then_yield_before_joint_motion(monkeypatch, reverse, lead, capsys):
    b = bench(monkeypatch, reverse, lower=1-lead)
    name = ("left", "right")[lead]
    b.rows[name] = band()
    assert b.step(exposed=True) == "feed_lower"
    e = b.entry
    assert e.active == 1-lead
    np.testing.assert_allclose(e.goal[:, :2], e.pos[:, :2])
    b.until("feed_yield", exposed=True)
    assert e.active == lead and e.order[lead] == (1-lead if reverse else lead)
    assert np.all(e.pos[:, 2] < e.tip[:, 2]-.145)
    np.testing.assert_allclose(e.goal[lead], e.pos[lead])
    assert (2*lead-1)*(e.goal[1-lead, 0]-e.pos[1-lead, 0]) >= .011
    b.until("feed_stage", exposed=True)
    assert e.goal[lead, 1] > e.tip[lead, 1] and e.goal[1-lead, 1] < e.tip[1-lead, 1]
    b.until("feed_slide", exposed=True)
    np.testing.assert_allclose(e.goal-e.pos, [[(2*lead-1)*.020, 0., 0.]]*2, atol=1e-7)
    b.until("feed_lift", exposed=True)
    assert e.feeds >= 3 and e.rises == 1
    assert e.goal[lead, 2]-e.pos[lead, 2] == pytest.approx(.032)
    assert e.goal[1-lead, 2] == e.pos[1-lead, 2]
    b.rows[name] = band(zz=-36, gap=-7)
    for _ in range(40):
        b.step(exposed=True)
        if e.rises == 2:
            break
    assert e.rises == 2
    b.rows[name] = band(zz=7, gap=-15)
    b.until("feed_draw", exposed=True)
    assert e.goal[lead, 1]-e.pos[lead, 1] == pytest.approx(-.024)
    assert not b.support.tests and not b.support.pending
    log = events(capsys)
    assert [r["event"] for r in log[:3]] == ["feed_lower", "feed_yield", "feed_stage"]
    assert log[-1]["robot"] == int(e.order[lead])
    assert log[-1]["side"] == name and log[-1]["neighbors"] == 2
    assert log[-1]["agreed"] and log[-1]["gap_mm"] == -15
    assert not np.any(np.array(b.actions)[:, :, 7])


@pytest.mark.parametrize("reverse", [False, True])
def test_right_first_holds_then_reacquires_left_and_retests_both(monkeypatch, reverse):
    b = bench(monkeypatch, reverse)
    b.until("feed_yield", exposed=True)
    e = b.entry
    assert e.active == 1
    b.rows["right"] = band()
    b.until("feed_lift", exposed=True)
    b.until("feed_return", exposed=True, right=True)
    assert e.recovering and e.fixed_right and e.active == 0 and not b.support.tests
    saved = e.pos[1].copy()
    for _ in range(120):
        phase = b.step(exposed=True, right=True)
        assert not np.any(b.actions[-1][e.order[1], :8])
        np.testing.assert_allclose(e.pos[1], saved)
        assert np.all(b.actions[-1][:, 8] == 1)
        if phase == "feed_cross":
            assert e.pos[0, 2] < e.tip[0, 2]-.145
        if phase == "align":
            break
    assert phase == "align"
    b.until("test", left=True, right=True)
    assert e.active == 0 and not e.fixed_right
    for _ in range(5):
        b.step(left=True, right=True, move=False)
    assert not b.support.tests
    b.until("verify", left=True, right=True)
    tests = b.support.tests
    assert set(tests) == {"left", "right"}
    assert tests["left"]["end"] <= tests["right"]["start"]
    assert tests["left"]["jaw"] == f"R{int(not reverse)}"
    assert all(5 <= item["inward_mm"] <= 10 for item in tests.values())
    assert b.support.started is None
    b.until("elbow", left=True, right=True, sustained=True)
    monkeypatch.setattr(e, "_measure_arms", lambda *args: readings())
    b.until("forearm_draw", left=True, right=True)
    assert e.upper
    b.support.tests.pop("left")
    assert b.step(left=True, right=True) == "verify" and not e.upper


@pytest.mark.parametrize("reason", ["closed", "missing", "no_rise", "edge_high", "stalled"])
def test_one_change_of_side_no_repeated_feed(monkeypatch, reason):
    b = bench(monkeypatch)
    b.until("feed_stage", exposed=True)
    e = b.entry
    b.rows["right"] = band(gap=-12 if reason == "closed" else 10)
    for _ in range(290):
        if e.phase == "feed_lift":
            if reason == "missing":
                b.rows["right"] = None
            if reason == "edge_high":
                b.rows["right"] = band(z=-9)
        phase = b.step(exposed=True, move=reason != "stalled" or e.phase != "feed_slide")
        if reason in ("closed", "stalled"):
            assert phase != "feed_lift"
        if phase == "feed_lower":
            break
    assert phase == "feed_lower" and e.active == 0 and e.switched
    b.rows = dict(left=None, right=None)
    b.until("open", exposed=True)
    assert e.sides_tried == [1, 0] and e.spent
    assert not b.support.tests and not e.fixed_right
    b.obs["gripper_close_command"][0] = False
    assert b.step(exposed=True) == "present" and e.spent
    b.obs["gripper_close_command"][0] = True
    assert b.step(exposed=True) == "open"


def test_tension_causes_opposite_only_motion(monkeypatch):
    b = bench(monkeypatch)
    b.until("feed_stage", exposed=True)
    e = b.entry
    e.cap -= .032
    b.until("feed_ease", exposed=True)
    np.testing.assert_allclose(e.goal[1], e.pos[1])
    assert e.goal[0, 0] > e.pos[0, 0] and e.feeds == 0
    assert e.extra == 1


def test_single_positive_frame_does_not_start_lift(monkeypatch):
    b = bench(monkeypatch)
    b.until("feed_stage", exposed=True)
    b.rows["right"] = band()
    for _ in range(140):
        b.step(exposed=True)
        if b.entry.previous is not None:
            break
    assert b.entry.previous is not None and b.entry.rises == 0
    b.rows["right"] = band(gap=-5)
    for _ in range(120):
        phase = b.step(exposed=True)
        assert phase != "feed_lift"
        if phase == "feed_lower":
            break
    assert phase == "feed_lower" and b.entry.switched


def test_support_before_lift_or_during_handover_preempts_motion(monkeypatch):
    b = bench(monkeypatch)
    b.until("feed_slide", exposed=True)
    assert b.step(left=True) == "feed_check"
    b.until("test", left=True)
    assert b.entry.active == 0 and not b.support.tests
    b.until("lower", left=True)
    assert set(b.support.tests) == {"left"} and b.entry.active == 1


def test_right_loss_prevents_blind_cross(monkeypatch):
    b = bench(monkeypatch)
    b.until("feed_slide", exposed=True)
    b.until("feed_return", right=True, exposed=True)
    b.other = None
    assert b.step(exposed=True) == "feed_check"
    for _ in range(45):
        assert b.step(exposed=True) in ("feed_check", "feed_view", "feed_blocked", "feed_retreat")
        assert not np.any(b.actions[-1][1, :8])
    assert b.entry.views <= 2 and b.entry.returns == 1
    assert not b.support.tests and not b.support.pending
    b.until("feed_return", exposed=True, right=True)
    assert b.entry.returns == 2


def test_ambiguous_visibility_gets_two_views_and_releases_on_exposure(monkeypatch):
    b = bench(monkeypatch)
    b.until("feed_slide", exposed=True)
    b.other = None
    for t in range(55):
        phase = b.step(move=False)
        assert phase in ("feed_check", "feed_view", "feed_blocked", "feed_retreat")
        assert not np.any(b.actions[-1][:, 3:8])
        if t == 6:
            assert phase == "feed_view"
    assert b.entry.views == 2
    b.other = side(exposed=True)
    b.until("feed_lower", exposed=True)
    assert b.entry.switched and not b.support.tests


def test_old_or_pending_test_cannot_admit_a_new_feed(monkeypatch):
    b = bench(monkeypatch)
    b.until("feed_slide", exposed=True)
    b.support.tests["right"] = dict(end=b.support.step)
    for _ in range(5):
        assert b.step(right=True) == "feed_check"
        assert not np.any(b.actions[-1][:, :8])
    assert set(b.support.tests) == {"right"} and not any(b.entry.tested)
    assert not b.support.pending and b.support.started is None


def test_stalled_second_lower_exits_instead_of_restarting(monkeypatch):
    b = bench(monkeypatch)
    b.until("feed_slide", exposed=True)
    b.until("feed_lower", exposed=True)
    assert b.entry.switched
    for t in range(30):
        phase = b.step(exposed=True, move=False)
        if phase == "open":
            break
    assert phase == "open" and t < 20
    assert b.entry.spent and not b.support.tests


def test_no_old_center_reading_after_braking(monkeypatch):
    b = bench(monkeypatch)
    b.until("feed_stage", exposed=True)
    b.rows["right"] = band()
    b.until("feed_brake", exposed=True)
    assert not b.entry.rises
    b.rows["right"] = None
    assert b.step(exposed=True) == "feed_slide" and not b.entry.rises
    b.rows["right"] = band()
    b.until("feed_brake", exposed=True)
    assert not b.entry.rises
    assert b.step(exposed=True) == "feed_lift"


def test_new_left_contact_stops_the_low_return_immediately(monkeypatch):
    b = bench(monkeypatch)
    b.until("feed_slide", exposed=True)
    b.until("feed_cross", exposed=True, right=True)
    assert b.step(left=True, right=True) == "feed_check"
    assert not np.any(b.actions[-1][:, :8]) and not b.support.tests
    assert b.step(left=True, right=True) == "test"
    assert b.entry.active == 0
    b.until("verify", left=True, right=True)
    assert set(b.support.tests) == {"left", "right"}


def test_inspection_retreat_only_with_outboard_clearance(monkeypatch):
    b = bench(monkeypatch)
    b.until("feed_slide", exposed=True)
    for _ in range(52):
        b.step(exposed=True)
        if b.entry.pos[1, 0] > b.entry.tip[1, 0]+.070:
            break
    assert b.entry.feeds <= 6
    b.other = None
    phases = []
    for _ in range(80):
        phase = b.step()
        if not phases or phases[-1] != phase:
            phases.append(phase)
        if phase == "feed_retreat":
            assert b.entry.goal[1, 0] > b.entry.pos[1, 0]
            assert not np.any(b.actions[-1][0, :8])
            assert not np.any(b.actions[-1][:, 3:8])
        if phase == "feed_blocked":
            break
    assert phases.count("feed_view") == 2 and phases.count("feed_retreat") == 1
    assert phases[-1] == "feed_blocked" and not b.support.tests
    b.other = side(exposed=True)
    b.until("feed_lower", exposed=True)
    assert b.entry.active == 0
