"""The geometric fit may ignore isolated speckles. Depth vetoes remain raw."""
import numpy as np
import pytest
from participant.score_first import guide


@pytest.mark.parametrize('points, count', [
    ([], 0), ([[0, 0, 0, 1]], 0),
    ([[0, 0, 0, 1], [.005, 0, 0, 1]], 0),
    ([[0, 0, 0, 1], [0, .005, 0, 0]], 2),
    ([[0, 0, 0, 0], [0, 0, 0, 1]], 2),
    ([[0, 0, 0, 1], [0, 0, .015, 0]], 0),
    ([[0, 0, 0, 1], [0, 0, .008, 1], [0, 0, .016, 1]], 3),
    ([[0, 0, 0, 1], [0, 0, .0001, 1], [0, 0, .018, 1]], 0),
])
def test_small_patch(points, count):
    p = np.asarray(points, float).reshape(-1, 4)
    old = p.copy()
    np.testing.assert_array_equal(guide.rim_samples(p), old[:count])
    np.testing.assert_array_equal(p, old)


def test_neighbours_across_bins_keep_supported_ribbon_but_reject_flying_pixels():
    p = np.array([[x, 0., .05, 1] for x in [.006, .008, .011, .013]])
    noise = np.array([[0., .02, .05, 1], [.009, .02, .05, 1]])
    np.testing.assert_array_equal(guide.rim_samples(np.vstack((p, noise))), p)
