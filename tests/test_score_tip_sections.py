"""Synthetic public-camera checks at anatomical lateral tip positions."""
import json

import numpy as np
import pytest

from participant.score_first import guide, tip_sections
from test_score_rim_observation import scene


@pytest.mark.parametrize("yaw", [-1.3, 2.1])
def test_tip_centered_and_nearest_pair_after_swap(yaw):
    obs, jaws, limbs, front = scene(yaw=yaw)
    limbs[:, 0] += np.outer([-.09, .09], np.cross(front, guide.UP))
    out = tip_sections.observe(obs, jaws[::-1], limbs, front)
    encoded = json.dumps(out, allow_nan=False, separators=(",", ":"))
    assert len(encoded) < 1150 and json.loads(encoded) == out
    original = {s: {k: v for k, v in row.items() if k != "nearby20"} for s, row in out.items()}
    assert len(json.dumps(original, separators=(",", ":"))) < 900
    assert [out[s]["jaw"] for s in guide.SIDES] == ["R0", "R1"]
    for row in out.values():
        assert row["jaw_outside"] == 100
        pair = row["nearest_40_80"]
        assert pair["span"] == 80 and pair["edge_minus_tip_x_W"] == 0
        assert pair["inclined_gap"] == 100 and pair["incline_deg"] == 30
        for window in (row["at_tip20"], pair):
            assert window["two_robot_fraction"] == 1 and window["signed_gap_30deg"] == 100
            np.testing.assert_allclose(window["lips_minus_tip_W"],
                                       [[0, -25, 13.3], [0, 25, -73.3]], atol=2)


def test_signed_overhang_corner_exclusion_and_lost_depth():
    obs, jaws, limbs, front = scene()
    limbs[0, 0] += .025*np.cross(front, guide.UP)
    out = tip_sections.observe(obs, jaws, limbs, front)
    for side, jaw, margin, edge in (("right", "R1", -15, -75), ("left", "R0", 10, 50)):
        row = out[side]
        assert row["jaw"] == jaw and row["jaw_outside"] == margin
        assert row["at_tip20"] is None
        assert row["nearest_40_80"]["edge_minus_tip_x_W"] == edge
    obs["depth_valid"][:] = False
    lost = tip_sections.observe(obs, jaws, limbs, front)
    assert lost == {side: dict(row, nearest_40_80=None) for side, row in out.items()}
    assert tip_sections.observe(obs, jaws, None, front) is None
    limbs[0, 0, 0] = np.nan
    assert tip_sections.observe(obs, jaws, limbs, front) is None


def test_single_slice_cannot_borrow_another_hands_pair_or_fill_an_occlusion():
    obs, jaws, limbs, front = scene([(-.090, -.050, .1), (.010, .030, .1), (.050, .070, .1)])
    limbs[:, 0] += np.outer([-.14, .09], np.cross(front, guide.UP))
    obs["depth_valid"][4] = False
    out = tip_sections.observe(obs, jaws, limbs, front)
    assert out["left"]["nearest_40_80"]["span"] == 40
    assert out["right"]["at_tip20"]["two_robot_fraction"] == 0
    assert out["right"]["nearest_40_80"] is None


@pytest.mark.parametrize("yaw,reverse", [(-1.2, False), (2.7, True)])
def test_measured_jaw_minus_tip_survives_hidden_corner(yaw, reverse):
    obs, jaws, limbs, front = scene(yaw=yaw)
    right = np.cross(front, guide.UP)
    jaws[1] += -.023*right + .034*front - .106*guide.UP
    jaws[0] += -.011*right - .017*front + .052*guide.UP
    obs["depth_valid"][:] = False
    result = tip_sections.observe(obs, jaws[::-1] if reverse else jaws, limbs, front)
    assert result["right"]["jaw"] == ("R0" if reverse else "R1")
    assert result["left"]["jaw"] == ("R1" if reverse else "R0")
    assert result["right"]["jaw_outside"] == -13
    assert result["left"]["jaw_outside"] == 21
    assert result["right"]["jaw_minus_tip_W"] == [-13, 34, -136]
    assert result["left"]["jaw_minus_tip_W"] == [-21, -17, 22]
    for row in result.values():
        assert row["at_tip20"] is None and row["nearest_40_80"] is None


@pytest.mark.parametrize("yaw,reverse", [(-1.3, False), (2.1, True)])
def test_tip_neighbors_are_signed_in_w_not_mirrored_by_jaw(yaw, reverse):
    obs, jaws, limbs, front = scene(yaw=yaw)
    limbs[:, 0] += np.outer([-.09, .09], np.cross(front, guide.UP))
    out = tip_sections.observe(obs, jaws[::-1] if reverse else jaws, limbs, front)
    for row in out.values():
        neighbors = row["nearby20"]
        assert [a[0] for a in neighbors] == [-40, -20, 20, 40]
        for dx, y1, z1, y2, z2, both in neighbors:
            assert both == 1
            np.testing.assert_allclose([y1, z1, y2, z2], [-25, 13, 25, -73], atol=3)


def test_hidden_center_is_not_filled_from_one_neighbor_or_one_robot():
    obs, jaws, limbs, front = scene([(-.060, -.020, .10), (.080, .100, .10)])
    limbs[:, 0] += np.outer([-.09, .09], np.cross(front, guide.UP))
    obs["depth_valid"][4] = False
    out = tip_sections.observe(obs, jaws, limbs, front)
    for side, offsets in (("left", [20, 40]), ("right", [20])):
        row = out[side]
        assert row["at_tip20"] is None
        assert [a[0] for a in row["nearby20"]] == offsets
        assert all(a[-1] == 0 for a in row["nearby20"])
    obs["depth_valid"][:] = False
    assert all(not r["nearby20"] for r in tip_sections.observe(obs, jaws, limbs, front).values())


def test_neighbors_respect_jaw_exclusion_even_when_ribbons_are_visible():
    obs, jaws, limbs, front = scene([(-.150, .150, .10)])
    limbs[:, 0] += np.outer([-.04, .04], np.cross(front, guide.UP))
    out = tip_sections.observe(obs, jaws, limbs, front)
    assert [a[0] for a in out["right"]["nearby20"]] == [-40, -20]
    assert [a[0] for a in out["left"]["nearby20"]] == [20, 40]
