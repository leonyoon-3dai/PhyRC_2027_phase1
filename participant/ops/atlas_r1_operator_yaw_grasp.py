"""Rotate the open R1 jaws at their current length before reviewing a grasp."""

from subprocess import TimeoutExpired

import numpy as np

from participant.collection import atlas_skills
from participant.collection.codex_actor import ActorError
from participant.ops import atlas_gate_practice as gates, atlas_restore_practice as practice
from participant.ops import atlas_r1_left_arm_view as view
from participant.ops.atlas_r1_hem_regrasp import _world_pad


PHASE = view.CLOCKWISE_YAW
PULSE_STEPS = 2
SWEEP_PULSES = 10


def run(folder, actor, sim, obs, report, actions, publish, dispatch, operator_note):
    """Try the reviewed clockwise sweep or the operator's bounded positioning pulse."""
    geometry = report['r0_rear_geometry']
    scales = practice.read(folder/'rollout/run_metadata.json')['public_interface']['action_scales']
    tracking = view.clockwise_yaw_start(obs, hold_current_arm=True)
    held_arm = np.asarray(tracking['held_r1_joints'])
    neutral = np.zeros((2, 9), dtype=np.float32)
    report.update(working_phase=PHASE, r1_clockwise_yaw_tracking=tracking)

    def review(reviewer, reason=None):
        report['activity'] = 'model_request' if reason is None else 'replanning_on_same_frame'
        publish()
        return view.observe_blue_tip(
            folder, reviewer, obs, judging=reason is not None, outward_view_only=True,
            outward_until_feedback=True, clockwise_yaw=True, yaw_depth=True,
            slow_clockwise_yaw=True, single_yaw_pulse=reason is not None, reassess=reason,
        )

    def assess(reviewer, reason=None):
        try:
            proof = review(reviewer, reason)
        except (ActorError, TimeoutError, TimeoutExpired) as exc:
            proof = dict(route='unclear', support='unclear', purpose='hold', anchor_retained=False,
                         evidence=f'현재 회전 경로를 판독하지 못했습니다. {exc}')
        report.setdefault('r1_operator_yaw_reviews', []).append(proof)
        return proof

    def approved(proof):
        return proof['route']=='clear' and view.continuous_motion_approved(proof, 'yaw')

    proof = assess(actor)
    if operator_note():
        return obs, 'operator_feedback', None
    pulses = SWEEP_PULSES
    operator_pulse = False
    if not approved(proof):
        if proof['route'] in ('blocked', 'unsafe') or proof['support']=='lost':
            return obs, 'hold', proof['evidence']
        practice.check_window()
        reviewer = practice.make_actor(folder/f'yaw-grasp-local-{sim.observation_step:06d}')
        try:
            proof = assess(reviewer, proof['evidence'])
        finally:
            reviewer.close()
        if operator_note():
            return obs, 'operator_feedback', None
        operator_pulse = (proof['route']=='unclear' and proof['anchor_retained']
                          and atlas_skills.closed_grips(obs)==[True, False])
        if not (approved(proof) or operator_pulse):
            return obs, 'hold', proof['evidence']
        pulses = 1

    for _ in range(pulses):
        practice.check_window()
        if operator_note():
            return obs, 'operator_feedback', None
        try:
            if operator_pulse:
                # The positioning instruction permits one native sweep with the jaws open.
                # An unconfirmed gap still cannot authorize closure or a larger sweep.
                action, plan = view._clockwise_yaw_candidate(
                    geometry, obs, PULSE_STEPS, scales['BASE_ANGULAR_RATE'], held_arm=held_arm,
                )
            else:
                action, plan = view.blue_tip_action(
                    geometry, obs, proof, scales, PULSE_STEPS, outward_view_only=True,
                    outward_until_feedback=True, clockwise_yaw=True, clockwise_held_arm=held_arm,
                )
        except ValueError as exc:
            return obs, 'hold', f'시계 방향 회전의 간격 또는 자세를 확인하지 못했습니다. {exc}'
        item = dict(index=len(actions), start_step=sim.observation_step, phase=PHASE,
                    model=proof['model'], effort=proof['effort'],
                    decision=dict(plan, worker=1, steps=PULSE_STEPS), independent_review=proof,
                    operator_authorized_local_pulse=operator_pulse)
        actions.append(item)
        report.update(decision_count=len(actions), activity='executing_action')
        publish()
        before = obs
        moved, active = dispatch(sim, action, PULSE_STEPS, report, item, settling=False)
        if not active:
            raise RuntimeError('R1 clockwise pulse was not acknowledged')
        obs, active = dispatch(sim, neutral, gates.SETTLE, report, item, settling=True)
        if not active:
            raise RuntimeError('R1 clockwise settling was not acknowledged')
        report['autonomous_active_transitions'] += PULSE_STEPS
        report['autonomous_neutral_transitions'] += gates.SETTLE
        motion = view.measure_clockwise_yaw(geometry, before, moved, obs, plan, tracking)
        anchor_drift = 1000*max(float(np.linalg.norm(_world_pad(current, 0)-_world_pad(before, 0)))
                                for current in (moved, obs))
        motion['r0_pad_world_drift_mm'] = round(anchor_drift, 3)
        motion['verified_direction'] = bool(motion['verified_direction'] and anchor_drift<5.
                                            and atlas_skills.closed_grips(obs)==[True, False])
        item['measured_motion'] = report['last_r1_operator_yaw_motion'] = motion
        publish()
        if not motion['verified_direction']:
            return obs, 'hold', '정착 화면에서 시계 방향 회전과 R0 파지, 열린 R1 자세를 모두 확인하지 못했습니다.'
    return obs, 'rotated', None
