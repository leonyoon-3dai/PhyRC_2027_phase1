"""Orbit the wearer with R0 while holding the garment."""

from pathlib import Path

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_branch, atlas_gate_practice as gates, atlas_plan_hold, atlas_restore_practice as practice
from participant.ops import atlas_r0_clockwise_rear_held as orbit
from participant.ops.atlas_r0_back_lift_held import BACK_SPEED, LIFT_LIMIT_M, lower_candidate
from participant.ops.atlas_r0_retract_held import EXPECTED_GRIPS, native_attachments
from participant.ops.atlas_r1_front_orbit import _fixed_targets
from participant.ops.atlas_r1_hem_regrasp import _rotate, _world_pad
from participant.ops.atlas_r1_left_arm_view import STEP_SECONDS
from participant.ops.atlas_r1_release_retract_face import _bases


PHASE = 'r0_rear_head_lift_back'
ORBIT_LOWER_PHASE = 'r0_orbit_lower'
ORBIT_BACK_LOWER_PHASE = 'r0_orbit_back_lower'
STEPS = orbit.STEPS
CADENCE = orbit.CADENCE
ORBIT_SPEED_MULTIPLIER = 1.5
BACKWARD_ORBIT_HEADING_DEG = 12.
AIM_TOLERANCE_DEG = 4.
AIM_MAX_RAD_S = .12
LIFT_M = .003


def _gripper_axis(obs):
    base = _bases(obs)[0]
    grasp = np.asarray(obs['grasp_pose_base'], dtype=float).reshape(2, 7)[0]
    forward = _rotate(base[3:], _rotate(grasp[3:], np.array([1., 0., 0.])))[:2]
    length = np.linalg.norm(forward)
    if not np.isfinite(length) or length < .25:
        raise ValueError('R0 gripper does not resolve a horizontal pointing direction')
    return forward / length


def _heading_error(geometry, obs):
    """Use the wearer center from the public ground fit as a horizontal aim reference."""
    axis = _gripper_axis(obs)
    delta = np.subtract(geometry['center_world_xy'], _world_pad(obs, 0)[:2])
    return orbit._clockwise(delta, axis)


def _aim_yaw(geometry, obs):
    """Solve the base rotation that aligns the gripper's forward ray with the target."""
    axis = _gripper_axis(obs)
    lateral = np.array([-axis[1], axis[0]])
    base_xy = _bases(obs)[0, :2]
    pad_from_base = _world_pad(obs, 0)[:2] - base_xy
    target_from_base = np.subtract(geometry['center_world_xy'], base_xy)
    radius = np.linalg.norm(target_from_base)
    offset = float(lateral @ pad_from_base)
    if not np.isfinite(radius) or radius <= abs(offset):
        raise ValueError('The public wearer center does not resolve a gripper ray about the R0 base')
    forward_depth = float(np.sqrt(radius**2 - offset**2) - axis @ pad_from_base)
    if forward_depth <= .01:
        raise ValueError('The public wearer center is outside the forward gripper ray at this rear pose')
    yaw = orbit._clockwise(target_from_base, axis) - np.arcsin(offset / radius)
    return float(np.arctan2(np.sin(yaw), np.cos(yaw)))


def _r0_joints(obs):
    return np.asarray(obs['joint_position'], dtype=float).reshape(2, 13)[0]


def start(geometry, obs):
    joints = _r0_joints(obs)
    tracking = orbit.start(geometry, obs)
    tracking.update(initial_extension_m=float(joints[4:8].sum()), r0_extension_change_mm=0.,
                    r0_heading_error_deg=round(float(np.degrees(_heading_error(geometry, obs))), 3),
                    r0_backward_mm=0., r0_lift_mm=0.)
    return tracking


