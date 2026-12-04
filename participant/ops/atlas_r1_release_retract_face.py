"""Release R1 and reposition it while R0 retains the cloth."""

from pathlib import Path

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_branch, atlas_gate_practice as gates, atlas_plan_hold, atlas_restore_practice as practice
from participant.ops import atlas_r1_face_wearer as face, atlas_r1_left_arm_view as view
from participant.ops.atlas_overview_orbit import project_base_motion


PHASE = 'r1_release_retract_face'
RELEASE, RETRACT, ADVANCE, FACE, DONE = 'release', 'retract', 'advance', 'face', 'complete'
RETRACT_M = .020
ADVANCE_M = .055
STEPS = 2
RELEASE_SETTLE = 10
CADENCE = 40
FIXED_ARM = [0, 2, 3, 4]
ARM_LIMITS = np.array([.010, .05, .065, .05, .05])
LATCH_NAMES = ('r0_grab_idx', 'r1_grab_idx')
RECOVERY_CLEARANCE = 'fingertip_r0_m'
RESUME_OPEN_SOURCE = dict(target_run='atlas-demo0206-a01', branch_lane='right', source_run='atlas-demo0204-a01',
                          source_step=12, slot_observation_step=12,
                          slot_sha256='c8566bac2e4b7e0dff9d6165aae3bebdb88248ec22af346a4588246c195f751f')


def _bases(obs):
    return np.asarray(obs['base_pose_world'], dtype=float).reshape(2, 7)


def _targets(obs):
    return np.asarray(obs['controller_target'], dtype=float).reshape(2, 9)


def _angle(first, last):
    first, last = np.asarray(first), np.asarray(last)
    alignment = abs(float(first @ last)) / (np.linalg.norm(first) * np.linalg.norm(last))
    return float(np.degrees(2 * np.arccos(np.clip(alignment, 0., 1.))))


def _start_retract(tracking, obs):
    joints = view._r1_joint_values(obs)
    tracking.update(stage=RETRACT, released_r1_joints=joints.tolist(), released_r1_base=_bases(obs)[1].tolist(),
                    retract_target_m=max(0., joints[1] - RETRACT_M))


def start(geometry, obs):
    forward = np.subtract(geometry['center_world_xy'], geometry['rear_world_xy'])
    length = np.linalg.norm(forward)
    if forward.shape != (2,) or not np.isfinite(length) or length < .1:
        raise ValueError('The public wearer and chair marks do not establish a forward axis')
    return dict(stage=RELEASE, fixed_targets=_targets(obs)[:, :6].tolist(), start_base_poses=_bases(obs).tolist(),
                r0_world_pad=view._world_pad(obs, 0).tolist(), wearer_forward_world_xy=(forward / length).tolist(),
                face_reference='public_overview_wearer_center_horizontal', retraction_mm=0., forward_mm=0.,
                aim_error_deg=round(face._aim_error(geometry, obs), 4), retraction_stalls=0)


def _fixed(obs, tracking, *, opening=False):
    current = _targets(obs)
    initial = np.asarray(tracking['fixed_targets'])
    expected = [True, True] if opening else [True, False]
    anchor_drift = max(np.linalg.norm(_bases(obs)[0, :3] - np.asarray(tracking['start_base_poses'])[0, :3]),
                       np.linalg.norm(view._world_pad(obs, 0) - tracking['r0_world_pad']))
    return (atlas_skills.closed_grips(obs) == expected and anchor_drift < .010
            and np.allclose(current[0, :6], initial[0], rtol=0., atol=1.e-5)
            and np.allclose(current[1, FIXED_ARM], initial[1, FIXED_ARM], rtol=0., atol=1.e-5))


def _recovery_path_clear(margins):
    floor = view.CLEARANCE_FLOORS[RECOVERY_CLEARANCE]
    return (all(all(sample[key] >= limit for key, limit in view.CLEARANCE_FLOORS.items() if key != RECOVERY_CLEARANCE)
                for sample in margins)
            and all(second[RECOVERY_CLEARANCE] >= (floor if first[RECOVERY_CLEARANCE] >= floor
                                                   else first[RECOVERY_CLEARANCE] - .00005)
                    for first, second in zip(margins, margins[1:])))


