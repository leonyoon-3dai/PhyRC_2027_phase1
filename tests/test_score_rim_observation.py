"""Synthetic public camera measurements of yellow ribbons at a 30° incline."""
import json

import numpy as np
import pytest

from participant.score_first import guide, policy, rim_observation


def scene(bands=((-.115, .115, .100),), yaw=-1.3):
    front = np.array([np.cos(yaw), np.sin(yaw), 0.])
    axes = np.stack([np.cross(front, guide.UP), front, guide.UP])
    origin = np.array([.31, .20, 1.11])
    jaws = origin+np.outer([-.17, .17], axes[0])
    limbs = origin+np.array([[[.16, 0, .03], [.16, -.06, -.01], [.16, -.25, -.1]],
                             [[-.16, 0, .03], [-.16, -.06, -.01], [-.16, -.25, -.1]]]) @ axes
    poses = np.tile([0., 0., 0., np.cos(yaw/2), 0., 0., np.sin(yaw/2)], (2, 1))
    obs = dict(rgb=np.zeros((5, 256, 256, 3), np.uint8),
               depth=np.full((5, 256, 256, 1), 2., np.float32),
               depth_valid=np.zeros((5, 256, 256, 1), bool),
               base_pose_world=poses, grasp_pose_base=poses.copy())
    # Cast both calibrated head views onto two parallel ribbons and small
    # yellow anchors at the jaws. Unobserved pixels have invalid depth.
    v, u = (np.indices((256, 256))-127.5)/policy.FOCAL
    rays = np.stack([u, v, np.ones_like(u)], axis=-1)
    across = np.array([-.5, np.sqrt(.75)])
    surfaces = [(lo, hi, s*gap) for lo, hi, gap in bands for s in (-.5, .5)]
    surfaces += [(-.182, -.158, 0.), (.158, .182, 0.)]
    for i, pose in enumerate(poses):
        camera = np.array([.07*(2*i-1), -.42, .28])
        pose[:3] = origin+camera @ axes-policy.rot(pose) @ policy.HEAD[:, 3]
        directions = rays @ policy.HEAD[:, :3].T @ policy.rot(pose).T @ axes.T
        for lo, hi, height in surfaces:
            depth = (height-camera[1:] @ across)/(directions[..., 1:] @ across)
            points = camera+directions*depth[..., None]
            along = points[..., 1:] @ [np.sqrt(.75), .5]
            keep = (points[..., 0] >= lo) & (points[..., 0] < hi) & (abs(along) < .020)
            obs["depth"][i+3, keep, 0] = depth[keep]
            obs["depth_valid"][i+3, keep, 0] = True
            obs["rgb"][i+3, keep] = [255, 230, 0]
    # Independent wrist view sees a distant background behind the probe.
    obs["depth_valid"][1] = True
    obs["grasp_pose_base"][0, 3:] = [1, 0, 0, 0]
    obs["grasp_pose_base"][0, :3] = (policy.rot(poses[0]).T @ (origin-poses[0, :3])
                                     -policy.WRIST[:, 3]-.5*policy.WRIST[:, 2])
    return obs, jaws, limbs, front


@pytest.mark.parametrize("yaw", [-1.3, 2.1])
def test_rotated_lips_and_offsets_are_wearer_relative(yaw):
    obs, jaws, limbs, front = scene(yaw=yaw)
    result = rim_observation.observe(obs, jaws[::-1], limbs, front)
    encoded = json.dumps(result, allow_nan=False, separators=(",", ":"))
    assert len(encoded) < 1300 and json.loads(encoded) == result
    rows = result["windows"]
    assert [w["nearest_tip"] for w in rows] == ["left", "left", "right", "right"]
    assert [w["center_minus_tip_W"][0] for w in rows] == [90, 110, -110, -90]
    for row in rows:
        assert row["depth_probe_clear"] and row["geometry_ok"]
        assert row["two_robot_fraction"] == 1 and row["incline_deg"] == 30
        assert row["signed_gap_30deg"] == row["inclined_gap"] == 100
        np.testing.assert_allclose(row["center_minus_tip_W"][1:], [0, -30], atol=1)
        np.testing.assert_allclose(row["center_minus_wrist_W"][1:], [60, 10], atol=1)
        np.testing.assert_allclose(np.array(row["lips_minus_tip_W"])[:, 1:],
                                   [[-25, 13.3], [25, -73.3]], atol=2)


def test_wider_default_can_hide_clear_neighbor_and_blocked_depth_is_independent():
    obs, jaws, limbs, front = scene([(-.05, -.03, .060), (-.03, .05, .070)])
    best = guide.slot(obs, policy, jaws, front, short=True)
    assert best["span"] == .100 and not guide.viable(best)
    rows = rim_observation.observe(obs, jaws, limbs, front)["windows"]
    assert [(w["inclined_gap"], w["geometry_ok"]) for w in rows if w["span"] == 80] == [
        (60, False), (70, True)]
    assert all(w["depth_probe_clear"] for w in rows)
    obs["depth_valid"][1] = False
    blocked = rim_observation.observe(obs, jaws, limbs, front)["windows"]
    assert blocked == [dict(w, depth_probe_clear=False) for w in rows]


def test_single_robot_and_disconnected_fragments_do_not_form_an_opening():
    obs, jaws, limbs, front = scene([(-.090, -.050, .1), (.010, .030, .1)])
    obs["depth_valid"][4] = False
    rows = rim_observation.observe(obs, jaws, limbs, front)["windows"]
    assert [row["span"] for row in rows] == [40, 20]
    assert all(row["two_robot_fraction"] == 0 and not row["geometry_ok"] for row in rows)
    assert rim_observation.observe(obs, jaws, None, front) == {"windows": []}
    assert rim_observation.observe(obs, jaws*.25, limbs, front) == {"windows": []}
    obs["depth"][3] = np.nan
    assert rim_observation.observe(obs, jaws, limbs, front) == {"windows": []}
