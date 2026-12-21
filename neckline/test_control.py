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
    for offset in (-22, 22):
        patch, ids = p.target(scene(), [(panel, trim)]*4, eyes, offset_mm=offset)
        assert len(ids) == 2 and np.sign(offset)*patch[0] > .010
        assert np.linalg.norm(panel-patch, axis=1).min() < .009
        continued, _ = p.target(scene(), [(panel, trim)]*4, eyes, patch, -offset)
        np.testing.assert_allclose(continued, patch)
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


def run(monkeypatch, variant="A", fault=None, decide=None, strategy=None):
    # Match the controller's 20 Hz command scaling with an ideal velocity plant.
    monkeypatch.setattr(c.Scene, "from_reset", lambda _: scene())
    g = np.array([[.085, -.05, 1.09], [-.14, .03, 1.10]])
    robot = np.array([[.50, .0, .0, 1., 0., 0., 0.], [-.50, .0, .0, 1., 0., 0., 0.]])
    gap = np.full(2, .01)
    closed = np.array([True, True])
    proofs = {k: dict(jaw=f"R{i}", end=i+3, inward_mm=7) for i, k in enumerate(p.SIDES)}
    progress = SimpleNamespace(tests=proofs, dressing=object(), started=14)
    ctl = c.Controller(variant, {}, None if fault == "probe" else progress,
                       decide=decide, strategy=strategy)
    obs = dict(base_pose_world=robot, grasp_pose_base=robot.copy(), controller_target=np.ones((2, 9)),
               gripper_close_command=closed, fingertip_origin_distance=gap)
    obs['grasp_pose_base'][:, :2] = 0.
    patch = np.array([0., -.08, 1.085])
    off = np.array([[.001*i, .001*j, 0.] for i in (1, -1) for j in (1, -1)])

    def sense(scene, obs, seek, previous, offset_mm):
        assert offset_mm == (0 if strategy is None else strategy["offset"])
        seen = (fault != "missing" and not (fault == "loss" and ctl.stage == "pull")
                and not (fault == "gap" and ctl.step == 14))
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


def test_callback_only_at_confirmed_boundaries(monkeypatch):
    calls = []

    def decide(phase, features, options):
        json.dumps(features, allow_nan=False)
        assert not {"score", "seed", "slot", "replay", "success"}.intersection(features)
        assert all(features["support"].values())
        assert features["closed"] == {"release": [True, True], "grasp": [False, False],
                                      "pull": [True, False]}[phase]
        if phase == "grasp":
            assert len(features["views"]) >= 2 and features["patch_mm"] is not None
        if phase == "pull":
            assert features["pull_sets"] == len(calls)-2
            assert 5 <= features["measured_lift_mm"] <= 10
        calls.append((phase, features["tick"]))
        # The callback has no references to live controller data.
        features["support"].clear()
        features["coverage_mm"]["left"]["blue_mm"] = 1e6
        return options[0]

    h, commands = run(monkeypatch, decide=decide)
    original, automatic = run(monkeypatch)
    assert np.array_equal(commands, automatic)
    assert [phase for phase, _ in calls] == ["release", "grasp"]+["pull"]*6
    assert len(set(step for _, step in calls)) == len(calls)
    assert h[-1]["reason"] == "pull_complete"
    assert h[-1]["pre_release_mm"] == original[-1]["pre_release_mm"]
    assert [row["decision"]["phase"] for row in h if "decision" in row] == [c[0] for c in calls]


def test_rescan_moves_open_tool_with_limited_budget(monkeypatch):
    def rescan(phase, features, options):
        if phase == "grasp":
            assert ("rescan" in options) == bool(features["scans_left"])
            return "rescan" if "rescan" in options else "stop"
        return "proceed"

    h, actions = run(monkeypatch, decide=rescan)
    assert sum(row.get("decision", {}).get("choice") == "rescan" for row in h) == 3
    assert actions[:, 0, 2].any() and not np.any(actions[:, :, 8] > .5)
    assert h[-1]["reason"] == "decision_stop" and h[-1]["pull_at"] is None


