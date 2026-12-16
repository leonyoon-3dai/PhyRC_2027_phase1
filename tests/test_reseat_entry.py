"""Public-only jaw load, partial edge cues and independent elbow permissions."""
import numpy as np
import pytest

from participant.score_first import reseat_entry as mod, cuff_entry, policy
from participant.score_first.wrist_mlp import WristMLP
from test_advance_entry import observed
from test_cuff_entry import rig as cuff_rig
from test_measured_trial import model_input
from test_submission_entry import setup


def rig(n=22, reverse=False):
    b, old = cuff_rig(n-8 if n < 24 else n-6, reverse=reverse)
    b.entry = e = mod.ReseatEntry(old.limbs[:, 0], old.limbs, old.front, policy,
                                  variant=f"advance-{n}", model=None, recheck=True)
    e._measure_arms = lambda obs, pos: b.arms
    return b, e


@pytest.mark.parametrize("number", range(22,26))
@pytest.mark.parametrize("reverse", [False,True])
def test_only_fresh_opposite_jaws_and_a_real_hold_authorize_a_draw(number, reverse):
    b, e = rig(number, reverse)
    for _ in range(90):
        observed(b)
        if e.phase == "advance_sleeve":
            break
        if not e.stages.wrists:
            assert not e.cuff_tries and b.support.started is None
    left, right = [b.support.tests[k] for k in ("left", "right")]
    assert left["jaw"] != right["jaw"] and left["end"] <= right["start"]
    assert all(5 <= t["inward_mm"] <= 10 for t in (left, right))
    assert b.support.started == right["end"]+10 and e.stages.wrists
    assert e.phase == "advance_sleeve" and e.moving == (number % 2,)


def test_telescoping_arm_collapse_is_not_inward_motion():
    b,e = rig()
    b.until("test", left=True, move=False)
    robot = e.order[1]
    initial = b.obs["controller_target"][robot,1]
    for k in range(16):
        base, grasp = b.obs["base_pose_world"][robot], b.obs["grasp_pose_base"][robot]
        # 1 mm chassis travel entirely absorbed by a load on the telescoping arm.
        base[:3] += policy.rot(base)[:,0]*.001
        grasp[0] -= .001
        b.step(left=True,move=False)
        a = e._act(b.obs)
        if k >= 3:
            assert 0 <= a[robot,4]*.0605 <= .001601
            b.obs["controller_target"][robot,1] += a[robot,4]*.0605
        assert not b.support.tests and not e.stages.wrists
    assert .005 < b.obs["controller_target"][robot,1]-initial <= .012001
    # Only fresh movement of the measured grip can now conclude the test.
    base[:3] -= .006*e.axes[:,0]
    b.step(left=True,move=False)
    assert 5.9 < b.support.tests["left"]["inward_mm"] < 6.1
    assert b.support.started is None


def test_no_credit_from_arm_targets_or_a_partial_view():
    b,e = rig()
    phases = []
    for _ in range(65):
        phases.append(b.step(left=True,move=False))
        assert not b.support.tests and not e.stages.wrists and b.support.started is None
    assert {"test", "test_return", "align_lower"} <= set(phases)


def partial():
    return dict(wrist=66, patches=[dict(yz=[171,-85], x=[-21,-9], overlap=False,
                                       cameras={4:[-21,-9,3,2,12]})])


@pytest.mark.parametrize("number,reason", [(22,"lift_and_center"), (23,"lift_and_center"),
                                           (24,"lift_low_edge"), (25,"lift_low_edge")])
def test_single_camera_only_selects_adjustment_and_rollback(number,reason):
    b,e = rig(number)
    b.step()
    e.lips = (None,mod._lip(partial()))
    e._adjust(b.obs,dict(left=False,right=False))
    assert e.phase=="align_lower" and e.reason==reason and not e.tested[1]
    i, = e.moving
    assert i == (1 if number <= 23 else 0)
    assert e.goal[i,2] > e.pos[i,2] and e.goal[i,0] > e.pos[i,0]
    assert np.linalg.norm(e.goal-e.pos) <= .011
    assert not e._act(b.obs)[e.order[1-i],:8].any()
    b.arms[1]["blue"] -= .01
    b.step(move=False)
    assert e.phase == "undo_lower" and e.reason == "edge_retreat"
    assert not e.stages.wrists and not b.support.tests


def test_no_lower_alignment_without_two_colour_measurements():
    b,e = rig()
    b.step()
    e.lips = (None,mod._lip(partial()))
    b.arms[1]["blue"] = None
    e._adjust(b.obs, dict(left=False,right=False))
    assert e.phase == "advance_view"
    assert not e.stages.wrists and not b.support.tests


def test_zero_start_and_practice_share_load_controller_without_sharing_history(tmp_path):
    model = WristMLP.load(model_input(tmp_path, "mlp"))
    old = cuff_entry.CuffPolicy(model=model, variant="advance-14")
    new = mod.ReseatPolicy(model=model, variant="advance-22")
    a,b = setup(old),setup(new)
    for _ in range(600):
        phase = a.step()
        assert b.step() == phase
        np.testing.assert_array_equal(a.action, b.action)
        if phase == "bridge_left":
            break
    assert phase == "bridge_left" and isinstance(new.entry,mod.ReseatEntry)
    assert not new.entry.retesting and not hasattr(new,"restore")
    assert new.entry.evidence is new.evidence and new.summary()["variant"] == "advance-22"
    practice = mod.ReseatPractice(model=model,variant="advance-25")
    with pytest.raises(ValueError,match="Practice reset"):
        practice({})
    assert not practice.summary()["dual_s"] and not practice.milestones()
    with pytest.raises(ValueError):
        mod.ReseatPolicy(model=model,variant="advance-21")


def test_two_views_then_lift_with_fresh_colour_but_no_lower_patch():
    b,e = rig()
    b.step()
    for _ in range(25):
        b.step()
        if e.phase == "align_lower":
            break
    assert e.inspections_done == 2 and e.phase == "align_lower"
    assert not e.stages.wrists and not b.support.tests and b.support.started is None
