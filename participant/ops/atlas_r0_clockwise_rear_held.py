"""Carry R0's held cloth around the wearer under operator control."""

from pathlib import Path

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_branch, atlas_gate_practice as gates, atlas_plan_hold, atlas_restore_practice as practice
from participant.ops import atlas_r1_left_arm_view as view
from participant.ops.atlas_r1_front_orbit import _fixed_targets
from participant.ops.atlas_r1_release_retract_face import _angle, _bases, _targets


PHASE = 'r0_clockwise_rear_held'
COUNTERCLOCKWISE_PHASE = 'r0_counterclockwise_rear_held'
STEPS = 2
RELEASE_SETTLE = 10
CADENCE = 40
SPEED = .12
MIN_BACKWARD_FRACTION = .15
REAR_TOLERANCE_DEG = 3.
LATCH_NAMES = ('r0_grab_idx', 'r1_grab_idx')
HEAD_AIM_TOLERANCE_DEG = 4.
MAX_HEAD_BEARING_ERROR_DEG = 12.
HELD_CONTACT_TOLERANCE_M = .001
HELD_CONTACT_MARGINS = ('grasp_wearer_m', 'fingertip_wearer_m', 'fingertip_r1_m')


def _clockwise(first, second):
    return float(np.arctan2(first[1] * second[0] - first[0] * second[1], first @ second))


def _radial(geometry, obs):
    radius = _bases(obs)[0, :2] - geometry['center_world_xy']
    norm = np.linalg.norm(radius)
    if not np.isfinite(norm) or norm < .1:
        raise ValueError('The public R0 and wearer positions do not resolve an orbit tangent')
    return radius / norm, float(norm)


def _heading(base):
    world_x = view._rotate(base[3:], np.array([1., 0., 0.]))
    return float(np.arctan2(world_x[1], world_x[0]))


def _head_bearing_error(geometry, base, displacement=(0., 0.)):
    """Horizontal bearing of the wearer from the R0 head camera's forward axis."""
    if not np.isfinite(base).all() or not np.isclose(np.linalg.norm(base[3:]), 1., atol=.01):
        raise ValueError('The public R0 head direction is unresolved')
    heading = _heading(base)
    target = np.asarray(geometry['center_world_xy']) - base[:2] - displacement
    if not np.isfinite(target).all() or np.linalg.norm(target) < .1:
        raise ValueError('The public wearer-centered head bearing is unresolved')
    error = np.arctan2(target[1], target[0]) - heading
    return float(np.arctan2(np.sin(error), np.cos(error)))


def _counterclockwise_start(geometry, obs, *, frozen_floors=None):
    tracking = start(geometry, obs)
    radial, _ = _radial(geometry, obs)
    remaining = float(np.degrees(-_clockwise(radial, np.asarray(tracking['rear_world_xy']))))
    if remaining < -REAR_TOLERANCE_DEG:
        raise ValueError('The approved counterclockwise arc would pass the wearer rear and circle back')
    margins, below = _clearance(geometry, obs)
    if any(key not in HELD_CONTACT_MARGINS for key in below):
        raise ValueError('The restored R0 chassis is below a clearance floor')
    # These tool margins can already be inside the open-gripper floors at a held
    # cloth contact. Preserve the restored margin instead of allowing further approach.
    floors = {**view.CLEARANCE_FLOORS, 'base_r1_m': view.CLEARANCE_FLOORS['base_r0_m']}
    floors.pop('base_r0_m')
    floors['fingertip_r1_m'] = floors.pop('fingertip_r0_m')
    for key in HELD_CONTACT_MARGINS:
        if key in below:
            floors[key] = margins[key] - HELD_CONTACT_TOLERANCE_M
    if frozen_floors is not None:
        if (not isinstance(frozen_floors, dict) or frozen_floors.keys() != floors.keys()
                or any(type(value) not in (float, int) or not np.isfinite(value) or value <= 0.
                       for value in frozen_floors.values())):
            raise ValueError('The saved counterclockwise clearance floors are invalid')
        floors = {key: max(value, frozen_floors[key]) for key, value in floors.items()}
    return dict(tracking, start_remaining_rear_deg=remaining, remaining_rear_deg=remaining,
                counterclockwise_deg=0., counterclockwise_travel_mm=0., clearance_floors=floors)


