"""Adjust the R0 base or lift while holding the garment."""

from pathlib import Path

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_branch, atlas_gate_practice as gates, atlas_plan_hold, atlas_restore_practice as practice
from participant.ops.atlas_r0_retract_held import EXPECTED_GRIPS, native_attachments
from participant.ops.atlas_r1_front_orbit import _fixed_targets
from participant.ops.atlas_r1_hem_regrasp import _rotate, _world_pad
from participant.ops.atlas_r1_left_arm_view import STEP_SECONDS
from participant.ops.atlas_r1_lower_then_yaw import FORWARD_SPEED, LIFT_UPPER_LIMIT_M, _r1_heading, _r1_joint_values
from participant.ops.atlas_shared_forward_held import _clearance as _dual_clearance


PHASE = 'r0_back_lift_held'
LOWER_PHASE = 'r0_backward_lower'
LOWER_ONLY_PHASE = 'r0_lower_only'
SLOW_FORWARD_PHASE = 'r0_slow_forward'
LOCAL_BACKWARD_PHASE = 'r0_local_backward'
BACK_R1_RAISE_PHASE = 'r0_back_r1_raise'
STEPS = 2
CADENCE = 40
LIFT_PERIOD_TRANSITIONS = 2 * (STEPS + gates.SETTLE)
BACK_SPEED = .055
LIFT_SPEED = .02
LIFT_LIMIT_M = 1.2  # Upper limit of the lift_joint in the Stretch4 simulator asset.
LOCAL_BACK_SPEED = .09
LOCAL_SLOW_FORWARD_SPEED = LOCAL_BACK_SPEED / 2.
LOWER_PER_PULSE_M = .0005
HELD_CONTACT_TOLERANCE_M = .001


def start(obs, *, base_local=False):
    base = np.asarray(obs['base_pose_world'], dtype=float).reshape(2, 7)[0]
    forward_axis = np.array([1., 0., 0.])
    if not base_local:
        grip = np.asarray(obs['grasp_pose_base'], dtype=float).reshape(2, 7)[0]
        forward_axis = _rotate(grip[3:], forward_axis)
    forward = _rotate(base[3:], forward_axis)[:2]
    length = np.linalg.norm(forward)
    if not np.isfinite(length) or length < .25:
        raise ValueError('The restored R0 pose does not define a horizontal withdrawal direction')
    joints = np.asarray(obs['joint_position'], dtype=float).reshape(2, 13)[0]
    return dict(backward_world_xy=(-forward / length).tolist(), initial_pose=practice.recorded_pose(obs),
                initial_pad_world_xyz=_world_pad(obs, 0).tolist(), fixed_targets=_fixed_targets(obs).tolist(),
                initial_lift_m=float(joints[3]), initial_extension_m=float(joints[4:8].sum()),
                r0_backward_mm=0., r0_lift_mm=0., r0_extension_change_mm=0.)


def candidate(obs, tracking, scales, step, *, lift_enabled=True):
    linear_rate, lift_rate = scales['BASE_LINEAR_RATE'], scales['LIFT_RATE']
    if not (0. < linear_rate <= 1. and 0. < lift_rate <= 2.):
        raise ValueError('The native R0 base and lift rates are unavailable')
    base = np.asarray(obs['base_pose_world'], dtype=float).reshape(2, 7)[0]
    axes = np.column_stack([_rotate(base[3:], axis)[:2] for axis in np.eye(3)[:2]])
    if abs(np.linalg.det(axes)) < .5:
        raise ValueError('The public R0 base orientation does not resolve horizontal withdrawal')
    backward = np.asarray(tracking['backward_world_xy'])
    local = np.linalg.solve(axes, backward)
    duration_s = STEP_SECONDS * STEPS
    lift_target = float(_fixed_targets(obs)[0, 0])
    lift_headroom = max(0., LIFT_LIMIT_M - lift_target)
    lift = (min(LIFT_SPEED, lift_headroom / (lift_rate * duration_s))
            if lift_enabled and step % LIFT_PERIOD_TRANSITIONS == 0 else 0.)
    action = np.zeros((2, 9), dtype=np.float32)
    action[0, :2] = BACK_SPEED * local / np.linalg.norm(local)
    action[0, 3] = lift
    travel = float((axes @ action[0, :2]) @ backward) * linear_rate * duration_s
    plan = dict(purpose=PHASE, worker=0, steps=STEPS, expected_grips=EXPECTED_GRIPS.copy(),
                backward_world_xy=tracking['backward_world_xy'], nominal_backward_mm=round(1000. * travel, 3),
                nominal_lift_mm=round(1000. * lift * lift_rate * duration_s, 3),
                lift_at_limit=lift_headroom <= 1.e-6)
    return validate_action(action, STEPS), plan