def _retract_clearance(geometry, obs, distance, *, recovering=False):
    grasp = np.asarray(obs['grasp_pose_base'], dtype=float).reshape(2, 7)
    tips = np.asarray(obs['fingertip_position_base'], dtype=float).reshape(2, 2, 3)
    projected = dict(obs, grasp_pose_base=grasp.copy(), fingertip_position_base=tips.copy())
    samples = [view._clearance(geometry, obs)]
    fractions = (.35, .7, 1.05, 1.4) if recovering else (.7, 1.4)
    for fraction in fractions:
        travel = fraction * distance
        projected['grasp_pose_base'][1, 0] = grasp[1, 0] - travel
        projected['fingertip_position_base'][1, :, 0] = tips[1, :, 0] - travel
        samples.append(view._clearance(geometry, projected))
        if recovering and face._predicted_envelope_gap(projected, 0.) <= 0.:
            raise view.MotionClearanceError('The R1 retraction recovery overlaps the observed R0 gripper envelope')
    if recovering and (not _recovery_path_clear(samples) or face._predicted_envelope_gap(obs, 0.) <= 0.):
        raise view.MotionClearanceError('The R1 recovery path must separate the grippers while preserving other clearances')
    return {key: min(sample[key] for sample in samples) for key in samples[0]}


def candidate(geometry, obs, tracking, scales):
    stage = tracking['stage']
    recovering = stage == RETRACT and tracking.get('clearance_recovery_pending') is True
    target = _targets(obs)[1, 1]
    if not _fixed(obs, tracking, opening=stage == RELEASE):
        raise ValueError('The R1 sequence requires the original R0 anchor and fixed lift and wrist targets')
    action = np.zeros((2, 9), dtype=np.float32)
    details = {}
    if stage == RELEASE:
        if not np.isclose(target, tracking['fixed_targets'][1][1], rtol=0., atol=1.e-5):
            raise ValueError('R1 telescope target changed before release')
        action[1, 8] = -1.
        margins = view._clearance(geometry, obs)
    elif stage == RETRACT:
        scale = scales['ARM_RATE'] * view.STEP_SECONDS * STEPS
        speed = .075 if recovering else .055
        delta = min(speed * scale, max(0., target - tracking['retract_target_m']))
        action[1, 4] = -delta / scale
        details['retract_command_mm'] = round(1000 * delta, 3)
        remaining_sweep = max(delta, view._r1_joint_values(obs)[1] - target + delta)
        margins = _retract_clearance(geometry, obs, remaining_sweep, recovering=recovering)
        if recovering:
            details['clearance_recovery'] = True
    else:
        if not np.isclose(target, tracking['settled_telescope_target_m'], rtol=0., atol=1.e-5):
            raise ValueError('The post-retraction R1 telescope target changed')
        if stage == ADVANCE:
            axis = np.asarray(tracking['wearer_forward_world_xy'])
            cross = np.array([-axis[1], axis[0]])
            offset = (_bases(obs)[1, :2] - tracking['base_motion_origin_xy']) @ cross
            if abs(offset) > .008:
                raise ValueError('The R1 base left the forward line')
            correction = float(np.clip(-tracking['steering_bias_rad'] - 80. * offset, -.15, .15))
            world = np.cos(correction) * axis + np.sin(correction) * cross
            current = dict(obs, base_pose_world=_bases(obs))
            basis = np.column_stack([project_base_motion(geometry, current, 1, direction)['motion_world_xy']
                                     for direction in ((1, 0), (0, 1))])
            local = np.linalg.solve(basis, world)
            scale = scales['BASE_LINEAR_RATE'] * view.STEP_SECONDS * STEPS
            distance = min(.10 * scale, max(.0015, ADVANCE_M - tracking['forward_mm'] / 1000))
            action[1, :2] = local * (distance / scale)
            margins = view._clearance(geometry, obs, movement_xy=1.4 * distance * world)
            details['steering_rad'] = correction
        elif stage == FACE:
            error = face._aim_error(geometry, obs)
            sign = 1 if error > 0. else -1
            speed = .075 if abs(error) > 10. else view.CLOCKWISE_YAW_SPEED
            angle = sign * speed * scales['BASE_ANGULAR_RATE'] * view.STEP_SECONDS * STEPS
            margins = view._clearance(geometry, obs, yaw=1.4 * angle)
            if not view._clear(margins):
                angle *= view.CLOCKWISE_YAW_SLOW_SPEED / speed
                margins = view._clearance(geometry, obs, yaw=1.4 * angle)
            if face._predicted_envelope_gap(obs, 1.4 * angle) <= 0.:
                raise view.MotionClearanceError('The R1 yaw path overlaps the R0 gripper envelope')
            action[1, 2] = angle / (scales['BASE_ANGULAR_RATE'] * view.STEP_SECONDS * STEPS)
            details.update(yaw_sign=sign, nominal_yaw_deg=round(float(np.degrees(angle)), 4))
        else:
            raise ValueError('Unknown R1 motion stage')

    if not recovering and not view._clear(margins):
        raise view.MotionClearanceError(f'The R1 {stage} path lacks wearer, chair or robot clearance')
    return validate_action(action, STEPS), dict(purpose=PHASE, motion_stage=stage, expected_grips=[True, False],
        predicted_clearance={key: round(value, 4) for key, value in margins.items()}, **details)


