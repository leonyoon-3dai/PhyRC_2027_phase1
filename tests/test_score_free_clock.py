import pytest
from participant.score_first.free_clock import FreeClock
from participant.score_first.exit_focus import FreePreparation
from participant.score_first import wrist_stream, operator_host


def report(x, tip=False, **kw):
    free = dict(side="left", phase="thread", grasped=[True, True], closed=[True, True],
                progress=dict(alignment_mm=x, new_tip=tip, tip_views=[3, 4] if tip else []))
    free.update(kw)
    return dict(free_sleeve=free)


def test_paid_windows_are_independent():
    clock = FreeClock("left")
    for start in [1060, 1660]:
        clock.observe(start, report(30))
        clock.observe(start+40, report(19))
        out = clock.observe(start+60, report(16))
        assert out["extended"] and out["reason"] == "cuff_centering"
    assert clock.observe(2320, report(6)) is None
    assert clock.until == 2400


@pytest.mark.parametrize('fault',[dict(phase="travel"),dict(stalls=2),dict(grasped=[True,False]),
                                  dict(closed=[False,True]),dict(exit_confirmed=True)])
def test_no_credit_with_loss(fault):
    clock = FreeClock("left")
    clock.observe(1060, report(30))
    clock.observe(1090, report(20,**fault))
    assert not clock.observe(1120, report(10))["extended"]
    assert clock.until == 1200


def test_single_tip_observation_not_reused():
    clock = FreeClock("left")
    clock.observe(1100, report(None,True))
    assert clock.observe(1120, report(None,True))["extended"]
    clock.observe(1700, report(None,True))
    assert not clock.observe(1720, report(None,True))["extended"]
    with pytest.raises(ValueError):
        clock.observe(1720, report(None))


@pytest.mark.parametrize("side",("left","right"))
def test_variant_separate_from_single_grip(side):
    variant = "free-"+side
    assert variant in wrist_stream.FOCUS and variant not in wrist_stream.PAIRED
    assert wrist_stream.horizon(variant) == 2400
    class Progress:
        reference = None
    progress = Progress()
    wrist_stream.configure_advance(progress, variant)
    assert callable(progress.dressing_factory)
    assert "CLOSED" in wrist_stream.briefing("recheck",side,variant)
    assert "BOTH" in wrist_stream.briefing("advance",side,variant)
    assert FreePreparation._limits(None,side) == (-120,-170)
    schema = operator_host.schema_for(dict(dressing=dict(allowed=["regrasp"],release_options=[])))
    assert schema['properties']['stage']['enum']==["regrasp"]