def lower_candidate(obs, tracking, scales, *, backward=True, keep_both=False, r1_forward=False, r1_raise=False):
    lift_rate = scales['LIFT_RATE']
    linear_rate = scales['BASE_LINEAR_RATE'] if backward or r1_forward else 0.
    lift_target = float(_fixed_targets(obs)[0, 0])
    if (not 0. < lift_rate <= 2. or not np.isfinite(lift_target)
            or (backward or r1_forward) and not 0. < linear_rate <= 1.):
        raise ValueError('R0 베이스와 리프트 속도 또는 목표를 확인하지 못했습니다.')
    duration_s = STEP_SECONDS * STEPS
    lower = 0. if tracking['lift_at_limit'] else min(LOWER_PER_PULSE_M, max(0., lift_target))
    action = np.zeros((2, 9),dtype=np.float32)
    action[0, 3] = -lower / (lift_rate * duration_s)
    plan = dict(purpose=LOWER_PHASE if backward else LOWER_ONLY_PHASE,
                worker=0, steps=STEPS, expected_grips=[True, keep_both],
                nominal_lower_mm=1000. * lower, lift_at_limit=lower == 0.)
    if backward:
        speed = LOCAL_SLOW_FORWARD_SPEED if keep_both else LOCAL_BACK_SPEED
        action[0, 0] = -speed
        plan.update(backward_world_xy=tracking['backward_world_xy'],
                    nominal_backward_mm=round(1000. * speed * linear_rate * duration_s, 3))
    if r1_forward:
        action[1, 0] = FORWARD_SPEED
        plan.update(purpose='lower_r0_and_advance_r1', workers=[0, 1],
                    nominal_r1_forward_mm=round(1000. * FORWARD_SPEED * linear_rate * duration_s, 3))
    if r1_raise:
        rise = min(LOWER_PER_PULSE_M, max(0., LIFT_UPPER_LIMIT_M - float(_fixed_targets(obs)[1, 0])))
        action[1, 3] = rise / (lift_rate * duration_s)
        plan.update(purpose='lower_r0_and_raise_r1', workers=[0, 1], nominal_r1_raise_mm=1000. * rise)
    return validate_action(action, STEPS), plan


def local_base_candidate(tracking, scales, *, backward):
    linear_rate = scales['BASE_LINEAR_RATE']
    if not 0. < linear_rate <= 1.:
        raise ValueError('R0 베이스의 이동 속도 범위를 확인하지 못했습니다.')
    speed = -LOCAL_BACK_SPEED if backward else LOCAL_SLOW_FORWARD_SPEED
    phase = LOCAL_BACKWARD_PHASE if backward else SLOW_FORWARD_PHASE
    direction = 'backward' if backward else 'forward'
    action = np.zeros((2, 9), dtype=np.float32)
    action[0, 0] = speed
    axis = tracking['backward_world_xy'] if backward else (-np.asarray(tracking['backward_world_xy'])).tolist()
    nominal_mm = 1000. * abs(speed) * linear_rate * STEP_SECONDS * STEPS
    return validate_action(action, STEPS), dict(
        purpose=phase, worker=0, steps=STEPS, expected_grips=EXPECTED_GRIPS.copy(),
        **{f'{direction}_world_xy': axis, f'nominal_{direction}_mm': round(nominal_mm, 3)})


