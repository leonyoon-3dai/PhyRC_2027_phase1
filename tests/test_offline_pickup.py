import numpy as np
import pytest

from participant.score_first import hem, policy, transfer
from participant.score_first.offline_pickup import Approach
from test_score_pickup import blank, render_table


def table(flip):
    obs = blank()
    render_table(obs)
    if flip is not None:
        z = obs["depth"][3, ..., 0]
        v, u = np.indices(z.shape)
        x = z*(policy.HEAD[0, 1]*(v-127.5)/policy.FOCAL+policy.HEAD[0, 2])+policy.HEAD[0, 3]
        across = abs(z*(u-127.5)/policy.FOCAL)
        collar = 1.77 - np.maximum(0., .085-across)*flip
        obs["rgb"][3, (abs(x-collar) < .013) & (across < .12)] = [245, 221, 60]
    return obs


@pytest.mark.parametrize("flip", [True, False, None])
def test_flat_shirt_observation_is_passive(flip):
    obs = table(flip)
    agent = Approach()
    np.testing.assert_array_equal(agent(obs), policy.Pickup()(obs))
    assert agent.pickup.neckline is None
    assert agent.neck_up is flip
    assert agent.axes is agent.pickup.axes
    agent.reset()
    assert agent.neck_up is agent.axes is agent.hands is agent.route is None


def test_disagreeing_cameras_retry_before_contact(monkeypatch):
    obs = table(True)
    agent = Approach()
    with monkeypatch.context() as patch:
        patch.setattr(hem, "neckline", lambda obs, i, *args: bool(i))
        agent(obs)
        assert agent.neck_up is None and agent.pickup.phase == "approach"
    agent(obs)
    assert agent.neck_up is True


def test_carry_handoff_without_present_or_idle_tick(monkeypatch):
    obs = table(True)
    centers = np.array([[-.07, -.32, 1.13], [.06, .05, 1.14]])
    agent = Approach()
    agent.estimate = lambda _: centers
    reference = transfer.Transfer(policy, agent.estimate)
    monkeypatch.setattr(policy, "wrist_corner", lambda obs, i, axes, goal: goal[:2].copy())
    monkeypatch.setattr(policy, "follows", lambda obs, i: True)
    close_ticks = 0
    visited = set()
    for step in range(800):
        # Ideal actuators for the parallel-base approach, no cloth simulation.
        target = obs["controller_target"]
        lift, arm, yaw, pitch, roll = target[:, :5].T
        pose = obs["grasp_pose_base"]
        pose[:, 0] = .1709 + arm + .295358*np.cos(pitch)
        pose[:, 1] = -.08742
        pose[:, 2] = .1782205 + lift - .295358*np.sin(pitch)
        obs["joint_position"][:, 9] = pitch
        action = agent(obs)
        if action is None:
            assert step == reference.tick == agent.tick
            assert reference.route[reference.index][0] == "present" and reference.age == 0
            break
        np.testing.assert_array_equal(action, reference(obs))
        assert action.dtype == np.float32 and action.shape == (2, 9)
        if action[:, 8].any():
            assert np.all(action[:, 8] == 1)
            close_ticks += 1
        if agent.route and agent.age:
            visited.add(agent.route[agent.index][0])
        target[:, :5] += action[:, 3:8]*[.077, .0605, .275, .275, .275]
        obs["base_pose_world"][:, :2] += action[:, :2]*.0308
    else:
        pytest.fail("The V3 carry did not finish")
    assert close_ticks == 19 and agent.pickup.age == 70
    assert visited == {"lift", "clear", "carry"}
    opening = hem.Opening(agent.geo, agent.pickup, agent.hands)
    first = opening(obs, step+1, transfer.grasp_positions(obs, agent.geo))
    assert opening.flip is True and opening.label == "face_in"
    assert first.shape == (2, 9) and np.any(first)


def test_failed_route_and_slip_are_not_handoffs():
    obs = blank()
    agent = Approach()
    agent.route = []
    assert not agent(obs).any()
    agent.route = [("carry", None, None, None, None, None)]
    agent.lost[0] = 4
    assert not agent(obs).any() and agent.paused
