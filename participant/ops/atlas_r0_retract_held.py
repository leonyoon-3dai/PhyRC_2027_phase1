"""Shorten R0's telescope while its native hold carries the garment."""

from pathlib import Path

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_branch, atlas_gate_practice as gates, atlas_plan_hold, atlas_restore_practice as practice
from participant.ops.atlas_r1_front_orbit import _fixed_targets


PHASE = 'r0_retract_held'
STEPS = 2
CADENCE = 40
SPEED = -.02
MIN_EXTENSION_M = .004
EXPECTED_GRIPS = [True, False]
R0_FIXED_TARGETS = [0, 2, 3, 4, 5]


def _extension(obs):
    return float(np.asarray(obs['joint_position'], dtype=float).reshape(2, 13)[0, 4:8].sum())


def candidate():
    action = np.zeros((2, 9), dtype=np.float32)
    action[0, 4] = SPEED
    return validate_action(action, STEPS), dict(purpose=PHASE, axis='arm_extension', sign=-1, worker=0,
                                               steps=STEPS, expected_grips=EXPECTED_GRIPS.copy())


def start(obs):
    return dict(initial_extension_m=_extension(obs),
                initial_pose=practice.recorded_pose(obs),
                fixed_targets=_fixed_targets(obs).tolist(),
                r0_retract_mm=0.)


def measure(before, after, tracking):
    extension = _extension(after)
    delta = 1000. * (_extension(before) - extension)
    tracking['r0_retract_mm'] = round(1000. * (tracking['initial_extension_m'] - extension), 3)
    changes = practice.pose_change(tracking['initial_pose'], after)
    return dict(verified_direction=bool(delta > 0.), r0_pulse_retract_mm=round(delta, 3),
                r0_retract_mm=tracking['r0_retract_mm'], r0_extension_mm=round(1000. * extension, 3),
                chassis_drift_mm=(1000. * np.asarray(changes['base_pose_world_translation_m'])).round(3).tolist(),
                chassis_rotation_deg=np.round(changes['base_pose_world_rotation_deg'], 4).tolist(),
                gripper_commands_closed=atlas_skills.closed_grips(after))


def native_attachments(checkpoint_path):
    """Read the native membership and confirm that the open R1 is detached."""
    with np.load(checkpoint_path, allow_pickle=False) as checkpoint:
        memberships = [checkpoint.get(key, np.empty(0, dtype=np.int64))
                       for key in ('r0_grab_idx', 'r1_grab_idx')]
        counts = list(map(len, memberships))
        retained = (counts == [256, 0] and checkpoint['r0_grab_ci'].item() == 0
                    and checkpoint['r1_grab_ci'].item() == -1 and checkpoint['r0_ctl'][-1].item() == 1.
                    and checkpoint['r1_ctl'][-1].item() == 0.)
    return memberships[0], counts, retained


def run(folder, source, sim, obs, report, actions, on_update, dispatch):
    slot_path = practice.OUT / Path(source['slot_path']).relative_to('/output')
    original, counts, retained = native_attachments(slot_path)
    if atlas_skills.closed_grips(obs) != EXPECTED_GRIPS or not retained:
        raise ValueError('R0 retraction requires the original R0 cloth grip and an open, detached R1')

    tracking = start(obs)
    targets = np.asarray(tracking['fixed_targets'])
    tracking_key, motion_key, counts_key = f'{PHASE}_tracking', f'last_{PHASE}_motion', f'{PHASE}_native_latch_counts'
    retained_key = f'{PHASE}_r0_retained_r1_released'
    report.update(working_phase=PHASE, working_robot=0, next_review_step=CADENCE,
                  r0_rear_geometry=source['source_r0_rear_geometry'],
                  autonomous_active_transitions=0, autonomous_neutral_transitions=0)
    report.update({f'source_{PHASE}': True, f'{PHASE}_stage': 'retract',
                   tracking_key: tracking, counts_key: counts, retained_key: retained})
    action, plan = candidate()
    neutral = np.zeros_like(action)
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

    def finish_on_feedback(note):
        report['operator_plan_feedback'] = note
        return finish('operator_feedback', note['observation'], status='operator_feedback')

    def hold_at_limit():
        report[f'{PHASE}_stage'] = 'limit_hold'

        def operator_reply():
            note = report['plan_hold']['operator_feedback'][-1]
            return dict(outcome='continue', evidence=note['observation'], cue=note)

        reason = 'R0 팔이 수축 범위 끝에 가까워 현재 자세를 유지하며 다음 지시를 기다립니다.'
        reply = atlas_plan_hold.reassessment_hold(folder, report, sim, reason, operator_reply, publish, operator_only=True)
        return finish_on_feedback(reply['cue'])

    while True:
        practice.check_window()
        step = sim.observation_step
        notes = atlas_plan_hold.live_frame_notes(folder, step, checked=checked, valid=notes_by_frame)
        if notes:
            return finish_on_feedback(notes[-1])
        if atlas_skills.closed_grips(obs) != EXPECTED_GRIPS:
            return finish('native_grip_changed', 'R0 파지 또는 R1 그리퍼 열림 상태가 바뀌었습니다.')
        current_targets = _fixed_targets(obs)
        if (not np.allclose(current_targets[0, R0_FIXED_TARGETS], targets[0, R0_FIXED_TARGETS], rtol=0., atol=1.e-5)
                or not np.allclose(current_targets[1], targets[1], rtol=0., atol=1.e-5)):
            return finish('native_fixed_target_changed', '팔 길이 이외의 로봇 관절 목표가 바뀌었습니다.')
        if _extension(obs) <= MIN_EXTENSION_M or current_targets[0, 1] <= 0.:
            return hold_at_limit()

        item = dict(index=len(actions), start_step=step, phase=PHASE, operator_authorized=True,
                    model=None, effort=None, decision=plan.copy())
        actions.append(item)
        report.update(activity='executing_action', decision_count=len(actions))
        publish()
        before = obs
        obs, active = dispatch(sim, action, STEPS, report, item, settling=False)
        if not active:
            return finish('native_environment_stop', '시뮬레이터가 R0 팔 수축 전이를 끝까지 승인하지 않았습니다.')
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
