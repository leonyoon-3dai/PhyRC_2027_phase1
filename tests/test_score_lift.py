"""V9.12 inward pickup, oblique search, low approach and retention."""
from types import SimpleNamespace
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import guide, hem, package, policy, transfer, wrist
from test_score_pickup import blank, render_table
from test_score_guide import FakeGeo


@pytest.mark.parametrize("side", [0, 1])
@pytest.mark.parametrize("retry,shift", [(0, .020), (1, 0.), (2, .025)])
def test_inward_on_both_visible_corners(monkeypatch, side, retry, shift):
    obs = blank()
    render_table(obs)
    actor = transfer.Transfer(policy, None, entry="v9-lift").pickup
    actor.neckline = lambda *_: True
    actor(obs)
    actor.held[1] = side == 0
    actor.enter("refine")
    actor.age = 4
    actor.retry[side] = retry
    start = actor.goals.copy()
    monkeypatch.setattr(policy, "wrist_corner", lambda o, i, axes, guess: guess[:2].copy())
    act = actor(obs)
    expected = np.zeros((2, 3))
    expected[side, 1] = shift*(1-2*side)
    np.testing.assert_allclose(actor.goals-start, expected, atol=1e-6)
    assert actor.fine[side] and not act[:, 8].any()


def scene():
    front = np.array([1., 0., 0.])
    hands = np.array([[0., -.18, 1.10], [0., .18, 1.10]])
    limbs = np.stack([hands+.025*front+.02*guide.UP, hands-.045*front,
                      hands-.2*front-.03*guide.UP], axis=1)
    ctl = SimpleNamespace(goal=hands[::-1]+.18*front+.06*guide.UP, front=front,
                          geo=None, flip=True, finished=True, label='present_hem')
    tracker = SimpleNamespace(observe=lambda *_: dict(left="outside", right="outside"))
    g = guide.Guide(hands, limbs, tracker)
    g.lift, g.span_limit = True, .383
    return g, ctl


def test_package_carry_and_turn_limit(tmp_path):
    archive = tmp_path/'lift.zip'
    package.package(archive, entry='v9-lift')
    with ZipFile(archive) as z:
        assert z.read("entry.txt") == b"v9-lift"
        assert "guide.py" in z.namelist() and "v9_port.py" not in z.namelist()
    start = np.array([[1., -.213, .7], [1., .213, .7]])
    base = np.tile([0., 0., 0., 1., 0., 0., 0.], (2, 1))
    base[1, 1] = .397
    obs = dict(base_pose_world=base, fingertip_position_base=np.zeros((2, 2, 3)))
    limit = transfer.lift_span(obs, policy)
    assert limit == pytest.approx(.383)
    g, ctl = scene()
    route = transfer.plan(start, np.eye(3), g.hands, 'v9-lift')
    pair = route[-1][1]
    assert len(route) == 3 and np.linalg.norm(pair[1]-pair[0]) == pytest.approx(.426)
    for _, _, pair, *_ in hem.targets(np.eye(3), start, g.hands, True, True, limit):
        assert np.linalg.norm(pair[1]-pair[0]) <= limit+1e-8
    for i in range(len(guide.SEARCH)):
        g.reshape(ctl, 1013+40*i)
        assert np.linalg.norm(ctl.end[1]-ctl.end[0]) <= limit+1e-8
        if i in (3, 4):
            expect = [-45., -65. if i == 3 else -55.]
            np.testing.assert_allclose(np.rad2deg([g.twist+g.roll, g.twist-g.roll]), expect)
            assert ctl.end[1, 2] > ctl.end[0, 2]
        assert ((ctl.end-g.limbs[0, 0]) @ ctl.front).min() >= .095-1e-8
        if i == 0:
            delta = ctl.end[1]-ctl.end[0]
            assert delta[2] == pytest.approx(.075)
            assert delta @ ctl.front == pytest.approx(.035)
            assert ctl.end[:, 2].max() < g.limbs[1, 0, 2]
            assert ((ctl.end-g.limbs[1, 0]) @ ctl.front).min() > .095
        ctl.goal = ctl.end.copy()


