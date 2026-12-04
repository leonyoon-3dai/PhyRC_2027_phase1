"""Orbit R0 toward the wearer rear while R1 executes the scoped motion."""

from pathlib import Path

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_branch, atlas_gate_practice as gates, atlas_plan_hold, atlas_restore_practice as practice
from participant.ops import atlas_r0_clockwise_rear_held as orbit, atlas_r1_held_lift as lift, atlas_r1_left_arm_view as view
from participant.ops.atlas_r1_release_retract_face import _bases, _targets
from participant.ops.atlas_shared_forward_held import _clearance


PHASE = 'r0_rear_r1_yaw_held'
LOWER_PHASE = 'r0_rear_r1_lower_held'
FORWARD_PHASE = 'r0_rear_r1_forward_held'
FORWARD_SPEED = .055
STEPS = orbit.STEPS
CADENCE = orbit.CADENCE
LATCH_NAMES = orbit.LATCH_NAMES


def start(geometry, obs, *, lower=False, forward=False):
    tracking = orbit.start(geometry, obs)
    tracking.update(r0_clockwise_deg=0., r0_rear_held=False)
    if forward:
        axis = view.gripper_forward_start(obs)['axis_world_xy']
        tracking.update(r1_axis_world_xy=axis, r1_forward_mm=0., r1_cross_track_mm=0.)
    elif lower:
        tracking.update(r1_lower_mm=0., initial_r1_lift_m=float(view._r1_joint_values(obs)[0]))
    else:
        tracking['r1_clockwise_deg'] = 0.
    return tracking


def _yaw_pose(quaternion, angle):
    w, x, y, z = quaternion
    c, s = np.cos(.5 * angle), np.sin(.5 * angle)
    return np.asarray([c*w-s*z, c*x-s*y, c*y+s*x, c*z+s*w])


def _sweep(geometry, obs, movement, r1_movement, yaw0, yaw1, lower_m):
    original = _bases(obs)
    grasp = np.asarray(obs['grasp_pose_base']).reshape(2, 7)
    tips = np.asarray(obs['fingertip_position_base']).reshape(2, 2, 3)
    minima = None
    breaches = {'r0': set(), 'r1': set()}
    for fraction in (0., .35, .7, 1.05, 1.4):
        poses = original.copy()
        poses[0, :2] += fraction * movement
        poses[1, :2] += fraction * r1_movement
        for robot, yaw in enumerate((yaw0, yaw1)):
            poses[robot, 3:] = _yaw_pose(original[robot, 3:], fraction*yaw)
        projected_grasp, projected_tips = grasp.copy(), tips.copy()
        projected_grasp[1, 2] -= fraction * lower_m
        projected_tips[1, :, 2] -= fraction * lower_m
        margins, below = _clearance(geometry, dict(obs, base_pose_world=poses, grasp_pose_base=projected_grasp,
                                                  fingertip_position_base=projected_tips))
        if minima is None:
            minima = margins
        else:
            for robot in minima:
                minima[robot] = {key: min(value, margins[robot][key]) for key, value in minima[robot].items()}
        for robot in breaches:
            breaches[robot].update(below[robot])
    return minima, {robot: sorted(keys) for robot, keys in breaches.items()}


