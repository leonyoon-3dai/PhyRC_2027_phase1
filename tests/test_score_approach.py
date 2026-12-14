from types import SimpleNamespace

import numpy as np
import pytest

from participant.score_first import approach, facing, guide


def candidate(k, **kwargs):
    values = dict(step=k, center_m=[0., 0., 0.], angle=1., probe_ok=True,
                  aligned=True, stand_off_mm=250., gap=.020)
    return dict(values, **kwargs)


def test_splits_motion_misses_and_skipped_frames():
    frames = [candidate(0), candidate(1), candidate(2, probe_ok=False), candidate(3), candidate(5),
              candidate(6, angle=1.3), candidate(7, angle=1.3, center_m=[0., .030, 0.])]
    summary = approach.summarize(frames)
    assert summary["windows_steps"] == [[0, 1], [3, 3], [5, 5], [6, 6], [7, 7]]
    assert summary["longest_consistent_s"] == .05
    assert summary["probe_candidates"] == 6
    assert summary["first_within_200mm_s"] is None


def test_crossing_distance_is_signed_and_needs_alignment():
    frames = [candidate(0, stand_off_mm=-40.), candidate(1, stand_off_mm=50., aligned=False),
              candidate(2, stand_off_mm=200.)]
    assert approach.summarize(frames)["first_within_200mm_s"] == .1


@pytest.mark.parametrize("sign", [-1, 1])
def test_measurement_independent_of_swapped_grippers(monkeypatch, sign):
    tips = np.array([[0., -.2, 1.], [0., .2, 1.]])
    obs = dict(base_pose_world=[None]*2, grasp_pose_base=tips[::sign]+[.180, 0., 0.])
    geo = SimpleNamespace(world=lambda pt, base: pt)
    target = dict(center=np.array([.05, -.2, 1.]), gap=.025, tilted=.08,
                  support=.8, span=.10, angle=1.)
    monkeypatch.setattr(facing, "sections", lambda *args: [None])
    monkeypatch.setattr(guide, "slot", lambda *args: target)
    monkeypatch.setattr(guide, "clear_probe", lambda *args: False)
    r = approach.measure(obs, geo, np.array([1., 0., 0.]), tips, 4)
    assert r["stand_off_mm"] == pytest.approx(180)
    assert r["nearest_tip_mm"] == pytest.approx(50)
    assert r["nearest_hand"] == "right" and r["aligned"] and not r["probe_ok"]
    monkeypatch.setattr(guide, "slot", lambda *args: None)
    r = approach.measure(obs, geo, np.array([1., 0., 0.]), tips, 5)
    assert "gap" not in r and "probe_ok" not in r


def test_facing_and_tilted_counts_remain_separate(monkeypatch):
    tips = np.array([[0., -.2, 1.], [0., .2, 1.]])
    obs = dict(base_pose_world=[None]*2, grasp_pose_base=tips+[.180, 0., 0.])
    geo = SimpleNamespace(world=lambda pt, base: pt)
    edges = np.array([[0., -.05], [0., .05]])
    parts = [facing.Section(edges, -facing.RAY, -.035, .035, x-.009, x+.009)
             for x in np.linspace(-.04, .04, 5)]
    parts += [None, facing.Section(edges, facing.RAY, -.035, .035, .08, .10)]
    monkeypatch.setattr(facing, "sections", lambda *args: parts)
    monkeypatch.setattr(guide, "slot", lambda *args: None)
    monkeypatch.setattr(guide, "clear_probe", lambda *args: True)
    row = approach.measure(obs, geo, np.array([1., 0., 0.]), tips, 8)
    assert row["straight_ok"] and row["straight_gap_mm"] == pytest.approx(70.)
    stats = approach.summarize([row])
    assert stats["straight_candidates"] == 1 and stats["probe_candidates"] == 0
    assert stats["resolved_sections"] == 6 and stats["inward_sections"] == 5


def test_raw_windows_are_separate_from_control_estimates(monkeypatch):
    tips = np.array([[0., -.2, 1.], [0., .2, 1.]])
    obs = dict(base_pose_world=[None]*2, grasp_pose_base=tips+[.180, 0., 0.])
    geo = SimpleNamespace(world=lambda pt, base: pt)
    target = dict(center=np.array([.05, -.2, 1.]), gap=.025, tilted=.08,
                  support=.8, span=.10, angle=1.)
    monkeypatch.setattr(facing, "sections", lambda *a: [None])
    monkeypatch.setattr(guide, "clear_probe", lambda *a: True)
    seen = []
    for k in range(5):
        def slot(obs, geo, jaws, front, filtered=True):
            if (filtered and k <= 2) or (not filtered and k != 2):
                return target
        monkeypatch.setattr(guide, "slot", slot)
        seen.append(approach.measure(obs, geo, np.array([1., 0., 0.]), tips, k))
    result = approach.summarize(seen)
    assert result["probe_candidates"] == 3 and result["longest_consistent_s"] == .10
    assert result["unfiltered_candidates"] == 4 and result["unfiltered_longest_s"] == .05
