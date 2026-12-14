"""Unit and actuator checks for the 90 second public RGB-D policy."""
import importlib.util
from types import SimpleNamespace
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import guide, package
from participant.score_first.guide import UP, clear_probe, slot
from test_score_pickup import blank, render_table


class FakeGeo:
    @staticmethod
    def colors(obs, cam):
        return None, True, None

    @staticmethod
    def cloud(obs, cam, mask):
        return obs[cam]


def example(dy=.07, dz=.06, width=.20, shift=0., yaw=.5, robots=2, anchors=True):
    front = np.array([np.cos(yaw), np.sin(yaw), 0.])
    axes = np.stack([np.cross(front, UP), front, UP])
    origin = np.array([.4, -.22, .86])
    jaws = origin + np.outer([-.17, .17], axes[0])
    x = np.arange(-.169, .17, .002)
    mask = abs(x-shift) < width/2
    # Two continuous strips visible across the selected lateral interval.
    y = np.where(mask, dy/2, 0.)
    z = np.where(mask, dz/2, 0.)
    p = np.vstack([np.column_stack([x, -s*y, s*z]) for s in (1, -1)])
    if not anchors:
        p = p[abs(p[:, 0]) < .11]
    pts = origin + p @ axes
    obs = {i: pts if i <= robots else pts[:0] for i in (1, 2, 3, 4)}
    return slot(obs, FakeGeo, jaws, front), origin, axes


def test_slot():
    s, o, ax = example()
    assert s['cross'] and s['support'] == 1. and s['span'] >= .10
    assert np.isclose(s['gap'], .07*.5+.06*np.sqrt(.75))
    assert np.isclose(s['angle'], np.deg2rad(40))
    assert s['tilted'] > .09
    assert np.allclose((s['center']-o)@ax[1:].T, 0.)
    s, o, ax = example(robots=1, shift=.06, width=.10, yaw=-1.)
    assert not s['cross'] and s['support'] == 0.
    assert np.isclose((s['center']-o)@ax[0], .06)
    assert np.isclose(s['span'], .10)
    assert example(anchors=False)[0] is None
    assert example(robots=0)[0] is None
    assert example(dy=0, dz=0)[0] is None
    assert example(dy=.03, dz=-.06)[0]['gap'] < 0
    assert example(dy=0, dz=.12)[0]['gap'] > .10
    assert example(width=.04, shift=.01)[0]['span'] <= .06
    assert example(width=.02)[0] is None


def test_clear_probe():
    class Geo:
        HEAD = WRIST = np.eye(3, 4)
        FOCAL = 180.

        @staticmethod
        def rot(pose):
            return np.eye(3)

    base = np.tile([0., 0., 0., 1., 0., 0., 0.], (2, 1))
    valid = np.ones((5, 256, 256, 1), dtype=bool)
    depth = np.full(valid.shape, 2., dtype=np.float32)
    obs = dict(base_pose_world=base, grasp_pose_base=base, depth=depth, depth_valid=valid)
    s = dict(center=np.array([0., 0., 1.]), angle=.8)
    front = np.array([1., 0., 0.])
    assert clear_probe(obs, Geo, s, front)
    assert not clear_probe(obs, Geo, None, front)
    depth[4,128,128] = 1.  # Surface in one view vetoes all three clear views.
    assert not clear_probe(obs, Geo, s, front)
    valid[4] = False
    assert clear_probe(obs, Geo, s, front)
    valid[:] = False
    assert not clear_probe(obs, Geo, s, front)
    valid[:] = True
    depth.fill(np.nan)
    assert not clear_probe(obs, Geo, s, front)
    depth.fill(.5)  # Occluded throughout.
    assert not clear_probe(obs, Geo, s, front)
    depth.fill(2.)
    s['center'][0] = 3.
    assert not clear_probe(obs, Geo, s, front)


def test_guard_rejects_a_pocket_or_fold():
    s = dict(gap=.020, tilted=.071, support=.8, span=.08, angle=np.pi/3)
    assert guide.viable(s)
    for key, value in dict(gap=-.002, tilted=.05, support=.4, span=.06, angle=.2).items():
        assert not guide.viable(dict(s, **{key:value}))


