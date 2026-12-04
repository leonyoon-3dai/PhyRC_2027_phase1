"""Run native R1 lowering, yaw, and operator-directed forward motion."""

from pathlib import Path

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_branch, atlas_gate_practice as gates, atlas_plan_hold, atlas_restore_practice as practice
from participant.ops.atlas_r0_retract_held import EXPECTED_GRIPS, native_attachments
from participant.ops.atlas_r1_front_orbit import _fixed_targets
from participant.ops.atlas_r1_hem_regrasp import _r1_joint_values, _rotate
from participant.ops.atlas_r1_left_arm_view import CLOCKWISE_YAW_SLOW_SPEED, STEP_SECONDS


PHASE = 'r1_lower_then_yaw'
LOWER, YAW = f'{PHASE}_lower', f'{PHASE}_yaw'
FORWARD_PHASE = 'r1_forward_operator'
FORWARD_LOWER, FORWARD = f'{FORWARD_PHASE}_lower', f'{FORWARD_PHASE}_forward'
COUNTERCLOCKWISE_PHASE = 'r1_counterclockwise_operator'
COUNTERCLOCKWISE_CLOSE = f'{COUNTERCLOCKWISE_PHASE}_close'
COUNTERCLOCKWISE_VERIFY = f'{COUNTERCLOCKWISE_PHASE}_verify'
COUNTERCLOCKWISE_YAW = f'{COUNTERCLOCKWISE_PHASE}_yaw'
GRASP_LOWER = 'r1_grasp_lower'
GRASP_LOWER_FORWARD = 'r1_grasp_lower_forward'
GRASP_LOWER_STAGES = (GRASP_LOWER, GRASP_LOWER_FORWARD)
GRASP_RAISE = 'r1_grasp_raise'
GRASP_LIFT_STAGES = (*GRASP_LOWER_STAGES, GRASP_RAISE)
LIFT_UPPER_LIMIT_M = 1.2
FORWARD_AND_LOWER = 'r1_forward_and_lower'
GRASPED = [True,True]
FORWARD_SPEED = .10
LOWER_DISTANCE_M = .005
STEPS, CADENCE = 2, 40


def candidate(obs, scales, stage):
    duration = STEP_SECONDS * STEPS
    action = np.zeros((2,9),dtype=np.float32)
    if stage == COUNTERCLOCKWISE_CLOSE:
        action[1,8] = 1.
        plan = dict(purpose='close_r1_at_current_pose')
    elif stage in (LOWER, FORWARD_LOWER, FORWARD_AND_LOWER, *GRASP_LOWER_STAGES):
        rate = scales['LIFT_RATE']
        lowering = min(LOWER_DISTANCE_M,float(_fixed_targets(obs)[1,0]))
        if not 0.<rate<=2. or lowering<.0005:
            raise ValueError('R1을 낮출 수 있는 리프트 목표 범위 또는 제어 속도를 확인하지 못했습니다.')
        action[1,3] = -lowering/(rate*duration)
        plan = dict(purpose='lower_r1_lift',nominal_lower_mm=round(1000*lowering,3))
    elif stage == GRASP_RAISE:
        rate = scales['LIFT_RATE']
        rise = min(LOWER_DISTANCE_M, LIFT_UPPER_LIMIT_M - float(_fixed_targets(obs)[1, 0]))
        if not 0. < rate <= 2. or rise < .0005:
            raise ValueError('R1 상승에 필요한 리프트 범위 또는 제어 속도를 확인하지 못했습니다.')
        action[1, 3] = rise / (rate * duration)
        plan = dict(purpose='raise_r1_lift', nominal_raise_mm=round(1000 * rise, 3))
    elif stage in (YAW, COUNTERCLOCKWISE_YAW):
        rate = scales['BASE_ANGULAR_RATE']
        if not 0.<rate<=5.:
            raise ValueError('R1 베이스의 회전 제어 속도를 확인하지 못했습니다.')
        counterclockwise = stage == COUNTERCLOCKWISE_YAW
        action[1,2] = CLOCKWISE_YAW_SLOW_SPEED if counterclockwise else -CLOCKWISE_YAW_SLOW_SPEED
        direction = 'counterclockwise' if counterclockwise else 'clockwise'
        nominal_deg = round(float(np.degrees(abs(float(action[1,2]))*rate*duration)),4)
        plan = dict(purpose=f'{direction}_r1_base_yaw', **{f'nominal_{direction}_deg':nominal_deg})
    elif stage == FORWARD:
        rate = scales['BASE_LINEAR_RATE']
        if not 0.<rate<=1.:
            raise ValueError('R1 베이스의 전진 제어 속도를 확인하지 못했습니다.')
        action[1,0] = FORWARD_SPEED
        plan = dict(purpose='advance_r1_base',nominal_forward_mm=round(1000*FORWARD_SPEED*rate*duration,3))
    else:
        raise ValueError(f'Unexpected R1 lower-then-yaw stage: {stage}')
    if stage in (GRASP_LOWER_FORWARD, FORWARD_AND_LOWER):
        rate = scales['BASE_LINEAR_RATE']
        if not 0. < rate <= 1.:
            raise ValueError('R1 베이스의 전진 제어 속도를 확인하지 못했습니다.')
        action[1, 0] = FORWARD_SPEED
        plan.update(purpose='lower_r1_lift_and_advance_base',
                    nominal_forward_mm=round(1000*FORWARD_SPEED*rate*duration,3))
    grips = GRASPED if stage in (COUNTERCLOCKWISE_CLOSE, COUNTERCLOCKWISE_YAW, *GRASP_LIFT_STAGES) else EXPECTED_GRIPS
    return validate_action(action,STEPS),dict(plan,worker=1,steps=STEPS,expected_grips=grips.copy())


