"""Synthetic plant and public geometry checks. No scene reset or rollout."""
import json
import numpy as np
import pytest

from neckline import continuation as f
from neckline.test_control import scene


def test_crown_from_static_registered_points(monkeypatch):
    x, y = np.meshgrid(np.linspace(-.07, .07, 15), np.linspace(.37, .46, 14))
    points = np.stack([x, y, 1.21-3*x*x], axis=-1)
    data = (None, np.eye(2), np.zeros(2), points, np.ones(x.shape, bool), None)
    monkeypatch.setattr(f.hands, "_observed_hands", lambda _: data)
    np.testing.assert_allclose(f.crown(scene(), {}), [0., .39, 1.21], atol=.005)
    monkeypatch.setattr(f.hands, "_observed_hands", lambda _: None)
    assert f.crown(scene(), {}) is None


def test_guard_above_and_around_face():
    s = scene()
    top = np.array([0., .42, 1.21])
    other = np.array([-.40, .25, 1.10])
    for height, accepted in [(1.36, True), (1.15, False), (1.23, False)]:
        start, end = np.array([[0., y, height] for y in (.18, .68)])
        assert f._safe(s, top, start, [start], other, end) == accepted


def simulate(monkeypatch, stage, side="both", fault="", initial=None):
    monkeypatch.setattr(f.p.Scene, "from_reset", lambda _: scene())
    top = None if fault == "missing" else np.array([0., .42, 1.21])
    monkeypatch.setattr(f, "crown", lambda *_: top)
    bases = np.array([[x, 0., 0., 1., 0., 0., 0.] for x in (.55, -.55)])
    gap = np.array([.011, .06])
    closed = np.array([True, False])
    if fault == "open":
        gap[0], closed[0] = .06, False
    jaws = np.array([[.0, -.10, 1.10], [-.35, .20, 1.10]])
    if initial is not None:
        jaws[0] = initial
    grip = np.zeros_like(bases)
    fingertips = np.zeros((2, 2, 3))
    obs = dict(gripper_close_command=closed, fingertip_origin_distance=gap,
               fingertip_position_base=fingertips, base_pose_world=bases, grasp_pose_base=grip,
               controller_target=np.full((2, 9), .6))
    calls, history, actions = [], [], []

    def decide(phase, features, options):
        assert features["phase"] == phase
        assert not {"score", "reward", "seed", "success"}.intersection(features)
        json.dumps(features, allow_nan=False)
        calls.append(features)
        return {"stop": "stop", "invalid": "jump"}.get(fault, options[0])

    def read(s, top, obs, seek, collar, offset):
        assert collar == (stage == "neck")
        near = [jaws[0]+np.array([[.002*i, .002*j, 0] for i in (-1, 1) for j in (-1, 1)])]*4
        patch = None if fault == "blind" else jaws[0].copy()
        rows = {k: dict(blue_mm=10, rim_mm=None) for k in f.p.SIDES}
        support = dict(left=True, right=fault != "lost")
        return jaws, rows, support, near, patch, [1, 2]

    monkeypatch.setattr(f, "_read", read)
    ctl = f.Followup("A", {}, dict(angle="down", lift=7.5, offset=0),
                     dict(stage=stage, side=side), decide)
    for step in range(1201):
        obs["simulation_time_s"] = step/20
        fingertips[:] = (jaws-bases[:, :3])[:, None, :]
        grip[:, :3] = jaws-bases[:, :3]
        action, info = ctl.tick(obs)
        json.dumps(info, allow_nan=False)
        history.append(info)
        if action is None:
            assert len(calls) <= 12
            assert len(set(r["tick"] for r in calls)) == len(calls)
            return history, calls, np.asarray(actions)
        assert action.shape == (2, 9) and action.dtype == np.float32
        assert np.isfinite(action).all() and abs(action).max() <= 1
        assert not action[1].any()
        actions.append(action)
        closed[action[:, 8] > .5] = True
        closed[action[:, 8] < -.5] = False
        gap[:] = np.where(closed, .011, .06)
        if not (fault == "stuck" and ctl.stage == stage):
            jaws[:, :2] += action[:, :2]*.616/20
            jaws[:, 2] += action[:, 3]*.077
    raise AssertionError("Exceeded horizon")


@pytest.mark.parametrize("stage,side", [
    ("opposite", "left"), ("opposite", "right"), ("neck", "both"),
    ("shoulders", "left"), ("shoulders", "right"), ("front", "both")])
def test_live_trajectories(monkeypatch, stage, side):
    history, calls, actions = simulate(monkeypatch, stage, side)
    end = history[-1]
    assert end["reason"] == "followup_complete"
    assert end["advance_at"] == 0 and 0 < end["pull_at"] < len(history)
    assert len(calls) == end["pull_sets"]+1
    assert not actions[-10:].any() and all(x["stage"] == "settle" for x in history[-11:])
    path = np.asarray([r["jaw_mm"] for r in history])
    if stage == "neck":
        assert path[:, 2].max() > 1310 and path[-1, 1] > 600
        assert np.min(path[abs(path[:, 1]-420) < 150, 2]) > 1285
    elif stage == "opposite":
        assert path[-1, 1]-path[0, 1] > 75
        assert path[-1, 0]*(1 if side == "left" else -1) > 26
    elif stage == "shoulders":
        assert abs(path[-1, 0]) > 245 and path[-1, 2] < 1030
    else:
        assert path[0, 2]-path[-1, 2] > 40


def test_reacquire_and_transfer_from_previous_stage(monkeypatch):
    hist, calls, _ = simulate(monkeypatch, "neck", fault="open")
    assert calls[0]["phase"] == "grasp"
    assert hist[-1]["reason"] == "followup_complete"
    final = np.asarray(hist[-1]["jaw_mm"])/1000
    hist, _, _ = simulate(monkeypatch, "shoulders", "left", initial=final)
    assert hist[-1]["reason"] == "followup_complete"


@pytest.mark.parametrize("fault,reason", [
    ("missing", "head_unresolved"), ("stop", "decision_stop"), ("invalid", "invalid_decision"),
    ("blind", "neckline_unresolved"), ("lost", "collar_unobserved"), ("stuck", "reach_stalled")])
def test_stops(monkeypatch, fault, reason):
    history, calls, actions = simulate(monkeypatch, "neck", fault=fault)
    assert history[-1]["reason"] == reason
    if fault != "stuck":
        assert history[-1]["pull_at"] is None


def test_direct_front_hold(monkeypatch):
    history, calls, actions = simulate(monkeypatch, "front", fault="open")
    assert len(calls) == 1 and calls[0]["phase"] == "front"
    assert history[-1]["pull_at"] == 0 and history[-1]["reason"] == "followup_complete"
    assert len(actions) >= 10 and not actions.any()
