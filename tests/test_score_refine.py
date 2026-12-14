import importlib.util
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import package, policy, refine, transfer


def route(entry='lead-r1'):
    return transfer.plan(np.array([[.5, -.26, .8], [.5, .26, .8]]), np.eye(3),
                         np.array([[-1., 0., 1.1], [-1., .38, 1.11]]), entry)


def test_separate_effects():
    base, centered, retry = route(), route('center-r1'), route('retry-r1')
    for i, (old, new, variant) in enumerate(zip(base, centered, retry)):
        assert old[0] == new[0] == variant[0]
        np.testing.assert_allclose(old[1], variant[1])
        assert old[3:] == new[3:] == variant[3:]
        shift = [0.]*6 + [.07, .105, .16]
        np.testing.assert_allclose(old[1]+[0., shift[i], 0.], new[1], atol=1e-9)
        np.testing.assert_allclose(new[1][1]-new[1][0], old[1][1]-old[1][0], atol=1e-9)


@pytest.mark.parametrize('entry', [*refine.MODES.values(), *refine.CONTINUATION.values()])
def test_standalone_local_controller(entry, tmp_path):
    archive = tmp_path/'diagnostic.zip'
    package.package(archive, entry=entry)
    with ZipFile(archive) as f:
        f.extractall(tmp_path)
        assert set(f.namelist()) == {'policy.py', 'hands.py', 'pickup.py', 'entry.txt'}
    spec = importlib.util.spec_from_file_location('diagnostic', tmp_path/'policy.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    p = mod.load_policy(None, None, None)
    p.reset()
    assert p.entry == entry and p.vla is None and not p.window


def test_stall_and_recovery(monkeypatch):
    p = transfer.Transfer(policy, lambda obs: None, entry='retry-r1')
    p.route = route('retry-r1')
    p.index = len(p.route)-1
    lower, side = p.route[-2:]
    bases = np.tile([0., 0., 0., 1., 0., 0., 0.], (2, 1))
    grip = bases.copy()
    grip[:, :3] = side[1]
    obs = dict(grasp_pose_base=grip, base_pose_world=bases,
               joint_position=np.zeros((2, 13)), controller_target=np.zeros((2, 5)),
               fingertip_origin_distance=np.zeros((2, 1)))
    monkeypatch.setattr(policy, 'follows', lambda obs, i: True)
    for _ in range(44):
        p(obs)
    assert not p.window  # Stationary but already at the correct position.
    grip[1, 0] += .08
    for _ in range(50):
        grip[1, 0] += .0002
        p(obs)
    assert p.route[-1][0] == 'side'  # Still progressing.
    monkeypatch.setattr(policy, 'follows', lambda obs, i: False)
    for _ in range(50):
        a = p(obs)
    assert p.paused and not a.any() and not p.window
    monkeypatch.setattr(policy, 'follows', lambda obs, i: True)
    while p.paused:
        p(obs)
    assert len(p.window) == 1
    for _ in range(39):
        p(obs)
    assert p.route[-1][0] == 'side'
    a = p(obs)
    assert a.shape == (2, 9) and a.dtype == np.float32
    assert np.all(np.isfinite(a)) and np.max(abs(a)) <= 1 and not a[:, 8].any()
    assert [r[0] for r in p.route[-2:]] == ['backoff', 'reenter']
    np.testing.assert_allclose(p.route[-2][1], lower[1])
    np.testing.assert_allclose(p.route[-1][1], (lower[1]+side[1])/2)
    # Reach both new targets, with yaw and pitch aligned. No repeated attempts.
    for step in p.route[-2:]:
        _, goal, _, splay, pitch, _ = step
        yaw = np.array([splay, -splay])
        bases[:, 3] = np.cos(yaw/2)
        bases[:, 6] = np.sin(yaw/2)
        grip[:, :3] = [g @ policy.rot(b) for g,b in zip(goal,bases)]
        obs['joint_position'][:, 9] = pitch
        for _ in range(7):
            p(obs)
    assert p.index == len(p.route) and not p(obs).any()
    p.reset()
    assert p.route is None and not p.window and not p.paused


def test_no_late_repeats_or_training():
    def result(score=5):
        return dict(pickup=True, lift_s=42, max_tilt_deg=3, sleeve=score>5,
                    points=score, phases=['guide','lead','side'])
    previous = {(s,v):result() for s in (42, 18207, 26385) for v in (3,4,5)}
    for win, expected in [(None, [(18207, 6), (18207, 7)]),
                          (6, [(18207, 6), (42, 6), (26385, 6)]),
                          (7, [(18207, 6), (18207, 7), (42, 7), (26385, 7)])]:
        fresh = {}
        while (job := refine.choose(previous, fresh)) is not None:
            assert job not in fresh
            fresh[job] = result(10 if win == job[1] else 5)
        assert list(fresh) == expected
    previous[26385, 5] = result(10)
    assert refine.choose(previous, {}) is None
    previous[26385, 5] = result()
    previous[18207, 4]['phases'] = ['guide']
    assert refine.choose(previous, {}) is None


def test_dont_overwrite_measurements(tmp_path):
    output = tmp_path/'row.json'
    refine.preserve(output, {'a':1})
    refine.preserve(output, {'a':1})
    with pytest.raises(ValueError):
        refine.preserve(output, {'a':2})


def test_development_runner_with_mock_simulator(tmp_path, monkeypatch):
    previous, dest, candidates, lock = (tmp_path/p for p in ('prev', 'new', 'dev', 'sim.lock'))
    previous.mkdir()
    candidates.mkdir()
    for version, entry in refine.MODES.items():
        folder = candidates/f'direct-v{version}'
        archive = folder.with_suffix('.zip')
        package.package(archive, entry=entry)
        with ZipFile(archive) as z:
            z.extractall(folder)
    fixed = dict(pickup=True, sleeve=False, points=5, lift_s=44, max_tilt_deg=3,
                 phases=['guide', 'lead', 'side'], result_sha256='stub')
    calls = []
    monkeypatch.setattr(refine, 'prior_rows', lambda path, **kw: {(18207, 4): fixed})
    def simulate(folder, candidate, seed):
        calls.append((candidate.name, seed))
        (folder/f'{candidate.name}-s{seed}.log').touch()
        return folder
    monkeypatch.setattr(refine.series, 'run_one', simulate)
    monkeypatch.setattr(refine.series, 'measure', lambda *args: fixed)
    monkeypatch.setattr(refine.series, 'verify_review', lambda *args: False)
    (previous/'STOP').touch()
    refine.compare(previous, dest, candidates, lock)
    assert not calls
    (previous/'STOP').unlink()
    refine.compare(previous, dest, candidates, lock)
    assert calls == [('direct-v6', 18207), ('direct-v7', 18207)]
    (dest/'direct-v6-s18207.log').unlink()
    with pytest.raises(ValueError, match='Missing launch history'):
        refine.compare(previous, dest, candidates, lock)
    assert len(calls) == 2


def test_v8_preserves_v6_lead_and_moves_one_edge_at_a_time():
    old = route('center-r1')
    full = route('follow-r0')
    assert len(old) == 9 and len(full) == 13
    for baseline, new in zip(old, full):
        assert baseline[0] == new[0] and baseline[3:] == new[3:]
        np.testing.assert_array_equal(baseline[1], new[1])
        np.testing.assert_array_equal(baseline[2], new[2])
    extended = full[len(old):]
    assert [step[0] for step in extended] == ['right_pull', 'right_draw', 'left_align', 'forearms']
    last = old[-1][1]
    width = np.linalg.norm(last[1]-last[0])
    for i, (_, target, _, _, _, speed) in enumerate(extended):
        np.testing.assert_allclose(np.linalg.norm(target[1]-target[0]), width)
        if i < 3:
            stationary = int(i < 2)
            assert np.linalg.norm(target[stationary] - last[stationary]) < .01
        assert speed <= .045
        last = target
    np.testing.assert_allclose(extended[-1][1]-extended[-2][1], [[-.05, 0., -.03]]*2)


def test_v8_gate_needs_both_sides_and_resets(monkeypatch):
    p = transfer.Transfer(policy, lambda _: None, entry='follow-r0')
    p.route = route('follow-r0')
    p.index = len(p.route)-1
    p.hands = np.zeros((2, 3))
    monkeypatch.setattr(policy, 'follows', lambda obs, i: True)
    visible = [True, False]
    monkeypatch.setattr(transfer, 'visible_exit', lambda obs, geo, hand, front, i: visible[i])
    bases = np.tile([0., 0., 0., 1., 0., 0., 0.], (2, 1))
    obs = dict(grasp_pose_base=bases.copy(), base_pose_world=bases,
               joint_position=np.zeros((2, 13)), controller_target=np.zeros((2, 5)))
    for _ in range(12):
        assert not p(obs).any()
    visible[1] = True
    for _ in range(8):
        assert not p(obs).any()
    assert p.exit_views == 2 and p.age == 0
    visible[0] = False
    for _ in range(4):
        assert not p(obs).any()
    assert p.exit_views == 0
    visible[0] = True
    for _ in range(11):
        assert not p(obs).any()
    a = p(obs)
    assert p.age == 1 and np.any(a) and np.max(abs(a)) <= 1
    assert not a[:, 8].any()
    p.reset()
    assert p.exit_views == 0 and p.route is None


def test_v8_visible_hand_or_yellow_hem_alone_insufficient():
    # Synthetic public observations only. Place a small warm hand patch at
    # the centre of a calibrated wrist camera, then add wrist and cloth cues.
    rgb = np.full((5, 256, 256, 3), 150, dtype=np.uint8)
    depth = np.ones((5, 256, 256, 1), dtype=np.float32)
    frames = np.tile([0., 0., 0., 1., 0., 0., 0.], (2, 1))
    obs = dict(rgb=rgb, depth=depth, depth_valid=depth>0,
               grasp_pose_base=frames, base_pose_world=frames)
    mask = np.zeros((256, 256), bool)
    mask[126:130,126:130] = True
    hand = policy.cloud(obs, 1, mask).mean(0)
    front = np.array([0., 1., 0.])
    def check():
        return transfer.visible_exit(obs, policy, hand, front, 0)
    rgb[1][mask] = [220, 208, 205]
    assert not check()
    rgb[1,134:138,136:141] = [45, 45, 45]
    rgb[1,143:149,149:155] = [10, 10, 240]
    assert check()
    depth[1,126:130,126:130] = np.nan
    assert not check()
    depth[1,126:130,126:130] = 1.
    rgb[1,140:143,143:148] = [240, 240, 20]
    assert not check()


def test_v8_repeat_only_after_fresh_gain():
    def row(points, phase):
        return dict(sleeve=points>5, points=points, lift_s=41, pickup=True,
                    max_tilt_deg=2, phases=[phase])
    before = {(18207, v):row(5, 'side') for v in (6, 7)}
    fresh = {}
    def job():
        return refine.choose(before, fresh, refine.CONTINUATION)
    assert job() == (18207, 8)
    fresh[18207, 8] = row(5, 'right_pull')
    assert job() is None
    fresh[18207, 8] = row(10, 'right_pull')
    assert job() == (42, 8)
    fresh[42, 8] = row(5, 'lead')
    assert job() == (26385, 8)
    fresh[26385, 8] = row(5, 'right_pull')
    assert job() is None
