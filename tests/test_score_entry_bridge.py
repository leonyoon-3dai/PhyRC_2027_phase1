"""Isolated public-observation tests, with no simulator or private state."""
import numpy as np
import pytest

from participant.score_first import policy
from participant.score_first.entry_bridge import BridgeEntry, VARIANTS
from test_offline_entry import Bench


def entry(variant="bridge"):
    limbs = Bench().entry.limbs
    e = BridgeEntry(limbs[:, 0], limbs, np.array([0., 1., 0.]), policy, variant=variant)
    e.order = [0, 1]
    e.pos = e.tip + [[.123, -.108, -.176], [.064, .042, -.159]]
    e.heading = np.deg2rad([10., 168.])
    e.angles = np.deg2rad([1., -65.])
    e.tested[0] = e.left_held = e.protected = True
    e.seat = e.pos[0]-e.tip[0]
    e.state = ["wrist", "outside"]
    e._begin("RIGHT")
    e.point = 11
    e._target()
    return e


def advance(e, visible=True, age=1):
    e.tick += age
    e.age += age
    e._advance({}, None, dict(left=visible, tests={"left": {"end": 1}}))


@pytest.mark.parametrize("variant", VARIANTS)
def test_drifting_spread_brakes_and_resumes_same_turn(variant):
    e = entry(variant)
    assert e.profile == variant and e.variant == "retain"
    advance(e)
    assert e.phase == "trajectory_spread"
    e.pos[1, 1] += .025
    advance(e)
    assert e.phase == "bridge_brake"
    assert -.0221 <= e.goal[1, 1]-e.pos[1, 1] < 0
    np.testing.assert_array_equal(e.goal[0], e.pos[0])
    a = e._act(Bench().obs)
    assert np.all(a[0, :8] == 0) and a[1, 2] == 0 and np.all(a[:, 8] == 1)
    e.pos = e.goal.copy()
    advance(e, age=10)
    assert e.phase == "trajectory_spread" and e.point == 11
    assert e.tested == [True, False]


def test_spread_stall_cannot_skip_to_lift():
    e = entry()
    e.pos[1, 1] += .037
    advance(e, False)
    assert e.phase == "measured_pause"
    advance(e)
    assert e.phase == "bridge_brake"
    e.exposed[1] = 4
    advance(e, age=10)
    assert e.phase == "lower" and e.tested == [True, False]


def paused(variant="bridge"):
    e = entry(variant)
    e.point = 17
    e.pos[1] = e.tip[1]+[.071, -.028, .015]
    e._target()
    e.state = ["unknown", "tip"]
    e.lip = 13
    advance(e, False)
    assert e.phase == "measured_pause"
    return e


@pytest.mark.parametrize("variant,mm", [("bridge", 14), ("bridge-soft", 9)])
def test_reacquire_and_require_lip_response(variant, mm):
    e = paused(variant)
    advance(e, False, 8)
    assert e.phase == "bridge_view"
    a = e._act(Bench().obs)
    assert np.all(a[1, :8] == 0) and np.all(a[:, 8] == 1)
    advance(e, False, 12)
    assert e.phase == "measured_pause" and e.tested[0] and not any(e.tries)
    advance(e)
    assert e.phase == "bridge_draw"
    np.testing.assert_allclose((e.goal-e.pos)*1000, [np.zeros(3), mm*e.along[1]])
    e.pos = e.goal.copy()
    advance(e, age=10)
    assert e.phase == "measured_pause" and e.draws == 1
    e.lip += 4
    advance(e)
    assert e.phase == "bridge_draw" and e.draws == 2
    advance(e, False)
    assert e.phase == "measured_pause"
    e.seen[1] = 2
    advance(e, False)
    assert e.phase == "measured_pause"
    advance(e)
    assert e.phase == "test" and not e.tested[1]
    np.testing.assert_allclose(e.goal-e.pos, [[.0075, 0., 0.], [0., 0., 0.]])


def test_confirmed_exposure_still_invalidates_first_test():
    b = Bench()
    b.entry = e = paused()
    b.support.lead = "left"
    b.support.tests["left"] = dict(start=0, end=1, inward_mm=6.)
    for _ in range(2):
        b.step(exposed=True, move=False)
        assert e.tested[0]
    b.step(exposed=True, move=False)
    assert not any(e.tested) and not b.support.tests and e.active == 0
    assert e.resume is None and e.seat is None


@pytest.mark.parametrize("held", [False, True])
def test_unresolved_view_or_no_lip_has_bounded_fallback(held):
    e = paused()
    e.lip = None
    for _ in range(70):
        advance(e, held)
        if e.phase == "recheck":
            break
    assert e.phase == "recheck" and e.finished
    assert e.draws == 0 and e.views == (0 if held else 3)
    assert e.tested == [True, False]


@pytest.mark.parametrize("glimpse", [False, True])
def test_first_view_only_recenters_toward_recent_observation(glimpse):
    e = entry()
    e.reset()
    e.order = [0, 1]
    e.state = ["unknown", "outside"]
    e.protected = False
    e._begin("LEFT")
    e.point = 20
    e._target()
    e.pos, e.heading, e.angles = e.goal.copy(), e.yaw.copy(), e.roll.copy()
    if glimpse:
        e.glimpse = 0, e.pos[0]+[-.018, 0., .025]
    e._advance({}, None, dict(left=False, tests={}))
    assert e.phase == "bridge_left"
    np.testing.assert_array_equal(e.goal, e.pos)
    e.age = 10
    e._advance({}, None, dict(left=False, tests={}))
    assert not any(e.tested)
    if glimpse:
        assert np.linalg.norm(e.goal[0]-e.pos[0]) == pytest.approx(.012)
        assert e.goal[0, 2] > e.pos[0, 2]
    else:
        np.testing.assert_array_equal(e.goal, e.pos)
