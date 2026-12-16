"""Offline checks with the live public packet structure and synthetic observations."""
from copy import deepcopy
import json

import pytest

from participant.score_first.sleeve_time import SleeveTime
from test_score_exit_focus import build  # noqa: F401


@pytest.mark.parametrize("side,i", [("left", 0), ("right", 1)])
def test_real_focus_packets_allow_two_fresh_gains_then_stop(build, side, i):
    clock = SleeveTime(side)
    assert clock.until == 1200
    for check in (1120, 1720):
        scene = build("exit-"+side)
        scene.p.step = check-60
        for n in range(-1, 5):
            step = check-40+10*n
            scene.data.jaw[i] += 6
            scene.data.fist[i] = (37-6*n)*(-1 if i else 1)
            state = dict(dressing=scene.tick(step))
            original = deepcopy(state)
            event = clock.observe(step, state)
            assert state == original
            assert clock.observe(step, state) is None
            if step < check:
                assert event is None
                scene.send()
        assert event["reason"] == "cuff_centering" and event["side"] == side
        assert event["extended"] and clock.until == check+680
        assert event["after_s"]-event["before_s"] == 30
        json.dumps(event, allow_nan=False)
    for k in (2320, 2400):
        assert clock.observe(k, {}) is None
    assert clock.until == 2400


def packet(step, x, *, tip=False):
    geometry = {side: dict(views=[1, 2], hem_minus_elbow_mm=-55, blue_minus_elbow_mm=-80)
                for side in ("left", "right")}
    row = dict(centering_mm=6 if x is not None else None, low_mm=0, other_low_mm=-2, jaw_mm=8)
    response = dict(fist_blue_x_mm=dict(left=x), since_decision=dict(start=step+90, end=step+100, left=row))
    cue = dict(side="left", phase="align" if x is not None else "expose", evidence=geometry)
    last = dict(step=step+90, report=dict(left_exit="tip" if tip else "inside", left_views=[1, 2]))
    return dict(dressing=dict(allowed=["review", "recover", "sleeve"], confirmed={}, last=last,
                              visible=dict(cloth=[1, 2, 4], left_hand=[1, 2]),
                              cuff_search=dict(response=response, exit_focus=cue)))


@pytest.mark.parametrize("fault", [
    "missing", "wrong_side", "hidden_support", "loss", "stale", "stall", "protect", "retreat",
    "partial", "weak", "jump", "worse", "no_change", "old", "confirmed", "inactive", "absent_x"])
def test_unsafe_or_unproductive_motion_does_not_earn_time(fault):
    clock = SleeveTime("left")
    for i, step in enumerate(range(1084, 1125, 10)):
        x = 35-6*i
        if fault == "no_change":
            x = 35
        if fault == "worse":
            x = 10+6*i
        if fault == "old":
            x = 35 if i == 0 else 15
        state = packet(step, x)
        d = state["dressing"]
        c = d["cuff_search"]
        cue = c["exit_focus"]
        interval = c["response"]["since_decision"]
        if fault == "old" and i >= 2:
            interval["left"]["centering_mm"] = 0
        if i == 3:
            if fault == "missing":
                del c["exit_focus"]
            elif fault == "wrong_side":
                cue["side"] = "right"
            elif fault == "hidden_support":
                cue["evidence"]["right"]["views"] = [1, 1]
            elif fault == "loss":
                cue["evidence"] = None
            elif fault == "stale":
                interval["start"] -= 10
            elif fault in ("stall", "protect"):
                cue["phase"] = fault
            elif fault == "retreat":
                interval["left"]["other_low_mm"] = -10
            elif fault == "partial":
                interval["left"]["low_mm"] = None
            elif fault == "weak":
                interval["left"]["weak_blue"] = True
            elif fault == "jump":
                cue["evidence"]["left"]["hem_minus_elbow_mm"] -= 31
            elif fault == "confirmed":
                cue["phase"] = "verify"
                d["confirmed"]["left_exit"] = []
            elif fault == "inactive":
                d["allowed"] = ["review"]
            elif fault == "absent_x":
                c["response"]["fist_blue_x_mm"]["left"] = None
        event = clock.observe(step, state)
        if step < 1120:
            assert event is None
    assert not event["extended"] and event["after_s"] == 60
    assert clock.observe(1200, packet(1200, 0)) is None and clock.until == 1200


@pytest.mark.parametrize("problem", [None, "uncited", "not_visible", "old", "single", "other_side"])
def test_new_tip_requires_two_distinct_live_view_reports_and_cannot_earn_twice(problem):
    clock = SleeveTime("left")
    for k in range(1050, 1121, 10):
        tip = problem == "old" or k >= (1120 if problem == "single" else 1110)
        state = packet(k, None, tip=tip)
        d = state["dressing"]
        if problem == "uncited":
            d["last"]["report"]["left_views"] = [1, 1]
        if problem == "not_visible":
            d["visible"]["left_hand"] = [1]
        if problem == "other_side":
            d["last"]["report"].update(right_exit="tip", left_exit="unknown")
        event = clock.observe(k, state)
    assert event["extended"] is (problem is None)
    if problem is None:
        assert event["reason"] == "new_visible_tip"
        for k in range(1130, 1721, 10):
            event = clock.observe(k, packet(k, None, tip=True))
        assert not event["extended"] and clock.until == 1800


def test_invalid_arm_or_clock_and_insufficient_data():
    with pytest.raises(ValueError):
        SleeveTime("R1")
    c = SleeveTime("left")
    c.observe(10, {})
    with pytest.raises(ValueError):
        c.observe(9, {})
    assert not c.observe(1120, packet(1120, 5))["extended"]


@pytest.mark.parametrize('fault', ['protect_first', 'frozen', None])
def test_handoff_requires_new_stable_alignment_without_refilling_time(fault):
    clock = SleeveTime('right')
    clock.observe(1000, dict(dressing=dict(confirmed=dict(right_exit=[{}, {}]))))
    clock.retarget('left')
    assert clock.until == 1200
    for i, step in enumerate(range(1080, 1121, 10)):
        state = packet(step, 35-6*i)
        if fault and i == 2:
            state['dressing']['cuff_search']['pair'] = {fault: True}
        review = clock.observe(step, state)
    assert review['reason'] == ('protect' if fault else 'cuff_centering')
    assert clock.until == (1200 if fault else 1800)
