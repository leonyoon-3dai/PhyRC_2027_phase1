"""Public observation and velocity integration tests, without simulated cloth."""
import json
from pathlib import Path
import numpy as np
import pytest

from participant.score_first import policy, tip_sections, trajectory_refs, trajectory_build
from participant.score_first.trajectory_entry import TrajectoryEntry, opening_shift
from test_feed_entry import band
from test_offline_entry import Bench, side


def make(monkeypatch, reverse=False):
    b = Bench(reverse)
    e = b.entry
    b.entry = TrajectoryEntry(e.limbs[:, 0], e.limbs, e.front, policy)
    def public(obs, step):
        b.support.depth.sides[0] = side(exposed=not b.current["right"])
        return b.current
    b.support.depth.update = public
    monkeypatch.setattr(tip_sections, "observe", lambda *a: dict(left=band(), right=band()))
    return b


def events(capsys):
    return [json.loads(x[16:]) for x in capsys.readouterr().out.splitlines()
            if x.startswith('WristTrajectory ')]


def test_live_section_needs_two_views_and_an_adjacent_strip():
    assert opening_shift(None) is None
    assert opening_shift(band(agree=0)) is None
    assert opening_shift(band(zz=14)) is None
    row = band(y=-20, yy=78)
    assert np.isclose(opening_shift(row)[1], -.012)
    row["nearby20"] = []
    assert opening_shift(row) is None


@pytest.mark.parametrize("reverse", [False, True])
def test_follow_both_routes_only_after_actual_travel(monkeypatch, capsys, reverse):
    b = make(monkeypatch, reverse)
    e = b.entry
    assert b.step(exposed=True) == "trajectory_present"
    assert e.order[0] == int(reverse)
    for _ in range(650):
        b.step(exposed=True)
        if e.phase == "trajectory_seat":
            break
    assert e.phase == "trajectory_seat" and not b.support.tests
    assert e.route == "LEFT" and e.active == 0
    b.until("test", left=True)
    for _ in range(4):
        b.step(left=True, move=False)
    assert not b.support.tests
    b.until("trajectory_pivot", left=True)
    assert e.tested == [True, False] and e.active == 1 and e.route == "RIGHT"
    assert 5 <= b.support.tests["left"]["inward_mm"] <= 10
    for _ in range(650):
        b.step(left=True)
        if e.phase == "trajectory_rise":
            break
    assert e.phase == "trajectory_rise"
    b.until("test", left=True, right=True)
    b.until("verify", left=True, right=True)
    assert 5 <= b.support.tests["right"]["inward_mm"] <= 10
    assert all(e.tested) and not e.upper
    log = events(capsys)
    assert any(x["event"]=="measured_gap" for x in log)
    assert [x["side"] for x in log if x["event"]=="test_wrist"] == ["left", "right"]
    e.reset()
    assert not e.attempted and not any(e.tested)


def test_stall_switches_once_and_only_with_both_hands_exposed(monkeypatch, capsys):
    b = make(monkeypatch)
    for _ in range(50):
        b.step(exposed=True, move=False)
    log = events(capsys)
    assert [x["path"] for x in log if x["event"]=="stall"] == ["LEFT", "OTHER_LEFT"]
    assert not b.entry.phase.startswith("trajectory_")
    assert not b.support.tests


def test_no_blind_switch_when_occluded(monkeypatch):
    b = make(monkeypatch)
    for _ in range(24):
        b.step(move=False)
    assert b.entry.attempted == {"LEFT"}
    assert b.entry.phase == "recheck"


def test_loss_of_left_intercepts_second_arm_approach(monkeypatch):
    b = make(monkeypatch)
    b.step(exposed=True)
    b.until("test", left=True)
    b.until("trajectory_pivot", left=True)
    for _ in range(3):
        b.step(exposed=True)
    assert not b.entry.tested[0] and not b.support.tests
    assert b.entry.phase != "trajectory_pivot"


def test_built_landmarks_have_no_actions_or_time_index():
    for name, (_, knobs) in trajectory_build.LANDMARKS.items():
        poses = getattr(trajectory_refs, name)
        assert len(poses) == len(knobs)
        for kind, left, right, yaw, roll in poses:
            assert len(left) == len(right) == 3
            assert len(yaw) == len(roll) == 2
            assert np.isfinite([*left,*right,*yaw,*roll]).all()
