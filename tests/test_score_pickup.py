import numpy as np
from participant.score_first import policy as p


def blank():
    base = np.array([[0, -1, 0, 1, 0, 0, 0], [0, 1, 0, 1, 0, 0, 0]], np.float32)
    return dict(rgb=np.zeros((5, 256, 256, 3), np.uint8),
                depth=np.zeros((5, 256, 256, 1), np.float32),
                depth_valid=np.zeros((5, 256, 256, 1), bool),
                base_pose_world=base, grasp_pose_base=base.copy(),
                controller_target=np.zeros((2, 9)), joint_position=np.zeros((2, 13)),
                fingertip_origin_distance=np.full((2, 1), .04))


def render_table(o, height=.55):
    # Ray-plane intersection for a synthetic tabletop, panel and a near band.
    v, u = np.indices((256, 256))
    y = (v-127.5)/p.FOCAL
    z = (height-p.HEAD[2, 3]) / (p.HEAD[2, 1]*y+p.HEAD[2, 2])
    x = z * (p.HEAD[0, 1]*y+p.HEAD[0, 2])+p.HEAD[0, 3]
    across = abs(z*(u-127.5)/p.FOCAL)
    o['depth'][3, ..., 0] = z
    o['depth_valid'][3, ..., 0] = (z > 0) & (z < 5)
    rgb = o['rgb'][3]
    rgb[:] = 211
    rgb[(x > 1.26) & (x < 1.84) & (across < .26)] = [20, 35, 200]
    rgb[(x > 1.22) & (x <= 1.26) & (across < .26)] = [245, 221, 60]


def test_rgbd_translation_and_missing_depth():
    o = blank()
    render_table(o)
    goal = p.find_hem(o, 0, np.eye(3))
    np.testing.assert_allclose(goal, [[1.24, -1.27, .55], [1.24, -.73, .55]], atol=.015)
    o["base_pose_world"][0, :2] += [4., -3.]
    np.testing.assert_allclose(p.find_hem(o, 0, np.eye(3)), goal+[4., -3., 0])
    o["depth_valid"][:] = False
    assert p.find_hem(o, 0, np.eye(3)) is None


def test_hem_percentile_between_disconnected_patches(monkeypatch):
    import warnings

    blue, yellow, grey = [np.ones((n, 1), bool) for n in (400, 51, 240)]
    yellow = np.pad(yellow, ((0, 0), (10, 0)))
    monkeypatch.setattr(p, 'colors', lambda *_: (blue, yellow, grey))

    def points(obs, cam, mask, stride=1):
        if mask is yellow:
            # The 1st percentile is interpolated at -0.5 m, with no returns nearby.
            return np.array([[1.20, -1., .55]] + [[1.20, 0., .55]]*50)
        return np.tile([1.5, 0., .55], (int(mask.sum())//stride, 1))

    monkeypatch.setattr(p, 'cloud', points)
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        assert p.find_hem({}, 0, np.eye(3)) is None


def test_approach_and_reset():
    policy = p.load_policy(None, None, None)
    o = blank()
    render_table(o)
    a = policy(o)
    assert a.dtype == np.float32 and a.shape == (2, 9) and np.max(abs(a)) <= 1
    assert policy.phase == 'approach' and not a[:, :2].any()
    policy.reset()
    assert policy.phase == 'scan' and policy.goals is None
    for _ in range(3):
        a = policy(blank())
        assert a[0, 1] < 0 < a[1, 1] and not a[:, 8].any()


def test_recovery_does_not_open_supported_side():
    policy = p.Pickup()
    o = blank()
    render_table(o)
    policy(o)
    policy.enter('recover')
    policy.held[1] = True
    for _ in range(25):
        cmd = policy(o)
        assert not cmd[1].any() and cmd[0, 8] == -1


def test_ideal_actuators_reach_support(monkeypatch):
    """Exercise feedback and joint signs, without simulating cloth contact."""
    o = blank()
    o["base_pose_world"][:, 1] = [-1., 1.]
    render_table(o)
    policy = p.Pickup()
    monkeypatch.setattr(p, 'wrist_corner', lambda obs, i, axes, goal: goal[:2].copy())
    monkeypatch.setattr(p, 'follows', lambda obs, i: True)
    close_at = None
    for t in range(400):
        target = o["controller_target"]
        pose = o["grasp_pose_base"]
        l, arm, yaw, pitch, roll = target[:, :5].T
        pose[:, 0] = .1709+arm+.295358*np.cos(pitch)
        pose[:, 1] = -.08742
        pose[:, 2] = .1782205+l-.295358*np.sin(pitch)
        o["joint_position"][:, 9] = pitch
        a = policy(o)
        assert np.isfinite(a).all() and np.max(abs(a)) <= 1.
        if close_at is None and np.all(a[:, 8] == 1):
            close_at = t
            np.testing.assert_allclose(o["base_pose_world"][:, :3]+pose[:, :3],
                                       policy.goals, atol=.022)
        if policy.phase == 'support':
            assert t-close_at >= 60
            assert np.min(pose[:, 2]) > .65
            break
        target[:, :5] += a[:, 3:8]*[.077, .0605, .275, .275, .275]
        o["base_pose_world"][:, :2] += a[:, :2]*.0308
    assert policy.phase == 'support'