def test_viable_window_preferred_over_wider_closed_fold():
    front = np.array([1., 0., 0.])
    right = np.cross(front, guide.UP)
    jaws = np.outer([-.19, .19], right)
    x = np.arange(-.189, .190, .002)
    d = np.where((x > -.131) & (x < -.05), .071, np.where(x > .009, .061, 0.))
    direction = (-front+guide.UP)/np.sqrt(2)
    p = np.vstack([np.outer(x, right)+np.outer(d*s, direction) for s in (-.5, .5)])
    obs = {i:p for i in range(1, 5)}
    old = guide.slot(obs, FakeGeo, jaws, front)
    new = guide.lift_slot(obs, FakeGeo, jaws, front)
    assert old['span'] > new['span']
    assert not guide.viable(old) and guide.viable(new)
    assert new['center'] @ right < 0 < old['center'] @ right


@pytest.mark.parametrize("invalid", [False, True])
def test_scoop_from_below_toward_wrist(monkeypatch, invalid):
    g, ctl = scene()
    if invalid:
        g.limbs[1, 2] = g.limbs[1, 0]
    def mouth(obs, geo, jaws, front, anchor=None):
        return dict(center=jaws.mean(0)+[0., .06, 0.], angle=1.13, gap=.03,
                    span=.10, support=1., tilted=.08)
    monkeypatch.setattr(guide, 'lift_slot', mouth)
    monkeypatch.setattr(guide, 'clear_probe', lambda *_: True)
    monkeypatch.setattr(guide, 'near_panel', lambda *_: False)
    phases = []
    for t in range(1000, 1250):
        g.update(ctl, dict(controller_target=np.zeros((2, 9))), t, ctl.goal)
        if not ctl.finished:
            if not phases or phases[-1] != ctl.label:
                phases.append(ctl.label)
            if g.mode in ('probe','unwind'):
                break
            vel = (ctl.end-ctl.goal)/ctl.remaining
            assert np.linalg.norm(vel, axis=1).max() <= .00401
            ctl.goal += vel
            ctl.remaining -= 1
            ctl.finished = not ctl.remaining
    assert phases[:3] == ['spread_1','align_first','under_tip'] and g.lead == 1
    if invalid:
        assert phases[-1] == 'lower_clear'
        return
    assert phases[-1] == 'touch_first'
    offset = mouth(None, None, ctl.end, ctl.front)['center']-g.tip
    along = g.limbs[1, 2]-g.tip
    assert .020 < offset @ along / np.linalg.norm(along) < .040
    assert (ctl.end-ctl.goal)[:, 2].min() > .045


def test_brake_before_opposite_slack_test():
    g, ctl = scene()
    g.lead, g.mode = 1, 'thread'
    track = wrist.WristTracker(g.limbs, None)
    jaws = ctl.goal.copy()
    track._update(998, ['outside', 'outside'], jaws[::-1])
    track._update(999, ['outside', 'partial'], jaws[::-1])
    g.tracker.observe = lambda k, obs: track._update(k, ['outside', 'wrist'], jaws[::-1])
    ctl.finished, ctl.remaining = False, 8
    ctl.goal = jaws+.008*ctl.front
    for t in range(1001, 1005):
        g.update(ctl, {}, t, jaws)
    assert ctl.label == 'test_retention'
    np.testing.assert_allclose(ctl.goal, jaws)
    np.testing.assert_allclose(np.linalg.norm(ctl.end-jaws, axis=1), [0., .007])
    jaws = ctl.end.copy()
    ctl.goal, ctl.finished = jaws.copy(), True
    for t in range(1005, 1011):
        g.update(ctl, {}, t, jaws)
    assert track.first == 1 and g.mode == 'second'


def test_follow_existing_gap_over_a_new_peak():
    front = np.array([1., 0., 0.])
    right = np.cross(front, guide.UP)
    jaws = np.outer([-.19, .19], right)
    x = np.arange(-.189, .190, .002)
    # The broad opening flares to the right. Its original centre stays open.
    d = np.where(abs(x) < .144, np.where(x < 0, .076, .10), 0.)
    direction = (-front+guide.UP)/np.sqrt(2)
    p = np.vstack([np.outer(x, right)+np.outer(d*s, direction) for s in (-.5, .5)])
    obs = {i:p for i in range(1, 5)}
    anchor = -.06*right
    free = guide.lift_slot(obs, FakeGeo, jaws, front)
    follow = guide.lift_slot(obs, FakeGeo, jaws, front, anchor)
    assert guide.viable(free) and guide.viable(follow)
    assert np.linalg.norm(free["center"]-anchor) > .035
    assert np.linalg.norm(follow["center"]-anchor) < .01
    assert guide.lift_slot(obs, FakeGeo, jaws, front, anchor+.05*guide.UP) is None
