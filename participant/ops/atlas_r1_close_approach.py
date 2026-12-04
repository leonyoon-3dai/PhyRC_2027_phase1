"""Close the R1 jaws in place, then advance its chassis under operator control."""

from pathlib import Path

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_branch, atlas_gate_practice as gates, atlas_plan_hold, atlas_restore_practice as practice
from participant.ops import atlas_r1_left_arm_view as view
from participant.ops.atlas_r1_release_retract_face import _angle, _bases, _targets


PHASE = 'r1_close_approach'
CLOSE = 'close'
ADVANCE = 'advance'
STEPS = 2
CLOSE_SETTLE = 10
CADENCE = 40
SPEED = .10
LATCH_NAMES = ('r0_grab_idx', 'r1_grab_idx')


def _direction(geometry, obs):
    pad = view._world_pad(obs, 1)
    direction = np.subtract(geometry['center_world_xy'], pad[:2])
    distance = np.linalg.norm(direction)
    if direction.shape != (2,) or not np.isfinite(distance) or distance < 1.e-6:
        raise ValueError('The restored gripper and public wearer center do not resolve an approach direction')
    return direction / distance


def _clearance_telemetry(geometry, obs, movement=(0., 0.)):
    margins = view._clearance(geometry, obs, movement_xy=movement)
    rounded = {name: round(value, 4) for name, value in margins.items()}
    below = [name for name, floor in view.CLEARANCE_FLOORS.items() if margins[name] < floor]
    return rounded, below


def candidate(geometry, obs, stage, linear_rate, *, world_axis=None):
    action = np.zeros((2, 9), dtype=np.float32)
    movement = np.zeros(2)
    if stage == CLOSE:
        action[1, 8] = 1.
    elif stage == ADVANCE:
        if not np.isfinite(linear_rate) or not 0. < linear_rate <= 1.:
            raise ValueError('The native R1 base rate is unavailable')
        orientation = _bases(obs)[1, 3:]
        local_axes = np.column_stack([view._rotate(orientation, axis)[:2] for axis in np.eye(3)[:2]])
        local = np.linalg.solve(local_axes, world_axis)
        action[1, :2] = SPEED * local / np.linalg.norm(local)
        movement = (local_axes @ action[1, :2]) * linear_rate * view.STEP_SECONDS * STEPS
    else:
        raise ValueError('Unknown close-and-approach stage')
    margins, below = _clearance_telemetry(geometry, obs, 1.4 * movement)
    plan = dict(purpose=PHASE, motion_stage=stage, expected_grips=[True, True],
                predicted_clearance=margins, predicted_below_configured_floors=below)
    return validate_action(action, STEPS), plan


def measure(geometry, before, moved, after, stage, tracking):
    initial = np.asarray(tracking['initial_bases'])
    b0, ba, b1 = [_bases(scene) for scene in (before, moved, after)]
    pad = view._world_pad(after, 1)
    pad0 = view._world_pad(before, 1)
    observed_clearance, below = _clearance_telemetry(geometry, after)
    position_change = b1[1, :2] - b0[1, :2]
    fixed_targets = _targets(after)[:, :5] - tracking['initial_arm_targets']
    holding_pose = dict(
        r0_base_drift_mm=round(1000 * float(np.linalg.norm(b1[0, :3] - initial[0, :3])), 3),
        r0_pad_drift_mm=round(1000 * float(np.linalg.norm(view._world_pad(after, 0) - tracking['initial_r0_pad'])), 3),
        r1_heading_drift_deg=round(_angle(initial[1, 3:], b1[1, 3:]), 4),
        fixed_arm_target_drift=np.abs(fixed_targets).round(6).tolist())
    result = dict(motion_stage=stage, gripper_commands_closed=atlas_skills.closed_grips(after),
                  fingertip_spans_mm=(1000 * np.asarray(after['fingertip_origin_distance'])).round(3).tolist(),
                  measured_clearance=observed_clearance, measured_below_configured_floors=below,
                  **holding_pose)
    if stage == CLOSE:
        result.update(r1_gripper_target_rad=round(float(_targets(after)[1, 5]), 4),
                      r1_chassis_drift_mm=round(1000 * max(np.linalg.norm(b[1, :3] - b0[1, :3]) for b in (ba, b1)), 3),
                      r1_pad_drift_mm=round(1000 * float(np.linalg.norm(pad - pad0)), 3))
    else:
        axis = np.asarray(tracking['axis_world_xy'])
        cross = np.array([-axis[1], axis[0]])
        offset = b1[1, :2] - tracking['advance_base_world_xy']
        tracking.update(total_forward_mm=round(1000 * float(offset @ axis), 3),
                        cross_track_mm=round(1000 * float(offset @ cross), 3))
        result.update(total_forward_mm=tracking['total_forward_mm'], cross_track_mm=tracking['cross_track_mm'],
                      r1_base_forward_mm=round(1000 * float(position_change @ axis), 3),
                      r1_pad_forward_mm=round(1000 * float((pad - pad0)[:2] @ axis), 3))
    return result