def candidate(geometry, obs, tracking, scales, stage):
    if stage == 'orbit':
        command, plan = orbit.candidate(geometry, obs, tracking, scales, r1_released=True,
                                        speed_multiplier=ORBIT_SPEED_MULTIPLIER)
        return command, dict(plan, purpose=PHASE, worker=0, steps=STEPS)

    command = np.zeros((2, 9), dtype=np.float32)
    plan = dict(purpose=PHASE, motion_stage=stage, worker=0, steps=STEPS, expected_grips=EXPECTED_GRIPS.copy())
    duration_s = STEP_SECONDS * STEPS
    if stage == 'aim':
        angular_rate = scales['BASE_ANGULAR_RATE']
        if not 0. < angular_rate <= 5.:
            raise ValueError('The native R0 base yaw rate is unavailable')
        yaw = _aim_yaw(geometry, obs)
        yaw_rate = float(np.clip(4. * yaw, -AIM_MAX_RAD_S, AIM_MAX_RAD_S))
        command[0, 2] = yaw_rate / angular_rate
        plan.update(r0_heading_error_deg=tracking['r0_heading_error_deg'],
                    projected_base_yaw_deg=round(float(np.degrees(yaw_rate * duration_s)), 4),
                    aim_reference='public_wearer_center_horizontal_projection')
    elif stage == 'lift':
        lift_rate = scales['LIFT_RATE']
        if not 0. < lift_rate <= 2.:
            raise ValueError('The native R0 lift rate is unavailable')
        lift_target = float(_fixed_targets(obs)[0, 0])
        lift = max(0., min(LIFT_M, LIFT_LIMIT_M - lift_target))
        if lift < .0005:
            raise ValueError('The R0 lift lacks travel for the requested slight lift')
        command[0, 3] = lift / (lift_rate * duration_s)
        plan['nominal_r0_lift_mm'] = round(1000. * lift, 3)
    elif stage == 'backward':
        linear_rate = scales['BASE_LINEAR_RATE']
        if not 0. < linear_rate <= 1.:
            raise ValueError('The native R0 base linear rate is unavailable')
        base = _bases(obs)[0]
        axes = np.column_stack([_rotate(base[3:], axis)[:2] for axis in np.eye(3)[:2]])
        backward = np.asarray(tracking['backward_world_xy'])
        local = np.linalg.solve(axes, backward)
        command[0, :2] = BACK_SPEED * local / np.linalg.norm(local)
        travel = float((axes @ command[0, :2]) @ backward) * linear_rate * duration_s
        plan.update(backward_world_xy=tracking['backward_world_xy'], nominal_r0_backward_mm=round(1000. * travel, 3))
    else:
        raise ValueError(f'Unexpected rear dressing stage {stage}')
    return validate_action(command, STEPS), plan


def orbit_lower_candidate(geometry, obs, tracking, scales, *, backward=False, archived_command=None):
    command, plan = orbit.candidate(geometry, obs, tracking, scales, r1_released=True, backward=backward,
                                    archived_command=archived_command)
    lift_command, lift_plan = lower_candidate(obs, tracking, scales, backward=False)
    lower_mm = lift_plan['nominal_lower_mm']
    if archived_command is None:
        command[0, 3] = lift_command[0, 3]
    else:
        archived_lower_mm = -1000. * float(command[0, 3]) * scales['LIFT_RATE'] * STEP_SECONDS * STEPS
        if archived_lower_mm > lower_mm + .002:
            raise ValueError('The archived R0 orbit requires more lift travel than remains available')
        lower_mm = round(archived_lower_mm, 6)
    return validate_action(command, STEPS), dict(
        plan, purpose=ORBIT_BACK_LOWER_PHASE if backward else ORBIT_LOWER_PHASE, worker=0, steps=STEPS,
        nominal_lower_mm=lower_mm, lift_at_limit=lift_plan['lift_at_limit'])


