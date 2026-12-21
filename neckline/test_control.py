"""CPU-only synthetic geometry and action checks. No GPU, scorer or network."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from neckline import controller as c, perception as p


def scene():
    limbs = np.array([[[x, y, 1.] for y in (-.08, 0., .20)] for x in (.17, -.17)])
    return p.Scene([(a[0], np.eye(3), .28, .08) for a in limbs], limbs,
                   np.array([0., 0., 1.]), np.eye(3)[0], np.eye(3)[1])


def test_target_requires_a_single_curved_trim_and_shared_panel():
    eyes = {i: np.array([(-1)**i*.5, -.5, 1.5]) for i in range(1, 5)}
    x = np.arange(-.08, .081, .003)
    trim = np.column_stack([x, -.20+.80*abs(x), np.ones(len(x))])
    panel = trim+[0, .01, 0]
    point, views = p.target(scene(), [(panel, trim)]*4, eyes)
    assert len(views) == 2 and np.linalg.norm(point-[0., -.18, 1.]) < .01
    empty = np.empty((0, 3))
    assert p.target(scene(), [(panel, trim)]+[(empty, empty)]*3, eyes)[0] is None
    assert p.target(scene(), [(empty, trim)]*4, eyes)[0] is None
    assert p.target(scene(), [(panel, trim)]*4, eyes, point+.05)[0] is None
    extended = np.vstack([trim, trim+[0, -.08, 0]])
    assert p.target(scene(), [(np.vstack([panel, panel+[0, -.08, 0]]), extended)]*4, eyes)[0] is None
    straight = trim.copy()
    straight[:, 1] = -.20
    assert p.target(scene(), [(straight+[0, .01, 0], straight)]*4, eyes)[0] is None


def test_arm_coverage_needs_two_views():
    r = np.linspace(-.02, .02, 15)
    points = np.vstack([np.column_stack([r+x, np.full(15, .14), np.full(15, 1.04)])
                        for x in (-.17, .17)])
    rows, supported = p.coverage(scene(), [(points, points)]*2)
    assert all(supported.values()) and rows["left"]["rim_mm"] == -60.
    assert not any(p.coverage(scene(), [(points, points)])[1].values())


def run(monkeypatch, variant="A", fault=None):
    # Match the controller's 20 Hz command scaling with an ideal velocity plant.
    monkeypatch.setattr(c.Scene, "from_reset", lambda _: scene())
    g = np.array([[.085, -.05, 1.09], [-.14, .03, 1.10]])
    robot = np.array([[.50, .0, .0, 1., 0., 0., 0.], [-.50, .0, .0, 1., 0., 0., 0.]])
    gap = np.full(2, .01)
    closed = np.array([True, True])
    proofs = {k: dict(jaw=f"R{i}", end=i+3, inward_mm=7) for i, k in enumerate(p.SIDES)}
    progress = SimpleNamespace(tests=proofs, dressing=object(), started=14)
    ctl = c.Controller(variant, {}, None if fault == "probe" else progress)
    obs = dict(base_pose_world=robot, grasp_pose_base=robot.copy(), controller_target=np.ones((2, 9)),
               gripper_close_command=closed, fingertip_origin_distance=gap)
    obs['grasp_pose_base'][:, :2] = 0.
    patch = np.array([0., -.08, 1.085])
    off = np.array([[.001*i, .001*j, 0.] for i in (1, -1) for j in (1, -1)])

    def sense(scene, obs, seek, previous):
        seen = fault != "missing" and not (fault == "loss" and ctl.stage == "pull")
        rows = {side: {"rim_mm": -40., "blue_mm": -100.+(0 if fault == "stalled" else ctl.step*.20)}
                for side in p.SIDES}
        if fault == "retreat" and ctl.pull_at is not None:
            rows["right"]["blue_mm"] -= 18
        if fault == "slip":
            rows["right"]["rim_mm"] -= {"settle": 16, "resettle": 33}.get(ctl.stage, 0)
        surface = (patch if fault == "false_pinch" else g[0])+off
        target = None if fault == "hidden" or not seek else patch
        return g, rows, dict(left=True, right=seen), [surface]*4, [2, 2], target, [1, 2]

    monkeypatch.setattr(c, "observe", sense)
    history, actions = [], []
    for step in range(500):
        obs["simulation_time_s"] = step*.05
        action, info = ctl.tick(obs)
        json.dumps(info, allow_nan=False)
        history.append(info)
        if action is None:
            return history, np.array(actions)
        assert action.dtype == np.float32 and action.shape == (2, 9)
        assert np.isfinite(action).all() and abs(action).max() <= 1
        actions.append(action)
        closed[action[:, 8] < -.5] = False
        closed[action[:, 8] > .5] = True
        if fault != "jam":
            gap[:] = np.where(closed, .010, .044)
        g[:, :2] += action[:, :2]*.616/20.
        g[:, 2] += action[:, 3]*.077
    raise AssertionError("Missing terminal boundary")


def test_direction_is_the_only_difference(monkeypatch):
    histories = [run(monkeypatch, v) for v in ("A", "B")]
    a, b = (h[-1] for h, _ in histories)
    assert a["pull_at"] == b["pull_at"] > a["advance_at"] == b["advance_at"] > 30
    assert a["pre_release_mm"] == b["pre_release_mm"] and a["post_release_mm"] == b["post_release_mm"]
    at = a["pull_at"]
    assert np.array_equal(histories[0][1][:at], histories[1][1][:at])
    assert a["reason"] == b["reason"] == "pull_complete"
    for (history, commands), delta in zip(histories, ([0., 15., 0.], [0., 12., -9.])):
        assert np.allclose(history[-1]["travel_mm"], delta, atol=.05)
        assert history[-1]["pull_sets"] == 6
        assert not commands[at:, 1].any()
        assert commands[:at, 1, 8].max() <= 0
        assert {r["advance_at"] for r in history[a["advance_at"]:]} == {a["advance_at"]}


@pytest.mark.parametrize("fault,reason", [
    ("hidden", "neckline_unresolved"), ("missing", "recheck_timeout"),
    ("false_pinch", "lift_unconfirmed"), ("loss", "arm_support_unobserved"),
    ("jam", "release_unconfirmed"), ("slip", "continued_retreat"),
    ("stalled", "cloth_stalled"), ("probe", "pull_complete"), ("retreat", "arm_retreat")])
def test_gate_and_stops(monkeypatch, fault, reason):
    h, actions = run(monkeypatch, fault=fault)
    result = h[-1]
    assert result["reason"] == reason
    if fault == "missing":
        assert len(actions) == c.RECHECK and not actions.any()
    if fault in ("jam", "slip", "missing"):
        assert result["advance_at"] is None
    if fault == "retreat":
        assert result["tick"] == result["pull_at"]+1
    if fault not in ("probe", "stalled", "retreat"):
        assert result["pull_at"] is None
    if fault == "probe":
        assert all(5 <= x <= 10 for x in result["tests_mm"].values())


def test_real_camera_shapes_empty_frame_abstains():
    bases = np.array([[x, 0., 0., 1., 0., 0., 0.] for x in (-.5, .5)])
    obs = dict(rgb=np.zeros((5, 256, 256, 3), np.uint8),
               depth=np.zeros((5, 256, 256, 1), np.float32),
               depth_valid=np.zeros((5, 256, 256, 1), bool),
               base_pose_world=bases, grasp_pose_base=bases)
    _, rows, support, near, count, point, ids = p.observe(scene(), obs, seek=True)
    assert not any(support.values()) and not any(count)
    assert rows["left"]["blue_mm"] is None and point is None and not ids
    assert all(len(view) == 0 for view in near)