def _held_clearance(geometry, obs, tracking, movement=(0., 0.), yaw=0.):
    margins, _ = _clearance(geometry, obs, movement, yaw)
    if any(not np.isfinite(margins[key]) or margins[key] < floor
           for key, floor in tracking['clearance_floors'].items()):
        raise view.MotionClearanceError('The R0 orbit would reduce clearance below the restored held-contact limit')
    return margins


def _independent_orbit_sweep(geometry, obs, tracking, movement, yaw):
    """Check yaw-leading and translation-leading motion within the pulse envelope."""
    bounds = (0., .35, .7, 1.05, 1.4)
    minima = None
    for move_fraction in bounds:
        for yaw_fraction in bounds:
            margins = _held_clearance(geometry, obs, tracking, move_fraction * movement, yaw_fraction * yaw)
            minima = margins if minima is None else {key: min(value, minima[key]) for key, value in margins.items()}
    return minima


def counterclockwise_candidate(geometry, obs, tracking, scales, *, speed_multiplier=1., independent_sweep=False):
    linear_rate, angular_rate = scales['BASE_LINEAR_RATE'], scales['BASE_ANGULAR_RATE']
    if not (0. < linear_rate <= 1. and 0. < angular_rate <= 5.):
        raise ValueError('The native R0 base rates are unavailable')
    radial, radius = _radial(geometry, obs)
    tangent = np.array([-radial[1], radial[0]])
    base = _bases(obs)[0]
    error = _head_bearing_error(geometry, base)
    if abs(np.degrees(error)) > MAX_HEAD_BEARING_ERROR_DEG:
        raise ValueError('The R0 head camera is no longer aimed toward the wearer')
    dt = view.STEP_SECONDS * STEPS
    action = np.zeros((2, 9), dtype=np.float32)
    movement = np.zeros(2)
    if tracking['remaining_rear_deg'] > REAR_TOLERANCE_DEG:
        correction = np.clip(5. * (radius - tracking['radius_m']), -.15, .15)
        direction = tangent - correction * radial
        axes = np.column_stack([view._rotate(base[3:], axis)[:2] for axis in np.eye(3)[:2]])
        if not np.isfinite(axes).all() or abs(np.linalg.det(axes)) < .5:
            raise ValueError('The public R0 orientation does not resolve the orbit')
        local = np.linalg.solve(axes, direction)
        action[0, :2] = SPEED * speed_multiplier * local / np.linalg.norm(local)
        movement = dt * linear_rate * (axes @ action[0, :2])
        if float(movement @ tangent) <= 0.:
            raise ValueError('The R0 command does not advance counterclockwise')
    future_error = _head_bearing_error(geometry, base, movement)
    gain = 4. * speed_multiplier if independent_sweep else 4.
    yaw_rate = float(np.clip((future_error - error) / dt + gain * error, -.12, .12))
    action[0, 2] = yaw_rate / angular_rate
    margins = (_independent_orbit_sweep(geometry, obs, tracking, movement, dt * yaw_rate) if independent_sweep else
               _held_clearance(geometry, obs, tracking, 1.4 * movement, 1.4 * dt * yaw_rate))
    plan = dict(purpose=COUNTERCLOCKWISE_PHASE, motion_stage='orbit' if movement.any() else 'aim',
                expected_grips=[True, True], tangent_world_xy=tangent.tolist(),
                motion_world_xy=movement.round(7).tolist(),
                r0_nominal_yaw_deg=round(float(np.degrees(dt * yaw_rate)), 4),
                r0_head_bearing_error_deg=round(float(np.degrees(error)), 4),
                aim_reference='public_wearer_center_horizontal_projection', predicted_clearance=margins)
    if independent_sweep:
        plan.update(orbit_speed_multiplier=speed_multiplier, clearance_sweep='independent_translation_and_yaw')
    return validate_action(action, STEPS), plan


def reduced_counterclockwise_candidate(geometry, obs, tracking, scales, speed_limit):
    for fraction in (1., .5, .25, .125):
        try:
            return counterclockwise_candidate(geometry, obs, tracking, scales,
                                              speed_multiplier=fraction * speed_limit, independent_sweep=True)
        except view.MotionClearanceError:
            continue
    raise view.MotionClearanceError('No reduced R0 pulse maintains the frozen orbit clearance')


