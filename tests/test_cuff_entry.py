"""CPU-only checks with observed wrist motion and two independent cloth depths."""
import numpy as np
import pytest

from participant.score_first import cuff_entry as cuff, advance_entry, policy
from test_advance_entry import observed, rig as basic_rig
from test_measured_trial import model_input
from test_submission_entry import setup
from participant.score_first.wrist_mlp import WristMLP


def rig(number, *, reverse=False, shallow=False):
    b, old = basic_rig(reverse=reverse)
    b.entry = e = cuff.CuffEntry(old.limbs[:, 0], old.limbs, old.front, policy,
                                 variant=f"advance-{number:02d}", model=None, recheck=True)
    e._measure_arms = lambda obs, pos: b.arms
    i = number % 2
    if not shallow:
        b.arms[i].update(rim=e.wrist[i]+.084, blue=e.wrist[i]+.052)
    b.arms[1-i].update(rim=e.wrist[1-i]+.033, blue=e.wrist[1-i]+.024)
    return b, e


def to_sleeve(number, reverse=False):
    b, e = rig(number, reverse=reverse)
    for _ in range(90):
        if observed(b) == "advance_sleeve":
            break
        if not e.stages.wrists:
            assert e.cuff_tries == 0 and b.support.started is None
    assert e.phase == "advance_sleeve" and e.cuff_tries == 1
    return b, e


@pytest.mark.parametrize("number", range(14, 22))
@pytest.mark.parametrize("reverse", [True, False])
def test_early_alignment_requires_tested_wrists_and_one_covered_arm(number, reverse):
    b, e = to_sleeve(number, reverse)
    i = number % 2
    first, second = [b.support.tests[name] for name in ("left", "right")]
    assert first["jaw"] != second["jaw"] and second["start"] >= first["end"]
    assert all(5 <= t["inward_mm"] <= 10 for t in (first, second))
    assert b.support.started == second["end"]+10
    assert e.tick >= b.support.started+12 and e.drew_target and e.stages.wrists
    assert not e.stages.ready and e.first_elbows is None and not e.checkpoints
    assert e.moving == (i,) and e.last_cuff == e.cuff_profile.route
    np.testing.assert_array_equal(e.pos[1-i], e.goal[1-i])
    assert .002 < np.linalg.norm(e.goal[i]-e.pos[i]) <= .015
    action = e._act(b.obs)
    assert action[:, 8].all() and not action[e.order[1-i], :8].any()


@pytest.mark.parametrize("case", ["shallow", "occluded", "unstable", "other", "no_travel"])
def test_no_adjustment_on_unconfirmed_readings_or_motion(case):
    b, e = rig(15, shallow=True)
    for tick in range(100):
        if case != "shallow":
            b.arms[1].update(rim=e.wrist[1]+.088, blue=e.wrist[1]+.050)
        if case == "occluded" and tick % 9 == 0:
            b.arms[1]["flank"] = None
        elif case == "unstable":
            b.arms[1]["flank"] = (.017 if tick % 2 else -.018)
        else:
            b.arms[1]["flank"] = .009
        if case == "other":
            b.arms[0]["blue"] = e.wrist[0]+.005
        observed(b, move=case != "no_travel")
        assert not e.cuff_tries
    if case == "no_travel":
        assert not e.stages.wrists and not b.support.tests


@pytest.mark.parametrize("case", ["edge", "retreat", "missing", "unchanged"])
def test_attempt_redirects_on_missing_grip_opposite_retreat_or_no_motion(case):
    b, e = to_sleeve(14)
    start = e.pos.copy()
    if case == "edge":
        b.arms[0]["flank"] = None
    if case == "retreat":
        b.arms[1]["blue"] -= .004
    if case == "missing":
        b.arms[0]["grip"] = False
    for _ in range(16):
        if observed(b) == "advance_return":
            break
        assert case == "unchanged"
    assert e.phase == "advance_return" and e.cuff_stalls == 1
    np.testing.assert_array_equal(e.goal, start)
    assert not e.first_elbows and e.pending_draw is None


def test_pair_of_failed_routes_locks_out_repeat_until_new_panel_travel():
    b, e = to_sleeve(14)
    attempts = {e.last_cuff}
    for _ in range(225):
        observed(b)
        attempts.add(e.last_cuff)
    assert e.cuff_stalls == e.cuff_tries == len(attempts) == 2
    assert e.rearm_blue is not None
    b.arms[0]["blue"] += .006
    for _ in range(100):
        observed(b)
        if e.cuff_tries == 3:
            break
    assert e.cuff_tries == 3 and e.last_cuff not in attempts
    assert not e.stages.ready


def test_distinct_corrections_and_no_interruption_of_moving_blue_panel():
    vectors = set()
    for n in range(14, 22, 2):
        b, e = to_sleeve(n)
        vectors.add(tuple(e.goal[0]-e.pos[0]))
        # After a fresh window with 6 mm of advance do not divert into
        # another correction even while the lead side is already covered.
        for t in range(13):
            b.arms[0]["blue"] += .0005
            e.tick += 1
            mm = e._read(b.obs)
        assert e._plateau(mm) is None
    assert len(vectors) == 4


def test_new_loaders_preserve_full_start_and_clear_all_practice_evidence(tmp_path):
    model = WristMLP.load(model_input(tmp_path, "mlp"))
    old = advance_entry.AdvancePolicy(model=model, variant="advance-05")
    new = cuff.CuffPolicy(model=model, variant="advance-14")
    a, b = setup(old), setup(new)
    for _ in range(600):
        phase = a.step()
        assert b.step() == phase
        np.testing.assert_array_equal(a.action, b.action)
        if phase == "bridge_left":
            break
    assert phase == "bridge_left" and isinstance(new.entry, cuff.CuffEntry)
    assert not new.entry.retesting and not hasattr(new, "restore")
    assert new.entry.evidence is new.evidence and new.summary()["variant"] == "advance-14"
    agent = cuff.CuffPractice(model=model, variant="advance-15")
    with pytest.raises(ValueError, match="Practice reset"):
        agent({})
    assert not agent.summary()["dual_s"] and not agent.milestones()
    with pytest.raises(ValueError):
        cuff.CuffPolicy(model=model, variant="advance-13")
