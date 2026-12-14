import importlib.util
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import hem, package, policy, transfer
from test_score_pickup import blank, render_table


def test_neckline_distinguishes_missing_depth_flat_and_v():
    ends = np.zeros((2, 3))
    def classify(points):
        return hem.neckline({}, 0, np.eye(3), ends, lambda *_: (None, None, None),
                            lambda *_: points)
    collar = np.array([[.52, y, 0.] for y in np.linspace(-.08, .08, 23)])
    assert classify(collar[:0]) is None
    assert classify(collar) is False
    collar[:, 0] -= np.maximum(0., .074-abs(collar[:, 1]))
    assert classify(collar) is True
    assert classify(collar[:12]) is None


def test_opening_requires_two_separate_rims():
    jaws = np.array([[0., -.2, 0.], [0., .2, 0.]])
    front = np.array([1., 0., 0.])
    band = np.array([[0., y, .06] for y in np.linspace(-.18, .18, 121)])
    assert hem.aperture(band, jaws, front) is None
    assert hem.aperture(np.vstack([band, band-[0., 0., .45]]), jaws, front) is None
    assert hem.aperture(np.vstack([band, band-[0., 0., .12]]), jaws, front) is not None


@pytest.mark.parametrize('flip', [True, False])
def test_sequential_pickup_and_turn(monkeypatch, flip):
    o = blank()
    render_table(o)
    hands = np.array([[-.07, -.32, 1.13], [.06, .05, 1.14]])
    agent = transfer.Transfer(policy, lambda obs: hands, entry='v9-hem')
    agent.pickup.neckline = lambda *_: flip
    monkeypatch.setattr(policy, 'wrist_corner', lambda obs, i, axes, goal: goal[:2].copy())
    monkeypatch.setattr(policy, 'follows', lambda obs, i: True)
    close = []
    headings = np.zeros(2)
    for t in range(1200):
        target = o['controller_target']
        pose = o['grasp_pose_base']
        lift, arm, yaw, pitch, roll = target[:, :5].T
        pose[:, 0] = .1709+arm+.295358*np.cos(pitch)
        pose[:, 1] = -.08742
        pose[:, 2] = .1782205+lift-.295358*np.sin(pitch)
        o['joint_position'][:, 9] = pitch
        a = agent(o)
        assert a.shape == (2, 9) and a.dtype == np.float32 and np.isfinite(a).all() and abs(a).max() <= 1
        assert not np.any(a[:, 8] < 0)
        for i in np.flatnonzero(a[:, 8]):
            if i not in close:
                close.append(i)
                if i == 0:
                    assert pose[1, 2] > .65
        if agent.opening and agent.opening.finished:
            break
        target[:, :5] += a[:, 3:8]*[.077, .0605, .275, .275, .275]
        for i, base in enumerate(o['base_pose_world']):
            base[:2] += policy.rot(base)[:2, :2] @ a[i, :2]*.0308
            headings[i] += a[i, 2]*.143
            base[3], base[6] = np.cos(headings[i]/2), np.sin(headings[i]/2)
    assert close == [1, 0]
    assert agent.opening.finished
    jaws = transfer.grasp_positions(o, policy)
    assert ((jaws[1]-jaws[0]) @ (hands[1]-hands[0]) < 0) == flip
    assert np.linalg.norm(jaws.mean(0)-hands.mean(0)) > .3
    assert agent.opening.seen == 0
    # In the wearer frame the roll should raise the near lip, including
    # when the shirt starts in the intended orientation and no turn is made.
    np.testing.assert_allclose(target[:, 4], np.array([-.96, .96])*(1 if flip else -1), atol=.005)
    toward_wearer = -agent.opening.front
    axes = np.stack([policy.rot(b)[:, 0] for b in o['base_pose_world']])
    assert (np.cross(axes, toward_wearer)[:, 2] * target[:, 4] > .8).all()
    agent.reset()
    assert agent.opening is None and agent.pickup.neck_up is None


def test_portable_hem_bundle(tmp_path):
    archive = tmp_path/'direct-v9-01.zip'
    package.package(archive, entry='v9-hem')
    with ZipFile(archive) as z:
        assert set(z.namelist()) == {'entry.txt', 'policy.py', 'pickup.py', 'hands.py', 'hem.py', 'wrist.py'}
        z.extractall(tmp_path)
    spec = importlib.util.spec_from_file_location('v9', tmp_path/'policy.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    agent = module.load_policy(None, None, None)
    assert agent.entry == 'v9-hem' and agent.pickup.neckline is agent.hem.neckline
    assert agent(blank()).shape == (2, 9)
    with pytest.raises(FileExistsError):
        package.package(archive, entry='v9-hem')


def test_cross_check_neck_and_opening_on_different_robots():
    band = np.array([[0., y, .06] for y in np.linspace(-.18, .18, 121)])
    collar = np.array([[0., y, -.49] for y in np.linspace(-.08, .08, 21)])
    lips = np.vstack([band, band-[0., 0., .12]])
    full = np.vstack([lips, collar])
    jaws = np.array([[0., -.2, 0.], [0., .2, 0.]])
    front = np.array([1., 0., 0.])

    class Views:
        def colors(self, obs, cam):
            return None, None, None

        def cloud(self, obs, cam, mask):
            return obs.get(cam, full[:0])

    assert hem.evidence({1: full, 3: full}, Views(), jaws, front) == (False, None)
    assert hem.evidence({1: lips, 4: lips}, Views(), jaws, front)[0] is False
    assert hem.evidence({1: full, 4: full}, Views(), jaws, front) == (True, pytest.approx(.12))


def test_turn_clears_synthetic_aisle():
    # Model two opposing rectangular tabletops. Check the *bases*, not
    # just the jaws, including the approach to the turn.
    origin = np.zeros((2, 3))
    for advance in (-.10, 0., .10):
        hands = np.array([[advance, -.19, 1.14], [advance, .19, 1.14]])
        bases = []
        for label, _, jaws, yaw, reach in hem.targets(np.eye(3), origin, hands, True):
            if label not in ('face_in', 'slacken', 'turn'):
                continue
            offset = np.column_stack((reach*np.cos(yaw)+.08742*np.sin(yaw),
                                      reach*np.sin(yaw)-.08742*np.cos(yaw)))
            bases.append(jaws[:, :2]-offset)
        bases = np.array(bases)
        distances = np.maximum([1.12, .60]-abs(bases), 0.)
        assert np.min(np.linalg.norm(distances, axis=2)) > .26
        speed = np.linalg.norm(20*np.diff(bases[1:], axis=0), axis=2)
        assert speed.max() < .55


@pytest.mark.parametrize('flip', [True, False])
def test_inspection_relaxes_span_without_approaching_hands(flip):
    hands = np.array([[-.07, -.32, 1.13], [.06, .05, 1.14]])
    present, inspect = list(hem.targets(np.eye(3), np.zeros((2, 3)), hands, flip))[-2:]
    assert (present[0], inspect[0], inspect[1]) == ('present_hem', 'inspect', 42)
    np.testing.assert_allclose(inspect[2].mean(0), present[2].mean(0))
    np.testing.assert_allclose(inspect[3], present[3])
    assert inspect[4] == present[4] == .48
    for phase, span, dz in ((present, .355, .1), (inspect, .320, .13)):
        delta = phase[2][1] - phase[2][0]
        assert np.linalg.norm(delta[:2]) == pytest.approx(span)
        assert delta[2] == pytest.approx(-dz if flip else dz)