def _counterclockwise_measure(geometry, before, after, tracking):
    previous, previous_radius = _radial(geometry, before)
    current, radius = _radial(geometry, after)
    turn = -_clockwise(previous, current)
    degrees = float(np.degrees(turn))
    tracking['counterclockwise_deg'] += degrees
    tracking['counterclockwise_travel_mm'] += 500 * (previous_radius + radius) * turn
    tracking['remaining_rear_deg'] = tracking['start_remaining_rear_deg'] - tracking['counterclockwise_deg']
    poses = _bases(after)
    initial_r1 = np.asarray(tracking['start_base_poses'])[1]
    r1_drift = float(np.linalg.norm(poses[1, :3] - initial_r1[:3]))
    r1_heading_drift = _angle(poses[1, 3:], initial_r1[3:])
    r1_pad_drift = float(np.linalg.norm(view._world_pad(after, 1) - tracking['r1_world_pad']))
    heading_error = float(np.degrees(_head_bearing_error(geometry, poses[0])))
    clearance = _held_clearance(geometry, after, tracking)
    return dict(verified_direction=degrees > 0., r0_counterclockwise_deg=round(tracking['counterclockwise_deg'], 4),
                counterclockwise_travel_mm=round(tracking['counterclockwise_travel_mm'], 3),
                remaining_rear_deg=round(tracking['remaining_rear_deg'], 4),
                r0_head_bearing_error_deg=round(heading_error, 4),
                r1_base_drift_mm=round(1000 * r1_drift, 3), r1_heading_drift_deg=round(r1_heading_drift, 4),
                r1_pad_drift_mm=round(1000 * r1_pad_drift, 3), measured_clearance=clearance)


def _check_orbit_attachments(folder, sim, obs, source, original, counts):
    from participant.collection.checkpoint import verify_checkpoint
    from participant.collection.replay_checkpoints import held_checkpoint_boundary
    from participant.ops.atlas_review_slot_source import verify_r1_holding_attachments

    step = sim.observation_step
    key = f'orbit-attachments-{step:06d}'
    slot = folder / 'rollout/checkpoints' / key / f'slot_{key}.npz'
    with held_checkpoint_boundary(sim, step, obs, key, 'verify stationary dual-grip orbit boundary'):
        saved = sim.dispatch('save_checkpoint', {'key': key})['checkpoint']
        receipt = verify_checkpoint(slot, source_group=source['source_group'])
        if (receipt != saved or receipt['observation_step'] != step
                or receipt['run_id'] != 'rollout' or receipt['key'] != key or receipt['hold_id'] != key
                or receipt['episode_tick'] != step * 12 or receipt['slot_path'] != practice.out_path(slot)
                or receipt['simulation_time_s'] != float(obs['simulation_time_s'])):
            raise ValueError('The saved orbit attachment checkpoint differs from the current boundary')
        verify_r1_holding_attachments(slot, original, counts)


def start(geometry, obs):
    radial, radius = _radial(geometry, obs)
    rear = np.subtract(geometry['rear_world_xy'], geometry['center_world_xy'])
    length = np.linalg.norm(rear)
    if rear.shape != (2,) or not np.isfinite(length) or length < .1:
        raise ValueError('The public wearer and chair marks do not establish the rear axis')
    rear /= length
    initial_heading = _heading(_bases(obs)[0])
    remaining = float(np.degrees(_clockwise(radial, rear)) % 360.)
    return dict(radius_m=radius, rear_world_xy=rear.tolist(), initial_base_heading_rad=initial_heading,
                start_remaining_rear_deg=remaining, remaining_rear_deg=remaining, clockwise_arc_rad=0.,
                clockwise_deg=0., clockwise_travel_mm=0., start_base_poses=_bases(obs).tolist(),
                initial_targets=_fixed_targets(obs).tolist(), r1_world_pad=view._world_pad(obs, 1).tolist())


