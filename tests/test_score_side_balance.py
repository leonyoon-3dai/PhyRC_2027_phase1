"""Synthetic public decision intervals in millimetres and 20 Hz steps."""
import json

import pytest

from participant.score_first.side_balance import SideBalance


def packet(start=None, end=None, *, left=-70, right=-5, l=None, r=None, mirror=False):
    def motion(extra):
        return dict(dict(jaw_dx_mm=0, jaw_mm=0, blue_dx_mm=0, hem_mm=0, low_mm=0), **(extra or {}))
    if mirror:
        left, right, l, r = right, left, r, l
    response = {}
    if start is not None:
        response["since_decision"] = dict(start=start, end=end, left=motion(l), right=motion(r))
    return dict(left=dict(hem_minus_elbow_mm=left), right=dict(hem_minus_elbow_mm=right), response=response)


@pytest.mark.parametrize("mirror,cap,focus", [(False, "right", "left"), (True, "left", "right")])
def test_sustained_improvement_is_required_and_a_trial_is_not_repeated(mirror, cap, focus):
    b = SideBalance()
    first = b.observe(0, packet(mirror=mirror))
    assert first["cap"] == cap and first["focus"] == focus and first["baseline_mm"] == -70
    q = packet(0, 8, left=-55, right=-15, l={"hem_mm": 15}, r={"hem_mm": -10, "low_mm": -10}, mirror=mirror)
    assert b.observe(8, q)["phase"] == "hold"
    assert b.observe(17, packet(8, 17, left=-55, right=-15, mirror=mirror))["held_steps"] == 9
    trial = b.observe(18, packet(17, 18, left=-55, right=-15, mirror=mirror))
    assert trial["trial"] and trial["held_steps"] == 10 and trial["gain_mm"] == 15
    assert b.observe(18, {}) == trial
    trial["stall"]["left"] = "mutated"
    assert b.observe(18, {})["stall"] == {}
    assert not b.observe(29, packet(18, 29, left=-55, right=-15, mirror=mirror))["trial"]


def test_occlusion_does_not_unlock_or_lose_cap():
    b = SideBalance()
    view = packet(left=28.3, right=-5.9)
    view["left"]["hem_range_mm"] = 104.1
    view["right"]["hem_range_mm"] = 9.3
    cue = b.observe(2160, view, supported=False)
    assert cue["cap"] == "right" and cue["baseline_mm"] is None
    assert cue["phase"] == "recover" and "fold" in cue["guidance"]
    assert b.observe(2170, {})["cap"] == "right"
    b.observe(2180, packet(2170, 2180), supported=False)
    b.observe(2190, packet(2180, 2190, left=-50), supported=False)
    assert not b.observe(2200, packet(2190, 2200, left=-50), supported=False)["trial"]
    assert b.observe(2210, packet(2200, 2210, left=-50))["held_steps"] == 0
    assert b.observe(2220, packet(2210, 2220, left=-50))["trial"]


@pytest.mark.parametrize("fault", ["loss", "missing", "stale", "low", "lead", "flip", "short", "nan"])
def test_uncertainty_breaks_the_hold_and_preserves_the_original_switch(fault):
    b = SideBalance()
    b.observe(0, packet())
    b.observe(8, packet(0, 8, left=-55, l={"hem_mm": 15}))
    q = packet(8, 18, left=-55)
    if fault == "missing":
        q = {"side": "right"}
    elif fault == "stale":
        q["response"]["since_decision"]["start"] = 0
    elif fault == "low":
        q["response"]["since_decision"]["left"]["low_mm"] = -1
    elif fault == "lead":
        q["response"]["since_decision"]["right"]["low_mm"] = -10.1
    elif fault == "flip":
        q = packet(8, 18, left=25, right=-60)
    elif fault == "short":
        q = packet(8, 18, left=-55.1)
    elif fault == "nan":
        q = packet(8, 18, left=float("nan"))
    cue = b.observe(18, q, supported=fault != "loss")
    json.dumps(cue, allow_nan=False)
    assert cue["held_steps"] == 0 and not cue["trial"] and cue["cap"] == "right"
    assert cue["baseline_mm"] == -70
    assert not b.observe(23, packet(18, 23, left=-55))["trial"]


def test_lateral_weak_response_is_separate_from_missing_blue_and_undertravel():
    b = SideBalance()
    b.observe(0, packet())
    m = dict(jaw_dx_mm=-6, jaw_mm=8, blue_dx_mm=2.9, hem_mm=-3.9)
    q = packet(0, 8, r=m)
    assert not b.observe(8, q)["stall"]
    assert not b.observe(8, q)["stall"]
    cue = b.observe(16, packet(8, 16, r=m))
    assert cue["stall"] == {"right": "weak lateral cloth response"}
    m.update(blue_dx_mm=None)
    assert b.observe(24, packet(16, 24, r=m))["stall"] == {"right": "jaw travel with little hem change"}
    m.update(jaw_mm=1.8, jaw_dx_mm=1)
    assert not b.observe(32, packet(24, 32, r=m))["stall"]


def test_ignore_stale_probe_and_protect_opposite_hem():
    b = SideBalance()
    assert b.observe(0, {})["phase"] == "review"
    b.observe(8, packet(0, 8))
    q = packet(8, 16, l={"other_low_mm": -15.1})
    q["response"]["last_probe"] = dict(start=0, end=8, side="left", low_mm=-40)
    cue = b.observe(16, q)
    assert cue["phase"] == "protect" and cue["retreat"] == {"right": 15.1}
    assert "Keep both grips closed" in cue["guidance"]
    with pytest.raises(ValueError):
        b.observe(15, {})


def test_restarted_window_is_a_visibility_gap_even_at_valid_endpoints():
    b = SideBalance()
    assert b.observe(0, dict(packet(left=10, right=-40), samples=1))["cap"] is None
    b.observe(8, dict(packet(0, 8), samples=3))
    b.observe(16, dict(packet(8, 16, left=-55), samples=5))
    q = b.observe(26, dict(packet(16, 26, left=-55), samples=3))
    assert q["phase"] == "review" and not q["trial"] and q["cap"] == "right"


def test_noisy_apparent_lead_does_not_switch_and_unconfirmed_stages_do_not_advance():
    b = SideBalance()
    assert b.observe(0, packet(left=-55, right=-30))["phase"] == "approach"
    assert b.observe(10, packet(0, 10, left=10, right=-20))["cap"] is None
    assert b.observe(20, packet(10, 20, left=-50, right=-10))["cap"] == "right"
    assert b.observe(30, packet(20, 30, left=-50, right=-10))["baseline_mm"] == -50
    for step in (40, 50, 60):
        q = b.observe(step, packet(left=-30))
        assert not q["trial"] and q["phase"] == "review" and q["cap"] == "right"
