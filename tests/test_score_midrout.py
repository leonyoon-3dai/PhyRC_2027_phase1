"""V9.16 geometry from support through handoff to the opening search."""
import numpy as np
import pytest

from participant.score_first import hem, policy, transfer
from test_score_pickup import blank


HANDS = np.array([[.1, -.19, 1.12], [.1, .19, 1.14]])


def wrist_offset(yaw, reach):
    return np.column_stack([reach*np.cos(yaw)+.08742*np.sin(yaw),
                            reach*np.sin(yaw)-.08742*np.cos(yaw)])


@pytest.mark.parametrize("width,skew,yaw", [
    (.190, .0, .38), (.208, -.20, .50), (.26, .20, .42),
    (.34, -.14, .38), (.49, .016, 0.),
])
def test_lift_then_straighten_from_r1(width, skew, yaw):
    start = np.array([[1.63, -1.2, .72], [1.63+skew, -1.2+width, .68]])
    limit = np.linalg.norm(start[1]-start[0])-.008
    route = transfer.plan(start, np.eye(3), HANDS, "v9-middle", limit, yaw)
    assert [p[0] for p in route] == ["lift", "clear", "carry"]
    high, clear, carry = [p[1] for p in route]
    np.testing.assert_allclose(high[1, :2], start[1, :2])
    assert clear[1, 1] == start[1, 1]
    assert (clear[:, 0] <= high[:, 0]+1e-8).all()
    np.testing.assert_allclose(clear[1]-clear[0], [0., limit, 0.])
    np.testing.assert_allclose(carry-clear, np.tile(carry[1]-clear[1], (2, 1)))
    assert carry[:, 1].mean() == pytest.approx(HANDS[:, 1].mean())
    for _, pair, front, splay, *_ in route:
        heading = np.arctan2(front[1], front[0])+np.array([splay, -splay])
        assert heading[0] >= yaw-1e-8
        assert heading[1] == pytest.approx(0.)
        bases = pair[:, :2]-wrist_offset(heading, policy.REACH)
        assert bases[1, 1]-bases[0, 1] >= .48-1e-8
        assert np.linalg.norm(pair[1]-pair[0]) <= limit+1e-8

    axes = np.diag([-1., -1., 1.])
    offset = np.array([.017, -.09, 0.])
    moved = transfer.plan(start@axes+offset, axes, HANDS@axes+offset,
                          "v9-middle", limit, yaw)
    for a, b in zip(route, moved):
        np.testing.assert_allclose(a[1]@axes+offset, b[1], atol=1e-8)
        np.testing.assert_allclose(a[2]@axes, b[2])


@pytest.mark.parametrize("flip", [True, False])
@pytest.mark.parametrize("limit", [.187, .212, .296, .337])
def test_short_turn_slack_then_restore_span(limit, flip):
    path = list(hem.targets(np.eye(3), np.zeros((2, 3)), HANDS, flip,
                            guided=True, span_limit=limit, middle=True))
    names = [p[0] for p in path]
    assert names[:2] == ["face_in", "slacken"] and names[-1] == "present_hem"
    assert names.count("turn_roll") == (81 if flip else 0)
    for label, _, jaws, yaw, reach in path:
        delta = jaws[1]-jaws[0]
        if label in ("face_in", "present_hem"):
            assert np.linalg.norm(delta) == pytest.approx(limit)
            assert np.linalg.norm(delta[:2]) >= min(.2, .97*limit)-1e-8
        else:
            assert np.linalg.norm(delta) == pytest.approx(limit-.010)
            bases = jaws[:, :2]-wrist_offset(yaw, reach)
            corners = np.maximum([1.12, .60]-abs(bases), 0.)
            assert np.linalg.norm(corners, axis=1).min() > .26
    assert np.sign(delta[2]) == (-1 if flip else 1)


