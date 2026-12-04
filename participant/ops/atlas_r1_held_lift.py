"""Raise only the R1 lift while both original cloth holds are retained."""

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_r1_front_orbit as held, atlas_r1_left_arm_view as view
from participant.ops import atlas_restore_practice as practice
from participant.ops.atlas_r1_hem_regrasp import _rotate


PHASE = 'r1_held_lift'
SPEED = .06
FIXED_JOINT_LIMITS = np.array([.012, .04, .04, .04])
TOOL_CLEARANCES = ('grasp_wearer_m', 'fingertip_wearer_m', 'fingertip_r0_m')


def start(geometry, obs):
    base = np.asarray(obs['base_pose_world'], dtype=float).reshape(2, 7)[1]
    return dict(held.holding_pose(obs), up_world_xyz=_rotate(base[3:], np.array([0., 0., 1.])).tolist(),
                total_lift_mm=0.)


def _targets_held(obs, tracking):
    current = held._fixed_targets(obs)
    initial = np.asarray(tracking['fixed_targets'])
    return (atlas_skills.closed_grips(obs) == [True, True]
            and np.allclose(current[0], initial[0], rtol=0., atol=1.e-5)
            and np.allclose(current[1, 1:], initial[1, 1:], rtol=0., atol=1.e-5))


def candidate(geometry, obs, tracking, steps, lift_rate):
    if not (1 <= steps <= 2 and 0. < lift_rate <= 2. and _targets_held(obs, tracking)):
        raise ValueError('R1 upward lift requires a short pulse with both grasps and other targets held')
    margins = view._clearance(geometry, obs)
    if not view._clear(margins):
        raise view.MotionClearanceError('The current R1 pose lacks wearer, chair or robot clearance')
    for fraction in (1., .5, .25):
        speed = fraction * SPEED
        sweep = 1.4 * speed * lift_rate * view.STEP_SECONDS * steps
        swept = dict(margins)
        for key in TOOL_CLEARANCES:
            swept[key] -= sweep
        if view._clear(swept):
            break
    else:
        raise view.MotionClearanceError('The R1 lift sweep lacks wearer, chair or robot clearance')
    action = np.zeros((2, 9), dtype=np.float32)
    action[1, 3] = speed
    return validate_action(action, steps), dict(purpose=PHASE, axis='lift', sign=1,
                                               expected_grips=[True, True],
                                               predicted_clearance={key: round(value, 4) for key, value in swept.items()})


def measure(geometry, before, moved, after, plan, tracking):
    scenes = (moved, after)
    up = np.asarray(tracking['up_world_xyz'])
    initial_joints = np.asarray(tracking['held_r1_joints'])
    joints = np.asarray([view._r1_joint_values(scene) for scene in scenes])
    delta = 1000 * (joints[-1, 0] - view._r1_joint_values(before)[0])
    fixed_joints = np.max(np.abs(joints[:, 1:] - initial_joints[1:]), axis=0)
    pad = 1000 * (view._world_pad(after, 1) - view._world_pad(before, 1))
    upward = float(pad @ up)
    cross = float(np.linalg.norm(pad - upward * up))
    changes = [practice.pose_change(before, scene) for scene in scenes]
    chassis_drift = 1000 * np.max([change['base_pose_world_translation_m'] for change in changes], axis=0)
    chassis_rotation = np.max([change['base_pose_world_rotation_deg'] for change in changes], axis=0)
    anchor_drift = 1000 * max(np.linalg.norm(view._world_pad(scene, 0) - tracking['r0_world_pad'])
                              for scene in scenes)
    fixed = (all(_targets_held(scene, tracking) and view._clear(view._clearance(geometry, scene))
                 for scene in scenes)
             and chassis_drift.max() < 5. and chassis_rotation.max() < .35
             and anchor_drift < 10. and np.all(fixed_joints < FIXED_JOINT_LIMITS))
    progress = min(delta, upward) > .20 and cross < max(2.5, .5 * upward)
    total = round(float(1000 * (joints[-1, 0] - initial_joints[0])), 3)
    tracking['total_lift_mm'] = total
    return dict(verified_direction=bool(fixed and progress),
                lift_delta_mm=round(float(delta), 3), pad_upward_mm=round(upward, 3),
                pad_cross_mm=round(cross, 3), total_lift_mm=total,
                chassis_drift_mm=chassis_drift.round(3).tolist(), chassis_rotation_deg=chassis_rotation.round(4).tolist(),
                r1_fixed_joint_drift=fixed_joints.round(6).tolist(),
                r0_cumulative_pad_drift_mm=round(float(anchor_drift), 3))
