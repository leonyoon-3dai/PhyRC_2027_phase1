"""Public-data-only synthetic geometry for the reset-time hand estimate."""
import numpy as np
import pytest

from participant.score_first.hands import estimate_hands


def scene():
    # Two rectangular mast fronts and two warm targets above sloped arms.
    v, u = np.indices((256, 256))
    fx = 128 * np.sqrt(3)
    c, s = np.array([2.35, 1.25]) / np.hypot(2.35, 1.25)
    axial = np.zeros_like(v, float)
    rgb = np.zeros((256, 256, 3), np.uint8)
    front = 2.86 / (c - s * (v - 127.5) / fx)
    x = (127.5-u) * front / fx
    z = 2.25 - s*front - c*(v-127.5)*front/fx
    mast = (abs(abs(x) - .95) < .0204) & (z > .67) & (z < 1.48)
    axial[mast] = front[mast]
    targets = []
    for col in (109, 146):
        arm = (abs(u-col) <= 2) & (v >= 98) & (v <= 115)
        axial[arm] = 3.17 - (v[arm]-98)*.013
        rgb[arm & (v <= 100)] = [231, 222, 224]
        targets.append([(127.5-col)*3.157/fx, -3.157*(c+s*28.5/fx),
                        2.25-3.157*(s-c*28.5/fx)])
    # A -90 degree yaw places the local -X mast face toward the camera.
    bases = np.array([[x + .0994, -2.86-.0381-.093, 0, np.sqrt(.5), 0, 0, -np.sqrt(.5)]
                      for x in (-.95, .95)])
    return dict(overview_depth=axial[..., None], overview_depth_valid=axial[..., None] > 0,
                overview_rgb=rgb, base_pose_world=bases), np.array(targets[::-1])


@pytest.mark.parametrize("packed", [True, False])
def test_visible_pair_and_world_frame(packed):
    obs, expected = scene()
    if packed:
        obs = {k.removeprefix("overview_"): np.stack([v]*5) if k.startswith("overview_") else v
               for k, v in obs.items()}
    else:
        obs["base_pose_world"] = obs["base_pose_world"].ravel()
    found = estimate_hands(obs)
    assert found is not None and found.shape == (2, 3)
    np.testing.assert_allclose(found, expected, atol=.009)
    # Keep the camera image unchanged and re-express the bases in a new world frame.
    bases = obs["base_pose_world"].reshape(2, 7)
    a = .41
    turn = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    shift = [.4, -.9, 0]
    bases[:, :3] = bases[:, :3] @ turn.T + shift
    bases[:, 3] = np.cos((a-np.pi/2)/2)
    bases[:, 6] = np.sin((a-np.pi/2)/2)
    np.testing.assert_allclose(estimate_hands(obs), found @ turn.T + shift, atol=.001)


def test_unavailable_on_missing_or_ambiguous_evidence():
    assert estimate_hands({}) is None
    obs, _ = scene()
    obs["overview_depth_valid"][:, :70] = False  # one mast lost
    assert estimate_hands(obs) is None
    obs, _ = scene()
    obs["overview_rgb"][:, :128] = 0  # one hand lost
    assert estimate_hands(obs) is None
    obs, _ = scene()
    obs["overview_depth"][:] = np.nan
    assert estimate_hands(obs) is None
    obs, _ = scene()
    obs["base_pose_world"][0, 0] += .2  # inconsistent mast spacing
    assert estimate_hands(obs) is None


def test_tip_wrist_elbow_follow_measured_forearm():
    from participant.score_first.hands import estimate_limbs
    obs, _ = scene()
    limbs = estimate_limbs(obs)
    assert limbs.shape == (2, 3, 3)
    assert np.all(np.diff(limbs[:, :, 1], axis=1) > 0)
    assert np.all(np.diff(limbs[:, :, 2], axis=1) < 0)
    obs["overview_depth_valid"][:] = False
    assert estimate_limbs(obs) is None
