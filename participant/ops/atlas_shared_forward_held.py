"""Run operator-directed chassis translations with the selected cloth holds."""

from pathlib import Path

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_branch, atlas_gate_practice as gates, atlas_plan_hold, atlas_restore_practice as practice
from participant.ops import atlas_r1_left_arm_view as view
from participant.ops.atlas_r1_front_orbit import _fixed_targets
from participant.ops.atlas_r1_release_retract_face import _angle, _bases


PHASE = 'shared_forward_held'
OPPOSED_PHASE = 'r0_back_r1_forward'
RELEASE_PHASE = 'r1_release_r0_back'
OPEN, BACK = f'{RELEASE_PHASE}_open', f'{RELEASE_PHASE}_back'
STEPS = 2
CADENCE = 40
RELEASE_SETTLE = 10
SPEED = .09
LATCH_NAMES = ('r0_grab_idx', 'r1_grab_idx')


def start(obs):
    axis = view.gripper_forward_start(obs)['axis_world_xy']
    return dict(axis_world_xy=axis, start_base_poses=_bases(obs).tolist(), initial_targets=_fixed_targets(obs).tolist(),
                total_forward_mm=[0., 0.], shared_forward_mm=0., forward_difference_mm=0., cross_track_mm=[0., 0.])


def _clearance(geometry, obs, movement=None):
    original = _bases(obs)
    original_grasps = np.asarray(obs['grasp_pose_base']).reshape(2, 7)
    original_tips = np.asarray(obs['fingertip_position_base']).reshape(2, 2, 3)
    minima = [dict.fromkeys(view.CLEARANCE_FLOORS, float('inf')) for _ in range(2)]
    for fraction in ((0.,) if movement is None else (0., .35, .7, 1.05, 1.4)):
        poses = original.copy()
        if movement is not None:
            poses[:, :2] += fraction * movement
        for robot, order in enumerate(([1, 0], [0, 1])):
            scene = dict(obs, base_pose_world=poses[order], grasp_pose_base=original_grasps[order],
                         fingertip_position_base=original_tips[order])
            current = view._clearance(geometry, scene)
            minima[robot] = {key: min(value, minima[robot][key]) for key, value in current.items()}
    rounded, below = {}, {}
    for robot, values in enumerate(minima):
        names = dict(base_r0_m='base_other_robot_m', fingertip_r0_m='fingertip_other_robot_m')
        rounded[f'r{robot}'] = {names.get(key, key): round(value, 4) for key, value in values.items()}
        below[f'r{robot}'] = [names.get(key, key) for key, floor in view.CLEARANCE_FLOORS.items() if values[key] < floor]
    return rounded, below


def candidate(geometry, obs, tracking, linear_rate):
    if not np.isfinite(linear_rate) or not 0. < linear_rate <= 1.:
        raise ValueError('The native planar base rates are unavailable')
    axis = np.asarray(tracking['axis_world_xy'])
    positions = (_bases(obs)[:, :2] - np.asarray(tracking['start_base_poses'])[:, :2]) @ axis
    correction = float(np.clip(3. * (positions[0] - positions[1]), -.2, .2))
    speeds = SPEED * np.array([1. - correction, 1. + correction])
    action = np.zeros((2, 9), dtype=np.float32)
    movement = np.zeros((2, 2))
    for robot, base in enumerate(_bases(obs)):
        axes = np.column_stack([view._rotate(base[3:], direction)[:2] for direction in np.eye(3)[:2]])
        action[robot, :2] = np.linalg.solve(axes, speeds[robot] * axis)
        movement[robot] = (axes @ action[robot, :2]) * linear_rate * view.STEP_SECONDS * STEPS
    margins, below = _clearance(geometry, obs, movement)
    return validate_action(action, STEPS), dict(purpose=PHASE, workers=[0, 1], expected_grips=[True, True],
        axis_world_xy=tracking['axis_world_xy'], nominal_forward_mm=(1000 * (movement @ axis)).round(3).tolist(),
        speed_correction=round(correction, 4), predicted_clearance=margins, predicted_below_configured_floors=below)


