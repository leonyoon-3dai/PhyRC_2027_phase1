"""Synthetic patches in the same tip-relative frame as hand_evidence."""
import json

import numpy as np

from participant.score_first import arm_center


def band(along, normal, start=-24, stop=24, slope=0):
    x, offset = np.meshgrid(np.arange(start, stop+1, 3), [-3, 0, 3])
    return np.column_stack((x.ravel(), (along+offset+slope*x).ravel(),
                            np.full(x.size, normal))) / 1000


def test_center_and_independent_span_support():
    # Camera 2 sees only the center and one flank. The lower band is
    # entirely to the side in both cameras, even though it is past wrist_at.
    lower = band(100, -42, 30, 42)
    views = {4: np.vstack((band(85, 48), lower)),
             2: np.vstack((band(85, 48, -3, 24), lower))}
    before = {c: p.copy() for c, p in views.items()}
    result = arm_center.observe(views, .07)
    assert result == dict(above=[85, 48, [2, 4], [4]], below=None, bridge=None)
    for c, p in views.items():
        np.testing.assert_array_equal(p, before[c])


def test_observed_path_and_missing_path_are_distinct():
    yellow = {1: np.vstack([band(30, z) for z in (-40, 40)])}
    separate = arm_center.observe(yellow, .07)
    assert separate == dict(above=[30, 40, [1], [1]], below=[30, -40, [1], [1]], bridge=None)
    yellow[3] = np.vstack([band(30, z, -9, 9) for z in range(-30, 31, 10)])
    connected = arm_center.observe(yellow, .07)
    assert connected["bridge"] is True
    assert len(json.dumps(connected, allow_nan=False)) < 220


def test_opposing_views_do_not_create_a_spanning_camera():
    result = arm_center.observe({1: band(-12, -60, -24, 3),
                                 3: band(-12, -60, -3, 24)}, .07)
    assert result["below"] == [-12, -60, [1, 3], []]


def test_disconnected_flanks_and_oblique_stripe():
    points = np.vstack([band(46, 40, -6, 6), band(46, 70, -24, -9),
                        band(46, 70, 9, 24), band(30, -42, slope=2)])
    result = arm_center.observe({2: points}, .07)
    assert result["above"] == [46, 40, [2], []]
    assert result["below"] == [30, -42, [2], []]


def test_no_center_support_or_nearby_samples():
    empty = dict(above=None, below=None, bridge=None)
    assert arm_center.observe({}, .07) == empty
    clutter = np.vstack((band(0, 20), band(0, -20), band(250, 50), band(-160, -40),
                         band(30, 60, 18, 42), [[0, .03, .060]]))
    assert arm_center.observe({1: clutter, 4: np.empty((0, 3))}, .07) == empty
    # A hand length change can bring an otherwise distant patch into range.
    assert arm_center.observe({3: band(230, -45)}, .11)["below"] == [230, -45, [3], [3]]


def test_conflicting_depths_do_not_inflate_camera_agreement():
    result = arm_center.observe({3: band(80, 45), 4: band(30, 50), 1: band(80, 45)}, .07)
    assert result["above"] == [80, 45, [1, 3], [1, 3]]
