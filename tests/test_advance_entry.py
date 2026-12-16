"""CPU-only checks of public evidence, integrated jaw motion and colour response."""
import json

import numpy as np
import pytest

from participant.score_first import advance_entry as mod, policy, tip_sections, trajectory_refs
from participant.score_first.approach_sim import _proof
from participant.score_first.entry_carry import CarryEntry
from participant.score_first.recovery_entry import RecoveryPolicy
from participant.score_first.wrist_mlp import WristMLP
from test_measured_trial import model_input
from test_offline_entry import Bench
from test_submission_entry import setup


def rig(index=0, reverse=False):
    b = Bench(reverse)
    old = b.entry
    b.entry = e = mod.AdvanceEntry(old.limbs[:, 0], old.limbs, old.front, policy,
                                   variant=mod.VARIANTS[index], model=None, recheck=True)
    offsets = np.array([[.058, -.088, -.160], [.046, -.106, -.038]])
    for i in range(2):
        j = 1-i if reverse else i
        base = b.obs["base_pose_world"][j]
        grasp = b.obs["grasp_pose_base"][j]
        base[:3] = e.origin+e.tip[i]+offsets[i]-policy.rot(base) @ grasp[:3]
    b.arms = [dict(grip=True, band=False, rim=.151, blue=.122, flank=-.010),
              dict(grip=True, band=False, rim=.099, blue=.091, flank=.009)]
    e._measure_arms = lambda obs, pos: b.arms
    return b, e


def observed(b, *, move=True):
    return b.step(left=True, right=True, sustained=True, move=move)


def qualified(index=0, reverse=False):
    b, e = rig(index, reverse)
    for _ in range(45):
        if observed(b) == "elbow":
            break
        assert b.support.started is None
    assert e.phase == "elbow" and e.stages.wrists and not e.stages.ready
    return b, e


@pytest.mark.parametrize("reverse", [False, True])
def test_fresh_tests_with_frozen_jaws_then_actual_travel_and_ten_intervals(reverse):
    b, e = rig(reverse=reverse)
    for _ in range(12):
        observed(b, move=False)
        assert not any(e.tested) and not b.support.tests and not e.checkpoints
    for _ in range(50):
        if observed(b) == "elbow":
            break
        assert b.support.started is None
    left, right = [b.support.tests[k] for k in ("left", "right")]
    assert left["jaw"] != right["jaw"] and left["end"] <= right["start"]
    assert min(left["inward_mm"], right["inward_mm"]) >= 5
    assert b.support.started == right["end"]+10
    assert e.evidence.best[-1] == 10
    _proof("wrists", b.support.step, e.checkpoints["wrists"], None)
    assert not any(e._act(b.obs)[:, 4:8].ravel())
    assert np.all(e._act(b.obs)[:, 8] == 1)


def test_a_gap_breaks_the_clock_even_when_the_synthetic_sustained_flag_is_true():
    b, e = rig()
    b.until("verify", left=True, right=True, sustained=True)
    for _ in range(8):
        observed(b)
    b.step(left=True)
    for _ in range(10):
        observed(b)
        assert b.support.started is None and not e.checkpoints
    assert observed(b) == "elbow"


@pytest.mark.parametrize("hidden", ["left", "right"])
def test_two_pivots_precede_bounded_reseat_without_issuing_credit(hidden):
    b, e = rig()
    for _ in range(60):
        b.step(left=hidden != "left", right=hidden != "right")
        assert hidden not in b.support.tests and b.support.started is None
        if e.phase == "reseat":
            break
    assert e.inspections_done == 2 and e.moving == (int(hidden == "right"),)
    assert np.linalg.norm(e.goal-e.pos) < .009
    assert e.reason == hidden+"_reseat" and not e.stages.wrists


@pytest.mark.parametrize("variant", range(14))
def test_variants_keep_loaded_grasps_and_follow_measured_arm_not_unloaded_joints(variant):
    b, e = qualified(variant)
    i = e.plan.first
    action = e._act(b.obs)
    assert e.last_arm == i and action[e.order[i], 3] < 0
    assert not action[:, 4:8].any() and action[:, 8].all()
    assert 0 < np.linalg.norm(e.goal[i]-e.pos[i]) <= .015
    assert np.linalg.norm(e.goal[1-i]-e.pos[1-i]) <= .0031
    assert np.linalg.norm(e.goal[1]-e.goal[0]) <= .44
    assert not e.cuff_tries
    b.arms[i]["rim"] += .005
    b.arms[i]["blue"] += .003
    for _ in range(18):
        observed(b)
        if e.followed_strokes:
            break
    assert e.followed_strokes == 1 and e.obstructions == 0
    assert e.gain_mm[i] == [5., 3.]


@pytest.mark.parametrize("problem,reason", [
    ("blue", "blue_lag"), ("hem", "hem_lag"), ("reversal", "retreat"),
    ("grip", "lost_view"), ("missing", "lost_view"), ("jump", "depth_jump"),
    ("other", "other_retreat"), ("stall", "jaw_stall")])
