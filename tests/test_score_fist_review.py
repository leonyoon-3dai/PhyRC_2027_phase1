import json

import numpy as np
import pytest

from participant.score_first import fist_review as shape


def _arc(bins=range(2, 9), cameras=(1, 3), gap=8):
    return np.array([[y, j, gap, 2, cam] for y in (14, 38, 63)
                     for j in bins for cam in cameras for _ in range(3)], dtype=float)


@pytest.mark.parametrize("bins, expected", [
    (range(2, 9), True), (range(3, 9), False), (range(2, 8), False),
    ([2, 3, 4, 5, 7, 8], False), (range(8, 15), False),
])
def test_observed_fist_arc_has_no_gap_filling(bins, expected):
    hand = shape._hand(_arc(bins), 70)
    assert hand["lower_two"] is expected
    assert hand["arcs"] == (3 if expected else 0)
    json.dumps(hand, allow_nan=False)


def test_incomplete_arc_and_warm_warning():
    points = _arc()
    points = points[(points[:, 0] == 63) | (points[:, 1] >= 4)]
    single = shape._hand(points, 70)
    assert single["lower_one"] and not single["lower_two"]
    assert single["slices"][0]["radial_mm"][2] is None
    warm = np.tile([14, 9, 4, 3, 2], (6, 1))
    observed = shape._hand(np.vstack([points, warm]), 70)
    assert observed["warm_warning"] and not observed["lower_one"]
    assert observed["slices"][0]["warm_views"] == [2]
    assert observed["arcs"] == 1  # Preserve the geometry even with conflicting colour.


def test_unseen_and_single_view_are_not_positive():
    blank = shape._hand(np.empty((0, 5)), 70)
    assert not blank["outer_to_top"]
    assert all(s["radial_mm"] == [None]*16 for s in blank["slices"])
    assert not shape._hand(_arc(cameras=(2,)), 70)["lower_one"]
    sparse = _arc(cameras=(1, 2, 3, 4))[::3]
    assert not shape._hand(sparse, 70)["outer_to_top"]
    mixed = np.vstack([sparse, _arc(gap=60)])
    assert not shape._hand(mixed, 70)["outer_to_top"]


@pytest.mark.parametrize("gap", [-15, 32, 101])
def test_inside_or_distant_cloth_is_not_near(gap):
    assert not shape._hand(_arc(gap=gap), 70)["outer_to_top"]


def test_left_and_right_use_opposite_outward_directions():
    origin = np.zeros(3)
    profile = np.array([[0, 0, 0, 20, 20], [100, 0, 0, 20, 20]])
    cloud = np.array([[.03, .04, 0], [0, .04, .03], [0, .04, -.03], [-.03, .04, 0]])
    view = (None, None, cloud, np.ones(4, bool), None, None, np.full(4, 2))
    axis = (origin, np.eye(3), 70)
    for sign, want in ((1, [4, 8, 0, 12]), (-1, [12, 8, 0, 4])):
        samples = shape._clouds({3: view}, axis, profile, sign)
        assert samples[:, 1].tolist() == want
        np.testing.assert_allclose(samples[:, 2], 10)


@pytest.mark.parametrize("refs", [[0], [0, 1, 1], [0, 1, 3], [-1, 0, 1]])
def test_reference_precedes_inspection_and_only_public_keys(refs):
    class Source:
        def __getitem__(self, name):
            assert name in ("rgb", "depth", "depth_valid", "base_pose_world", "grasp_pose_base")
            return range(5)
    with pytest.raises(ValueError, match="reference"):
        list(shape.review(Source(), 3, 4, refs))


def test_missing_frame_restarts_both_window(monkeypatch):
    mask = {"outer_to_top": True, "lower_one": True, "lower_two": False}
    absent = {k: False for k in mask}
    arm = shape.arm
    monkeypatch.setattr(arm, "_axis", lambda _: (None, None, 70))
    monkeypatch.setattr(shape.hands, "estimate_limbs", lambda _: [0, 1])
    monkeypatch.setattr(arm, "_reference", lambda *args: [np.arange(10, 80, 10)[:, None]]*2)
    monkeypatch.setattr(arm, "_views", lambda obs: [(1, obs["rgb"])])
    monkeypatch.setattr(shape, "measure", lambda views, *_: dict(
        left=mask, right=absent if views[1] == 14 else mask))
    source = {k: range(26) for k in arm.PUBLIC}
    *_, final = shape.review(source, 3, 25, [0, 1, 2])
    assert final["windows"]["lower_one"]["both"] == [[3, 13], [15, 25]]
    assert final["windows"]["lower_two"]["both"] == []
