"""Fresh measurements and failure recovery, on the CPU-only synthetic rig."""
import numpy as np
import pytest

from participant.score_first import continuous_entry, final_entry as mod
from test_advance_entry import observed, rig


def endpoint(reverse=False):
    b, old = rig(reverse=reverse)
    b.entry = e = mod.EndpointEntry(old.limbs[:, 0], old.limbs, old.front, old.geo,
                                    variant="advance-30", model=None)
    e._measure_arms = lambda obs, pos: b.arms
    return b, e


@pytest.mark.parametrize("reverse", (False, True))
def test_actual_jaws_and_a_fresh_half_second_required(reverse):
    b, e = endpoint(reverse)
    b.until("test", left=True, move=False)
    j = e.order[1]
    target = b.obs["controller_target"]
    start = target[j, 1]
    for _ in range(16):
        observed(b, move=False)
        a = e._act(b.obs)
        assert a[:, 8].all() and not a[e.order[0], :8].any()
        assert 0 <= a[j, 4]*.0605 <= .001601
        target[j, 1] += a[j, 4]*.0605
        assert not b.support.tests and not e.stages.wrists
    assert .012 < target[j, 1]-start <= .017001
    b.obs["base_pose_world"][j, 0] -= .006
    b.until("verify", left=True, right=True, sustained=True)
    a, c = [b.support.tests[k] for k in ("left", "right")]
    assert a["inward_mm"] == 6 and 5 <= c["inward_mm"] <= 10
    assert a["end"] <= c["start"] and a["jaw"] != c["jaw"]
    for _ in range(8):
        observed(b)
    b.step(left=True)
    for _ in range(10):
        observed(b)
        assert b.support.started is None and not e.stages.wrists
    assert observed(b) == "elbow" and e.stages.wrists["hold_intervals"] == 10


def test_three_stalled_probes_unwind_realign_and_switch():
    b, e = endpoint()
    events = []
    for _ in range(130):
        phase = observed(b, move=False)
        if e.age == 0:
            events.append((phase, e.reason))
        assert not b.support.tests and not e.stages.wrists
        if e.mode:
            break
    assert sum(p == "test_return" for p, _ in events) == 3
    assert ("align_lower", "lift_and_center") in events
    assert events[-1] == ("align_lower", "unload_lower_edge")
    assert np.linalg.norm(e.pos-e.goal) <= .010
    assert e.mode == 1 and not e.probe_failures


def test_no_testing_with_hidden_wrist_and_no_relief_without_cloth():
    b, e = endpoint()
    b.arms[1]["blue"] = None
    for _ in range(103):
        b.step(right=True, move=False)
        assert e.phase in ("advance_view", "recheck_hands")
    assert e.mode == 1 and not b.support.tests and not e.stages.wrists


def test_original_crossing_before_the_continuous_join():
    b, old = rig()
    args = old.limbs[:, 0], old.limbs, old.front, old.geo
    original = continuous_entry.ContinuousPractice(variant="advance-26", model=object())
    revised = mod.FinalPractice(variant="advance-32", model=object())
    with pytest.raises(ValueError):
        mod.FinalPractice(variant="advance-26", model=object())
    for p in (original, revised):
        p.model = None
        p.entry = p._new_entry(*args)
        assert type(p.entry) is continuous_entry.Crossing
        p.support.axis = b.support.axis
        p.support.depth.update = lambda obs, k: b.current
        p.support.depth.sides = [None, None]
    for k in range(15):
        b.current = dict(left=True, right=False, sustained=False)
        if k == 6:
            b.obs["base_pose_world"][1, 0] -= .006
        assert original(b.obs).tobytes() == revised(b.obs).tobytes()
        assert revised.tick == revised.support.step+1 == k+1
        assert original.support.tests == revised.support.tests
    assert set(revised.support.tests) == {"left"} and not revised.milestones()


def joined():
    b, old = endpoint()
    b.until("elbow", left=True, right=True, sustained=True)
    e = mod.PanelArc(old.limbs[:, 0], old.limbs, old.front, old.geo,
                     model=None, variant="advance-32")
    e.evidence = old.evidence
    e._measure_arms = old._measure_arms
    e.join(old, b.support, b.obs)
    assert e.stages is old.stages and e.tick == b.support.step and not e.retesting
    b.entry = e
    return b, e


def test_split_rolls_back_unloads_only_one_side_then_guides_blue_edge():
    b, e = joined()
    i = e.last_arm
    b.arms[i]["rim"] += .005
    observed(b)
    assert observed(b) == "advance_return" and e.reason == "blue_lag"
    b.until("advance_ease", left=True, right=True, sustained=True)
    assert e.feed == i and e.moving == (i,)
    assert e.goal[i, 2] > e.pos[i, 2] and not e.followed_strokes
    assert not e._act(b.obs)[e.order[1-i], :8].any()
    b.until("advance_draw", left=True, right=True, sustained=True)
    assert e.moving == (i,) and np.linalg.norm(e.goal-e.pos) < .010
    b.arms[i]["rim"] += .003
    b.arms[i]["blue"] += .003
    for _ in range(16):
        observed(b)
        if e.followed_strokes:
            break
    assert e.followed_strokes == 1 and not e.failures


@pytest.mark.parametrize("cause", ("timeout", "three"))
def test_stalled_panel_changes_side_with_closed_grips(cause):
    b, e = joined()
    i = e.last_arm
    e.pending_draw = None
    if cause == "timeout":
        e.tick += 100
    else:
        e.failures = 3
    e._stroke_pair(e.start_mm)
    assert e.line_index == 1 and e.feed == 1-i and e.moving == (1-i,)
    assert e.phase == "advance_ease" and e._act(b.obs)[:, 8].all()
    assert e.progress_step == e.tick


def test_gradual_yellow_only_gain_also_unloads_the_lagging_panel():
    b, e = joined()
    mm = e.start_mm.copy()
    mm[1] += [13, 3]
    e.pending_draw = None
    e._stroke_pair(mm)
    assert e.phase == "advance_ease" and e.feed == 1
    assert not e._act(b.obs)[e.order[0], :8].any()


@pytest.mark.parametrize("variant", ("advance-31", "advance-33"))
def test_regrasp_profiles_start_without_inherited_credit(variant):
    from participant.score_first.regrasp_entry import RegraspEntry

    _, old = rig()
    controller = mod.FinalPractice(model=object(), variant=variant)
    e = controller._new_entry(old.limbs[:, 0], old.limbs, old.front, old.geo, recheck=True)
    assert isinstance(e, RegraspEntry) and e.evidence is controller.evidence
    assert e.central == (variant == "advance-33")
    assert e.retesting and not any(e.tested) and not e.stages.wrists
    assert controller.summary()["variant"] == variant
