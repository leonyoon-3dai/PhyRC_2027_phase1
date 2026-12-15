"""Isolated development tests. The kinematic bench does not simulate fabric."""
from types import SimpleNamespace

import numpy as np
import pytest

from participant.score_first import policy, trajectory_refs
from participant.score_first.presentation_entry import APPROACH, PresentationEntry
from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS, save_approach
from test_offline_entry import Bench


def bench(reverse=False):
    b = Bench(reverse)
    e = b.entry
    # Match the demonstrated width, with one jaw raised and no initial roll.
    limbs = e.limbs.copy()
    limbs[:, :, 0] *= .383/.340
    b.entry = e = PresentationEntry(limbs[:, 0], limbs, e.front, policy)
    e.preparing = True
    for i in range(2):
        j = 1-i if reverse else i
        base = b.obs["base_pose_world"][j]
        grasp = b.obs["grasp_pose_base"][j]
        yaw = np.deg2rad((-13, 167)[i])
        base[3:] = [np.cos(yaw/2), 0., 0., np.sin(yaw/2)]
        q = np.array([[419, 560, 14], [364, 433, 68]])[i]*.001
        base[:3] = limbs[1-i, 0]+q-policy.rot(base) @ grasp[:3]
        b.obs["controller_target"][j, 4] = 0
    return b


@pytest.mark.parametrize("reverse", [False, True])
def test_sweep_passes_below_tip_before_opening(reverse):
    b = bench(reverse)
    e = b.entry
    samples = []
    for _ in range(140):
        phase = b.step()
        samples.append((e.pos-e.tip)*1000)
        if phase != "presentation":
            break
    assert phase == "trajectory_present" and e.point == 0
    assert 55 < len(samples) < 105
    q = np.array(samples)
    x = q[np.argmin(abs(q[:, 0, 0])), 0]
    assert 250 < x[1] < 330 and -85 < x[2] < -45
    spans = np.linalg.norm(np.diff(q + e.tip*1000, axis=1), axis=2)
    assert spans.min() > 350 and spans.max() < 395
    assert np.max(abs(q[-1]-np.asarray(trajectory_refs.LEFT[0][1:3]))) < 17
    assert not any(e.tested) and not b.support.tests


def test_frozen_tools_stop_advancing_and_leave_the_sweep():
    b = bench()
    for _ in range(100):
        phase = b.step(move=False)
        if phase != "presentation":
            break
    assert phase == "recheck" and not b.entry.attempted
    assert not b.support.tests


def test_save_approach_once_per_phase_only_with_both_grips(tmp_path):
    saved, captured = [], set()
    slot = SimpleNamespace(save_slot=lambda env, path, **kw: saved.append((path.name, kw["step"])),
                           obs_hash=lambda obs: "frame")
    trace = {key: np.arange(101, dtype=np.int64) for key in RGBD_FIELDS}
    for step, phase in enumerate(("turn_roll", "presentation", "presentation", "presentation",
                                  "trajectory_present", "trajectory_under", "trajectory_present")):
        obs = {"gripper_close_command": np.array([True, step != 1])}
        save_approach(slot, None, tmp_path, obs, step+90, phase, captured, trace)
    assert saved == [("after-turn", 92), ("before-entry", 94)]
    with np.load(tmp_path/"before-entry.npz", allow_pickle=False) as f:
        assert set(f.files) == {*RGBD_FIELDS, "steps"}
        assert f["steps"].tolist() == [0, 14, 24, 34, 44, 54, 64, 74, 84, 94]
        assert np.array_equal(f["rgb"], f["steps"])


def test_generated_approach_is_clear():
    assert all(min(a[1], b[1]) > 180 for a, b, _, _ in APPROACH)
