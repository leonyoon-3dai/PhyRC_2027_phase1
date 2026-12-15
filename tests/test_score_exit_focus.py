"""No live actor, simulator, slot or archived report is needed for these tests."""
from copy import deepcopy
import json
from types import SimpleNamespace

import numpy as np
import pytest

from participant.score_first import cuff_window, operator_host
from participant.score_first.exit_focus import FocusDressing, VARIANTS, briefing
from test_score_operator_progress import choice, observation, report


@pytest.fixture
def build(monkeypatch):
    def scene(variant="exit-left"):
        obs = observation()
        p = SimpleNamespace(reference=obs, closed=True, tests=dict(left={}, right={}), lead="left",
                            started=0, step=0, current=dict(left=False, right=False, sustained=False))
        visible = dict(cloth=[1, 2, 3, 4], R0=[1, 3], R1=[2, 4], left_elbow=[1, 3],
                       right_elbow=[2, 4], left_hand=[1, 3], right_hand=[2, 4])
        # Either fist can be hidden well after the original bilateral wrist check.
        data = SimpleNamespace(hem=[-49., -75.], blue=[-33., -124.], fist=[37., np.nan],
                               jaw=[0., 0.], current=True)
        if variant == "exit-right":
            data.hem, data.blue = [-60., -20.], [-113., -55.]
        monkeypatch.setattr(cuff_window, "_arms", lambda ref: [(None, None, .3, .1)]*2)

        def measure(frame, arms, *, response=False):
            if response:
                return np.array([[300+h if data.current else np.nan, x, jaw, 0., 0.]
                                 for h, x, jaw in zip(data.hem, data.fist, data.jaw)])
            return np.array([data.hem, data.blue, data.fist]).T

        monkeypatch.setattr(cuff_window, "_measure", measure)
        tracker = FocusDressing(p, variant)

        def tick(end):
            while p.step < end:
                p.step += 1
                assert tracker.observe(obs, p.step)
            return tracker.packet(visible)

        def send(stage="sleeve", *, lead="left", grip=(0, 0), **changes):
            r = report(**(dict(left_views=[1, 3], right_views=[2, 4], left_elbow="short",
                               right_elbow="short", left_exit="unknown", right_exit="unknown", front="unknown") | changes))
            decision = choice(stage, r, lead=lead, grip=grip)
            before = deepcopy(decision)
            tracker.command(decision, obs, p.step, visible)
            assert decision == before

        return SimpleNamespace(p=p, obs=obs, views=visible, data=data, tracker=tracker, tick=tick, send=send)

    return scene


@pytest.mark.parametrize("variant,side,phase", [("exit-left", "left", "align"),
                                                 ("exit-right", "right", "expose")])
def test_current_arms_allow_only_assigned_search_without_prior_reports(build, variant, side, phase):
    s = build(variant)
    assert "sleeve" not in s.tick(8)["allowed"]
    packet = s.tick(10)
    cuff = packet["cuff_search"]
    assert cuff["target"] == cuff["side"] == cuff["exit_focus"]["side"] == side
    assert cuff["exit_focus"]["phase"] == phase
    assert cuff["exit_focus"]["evidence"][side]["hem_minus_elbow_mm"] < -10
    assert not packet["confirmed"] and not packet["pending"] and not packet["release_options"]
    assert packet["allowed"] == ["review", "recover", "elbow", "sleeve"]
    assert packet["allowed"] == operator_host.schema_for({"dressing": packet})["properties"]["stage"]["enum"]
    assert json.dumps(packet, allow_nan=False) == json.dumps(s.tick(10), allow_nan=False)
    s.send()
    assert not s.tracker.confirmed and s.p.lead == "left"
    assert s.tracker.last_probe == (side, 10)


@pytest.mark.parametrize("problem", ["missing_test", "not_started", "closed", "one_cam", "jaw_hidden",
                                     "missing_boundary", "no_blue", "uncertain", "far", "gap", "stale"])