def candidate(geometry, obs, tracking, scales, *, lower=False, forward=False):
    if not 0. < scales['BASE_ANGULAR_RATE'] <= 5.:
        raise ValueError('The native angular base rate is unavailable')
    if tracking['r0_rear_held']:
        action = np.zeros((2, 9), dtype=np.float32)
        movement = np.zeros(2)
        yaw0 = 0.
    else:
        action, nominal = orbit.candidate(geometry, obs, tracking, scales)
        movement = np.asarray(nominal['motion_world_xy'])
        yaw0 = np.deg2rad(nominal['r0_nominal_yaw_deg'])
    yaw1, lower_m = 0., 0.
    r1_movement = np.zeros(2)
    if forward:
        if not 0. < scales['BASE_LINEAR_RATE'] <= 1.:
            raise ValueError('The native R1 planar base rate is unavailable')
        orientation = _bases(obs)[1, 3:]
        axes = np.column_stack([view._rotate(orientation, axis)[:2] for axis in np.eye(3)[:2]])
        action[1, :2] = np.linalg.solve(axes, FORWARD_SPEED * np.asarray(tracking['r1_axis_world_xy']))
        r1_movement = (axes @ action[1, :2]) * scales['BASE_LINEAR_RATE'] * view.STEP_SECONDS * STEPS
    elif lower:
        if not 0. < scales['LIFT_RATE'] <= 2.:
            raise ValueError('The native R1 lift rate is unavailable')
        action[1, 3] = -lift.SPEED
        lower_m = float(-action[1, 3]) * scales['LIFT_RATE'] * view.STEP_SECONDS * STEPS
    else:
        action[1, 2] = -view.CLOCKWISE_YAW_SLOW_SPEED
        yaw1 = float(action[1, 2]) * scales['BASE_ANGULAR_RATE'] * view.STEP_SECONDS * STEPS
    margins, below = _sweep(geometry, obs, movement, r1_movement, yaw0, yaw1, lower_m)
    plan = dict(purpose=FORWARD_PHASE if forward else LOWER_PHASE if lower else PHASE,
        workers=[1] if tracking['r0_rear_held'] else [0, 1],
        r0_rear_held=tracking['r0_rear_held'], r0_motion_world_xy=movement.tolist(), nominal_yaw_deg=[
            round(float(np.degrees(yaw0)), 4), round(float(np.degrees(yaw1)), 4)],
        nominal_r1_lower_mm=round(1000 * lower_m, 3),
        expected_grips=[True, True], predicted_clearance=margins, predicted_below_configured_floors=below)
    if forward:
        plan.update(r1_motion_world_xy=r1_movement.round(7).tolist(),
                    nominal_r1_forward_mm=round(1000 * float(np.linalg.norm(r1_movement)), 3))
    return validate_action(action, STEPS), plan


def measure(geometry, before, moved, after, tracking, *, lower=False, forward=False):
    motion = orbit.measure(geometry, before, moved, after, tracking)
    tracking['r0_clockwise_deg'] = motion['r0_clockwise_deg']
    r0_direction = motion['verified_direction']
    if forward:
        axis = np.asarray(tracking['r1_axis_world_xy'])
        cross = np.array([-axis[1], axis[0]])
        previous, current = (_bases(scene)[1, :2] for scene in (before, after))
        start_position = np.asarray(tracking['start_base_poses'])[1, :2]
        offset = current - start_position
        pulse_forward = 1000. * float((current - previous) @ axis)
        pad = view._world_pad(after, 1) - view._world_pad(before, 1)
        tracking.update(r1_forward_mm=round(1000 * float(offset @ axis), 3),
                        r1_cross_track_mm=round(1000 * float(offset @ cross), 3))
        r1_direction = pulse_forward > 0.
        r1_motion = dict(r1_forward_measured=r1_direction, r1_pulse_forward_mm=round(pulse_forward, 3),
                         r1_forward_mm=tracking['r1_forward_mm'], r1_cross_track_mm=tracking['r1_cross_track_mm'],
                         r1_pad_forward_mm=round(1000 * float(pad[:2] @ axis), 3))
    elif lower:
        previous, current = (view._r1_joint_values(scene)[0] for scene in (before, after))
        pulse_lower = 1000 * float(previous - current)
        tracking['r1_lower_mm'] = round(1000 * float(tracking['initial_r1_lift_m'] - current), 3)
        motion['fixed_arm_target_drift'][1][0] = 0.
        r1_direction = pulse_lower > 0.
        r1_motion = dict(r1_lower_measured=r1_direction, r1_pulse_lower_mm=round(pulse_lower, 3),
                         r1_lower_mm=tracking['r1_lower_mm'], r1_current_lift_target_m=round(float(_targets(after)[1, 0]), 6))
    else:
        previous, current = (_bases(scene)[1] for scene in (before, after))
        angle = orbit._heading(previous) - orbit._heading(current)
        yaw_delta_deg = float(np.degrees(np.arctan2(np.sin(angle), np.cos(angle))))
        tracking['r1_clockwise_deg'] += yaw_delta_deg
        r1_direction = yaw_delta_deg > 0.
        r1_motion = dict(r1_clockwise_measured=r1_direction, r1_pulse_clockwise_deg=round(yaw_delta_deg, 4),
                         r1_clockwise_deg=round(tracking['r1_clockwise_deg'], 4))
    margins, below = _clearance(geometry, after)
    return dict(motion, verified_direction=bool((tracking['r0_rear_held'] or r0_direction) and r1_direction),
                r0_clockwise_measured=r0_direction, r0_rear_held=tracking['r0_rear_held'], measured_clearance=margins,
                measured_below_configured_floors=below, **r1_motion)


