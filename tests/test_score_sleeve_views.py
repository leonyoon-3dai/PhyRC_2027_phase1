"""CPU checks with synthetic calibrated RGB-D returns."""
import json

import numpy as np
import pytest

from participant.score_first import policy, sleeve_views as sv


@pytest.fixture
def view(monkeypatch):
    # Four blue pixels along each axis at 750 mm on both head cameras.
    # Robot 1's jaw is 200 mm farther toward the elbow.
    center = policy.HEAD[:, 3]+.75*policy.HEAD[:, 2]
    bases = np.array([[0., -.005, 0., 1., 0., 0., 0.], [0., .005, 0., 1., 0., 0., 0.]])
    grasps = bases.copy()
    grasps[:, :3] = center-bases[:, :3]
    grasps[1, 1] += .2
    obs = dict(rgb=np.zeros((5, 256, 256, 3), np.uint8),
               depth=np.zeros((5, 256, 256, 1), np.float32),
               depth_valid=np.zeros((5, 256, 256, 1), bool),
               base_pose_world=bases, grasp_pose_base=grasps)
    obs["rgb"][3:, 126:130, 126:130] = [15, 22, 185]
    obs["depth"][3:, 118:138, 118:138] = .75
    obs["depth_valid"][3:, 118:138, 118:138] = True
    arm = np.array([center-[0, .07, 0], center, center+[0, .28, 0]])
    monkeypatch.setattr(sv.hands, "estimate_limbs", lambda reference: np.stack([arm+[.30, 0, 0], arm]))
    return obs


def test_left_and_right_wrist_and_jaw_evidence(view):
    row = sv.measure(view, {}, "left")
    assert row["jaw_mm"] == [0., 200.] and row["offset_mm"][1] == [0., 200., 0.]
    assert row["base_mm"] == 10 and row["gap_mm"] == 200
    assert row["clear"] == row["blue_views"] == row["blue_pair"] == [3, 4]
    assert row["grip_views"] == row["pinch_views"] == [[3, 4], []]
    assert row["near_blue_mm"][0] < 10 and row["near_blue_mm"][1] > 180
    assert np.linalg.norm(row["blue_mm"]) < 10
    assert sv.measure(view, {}, "right")["jaw_mm"][0] == 300
    json.dumps(row, allow_nan=False)


def test_depth_is_current_and_not_just_projection(view):
    view["depth"][3] = .55
    view["depth_valid"][4] = False
    row = sv.measure(view, {}, "left")
    assert {3, 4}.issubset(row["framed"])
    assert row["cameras"][2]["dz_mm"] == -200 and row["cameras"][3]["dz_mm"] is None
    assert not row["clear"] and not row["blue_views"] and row["blue_mm"] is None
    assert row["pinch_views"] == [[], []]


def test_yellow_and_shared_pixels_cannot_verify_pinch(view):
    view["rgb"][4, 126:130, 126:130] = [204, 190, 25]
    row = sv.measure(view, {}, "left")
    assert row["grip_views"][0] == [3, 4] and row["pinch_views"][0] == [3]
    assert not row["blue_pair"] and row["blue_mm"] is None
    view["grasp_pose_base"][1, 1] -= .2
    assert sv.measure(view, {}, "left")["pinch_views"] == [[], []]


def test_two_views_of_distant_folds_are_not_one_target(view):
    view["depth"][4] = .80
    row = sv.measure(view, {}, "left")
    assert row["blue_views"] == [3, 4]
    assert not row["blue_pair"] and row["blue_mm"] is None


@pytest.mark.parametrize("cam", [1, 2, 3, 4])
def test_forward_projection_inverts_mounted_depth(view, cam):
    view["base_pose_world"][0, 3:] = [.8, 0., 0., .6]
    view["grasp_pose_base"][1, 3:] = [.8, 0., .6, 0.]
    view["depth"][cam] = .55
    mask = np.zeros((256, 256), bool)
    mask[184, 72] = True
    target = policy.cloud(view, cam, mask)[0]
    lens = sv._lens(cam, view["base_pose_world"], view["grasp_pose_base"])
    aim, framed, clear = sv._aim(target, np.eye(3), lens, view["depth"][cam, ..., 0],
                                 np.ones_like(mask), .05, 3.)
    assert framed and clear and aim["uv"] == [72, 184] and aim["dz_mm"] == 0


def test_no_stale_geometry_on_bad_input(view, monkeypatch):
    with pytest.raises(ValueError):
        sv.measure(view, {}, "both")
    assert sv.measure(view, None, "left") is None
    assert sv.measure(dict(view, rgb=None), {}, "left") is None
    bad = view["base_pose_world"].copy()
    bad[1, 4] = np.nan
    assert sv.measure(dict(view, base_pose_world=bad), {}, "left") is None
    monkeypatch.setattr(sv.hands, "estimate_limbs", lambda reference: None)
    assert sv.measure(view, {}, "left") is None
