"""Run the scoped R1 motions with both original cloth holds preserved."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

from participant.collection import atlas_skills
from participant.collection.boundary import CONTRACT
from participant.collection.wrist_depth import render_depth
from participant.ops import atlas_branch, atlas_gate_practice as gates, atlas_plan_hold, atlas_restore_practice as practice
from participant.ops import atlas_r1_face_wearer as face_wearer
from participant.ops import atlas_r1_forward_then_clockwise_yaw as advance
from participant.ops import atlas_r1_front_orbit as orbit
from participant.ops import atlas_r1_gripper_axis_backaway as backaway
from participant.ops import atlas_r1_held_extension as extension
from participant.ops import atlas_r1_held_lift as lift
from participant.ops import atlas_r1_left_arm_view as view
from participant.ops.atlas_r1_hem_regrasp import _enum, _world_pad


PHASE = 'r1_clockwise_yaw_while_holding'
CADENCE = 40
STEPS = 2
REPORT_KEYS = {
    PHASE: ('r1_clockwise_yaw_tracking','last_r1_holding_yaw_motion','r1_holding_yaw_native_latch_counts'),
    face_wearer.PHASE: ('r1_face_wearer_tracking','last_r1_face_wearer_motion','r1_face_wearer_native_latch_counts'),
    extension.PHASE: ('r1_held_extension_tracking','last_r1_held_extension_motion','r1_held_extension_native_latch_counts'),
    lift.PHASE: ('r1_held_lift_tracking','last_r1_held_lift_motion','r1_held_lift_native_latch_counts'),
    orbit.PHASE: ('r1_front_orbit_tracking','last_r1_front_orbit_motion','r1_front_orbit_native_latch_counts'),
    backaway.PHASE: ('r1_gripper_axis_backaway_tracking','last_r1_gripper_axis_backaway_motion',
                    'r1_gripper_axis_backaway_native_latch_counts'),
    backaway.GRIPPER_AXIS_FORWARD_PHASE: ('r1_gripper_axis_forward_while_holding_tracking',
                                          'last_r1_gripper_axis_forward_while_holding_motion',
                                          'r1_gripper_axis_forward_while_holding_native_latch_counts'),
    backaway.GRIPPER_VIEW_LEFT_PHASE: ('r1_gripper_view_left_tracking','last_r1_gripper_view_left_motion',
                                       'r1_gripper_view_left_native_latch_counts'),
    backaway.GRIPPER_VIEW_RIGHT_PHASE: ('r1_gripper_view_right_tracking','last_r1_gripper_view_right_motion',
                                        'r1_gripper_view_right_native_latch_counts'),
    backaway.WEARER_RIGHT_PHASE: ('r1_wearer_right_tracking','last_r1_wearer_right_motion',
                                  'r1_wearer_right_native_latch_counts'),
    advance.PHASE: ('r1_forward_then_clockwise_yaw_tracking','last_r1_forward_then_clockwise_yaw_motion',
                    'r1_forward_then_clockwise_yaw_native_latch_counts'),
    advance.GRIPPER_VIEW_LEFT_PHASE: ('r1_gripper_view_left_then_clockwise_yaw_tracking',
                                      'last_r1_gripper_view_left_then_clockwise_yaw_motion',
                                      'r1_gripper_view_left_then_clockwise_yaw_native_latch_counts'),
}


def review(folder, obs, previous, step, *, phase=PHASE):
    cameras = CONTRACT['competition_access']['allowed_cameras']
    fields = dict(support=_enum('both','lost_r0','lost_r1','unclear'),
                  cloth=_enum('slack','following','taut','snagged','unclear'),
                  hazard=_enum('none','obstruction','snag','unclear'),
                  views=dict(type='array',items=_enum(*cameras)),evidence=dict(type='string'))
    straight_line = phase in (backaway.PHASE,backaway.GRIPPER_AXIS_FORWARD_PHASE,backaway.GRIPPER_VIEW_LEFT_PHASE,
                              backaway.GRIPPER_VIEW_RIGHT_PHASE,backaway.WEARER_RIGHT_PHASE)
    if straight_line:
        fields['dressing_progress'] = _enum('neckline_farther_over_head','cloth_following_only','tension_only','unclear')
    schema = dict(type='object',additionalProperties=False,properties=fields,required=list(fields))
    motion = {
        PHASE: 'the R1 chassis turns clockwise slowly',
        face_wearer.PHASE: 'the R1 chassis turns slowly in place to aim the gripper at the wearer',
        extension.PHASE: 'the R1 telescope extends forward slowly with its chassis, lift and wrist fixed',
        lift.PHASE: 'the R1 lift raises the closed gripper slowly, with its chassis, telescope and wrist fixed',
        orbit.PHASE: 'the R1 chassis translates clockwise around the wearer toward the wearer’s front, preserving its heading',
        backaway.PHASE: 'the R1 chassis translates on a straight line opposite the horizontal direction its gripper points',
        backaway.GRIPPER_AXIS_FORWARD_PHASE: ('the R1 chassis translates on a straight line in the horizontal direction '
                                             'its closed gripper pointed at the starting frame, with its heading fixed'),
        backaway.GRIPPER_VIEW_LEFT_PHASE: ('the R1 chassis translates on a straight line toward the left side '
                                          'of an observer facing the gripper head-on, with its heading fixed'),
        backaway.GRIPPER_VIEW_RIGHT_PHASE: ('the R1 chassis translates on a straight line toward the right side '
                                           'of an observer facing the gripper head-on, with its heading fixed'),
        backaway.WEARER_RIGHT_PHASE: ('the R1 chassis translates toward the wearer’s anatomical right, '
                                     'along a straight line perpendicular to the wearer’s front-back axis, '
                                     'with its heading fixed'),
        advance.PHASE: 'the R1 chassis turns slowly clockwise in place after two short chassis-forward pulses',
        advance.GRIPPER_VIEW_LEFT_PHASE: ('the R1 chassis turns slowly clockwise in place after two short sideways pulses '
                                         'toward the left of an observer directly facing the gripper'),
    }[phase]
    unchanged = 'both jaws unchanged' if phase in (extension.PHASE,lift.PHASE) else 'its arm, wrist and both jaws unchanged'
    prompt = ('R0 and R1 retain their original cloth holds. R0 is parked; only '+motion+
              ', with '+unchanged+'. Compare the current public RGB-D with the '
              'earlier settled comparison. Use each wrist to check the corresponding fold and use overview '
              'and head views to assess whether cloth is genuinely snagged, dragged against the wearer, chair '
              'or robot, or previously held cloth is visibly slipping away. Ordinary fabric following the '
              'closed pads is expected. Do not infer loss from an obscured flap, projected overlap, missing '
              'depth or an incomplete camera view. Report a concrete obstruction or snag only with visible '
              'evidence, report uncertain visibility as unclear, and give concise Korean evidence.')
    if straight_line:
        footprint = {backaway.PHASE:'rear',backaway.GRIPPER_AXIS_FORWARD_PHASE:'forward'}.get(phase,'sideways')
        prompt += (f' Examine the ground and {footprint} chassis footprint along the next 60mm of travel for floor boxes, and watch cloth '
                   'between the grasps for a real snag. Base translation moves the whole gripper with the arm length unchanged. '
                   'Compare the neckline against the same head landmarks in the earlier and current views. Distinguish actual '
                   'neckline progress farther over the head from cloth that only follows a pad or becomes tense. '
                   'Use unclear when the neckline or the landmarks are occluded.')
    with TemporaryDirectory(dir=folder) as temp:
        current = Path(temp)/'current'
        _,images = gates.prepare_observation(obs,current)
        prompt += ' Current RGB order: '+', '.join(path.stem for path in images)+'.'
        depth = np.asarray(obs['depth'],dtype=np.float32)
        valid = np.asarray(obs['depth_valid'],dtype=bool)
        for name in ('robot_0_wrist','robot_1_wrist','robot_1_head'):
            index = cameras.index(name)
            file = current/f'{name}_depth.png'
            Image.fromarray(render_depth(depth[index,:,:,0],valid[index,:,:,0])).save(file)
            images.append(file)
            prompt += f' Attachment {len(images)} is current {name} optical depth.'
        images.append(folder/'frames'/f'{previous:06d}.jpg')
        prompt += ' Depth is 0.03m white to 1.20m black; magenta invalid, orange beyond 1.20m. Last is the earlier frame.'
        actor_prefix = {PHASE:'holding-yaw-review',orbit.PHASE:'front-orbit-review',
                        face_wearer.PHASE:'face-wearer-review',
                        extension.PHASE:'held-extension-review',
                        lift.PHASE:'held-lift-review',
                        backaway.PHASE:'gripper-axis-backaway-review',advance.PHASE:'forward-then-yaw-review',
                        backaway.GRIPPER_AXIS_FORWARD_PHASE:'gripper-axis-forward-holding-review',
                        backaway.GRIPPER_VIEW_LEFT_PHASE:'gripper-view-left-review',
                        backaway.GRIPPER_VIEW_RIGHT_PHASE:'gripper-view-right-review',
                        backaway.WEARER_RIGHT_PHASE:'wearer-right-review',
                        advance.GRIPPER_VIEW_LEFT_PHASE:'gripper-view-left-then-yaw-review'}[phase]
        actor = practice.make_actor(folder/f'{actor_prefix}-{step:06d}')
        try:
            result = actor.invoke(prompt,images,schema)
        finally:
            actor.close()
    proof = dict(result['decision'])
    seen = set(proof['views'])
    grounded = seen<=set(cameras) and bool(proof['evidence'].strip())
    geometry = bool(seen & {'overview','robot_0_head','robot_1_head'})
    lost = (grounded and geometry and ((proof['support']=='lost_r0' and 'robot_0_wrist' in seen)
                                       or (proof['support']=='lost_r1' and 'robot_1_wrist' in seen)))
    obstruction = (grounded and geometry and 'robot_1_wrist' in seen
                   and proof['hazard'] in ('obstruction','snag'))
    if straight_line and proof['hazard']=='obstruction':
        # A grounded chassis obstruction can be visible in the overview and head without entering the wrist image.
        obstruction = grounded and {'overview','robot_1_head'}<=seen
    return dict(proof,review_kind=phase,review_span=[previous,step],settled_step=step,
                verified_grip_loss=bool(lost),verified_obstruction=bool(obstruction),
                model=result.get('model'),effort=result.get('effort'))


def run(folder, source, sim, obs, report, actions, on_update, dispatch, *, profile=None):
    """Dispatch only the approved R1 pulse, with nonblocking periodic review."""
    geometry = source['source_r0_rear_geometry']
    scales = practice.read(folder/'rollout/run_metadata.json')['public_interface']['action_scales']
    phase = profile.PHASE if profile else PHASE
    if profile is advance:
        gripper_view_left = source.get('source_r1_gripper_view_left_then_clockwise_yaw') is True
        if gripper_view_left:
            phase = advance.GRIPPER_VIEW_LEFT_PHASE
        tracking = advance.start(geometry,obs,gripper_view_left=gripper_view_left)
    elif profile is backaway and source.get('source_r1_gripper_view_left') is True:
        phase = backaway.GRIPPER_VIEW_LEFT_PHASE
        # Same source as 175: two measured lateral pulses gave about +.081 rad of drift.
        bias = .081 if source['source_run']=='atlas-demo0173-a02' else None
        tracking = backaway.start(geometry,obs,gripper_view_left=True,viewer_left_bias=bias)
    elif profile is backaway and source.get('source_r1_gripper_view_right') is True:
        phase = backaway.GRIPPER_VIEW_RIGHT_PHASE
        tracking = backaway.start(geometry,obs,gripper_view_right=True)
    elif profile is backaway and source.get('source_r1_wearer_right') is True:
        phase = backaway.WEARER_RIGHT_PHASE
        tracking = backaway.start(geometry,obs,wearer_right=True)
    elif profile is backaway and source.get('source_r1_gripper_axis_forward_while_holding') is True:
        phase = backaway.GRIPPER_AXIS_FORWARD_PHASE
        tracking = backaway.start(geometry,obs,gripper_axis_forward=True)
    elif profile is face_wearer:
        tracking = face_wearer.start(geometry,obs,
                                     continue_clockwise=source.get('source_r1_face_wearer_continuation') is True,
                                     source=source)
    elif profile is extension:
        tracking = extension.start(geometry,obs,
                                   fit_clearance=source.get('source_r1_held_extension_fit_clearance') is True)
    else:
        tracking = profile.start(geometry,obs) if profile else view.clockwise_yaw_start(obs,hold_current_arm=True)
    held = tracking['held_r1_joints']
    tracking_key,motion_key,latch_key = REPORT_KEYS[phase]
    retained_key = 'r1_front_orbit_original_attachments_retained' if profile is orbit else f'{phase}_original_attachments_retained'
    latch_names = ('r0_grab_idx','r1_grab_idx')
    if profile:
        source_slot = practice.OUT/Path(source['slot_path']).relative_to('/output')
        with np.load(source_slot,allow_pickle=False) as checkpoint:
            source_latches = [checkpoint[name] for name in latch_names]
        if any(len(latch)==0 for latch in source_latches):
            raise ValueError('The approved motion checkpoint must retain both original cloth attachments')
    neutral = np.zeros((2,9),dtype=np.float32)
    previous, next_review = 0,CADENCE
    checked, notes_by_frame = set(),{}
    pending, deferred = {},None
    pool = ThreadPoolExecutor(max_workers=2,thread_name_prefix='r1-hold-yaw-review')
    report.update(working_phase=phase,working_robot=1,r0_rear_geometry=geometry,next_review_step=next_review,
                  autonomous_active_transitions=0,autonomous_neutral_transitions=0)
    report.update({f'source_{phase}':True,tracking_key:tracking})
    if profile is advance:
        report[f'{phase}_stage'] = tracking['stage']

    def publish():
        practice.write(folder/'actions.json',actions)
        gates.write_report(folder,report,on_update)

    def finish(cause,evidence,*,status='uncertain'):
        r0_closed,r1_closed = atlas_skills.closed_grips(obs)
        report.update(closure_reason=f'{phase}_{cause}',closure_evidence=evidence,
                      terminal_r0_gripper_closed=r0_closed,terminal_r1_gripper_closed=r1_closed)
        publish()
        return status

    def schedule():
        nonlocal deferred
        if deferred is not None and len(pending)<2:
            snapshot,begin,step,item=deferred
            deferred=None
            pending[pool.submit(review,folder,snapshot,begin,step,phase=phase)] = item
            item['review_status']='running'

    def collect():
        hazard = None
        for job,item in tuple(pending.items()):
            if not job.done():
                continue
            del pending[job]
            try:
                proof=job.result()
            except Exception as exc:
                item.update(review_status='unavailable',review_error=f'{type(exc).__name__}: {exc}')
                continue
            item.update(review_status='completed',independent_review=proof)
            if proof['settled_step']>=(report.get('last_review') or {}).get('settled_step',-1):
                report['last_review']=proof
            if proof['verified_grip_loss'] or proof['verified_obstruction']:
                hazard=proof
        return hazard

    try:
        while True:
            practice.check_window()
            start=sim.observation_step
            notes=atlas_plan_hold.live_frame_notes(folder,start,checked=checked,valid=notes_by_frame)
            if notes:
                report['operator_plan_feedback']=notes[-1]
                return finish('operator_feedback',notes[-1]['observation'],status='operator_feedback')
            if hazard := collect():
                return finish('grip_lost' if hazard['verified_grip_loss'] else 'obstruction',hazard['evidence'])
            schedule()
            if atlas_skills.closed_grips(obs)!=[True,True]:
                return finish('grip_command_changed','두 집게의 닫힘 상태가 유지되지 않았습니다.')
            if profile is orbit and abs(tracking['remaining_deg'])<=orbit.FRONT_TOLERANCE_DEG:
                return finish('front_reached','두 파지를 유지한 채 R1 베이스가 착용자 정면 방향에 도달했습니다.',status='completed')
            if profile is face_wearer and abs(tracking['aim_error_deg'])<=face_wearer.ALIGNMENT_TOLERANCE_DEG:
                return finish('alignment_reached','두 파지를 유지하며 R1 그리퍼의 수평 방향을 착용자 중심에 맞췄습니다.',status='completed')
            if profile is extension and extension.target_at_limit(obs):
                if extension.reached_limit(obs):
                    return finish('physical_limit','R1 팔이 연장 한계에 도달했습니다.',status='completed')
                return finish('motion_unverified','R1 팔의 목표가 연장 한계에 도달했으나 실측 위치가 따라가지 못했습니다.')
            try:
                if profile is advance:
                    action,plan=profile.candidate(geometry,obs,tracking,STEPS,scales)
                elif profile is face_wearer:
                    action,plan=profile.candidate(geometry,obs,tracking,STEPS,scales['BASE_ANGULAR_RATE'])
                elif profile is extension:
                    action,plan=profile.candidate(geometry,obs,tracking,STEPS,scales['ARM_RATE'])
                elif profile is lift:
                    action,plan=profile.candidate(geometry,obs,tracking,STEPS,scales['LIFT_RATE'])
                elif profile:
                    action,plan=profile.candidate(geometry,obs,tracking,STEPS,scales['BASE_LINEAR_RATE'])
                else:
                    action,plan=view._clockwise_yaw_candidate(geometry,obs,STEPS,scales['BASE_ANGULAR_RATE'],
                                                              held_arm=held,holding_both=True)
            except ValueError as exc:
                return finish('native_clearance_stop',str(exc))
            item=dict(index=len(actions),start_step=start,phase=phase,operator_authorized=True,model=None,effort=None,
                      decision=dict(plan,worker=1,steps=STEPS))
            actions.append(item)
            report.update(activity='executing_action',decision_count=len(actions))
            publish()
            before=obs
            moved,active=dispatch(sim,action,STEPS,report,item,settling=False)
            if not active:
                raise RuntimeError(f'{phase} pulse was not acknowledged')
            obs,active=dispatch(sim,neutral,gates.SETTLE,report,item,settling=True)
            if not active:
                raise RuntimeError(f'{phase} settling was not acknowledged')
            report['autonomous_active_transitions'] += STEPS
            report['autonomous_neutral_transitions'] += gates.SETTLE
            motion = (profile.measure(geometry,before,moved,obs,plan,tracking) if profile else
                      view.measure_clockwise_yaw(geometry,before,moved,obs,plan,tracking,continuous=True))
            anchor=1000*max(float(np.linalg.norm(_world_pad(value,0)-_world_pad(before,0))) for value in (moved,obs))
            motion['r0_pad_world_drift_mm']=round(anchor,3)
            motion['fingertip_spans_mm']=(1000*np.asarray(obs['fingertip_origin_distance'],dtype=float).reshape(2)).round(3).tolist()
            motion['verified_direction']=bool(motion['verified_direction'] and anchor<5.)
            item['measured_motion']=report[motion_key]=motion
            if profile is advance:
                report[f'{phase}_stage'] = tracking['stage']
            step=sim.observation_step
            if step==next_review:
                report['activity']='saving_review_slot'
                publish()
                slot=atlas_branch.capture_review_slot(folder,sim,step,obs,source['source_group'])
                item['review_slot']=slot
                report.setdefault('review_slots',[]).append(slot)
                key=f'review-{step:06d}'
                # Attachment counts are trusted supervisor evidence. Actor inputs remain public images.
                with np.load(folder/'rollout/checkpoints'/key/f'slot_{key}.npz',allow_pickle=False) as checkpoint:
                    attachments=[checkpoint[name] if name in checkpoint.files else np.array([]) for name in latch_names]
                latches=[len(attachment) for attachment in attachments]
                item['native_latch_counts']=report[latch_key]=latches
                begin,previous=previous,step
                next_review += CADENCE
                report['next_review_step']=next_review
                if not all(latches):
                    return finish('native_grip_lost','저장된 네이티브 상태에서 기존 천 파지 연결 중 하나가 사라졌습니다.')
                if profile:
                    retained = [bool(np.array_equal(current,original)) for current,original in zip(attachments,source_latches)]
                    item['original_native_attachments_retained']=report[retained_key]=retained
                    if not all(retained):
                        return finish('native_grip_changed','원래 파지점이 현재 저장 상태에서 유지되지 않았습니다.')
                if deferred is not None:
                    deferred[3]['review_status']='superseded'
                deferred=(obs,begin,step,item)
                item['review_status']='queued'
                schedule()
            if not motion['verified_direction']:
                evidence = {
                    PHASE:'정착 관측에서 회전 방향, 고정 자세 또는 양쪽 닫힌 집게를 확인하지 못했습니다.',
                    face_wearer.PHASE:'그리퍼가 착용자 쪽으로 향하는 회전, 고정 자세 또는 두 파지를 확인하지 못했습니다.',
                    extension.PHASE:'정착 관측에서 R1 팔과 그리퍼의 전진, 고정 자세 또는 두 파지를 확인하지 못했습니다.',
                    lift.PHASE:'정착 관측에서 R1 그리퍼의 상승, 고정 자세 또는 두 파지를 확인하지 못했습니다.',
                    orbit.PHASE:'정착 관측에서 시계 방향 원호 이동, 고정 자세 또는 양쪽 닫힌 집게를 확인하지 못했습니다.',
                    backaway.PHASE:'정착 관측에서 직선 후진, 고정 자세 또는 양쪽 닫힌 집게를 확인하지 못했습니다.',
                    backaway.GRIPPER_AXIS_FORWARD_PHASE:'정착 관측에서 그리퍼가 향한 방향의 베이스 직선 전진, 고정 자세 또는 두 파지를 확인하지 못했습니다.',
                    backaway.GRIPPER_VIEW_LEFT_PHASE:'정착 관측에서 왼쪽 직선 이동, 고정 자세 또는 양쪽 닫힌 집게를 확인하지 못했습니다.',
                    backaway.GRIPPER_VIEW_RIGHT_PHASE:'정착 관측에서 오른쪽 직선 이동, 고정 자세 또는 양쪽 닫힌 집게를 확인하지 못했습니다.',
                    backaway.WEARER_RIGHT_PHASE:'정착 관측에서 착용자의 오른쪽 직선 이동, 고정 자세 또는 양쪽 닫힌 집게를 확인하지 못했습니다.',
                    advance.PHASE:'정착 관측에서 지정된 전진 또는 회전, 고정 자세, 양쪽 닫힌 집게를 확인하지 못했습니다.',
                    advance.GRIPPER_VIEW_LEFT_PHASE:'정착 관측에서 지정된 왼쪽 이동 또는 회전, 고정 자세, 양쪽 닫힌 집게를 확인하지 못했습니다.',
                }[phase]
                return finish('native_motion_stop',evidence)
            publish()
    finally:
        collect()
        if deferred is not None:
            deferred[3]['review_status']='cancelled_after_stop'
        for job,item in pending.items():
            item['review_status']='cancelled_after_stop' if job.cancel() else 'in_progress_at_stop'
        pool.shutdown(wait=False,cancel_futures=True)
        publish()
