"""Withdraw the open R1 base while R0 retains the garment."""

from pathlib import Path

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_branch, atlas_gate_practice as gates, atlas_plan_hold, atlas_restore_practice as practice
from participant.ops.atlas_r0_back_lift_held import BACK_SPEED, CADENCE, STEPS
from participant.ops.atlas_r0_retract_held import EXPECTED_GRIPS, native_attachments
from participant.ops.atlas_r1_front_orbit import _fixed_targets
from participant.ops.atlas_r1_hem_regrasp import _rotate
from participant.ops.atlas_r1_left_arm_view import STEP_SECONDS, gripper_forward_start


PHASE = 'r1_open_withdraw'


def start(obs):
    line = gripper_forward_start(obs)
    return dict(backward_world_xy=[-value for value in line['axis_world_xy']],
                initial_pose=practice.recorded_pose(obs), fixed_targets=_fixed_targets(obs).tolist(),
                r1_backward_mm=0.)


def candidate(obs, tracking, scales):
    linear_rate = scales['BASE_LINEAR_RATE']
    if not 0. < linear_rate <= 1.:
        raise ValueError('The native R1 base linear rate is unavailable')
    base = np.asarray(obs['base_pose_world'], dtype=float).reshape(2, 7)[1]
    axes = np.column_stack([_rotate(base[3:], axis)[:2] for axis in np.eye(3)[:2]])
    if abs(np.linalg.det(axes)) < .5:
        raise ValueError('The public R1 base orientation does not resolve horizontal withdrawal')
    backward = np.asarray(tracking['backward_world_xy'])
    local = np.linalg.solve(axes, backward)
    action = np.zeros((2, 9), dtype=np.float32)
    action[1, :2] = BACK_SPEED * local / np.linalg.norm(local)
    travel = float((axes @ action[1, :2]) @ backward) * linear_rate * STEP_SECONDS * STEPS
    plan = dict(purpose=PHASE, worker=1, steps=STEPS, expected_grips=EXPECTED_GRIPS.copy(),
                backward_world_xy=tracking['backward_world_xy'], nominal_backward_mm=round(1000. * travel, 3))
    return validate_action(action, STEPS), plan


def measure(before, after, tracking):
    axis = np.asarray(tracking['backward_world_xy'])
    cross = np.array([-axis[1], axis[0]])
    previous, current = (np.asarray(obs['base_pose_world'], dtype=float).reshape(2, 7)[1, :2]
                         for obs in (before, after))
    initial = np.asarray(tracking['initial_pose']['base_pose_world'])[1, :2]
    pose = practice.pose_change(tracking['initial_pose'], after)
    tracking['r1_backward_mm'] = round(1000. * float((current - initial) @ axis), 3)
    return dict(r1_backward_mm=tracking['r1_backward_mm'],
                r1_pulse_backward_mm=round(1000. * float((current - previous) @ axis), 3),
                r1_cross_track_mm=round(1000. * float((current - initial) @ cross), 3),
                r0_chassis_drift_mm=round(1000. * pose['base_pose_world_translation_m'][0], 3),
                chassis_rotation_deg=np.round(pose['base_pose_world_rotation_deg'], 4).tolist(),
                gripper_commands_closed=atlas_skills.closed_grips(after))


def run(folder, source, sim, obs, report, actions, on_update, dispatch):
    slot_path = practice.OUT / Path(source['slot_path']).relative_to('/output')
    original, counts, retained = native_attachments(slot_path)
    if atlas_skills.closed_grips(obs) != EXPECTED_GRIPS or not retained:
        raise ValueError('R1 withdrawal requires the original R0 cloth grip and an open, detached R1')

    tracking = start(obs)
    scales = practice.read(folder / 'rollout/run_metadata.json')['public_interface']['action_scales']
    tracking_key, motion_key, counts_key = f'{PHASE}_tracking', f'last_{PHASE}_motion', f'{PHASE}_native_latch_counts'
    retained_key = f'{PHASE}_r0_retained_r1_released'
    report.update(working_phase=PHASE, working_robot=1, next_review_step=CADENCE,
                  r0_rear_geometry=source['source_r0_rear_geometry'],
                  autonomous_active_transitions=0, autonomous_neutral_transitions=0)
    report.update({f'source_{PHASE}': True, tracking_key: tracking, counts_key: counts, retained_key: retained})
    neutral = np.zeros((2, 9), dtype=np.float32)
    checked, notes_by_frame = set(), {}

    def publish():
        practice.write(folder / 'actions.json', actions)
        gates.write_report(folder, report, on_update)

    def finish(cause, evidence, *, status='uncertain'):
        r0, r1 = atlas_skills.closed_grips(obs)
        report.update(closure_reason=f'{PHASE}_{cause}', closure_evidence=evidence,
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
        if atlas_skills.closed_grips(obs) != EXPECTED_GRIPS:
            return finish('native_grip_changed', 'R0 파지 또는 R1 그리퍼 열림 상태가 바뀌었습니다.')
        if not np.allclose(_fixed_targets(obs), tracking['fixed_targets'], rtol=0., atol=1.e-5):
            return finish('native_fixed_target_changed', '두 로봇의 팔 또는 그리퍼 목표가 바뀌었습니다.')

        action, plan = candidate(obs, tracking, scales)
        item = dict(index=len(actions), start_step=step, phase=PHASE, operator_authorized=True,
                    model=None, effort=None, decision=plan)
        actions.append(item)
        report.update(activity='executing_action', decision_count=len(actions))
        publish()
        before = obs
        obs, active = dispatch(sim, action, STEPS, report, item, settling=False)
        if not active:
            return finish('native_environment_stop', '시뮬레이터가 R1 후진 전이를 끝까지 승인하지 않았습니다.')
        obs, active = dispatch(sim, neutral, gates.SETTLE, report, item, settling=True)
        if not active:
            return finish('native_environment_stop', '시뮬레이터가 정착 전이를 끝까지 승인하지 않았습니다.')
        report['autonomous_active_transitions'] += STEPS
        report['autonomous_neutral_transitions'] += gates.SETTLE
        item['measured_motion'] = report[motion_key] = measure(before, obs, tracking)
        step = sim.observation_step
        if step == report['next_review_step']:
            report['activity'] = 'saving_review_slot'
            publish()
            slot = atlas_branch.capture_review_slot(folder, sim, step, obs, source['source_group'])
            item['review_slot'] = slot
            report.setdefault('review_slots', []).append(slot)
            key = f'review-{step:06d}'
            current, counts, retained = native_attachments(folder / 'rollout/checkpoints' / key / f'slot_{key}.npz')
            item['native_latch_counts'] = report[counts_key] = counts
            item[retained_key] = report[retained_key] = bool(retained and np.array_equal(current, original))
            report['next_review_step'] += CADENCE
            if not report[retained_key]:
                return finish('native_grip_changed', '정착 저장점에서 R0의 기존 천 파지와 R1의 분리를 확인하지 못했습니다.')
        publish()