def measure(geometry, before, moved, after, tracking):
    axis = np.asarray(tracking['axis_world_xy'])
    cross = np.array([-axis[1], axis[0]])
    baseline = np.asarray(tracking['start_base_poses'])
    current = _bases(after)
    active = _bases(moved)
    delta = current[:, :2] - baseline[:, :2]
    pulse = 1000 * ((current[:, :2] - _bases(before)[:, :2]) @ axis)
    totals = 1000 * (delta @ axis)
    pad_delta = 1000 * np.asarray([(view._world_pad(after, robot) - view._world_pad(before, robot))[:2] @ axis
                                  for robot in (0, 1)])
    tracking.update(total_forward_mm=totals.round(3).tolist(), shared_forward_mm=round(float(totals.mean()), 3),
                    forward_difference_mm=round(float(totals[0] - totals[1]), 3),
                    cross_track_mm=(1000 * (delta @ cross)).round(3).tolist())
    targets = np.abs(_fixed_targets(after) - tracking['initial_targets'])
    heading = [round(max(_angle(pose[robot, 3:], baseline[robot, 3:]) for pose in (active, current)), 4)
               for robot in (0, 1)]
    margins, below = _clearance(geometry, after)
    return dict(verified_direction=bool(np.all(pulse > 0.)), pulse_forward_mm=pulse.round(3).tolist(),
                pad_forward_mm=pad_delta.round(3).tolist(), total_forward_mm=tracking['total_forward_mm'],
                shared_forward_mm=tracking['shared_forward_mm'], forward_difference_mm=tracking['forward_difference_mm'],
                cross_track_mm=tracking['cross_track_mm'], heading_drift_deg=heading,
                fixed_arm_target_drift=targets.round(6).tolist(), gripper_commands_closed=atlas_skills.closed_grips(after),
                measured_clearance=margins, measured_below_configured_floors=below)


def _local_forward_axes(obs):
    forward = np.array([1., 0., 0.])
    axes = np.array([view._rotate(base[3:], forward)[:2] for base in _bases(obs)])
    lengths = np.linalg.norm(axes, axis=1)
    if not np.isfinite(lengths).all() or (lengths < .25).any():
        raise ValueError('The native base poses must define both horizontal forward axes')
    return axes / lengths[:, None]


def _opposed_start(obs):
    return dict(local_forward_world_xy=_local_forward_axes(obs).tolist(), start_base_poses=_bases(obs).tolist(),
                initial_targets=_fixed_targets(obs).tolist(), r0_backward_mm=0., r1_forward_mm=0.)


def _opposed_candidate(geometry, obs, tracking, linear_rate, *, r1_released=False):
    if not np.isfinite(linear_rate) or not 0. < linear_rate <= 1.:
        raise ValueError('The native planar base rates are unavailable')
    action = np.zeros((2, 9), dtype=np.float32)
    action[:, 0] = [-SPEED, 0. if r1_released else SPEED]
    nominal = action[:, 0].astype(float) * linear_rate * view.STEP_SECONDS * STEPS
    movement = _local_forward_axes(obs) * nominal[:, None]
    margins, below = _clearance(geometry, obs, movement)
    phase = BACK if r1_released else OPPOSED_PHASE
    workers = [0] if r1_released else [0, 1]
    return validate_action(action, STEPS), dict(purpose=phase, workers=workers, expected_grips=[True, not r1_released],
        local_forward_world_xy=tracking['local_forward_world_xy'], nominal_local_forward_mm=(1000 * nominal).round(3).tolist(),
        predicted_clearance=margins, predicted_below_configured_floors=below)


def _opposed_measure(geometry, before, moved, after, tracking, *, r1_released=False):
    axes = np.asarray(tracking['local_forward_world_xy'])
    cross_axes = axes[:, [1, 0]] * [-1., 1.]
    baseline = np.asarray(tracking['start_base_poses'])
    current = _bases(after)
    active = _bases(moved)
    displacement = current[:, :2] - baseline[:, :2]
    pulse = 1000 * np.sum((current[:, :2] - _bases(before)[:, :2]) * axes, axis=1)
    totals = 1000 * np.sum(displacement * axes, axis=1)
    tracking.update(r0_backward_mm=round(-float(totals[0]), 3), r1_forward_mm=round(float(totals[1]), 3))
    heading = [round(max(_angle(pose[robot, 3:], baseline[robot, 3:]) for pose in (active, current)), 4)
               for robot in (0, 1)]
    targets = np.abs(_fixed_targets(after) - tracking['initial_targets'])
    margins, below = _clearance(geometry, after)
    direction = pulse[0] < 0. and (r1_released or pulse[1] > 0.)
    return dict(verified_direction=bool(direction), pulse_local_forward_mm=pulse.round(3).tolist(),
                total_local_forward_mm=totals.round(3).tolist(),
                r0_backward_mm=tracking['r0_backward_mm'], r1_forward_mm=tracking['r1_forward_mm'],
                cross_track_mm=(1000 * np.sum(displacement * cross_axes, axis=1)).round(3).tolist(),
                heading_drift_deg=heading, fixed_arm_target_drift=targets.round(6).tolist(),
                gripper_commands_closed=atlas_skills.closed_grips(after), measured_clearance=margins,
                measured_below_configured_floors=below)