def measure(geometry, before, moved, after, tracking, stage):
    motion = orbit.measure(geometry, before, moved, after, tracking) if stage == 'orbit' else {}
    joints = _r0_joints(after)
    tracking.update(r0_heading_error_deg=round(float(np.degrees(_heading_error(geometry, after))), 3),
                    r0_extension_change_mm=round(1000. * (float(joints[4:8].sum()) - tracking['initial_extension_m']), 3))
    if stage in ('lift', 'backward'):
        tracking['r0_lift_mm'] = round(1000. * (float(joints[3]) - tracking['pre_lift_m']), 3)
    if stage == 'backward':
        offset = _bases(after)[0, :2] - tracking['withdrawal_origin_world_xy']
        tracking['r0_backward_mm'] = round(1000. * float(offset @ tracking['backward_world_xy']), 3)
    return dict(motion, motion_stage=stage, clockwise_deg=tracking['clockwise_deg'],
                remaining_rear_deg=tracking['remaining_rear_deg'],
                r0_heading_error_deg=tracking['r0_heading_error_deg'], r0_lift_mm=tracking['r0_lift_mm'],
                r0_backward_mm=tracking['r0_backward_mm'],
                r0_extension_change_mm=tracking['r0_extension_change_mm'],
                gripper_commands_closed=atlas_skills.closed_grips(after))