def _back_raise_clearance(geometry, obs, minimums, movement=(0., 0.), rise=0.):
    clearance = None
    for fraction in (0., .35, .7, 1.05, 1.4) if rise or any(movement) else (0.,):
        bases = np.asarray(obs['base_pose_world'], dtype=float).reshape(2, 7).copy()
        grasp = np.asarray(obs['grasp_pose_base'], dtype=float).reshape(2, 7).copy()
        tips = np.asarray(obs['fingertip_position_base'], dtype=float).reshape(2, 2, 3).copy()
        bases[0, :2] += fraction * np.asarray(movement)
        grasp[1, 2] += fraction * rise
        tips[1, :, 2] += fraction * rise
        scene = dict(obs, base_pose_world=bases, grasp_pose_base=grasp, fingertip_position_base=tips)
        margins, below = _dual_clearance(geometry, scene)
        for robot, values in margins.items():
            for key, distance in values.items():
                if not np.isfinite(distance) or key in below[robot] and distance < minimums[robot].get(key, np.inf):
                    raise ValueError('The joint movement would exceed a chassis or saved cloth-contact clearance')
        if clearance is None:
            clearance = margins
        else:
            for robot, values in margins.items():
                clearance[robot] = {key: min(value, clearance[robot][key]) for key, value in values.items()}
    return clearance


def back_raise_candidate(geometry, obs, tracking, scales):
    """Command just R0 reverse and R1 lift, with both changes in the same pulse."""
    linear_rate, lift_rate = scales['BASE_LINEAR_RATE'], scales['LIFT_RATE']
    target = float(_fixed_targets(obs)[1, 0])
    orientation = np.asarray(obs['base_pose_world'], dtype=float).reshape(2, 7)[0, 3:]
    if (not 0. < linear_rate <= 1. or not 0. < lift_rate <= 2. or not np.isfinite(target)
            or not np.isclose(np.linalg.norm(orientation), 1., atol=.01)):
        raise ValueError('Native R0 reverse or R1 lift inputs are invalid')
    rise = min(LOWER_PER_PULSE_M, LIFT_UPPER_LIMIT_M - target)
    if rise <= 1.e-6:
        raise ValueError('R1 is at its lift limit')
    dt = STEP_SECONDS * STEPS
    reverse = -_rotate(orientation, np.array([1., 0., 0.]))[:2]
    if reverse @ np.asarray(tracking['backward_world_xy']) < .95:
        raise ValueError('The R0 chassis heading no longer matches the original straight reverse direction')
    action = np.zeros((2, 9), dtype=np.float32)
    action[0, 0] = -LOCAL_SLOW_FORWARD_SPEED
    action[1, 3] = rise / (dt * lift_rate)
    movement = dt * linear_rate * LOCAL_SLOW_FORWARD_SPEED * reverse
    margins = _back_raise_clearance(geometry, obs, tracking['contact_minimums'], movement, rise)
    plan = dict(purpose=BACK_R1_RAISE_PHASE, workers=[0, 1], steps=STEPS, expected_grips=[True, True],
                backward_world_xy=tracking['backward_world_xy'], nominal_backward_mm=round(1000. * np.linalg.norm(movement), 3),
                nominal_r1_raise_mm=1000. * rise, predicted_clearance=margins)
    return validate_action(action, STEPS), plan


def slow_forward_candidate(tracking, scales):
    return local_base_candidate(tracking, scales, backward=False)


def measure(before, after, tracking):
    axis = np.asarray(tracking['backward_world_xy'])
    cross = np.array([-axis[1], axis[0]])
    end = np.asarray(after['base_pose_world'], dtype=float).reshape(2, 7)[0, :2]
    previous = np.asarray(before['base_pose_world'], dtype=float).reshape(2, 7)[0, :2]
    initial = np.asarray(tracking['initial_pose']['base_pose_world'])[0, :2]
    joints = np.asarray(after['joint_position'], dtype=float).reshape(2, 13)[0]
    initial_pad = np.asarray(tracking['initial_pad_world_xyz'])
    pad = _world_pad(after, 0)
    pose = practice.pose_change(tracking['initial_pose'], after)
    tracking.update(r0_backward_mm=round(1000. * float((end - initial) @ axis), 3),
                    r0_lift_mm=round(1000. * (float(joints[3]) - tracking['initial_lift_m']), 3),
                    r0_extension_change_mm=round(1000. * (float(joints[4:8].sum()) - tracking['initial_extension_m']), 3))
    return dict(r0_backward_mm=tracking['r0_backward_mm'], r0_lift_mm=tracking['r0_lift_mm'],
                r0_extension_change_mm=tracking['r0_extension_change_mm'],
                r0_pulse_backward_mm=round(1000. * float((end - previous) @ axis), 3),
                r0_cross_track_mm=round(1000. * float((end - initial) @ cross), 3),
                r0_gripper_height_change_mm=round(1000. * float(pad[2] - initial_pad[2]), 3),
                r0_lift_target_m=float(_fixed_targets(after)[0, 0]),
                chassis_rotation_deg=np.round(pose['base_pose_world_rotation_deg'], 4).tolist(),
                r1_chassis_drift_mm=round(1000. * pose['base_pose_world_translation_m'][1], 3),
                gripper_commands_closed=atlas_skills.closed_grips(after))