def _r1_heading(obs):
    base = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[1]
    axis = _rotate(base[3:],np.array([1.,0.,0.]))[:2]
    length = np.linalg.norm(axis)
    if not np.isfinite(length) or length<.25:
        raise ValueError('R1 베이스의 수평 방향을 확인하지 못했습니다.')
    return axis/length


def measure(before, after, tracking, *, counterclockwise=False):
    first,last = _r1_heading(before),_r1_heading(after)
    angle = float(np.degrees(np.arctan2(first[0]*last[1]-first[1]*last[0],float(first@last))))
    if not counterclockwise:
        angle = -angle
    direction = 'counterclockwise' if counterclockwise else 'clockwise'
    angle_key = 'deg' if counterclockwise else 'clockwise_deg'
    lower = 1000*(tracking['initial_lift_m']-_r1_joint_values(after)[0])
    tracking.update(lower_mm=round(float(lower),3))
    tracking[angle_key] = round(tracking[angle_key]+angle,4)
    pose = practice.pose_change(tracking['initial_pose'],after)
    return dict(r1_lower_mm=tracking['lower_mm'],
                **{f'r1_{direction}_deg':tracking[angle_key],f'r1_pulse_{direction}_deg':round(angle,4)},
                r0_chassis_drift_mm=round(1000*pose['base_pose_world_translation_m'][0],3),
                r1_chassis_drift_mm=round(1000*pose['base_pose_world_translation_m'][1],3),
                gripper_commands_closed=atlas_skills.closed_grips(after))


def measure_forward(before, after, tracking):
    original_bases = np.asarray(tracking['initial_pose']['base_pose_world'],dtype=float).reshape(2,7)
    current_bases = np.asarray(after['base_pose_world'],dtype=float).reshape(2,7)
    prior_bases = np.asarray(before['base_pose_world'],dtype=float).reshape(2,7)
    axis = np.asarray(tracking['axis_world_xy'],dtype=float)
    cross_axis = np.array([-axis[1],axis[0]])
    displacement = current_bases[1,:2]-original_bases[1,:2]
    pulse_displacement = current_bases[1,:2]-prior_bases[1,:2]
    tracking.update(forward_mm=round(1000*float(displacement@axis),3),
                    cross_mm=round(1000*float(displacement@cross_axis),3),
                    lower_mm=round(1000*float(tracking['initial_lift_m']-_r1_joint_values(after)[0]),3))
    return dict(r1_forward_mm=tracking['forward_mm'],r1_cross_mm=tracking['cross_mm'],
                r1_pulse_forward_mm=round(1000*float(pulse_displacement@axis),3),
                r1_lower_mm=tracking['lower_mm'],
                r0_chassis_drift_mm=round(1000*float(np.linalg.norm(current_bases[0,:3]-original_bases[0,:3])),3),
                gripper_commands_closed=atlas_skills.closed_grips(after))