def test_stale_or_unreliable_evidence_on_either_arm_disables_search(build, problem):
    s = build()
    assert "sleeve" in s.tick(9)["allowed"]
    if problem == "missing_test":
        del s.p.tests["right"]
    elif problem == "not_started":
        s.p.started = None
    elif problem == "closed":
        s.p.closed = False
    elif problem == "one_cam":
        s.views["right_elbow"] = [2, 2]
    elif problem == "jaw_hidden":
        s.views["R0"] = []
    elif problem == "missing_boundary":
        s.data.current = False
    elif problem == "no_blue":
        s.data.blue[1] = np.nan
    elif problem == "uncertain":
        s.data.hem[1] += 60
    elif problem == "far":
        s.data.hem[0] = -190.
    elif problem == "gap":
        s.p.step = 12
    elif problem == "stale":
        s.p.step = 10
    packet = s.tick(13 if problem == "gap" else 10)
    assert "sleeve" not in packet["allowed"]
    assert packet["cuff_search"]["target"] is None
    with pytest.raises(ValueError):
        s.send()


@pytest.mark.parametrize("variant", VARIANTS)
def test_exit_requires_two_cited_hand_views_twice_and_only_for_assigned_side(build, variant):
    s = build(variant)
    d = s.tracker
    side = d.focus
    hand = side+"_hand"
    key = side+"_exit"
    both = dict(left_exit="through", right_exit="through")
    hand_views = s.views[hand]
    s.views[hand] = hand_views[:1]
    for step in (9, 13):
        s.tick(step)
        s.send(**both)
    assert not any(k.endswith("_exit") for k in d.pending)
    s.views[hand] = hand_views
    s.tick(17)
    s.send(**both)
    assert key in d.pending and key not in d.confirmed
    s.tick(21)
    s.send()
    assert key not in d.pending
    for step in (25, 29):
        s.tick(step)
        s.send(**both)
    packet = s.tick(33)
    assert set(packet["confirmed"]) == {key}
    assert [r["step"] for r in packet["confirmed"][key]] == [25, 29]
    assert packet["allowed"] == ["review", "recover"] and not packet["release_options"]
    assert packet["cuff_search"]["exit_focus"]["phase"] == "verify"
    assert packet["cuff_search"]["target"] is None
    with pytest.raises(ValueError):
        s.send()
    s.send("review", **{key: "inside"})
    assert key not in d.confirmed


def test_confirmed_elbows_do_not_override_absent_cue_or_enable_other_stages(build):
    s = build()
    s.data.blue[0] = np.nan
    for step in (10, 15):
        s.tick(step)
        s.send("review", left_elbow="past", right_elbow="past")
    packet = s.tick(20)
    assert {"left_elbow", "right_elbow"} <= packet["confirmed"].keys()
    assert packet["allowed"] == ["review", "recover", "elbow"]


def test_grips_fixed_lead_and_current_views_checked_before_dispatch(build):
    s = build("exit-right")
    s.tick(9)
    with pytest.raises(ValueError, match="lead"):
        s.send(lead="right")
    with pytest.raises(ValueError, match="closed"):
        s.send(grip=(-1, 0))
    with pytest.raises(ValueError, match="closed"):
        s.send("review", release="R1")
    s.views["R1"] = [2]
    with pytest.raises(ValueError, match="Unavailable"):
        s.send()
    assert s.tracker.last_probe is None
    s.obs["gripper_close_command"][1] = False
    assert not s.tracker.observe(s.obs, 10)
    assert "sleeve" not in s.tracker.allowed()


def test_probe_response_and_retreat_advice_do_not_change_dispatch(build):
    s = build("exit-right")
    s.tick(10)
    s.send()
    s.data.jaw[1] += 8
    cuff = s.tick(20)["cuff_search"]
    assert cuff["exit_focus"]["phase"] == "stall"
    assert cuff["response"]["last_probe"]["side"] == "right"
    assert cuff["response"]["last_probe"]["jaw_mm"] == 8
    s.send()
    s.data.hem[0] -= 12
    cuff = s.tick(30)["cuff_search"]
    assert cuff["exit_focus"]["phase"] == "protect"
    assert cuff["response"]["last_probe"]["other_low_mm"] == -12
    assert not s.tracker.confirmed


def test_briefing_and_variant_scope(build):
    for v in VARIANTS:
        text = briefing(v)
        assert "takes precedence over pocket" in text and "lead" in text
        assert f"wearer's {v.removeprefix('exit-')} fist" in text
    with pytest.raises(ValueError):
        build("unassigned")
    with pytest.raises(ValueError):
        briefing("cuff-balance")
