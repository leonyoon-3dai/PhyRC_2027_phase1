"""Offline synthetic observations for the 30 degree hem approach."""
import numpy as np
import pytest

from participant.score_first import facing
from participant.score_first import policy as geo


class Cloud:
    @staticmethod
    def colors(obs, cam):
        assert cam in (1, 2, 3, 4)
        return 0, 1, None

    @staticmethod
    def cloud(obs, cam, mask):
        return obs[cam][mask]


def example(delta=(-.050, .08660254), signs=(1, 1), yaw=.7, width=.12,
            robots=(1, 4), body=(True, True), anchors=True, drift=0., hole=False,
            detector=facing.slot):
    front = np.array([np.cos(yaw), np.sin(yaw), 0.])
    axes = np.stack([np.cross(front, facing.UP), front, facing.UP])
    origin = np.array([.4, -.22, .86])
    jaws = origin + np.outer([-.17, .17], axes[0])
    dy, dz = delta
    inward = np.array([dz, -dy])/np.hypot(dy, dz)
    x = np.arange(-.149, .150, .002)
    x = x[abs(x) < width/2]
    if hole:
        x = x[abs(x) > .010]
    blue, yellow = [], []
    for i, s in enumerate((-.5, .5)):
        for depth in np.arange(0., .061, .004):
            yz = s*np.array(delta)+depth*signs[i]*inward + drift*np.outer(x, facing.ACROSS)
            points = origin+np.column_stack([x, yz]) @ axes
            if depth < .040:
                yellow.extend(points)
            elif body[i]:
                blue.extend(points)
    if anchors:
        for jaw in jaws:
            yellow.extend(jaw+np.outer(np.arange(-.010, .011, .002), axes[0]))
    empty = np.empty((0, 3))
    obs = {c: (np.array(blue).reshape(-1, 3), np.array(yellow)) if c in robots
           else (empty, empty) for c in (1, 2, 3, 4)}
    return detector(obs, Cloud, jaws, front), (origin, axes)


@pytest.mark.parametrize("yaw", [-2.5, 0., .75, 2.9])
@pytest.mark.parametrize("dy,dz", [(-.05, .08660254), (0., .120), (.025, .150)])
def test_signed_clearance_and_free_edge_center(yaw, dy, dz):
    s, (origin, axes) = example(delta=(dy, dz), yaw=yaw)
    inward = np.array([dz, -dy])/np.hypot(dy, dz)
    gap = np.array([dy, dz]) @ facing.ACROSS - .036*abs(inward @ facing.ACROSS)
    assert s['gap'] == pytest.approx(gap)
    assert s['tilted'] == s['gap']
    assert s['angle'] == pytest.approx(np.pi/6)
    assert s['span'] >= .080 and s['cross'] and s['support'] == 1
    yz = ((s['center']-origin) @ axes.T)[1:]
    assert yz @ facing.ACROSS == pytest.approx(.018*inward @ facing.ACROSS)
    assert abs(yz @ facing.RAY) < .006


@pytest.mark.parametrize("kwargs", [
    dict(signs=(-1, -1)), dict(signs=(1, -1)), dict(signs=(-1, 1)),
    dict(body=(False, False)), dict(body=(False, True)), dict(anchors=False),
    dict(robots=(1, 3)), dict(robots=(2, 4)), dict(robots=()),
    dict(width=.076), dict(hole=True), dict(drift=1.2),
    dict(delta=(.14, .010)), dict(delta=(.130, .070)),
])
def test_rejects_reverse_unsupported_and_overlapping_bands(kwargs):
    assert example(**kwargs)[0] is None


def test_diagnostic_distinguishes_wrong_side_from_signed_overlap():
    def central(**kwargs):
        slices, _ = example(detector=facing.sections, **kwargs)
        return next(s for s in slices if s is not None and s.left < 0 < s.right)

    good = central()
    bad = central(signs=(-1, -1))
    assert good.high-good.low == pytest.approx(bad.high-bad.low)
    assert good.normal @ facing.RAY < -.99
    assert bad.normal @ facing.RAY > .99
    # A tall, steeply slanted far lip can still overlap the lower lip.
    overlap = central(delta=(.130, .070))
    assert overlap.edges[1, 1] > overlap.edges[0, 1]
    assert overlap.high-overlap.low < 0


def test_rotated_calibrated_rgbd():
    # Trace parallel strips with the calibrated R0/R1 head rays. Unused
    # cameras have no valid depth. The first three entries are RGB.
    yaw = -1.3
    front = np.array([np.cos(yaw), np.sin(yaw), 0.])
    axes = np.stack([np.cross(front, facing.UP), front, facing.UP])
    origin = np.array([.31, .20, 1.11])
    jaws = origin+np.outer([-.17, .17], axes[0])
    poses = np.tile([0., 0., 0., np.cos(yaw/2), 0., 0., np.sin(yaw/2)], (2, 1))
    obs = dict(rgb=np.zeros((5, 256, 256, 3), np.uint8),
               depth=np.zeros((5, 256, 256, 1), np.float32),
               depth_valid=np.zeros((5, 256, 256, 1), bool),
               base_pose_world=poses, grasp_pose_base=poses.copy())
    v, u = (np.indices((256, 256))-127.5)/geo.FOCAL
    rays = np.stack([u, v, np.ones_like(u)], axis=-1)
    for i, pose in enumerate(poses):
        camera = np.array([.07*(2*i-1), -.42, .28])
        pose[:3] = origin + camera @ axes - geo.rot(pose) @ geo.HEAD[:, 3]
        directions = rays @ geo.HEAD[:, :3].T @ geo.rot(pose).T @ axes.T
        for height in (-.05, .05, 0.):
            z = (height-camera[1:] @ facing.ACROSS)/(directions[..., 1:] @ facing.ACROSS)
            samples = camera+directions*z[..., None]
            along = samples[..., 1:] @ facing.RAY
            x = abs(samples[..., 0])
            keep = (x < .115) if height else (abs(x-.17) < .012)
            keep &= (along >= 0.) & (along < .08)
            obs['depth'][i+3, keep, 0] = z[keep]
            obs['depth_valid'][i+3, keep, 0] = True
            obs['rgb'][i+3, keep] = np.where(along[keep, None] < .04,
                                              [255, 230, 0], [20, 25, 240])
    s = facing.slot(obs, geo, jaws[::-1], front)
    assert s['gap'] == pytest.approx(.1, abs=.001)
    assert np.linalg.norm(((s['center']-origin) @ axes.T)[1:]) < .010
    obs['depth_valid'][4] = False
    assert facing.slot(obs, geo, jaws, front) is None