@pytest.mark.parametrize('flip', [True, False])
def test_standalone_search_changes_tension_without_blind_crossing(tmp_path, monkeypatch, flip):
    archive = tmp_path/'wrist.zip'
    package.package(archive, entry='v9-wrist')
    with ZipFile(archive) as z:
        z.extractall(tmp_path)
    spec = importlib.util.spec_from_file_location('candidate', tmp_path/'policy.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    agent = module.load_policy(None, None, None)
    assert agent.entry == 'v9-wrist'
    hands = np.array([[-.07, -.32, 1.13], [.06, .05, 1.14]])
    o = blank()
    render_table(o)
    agent.estimate = lambda obs: hands
    agent.pickup.neckline = lambda *_: flip
    monkeypatch.setattr(agent.geo, 'wrist_corner', lambda obs, i, axes, goal: goal[:2].copy())
    monkeypatch.setattr(agent.geo, 'follows', lambda obs, i: True)
    monkeypatch.setattr(agent.guide, 'slot', lambda *args: None)
    headings = np.zeros(2)
    phases = {}
    rolls = {}
    for t in range(1800):
        target = o['controller_target']
        pose = o['grasp_pose_base']
        lift, arm, yaw, pitch, roll = target[:, :5].T
        pose[:, 0] = .1709+arm+.295358*np.cos(pitch)
        pose[:, 1] = -.08742
        pose[:, 2] = .1782205+lift-.295358*np.sin(pitch)
        o['joint_position'][:, 9] = pitch
        a = agent(o)
        assert a.shape == (2, 9) and a.dtype == np.float32 and np.isfinite(a).all()
        assert abs(a).max() <= 1 and (a[:, 8] >= 0).all()
        if agent.opening and agent.opening.label:
            phases.setdefault(agent.opening.label, t)
            rolls.setdefault(agent.opening.label, target[:, 4].copy())
            if agent.opening.guide.started:
                assert np.min((agent.opening.goal-hands.mean(0)) @ agent.opening.front) > .08
        target[:, :5] += a[:, 3:8]*[.077, .0605, .275, .275, .275]
        for i, base in enumerate(o['base_pose_world']):
            base[:2] += agent.geo.rot(base)[:2, :2] @ a[i, :2]*.0308
            headings[i] += a[i, 2]*.143
            base[3], base[6] = np.cos(headings[i]/2), np.sin(headings[i]/2)
    assert phases['slacken']-phases['face_in'] == 96
    assert phases['spread_1'] < 1050 and 'spread_9' in phases
    assert agent.opening.guide.tries == 0
    assert ('turn' in phases) == ('turn_roll' in phases) == flip
    if flip:
        assert phases['turn_roll']-phases['turn'] == 119
        assert phases['present_hem']-phases['turn_roll'] == 81
        np.testing.assert_allclose(rolls['turn_roll'], 0., atol=1e-6)
        np.testing.assert_allclose(rolls['present_hem'], [1.30, -1.10], atol=.001)
    agent.reset()
    assert agent.opening is agent.limbs is None


@pytest.mark.parametrize("flip", [True, False])
@pytest.mark.parametrize("side", [0, 1])
@pytest.mark.parametrize("outcome", ["clear", "blocked", "miss", "lost"])
def test_feedback_paths(monkeypatch, flip, side, outcome):
    front = np.array([1., 0., 0.])
    hands = np.array([[0., -.18, 1.10], [0., .18, 1.10]])
    limbs = np.stack([hands+.025*front, hands-.045*front, hands-.2*front], axis=1)
    goal = hands+.18*front+.06*UP
    ctl = SimpleNamespace(goal=goal[::-1].copy() if flip else goal.copy(),
                          front=front, geo=None, flip=flip, finished=True, label='present_hem')
    name = guide.SIDES[side]
    other = guide.SIDES[1-side]
    def observe(step, obs):
        state = dict(right='outside', left='outside', first=None, confirmed=False, hold_intervals=0)
        if g.mode == 'probe':
            state[name] = 'miss' if outcome == 'miss' else 'partial'
        if g.mode == 'thread':
            state[name] = 'entered'
        if g.mode in ('test_first','second','test_second'):
            state[name] = 'seated'
            state['first'] = name
        if g.mode == 'second':
            state[other] = 'entered'
            if outcome == 'lost':
                state[name] = 'withdrawn'
        if g.mode == 'test_second':
            state[other] = 'seated'
            state['confirmed'] = True
            state['hold_intervals'] = 10
        return state
    g = guide.Guide(hands, limbs, SimpleNamespace(observe=observe))
    def mouth(obs, geo, jaws, front):
        center = jaws.mean(0)+[0., .08*(2*side-1), 0.]
        return dict(center=center, angle=.85, gap=.020, span=.10, support=.8, tilted=.080)
    monkeypatch.setattr(guide, 'slot', mouth)
    monkeypatch.setattr(guide, 'near_panel', lambda *_: False)
    monkeypatch.setattr(guide, 'clear_probe', lambda *_: outcome!='blocked' or g.mode!='align')
    phases = []
    for t in range(1000, 1600):
        g.update(ctl, {'controller_target':np.zeros((2, 9))}, t, ctl.goal)
        if not ctl.finished:
            phases.append(ctl.label)
            if ctl.label == 'test_retention':
                delta = np.linalg.norm(ctl.end-ctl.goal, axis=1)
                assert min(delta) == 0 and max(delta) == pytest.approx(.007)
            ctl.goal, ctl.finished = ctl.end.copy(), True
        if g.mode in ('recover','hold'):
            break
    assert g.lead == side and phases[0] == 'align_first'
    if outcome in ('blocked','miss'):
        assert phases[-1] == 'back_away' and 'first_wrist' not in phases
        assert ('touch_first' in phases) == (outcome == 'miss')
    else:
        assert phases[:6] == ['align_first','under_tip','touch_first','first_wrist','test_retention','second_wrist']
        assert phases.count("test_retention") == (2 if outcome == 'clear' else 1)
        assert g.mode == 'hold'

@pytest.mark.parametrize("block", ["slot", "blue", "jump", "transient", "none"])
def test_continuous_registration(monkeypatch, block):
    """Do not skip the intermediate controller steps or hand off a stale slot."""
    front = np.array([1., 0., 0.])
    hands = np.array([[0., -.19, 1.13], [0., .19, 1.13]])
    limbs = np.stack([hands+.03*front+.02*UP, hands-.03*front-.015*UP, hands-.2*front], axis=1)
    goal = hands[::-1]+.17*front+.064*UP
    ctl = SimpleNamespace(goal=goal.copy(), front=front, geo=None, flip=True,
                          finished=True, label='present_hem', remaining=0)
    tracker = SimpleNamespace(observe=lambda *_: dict(left="outside", right="outside"))
    g = guide.Guide(hands, limbs, tracker)
    obs = dict(controller_target=np.zeros((2, 9)))
    def mouth(obs, geo, jaws, front):
        center = jaws.mean(0)+[0., .09, 0.]
        if stopped and block == "jump":
            center[1] -= .08
        return dict(center=center, angle=1.13, gap=.020, span=.10, support=.8, tilted=.080)
    monkeypatch.setattr(guide, 'slot', mouth)
    monkeypatch.setattr(guide, 'clear_probe', lambda *_: not (stopped and block in ("slot", "transient")))
    monkeypatch.setattr(guide, 'near_panel', lambda *_: stopped and block == "blue")
    paused = False
    first = None
    for t in range(1000, 1210):
        if g.mode == 'under' and first is None:
            first = t
        stopped = first is not None and t-first >= 9 and (block != 'transient' or t-first < 14)
        g.update(ctl, obs, t, ctl.goal)
        if g.mode == "under" and g.suspended:
            if paused:
                assert np.allclose(ctl.goal, frozen)
            frozen = ctl.goal.copy()
            paused = True
            assert ctl.finished and not ctl.remaining
        if g.mode in ("recover", "unwind", "probe", "extract"):
            break
        if not ctl.finished:
            velocity = (ctl.end-ctl.goal)/ctl.remaining
            assert np.max(np.linalg.norm(velocity, axis=1)) <= .004001
            ctl.goal += velocity
            ctl.remaining -= 1
            ctl.finished = not ctl.remaining
        if g.mode == "align":
            assert ((ctl.goal-g.tip) @ front).min() >= .095-1e-6
        if g.mode == "under":
            assert (ctl.goal-g.tip)[:, 2].max() < -.075
    assert first and paused == (block != "none")
    if block in ("none", "transient"):
        assert g.mode == "probe"
        assert ctl.end.mean(0)[2]-g.tip[2] == pytest.approx(.015)
    else:
        assert g.mode in ("recover", "extract")
        assert t-first < 26


def test_near_panel():
    tip = np.array([0., .5, .8])
    obs = {k: np.empty((0, 3)) for k in (1, 2, 3, 4)}
    obs[4] = np.tile(tip+[0., .045, 0.], (12, 1))
    assert not guide.near_panel(obs, FakeGeo, tip)
    obs[1] = np.tile(tip+[0., .02, 0.], (4, 1))
    assert guide.near_panel(obs, FakeGeo, tip)


@pytest.mark.parametrize("flip", [True, False])
@pytest.mark.parametrize("yaw", [-2., .4])
def test_prepare_left_before_locking(flip, yaw):
    front = np.array([np.cos(yaw), np.sin(yaw), 0.])
    right = np.cross(front, UP)
    center = np.array([.23, -.35, 1.13])
    hands = center+np.outer([.19, -.19], right)
    limbs = np.stack([hands+.03*front+.02*UP, hands-.03*front-.015*UP, hands-.2*front], axis=1)
    goal = hands[::-1] if flip else hands
    ctl = SimpleNamespace(goal=goal+.18*front+.055*UP, front=front, flip=flip)
    g = guide.Guide(hands, limbs, None)
    g.reshape(ctl, 1013)
    aim = ctl.end.mean(0)
    assert (aim-limbs[1, 0]) @ right == pytest.approx(.025)
    assert (aim-center) @ front == pytest.approx(.17)
    assert aim[2] == pytest.approx(limbs[1, 0, 2]-.065)
    assert np.max(np.linalg.norm(ctl.end-ctl.goal, axis=1)) <= .004*ctl.remaining
    assert ((ctl.end[1]-ctl.end[0]) @ right > 0) == flip
    for i in range(2, 8):
        ctl.goal = ctl.end.copy()
        g.reshape(ctl, 1000+60*i)
        mid = ctl.end.mean(0)
        if i == 4:
            assert (mid-center) @ right == pytest.approx(0.)
        if i >= 5:
            assert (mid-limbs[0, 0]) @ right == pytest.approx(-.025)
            assert mid[2] == pytest.approx(limbs[0, 0, 2]-.065)
            assert g.roll > abs(g.twist)
        assert np.max(np.linalg.norm(ctl.end-ctl.goal, axis=1)) <= .004*ctl.remaining


@pytest.mark.parametrize("lost", [True, False])
def test_facing_entry_does_not_switch_to_an_unrelated_upward_slot(monkeypatch, lost):
    front = np.array([1., 0., 0.])
    hands = np.array([[0., -.18, 1.13], [0., .18, 1.13]])
    limbs = np.stack([hands+.025*front, hands-.045*front, hands-.2*front], axis=1)
    ctl = SimpleNamespace(goal=hands[::-1]+.18*front+.05*UP, front=front,
                          geo=None, flip=True, finished=True, remaining=0)
    def mouth(obs, geo, jaws, front):
        center = jaws.mean(0)+[0., .08, 0.]
        return dict(center=center, angle=np.pi/6, gap=.075, span=.10, support=1., tilted=.075)
    def facing(*args):
        return None if lost and g.mode == "under" else mouth(*args)
    tracker = SimpleNamespace(observe=lambda *_: dict(left="outside", right="outside"))
    g = guide.Guide(hands, limbs, tracker, SimpleNamespace(slot=facing))
    monkeypatch.setattr(guide, "slot", mouth)
    monkeypatch.setattr(guide, "near_panel", lambda *_: False)
    monkeypatch.setattr(guide, "clear_probe", lambda *_: True)
    trace = []
    for t in range(1000, 1250):
        g.update(ctl, {"controller_target":np.zeros((2, 9))}, t, ctl.goal)
        if g.mode in ("recover", "extract", "probe"):
            break
        if not ctl.finished:
            if not trace or trace[-1] != ctl.label:
                trace.append(ctl.label)
            ctl.goal += (ctl.end-ctl.goal)/ctl.remaining
            ctl.remaining -= 1
            ctl.finished = not ctl.remaining
    assert g.direct and g.lead == 1
    assert trace == ["face_tip", "face_close"]
    if lost:
        assert g.mode == "extract" and ctl.label == "pull_clear"
    else:
        assert g.mode == "probe" and ctl.label == "touch_first"
        predicted = mouth(None, None, ctl.end, front)["center"]
        np.testing.assert_allclose(predicted, g.aim-.024*g.face_axis)


@pytest.mark.parametrize("angle", [-1., 0., 1.6])
def test_wide_opening_placed_below_left_tip(angle):
    front = np.array([np.cos(angle), np.sin(angle), 0.])
    right = np.cross(front, UP)
    axes = np.column_stack((right, front, UP))
    hands = np.array([.1, -.2, 1.15])+np.outer([.19, -.19], right)
    limbs = np.stack((hands+.03*front+.02*UP, hands-.03*front, hands-.2*front), axis=1)
    ctl = SimpleNamespace(goal=hands[::-1]+.18*front+.055*UP, front=front, flip=True)
    g = guide.Guide(hands, limbs, None)
    g.reshape(ctl, 1013)
    ctl.goal = ctl.end.copy()
    g.reshape(ctl, 1080)
    tip = limbs[1, 0]
    np.testing.assert_allclose((ctl.end.mean(0)-tip) @ axes, [.060, .115, -.090])
    np.testing.assert_allclose((ctl.end[1]-ctl.end[0]) @ axes, [.450, .025, .035])
    np.testing.assert_allclose([g.roll+g.twist, -g.roll+g.twist], [1.33, -1.13])
    assert np.max(np.linalg.norm(ctl.end-ctl.goal, axis=1)) <= .004*ctl.remaining
    assert ((ctl.end-tip) @ front).min() >= .095
    assert g.mode == "scan" and g.tries == 0


@pytest.mark.parametrize("case", ["opening", "lost", "jumps", "expired", "empty"])
def test_pending_confirmation_at_shape_boundary(monkeypatch, case):
    front = np.array([1., 0., 0.])
    hands = np.array([[0., -.19, 1.13], [0., .19, 1.13]])
    limbs = np.stack([hands+.03*front+.02*UP, hands-.03*front, hands-.2*front], axis=1)
    ctl = SimpleNamespace(goal=hands[::-1]+.17*front, front=front, geo=None,
                          flip=True, finished=True, label="spread_1", remaining=0)
    tracker = SimpleNamespace(observe=lambda *_: dict(left="outside", right="outside"))
    g = guide.Guide(hands, limbs, tracker)
    g.age, g.stage = 15, 1
    start = 1652 if case == "expired" else 1084

    def mouth(obs, geo, jaws, front):
        if case == "empty" or (case == "lost" and t > start):
            return None
        center = jaws.mean(0)+[0., .10, 0.]
        if case == "jumps" and t == start+4:
            center[1] -= .08
        return dict(center=center, angle=1.13, gap=.020, span=.10, support=.8, tilted=.080)

    monkeypatch.setattr(guide, "slot", mouth)
    monkeypatch.setattr(guide, "clear_probe", lambda *_: True)
    for t in range(start, start+9):
        g.update(ctl, dict(controller_target=np.zeros((2, 9))), t, ctl.goal)
        if not ctl.finished:
            break
    assert t-start == {"opening":8, "lost":4, "jumps":8, "expired":0, "empty":0}[case]
    assert ctl.label == ("align_first" if case == "opening" else "spread_2")