def _clearance(geometry, obs, movement=(0., 0.), yaw=0.):
    # The shared clearance geometry treats its second robot as the moving chassis.
    swapped = dict(obs, base_pose_world=_bases(obs)[::-1],
                   grasp_pose_base=np.asarray(obs['grasp_pose_base']).reshape(2, 7)[::-1],
                   fingertip_position_base=np.asarray(obs['fingertip_position_base']).reshape(2, 2, 3)[::-1])
    margins = view._clearance(geometry, swapped, movement_xy=movement, yaw=yaw)
    names = dict(base_r0_m='base_r1_m', fingertip_r0_m='fingertip_r1_m')
    return ({names.get(key, key): round(value, 4) for key, value in margins.items()},
            [names.get(key, key) for key, floor in view.CLEARANCE_FLOORS.items() if margins[key] < floor])


def release_candidate(geometry, obs):
    action = np.zeros((2, 9), dtype=np.float32)
    action[1, 8] = -1.
    margins, below = _clearance(geometry, obs)
    return validate_action(action, STEPS), dict(purpose=PHASE, motion_stage='release', expected_grips=[True, False],
        predicted_clearance=margins, predicted_below_configured_floors=below)


def candidate(geometry, obs, tracking, scales, *, r1_released=False, speed_multiplier=1., backward=False,
              archived_command=None):
    linear_rate, angular_rate = scales['BASE_LINEAR_RATE'], scales['BASE_ANGULAR_RATE']
    if not (0. < linear_rate <= 1. and 0. < angular_rate <= 5.):
        raise ValueError('The native R0 base rates are unavailable')
    speed = SPEED * speed_multiplier
    if not 0. < speed <= 1.:
        raise ValueError('The R0 orbit speed must be within the native normalized range')
    radial, radius = _radial(geometry, obs)
    tangent = np.array([radial[1], -radial[0]])
    base = _bases(obs)[0]
    axes = np.column_stack([view._rotate(base[3:], axis)[:2] for axis in np.eye(3)[:2]])
    if archived_command is None:
        radius_adjustment = float(np.clip(7. * (radius - tracking['radius_m']), -.25, .25))
        direction = tangent - radius_adjustment * radial
        local = np.linalg.solve(axes, direction)
        local /= np.linalg.norm(local)
        if backward and local[0] > -MIN_BACKWARD_FRACTION:
            local[0] = -MIN_BACKWARD_FRACTION
            local[1] = np.copysign(np.sqrt(1. - MIN_BACKWARD_FRACTION**2), local[1])
        action = np.zeros((2, 9), dtype=np.float32)
        action[0, :2] = speed * local
    else:
        action = archived_command
    velocity = linear_rate * (axes @ action[0, :2])
    tangent_speed = float(velocity @ tangent)
    if backward and tangent_speed <= 0.:
        raise ValueError('The R0 heading does not permit a backward clockwise arc')
    if archived_command is None:
        expected_heading = (tracking['initial_base_heading_rad'] - tracking['clockwise_arc_rad']
                            + tracking.get('orbit_heading_offset_rad', 0.))
        heading_delta = expected_heading - _heading(base)
        phase_error = float(np.arctan2(np.sin(heading_delta), np.cos(heading_delta)))
        yaw_rate = float(np.clip(-tangent_speed / radius + 1.5 * phase_error, -.25, 0.))
        action[0, 2] = yaw_rate / angular_rate
    else:
        yaw_rate = angular_rate * float(action[0, 2])
    dt = view.STEP_SECONDS * STEPS
    margins, below = _clearance(geometry, obs, 1.4 * dt * velocity, 1.4 * dt * yaw_rate)
    plan = dict(purpose=PHASE, motion_stage='orbit', expected_grips=[True, not r1_released],
        tangent_world_xy=tangent.tolist(), motion_world_xy=(dt * velocity).round(7).tolist(),
        r0_nominal_yaw_deg=round(float(np.degrees(dt * yaw_rate)), 4),
        predicted_clearance=margins, predicted_below_configured_floors=below)
    if speed_multiplier != 1.:
        plan['orbit_speed_multiplier'] = speed_multiplier
    if backward:
        plan['nominal_r0_backward_mm'] = round(-1000. * float(action[0, 0]) * linear_rate * dt, 3)
    return validate_action(action, STEPS), plan