@pytest.mark.parametrize("fault,second", [(None, 20), ("gap", 25)])
def test_wait_requires_fresh_half_second(monkeypatch, fault, second):
    times = []

    def decide(phase, features, options):
        if phase != "release":
            return "proceed"
        assert features["delta_mm"] == [[0, 2], [0, 2]]
        assert ("wait" in options) == (not features["waited"])
        times.append(features["tick"])
        return "wait" if len(times) == 1 else "proceed"

    h, actions = run(monkeypatch, fault=fault, decide=decide)
    assert times == [10, second]
    assert not actions[:second].any()
    assert (actions[second, :, 8] == -1).all()
    assert h[-1]["reason"] == "pull_complete"


@pytest.mark.parametrize("variant,angle", [("A", "flat"), ("B", "down")])
def test_n01_unchanged_on_proceed(monkeypatch, variant, angle):
    _, baseline = run(monkeypatch, variant=variant)
    _, supervised = run(monkeypatch, variant=variant, decide=lambda *args: "proceed",
                        strategy=dict(angle=angle, offset=0, lift=7.5))
    np.testing.assert_array_equal(baseline, supervised)


@pytest.mark.parametrize("phase", ["release", "grasp", "pull"])
def test_stop_no_extra_action(monkeypatch, phase):
    def decide(asked, features, options):
        return "stop" if phase == asked else "proceed"

    h, actions = run(monkeypatch, decide=decide)
    assert h[-1]["reason"] == "decision_stop"
    assert h[-1]["tick"] == len(actions)
    if phase == "release":
        assert not actions.any()
    elif phase == "grasp":
        assert not np.any(actions[:, :, 8] > .5)
    else:
        assert h[-1]["pull_sets"] == 0 and h[-1]["pull_at"] is None


def test_reject_unlisted_or_mutated_choice(monkeypatch):
    def forged(phase, features, options):
        options.append("move")
        return "move"

    h, actions = run(monkeypatch, decide=forged)
    assert not actions.any() and h[-1]["reason"] == "invalid_decision"
    h, actions = run(monkeypatch, fault="missing", decide=lambda *_: pytest.fail("premature call"))
    assert h[-1]["reason"] == "recheck_timeout"


def test_one_guarded_retry_on_stall(monkeypatch):
    calls = []

    def decide(phase, features, options):
        if phase == "pull" and features["pull_sets"]:
            assert options == ["retry", "stop"] and features["stalls"] == 1
            calls.append(features["tick"])
        return options[0]

    h, actions = run(monkeypatch, fault="stalled", decide=decide)
    assert len(calls) == 1 and not actions[calls[0]:calls[0]+5].any()
    assert h[-1]["reason"] == "cloth_stalled" and h[-1]["pull_sets"] == 2


@pytest.mark.parametrize("angle,offset,lift,expected", [
    ("flat", 0, 6, (0., 15., 0.)), ("down", 22, 7.5, (0., 12., -9.)),
    ("shallow", -22, 9, (0., 14.4, -4.2)), ("steep", 0, 9, (0., 9., -12.))])
def test_bounded_strategy(monkeypatch, angle, offset, lift, expected):
    h, _ = run(monkeypatch, strategy=dict(angle=angle, offset=offset, lift=lift))
    assert h[-1]["reason"] == "pull_complete"
    np.testing.assert_allclose(h[-1]["travel_mm"], expected, atol=.05)
    first = next(row for row in h if row["stage"] == "test_lift")
    measured = h[h[-1]["pull_at"]]["jaw_mm"][2]-first["jaw_mm"][2]
    assert (5 if lift == 7.5 else lift-1) <= measured <= 10


@pytest.mark.parametrize("invalid", [dict(angle="anything"), dict(offset=8), dict(lift=10),
                                    dict(offset=False), dict(command="open")])
def test_unbounded_strategy_rejected(invalid):
    with pytest.raises(ValueError):
        c.validate_strategy(dict(dict(angle="flat", offset=0, lift=7.5), **invalid))
