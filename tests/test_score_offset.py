"""Grasp changes relative to a newly measured, visible corner."""
import numpy as np
import pytest
from participant.score_first import policy, transfer
from test_score_pickup import blank, render_table


@pytest.mark.parametrize("second,outer,retry,expected", [
    (True, True, 0, -.020), (True, True, 1, 0.), (True, True, 2, .025),
    (True, True, 3, .045), (True, True, 4, 0.), (False, True, 0, 0.),
    (True, False, 0, 0.), (True, False, 1, .025),
])
def test_local_offset_changes_only_second_corner(monkeypatch, second, outer, retry, expected):
    o = blank()
    render_table(o)
    actor = policy.Pickup(lambda *_: True, outer_grip=outer)
    actor(o)
    actor.held[1] = second
    actor.enter("refine")
    actor.age = 4
    which = 0 if second else 1
    actor.retry[which] = retry
    prior = actor.goals.copy()
    monkeypatch.setattr(policy, "wrist_corner", lambda obs, i, axes, guess: guess[:2].copy())
    a = actor(o)
    diff = np.zeros((2, 3))
    diff[which, 1] += expected
    np.testing.assert_allclose(actor.goals-prior, diff, atol=1e-6)
    assert actor.fine[which] and not a[:, 8].any()
    if second:
        assert not a[1].any()


def test_rejected_corner_never_applies_shift(monkeypatch):
    o = blank()
    render_table(o)
    actor = policy.Pickup(lambda *_: True, outer_grip=True)
    actor(o)
    actor.held[1] = True
    actor.enter("refine")
    actor.age = 4
    prior = actor.goals.copy()
    monkeypatch.setattr(policy, "wrist_corner", lambda *_: None)
    for _ in range(40):
        assert not actor(o)[:, 8].any()
    np.testing.assert_array_equal(actor.goals, prior)
    assert actor.phase == "occluded" and actor.held.tolist() == [False, True]


@pytest.mark.parametrize("entry", ["both", "v9-hem", "v9-wrist"])
def test_second_offset_is_specific_to_wrist_policy(entry):
    actor = transfer.Transfer(policy, None, entry=entry)
    assert actor.pickup.outer_grip == (entry == "v9-wrist")