def measure_release(geometry, before, after):
    changes = practice.pose_change(before, after)
    joints = np.asarray(after['joint_position'], dtype=float).reshape(2, 13)[1]
    margins, below = _clearance(geometry, after)
    return dict(motion_stage='release', gripper_commands_closed=atlas_skills.closed_grips(after),
                r1_gripper_target_rad=round(float(_targets(after)[1, 5]), 4),
                r1_finger_position_rad=joints[-2:].round(4).tolist(),
                chassis_drift_mm=(1000 * np.asarray(changes['base_pose_world_translation_m'])).round(3).tolist(),
                measured_clearance=margins, measured_below_configured_floors=below)


def measure(geometry, before, moved, after, tracking):
    previous, previous_radius = _radial(geometry, before)
    current, current_radius = _radial(geometry, after)
    turn = _clockwise(previous, current)
    tracking['clockwise_arc_rad'] += turn
    tracking['clockwise_deg'] = round(float(np.degrees(tracking['clockwise_arc_rad'])), 4)
    tracking['remaining_rear_deg'] = round(tracking['start_remaining_rear_deg'] - tracking['clockwise_deg'], 4)
    travel = 500 * (previous_radius + current_radius) * turn
    tracking['clockwise_travel_mm'] += travel
    poses = _bases(after)
    r1_bases = (_bases(moved)[1], poses[1])
    initial = np.asarray(tracking['start_base_poses'])
    pad = view._world_pad(after, 0)
    old_pad = view._world_pad(before, 0)
    target_delta = _fixed_targets(after) - tracking['initial_targets']
    base_extra = (_heading(poses[0]) - tracking['initial_base_heading_rad'] + tracking['clockwise_arc_rad']
                  - tracking.get('orbit_heading_offset_rad', 0.))
    phase_error = float(np.degrees(np.arctan2(np.sin(base_extra), np.cos(base_extra))))
    clearance, below = _clearance(geometry, after)
    return dict(verified_direction=bool(turn > 0.), r0_clockwise_deg=tracking['clockwise_deg'],
                clockwise_travel_mm=round(travel, 3), total_clockwise_travel_mm=round(tracking['clockwise_travel_mm'], 3),
                remaining_rear_deg=tracking['remaining_rear_deg'], radius_error_mm=round(1000 * (current_radius - tracking['radius_m']), 3),
                yaw_tracking_error_deg=round(phase_error, 4), r0_pad_change_world_mm=(1000 * (pad - old_pad)).round(3).tolist(),
                r0_pad_wearer_mm=round(1000 * float(np.linalg.norm(pad[:2] - geometry['center_world_xy'])), 3),
                r1_base_drift_mm=round(1000 * max(float(np.linalg.norm(base[:3] - initial[1, :3])) for base in r1_bases), 3),
                r1_heading_drift_deg=round(max(_angle(base[3:], initial[1, 3:]) for base in r1_bases), 4),
                r1_pad_drift_mm=round(1000 * max(float(np.linalg.norm(view._world_pad(scene, 1) - tracking['r1_world_pad']))
                                                for scene in (moved, after)), 3),
                fixed_arm_target_drift=np.abs(target_delta).round(6).tolist(),
                gripper_commands_closed=atlas_skills.closed_grips(after), measured_clearance=clearance,
                measured_below_configured_floors=below)