@pytest.mark.parametrize("side", ["upper", "lower", "overhang", None])
def test_middle_support_handoff(monkeypatch, side):
    ctl = transfer.Transfer(policy, lambda obs: HANDS, entry="v9-middle")
    p = ctl.pickup
    assert not (p.outer_grip or p.inner_grip or p.upper or ctl.port)
    p.axes, p.origin, p.neck_up = np.eye(3), np.zeros((2, 3)), True
    p.phase, p.age = "support", 10
    ctl.limb_estimator = lambda obs: None
    monkeypatch.setattr(policy, "follows", lambda obs, i: True)
    if side is None:
        p.middle = None
        width, yaw = .49, 0.
    else:
        width, yaw = .26, .45
        p.middle.yaw, p.middle.side = yaw, side
    obs = blank()
    headings = np.array([yaw, 0.])
    base, jaw = obs["base_pose_world"], obs["grasp_pose_base"]
    base[:, :2] = [[1.7, 0.], [1.54, width]]-wrist_offset(headings, policy.REACH)
    base[:, 3], base[:, 6] = np.cos(headings/2), np.sin(headings/2)
    jaw[:, :3] = [policy.REACH, -.08742, .7]
    fingers = np.repeat(jaw[:, None, :3], 2, axis=1)
    fingers[1, :, 1] -= .012
    obs["fingertip_position_base"] = fingers
    obs["controller_target"][:, :5] = [.76, .26, 0., policy.PITCH, 0.]
    action = ctl(obs)
    guide = ctl.opening.guide
    assert guide.lift and guide.middle is ctl.middle and guide.middle_side == side
    assert guide.scoop and guide.diagonal is None
    assert guide.span_limit == pytest.approx(np.hypot(.16, width-.012)-.008)
    assert action.dtype == np.float32 and action.shape == (2, 9)
    assert np.max(abs(action)) <= 1. and not action[:, 8].any()
    # Narrowing to the shorter fingertip reading can require a slight
    # increase in R0 yaw even on a fallback corner pickup.
    expected = .72*(2*ctl.route[0][3]-yaw)
    np.testing.assert_allclose(action[:, 2], [expected, 0.], atol=1e-6)
    if side:
        assert expected == pytest.approx(0.)
    # If the tips are farther apart or missing, the grasp distance still caps travel.
    for shift in (.020, np.nan):
        fingers[1, :, 1] = jaw[1, 1]+shift
        distance = transfer.middle_span(obs, policy, transfer.grasp_positions(obs, policy))
        assert distance == pytest.approx(np.hypot(.16, width)-.008)


def test_synchronized_clear_velocity_and_wrist_sweep(monkeypatch):
    ctl = transfer.Transfer(policy, lambda obs: HANDS, entry="v9-middle")
    ctl.limb_estimator = lambda obs: None
    monkeypatch.setattr(policy, "follows", lambda obs, i: True)
    obs = blank()
    yaw = .45
    obs["base_pose_world"][0, 3] = np.cos(.5*yaw)
    obs["base_pose_world"][0, 6] = np.sin(.5*yaw)
    obs["grasp_pose_base"][:, :3] = [.60, -.08742, .75]
    obs["controller_target"][:, :5] = [.76, .26, 0., policy.PITCH, 0.]
    start = transfer.grasp_positions(obs, policy)
    travel = np.array([[-.24, -.03, .0], [-.06, .0, .0]])
    front = np.array([np.cos(.5*yaw), np.sin(.5*yaw), 0.])
    ctl.route = [("clear", start+travel, front, .5*yaw, .105, .22)]
    action = ctl(obs)
    # At the same supported pose, each jaw must cover the same fraction
    # of its own path despite different distances and commanded arm travel.
    for i, base in enumerate(obs["base_pose_world"]):
        pitch = policy.PITCH + action[i, 6]*.275
        dx = action[i, 4]*.0605 + .295358*(np.cos(pitch)-np.cos(policy.PITCH))
        local = action[i, :2]*.616 + [20*dx, 0.]
        velocity = policy.rot(base)[:2, :2] @ local
        expected = .22*travel[i, :2]/np.linalg.norm(travel[0])
        np.testing.assert_allclose(velocity, expected, atol=1e-6)