def run(folder, source, sim, obs, report, actions, on_update, dispatch, *, source_anchor=None):
    geometry = source['source_r0_rear_geometry']
    linear_rate = practice.read(folder / 'rollout/run_metadata.json')['public_interface']['action_scales']['BASE_LINEAR_RATE']
    source_slot = practice.OUT / Path(source['slot_path']).relative_to('/output')
    with np.load(source_slot, allow_pickle=False) as checkpoint:
        if int(checkpoint['r1_grab_ci']) != -1:
            raise ValueError('The close-and-approach source must have an open and detached R1')
        original = checkpoint[LATCH_NAMES[0]]
    if not len(original) or atlas_skills.closed_grips(obs) != [True, False]:
        raise ValueError('The source must restore the original R0 hold and open R1')
    if source_anchor is not None and not np.array_equal(original, source_anchor):
        raise ValueError('The restored source changed the original R0 attachment indices')
    tracking = dict(initial_bases=_bases(obs).tolist(), initial_arm_targets=_targets(obs)[:, :5].tolist(),
                    initial_r0_pad=view._world_pad(obs, 0).tolist(), total_forward_mm=0., cross_track_mm=0.)
    stage_key, tracking_key, motion_key = f'{PHASE}_stage', f'{PHASE}_tracking', f'last_{PHASE}_motion'
    counts_key = f'{PHASE}_native_latch_counts'
    report.update(working_phase=PHASE, working_robot=1, r0_rear_geometry=geometry, next_review_step=CADENCE,
                  autonomous_active_transitions=0, autonomous_neutral_transitions=0)
    report.update({f'source_{PHASE}': True, stage_key: CLOSE, tracking_key: tracking, counts_key: [len(original), 0]})
    neutral = np.zeros((2, 9), dtype=np.float32)
    checked, notes_by_frame = set(), {}
    world_axis = None

    def publish():
        practice.write(folder / 'actions.json', actions)
        gates.write_report(folder, report, on_update)

    def finish(cause, evidence, status='uncertain'):
        r0, r1 = atlas_skills.closed_grips(obs)
        report.update(closure_reason=f'{PHASE}_{cause}', closure_evidence=evidence,
                      terminal_r0_gripper_closed=r0, terminal_r1_gripper_closed=r1)
        publish()
        return status

    def observe_attachments(step, item):
        report['activity'] = 'saving_review_slot'
        publish()
        slot = atlas_branch.capture_review_slot(folder, sim, step, obs, source['source_group'])
        item['review_slot'] = slot
        report.setdefault('review_slots', []).append(slot)
        key = f'review-{step:06d}'
        with np.load(folder / 'rollout/checkpoints' / key / f'slot_{key}.npz', allow_pickle=False) as checkpoint:
            r0, r1 = [checkpoint[name] if name in checkpoint.files else np.empty(0, dtype=np.int64)
                      for name in LATCH_NAMES]
        item['native_latch_counts'] = report[counts_key] = [len(r0), len(r1)]
        item['r0_original_attachment_retained'] = report[f'{PHASE}_r0_original_attachment_retained'] = bool(
            np.array_equal(r0, original))

    while True:
        practice.check_window()
        step = sim.observation_step
        notes = atlas_plan_hold.live_frame_notes(folder, step, checked=checked, valid=notes_by_frame)
        if notes:
            report['operator_plan_feedback'] = notes[-1]
            return finish('operator_feedback', notes[-1]['observation'], status='operator_feedback')
        stage = report[stage_key]
        try:
            command, plan = candidate(geometry, obs, stage, linear_rate, world_axis=world_axis)
        except (ValueError, np.linalg.LinAlgError) as exc:
            return finish('native_command_unavailable', str(exc))
        item = dict(index=len(actions), start_step=step, phase=PHASE, motion_stage=stage, operator_authorized=True,
                    model=None, effort=None, decision=dict(plan, worker=1, steps=STEPS))
        actions.append(item)
        report.update(activity='executing_action', decision_count=len(actions))
        publish()
        before = obs
        moved, active = dispatch(sim, command, STEPS, report, item, settling=False)
        obs = moved
        if not active:
            return finish('native_environment_stop', '시뮬레이터가 R1 동작을 끝까지 승인하지 않았습니다.')
        settle = CLOSE_SETTLE if stage == CLOSE else gates.SETTLE
        obs, active = dispatch(sim, neutral, settle, report, item, settling=True)
        if not active:
            return finish('native_environment_stop', '시뮬레이터가 R1 정착 전이를 끝까지 승인하지 않았습니다.')
        report['autonomous_active_transitions'] += STEPS
        report['autonomous_neutral_transitions'] += settle
        item['measured_motion'] = report[motion_key] = measure(geometry, before, moved, obs, stage, tracking)
        step = sim.observation_step
        if stage == CLOSE:
            world_axis = _direction(geometry, obs)
            tracking.update(axis_world_xy=world_axis.tolist(), advance_base_world_xy=_bases(obs)[1, :2].tolist())
            report[stage_key] = ADVANCE
        if step == report['next_review_step']:
            observe_attachments(step, item)
            report['next_review_step'] += CADENCE
        publish()
