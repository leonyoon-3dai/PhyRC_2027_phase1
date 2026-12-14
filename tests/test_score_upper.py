"""Raised second grasp on a separately visible top lip."""
from zipfile import ZipFile
import numpy as np
import pytest

from participant.score_first import package, policy, top_grip, transfer
from test_score_pickup import blank, render_table


class Geo:
    @staticmethod
    def colors(obs, cam):
        return None, True, None

    @staticmethod
    def cloud(obs, cam, mask):
        return obs[cam]


def bands(gap=.031, floor=.005, robots=2):
    parts = []
    for dy in (.06, .08, .10):
        for dz in (floor, floor+gap):
            for x in np.linspace(-.01, .01, 6):
                parts.append([x, dy, dz])
    points = np.array(parts)
    return {cam:points if cam <= robots else points[:0] for cam in range(1, 5)}


@pytest.mark.parametrize('gap,floor,robots,allowed', [
    (.03,.005,2,True), (.03,.005,1,False), (.03,.005,0,False),
    (.019,.005,2,False), (.00,.005,2,False), (.03,.016,2,False),
])
def test_two_resolved_layers_before_lowering(gap, floor, robots, allowed):
    planner = top_grip.Upper(Geo)
    views = bands(gap, floor, robots)
    for tick in (1, 2):
        planner.inspect(views, np.eye(3), np.zeros(3), tick)
        assert (planner.target is not None) == (tick == 2 and allowed)
    if allowed:
        assert planner.target == pytest.approx(.024)
    planner.inspect(bands(robots=0), np.eye(3), np.zeros(3), 3)
    assert planner.target is None


def second_grasp():
    obs = blank()
    render_table(obs)
    actor = transfer.Transfer(policy, None, entry="v9-upper").pickup
    actor.neckline = lambda *_: True
    actor(obs)
    actor.held[1] = True
    actor.upper.target = .024
    actor.enter("lower")
    return obs, actor


def test_limited_descent_and_25mm_sampling_lift():
    # Synthetic lag, no cloth model. Check the command before each observation.
    obs, actor = second_grasp()
    cmd = obs["controller_target"][0]
    table = actor.goals[0, 2]
    offset = .1782205-.295358*np.sin(policy.PITCH)
    cmd[0] = table+.205-offset
    cmd[1] = policy.REACH-.1709-.295358*np.cos(policy.PITCH)
    cmd[3] = policy.PITCH
    height = .205
    phases = []
    for _ in range(130):
        obs["grasp_pose_base"][0, 2] = table+height
        a = actor(obs)
        assert not a[1].any() and np.max(abs(a)) <= 1.
        cmd[:5] += a[0, 3:8]*[.077, .0605, .275, .275, .275]
        target = cmd[0]+offset-table
        assert target >= .024-1e-7
        height += .22*(target+.0006-height)
        if not phases or phases[-1] != actor.phase:
            phases.append(actor.phase)
        if a[0, 8] > 0:
            assert abs(height-.024) < .002
        if actor.phase == "test":
            break
    assert phases == ["lower", "settle", "close", "sample", "test"]
    assert height == pytest.approx(.049, abs=.002)


def test_timeout_never_closes_blindly():
    obs, actor = second_grasp()
    obs["grasp_pose_base"][0, 2] = actor.goals[0, 2]+.06
    actor.age = 65
    assert not actor(obs)[:, 8].any()
    assert actor.phase == 'recover'
    for _ in range(28):
        a = actor(obs)
        assert not a[1].any()
    assert actor.phase == 'refine' and actor.upper.target is None and actor.retry[0] == 1


def test_distinct_upper_package(tmp_path):
    for entry in ('v9-lift','v9-upper'):
        path = tmp_path/(entry+'.zip')
        package.package(path, entry=entry)
        with ZipFile(path) as z:
            assert ('top_grip.py' in z.namelist()) == (entry == 'v9-upper')


def test_resolve_before_wrist_occludes_band(monkeypatch):
    obs, actor = second_grasp()
    actor.upper.reset()
    actor.enter("refine")
    actor.fine[0] = False
    checks = []
    monkeypatch.setattr(policy, 'wrist_corner', lambda obs,i,axes,goal:goal[:2].copy())
    def record(frame, axes, center, step):
        checks.append(actor.age)
    monkeypatch.setattr(actor.upper, 'inspect', record)
    for _ in range(26):
        actor(obs)
    assert checks == [10,14,18] and actor.phase == 'lower'
