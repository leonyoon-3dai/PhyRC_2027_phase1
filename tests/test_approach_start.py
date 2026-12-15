from random import Random
from types import SimpleNamespace

import numpy as np
import pytest

from participant.score_first import approach_start as start, approach_queue as queue
from participant.score_first import policy


def source(parent, key, group=(15, 2, -1), kind="before-entry"):
    return dict(parent=parent, receipt=key, geometry=group, kind=kind)


def trial(s, variant="alternate", status="complete"):
    return dict(s, variant=variant, status=status)


def test_randomize_ties_without_replaying_a_pair():
    a, b = source("a", "x"), source("b", "y")
    assert {queue.choose([a, b], [], Random(i))["parent"] for i in range(25)} == {"a", "b"}
    assert queue.choose([a, b], [trial(a)], Random(0))["parent"] == "b"
    history = []
    while (choice := queue.choose([a], history, Random(1))) is not None:
        assert choice["variant"] not in [r["variant"] for r in history]
        history.append(dict(choice, status="complete"))
    assert len(history) == 4


def test_avoid_rejected_reset_prefer_new_geometry_and_allow_turn_fallback():
    a, b = source("a", "a"), source("b", "b")
    c = source("c", "c", (13, 3, -3))
    assert queue.choose([b, c], [trial(a)], Random(1))["parent"] == "c"
    turn = source("a", "t", kind="after-turn")
    assert queue.choose([a, turn], [], Random(1))["receipt"] == "a"
    assert queue.choose([a, turn], [trial(a, status="rejected")], Random(1))["receipt"] == "t"
    assert queue.choose([a], [trial(a, status="rejected")], Random(1)) is None


def test_check_requires_public_cloth_pose_and_both_grips(monkeypatch):
    base = np.zeros((2, 7))
    base[:, 3] = 1.
    o = dict(base_pose_world=base, gripper_close_command=np.ones((2, 1), bool), position=np.zeros((2, 3)))
    monkeypatch.setattr(start.transfer, "grasp_positions", lambda obs, _: obs["position"])
    monkeypatch.setattr(start, "rim", lambda obs, jaws: ([[1, 3], [2, 4]], obs.get("band", np.zeros(3))))
    assert start.reset_check(o, o)["accepted"]
    assert not start.reset_check(o, dict(o, position=np.full((2, 3), .025)))["accepted"]
    assert not start.reset_check(o, dict(o, band=np.array([0, 0, .064])))["accepted"]
    assert not start.reset_check(o, dict(o, gripper_close_command=np.array([True, False])))["accepted"]
    monkeypatch.setattr(start, "rim", lambda obs, jaws: ([[1], [2, 4]], None))
    assert not start.reset_check(o, o)["accepted"]


@pytest.mark.parametrize("hold,extend", [(False, False), (True, True)])
def test_extension_requires_recent_evidence_and_keeps_local_time(hold, extend):
    agent = start.Practice.__new__(start.Practice)
    agent.review = []
    agent.support = SimpleNamespace(closed=True)
    agent.window = [[True, hold, False, "unknown", "unknown", "none", "none"] for _ in range(100)]
    agent.tick = 600
    assert agent.extend() is extend and agent.review[0]["step"] == 600
    agent.support.closed = False
    assert not agent.extend()


@pytest.mark.parametrize("setting", ("alternate", "lower", "wide", "slower", "nominal"))
def test_first_hand_only_adjustments_preserve_second_target(setting):
    e = start.PracticeEntry(np.array([[.19, 0, 1.15], [-.19, 0, 1.15]]), None,
                            np.array([0., 1., 0.]), policy)
    e.variant = setting
    e.protected = False
    e.heading = e.angles = np.zeros(2)
    e.pos = np.array([[-.17, 0, 0], [.17, 0, 0]])
    e._move("trajectory_under", e.pos, .08)
    expected = .356 if setting == "wide" else .34
    assert np.linalg.norm(e.goal[1]-e.goal[0]) == pytest.approx(expected)
    assert e.goal[0, 2] == (-.015 if setting == "lower" else 0.)
    e._move("trajectory_draw", e.pos, .08)
    assert e.speed == (.06 if setting == "slower" else .08)
    e.active = 1
    e._move("trajectory_under", e.pos, .08)
    assert np.array_equal(e.goal, e.pos)