def _saved_grips(slot, original_r0):
    with np.load(slot,allow_pickle=False) as checkpoint:
        r0, r1 = (checkpoint.get(key,np.empty(0,dtype=np.int64)) for key in ('r0_grab_idx','r1_grab_idx'))
        counts = [len(r0),len(r1)]
        r0_retained = (np.array_equal(r0,original_r0) and checkpoint['r0_grab_ci'].item()==0
                       and checkpoint['r0_ctl'][-1].item()==1.)
        r1_attached = (bool(len(r1)) and checkpoint['r1_grab_ci'].item()==0
                       and checkpoint['r1_ctl'][-1].item()==1.)
    return r0_retained,r1 if r1_attached else None,counts


def run(folder, source, sim, obs, report, actions, on_update, dispatch):
    forward = source.get(f'source_{FORWARD_PHASE}') is True
    counterclockwise = source.get(f'source_{COUNTERCLOCKWISE_PHASE}') is True
    grasp_then_lower = counterclockwise and source.get('source_r1_grasp_then_lower') is True
    grasp_then_raise = counterclockwise and source.get('source_r1_grasp_then_raise') is True
    grasp_lower_forward = grasp_then_lower and source.get('source_r1_grasp_lower_forward') is True
    operator_only = forward or counterclockwise
    lower_first = forward and source.get(f'source_{FORWARD_PHASE}_lower') is True
    combined = forward and source.get('source_r1_forward_and_lower') is True
    lower_only = lower_first and source.get(f'source_{FORWARD_PHASE}_lower_only') is True
    slot_path = practice.OUT/Path(source['slot_path']).relative_to('/output')
    held_raise = forward and source.get('source_r1_raise_with_grips') is True
    held_motion = held_raise or (forward and source.get('source_r1_forward_with_grips') is True)
    direct_forward = forward and source.get('source_r1_forward_without_review_holds') is True
    if held_motion:
        from participant.ops.atlas_review_slot_source import verify_r1_holding_attachments

        counts = [256, 256]
        verify_r1_holding_attachments(slot_path, slot_path, counts)
        retained = True
    elif direct_forward:
        with np.load(slot_path, allow_pickle=False) as checkpoint:
            counts = [len(checkpoint[f'{robot}_grab_idx']) for robot in ('r0', 'r1')]
    else:
        original,counts,retained = native_attachments(slot_path)
    if not direct_forward and (atlas_skills.closed_grips(obs)!=(GRASPED if held_motion else EXPECTED_GRIPS) or not retained):
        raise ValueError('이 R1 동작에는 R0의 기존 천 파지 및 열린 R1이 필요합니다.')
    scales = practice.read(folder/'rollout/run_metadata.json')['public_interface']['action_scales']
    fixed_targets = _fixed_targets(obs).copy()
    fixed_r0 = fixed_targets[0]
    fixed_arm = fixed_targets[1,1:]
    tracking = dict(initial_lift_m=float(_r1_joint_values(obs)[0]),initial_pose=practice.recorded_pose(obs),
                    lower_mm=0.)
    if forward:
        phase = FORWARD_PHASE
        stage = GRASP_RAISE if held_raise else FORWARD_AND_LOWER if combined else FORWARD_LOWER if lower_first else FORWARD
        tracking.update(axis_world_xy=_r1_heading(obs).tolist(),forward_mm=0.,cross_mm=0.)
        motion_fields = 'lower_mm','forward_mm','cross_mm'
    elif counterclockwise:
        phase, stage = COUNTERCLOCKWISE_PHASE, COUNTERCLOCKWISE_CLOSE
        original_r1 = None
        tracking['deg'] = 0.
        motion_fields = ('deg','lower_mm') if grasp_then_lower or grasp_then_raise else ('deg',)
        if grasp_lower_forward:
            tracking.update(axis_world_xy=_r1_heading(obs).tolist(),forward_mm=0.,cross_mm=0.)
            motion_fields += ('forward_mm','cross_mm')
    else:
        phase, stage = PHASE, LOWER
        tracking['clockwise_deg'] = 0.
        motion_fields = 'lower_mm','clockwise_deg'
    lift_target = None if stage in (LOWER,FORWARD_LOWER,FORWARD_AND_LOWER,GRASP_RAISE) else float(fixed_targets[1,0])
    neutral = np.zeros((2,9),dtype=np.float32)
    checked,notes_by_frame = set(),{}
    report.update(working_phase=stage,working_robot=1,next_review_step=CADENCE,
                  r0_rear_geometry=source['source_r0_rear_geometry'],
                  autonomous_active_transitions=0,autonomous_neutral_transitions=0)
    report.update({f'source_{phase}':True,f'{phase}_tracking':tracking,f'{phase}_native_latch_counts':counts})
    report.update({f'{phase}_{key}':tracking[key] for key in motion_fields})
    if lower_first:
        report[f'source_{phase}_lower'] = True
    if lower_only:
        report[f'source_{phase}_lower_only'] = True
    if counterclockwise:
        report.update({f'{phase}_capture_verified':False, f'{phase}_r0_original_attachment_retained':True})
    elif held_motion:
        report[f'{phase}_both_grips_retained'] = True
    elif not direct_forward:
        report[f'{phase}_r0_retained_r1_released'] = True

    def publish():
        practice.write(folder/'actions.json',actions)
        gates.write_report(folder,report,on_update)

    def finish(reason,evidence,*,status='uncertain'):
        r0,r1 = atlas_skills.closed_grips(obs)
        report.update(closure_reason=f'{phase}_{reason}',closure_evidence=evidence,
                      terminal_r0_gripper_closed=r0,terminal_r1_gripper_closed=r1)
        publish()
        return status

    def feedback():
        notes = atlas_plan_hold.live_frame_notes(folder,sim.observation_step,checked=checked,valid=notes_by_frame)
        if notes:
            report['operator_plan_feedback'] = notes[-1]
            return finish('feedback' if operator_only else 'operator_feedback',notes[-1]['observation'],
                          status='operator_feedback')

    while True:
        practice.check_window()
        step = sim.observation_step
        limit = source.get('source_post_close_translation_steps')
        if limit and step >= limit:
            return finish('requested_distance_check',
                          '승인된 직선 이동의 첫 40전이에서 정착해 다음 지시를 기다립니다.', status='completed')
        if outcome := feedback():
            return outcome
        expected_grips = GRASPED if held_motion or stage in (COUNTERCLOCKWISE_YAW, *GRASP_LIFT_STAGES) else EXPECTED_GRIPS
        if not direct_forward and atlas_skills.closed_grips(obs)!=expected_grips:
            return finish('native_grip_changed','기존 R0 또는 R1 그리퍼 명령 상태가 바뀌었습니다.')
        current = _fixed_targets(obs)
        if not direct_forward and (not np.allclose(current[0],fixed_r0,rtol=0.,atol=1.e-5)
                or not np.allclose(current[1,1:],fixed_arm,rtol=0.,atol=1.e-5)
                or (lift_target is not None and abs(current[1,0]-lift_target)>1.e-5)):
            return finish('native_fixed_target_changed','유지해야 하는 팔 또는 그리퍼 목표가 바뀌었습니다.')
        if (lower_only or combined or stage in GRASP_LOWER_STAGES) and current[1, 0] < .0005:
            return finish('lift_limit', 'R1 리프트가 하한에 도달했습니다.', status='completed')
        if stage == GRASP_RAISE and LIFT_UPPER_LIMIT_M - current[1, 0] < .0005:
            return finish('lift_limit', 'R1 리프트가 상한에 도달했습니다.', status='completed')
        try:
            action,plan = candidate(obs,scales,stage)
        except ValueError as exc:
            return finish('native_command_unavailable',str(exc))
        if direct_forward or held_motion:
            plan['expected_grips'] = atlas_skills.closed_grips(obs)
        item = dict(index=len(actions),start_step=step,phase=stage,operator_authorized=True,
                    model=None,effort=None,decision=plan)
        actions.append(item)
        report.update(activity='executing_action',working_phase=stage,decision_count=len(actions))
        publish()
        before = obs
        obs,active = dispatch(sim,action,STEPS,report,item,settling=False)
        if not active:
            return finish('native_environment_stop','시뮬레이터가 R1 동작 전이를 끝까지 승인하지 않았습니다.')
        report['autonomous_active_transitions'] += STEPS
        if stage == COUNTERCLOCKWISE_CLOSE:
            report['working_phase'] = COUNTERCLOCKWISE_VERIFY
            publish()
            # The simulator checks for cloth only after the jaws close and the garment settles.
            # Use the first regular checkpoint so a saved grasp is available before any yaw.
            settle = CADENCE - STEPS
            settle_start = sim.observation_step
            for offset in range(0,settle,20):
                item.pop('settled_step',None)
                count = min(20,settle-offset)
                obs,active = dispatch(sim,neutral,count,report,item,settling=True)
                item['neutral_steps'] = sim.observation_step-settle_start
                if not active:
                    return finish('native_environment_stop','시뮬레이터가 파지 정착을 끝까지 승인하지 않았습니다.')
                report['autonomous_neutral_transitions'] += count
                if offset+count < settle and (outcome := feedback()):
                    return outcome
        else:
            settle = gates.SETTLE
            obs,active = dispatch(sim,neutral,settle,report,item,settling=True)
            if not active:
                return finish('native_environment_stop','시뮬레이터가 정착 전이를 끝까지 승인하지 않았습니다.')
            report['autonomous_neutral_transitions'] += settle
        motion = (measure_forward(before,obs,tracking) if forward or stage == GRASP_LOWER_FORWARD else
                  measure(before,obs,tracking.copy() if stage==COUNTERCLOCKWISE_CLOSE else tracking,
                          counterclockwise=counterclockwise))
        if stage == COUNTERCLOCKWISE_CLOSE:
            motion['r1_pre_yaw_drift_deg'] = motion.pop('r1_counterclockwise_deg')
            motion.pop('r1_pulse_counterclockwise_deg')
        item['measured_motion'] = report[f'last_{phase}_motion'] = motion
        report.update({f'{phase}_{key}':tracking[key] for key in motion_fields})
        step = sim.observation_step
        if step==report['next_review_step']:
            report['activity'] = 'saving_review_slot'
            publish()
            checkpoint = atlas_branch.capture_review_slot(folder,sim,step,obs,source['source_group'])
            item['review_slot'] = checkpoint
            report.setdefault('review_slots',[]).append(checkpoint)
            key = f'review-{step:06d}'
            checkpoint_path = folder/'rollout/checkpoints'/key/f'slot_{key}.npz'
            report['next_review_step'] += CADENCE
            if counterclockwise:
                r0_retained, r1, counts = _saved_grips(checkpoint_path,original)
                item['native_latch_counts'] = report[f'{phase}_native_latch_counts'] = counts
                report[f'{phase}_r0_original_attachment_retained'] = r0_retained
                if outcome := feedback():
                    return outcome
                if not r0_retained:
                    return finish('native_grip_changed','저장 상태에서 R0의 기존 옷감 파지가 바뀌었습니다.')
                if stage == COUNTERCLOCKWISE_CLOSE:
                    if r1 is None or atlas_skills.closed_grips(obs)!=GRASPED:
                        return finish('grasp_unconfirmed','R1 집게를 제자리에서 닫은 후 옷감 파지를 확인할 수 없었습니다.')
                    current = _fixed_targets(obs)
                    if not (np.allclose(current[0],fixed_r0,rtol=0.,atol=1.e-5)
                            and np.allclose(current[1,:5],fixed_targets[1,:5],rtol=0.,atol=1.e-5)):
                        return finish('native_fixed_target_changed','파지 중 유지해야 하는 팔 또는 손목 목표가 바뀌었습니다.')
                    original_r1 = r1
                    fixed_arm = current[1,1:].copy()
                    report.update({f'{phase}_capture_verified':True,f'{phase}_capture_step':step})
                    if grasp_then_raise:
                        stage = GRASP_RAISE
                        lift_target = None
                    elif grasp_then_lower:
                        stage = GRASP_LOWER_FORWARD if grasp_lower_forward else GRASP_LOWER
                        lift_target = None
                    else:
                        stage = COUNTERCLOCKWISE_YAW
                elif r1 is None or not np.array_equal(r1,original_r1):
                    return finish('native_grip_changed','저장 상태에서 R1의 기존 옷감 파지가 바뀌었습니다.')
            elif held_motion:
                try:
                    verify_r1_holding_attachments(checkpoint_path, slot_path, counts)
                except ValueError as exc:
                    return finish('native_grip_changed', str(exc))
                item['native_latch_counts'] = counts
            elif not direct_forward:
                current,counts,retained = native_attachments(checkpoint_path)
                item['native_latch_counts'] = report[f'{phase}_native_latch_counts'] = counts
                item[f'{phase}_r0_retained_r1_released'] = report[f'{phase}_r0_retained_r1_released'] = bool(
                    retained and np.array_equal(current,original))
                if not operator_only and not report[f'{phase}_r0_retained_r1_released']:
                    return finish('native_grip_changed','정착 저장점에서 기존 R0 파지와 R1의 분리를 확인하지 못했습니다.')
        publish()
        if stage in (LOWER, FORWARD_LOWER) and not lower_only:
            lift_target = float(_fixed_targets(obs)[1,0])
            report[f'{phase}_lower_settled_step'] = step
            report[f'{phase}_lower_measured_mm'] = tracking['lower_mm']
            stage = FORWARD if forward else YAW
