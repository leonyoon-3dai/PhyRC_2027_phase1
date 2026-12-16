"""CPU checks for interrupted spread and measured right-tip draw."""
import json

import numpy as np
import pytest

from participant.score_first import policy
from participant.score_first.entry_anchor import AnchorEntry
from test_offline_entry import Bench
from test_score_entry_bridge import advance


def entry(index=0):
    limbs = Bench().entry.limbs
    e = AnchorEntry(limbs[:, 0], limbs, np.array([0., 1., 0.]), policy,
                    variant=f"bridge-anchor{index}", model=None)
    e.order, e.heading, e.angles = [0, 1], np.deg2rad([10., 168.]), np.deg2rad([1., -65.])
    e.pos = e.tip+[[.123, -.108, -.176], [.064, .077, -.159]]
    e.tested[0] = e.left_held = e.protected = True
    e.seat = e.pos[0]-e.tip[0]
    e.state = ["wrist", "outside"]
    e._begin("RIGHT")
    e.point = 11
    e._target()
    return e


@pytest.mark.parametrize("index", range(6))
def test_flicker_cannot_spend_brake_budget(index, capsys):
    e = entry(index)
    assert e.profile == "bridge" and e.bridge_variant == f"bridge-anchor{index}"
    advance(e)
    assert e.phase == "bridge_brake" and e.brakes == 1
    goal = e.goal.copy()
    assert np.linalg.norm(e.goal[1]-e.pos[1]) <= .016001
    e.pos[1, 1] -= .002
    for visible in [False, True]*5:
        advance(e, visible)
        assert e.phase == "measured_pause" and e.brakes == 1
        a = e._act(Bench().obs)
        assert np.all(a[:, :8] == 0) and np.all(a[:, 8] == 1)
    advance(e)
    assert e.phase == "measured_pause"
    advance(e)
    assert e.phase == "bridge_brake" and e.brakes == 1
    np.testing.assert_allclose(e.goal, goal)
    events = [json.loads(s.split(" ", 1)[1]) for s in capsys.readouterr().out.splitlines()
              if s.startswith("WristAnchor ")]
    assert [x["reason"] for x in events] == ["brake_paused", "resume_brake"]
    assert all(x["variant"] == e.bridge_variant for x in events)


@pytest.mark.parametrize("index", range(6))
def test_stalled_lip_reobserved_before_another_stroke(index):
    e = entry(index)
    e.pos[1] = e.tip[1]+[.071, -.028, .015]
    e.point = 17
    e._target()
    e.state[1], e.lip = "tip", 13
    advance(e)
    assert e.phase == "measured_pause"
    for _ in range(3):
        advance(e)
    assert e.phase == "bridge_draw" and e.draws == 1
    np.testing.assert_array_equal(e.goal[0], e.pos[0])
    assert np.linalg.norm(e.goal[1]-e.pos[1]) == pytest.approx(e.stroke_mm*.001)
    e.pos = e.goal.copy()
    for _ in range(6):
        advance(e)
    assert e.phase == "bridge_inspect" and e.draws == 1
    np.testing.assert_array_equal(e.goal, e.pos)
    a = e._act(Bench().obs)
    assert np.all(a[0, :8] == 0) and np.all(a[:, 8] == 1)
    advance(e, age=8)
    for _ in range(4):
        advance(e)
    assert e.phase == "measured_pause" and e.draws == 1
    e.lip += 4
    advance(e)
    assert e.phase == "bridge_draw" and e.draws == 2
    e.seen[1] = 2
    for _ in range(3):
        advance(e)
    assert e.phase == "test" and e.tested == [True, False]
    np.testing.assert_allclose(e.goal-e.pos, [[.0075, 0., 0.], [0., 0., 0.]])


def test_exposure_drops_interrupted_stroke_and_requires_new_test():
    b = Bench()
    b.entry = e = entry()
    advance(e)
    advance(e, False)
    assert e.interrupted is not None
    b.support.lead = "left"
    b.support.tests["left"] = dict(start=0, end=1, inward_mm=6.)
    for _ in range(3):
        b.step(exposed=True, move=False)
    assert not any(e.tested) and not b.support.tests and e.active == 0
    assert e.interrupted is None and e.resume is None
