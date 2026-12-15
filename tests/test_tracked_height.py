"""Synthetic height bias, no simulator or cloth model."""
import numpy as np
import pytest

from participant.score_first.tracked_entry import TrackedFeedEntry
from test_feed_entry import band, bench, events
import test_feed_entry as feed


def biased(monkeypatch, reverse, offset):
    monkeypatch.setattr(feed, "FeedEntry", TrackedFeedEntry)
    b = bench(monkeypatch, reverse)
    b.rows["left"] = band()
    b.obs["grasp_pose_base"][:, 2] -= np.array(offset)[::-1 if reverse else 1]
    return b


@pytest.mark.parametrize("reverse", [False, True])
def test_settled_height_residual_per_jaw_preserves_clearance(monkeypatch, reverse, capsys):
    offset = [.0077, .0059]
    b = biased(monkeypatch, reverse, offset)
    b.until("feed_yield", exposed=True)
    e = b.entry
    np.testing.assert_allclose(e.trim, offset, atol=.0001)
    np.testing.assert_allclose(e.pos[:, 2]-e.tip[:, 2], -.155, atol=.005)
    b.until("feed_lift", exposed=True)
    assert e.feeds >= 3 and not any(e.tested)
    assert all(np.all(a[:, 8] == 1) for a in b.actions)
    assert any(row["event"] == "height_trim" for row in events(capsys))
    e.reset()
    assert not e.trim.any() and not e.quiet.any()


@pytest.mark.parametrize("offset", [[0., 0.], [.002, -.002]])
def test_no_calibration_when_already_close(monkeypatch, offset):
    b = biased(monkeypatch, False, offset)
    b.until("feed_lift", exposed=True)
    assert not b.entry.trim.any()


def test_large_error_does_not_bypass_stall(monkeypatch, capsys):
    b = biased(monkeypatch, False, [.022, .023])
    assert b.step(exposed=True) == "feed_lower"
    for _ in range(120):
        if b.step(exposed=True) != "feed_lower":
            break
    assert not b.entry.trim.any()
    log = events(capsys)
    assert log[-1]["event"] == "stall"
    assert not any(row["phase"] == "feed_yield" for row in log)


def test_no_trim_on_ambiguous_contact(monkeypatch):
    b = biased(monkeypatch, False, [.0077, .0059])
    assert b.step(exposed=True) == "feed_lower"
    for _ in range(70):
        b.step(exposed=False)
    assert not b.entry.trim.any()
