"""Exercise one moving jaw with synthetic patches and integrated public actions."""
import numpy as np
import pytest

from participant.score_first import regrasp_entry as mod
from test_advance_entry import observed, rig


def setup(variant, reverse=False, follows=True, stereo=True):
    b, old = rig(reverse=reverse)
    b.entry = e = mod.RegraspEntry(old.limbs[:, 0], old.limbs, old.front, old.geo,
                                   variant=variant, model=None, recheck=True)
    e._measure_arms = old._measure_arms
    # The wrist rig starts high on the lift rail. Preserve the jaw pose while
    # providing the vertical travel available on the restored practice rig.
    b.obs["controller_target"][:, 0] = [.88, .99][::-1] if reverse else [.88, .99]
    b.obs["fingertip_origin_distance"] = np.full((2, 1), .065)
    grid = np.array([[x, y, 0.] for x in range(-6, 7, 3) for y in range(-6, 7, 3)])*.001
    target = e.region+([-.044, 0., .024] if e.central else [.070, -.012, .014])

    def observe(obs):
        patch = grid+target
        if follows and e.phase == "check_lift":
            patch[:, 2] += e.pos[0, 2]-e.lift_start[2]
        return [patch, patch if stereo else patch[:0], patch, patch[:0]], True

    e._observe = observe
    return b, e


def apply(b, e):
    observed(b)
    a = e._act(b.obs)
    j, k = e.order
    assert a[k, 8] == 1 and not a[k, :8].any()
    assert not b.support.tests and not e.stages.wrists and b.support.started is None
    if e.phase in ("close_left", "release_left"):
        assert not a[:, :8].any()
    b.obs["gripper_close_command"][j] = a[j, 8] > 0
    b.obs["fingertip_origin_distance"][j] = .065 if a[j, 8] > 0 else .115


@pytest.mark.parametrize("variant", mod.VARIANTS)
@pytest.mark.parametrize("reverse", [False, True])
def test_release_reacquire_follow_then_two_new_tests_and_half_second(variant, reverse):
    b, e = setup(variant, reverse)
    phases = []
    for _ in range(160):
        apply(b, e)
        if not phases or phases[-1] != e.phase:
            phases.append(e.phase)
        if e.regrasped:
            break
    assert phases == ["find_blue", "release_left", "seek_blue", "close_left", "check_lift", "recheck_hands"]
    assert .005 <= e.pos[0, 2]-e.lift_start[2] <= .010
    at = b.support.step
    b.until("elbow", left=True, right=True, sustained=True)
    a, c = [b.support.tests[name] for name in ("left", "right")]
    assert at < a["start"] < a["end"] <= c["start"] < c["end"] == b.support.started-10
    assert a["jaw"] != c["jaw"] and all(5 <= row["inward_mm"] <= 10 for row in (a, c))
    assert e.stages.wrists["hold_intervals"] == 10


@pytest.mark.parametrize("variant", mod.VARIANTS)
def test_no_wrist_tests_on_static_cloth(variant):
    b, e = setup(variant, follows=False)
    for _ in range(160):
        apply(b, e)
        if e.phase == "return_lift":
            break
    assert e.phase == "return_lift" and not e.regrasped
    np.testing.assert_allclose(e.goal[0], e.lift_start)


def test_single_robot_or_blocked_path_cannot_trigger_release():
    b, e = setup("advance-31", stereo=False)
    for _ in range(20):
        apply(b, e)
        assert b.obs["gripper_close_command"].all()
    assert e.inspections_done >= 1
    assert not e._clear(e.segments[0, 1])
    assert not e._clear(e.pos[1])


def test_open_command_without_measured_separation_stays_at_rest():
    b, e = setup("advance-33")
    b.until("release_left", left=True, right=True, sustained=True)
    b.obs["gripper_close_command"][e.order[0]] = False
    for _ in range(10):
        observed(b)
        assert e.phase == "release_left" and not e._act(b.obs)[:, :8].any()
    assert not b.support.tests and not e.regrasped
