import pytest
from participant.score_first.followup import ALIGN, UNLOAD, DIAGONAL, choose, summarize


def event(start, weak=True, retreat=0):
    p = dict(start=start, end=start+8, side="right", weak_blue=weak,
             centering_mm=0, low_mm=0, other_low_mm=retreat)
    d = dict(cuff_search=dict(response=dict(last_probe=p)))
    return dict(decision=dict(stage="sleeve"), support_20hz=dict(dressing=d))


def test_first_followup_is_fixed_and_not_influenced_by_prior_runs():
    assert choose([])[0] == ALIGN
    assert choose([], summarize([event(1, retreat=-20)]), {})[0] == ALIGN
    with pytest.raises(ValueError):
        choose([ALIGN])


def test_distinct_response_and_retreat():
    r = dict(confirmed_exits=[])
    stats = summarize([event(1), event(1)])
    assert stats["measured"] == 1
    assert choose([ALIGN], stats, r)[0] == UNLOAD
    stats = summarize([event(1), event(11)])
    assert choose([ALIGN], stats, r)[0] == DIAGONAL
    stats = summarize([event(1), event(11, retreat=-15)])
    assert choose([ALIGN], stats, r)[0] == UNLOAD
    assert choose([ALIGN, UNLOAD], stats, r)[0] == DIAGONAL
    assert choose([ALIGN, UNLOAD, DIAGONAL], stats, r)[0] is None


def test_confirm_only_with_unused_condition_and_independent_evidence():
    r = dict(confirmed_exits=["left"])
    stats = summarize([event(1)])
    assert choose([ALIGN], stats, r, repeat_available=True)[0] != ALIGN
    stats["exits"] = ["left"]
    assert choose([ALIGN], stats, r, repeat_available=True)[0] == ALIGN
    assert choose([ALIGN], stats, r, first_sleeve=0, repeat_available=True)[0] != ALIGN
    assert choose([ALIGN], stats, r, first_sleeve=5, repeat_available=True)[0] == ALIGN
    assert choose([ALIGN], stats, r, first_sleeve=5, repeat_available=False)[0] != ALIGN