def test_one_colour_alone_or_counter_motion_rolls_back_before_switching(problem, reason):
    b, e = qualified()
    start = e.pos.copy()
    b.arms[1]["rim"] += .006
    if problem == "hem":
        b.arms[1].update(rim=.099, blue=.095)
    elif problem == "reversal":
        b.arms[1]["blue"] -= .007
    elif problem == "grip":
        b.arms[0]["grip"] = False
    elif problem == "missing":
        b.arms[0]["rim"] = None
    elif problem == "jump":
        b.arms[1]["blue"] += .028
    elif problem == "other":
        b.arms[0]["rim"] -= .004
    for _ in range(15):
        if observed(b, move=problem != "stall") == "advance_return":
            break
    assert e.reason == reason and e.obstructions == 1 and not e.followed_strokes
    np.testing.assert_allclose(e.goal, start)
    for _ in range(18):
        if observed(b) == "advance_view":
            break
    assert e.phase == "advance_view" and e.inspections_done
    if problem == "blue":
        for _ in range(15):
            if observed(b) == "advance_draw":
                break
        assert e.last_arm == 0


def test_real_exposure_cancels_motion_and_invalidates_lead_and_follower():
    b, e = qualified()
    for _ in range(3):
        b.step(right=True, exposed=True)
    assert e.retesting and not e.upper and not e.stages.ready
    assert not b.support.tests and b.support.started is None and e.pending_draw is None
    assert e.reason == "left_exposed" and not e.tested[0]


@pytest.mark.parametrize("index", [0, 9, 10, 11, 12, 13])
def test_stable_elbows_need_four_new_samples_before_any_single_sleeve(index):
    b, e = rig(index)
    for i in (0, 1):
        b.arms[i].update(rim=e.length[i]-.080, blue=e.length[i]-.115)
    for _ in range(57):
        observed(b)
        if e.first_elbows is not None:
            break
        assert not e.cuff_tries
    assert e.first_elbows == b.support.started+16 and e.stages.ready
    _proof("elbows", e.first_elbows, e.checkpoints["elbows"], e.stages.wrists["step"])
    for _ in range(32):
        if observed(b) == "advance_sleeve":
            break
    if index < 10:
        assert not e.cuff_tries
    else:
        assert e.moving == (index % 2,) and e.cuff_tries == 1
        np.testing.assert_allclose(e.goal[1-index % 2], e.pos[1-index % 2])


def test_four_full_start_recoveries_produce_different_actions_before_any_elbow(monkeypatch):
    angles, targets = set(), []
    monkeypatch.setattr(tip_sections, "observe", lambda *args: None)
    for i in range(4):
        b, e = rig(i)
        observed(b)
        e.retesting = False
        e._begin("LEFT")
        e.point = 20
        e._target()
        e.pos = e.goal.copy()
        e.contact = e.tick, e.pos.copy()
        e._retry()
        e._start_line(b.obs, e.pos+e.origin)
        angles.add(round(np.rad2deg(e.roll[1])))
        targets.append(tuple(e.goal[0]))
        assert e.point == 18 and e.route == "LEFT"
        e._begin("RIGHT")
        np.testing.assert_allclose(e.goal-e.tip, np.array(trajectory_refs.RIGHT[0][1:3])*.001)
        assert isinstance(e, CarryEntry) and e.probe_mm == 9 and not e.rejoin
    assert len(angles) == len(set(targets)) == 4


def test_from_zero_turn_and_first_left_path_match_s02(tmp_path):
    model = WristMLP.load(model_input(tmp_path, "mlp"))
    old, new = RecoveryPolicy(model=model), mod.AdvancePolicy(model=model, variant="advance-01")
    a, b = setup(old), setup(new)
    for _ in range(600):
        phase = a.step()
        assert b.step() == phase
        np.testing.assert_array_equal(a.action, b.action)
        if phase == "bridge_left":
            break
    assert phase == "bridge_left" and isinstance(new.entry, mod.AdvanceEntry) and not new.entry.retesting
    assert new.entry.evidence is new.evidence and new.entry.model is model
    assert not new.support.tests


def test_reset_rejection_has_no_commands_or_inherited_credit():
    b = Bench()
    agent = mod.AdvancePractice(variant="advance-00", model=object())
    reference = {k: np.broadcast_to(v, (10,)+v.shape) for k, v in b.obs.items()}
    agent.restore(reference, b.obs)
    obs = dict(b.obs, gripper_close_command=np.zeros((2, 1), bool))
    result = agent.check(obs)
    assert not result["accepted"] and "grip open" in result["reasons"]
    report = agent.summary()
    assert report["steps"] == 0 and report["dual_s"] == 0 and not report["first_tests"]
    assert not report["elbows_stable"] and agent.milestones() == {}
    json.dumps(report, allow_nan=False)
    for fn in (lambda: agent.restore(reference, b.obs), lambda: agent.check(obs), lambda: agent(obs)):
        with pytest.raises(ValueError):
            fn()
    agent.reset()
    assert agent.support.step == -1 and not agent.checked and agent.entry is None
    with pytest.raises(ValueError):
        mod.AdvancePolicy(variant="advance-14", model=object())