def run(folder, source, sim, obs, report, actions, on_update, dispatch):
    slot_path = practice.OUT / Path(source['slot_path']).relative_to('/output')
    keep_both = source.get('source_r0_keep_both_grips') is True
    direct_backward_lower = keep_both and source.get('source_r0_backward_lower_without_review_holds') is True
    expected_grips = [True, keep_both]
    if keep_both:
        from participant.ops.atlas_review_slot_source import verify_r1_holding_attachments

        verify_r1_holding_attachments(slot_path, slot_path, [256, 256])
        counts, retained = [256, 256], True
    else:
        original, counts, retained = native_attachments(slot_path)
    if atlas_skills.closed_grips(obs) != expected_grips or not retained:
        raise ValueError('The R0 motion requires its original cloth attachments and gripper commands')

    withdraw_only = source.get('source_r0_withdraw_only') is True
    backward_lower = source.get('source_r0_backward_lower') is True
    r1_forward = backward_lower and source.get('source_r0_lower_r1_forward') is True
    lower_only = source.get('source_r0_lower_only') is True
    r1_raise = lower_only and source.get('source_r0_lower_r1_raise') is True
    slow_forward = source.get('source_r0_slow_forward') is True
    local_backward = source.get('source_r0_local_backward') is True
    back_r1_raise = source.get('source_r0_back_r1_raise') is True
    if back_r1_raise and not (local_backward and keep_both and not (slow_forward or backward_lower or lower_only or withdraw_only)):
        raise ValueError('R0 reverse with R1 lift requires its distinct motion and both original grasps')
    repeat_steps = source.get('source_r0_lower_repeat_transitions')
    repeat_actions = source.get('source_r0_lower_repeat_actions')
    cadence = STEPS + gates.SETTLE
    if repeat_steps is not None:
        if (not lower_only or type(repeat_steps) is not int or repeat_steps < cadence
                or repeat_steps % cadence or not isinstance(repeat_actions, list)
                or len(repeat_actions) != repeat_steps // cadence):
            raise ValueError('Invalid archived R0 lift repeat boundary')
        repeat_actions = [validate_action(action, STEPS) for action in repeat_actions]
        for action in repeat_actions:
            fixed = action.copy()
            fixed[0, 3] = 0.
            if action[0, 3] >= 0. or np.any(fixed):
                raise ValueError('Archived R0 lift repeat contains another motion')
    local_translation = slow_forward or local_backward
    lowering = backward_lower or lower_only
    if back_r1_raise:
        phase = BACK_R1_RAISE_PHASE
    elif local_translation:
        phase = LOCAL_BACKWARD_PHASE if local_backward else SLOW_FORWARD_PHASE
    elif lowering:
        phase = LOWER_ONLY_PHASE if lower_only else LOWER_PHASE
    else:
        phase = PHASE
    fixed_r0 = slice(None) if withdraw_only or local_translation else slice(1, None)
    fixed_r1 = slice(1, None) if r1_raise or back_r1_raise else slice(None)
    tracking = start(obs, base_local=lowering or local_translation)
    targets = np.asarray(tracking['fixed_targets'])
    geometry = source['source_r0_rear_geometry']
    if back_r1_raise:
        initial_clearance, below = _dual_clearance(geometry, obs)
        # Only the existing held cloth can start inside the open-gripper floors.
        tracking['contact_minimums'] = {
            robot: {key: initial_clearance[robot][key] - HELD_CONTACT_TOLERANCE_M
                    for key in keys if not key.startswith('base_')}
            for robot, keys in below.items()
        }
    if r1_forward:
        r1_axis = _r1_heading(obs)
        r1_start = np.asarray(tracking['initial_pose']['base_pose_world'])[1, :2]
    scales = practice.read(folder / 'rollout/run_metadata.json')['public_interface']['action_scales']
    tracking_key, motion_key, counts_key = f'{phase}_tracking', f'last_{phase}_motion', f'{phase}_native_latch_counts'
    retained_key = f'{phase}_both_grips_retained' if keep_both else f'{phase}_r0_retained_r1_released'
    report.update(working_phase=phase, working_robot=0, next_review_step=CADENCE,
                  r0_rear_geometry=geometry,
                  autonomous_active_transitions=0, autonomous_neutral_transitions=0)
    report.update({f'source_{phase}': True, tracking_key: tracking, counts_key: counts, retained_key: retained})
    if r1_forward:
        report.update(working_phase='r0_lower_r1_forward', working_robots=[0, 1],
                      r0_backward_lower_r1_forward_mm=0.)
    if r1_raise:
        initial_r1_lift = float(_r1_joint_values(obs)[0])
        report.update(working_phase='r0_lower_r1_raise', working_robots=[0, 1],
                      r0_lower_only_r1_raise_mm=0.)
    if back_r1_raise:
        initial_r1_lift = float(_r1_joint_values(obs)[0])
        report.update(working_robots=[0, 1], r0_back_r1_raise_r1_raise_mm=0.)
    if repeat_steps is not None:
        report.update(repeat_of=source['source_r0_lower_repeat_of'], repeat_target_step=repeat_steps)
    if withdraw_only:
        report['source_r0_withdraw_only'] = True
    if lowering:
        tracking['lift_at_limit'] = bool(targets[0, 0] <= 1.e-6)
        report.update({f'{phase}_r0_lower_mm': 0., f'{phase}_lift_at_limit': tracking['lift_at_limit']})
    if backward_lower or local_backward:
        report[f'{phase}_r0_backward_mm'] = 0.
    if slow_forward:
        report['r0_slow_forward_r0_forward_mm'] = 0.
    neutral = np.zeros((2, 9), dtype=np.float32)
    checked, notes_by_frame = set(), {}

    def publish():
        practice.write(folder / 'actions.json', actions)
        gates.write_report(folder, report, on_update)

    def finish(cause, evidence, *, status='uncertain'):
        r0, r1 = atlas_skills.closed_grips(obs)
        report.update(closure_reason=f'{phase}_{cause}', closure_evidence=evidence,
                      terminal_r0_gripper_closed=r0, terminal_r1_gripper_closed=r1)
        publish()
        return status

    def confirm_attachments():
        atlas_branch.check_native_attachments(folder, sim, obs, source['source_group'], slot_path, counts)
        report[f'{phase}_native_latch_observation_step'] = sim.observation_step

    if back_r1_raise:
        try:
            confirm_attachments()
        except (KeyError, OSError, RuntimeError, ValueError) as exc:
            return finish('native_grip_unconfirmed', str(exc))
    while True:
        practice.check_window()
        step = sim.observation_step
        limit = source.get('source_post_close_translation_steps')
        if limit and step >= limit:
            return finish('requested_distance_check',
                          '승인된 직선 이동의 첫 40전이에서 정착해 다음 지시를 기다립니다.', status='completed')
        notes = atlas_plan_hold.live_frame_notes(folder, step, checked=checked, valid=notes_by_frame)
        if notes:
            report['operator_plan_feedback'] = notes[-1]
            return finish('operator_feedback', notes[-1]['observation'], status='operator_feedback')
        if repeat_steps is not None and step >= repeat_steps:
            return finish('repeat_boundary_reached', f'원본과 같은 {repeat_steps}전이에서 R0 팔 하강을 마쳤습니다.',
                          status='completed')
        if not direct_backward_lower and atlas_skills.closed_grips(obs) != expected_grips:
            return finish('native_grip_changed', '기존 그리퍼 상태가 바뀌었습니다.')
        current = _fixed_targets(obs)
        if not direct_backward_lower and (not np.allclose(current[0, fixed_r0], targets[0, fixed_r0], rtol=0., atol=1.e-5)
                or not np.allclose(current[1, fixed_r1], targets[1, fixed_r1], rtol=0., atol=1.e-5)):
            evidence = ('R0 또는 R1의 지정된 팔 관절 목표가 바뀌었습니다.' if local_translation else
                        'R0의 팔 길이·손목 또는 R1의 관절 목표가 바뀌었습니다.')
            return finish('native_fixed_target_changed', evidence)

        if (lower_only or keep_both) and tracking.get('lift_at_limit'):
            return finish('lift_limit', 'R0 리프트의 하한에 도달해 정착 자세에서 하강을 마쳤습니다.', status='completed')
        if (r1_raise or back_r1_raise) and LIFT_UPPER_LIMIT_M - current[1, 0] <= 1.e-6:
            return finish('lift_limit', 'R1 리프트의 상한에 도달했습니다.', status='completed')
        if back_r1_raise:
            try:
                action, plan = back_raise_candidate(geometry, obs, tracking, scales)
            except ValueError as error:
                return finish('native_command_unavailable', str(error))
        elif local_translation or lowering:
            try:
                action, plan = (local_base_candidate(tracking, scales, backward=local_backward) if local_translation else
                                lower_candidate(obs, tracking, scales, backward=backward_lower and not r1_forward,
                                                keep_both=keep_both, r1_forward=r1_forward, r1_raise=r1_raise))
            except ValueError as error:
                return finish('native_command_unavailable', str(error))
        else:
            action, plan = candidate(obs, tracking, scales, step, lift_enabled=not withdraw_only)
        if repeat_steps is not None:
            action = repeat_actions[step // cadence]
            plan.update(repeat_of=report['repeat_of'], nominal_lower_mm=-1000. * float(action[0, 3])
                        * scales['LIFT_RATE'] * STEP_SECONDS * STEPS)
        item = dict(index=len(actions), start_step=step, phase=report['working_phase'], operator_authorized=True,
                    model=None, effort=None, decision=plan)
        actions.append(item)
        report.update(activity='executing_action', decision_count=len(actions))
        publish()
        before = obs
        moved, active = dispatch(sim, action, STEPS, report, item, settling=False)
        obs = moved
        if not active:
            evidence = ('시뮬레이터가 R0 전진 전이를 끝까지 승인하지 않았습니다.' if slow_forward else
                        '시뮬레이터가 R0 후진 전이를 끝까지 승인하지 않았습니다.' if local_backward else
                        '시뮬레이터가 R0 리프트 하강 전이를 끝까지 승인하지 않았습니다.' if lower_only else
                        '시뮬레이터가 R0 후진과 높이 조절 전이를 끝까지 승인하지 않았습니다.')
            return finish('native_environment_stop', evidence)
        obs, active = dispatch(sim, neutral, gates.SETTLE, report, item, settling=True)
        if not active:
            return finish('native_environment_stop', '시뮬레이터가 정착 전이를 끝까지 승인하지 않았습니다.')
        report['autonomous_active_transitions'] += STEPS
        report['autonomous_neutral_transitions'] += gates.SETTLE
        motion = measure(before, obs, tracking)
        if lowering:
            target_before = float(_fixed_targets(before)[0, 0])
            target_after = motion['r0_lift_target_m']
            actual_lower_mm = 1000. * (target_before - target_after)
            # Detect the simulator's lift clamp from the acknowledged controller target.
            tracking['lift_at_limit'] = (target_after <= 1.e-6
                                         or not (r1_forward or r1_raise) and actual_lower_mm + .002 < plan['nominal_lower_mm']
                                         or plan['lift_at_limit'])
            motion.update(r0_lower_mm=round(-motion['r0_lift_mm'], 3),
                          r0_lift_target_change_mm=round(actual_lower_mm, 3), lift_at_limit=tracking['lift_at_limit'])
            report.update({f'{phase}_r0_lower_mm': motion['r0_lower_mm'],
                           f'{phase}_lift_at_limit': motion['lift_at_limit']})
        if backward_lower or local_backward:
            report[f'{phase}_r0_backward_mm'] = motion['r0_backward_mm']
        if slow_forward:
            motion['r0_forward_mm'] = -motion.pop('r0_backward_mm')
            motion['r0_pulse_forward_mm'] = -motion.pop('r0_pulse_backward_mm')
            motion['r0_cross_track_mm'] = -motion['r0_cross_track_mm']
            report['r0_slow_forward_r0_forward_mm'] = motion['r0_forward_mm']
        if r1_forward:
            r1_position = np.asarray(obs['base_pose_world']).reshape(2, 7)[1, :2]
            motion['r1_forward_mm'] = round(1000. * float((r1_position - r1_start) @ r1_axis), 3)
            report[f'{phase}_r1_forward_mm'] = motion['r1_forward_mm']
        if r1_raise or back_r1_raise:
            motion['r1_raise_mm'] = round(1000. * (float(_r1_joint_values(obs)[0]) - initial_r1_lift), 3)
            report[f'{phase}_r1_raise_mm'] = motion['r1_raise_mm']
        item['measured_motion'] = report[motion_key] = motion
        step = sim.observation_step
        if back_r1_raise:
            actual_rise_mm = 1000. * float(_fixed_targets(obs)[1, 0] - current[1, 0])
            pulse_rise_mm = 1000. * float(_r1_joint_values(obs)[0] - _r1_joint_values(before)[0])
            motion['r1_lift_target_change_mm'] = round(actual_rise_mm, 3)
            motion['r1_pulse_raise_mm'] = round(pulse_rise_mm, 3)
            if any(atlas_skills.closed_grips(scene) != expected_grips for scene in (moved, obs)):
                return finish('native_grip_changed', '두 그리퍼의 기존 파지 명령 중 하나가 바뀌었습니다.')
            if any(not np.allclose(_fixed_targets(scene)[robot, fixed], targets[robot, fixed], rtol=0., atol=1.e-5)
                   for scene in (moved, obs) for robot, fixed in ((0, fixed_r0), (1, fixed_r1))):
                return finish('native_fixed_target_changed', '고정하기로 한 팔 또는 집게 목표가 바뀌었습니다.')
            if (abs(motion['r0_cross_track_mm']) > 10. or motion['r1_chassis_drift_mm'] > 10.
                    or max(motion['chassis_rotation_deg']) > 2.):
                return finish('native_chassis_drift', 'R0 직선 후진 경로 또는 R1 고정 자세에서 벗어났습니다.')
            try:
                _back_raise_clearance(geometry, moved, tracking['contact_minimums'])
                motion['measured_clearance'] = _back_raise_clearance(geometry, obs, tracking['contact_minimums'])
            except ValueError as exc:
                return finish('native_clearance_changed', str(exc))
            if motion['r0_pulse_backward_mm'] <= 0. or actual_rise_mm <= 0. or pulse_rise_mm <= 0.:
                return finish('native_direction_unconfirmed', 'R0 후진과 R1 상승이 함께 진행됐는지 확인되지 않았습니다.')
            if step == cadence:
                try:
                    confirm_attachments()
                except (KeyError, OSError, RuntimeError, ValueError) as exc:
                    return finish('native_grip_unconfirmed', str(exc))
            if actual_rise_mm + .002 < plan['nominal_r1_raise_mm']:
                return finish('lift_limit', 'R1 리프트가 승인한 상승량에 못 미쳐 두 동작을 정착 자세에서 종료했습니다.',
                              status='completed')
        if step == report['next_review_step']:
            report['activity'] = 'saving_review_slot'
            publish()
            slot = atlas_branch.capture_review_slot(folder, sim, step, obs, source['source_group'])
            item['review_slot'] = slot
            report.setdefault('review_slots', []).append(slot)
            key = f'review-{step:06d}'
            saved_slot = folder / 'rollout/checkpoints' / key / f'slot_{key}.npz'
            if keep_both:
                retained = True
                try:
                    verify_r1_holding_attachments(saved_slot, slot_path, counts)
                except ValueError:
                    retained = False
            else:
                current, counts, retained = native_attachments(saved_slot)
                retained = bool(retained and np.array_equal(current, original))
            item['native_latch_counts'] = report[counts_key] = counts
            item[retained_key] = report[retained_key] = retained
            report['next_review_step'] += CADENCE
            if not direct_backward_lower and not report[retained_key]:
                return finish('native_grip_changed', '정착 저장점에서 기존 옷감 파지 상태가 바뀌었습니다.')
        publish()
