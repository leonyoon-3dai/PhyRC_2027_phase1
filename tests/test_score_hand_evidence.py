"""Synthetic public RGB-D checks for the operator's hand measurements."""
import json

import numpy as np
import pytest

from participant.score_first import hand_evidence, hands, policy
from test_hands import scene


WARM = [231, 220, 218]
YELLOW = [240, 220, 50]
BLUE = [30, 55, 210]
FRONT = np.array([1., 0., 0.])


def frame():
    poses = np.zeros((2, 7))
    poses[:, 3] = 1.
    return dict(base_pose_world=poses.copy(), grasp_pose_base=poses.copy(),
                rgb=np.zeros((5, 256, 256, 3), np.uint8),
                depth=np.zeros((5, 256, 256, 1), np.float32),
                depth_valid=np.zeros((5, 256, 256, 1), bool))


def setup_hands():
    # Both wrists look down the raised hands' axes. Their image right
    # and image up are the local right and normal, respectively.
    obs = frame()
    obs["base_pose_world"][1, 1] = .38
    jaws = obs["base_pose_world"][:, :3].copy()
    tip = jaws + policy.WRIST[:, 3] + .25*policy.WRIST[:, 2]
    limbs = np.stack((tip, tip-.07*policy.WRIST[:, 2], tip-.26*policy.WRIST[:, 2]), axis=1)
    return obs, jaws, limbs


def patch(obs, cam, color, right, along, normal, size=2):
    depth = .25-.001*along
    u = round(127.5+.001*right*policy.FOCAL/depth)
    v = round(127.5-.001*normal*policy.FOCAL/depth)
    at = (cam, slice(v-size, v+size+1), slice(u-size, u+size+1))
    obs["rgb"][at] = color
    obs["depth"][at] = depth
    obs["depth_valid"][at] = True


def test_camera_and_side_order_and_surface_coordinates():
    obs, jaws, limbs = setup_hands()
    patch(obs, 1, WARM, -24, 7, 2)
    patch(obs, 2, WARM, -15, 62, 12)
    patch(obs, 1, YELLOW, 8, 55, 35)
    patch(obs, 1, YELLOW, -15, -12, -36)
    patch(obs, 1, BLUE, 8, -8, 3)
    patch(obs, 1, BLUE, -12, 75, -10)
    before = {k: v.copy() for k, v in obs.items()}
    data = hand_evidence.observe(obs, jaws, limbs, FRONT)
    right, left = data["right"], data["left"]
    assert right["warm_px"] == [None, [25, 0], [0, 0], None, None]
    assert left["warm_px"] == [None, [0, 0], [0, 25], None, None]
    assert right["wrist_at"] == 70
    for key, target in (("yellow_above", [8, 55, 35]), ("yellow_below", [-15, -12, -36]),
                        ("blue_tip", [8, -8, 3]), ("blue_wrist", [-12, 75, -10])):
        np.testing.assert_allclose(right[key][:3], target, atol=4)
        assert right[key][3] == [1] and left[key] is None
    assert right["yellow_mid"] is None
    assert len(json.dumps(data, allow_nan=False)) < 1400
    for key in obs:
        np.testing.assert_array_equal(obs[key], before[key])


def test_occluded_hand_and_independent_camera_support():
    obs, jaws, limbs = setup_hands()
    # The same blue panel can be observed at the hand reference with
    # no warm hand visible. Isolated blue returns nearer the tip lose.
    obs["base_pose_world"][1] = obs["base_pose_world"][0]
    jaws[1] = jaws[0]
    for cam in (1, 2):
        patch(obs, cam, BLUE, 10, -8, -6)
        patch(obs, cam, BLUE, 0, 0, 0, size=0)
        patch(obs, cam, WARM, -12, 0, 0, size=0)
        patch(obs, cam, YELLOW, -5, 36, 6)
    right = hand_evidence.observe(obs, jaws, limbs, FRONT)["right"]
    assert right["warm_px"][1:3] == [[0, 0], [0, 0]]
    assert right["blue_tip"][3] == right["yellow_mid"][3] == [1, 2]
    assert right["blue_tip"][1] == -8
    assert right["yellow_above"] is right["yellow_below"] is None
    obs["depth_valid"][1] = False
    obs["depth"][2, obs["rgb"][2, :, :, 0] == BLUE[0]] = np.nan
    # A disconnected band cannot be called jaw-supported.
    right = hand_evidence.observe(obs, jaws+1, limbs, FRONT)["right"]
    assert right["blue_tip"] is right["yellow_mid"] is None
    assert right["warm_px"][1] is None


def test_bad_grasp_pose_only_removes_its_wrist_camera():
    obs, jaws, limbs = setup_hands()
    for cam in (1, 2):
        patch(obs, cam, WARM, 0, 5, 0)
    obs["grasp_pose_base"][0, 3:] = 0
    data = hand_evidence.observe(obs, jaws, limbs, FRONT)
    assert data["right"]["warm_px"][1] is None
    assert data["left"]["warm_px"][2] == [25, 0]


def test_fixed_overview_uses_current_pixels_and_reset_registration():
    initial = frame()
    overview, _ = scene()
    for key in ("rgb", "depth", "depth_valid"):
        initial[key][0] = overview["overview_"+key]
    initial["base_pose_world"][:] = overview["base_pose_world"]
    limbs = hands.estimate_limbs(initial)
    front = np.array([0., -1., 0.])
    jaws = np.zeros((2, 3))
    live = {k: v.copy() for k, v in initial.items()}
    live["rgb"][0, :, :128] = 0
    live["depth_valid"][0, :, :80] = False  # one mast is now hidden
    now = hand_evidence.observe(live, jaws, limbs, front, initial=initial)
    assert sum(now["right"]["warm_px"][0]) == 15
    assert now["left"]["warm_px"][0] == [0, 0]
    assert hand_evidence.observe(live, jaws, limbs, front)["right"]["warm_px"][0] is None


@pytest.mark.parametrize("bad", [None, np.zeros((2, 3)), np.full((2, 3, 3), np.nan)])
def test_bad_landmarks_cannot_supply_measurements(bad):
    assert hand_evidence.observe(frame(), np.zeros((2, 3)), bad, FRONT) == {}