def measure(geometry, before, moved, after, plan, tracking):
    stage = tracking['stage']
    recovering = stage == RETRACT and tracking.get('clearance_recovery_pending') is True
    scenes = (moved, after)
    bases = _bases(after)
    fixed = all(_fixed(scene, tracking) for scene in scenes)
    clear = all(view._clear(view._clearance(geometry, scene)) for scene in scenes)
    joint = view._r1_joint_values(after)
    margins = view._clearance(geometry, after)
    motion = dict(motion_stage=stage, measured_clearance={key: round(value, 4) for key, value in margins.items()})
    if recovering:
        samples = [view._clearance(geometry, scene) for scene in (before, moved, after)]
        envelope_gap = face._observed_envelope_gap(before, moved, after)
        clear = _recovery_path_clear(samples) and envelope_gap > 0.
        motion.update(clearance_recovery=True, gripper_envelope_gap_m=round(envelope_gap, 4),
                      between_grippers_mm=[round(1000 * sample[RECOVERY_CLEARANCE], 3) for sample in samples],
                      clearance_floor_restored=all(view._clear(sample) for sample in samples[1:]))
    if stage == RELEASE:
        displacement = max(np.linalg.norm(_bases(scene)[1, :3] - _bases(before)[1, :3]) for scene in scenes)
        fingers = np.asarray(after['joint_position'], dtype=float).reshape(2, 13)[1, -2:]
        opening = float(min(fingers))
        original_telescope = tracking['fixed_targets'][1][1]
        verified = (displacement < .008 and _angle(bases[1, 3:], _bases(before)[1, 3:]) < 2.
                    and _targets(after)[1, 5] >= .49 and opening > .35
                    and np.isclose(_targets(after)[1, 1], original_telescope, rtol=0., atol=1.e-5))
        motion.update(gripper_finger_position_rad=fingers.round(4).tolist(), r1_base_drift_mm=round(1000 * displacement, 3))
        if fixed and clear and verified:
            _start_retract(tracking, after)
    elif stage == RETRACT:
        rest = np.asarray(tracking['released_r1_base'])
        joints = np.asarray([view._r1_joint_values(scene) for scene in scenes])
        joint_drift = np.abs(joints - tracking['released_r1_joints']).max(axis=0)
        base_drift = max(np.linalg.norm(_bases(scene)[1, :3] - rest[:3]) for scene in scenes)
        retracted = tracking['released_r1_joints'][1] - joint[1]
        progress = view._r1_joint_values(before)[1] - joint[1]
        complete = retracted >= RETRACT_M - .0025 and _targets(after)[1, 1] <= tracking['retract_target_m'] + 1.e-4
        restored = not recovering or motion['clearance_floor_restored']
        tracking['retraction_stalls'] = 0 if progress > .00015 else tracking['retraction_stalls'] + 1
        verified = (base_drift < .008 and _angle(bases[1, 3:], rest[3:]) < 2.
                    and np.all(joint_drift[FIXED_ARM] < ARM_LIMITS[FIXED_ARM]) and retracted <= RETRACT_M + .008
                    and (complete and restored or not complete and tracking['retraction_stalls'] <= 2))
        tracking['retraction_mm'] = round(1000 * retracted, 3)
        motion.update(total_retraction_mm=tracking['retraction_mm'], r1_base_drift_mm=round(1000 * base_drift, 3))
        if fixed and clear and verified and recovering and restored:
            tracking['clearance_recovery_pending'] = False
        if fixed and clear and verified and complete and restored:
            tracking.update(stage=ADVANCE, base_motion_origin_xy=bases[1, :2].tolist(), base_motion_heading=bases[1, 3:].tolist(),
                            steering_bias_rad=.018, settled_r1_joints=joint.tolist(),
                            settled_telescope_target_m=float(_targets(after)[1, 1]))
    elif stage == ADVANCE:
        axis = np.asarray(tracking['wearer_forward_world_xy'])
        cross = np.array([-axis[1], axis[0]])
        offset = bases[1, :2] - tracking['base_motion_origin_xy']
        pulse = bases[1, :2] - _bases(before)[1, :2]
        distance = float(pulse @ axis)
        transverse = float(pulse @ cross)
        if distance > .0005:
            bias = np.arctan2(transverse, distance) - plan['steering_rad']
            tracking['steering_bias_rad'] = float(np.clip(.55 * tracking['steering_bias_rad'] + .45 * bias, -.15, .15))
        tracking['forward_mm'] = round(float(1000 * (offset @ axis)), 3)
        heading_drift = max(_angle(_bases(scene)[1, 3:], tracking['base_motion_heading']) for scene in scenes)
        verified = (distance > .00015 and abs(float(offset @ cross)) < .008 and heading_drift < 2.
                    and all(np.all(np.abs(view._r1_joint_values(scene) - tracking['settled_r1_joints']) < ARM_LIMITS)
                            for scene in scenes))
        motion.update(total_forward_mm=tracking['forward_mm'], cross_track_mm=round(float(1000 * (offset @ cross)), 3),
                      r1_heading_drift_deg=round(heading_drift, 4))
        if fixed and clear and verified and tracking['forward_mm'] >= 1000 * ADVANCE_M - 2.:
            yaw_tracking = view.clockwise_yaw_start(after, hold_current_arm=True)
            tracking.update(stage=FACE, yaw_tracking=yaw_tracking)
    elif stage == FACE:
        motion.update(view.measure_clockwise_yaw(geometry, before, moved, after, plan, tracking['yaw_tracking'],
                                                continuous=True, held_limits=ARM_LIMITS))
        progress = abs(face._aim_error(geometry, before)) - abs(face._aim_error(geometry, after))
        verified = (motion['verified_direction'] and progress > 0.
                    and motion['peak_center_slip_mm'] < 8. and face._observed_envelope_gap(before, moved, after) > 0.)
        motion['aim_progress_deg'] = round(progress, 4)
    else:
        raise ValueError('Unknown R1 motion stage')
    tracking['aim_error_deg'] = round(face._aim_error(geometry, after), 4)
    return dict(motion, verified_direction=bool(fixed and clear and verified), aim_error_deg=tracking['aim_error_deg'])


