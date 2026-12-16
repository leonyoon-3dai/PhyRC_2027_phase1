"""Synthetic depth supports, using the same public camera slots as the live observer."""
import json

import numpy as np
import pytest

from participant.score_first import center_layer as layer


@pytest.fixture
def sample(monkeypatch):
    arms = [(np.array([x, -.07, 1.]), np.eye(3), .32, .07) for x in (.19, -.19)]
    obs = dict(rgb=np.zeros((5, 256, 256, 3), np.uint8),
               depth=np.full((5, 256, 256, 1), .50, np.float32),
               depth_valid=np.ones((5, 256, 256, 1), bool),
               base_pose_world=np.array([[.010, 0., 1., 1., 0., 0., 0.],
                                         [-.2, 0., 1., 1., 0., 0., 0.]]),
               grasp_pose_base=np.array([[0., 0., .025, 1., 0., 0., 0.]]*2))
    # Keep real color masks and depth validity. Supply calibrated world
    # returns directly so each camera can show a different fold or hand.
    clouds = {}
    eyes = {1: [.31, 0., 1.5], 2: [-.31, 0., 1.5], 3: [.3, .01, 1.5], 4: [0., .26, 1.4]}

    def add(cam, pos, warm=False):
        row = clouds.setdefault(cam, [])
        for x in [-.004, -.002, .002, .004]:
            obs["rgb"][cam, 0, len(row)] = [211, 198, 195] if warm else [30, 80, 200]
            row.append(np.asarray(pos)+[x, 0., 0.])

    def cloud(obs, cam, mask):
        assert cam in (1, 2, 3, 4)
        return np.array(clouds.get(cam, [])).reshape(-1, 3)[np.flatnonzero(mask)]

    monkeypatch.setattr(layer.policy, "cloud", cloud)
    monkeypatch.setattr(layer.sleeve_views, "_lens", lambda k, b, g: (np.eye(3), np.array(eyes[k])))
    monkeypatch.setattr(layer.sleeve_views, "_aim", lambda wrist, basis, lens, depth, valid, lo, hi:
                        (dict(dz_mm=-100 if depth[0, 1] < .45 else 0), True, depth[0, 1] >= .45))
    return obs, arms, add


def test_two_layers_and_distinct_jaw_offsets(sample):
    obs, arms, add = sample
    for k in (1, 2):
        add(k, [0., .005, 1.020])
        add(k, [0., .005, .870])
    hit = layer.measure(obs, arms, 0)
    assert hit["upper_mm"] == 20 and hit["lower_mm"] == -130
    assert hit["upper_views"] == hit["lower_views"] == [1, 2]
    assert hit["near_views"] == [[1, 2], []]
    assert hit["jaw_delta_mm"] == [[-10., 5., -5.], [200., 5., -5.]]
    assert not hit["ambiguous"] and hit["pair_angle_deg"] > 30
    assert hit["wrist_clear_views"] and not hit["wrist_skin_confirmed"]
    json.dumps(hit, allow_nan=False)


@pytest.mark.parametrize("problem", ["one", "angle", "depth", "fold", "bad_calibration", "different",
                                      "lower_only", "too_far_side"])
def test_no_lift_target_from_unreliable_depth(sample, problem):
    obs, arms, add = sample
    z = .84 if problem == "lower_only" else 1.02
    x = .05 if problem == "too_far_side" else 0.
    add(1, [x, 0., z])
    if problem != "one":
        add(3 if problem == "angle" else 2, [x, 0., z+(.020 if problem == "different" else 0)])
    if problem == "depth":
        obs["depth_valid"][2] = False
    if problem == "bad_calibration":
        obs["base_pose_world"][1, 3] = np.nan
    if problem == "fold":
        add(4, [0., 0., 1.11])
    hit = layer.measure(obs, arms, 1)
    assert hit["ambiguous"] and hit["upper_mm"] is hit["lower_mm"] is None
    assert not hit["upper_views"] and hit["near_views"] == [[], []]
    assert hit["jaw_delta_mm"] == [None, None]


def test_skin_requires_matching_3d_positions_and_clear_wrist_depth(sample):
    obs, arms, add = sample
    for k in (1, 2):
        add(k, [.19, -.068, 1.], True)
        add(k, [.19, .003, 1.], True)
    visible = layer.measure(obs, arms, 0)
    assert visible["wrist_skin_confirmed"] and visible["tip_skin_confirmed"]
    assert visible["upper_mm"] is None
    assert not layer.measure(obs, arms, 1)["wrist_skin_confirmed"]
    obs["depth"][2] = .39
    hidden = layer.measure(obs, arms, 0)
    assert hidden["tip_skin_confirmed"] and not hidden["wrist_skin_confirmed"]
    assert hidden["wrist_occluded_views"] == [2]
    assert hidden["wrist_skin_views"] == [1, 2]
    assert layer.measure(obs, None, 1)["ambiguous"]
    with pytest.raises(ValueError):
        layer.measure(obs, arms, 2)


def test_disconnected_visible_strips_do_not_make_a_false_midpoint(sample):
    obs, arms, add = sample
    for k in (1, 2):
        add(k, [-.019, 0., 1.035])
        add(k, [.019, 0., 1.035])
    hit = layer.measure(obs, arms, 1)
    assert hit["upper_mm"] is None and not hit["upper_views"]