def run(folder, source, sim, obs, report, actions, on_update, dispatch):
    geometry = source['source_r0_rear_geometry']
    scales = practice.read(folder / 'rollout/run_metadata.json')['public_interface']['action_scales']
    source_path = practice.OUT / Path(source['slot_path']).relative_to('/output')
    with np.load(source_path, allow_pickle=False) as checkpoint:
        original = [checkpoint[name] if name in checkpoint.files else np.empty(0, dtype=np.int64) for name in LATCH_NAMES]
    if atlas_skills.closed_grips(obs) != [True, True] or not all(map(len, original)):
        raise ValueError('The R0 orbit source must restore both original cloth holds')
    counterclockwise = source.get(f'source_{COUNTERCLOCKWISE_PHASE}') is True
    phase = COUNTERCLOCKWISE_PHASE if counterclockwise else PHASE
    release_first = source.get('source_r1_release_before_r0_clockwise_rear') is True
    if counterclockwise and release_first:
        raise ValueError('The counterclockwise R0 orbit must retain both original cloth holds')
    speed_key = 'source_r0_clockwise_rear_speed_multiplier'
    speed_multiplier = source.get(speed_key, 1.)
    speed_limit = source.get('source_r0_counterclockwise_rear_speed_multiplier')
    frozen_floors = source.get('source_r0_counterclockwise_rear_clearance_floors')
    if speed_limit is not None or frozen_floors is not None:
        if (not counterclockwise or type(speed_limit) not in (float, int)
                or not 0. < speed_limit < 1. or frozen_floors is None):
            raise ValueError('A reduced R0 orbit requires the frozen clearance floors and a lower speed limit')
    tracking = (_counterclockwise_start(geometry, obs, frozen_floors=frozen_floors) if counterclockwise else
                start(geometry, obs))
    tracking_key, motion_key, counts_key = f'{phase}_tracking', f'last_{phase}_motion', f'{phase}_native_latch_counts'
    stage_key = f'{phase}_stage'
    report.update(working_phase=phase, working_robot=1 if release_first else 0, r0_rear_geometry=geometry, next_review_step=CADENCE,
                  autonomous_active_transitions=0, autonomous_neutral_transitions=0)
    report.update({f'source_{phase}': True, tracking_key: tracking, counts_key: list(map(len, original))})
    if speed_key in source:
        report[speed_key] = speed_multiplier
    if speed_limit is not None:
        report['source_r0_counterclockwise_rear_speed_multiplier'] = speed_limit
        report['source_r0_counterclockwise_rear_clearance_floors'] = frozen_floors
    report[stage_key] = 'release' if release_first else 'orbit'
    if release_first:
        report['source_r1_release_before_r0_clockwise_rear'] = True
        report[f'{PHASE}_native_latch_observation_step'] = 0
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

    def confirm_attachments():
        step = sim.observation_step
        key = f'{phase}_native_latch_observation_step'
        if report.get(key) != step:
            _check_orbit_attachments(folder, sim, obs, source, source_path, list(map(len, original)))
            report[key] = step
            report[f'{phase}_original_attachments_retained'] = [True, True]

    def hold_at_rear(step):
        report[stage_key] = 'rear_hold'
        report[f'{phase}_rear_hold_step'] = step

        def operator_reply():
            note = report['plan_hold']['operator_feedback'][-1]
            return dict(outcome='continue', evidence=note['observation'], cue=note)

        cause = 'R0가 착용자 뒤쪽에 도달했습니다. 현재 자세와 파지를 유지하며 운영자 피드백을 기다립니다.'
        reply = atlas_plan_hold.reassessment_hold(folder, report, sim, cause, operator_reply, publish, operator_only=True)
        report['operator_plan_feedback'] = reply['cue']
        return finish('operator_feedback', reply['evidence'], status='operator_feedback')

    if counterclockwise:
        try:
            confirm_attachments()
        except (KeyError, OSError, RuntimeError, ValueError) as exc:
            return finish('native_grip_unconfirmed', str(exc))
    while True:
        practice.check_window()
        step = sim.observation_step
        notes = atlas_plan_hold.live_frame_notes(folder, step, checked=checked, valid=notes_by_frame)
        if notes:
            report['operator_plan_feedback'] = notes[-1]
            return finish('operator_feedback', notes[-1]['observation'], status='operator_feedback')
        releasing = report[stage_key] == 'release'
        if not counterclockwise and not releasing and tracking['remaining_rear_deg'] <= REAR_TOLERANCE_DEG:
            return hold_at_rear(step)
        try:
            if releasing:
                action, plan = release_candidate(geometry, obs)
            elif counterclockwise:
                heading_error = _head_bearing_error(geometry, _bases(obs)[0])
                if (tracking['remaining_rear_deg'] <= REAR_TOLERANCE_DEG
                        and abs(np.degrees(heading_error)) <= HEAD_AIM_TOLERANCE_DEG):
                    try:
                        confirm_attachments()
                    except (KeyError, OSError, RuntimeError, ValueError) as exc:
                        return finish('native_grip_unconfirmed', str(exc))
                    return hold_at_rear(step)
                if speed_limit is None:
                    action, plan = counterclockwise_candidate(geometry, obs, tracking, scales)
                else:
                    action, plan = reduced_counterclockwise_candidate(geometry, obs, tracking, scales, speed_limit)
            else:
                action, plan = candidate(geometry, obs, tracking, scales, r1_released=release_first,
                                         speed_multiplier=speed_multiplier)
        except (ValueError, np.linalg.LinAlgError) as exc:
            return finish('native_command_unavailable', str(exc))
        item = dict(index=len(actions), start_step=step, phase=phase, operator_authorized=True, model=None, effort=None,
                    decision=dict(plan, worker=1 if releasing else 0, steps=STEPS))
        actions.append(item)
        report.update(activity='executing_action', decision_count=len(actions))
        publish()
        before = obs
        moved, active = dispatch(sim, action, STEPS, report, item, settling=False)
        obs = moved
        if not active:
            cause = 'R1 집게 열기' if releasing else 'R0 원호 동작'
            return finish('native_environment_stop', f'시뮬레이터가 {cause} 전이를 끝까지 승인하지 않았습니다.')
        settle = RELEASE_SETTLE if releasing else gates.SETTLE
        obs, active = dispatch(sim, neutral, settle, report, item, settling=True)
        if not active:
            return finish('native_environment_stop', '시뮬레이터가 정착 전이를 끝까지 승인하지 않았습니다.')
        report['autonomous_active_transitions'] += STEPS
        report['autonomous_neutral_transitions'] += settle
        step = sim.observation_step
        if releasing:
            motion = measure_release(geometry, before, obs)
            report[f'{PHASE}_release_motion'] = dict(motion, settled_step=step)
            tracking.update(start(geometry, obs))
            report.update(working_robot=0, **{stage_key: 'orbit'})
        elif counterclockwise:
            try:
                motion = _counterclockwise_measure(geometry, before, obs, tracking)
                _held_clearance(geometry, moved, tracking)
            except ValueError as exc:
                return finish('native_clearance_changed', str(exc))
            item['measured_motion'] = report[motion_key] = motion
            if any(atlas_skills.closed_grips(scene) != [True, True] for scene in (moved, obs)):
                return finish('native_grip_changed', '두 그리퍼의 기존 파지 명령 중 하나가 바뀌었습니다.')
            if any(not np.allclose(_fixed_targets(scene), tracking['initial_targets'], rtol=0., atol=1.e-5)
                   for scene in (moved, obs)):
                return finish('native_fixed_target_changed', '고정해야 할 팔 또는 그리퍼 목표가 바뀌었습니다.')
            if (motion['r1_base_drift_mm'] > 10. or motion['r1_pad_drift_mm'] > 15.
                    or motion['r1_heading_drift_deg'] > 2.):
                return finish('native_r1_drift', '정지하기로 한 R1의 자세가 허용 범위를 벗어났습니다.')
            if plan['motion_stage'] == 'orbit' and not motion['verified_direction']:
                return finish('native_direction_unconfirmed', 'R0가 반시계 방향으로 움직였는지 확인되지 않았습니다.')
            if step == STEPS + gates.SETTLE:
                try:
                    confirm_attachments()
                except (KeyError, OSError, RuntimeError, ValueError) as exc:
                    return finish('native_grip_unconfirmed', str(exc))
        else:
            motion = measure(geometry, before, moved, obs, tracking)
        item['measured_motion'] = report[motion_key] = motion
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
            retained = [bool(np.array_equal(saved, first)) for saved, first in zip(latches, original, strict=True)]
            item['original_native_attachments_retained'] = report[f'{phase}_original_attachments_retained'] = retained
            if counterclockwise:
                from participant.ops.atlas_review_slot_source import verify_r1_holding_attachments

                saved = folder / 'rollout/checkpoints' / key / f'slot_{key}.npz'
                try:
                    verify_r1_holding_attachments(saved, source_path, list(map(len, original)))
                except (KeyError, OSError, ValueError) as exc:
                    return finish('native_grip_changed', str(exc))
                report[f'{phase}_native_latch_observation_step'] = step
            if release_first:
                report[f'{PHASE}_native_latch_observation_step'] = step
                report[f'{PHASE}_r1_native_detached'] = not len(latches[1])
            report['next_review_step'] += CADENCE
        publish()
