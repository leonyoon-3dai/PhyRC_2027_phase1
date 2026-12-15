"""Public-only, causal forearm measurements, without a simulator."""
import json

import numpy as np
import pytest

from participant.score_first import forearm_live as live


def _public(step):
    return {"simulation_time_s": 1.525+step*.05}


def _side():
    return dict(wrist=71,
                patches=[dict(yz=[y, z], x=[-11, 11], cameras={2: [], 4: []}, overlap=[[2, 4]])
                         for y, z in ((95, 39), (151, -42))],
                views={c: dict(warm=0, shell=0, contrast=[125, 210]) for c in (2, 4)})


def test_strict_views_and_estimated_wrist():
    assert live._supported(_side(), (2, 4))
    assert not live._supported(_side(), (1, 3))
    for key, value in (("warm", 1), ("shell", 1), ("contrast", None)):
        side = _side()
        side["views"][4][key] = value
        assert not live._supported(side, (2, 4))
    for key, value in (("overlap", []), ("yz", [70, 39]), ("x", [25, 32])):
        side = _side()
        side["patches"][0][key] = value
        assert not live._supported(side, (2, 4))


def test_eleven_boundaries_without_a_latch(monkeypatch):
    tracker = live.ForearmLive()
    monkeypatch.setattr(tracker, "_measure", lambda obs, k: ("tracking", k != 11, k != 13))
    rows = [tracker.update(_public(k), k) for k in range(25)]
    json.dumps(rows, allow_nan=False)
    assert [k for k, row in enumerate(rows) if row["sustained"]] == [10, 24]
    assert rows[10]["both_since"] == 0 and rows[10]["intervals"] == 10
    assert rows[11]["both_since"] is None
    assert rows[24]["both_since"] == 14
    for step, time_index in ((26, 26), (26, 27), (27, 30)):
        row = tracker.update(_public(time_index), step)
        assert row["intervals"] == 0 and not row["sustained"]


def _obs(distance):
    pose = np.array([[0., 0., 0., 1., 0., 0., 0.]]*2)
    grasp = pose.copy()
    grasp[:, 1] = distance
    return dict(base_pose_world=pose, grasp_pose_base=grasp)


def test_transport_calibration_and_invalid_pose(monkeypatch):
    tracker = live.ForearmLive()
    tracker._axes = [(np.zeros(3), np.eye(3), 71)]*2
    calls = []
    monkeypatch.setattr(live.review, "_views", lambda obs: calls.append(1) or {})
    monkeypatch.setattr(live, "_reference_points", lambda views, axes: [np.zeros((2, 3))]*2)
    monkeypatch.setattr(live.review, "_profile", lambda points: points)
    monkeypatch.setattr(live.review, "_side", lambda *args: _side())
    for k in range(100):
        row = tracker.update(dict(_obs(1.), **_public(k)), k)
    assert row["status"] == "calibrating" and not calls
    for k in range(100, 130):
        tracker.update(dict(_obs(.25), **_public(k)), k)
    row = tracker.update(dict(_obs(.15), **_public(130)), 130)
    assert row["reference_steps"] == [100, 110, 120] and len(calls) == 4
    assert row["right"] and not row["left"] and not row["sustained"]
    broken = _obs(.14)
    broken["grasp_pose_base"][0, 3] = .995
    row = tracker.update(dict(broken, **_public(131)), 131)
    assert row["status"] == "unresolved" and not row["right"] and len(calls) == 4


def test_reference_excludes_covered_hands():
    axes = [(np.zeros(3), np.eye(3), 70)]*2
    labels = np.full(7, 3)
    view = None, None, np.zeros((7, 3)), np.ones(7, bool), None, np.zeros((7, 3)), labels
    assert live._reference_points({1: view}, axes) is None
    assert live._reference_points({1: view, 2: view}, axes) is not None
    labels[:3] = 2
    assert live._reference_points({1: view, 2: view}, axes) is None


def test_no_reset_reference_is_unresolved():
    tracker = live.ForearmLive()
    assert tracker.update(_public(0), 0)["status"] == "unresolved"
    with pytest.raises(ValueError):
        tracker.update(_public(1), True)
    with pytest.raises(ValueError):
        tracker.update({"simulation_time_s": np.nan}, 1)


def test_diagnostic_is_not_support():
    side = _side()
    upper, lower = side["patches"]
    upper["yz"] = [5, 23]
    lower.update(yz=[130, -38], cameras={1: [-10, -8, 130, -38, 6]}, overlap=[])
    assert live._probe_pair(side) == [5, 130, 71]
    assert not live._supported(side, (1, 3))
    for y, z in ((69, -38), (120, -17), (120, 36), (260, -38)):
        lower["yz"] = [y, z]
        assert live._probe_pair(side) is None
    lower["yz"] = [130, -38]
    for sample in ([-15, -9, 130, -38, 15], [0, 11, 130, -38, 5]):
        lower["cameras"] = {1: sample}
        assert live._probe_pair(side) is None


def test_diagnostic_needs_continuous_closed_observations(monkeypatch):
    tracker = live.ForearmLive()
    tracker._axes = [(np.zeros(3), np.eye(3), 71)]*2
    tracker._profiles = (None, None)
    monkeypatch.setattr(live.review, "_views", lambda obs: {})
    side = _side()
    side["patches"][0]["yz"] = [32, 29]
    side["patches"][1]["cameras"] = {3: [-6, 7, 151, -42, 14]}
    monkeypatch.setattr(live.review, "_side", lambda *args: side)
    obs = dict(_obs(.15), gripper_close_command=[True, True])
    for k in [0, 1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12]:
        obs["gripper_close_command"][1] = k != 5
        row = tracker.update(dict(obs, **_public(k)), k)
        assert bool(row["left_probe_mm"]) == (k in (4, 12))
        assert not row["left"] and not row["sustained"]
    assert tracker.update(dict(obs, **_public(14)), 13)["left_probe_mm"] is None