def run(folder, source, sim, obs, report, actions, on_update, dispatch):
    geometry = source['source_r0_rear_geometry']
    scales = practice.read(folder / 'rollout/run_metadata.json')['public_interface']['action_scales']
    source_slot = practice.OUT / Path(source['slot_path']).relative_to('/output')
    resume_open = source.get('source_r1_release_retract_face_resume_open') is True
    if resume_open and any(source.get(key) != value for key, value in RESUME_OPEN_SOURCE.items()):
        raise ValueError('Only the verified right 204 release terminal can resume from an open R1 gripper')
    with np.load(source_slot, allow_pickle=False) as checkpoint:
        original = checkpoint[LATCH_NAMES[0]]
        released = checkpoint[LATCH_NAMES[1]] if LATCH_NAMES[1] in checkpoint else np.empty(0, dtype=np.int64)
    if (not len(original) or bool(len(released)) != (not resume_open)
            or atlas_skills.closed_grips(obs) != [True, not resume_open]):
        raise ValueError('R1 motion requires original R0 cloth support and the approved restored R1 grip state')
    tracking = start(geometry, obs)
    if resume_open:
        _start_retract(tracking, obs)
        recovery_pending = not view._clear(view._clearance(geometry, obs))
        tracking.update(resumed_after_open=True, clearance_recovery_pending=recovery_pending)
        report[f'{PHASE}_native_latch_counts'] = [len(original), 0]
        report[f'{PHASE}_r0_retained_r1_released'] = True
    tracking_key = f'{PHASE}_tracking'
    stage_key = f'{PHASE}_stage'
    motion_key = f'last_{PHASE}_motion'
    report.update(working_phase=PHASE, working_robot=1, r0_rear_geometry=geometry, next_review_step=CADENCE,
                  autonomous_active_transitions=0, autonomous_neutral_transitions=0)
    report.update({f'source_{PHASE}': True, tracking_key: tracking})
    neutral = np.zeros((2, 9), dtype=np.float32)
    checked, notes_by_frame = set(), {}
    verified_steps = set()

    def publish():
        report[stage_key] = tracking['stage']
        practice.write(folder / 'actions.json', actions)
        gates.write_report(folder, report, on_update)

    def finish(cause, evidence, *, status='uncertain'):
        r0, r1 = atlas_skills.closed_grips(obs)
        report.update(closure_reason=f'{PHASE}_{cause}', closure_evidence=evidence,
                      terminal_r0_gripper_closed=r0, terminal_r1_gripper_closed=r1)
        publish()
        return status

    def verify_attachments(step, item):
        if step not in verified_steps:
            report['activity'] = 'saving_review_slot'
            publish()
            slot = atlas_branch.capture_review_slot(folder, sim, step, obs, source['source_group'])
            item['review_slot'] = slot
            report.setdefault('review_slots', []).append(slot)
            key = f'review-{step:06d}'
            with np.load(folder / 'rollout/checkpoints' / key / f'slot_{key}.npz', allow_pickle=False) as checkpoint:
                current, r1 = [checkpoint[name] if name in checkpoint.files else np.empty(0, dtype=np.int64)
                               for name in LATCH_NAMES]
                r1_detached = int(checkpoint['r1_grab_ci']) == -1 and not len(r1)
            counts = [len(current), len(r1)]
            retained = bool(np.array_equal(current, original) and r1_detached)
            item['native_latch_counts'] = report[f'{PHASE}_native_latch_counts'] = counts
            report[f'{PHASE}_r0_retained_r1_released'] = retained
            if not retained:
                return False
            verified_steps.add(step)
        return True

    while True:
        practice.check_window()
        step = sim.observation_step
        notes = atlas_plan_hold.live_frame_notes(folder, step, checked=checked, valid=notes_by_frame)
        if notes:
            report['operator_plan_feedback'] = notes[-1]
            return finish('operator_feedback', notes[-1]['observation'], status='operator_feedback')
        stage = tracking['stage']
        if stage == FACE and resume_open:
            from participant.ops import atlas_r1_front_alignment

            tracking['stage'] = 'frontal_handoff'
            publish()
            return atlas_r1_front_alignment.run(folder, source, sim, obs, report, actions, on_update, dispatch,
                                                 source_anchor=original)
        if stage == FACE and abs(tracking['aim_error_deg']) <= face.ALIGNMENT_TOLERANCE_DEG:
            if not verify_attachments(step, actions[-1]):
                return finish('native_grip_changed', 'R0 파지점 유지와 R1 분리를 네이티브 상태에서 확인하지 못했습니다.')
            tracking['stage'] = DONE
            return finish('alignment_reached', 'R0 파지를 유지하고 R1 집게 열기, 팔 후퇴, 전진과 착용자 중심을 향한 수평 회전을 완료했습니다.',
                          status='completed')
        try:
            action, plan = candidate(geometry, obs, tracking, scales)
        except ValueError as exc:
            return finish('native_clearance_stop', str(exc))
        item = dict(index=len(actions), start_step=step, phase=PHASE, motion_stage=stage, operator_authorized=True,
                    model=None, effort=None, decision=dict(plan, worker=1, steps=STEPS))
        actions.append(item)
        report.update(activity='executing_action', decision_count=len(actions))
        publish()
        before = obs
        moved, active = dispatch(sim, action, STEPS, report, item, settling=False)
        if not active:
            raise RuntimeError(f'{PHASE} pulse was not acknowledged')
        settle = RELEASE_SETTLE if stage == RELEASE else gates.SETTLE
        obs, active = dispatch(sim, neutral, settle, report, item, settling=True)
        if not active:
            raise RuntimeError(f'{PHASE} settling was not acknowledged')
        report['autonomous_active_transitions'] += STEPS
        report['autonomous_neutral_transitions'] += settle
        motion = measure(geometry, before, moved, obs, plan, tracking)
        item['measured_motion'] = report[motion_key] = motion
        step = sim.observation_step
        verified_recovery = motion.get('clearance_floor_restored') is True and motion['verified_direction']
        if stage == RELEASE or verified_recovery or step == report['next_review_step']:
            if step == report['next_review_step']:
                report['next_review_step'] += CADENCE
            if not verify_attachments(step, item):
                return finish('native_grip_changed', '기존 R0 파지점과 R1 분리 상태가 동시에 확인되지 않았습니다.')
        if verified_recovery:
            report[f'{PHASE}_clearance_recovery_step'] = step
        if not motion['verified_direction']:
            return finish('native_motion_stop', f'정착 관측에서 R1 {stage} 동작, 고정 자세 또는 현재 두 집게 상태를 확인하지 못했습니다.')
        publish()