def run(folder, source, sim, obs, report, actions, on_update, dispatch):
    slot = practice.OUT / Path(source['slot_path']).relative_to('/output')
    original, counts, retained = native_attachments(slot)
    if atlas_skills.closed_grips(obs) != EXPECTED_GRIPS or not retained:
        raise ValueError('The rear dressing movement requires the original R0 cloth grip and an open, detached R1')

    orbit_only = source.get('source_r0_rear_orbit_only') is True
    orbit_lower = source.get('source_r0_orbit_lower') is True
    orbit_back_lower = source.get('source_r0_orbit_back_lower') is True
    if sum((orbit_only, orbit_lower, orbit_back_lower)) > 1:
        raise ValueError('The source must select one R0 orbit mode')
    repeat_of = source.get('source_r0_orbit_repeat_of')
    repeat_steps = source.get('source_r0_orbit_repeat_transitions')
    repeat_actions = source.get('source_r0_orbit_repeat_actions')
    cycle = STEPS + gates.SETTLE
    if repeat_of is not None or repeat_steps is not None or repeat_actions is not None:
        if (not orbit_back_lower or not isinstance(repeat_of, str) or not practice.RUN.fullmatch(repeat_of)
                or type(repeat_steps) is not int or repeat_steps <= 0 or repeat_steps % cycle
                or not isinstance(repeat_actions, list) or len(repeat_actions) != repeat_steps // cycle
                or sim.observation_step != 0):
            raise ValueError('The R0 orbit repeat requires a saved run ID and a whole number of settled action cycles')
        repeat_actions = [validate_action(action, STEPS) for action in repeat_actions]
        for action in repeat_actions:
            if (action[0, 0] >= 0. or action[0, 2] > 0. or action[0, 3] >= 0.
                    or np.any(action[0, 4:]) or np.any(action[1])):
                raise ValueError('The archived R0 orbit contains motion outside the approved backwards arc and lowering')
        report.update(source_r0_orbit_repeat_of=repeat_of, source_r0_orbit_repeat_transitions=repeat_steps,
                      repeat_of=repeat_of, repeat_target_step=repeat_steps)
    lowering = orbit_lower or orbit_back_lower
    phase = ORBIT_BACK_LOWER_PHASE if orbit_back_lower else ORBIT_LOWER_PHASE if orbit_lower else PHASE
    geometry = source['source_r0_rear_geometry']
    tracking = start(geometry, obs)
    targets = _fixed_targets(obs).copy()
    scales = practice.read(folder / 'rollout/run_metadata.json')['public_interface']['action_scales']
    stage_key, tracking_key, motion_key = f'{phase}_stage', f'{phase}_tracking', f'last_{phase}_motion'
    counts_key, retained_key = f'{phase}_native_latch_counts', f'{phase}_r0_retained_r1_released'
    report.update(working_phase=phase, working_robot=0, next_review_step=CADENCE, r0_rear_geometry=geometry,
                  autonomous_active_transitions=0, autonomous_neutral_transitions=0)
    report.update({f'source_{phase}': True, stage_key: 'orbit', tracking_key: tracking,
                   counts_key: counts, retained_key: retained})
    if orbit_only:
        report['source_r0_rear_orbit_only'] = True
    if lowering:
        tracking.update(initial_lift_m=float(_r0_joints(obs)[3]), lift_at_limit=bool(targets[0, 0] <= 1.e-6))
        report.update({f'{phase}_clockwise_deg': 0., f'{phase}_clockwise_travel_mm': 0.,
                       f'{phase}_r0_lower_mm': 0., f'{phase}_lift_at_limit': tracking['lift_at_limit']})
    if orbit_back_lower:
        # This makes the tangent pass behind the R0 side axis while its base turns with the arc.
        tracking['orbit_heading_offset_rad'] = -float(np.radians(BACKWARD_ORBIT_HEADING_DEG))
        report[f'{phase}_r0_backward_mm'] = 0.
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

    def hold_at_rear():
        report[stage_key] = 'rear_hold'

        def operator_reply():
            note = report['plan_hold']['operator_feedback'][-1]
            return dict(outcome='continue', evidence=note['observation'], cue=note)

        reason = 'R0가 착용자 뒤쪽에 도달해 파지와 팔 자세를 유지하며 다음 지시를 기다립니다.'
        reply = atlas_plan_hold.reassessment_hold(folder, report, sim, reason, operator_reply, publish, operator_only=True)
        report['operator_plan_feedback'] = reply['cue']
        return finish('operator_feedback', reply['evidence'], status='operator_feedback')

    while True:
        practice.check_window()
        step = sim.observation_step
        notes = atlas_plan_hold.live_frame_notes(folder, step, checked=checked, valid=notes_by_frame)
        if notes:
            report['operator_plan_feedback'] = notes[-1]
            return finish('operator_feedback', notes[-1]['observation'], status='operator_feedback')
        if atlas_skills.closed_grips(obs) != EXPECTED_GRIPS:
            return finish('native_grip_changed', 'R0 파지 또는 R1 그리퍼 열림 상태가 바뀌었습니다.')
        current = _fixed_targets(obs)
        if (not np.allclose(current[0, 1:], targets[0, 1:], rtol=0., atol=1.e-5)
                or not np.allclose(current[1], targets[1], rtol=0., atol=1.e-5)):
            return finish('native_fixed_target_changed', 'R0의 팔 길이·손목 또는 R1의 관절 목표가 바뀌었습니다.')
        if repeat_steps is not None and step >= repeat_steps:
            if step != repeat_steps:
                raise RuntimeError('R0 orbit repeat passed its settled transition limit')
            report[f'{phase}_repeat_completed_step'] = step
            return finish('repeat_completed', f'{repeat_of} 반복 시연의 {step}전이를 완료했습니다.', status='completed')

        stage = report[stage_key]
        if not lowering and stage == 'orbit' and tracking['remaining_rear_deg'] <= orbit.REAR_TOLERANCE_DEG:
            report[f'{PHASE}_rear_arrival_step'] = step
            if orbit_only:
                return hold_at_rear()
            stage = report[stage_key] = 'aim'
        if stage == 'aim' and abs(tracking['r0_heading_error_deg']) <= AIM_TOLERANCE_DEG:
            stage = report[stage_key] = 'lift'
            tracking['pre_lift_m'] = float(_r0_joints(obs)[3])
            report[f'{PHASE}_aim_aligned_step'] = step
        try:
            if lowering:
                archived = repeat_actions[step // cycle] if repeat_actions is not None else None
                command, plan = orbit_lower_candidate(geometry, obs, tracking, scales, backward=orbit_back_lower,
                                                       archived_command=archived)
                if archived is not None:
                    plan.update(archived_run=repeat_of, archived_start_step=step)
            else:
                command, plan = candidate(geometry, obs, tracking, scales, stage)
        except (ValueError, np.linalg.LinAlgError) as exc:
            return finish('native_command_unavailable', str(exc))
        item = dict(index=len(actions), start_step=step, phase=phase, operator_authorized=True,
                    model=None, effort=None, decision=plan)
        actions.append(item)
        report.update(activity='executing_action', decision_count=len(actions))
        publish()
        before = obs
        moved, active = dispatch(sim, command, STEPS, report, item, settling=False)
        obs = moved
        if not active:
            return finish('native_environment_stop', '시뮬레이터가 R0 동작 전이를 끝까지 승인하지 않았습니다.')
        obs, active = dispatch(sim, neutral, gates.SETTLE, report, item, settling=True)
        if not active:
            return finish('native_environment_stop', '시뮬레이터가 정착 전이를 끝까지 승인하지 않았습니다.')
        report['autonomous_active_transitions'] += STEPS
        report['autonomous_neutral_transitions'] += gates.SETTLE
        motion = measure(geometry, before, moved, obs, tracking, stage)
        if lowering:
            target_after = float(_fixed_targets(obs)[0, 0])
            target_delta_mm = 1000. * (float(_fixed_targets(before)[0, 0]) - target_after)
            tracking['lift_at_limit'] = (target_after <= 1.e-6 or plan['lift_at_limit']
                                         or target_delta_mm + .002 < plan['nominal_lower_mm'])
            motion.update(r0_lower_mm=round(1000. * (tracking['initial_lift_m'] - float(_r0_joints(obs)[3])), 3),
                          r0_lift_target_change_mm=round(target_delta_mm, 3), lift_at_limit=tracking['lift_at_limit'])
            report.update({f'{phase}_clockwise_deg': motion['clockwise_deg'],
                           f'{phase}_clockwise_travel_mm': motion['total_clockwise_travel_mm'],
                           f'{phase}_r0_lower_mm': motion['r0_lower_mm'],
                           f'{phase}_lift_at_limit': motion['lift_at_limit']})
        if orbit_back_lower:
            base = _bases(before)[0]
            forward = _rotate(base[3:], np.array([1., 0., 0.]))[:2]
            offset = _bases(obs)[0, :2] - base[:2]
            pulse_backward = -1000. * float(offset @ forward) / np.linalg.norm(forward)
            tracking['r0_backward_mm'] += pulse_backward
            motion.update(r0_backward_mm=round(tracking['r0_backward_mm'], 3),
                          r0_pulse_backward_mm=round(pulse_backward, 3))
            report[f'{phase}_r0_backward_mm'] = motion['r0_backward_mm']
        item['measured_motion'] = report[motion_key] = motion
        step = sim.observation_step
        if stage == 'lift':
            tracking['backward_world_xy'] = (-_gripper_axis(obs)).tolist()
            tracking['withdrawal_origin_world_xy'] = _bases(obs)[0, :2].tolist()
            report[f'{PHASE}_lift_settled_step'] = step
            report[stage_key] = 'backward'
        if step == report['next_review_step']:
            report['activity'] = 'saving_review_slot'
            publish()
            saved = atlas_branch.capture_review_slot(folder, sim, step, obs, source['source_group'])
            item['review_slot'] = saved
            report.setdefault('review_slots', []).append(saved)
            key = f'review-{step:06d}'
            attached, counts, retained = native_attachments(folder / 'rollout/checkpoints' / key / f'slot_{key}.npz')
            item['native_latch_counts'] = report[counts_key] = counts
            item[retained_key] = report[retained_key] = bool(retained and np.array_equal(attached, original))
            report['next_review_step'] += CADENCE
            if not report[retained_key]:
                return finish('native_grip_changed', '정착 저장점에서 R0의 기존 천 파지와 R1의 분리를 확인하지 못했습니다.')
        publish()