def run(folder, source, sim, obs, report, actions, on_update, dispatch):
    geometry = source['source_r0_rear_geometry']
    lower = source.get('source_r0_rear_r1_lower_held') is True
    forward = source.get('source_r0_rear_r1_forward_held') is True
    if lower and forward:
        raise ValueError('The coordinated profile requires one R1 motion')
    phase = FORWARD_PHASE if forward else LOWER_PHASE if lower else PHASE
    scales = practice.read(folder / 'rollout/run_metadata.json')['public_interface']['action_scales']
    source_path = practice.OUT / Path(source['slot_path']).relative_to('/output')
    with np.load(source_path, allow_pickle=False) as checkpoint:
        original = [checkpoint[name] if name in checkpoint.files else np.empty(0, dtype=np.int64)
                    for name in LATCH_NAMES]
    if atlas_skills.closed_grips(obs) != [True, True] or not all(map(len, original)):
        raise ValueError('The coordinated orbit and yaw require both restored cloth holds')
    tracking = start(geometry, obs, lower=lower, forward=forward)
    tracking_key, motion_key, counts_key = f'{phase}_tracking', f'last_{phase}_motion', f'{phase}_native_latch_counts'
    report.update(working_phase=phase, working_robots=[0, 1], r0_rear_geometry=geometry, next_review_step=CADENCE,
                  autonomous_active_transitions=0, autonomous_neutral_transitions=0)
    report.update({f'source_{phase}': True, tracking_key: tracking, counts_key: list(map(len, original))})
    neutral = np.zeros((2, 9), dtype=np.float32)
    checked, notes_by_frame = set(), {}

    def publish():
        practice.write(folder / 'actions.json', actions)
        gates.write_report(folder, report, on_update)

    def finish(cause, evidence, status='uncertain'):
        r0, r1 = atlas_skills.closed_grips(obs)
        report.update(closure_reason=f'{phase}_{cause}', closure_evidence=evidence,
                      terminal_r0_gripper_closed=r0, terminal_r1_gripper_closed=r1)
        publish()
        return status

    while True:
        practice.check_window()
        step = sim.observation_step
        notes = atlas_plan_hold.live_frame_notes(folder, step, checked=checked, valid=notes_by_frame)
        if notes:
            report['operator_plan_feedback'] = notes[-1]
            return finish('operator_feedback', notes[-1]['observation'], status='operator_feedback')
        if not tracking['r0_rear_held'] and tracking['remaining_rear_deg'] <= orbit.REAR_TOLERANCE_DEG:
            tracking.update(r0_rear_held=True, r0_rear_hold_step=step)
            report['working_robots'] = [1]
        try:
            action, plan = candidate(geometry, obs, tracking, scales, lower=lower, forward=forward)
        except (ValueError, np.linalg.LinAlgError) as exc:
            return finish('native_command_unavailable', str(exc))
        item = dict(index=len(actions), start_step=step, phase=phase, operator_authorized=True, model=None, effort=None,
                    decision=dict(plan, steps=STEPS))
        actions.append(item)
        report.update(activity='executing_action', decision_count=len(actions))
        publish()
        before = obs
        moved, active = dispatch(sim, action, STEPS, report, item, settling=False)
        obs = moved
        if not active:
            return finish('native_environment_stop', '시뮬레이터가 두 로봇의 동시 동작 전이를 끝까지 승인하지 않았습니다.')
        obs, active = dispatch(sim, neutral, gates.SETTLE, report, item, settling=True)
        if not active:
            return finish('native_environment_stop', '시뮬레이터가 정착 전이를 끝까지 승인하지 않았습니다.')
        report['autonomous_active_transitions'] += STEPS
        report['autonomous_neutral_transitions'] += gates.SETTLE
        item['measured_motion'] = report[motion_key] = measure(geometry, before, moved, obs, tracking, lower=lower, forward=forward)
        step = sim.observation_step
        if step == report['next_review_step']:
            report['activity'] = 'saving_review_slot'
            publish()
            slot = atlas_branch.capture_review_slot(folder, sim, step, obs, source['source_group'])
            item['review_slot'] = slot
            report.setdefault('review_slots', []).append(slot)
            key = f'review-{step:06d}'
            with np.load(folder / 'rollout/checkpoints' / key / f'slot_{key}.npz', allow_pickle=False) as checkpoint:
                latches = [checkpoint[name] if name in checkpoint.files else np.empty(0, dtype=np.int64)
                           for name in LATCH_NAMES]
            item['native_latch_counts'] = report[counts_key] = list(map(len, latches))
            retained = [bool(np.array_equal(saved, initial)) for saved, initial in zip(latches, original, strict=True)]
            item['original_native_attachments_retained'] = report[f'{phase}_original_attachments_retained'] = retained
            report['next_review_step'] += CADENCE
        publish()
