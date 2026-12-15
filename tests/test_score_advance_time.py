"""Synthetic decision reports. Absolute event clocks include the recheck."""
from copy import deepcopy
import json

import pytest

from participant.score_first.advance_time import AdvanceTime


def packet(step, left=-65, right=-70, *, deep=False, milestone=None):
    def side(x):
        return dict(hem_minus_elbow_mm=x, blue_minus_elbow_mm=-75)
    cuff = dict(left=side(left), right=side(right), samples=12, balance={})
    d = dict(visible={k: [1, 2] for k in ("cloth", "R0", "R1", "left_elbow", "right_elbow")},
             confirmed={}, pending={}, last=dict(step=step+16), cuff_search=cuff)
    if milestone:
        pair = [dict(step=step+i, views=[1, 2]) for i in (6, 16)]
        d["confirmed"][milestone] = pair
        d["pending"][milestone] = pair[-1]
    return dict(left=not deep, right=not deep, sustained=not deep, elbow_started=26,
                tests={"left": {}, "right": {}}, dressing=d)


def evaluate(t, make, at=1720):
    for k in range(at-200, at, 10):
        state = make(k, at-k)
        before = deepcopy(state)
        assert t.observe(k, state) is None
        assert state == before
    state = make(at, 0)
    before = deepcopy(state)
    event = t.observe(at, state)
    assert state == before
    assert t.observe(at, state) is None
    json.dumps(event, allow_nan=False)
    return event


@pytest.mark.parametrize("deep", [False, True])
def test_both_windows_each_need_fresh_gain_and_maximum_is_fixed(deep):
    t = AdvanceTime()
    assert t.until == 1800
    for i, at in enumerate((1720, 2320)):
        def progress(k, ago):
            x = -50-ago*.15
            return packet(k, x if i == 0 else -50, x if i else -85, deep=deep)
        result = evaluate(t, progress, at)
        assert result["extended"] and result["reason"] == ("right_hem" if i else "left_hem")
        assert (result["before_s"], result["after_s"]) == (90+i*30, 120+i*30)
        assert t.until == at+680
    for k in (2920, 3000):
        assert t.observe(k, packet(k)) is None
    assert t.until == 3000


def test_first_dispatch_in_guard_window_and_no_reconsideration():
    t = AdvanceTime()
    for k in range(1526, 1720, 10):
        assert t.observe(k, packet(k)) is None
    assert t.observe(1726, packet(1726))["extended"] is False
    assert t.observe(1770, packet(1770, milestone="left_exit")) is None
    assert t.observe(1800, packet(1800)) is None and t.until == 1800


@pytest.mark.parametrize("fault", ["plateau", "jaw_only", "spike", "retreat", "stall", "missing",
                                    "loss", "regression", "transfer", "no_tests", "occluded"])
def test_no_extra_time_for_unreliable_progress(fault):
    def sample(k, ago):
        x = (-85 if ago >= 120 else -55) if fault == "plateau" else -50-.15*ago
        q = packet(k, -65 if fault == "jaw_only" else x, deep=fault == "occluded")
        d = q["dressing"]
        c = d["cuff_search"]
        if fault == "jaw_only":
            c["response"] = dict(since_decision={"left": dict(jaw_mm=18, hem_mm=0)})
        if ago <= 40:
            if fault == "spike" and ago == 20:
                c["left"]["hem_minus_elbow_mm"] = 70
            if fault == "retreat" and ago == 10:
                c["response"] = dict(since_decision={"right": dict(low_mm=-10.1)})
            if fault == "stall":
                c["balance"]["stall"] = dict(left="weak lateral cloth response")
            if fault == "missing":
                c["left"]["hem_minus_elbow_mm"] = None
            if fault == "regression":
                c["right"]["hem_minus_elbow_mm"] = -81
            if fault == "loss":
                q["closed"] = False
            if fault == "transfer":
                d["transfer"] = dict(closed=None)
            if fault == "no_tests":
                q["tests"].pop("left")
            if fault == "occluded":
                d["visible"]["R0"] = [1]
        return q
    t = AdvanceTime()
    assert not evaluate(t, sample)["extended"] and t.until == 1800


@pytest.mark.parametrize("key", ["left_exit", "right_upper", "left_shoulder"])
def test_new_two_view_milestone_counts_once_without_visible_hem_gain(key):
    t = AdvanceTime()
    def sample(k, ago):
        return packet(k, milestone=key if k >= 1680 else None)
    q = evaluate(t, sample)
    assert q["reason"] == key and q["extended"]
    assert not evaluate(t, sample, at=2320)["extended"] and t.until == 2400


@pytest.mark.parametrize("fault", ["stale", "one_view", "unknown", "old"])
def test_reject_old_or_unconfirmed_milestone(fault):
    def sample(k, ago):
        q = packet(k, milestone="right_exit" if fault == "old" or ago < 40 else None)
        d = q["dressing"]
        if ago < 40:
            if fault == "stale":
                d["last"]["step"] += 9
            if fault == "one_view":
                d["pending"]["right_exit"]["views"] = [1, 1]
            if fault == "unknown":
                d["pending"].clear()
        return q
    assert not evaluate(AdvanceTime(), sample)["extended"]


@pytest.mark.parametrize("fault", ["regression", "open"])
def test_even_a_fresh_exit_does_not_override_opposite_regression_or_an_open_grip(fault):
    def sample(k, ago):
        q = packet(k, left=None, milestone="left_exit" if ago < 40 else None)
        if ago <= 40:
            if fault == "regression":
                q["dressing"]["cuff_search"]["right"]["hem_minus_elbow_mm"] = -85
            else:
                q["gripper_close_command"] = [True, False]
        return q
    assert not evaluate(AdvanceTime(), sample)["extended"]