def run(folder, source, sim, obs, report, actions, on_update, dispatch):
    opposed = source.get(f'source_{OPPOSED_PHASE}') is True
    direct_opposed = opposed and source.get('source_opposed_without_review_holds') is True
    release = source.get(f'source_{RELEASE_PHASE}') is True
    phase = RELEASE_PHASE if release else OPPOSED_PHASE if opposed else PHASE
    stage = OPEN if release else phase
    checked_targets = opposed or release
    geometry = source['source_r0_rear_geometry']
    linear_rate = practice.read(folder / 'rollout/run_metadata.json')['public_interface']['action_scales']['BASE_LINEAR_RATE']
    source_path = practice.OUT / Path(source['slot_path']).relative_to('/output')
    with np.load(source_path, allow_pickle=False) as checkpoint:
        original = [checkpoint[name] if name in checkpoint.files else np.empty(0, dtype=np.int64) for name in LATCH_NAMES]
        if release:
            cloth = checkpoint['r0_grab_ci'].item()
    if atlas_skills.closed_grips(obs) != [True, True] or not all(map(len, original)):
        raise ValueError('Synchronized chassis motion requires both restored original cloth holds')
    tracking = _opposed_start(obs) if checked_targets else start(obs)
    tracking_key, motion_key, counts_key = f'{phase}_tracking', f'last_{phase}_motion', f'{phase}_native_latch_counts'
    report.update(working_phase=stage, r0_rear_geometry=geometry, next_review_step=CADENCE,
                  autonomous_active_transitions=0, autonomous_neutral_transitions=0)
    if release:
        report.update(working_robot=1, r1_release_r0_back_r1_native_detached=False)
    else:
        report['working_robots'] = [0, 1]
    report.update({f'source_{phase}': True, tracking_key: tracking, counts_key: list(map(len, original))})
    if checked_targets:
        report.update({f'{phase}_r0_backward_mm': 0., f'{phase}_r1_forward_mm': 0.,
                       f'{phase}_original_attachments_retained': [True, True]})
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
        opening = stage == OPEN
        expected_grips = [True, stage != BACK]
        if checked_targets and not direct_opposed and atlas_skills.closed_grips(obs) != expected_grips:
            return finish('native_grip_changed', '지정된 그리퍼 상태가 바뀌었습니다.')
        if checked_targets and not direct_opposed and not np.allclose(_fixed_targets(obs), tracking['initial_targets'], rtol=0., atol=1.e-5):
            return finish('native_fixed_target_changed', '유지해야 하는 팔과 손목 제어 목표가 바뀌었습니다.')
        try:
            if opening:
                action = neutral.copy()
                action[1, 8] = -1.
                action = validate_action(action, STEPS)
                plan = dict(purpose=OPEN, workers=[1], expected_grips=[True, False])
            elif checked_targets:
                action, plan = _opposed_candidate(geometry, obs, tracking, linear_rate, r1_released=release)
            else:
                action, plan = candidate(geometry, obs, tracking, linear_rate)
        except (ValueError, np.linalg.LinAlgError) as exc:
            return finish('native_command_unavailable', str(exc))
        item = dict(index=len(actions), start_step=step, phase=stage, operator_authorized=True, model=None, effort=None,
                    decision=dict(plan, steps=STEPS))
        actions.append(item)
        report.update(activity='executing_action', working_phase=stage, decision_count=len(actions))
        publish()
        before = obs
        moved, active = dispatch(sim, action, STEPS, report, item, settling=False)
        obs = moved
        if not active:
            evidence = ('시뮬레이터가 R1 그리퍼 열기를 끝까지 승인하지 않았습니다.' if opening else
                        '시뮬레이터가 R0 베이스 후진을 끝까지 승인하지 않았습니다.' if release else
                        '시뮬레이터가 두 베이스의 동시 이동을 끝까지 승인하지 않았습니다.' if opposed else
                        '시뮬레이터가 양쪽 베이스 동시 전진을 끝까지 승인하지 않았습니다.')
            return finish('native_environment_stop', evidence)
        settle = RELEASE_SETTLE if opening else gates.SETTLE
        obs, active = dispatch(sim, neutral, settle, report, item, settling=True)
        if not active:
            return finish('native_environment_stop', '시뮬레이터가 정착 전이를 끝까지 승인하지 않았습니다.')
        report['autonomous_active_transitions'] += STEPS
        report['autonomous_neutral_transitions'] += settle
        if opening:
            motion = dict(gripper_commands_closed=atlas_skills.closed_grips(obs),
                          r1_gripper_target_rad=round(float(_fixed_targets(obs)[1, 5]), 4),
                          r1_finger_position_rad=np.asarray(obs['joint_position']).reshape(2, 13)[1, -2:].round(4).tolist())
        elif checked_targets:
            motion = _opposed_measure(geometry, before, moved, obs, tracking, r1_released=release)
            report.update({f'{phase}_r0_backward_mm': tracking['r0_backward_mm'],
                           f'{phase}_r1_forward_mm': tracking['r1_forward_mm']})
        else:
            motion = measure(geometry, before, moved, obs, tracking)
        item['measured_motion'] = report[motion_key] = motion
        step = sim.observation_step
        if opening or step == report['next_review_step']:
            report['activity'] = 'saving_review_slot'
            publish()
            slot = atlas_branch.capture_review_slot(folder, sim, step, obs, source['source_group'])
            item['review_slot'] = slot
            report.setdefault('review_slots', []).append(slot)
            key = f'review-{step:06d}'
            with np.load(folder / 'rollout/checkpoints' / key / f'slot_{key}.npz', allow_pickle=False) as checkpoint:
                latches = [checkpoint[name] if name in checkpoint.files else np.empty(0, dtype=np.int64)
                           for name in LATCH_NAMES]
                if release:
                    native_r0_held = checkpoint['r0_grab_ci'].item() == cloth and checkpoint['r0_ctl'][-1].item() == 1.
                    native_r1_released = (not len(latches[1]) and checkpoint['r1_grab_ci'].item() == -1
                                          and checkpoint['r1_ctl'][-1].item() == 0.)
            item['native_latch_counts'] = report[counts_key] = list(map(len, latches))
            retained = [bool(np.array_equal(saved, initial)) for saved, initial in zip(latches, original, strict=True)]
            item['original_native_attachments_retained'] = report[f'{phase}_original_attachments_retained'] = retained
            if not opening:
                report['next_review_step'] += CADENCE
            if release:
                report[f'{phase}_r1_native_detached'] = native_r1_released
                if not (retained[0] and native_r0_held):
                    return finish('native_grip_changed', '정착 자세에서 R0의 기존 옷감 파지가 바뀌었습니다.')
                if not native_r1_released or atlas_skills.closed_grips(obs) != [True, False]:
                    cause = 'release_unconfirmed' if opening else 'native_grip_changed'
                    return finish(cause, '정착 자세에서 R1의 옷감 분리를 확인하지 못했습니다.')
                if opening:
                    current = _fixed_targets(obs)
                    initial = np.asarray(tracking['initial_targets'])
                    if (not np.allclose(current[0], initial[0], rtol=0., atol=1.e-5)
                            or not np.allclose(current[1, :5], initial[1, :5], rtol=0., atol=1.e-5)):
                        return finish('native_fixed_target_changed', '그리퍼를 여는 동안 유지해야 하는 팔 목표가 바뀌었습니다.')
                    tracking.update(_opposed_start(obs))
                    report.update(working_robot=0, **{f'{phase}_release_verified_step': step})
                    stage = BACK
            elif opposed and not direct_opposed and not all(retained):
                return finish('native_grip_changed', '저장 자세에서 유지해야 하는 옷감 파지 상태가 바뀌었습니다.')
        publish()
