import pytest

from participant.score_first.free_clock import BandClock, FreeClock, valid_duration
from participant.score_first.elbow_resume import ElbowResume


def packet(step, *, improvement=False, visible=False, occluded=False, switched=True):
    gain = max(step-400, 0) * .13 if improvement else 0
    return dict(free_sleeve=dict(
        side="left", phase="thread", grasped=[True, True], closed=[True, True],
        arms={"left": {"rim_mm": -100+gain, "blue_mm": -125+gain}},
        band={"switch": "stalled" if switched and step % 100 == 0 else None},
        geometry={"clear": [] if occluded else [2, 3]},
        progress={"alignment_mm": None if occluded else 17, "tip_views": [1, 4] if visible else [],
                  "jaw_motion_mm": 5, "blue_shift_mm": None if occluded else 1.1}))


def test_only_band_cut_with_no_gain_after_new_method():
    for clock in (FreeClock("left"), BandClock("left")):
        for step in range(0, 520, 10):
            assert clock.observe(step, packet(step)) is None
        result = clock.observe(520, packet(520))
        if type(clock) is BandClock:
            assert result["reason"] == "stalled_after_reassessment"
            assert clock.until == 600 and result["after_s"] == 30
            assert clock.observe(600, packet(600)) is None
        else:
            assert result is None and clock.until == 1200


@pytest.mark.parametrize("kwargs", [dict(improvement=True), dict(visible=True),
                                    dict(occluded=True), dict(switched=False)])
def test_public_progress_or_uncertain_stall_keeps_time(kwargs):
    clock = BandClock("left")
    for step in range(0, 521, 10):
        assert clock.observe(step, packet(step, **kwargs)) is None
    assert clock.until == 1200


def test_second_check_and_latched_exit():
    for exit_seen in (False, True):
        clock = BandClock("left")
        for step in range(0, 821, 10):
            s = packet(step, visible=step <= 520)
            s["free_sleeve"]["exit_confirmed"] = exit_seen and step == 200
            result = clock.observe(step, s)
        if exit_seen:
            assert not result and clock.until == 1200
        else:
            assert clock.until == 900 and result["after_s"] == 45


def test_extended_still_needs_new_progress():
    clock = BandClock("left")
    for step in range(0, 1121, 10):
        s = packet(step, switched=False, visible=step >= 1110)
        s["free_sleeve"]["progress"]["new_tip"] = step == 1120
        result = clock.observe(step, s)
    assert result["extended"] and clock.until == 1800
    assert clock.observe(1130, packet(1130)) is None


def test_changing_clock_does_not_reclassify_existing_exercises():
    inputs = dict(prefix=[None]*20, first_elbow=8)
    for variant in ("band-left", "band-right", "free-left", "pair-right", "exit-left"):
        meta = dict(mode="advance", variant=variant, prefix_steps=20, limit=2820)
        clock = ElbowResume(meta, inputs).clock
        assert isinstance(clock, BandClock) == variant.startswith("band-")
        assert all(valid_duration(variant, n) for n in (1200, 1800, 2400))
        for n in (600, 900):
            assert valid_duration(variant, n) == variant.startswith("band-")
        assert not valid_duration(variant, 601)
