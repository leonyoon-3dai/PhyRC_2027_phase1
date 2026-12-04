"""Extend the R1 telescope along its base axis with both grasps held."""

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_r1_front_orbit as held, atlas_r1_left_arm_view as view
from participant.ops import atlas_restore_practice as practice
from participant.ops.atlas_neck_dressing import R1_EXTENSION_LIMIT_M, R1_EXTENSION_SPEED
from participant.ops.atlas_r1_hem_regrasp import _rotate


PHASE = 'r1_held_extension'
FIXED_JOINTS = [0, 2, 3, 4]
FIXED_JOINT_LIMITS = np.array([.007, .05, .05, .05])


def start(geometry, obs, *, fit_clearance=False):
    base = np.asarray(obs['base_pose_world'], dtype=float).reshape(2, 7)[1]
    tracking = dict(held.holding_pose(obs), forward_world_xyz=_rotate(base[3:], np.array([1., 0., 0.])).tolist(),
                    total_extension_mm=0.)
    if fit_clearance:
        tracking['fit_clearance'] = True
    return tracking


def _targets_held(obs, tracking):
    current = held._fixed_targets(obs)
    initial = np.asarray(tracking['fixed_targets'])
    fixed_targets = FIXED_JOINTS + [5]
    return (atlas_skills.closed_grips(obs) == [True, True]
            and np.allclose(current[0], initial[0], rtol=0., atol=1.e-5)
            and np.allclose(current[1, fixed_targets], initial[1, fixed_targets], rtol=0., atol=1.e-5))


def target_at_limit(obs):
    return held._fixed_targets(obs)[1, 1] >= R1_EXTENSION_LIMIT_M - 1.e-4


def reached_limit(obs):
    return target_at_limit(obs) and view._r1_joint_values(obs)[1] >= R1_EXTENSION_LIMIT_M - .008


def candidate(geometry, obs, tracking, steps, arm_rate):
    if not (1 <= steps <= 2 and 0. < arm_rate <= 2. and _targets_held(obs, tracking)):
        raise ValueError('R1 forward extension requires a short pulse with both grasps and other targets held')
    available = R1_EXTENSION_LIMIT_M - held._fixed_targets(obs)[1, 1]
    distance = min(available, R1_EXTENSION_SPEED * arm_rate * view.STEP_SECONDS * steps)
    if distance <= 0.:
        raise ValueError('The R1 extension target has no remaining forward travel')
    initial_margins = view._clearance(geometry, obs)
    grasp = np.asarray(obs['grasp_pose_base'], dtype=float).reshape(2, 7)
    fingertips = np.asarray(obs['fingertip_position_base'], dtype=float).reshape(2, 2, 3)
    projected = dict(obs, grasp_pose_base=grasp.copy(), fingertip_position_base=fingertips.copy())
    # Shorten the swept path when needed while keeping the same clearance floor.
    fractions = (1., .5, .25) if tracking.get('fit_clearance') else (1.,)
    for fraction in fractions:
        travel_distance = fraction * distance
        margins = initial_margins.copy()
        for travel in (.7 * travel_distance, 1.4 * travel_distance):
            projected['grasp_pose_base'][1, 0] = grasp[1, 0] + travel
            projected['fingertip_position_base'][1, :, 0] = fingertips[1, :, 0] + travel
            margins = {key: min(value, margins[key]) for key, value in view._clearance(geometry, projected).items()}
        if view._clear(margins):
            break
    else:
        raise view.MotionClearanceError('The R1 telescope sweep lacks wearer, chair or robot clearance')
    action = np.zeros((2, 9), dtype=np.float32)
    action[1, 4] = travel_distance / (arm_rate * view.STEP_SECONDS * steps)
    return validate_action(action, steps), dict(purpose=PHASE, axis='arm_extension', sign=1,
                                               expected_grips=[True, True],
                                               predicted_clearance={key: round(value, 4) for key, value in margins.items()})


def measure(geometry, before, moved, after, plan, tracking):
    scenes = (moved, after)
    axes = np.asarray(tracking['forward_world_xyz'])
    initial_joints = np.asarray(tracking['held_r1_joints'])
    joints = np.asarray([view._r1_joint_values(scene) for scene in scenes])
    delta = 1000 * (joints[-1, 1] - view._r1_joint_values(before)[1])
    fixed_joints = np.max(np.abs(joints[:, FIXED_JOINTS] - initial_joints[FIXED_JOINTS]), axis=0)
    pad = 1000 * (view._world_pad(after, 1) - view._world_pad(before, 1))
    forward = float(pad @ axes)
    cross = float(np.linalg.norm(pad - forward * axes))
    changes = [practice.pose_change(before, scene) for scene in scenes]
    chassis_drift = 1000 * np.max([change['base_pose_world_translation_m'] for change in changes], axis=0)
    chassis_rotation = np.max([change['base_pose_world_rotation_deg'] for change in changes], axis=0)
    anchor_drift = 1000 * max(np.linalg.norm(view._world_pad(scene, 0) - tracking['r0_world_pad'])
                              for scene in scenes)
    fixed = (all(_targets_held(scene, tracking) and view._clear(view._clearance(geometry, scene))
                 for scene in scenes)
             and chassis_drift.max() < 5. and chassis_rotation.max() < .35
             and anchor_drift < 10. and np.all(fixed_joints < FIXED_JOINT_LIMITS))
    progress = (min(delta, forward) > .20 and cross < max(2.5, .5 * forward)) or reached_limit(after)
    total = round(float(1000 * (joints[-1, 1] - initial_joints[1])), 3)
    tracking['total_extension_mm'] = total
    return dict(verified_direction=bool(fixed and progress),
                telescope_delta_mm=round(float(delta), 3), pad_forward_mm=round(forward, 3),
                pad_cross_mm=round(cross, 3), total_extension_mm=total,
                chassis_drift_mm=chassis_drift.round(3).tolist(), chassis_rotation_deg=chassis_rotation.round(4).tolist(),
                r1_fixed_joint_drift=fixed_joints.round(6).tolist(),
                r0_cumulative_pad_drift_mm=round(float(anchor_drift), 3))
