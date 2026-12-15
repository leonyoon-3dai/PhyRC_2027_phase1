"""Retention practice selection stays distinct from legacy comparisons."""
from random import Random

from participant.score_first import approach_queue as queue


def test_retain_priority_and_exhaustion_across_releases():
    old = dict(parent="r12", receipt="a", kind="before-entry", geometry=[1, 2, 3])
    fresh = dict(old, parent="r13", receipt="b")
    turn = dict(old, receipt="c", kind="after-turn")
    history = [dict(old, variant="lower", status="complete")]

    def choose(*pool):
        return queue.choose(pool, history, Random(0), retain=True)

    assert choose(turn) is None
    assert choose(old, turn) == dict(old, variant="retain")
    assert choose(old, fresh) == dict(fresh, variant="retain")
    history.append(dict(old, variant="retain", status="reserved", code="old"))
    assert choose(old, fresh)["variant"] == "retain"
    assert choose(old, turn) == dict(old, variant="retain-low")
    history.append(dict(old, variant="retain-low", status="failed"))
    history.append(dict(fresh, variant="retain", status="rejected"))
    assert choose(old, turn, fresh) is None
