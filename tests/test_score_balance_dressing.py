"""Public dressing packets with synthetic two-view arm measurements."""
from types import SimpleNamespace
import json

import numpy as np
import pytest

from participant.score_first import cuff_window
from participant.score_first.balance_dressing import BalanceDressing
from test_score_operator_progress import choice, observation, report


@pytest.fixture
def scene(monkeypatch):
    obs = observation()
    view = dict(cloth=[1, 2, 3, 4], R0=[1, 3], R1=[2, 4], left_elbow=[1, 3],
                right_elbow=[2, 4], left_hand=[], right_hand=[])
    p = SimpleNamespace(reference=obs, closed=True, tests=dict(left={}, right={}), started=0,
                        current=dict(left=False, right=True, sustained=False), step=0)
    data = SimpleNamespace(hem=[-80., -5.], blue=[-80., -40.], jaw=[0., 0.], current=True)
    monkeypatch.setattr(cuff_window, "_arms", lambda ref: [(None, None, .3, .1)]*2)

    def measure(frame, arms, *, response=False):
        if response:
            return np.array([[300+h if data.current else np.nan, np.nan, x, 0, 0]
                             for h, x in zip(data.hem, data.jaw)])
        return np.array([[h, b, np.nan] for h, b in zip(data.hem, data.blue)])
    monkeypatch.setattr(cuff_window, "_measure", measure)
    d = BalanceDressing(p)

    def tick(end):
        while p.step < end:
            p.step += 1
            assert d.observe(obs, p.step)
        return d.packet(view)

    def record():
        r = report(left_views=[1, 3], right_views=[2, 4], left_elbow="short", right_elbow="short")
        d.command(choice("review", r), obs, p.step, view)
    return SimpleNamespace(p=p, view=view, data=data, d=d, tick=tick, record=record)


@pytest.mark.parametrize("hems,cap,focus", [
    ([-80., -5.], "right", "left"), ([-10., -55.], "left", "right"),
    ([-40., -65.], None, "right"), ([-65., -40.], None, "left")])
def test_deep_occlusion_local_advice_cannot_certify_support_or_unlock_a_stage(scene, hems, cap, focus):
    scene.data.hem = hems
    packet = scene.tick(10)
    q = packet["cuff_search"]["balance"]
    assert (q["phase"], q["cap"], q["focus"]) == ("local_probe", cap, focus)
    assert q["guidance"].startswith("First confirm") and "two live views" in q["guidance"]
    assert "No draw" in q["guidance"] and not q["trial"]
    assert not packet["release_options"] and not packet["confirmed"]
    assert packet["allowed"] == ["review", "recover", "elbow"]
    assert json.dumps(packet, allow_nan=False) == json.dumps(scene.tick(10), allow_nan=False)


@pytest.mark.parametrize("problem", ["open", "missed_test", "early", "views", "few", "bad_blue",
                                    "missing_hem", "noisy", "stale", "close_gap"])
def test_uncertain_or_ineligible_measurements_keep_recovery_guidance(scene, problem):
    if problem == "open":
        scene.p.closed = False
    elif problem == "missed_test":
        del scene.p.tests["left"]
    elif problem == "early":
        scene.p.started = None
    elif problem == "views":
        scene.view["R0"] = [1, 1]
    elif problem == "bad_blue":
        scene.data.blue[0] = np.nan
    elif problem == "missing_hem":
        scene.data.current = False
    elif problem == "noisy":
        scene.tick(6)
        scene.data.hem[0] = -120.
    elif problem == "stale":
        scene.tick(9)
        scene.d._recent.clear()
    elif problem == "close_gap":
        scene.data.hem = [-32., -35.]
    q = scene.tick(6 if problem == "few" else 10)["cuff_search"]["balance"]
    assert q["phase"] == "recover" and not q["trial"]


def test_protect_and_change_strategy_before_another_local_probe(scene):
    scene.tick(10)
    scene.record()
    scene.data.jaw[0] += 8
    scene.tick(20)
    scene.record()
    scene.data.jaw[0] += 8
    assert scene.tick(30)["cuff_search"]["balance"]["phase"] == "stall"
    scene.record()
    scene.data.hem[1] -= 12
    q = scene.tick(40)["cuff_search"]["balance"]
    assert q["phase"] == "protect" and q["retreat"]["right"] == 12 and not q["trial"]


def test_strict_bilateral_trial_clock_starts_only_after_reacquisition(scene):
    scene.tick(10)
    scene.record()
    scene.data.hem[0] += 20
    for step in (20, 30):
        q = scene.tick(step)["cuff_search"]["balance"]
        assert q["phase"] == "local_probe" and not q["trial"] and q["held_steps"] == 0
        scene.record()
    scene.p.current.update(left=True)
    assert scene.tick(40)["cuff_search"]["balance"]["phase"] == "local_probe"
    scene.record()
    scene.p.current.update(sustained=True)
    assert scene.tick(50)["cuff_search"]["balance"]["phase"] == "hold"
    scene.record()
    assert scene.tick(60)["cuff_search"]["balance"]["trial"] is True
