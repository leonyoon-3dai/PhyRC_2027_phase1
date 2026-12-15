"""Check delayed jaw settling with synthetic public observations."""
import numpy as np
import pytest

from participant.score_first.settled_entry import SettledFeedEntry
from test_feed_entry import band, bench, events
import test_feed_entry as feed


def setup(monkeypatch, reverse=False):
    monkeypatch.setattr(feed, "FeedEntry", SettledFeedEntry)
    b = bench(monkeypatch, reverse)
    b.rows["right"] = band()
    return b


@pytest.mark.parametrize("reverse", [False, True])
def test_do_not_change_phase_while_crossing_goal(monkeypatch, reverse, capsys):
    b = setup(monkeypatch, reverse)
    assert b.step(exposed=True) == "feed_lower"
    e = b.entry
    goal = e.goal.copy()
    order = e.order
    # Grippers temporarily pass within 5 mm while the left one is descending.
    for dz in [.009, .004, -.0006, -.0044, -.0080]:
        b.obs["grasp_pose_base"][order, 2] = goal[:, 2]+e.origin[2]+[dz, -.0056]
        b.obs["controller_target"][order, 0] = goal[:, 2]+e.origin[2]-.1782205+.295358*np.sin(.22)
        assert b.step(exposed=True, move=False) == "feed_lower"
        assert not e.trim.any()
        np.testing.assert_array_equal(e.goal, goal)
    b.until("feed_yield", exposed=True)
    np.testing.assert_allclose(e.trim, [.008, .0056], atol=.0001)
    np.testing.assert_allclose(e.pos[:, 2], goal[:, 2], atol=.001)
    b.until("feed_lift", exposed=True)
    assert e.feeds >= 3
    assert all(np.all(a[:, 8] == 1) for a in b.actions)
    assert not b.support.tests
    assert "stall" not in [row["event"] for row in events(capsys)]


def test_wait_for_settling_is_bounded(monkeypatch, capsys):
    b = setup(monkeypatch)
    b.step(exposed=True)
    e = b.entry
    for i in range(60):
        b.obs["grasp_pose_base"][:, 2] = e.goal[:, 2]+e.origin[2]+(-1)**i*.002
        if b.step(exposed=True, move=False) != "feed_lower":
            break
    assert i < 24 and not e.trim.any()
    assert events(capsys)[-1]["event"] == "stall"


def test_ambiguity_has_priority_over_settling(monkeypatch):
    b = setup(monkeypatch)
    b.step(exposed=True)
    assert b.step(exposed=False) == "feed_check"
    assert not b.entry.trim.any()


def test_nominal_pose_advances_without_trim(monkeypatch):
    b = setup(monkeypatch)
    b.until("feed_slide", exposed=True)
    assert not b.entry.trim.any()
