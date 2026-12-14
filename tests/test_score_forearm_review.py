"""Synthetic geometry tests for offline measurements, without a simulator."""
import json

import numpy as np
import pytest

from participant.score_first import forearm_review as review


def _band(y, z, cam, lo=-20, hi=20):
    x = np.arange(lo, hi+1, 2)
    return np.column_stack((x, np.tile([y, z, cam], (len(x), 1))))


def test_partial_views_and_spacing():
    a = _band(100, 32, 2, -20, 4)
    b = _band(103, 32, 4, -4, 20)
    patch, = review._patches(np.vstack((a, b)))
    assert patch["x"] == [-20, 20] and patch["overlap"] == [[2, 4]]
    assert patch["cameras"][2][:2] == [-20, 4]
    assert patch["cameras"][4][:2] == [-4, 20]
    separated = review._patches(np.vstack((a, b+[0, 35, 0, 0])))
    assert len(separated) == 2 and not any(p["overlap"] for p in separated)
    assert review._patches(np.empty((0, 4))) == []


def test_pooled_patch_without_cross_camera_support():
    # Local adjacency alone can connect the tips of two patches.
    group, = review._patches(np.vstack((_band(80, 25, 1, -20, -4),
                                        _band(80, 25, 2, 4, 20))))
    assert len(group["cameras"]) == 2 and group["overlap"] == []


def test_profile_offsets_and_missing_data():
    y, x, z = np.meshgrid(np.arange(0, 241, 10), [-22, 22], [-17, 17])
    points = np.column_stack((x.ravel()+8, y.ravel(), z.ravel()-9))
    profile = review._profile(np.repeat(points, 4, axis=0))
    assert review._center(profile, 75) == [8, -9, 22, 17]
    with pytest.raises(ValueError):
        review._profile(points[:1])


def test_neutral_contrast_requires_continuity():
    y = np.repeat(np.arange(110, 160, 5), 4)
    red = np.where(y % 20 < 10, 90, 220)
    assert review._contrast(y, red) == [110, 160]
    assert review._contrast(y, np.full_like(red, 140)) is None
    keep = (y < 125) | (y > 140)
    assert review._contrast(y[keep], red[keep]) is None
    assert review._contrast(y[:0], red[:0]) is None


def test_occlusion_is_distinct_from_missing_depth_or_free_space():
    axis = np.array([0., 0., 1.]), np.eye(3), 70
    profile = np.array([[0., 0., 0., 25., 20.]])
    depth = np.full((256, 256), .88)
    valid = np.ones_like(depth, bool)
    labels = np.full_like(depth, 2)
    rays = (np.eye(3), np.zeros(3), None, valid, depth, None, labels)
    visible = np.zeros_like(depth)
    assert review._rays(rays, axis, profile, visible) == "B"*12
    labels[:] = 1
    assert review._rays(rays, axis, profile, visible) == "Y"*12
    depth[:] = 1.2
    assert review._rays(rays, axis, profile, visible) == "."*12
    valid[:] = False
    assert review._rays(rays, axis, profile, visible) == "?"*12


def test_windows_preserve_gaps_and_missing_views():
    points = np.vstack([_band(y, z, c) for y, z in [(100, 36), (190, -34)] for c in (2, 4)])
    visible = {c: dict(contrast=[115, 200], warm=0, shell=0) for c in [2, 4]}
    side = dict(patches=review._patches(points), views=visible)
    assert review._window_samples(side, [2, 4])
    assert not review._window_samples(side, [1, 3])
    visible[2]["shell"] = 1
    assert not review._window_samples(side, [2, 4])
    assert review._window_samples(side)
    assert review._runs([40, 41, 43, 44, 45]) == [[40, 41], [43, 45]]
    assert review._runs([]) == []
    json.dumps(side, allow_nan=False)


def test_invalid_reference_and_public_input_only():
    class Source:
        def __getitem__(self, key):
            assert key in {"rgb", "depth", "depth_valid", "base_pose_world", "grasp_pose_base"}
            return range(3)
    assert set(review._read(Source(), 1)) == set(review.PUBLIC)
    with pytest.raises(ValueError):
        list(review.review(Source(), 1, 2, [2], {}))
