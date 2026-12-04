"""Dock onto a visually selected front garment fold, then turn R1's wrist counterclockwise."""

from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

from participant.collection import atlas_skills, named_actions
from participant.collection.atlas import CAMERAS
from participant.collection.boundary import CONTRACT, validate_action
from participant.collection.wrist_depth import render_depth
from participant.ops import atlas_branch, atlas_gate_practice as gates, atlas_plan_hold
from participant.ops import atlas_restore_practice as practice
from participant.ops import atlas_r1_left_arm_view as view
from participant.ops.atlas_r0_retract_held import native_attachments
from participant.ops.atlas_r1_front_orbit import _fixed_targets
from participant.ops.atlas_r1_hem_regrasp import CLOSE_CAPTURE_STEPS, _clock, _enum, _r1_joint_values
from participant.ops.atlas_r1_vertical_yellow import STRAIGHT_TARGET, _gap_depths, _pixel_schema, _wrist_sample


PHASE = 'r1_front_grasp_ccw'
APPROACH, CLOSE, VERIFY, ROTATE = (f'{PHASE}_{stage}' for stage in ('approach','close','verify','rotate'))
ALIGN, BASE_ENTRY = (f'{PHASE}_{stage}' for stage in ('align','base_entry'))
VIEWS = frozenset(('overview','robot_0_wrist','robot_1_head','robot_1_wrist'))
AXES = ('lift','arm_extension','wrist_yaw','wrist_pitch','wrist_roll')
STEPS, CADENCE = 2, 40
ARM_LIMIT_M = .52
ROTATION_GOAL_DEG = 8.
WRIST_SPEED = .055
BASE_ALIGNMENT_DEG = 5.
BASE_ALIGNMENT_TOLERANCE_DEG = .25
BASE_ENTRY_LIMIT_M = .24
BASE_ENTRY_SPEED = .12


def _camera_depth(obs, camera):
    index = CONTRACT['competition_access']['allowed_cameras'].index(camera)
    return np.asarray(obs['rgb'],dtype=int)[index], np.asarray(obs['depth'])[index,:,:,0], np.asarray(obs['depth_valid'],dtype=bool)[index,:,:,0]


def _mark_depth(obs, pixel, color):
    rgb, depth, valid = _camera_depth(obs,'robot_1_wrist')
    u,v = pixel['u'],pixel['v']
    rows,cols = slice(max(0,v-1),min(256,v+2)),slice(max(0,u-1),min(256,u+2))
    red,green,blue = np.moveaxis(rgb[rows,cols],-1,0)
    if color == 'blue':
        matching = (blue>=95)&(blue>red+40)&(blue>green+40)
    else:
        matching = (red>=95)&(green>=85)&(red>blue+45)&(green>blue+38)&(red<=green+90)
    depth = depth[rows,cols]
    usable = matching & valid[rows,cols] & np.isfinite(depth) & (depth>0.)
    return float(np.median(depth[usable])) if usable.any() else None


def observe(folder, actor, obs, color, phase, before_close=None):
    """Use public RGB-D, with the exact pre-close panel when tracing the selected fold."""
    purposes = {
        APPROACH: ('adjust','advance_base','close','hold'),
        ALIGN: ('align','hold'),
        BASE_ENTRY: ('advance_base','close','hold'),
    }.get(phase,('verify','hold'))
    fields = dict(purpose=_enum(*purposes), target=_enum('selected_fold','unconfirmed'),
                  support=_enum('anchor_only','both','lost','unclear'), route=_enum('clear','blocked','unclear'),
                  contact=_enum('separate','between_open_pads','held_same_fold','outside_closed_pads','unconfirmed'),
                  same_fold=dict(type='boolean'), axis=_enum('none',*AXES), sign=dict(type='integer',enum=[-1,0,1]),
                  pad_a=_pixel_schema(),pad_b=_pixel_schema(),target_pixel=_pixel_schema(),
                  views=dict(type='array',items=_enum(*CAMERAS)), evidence=dict(type='string'))
    schema = dict(type='object',properties=fields,required=list(fields),additionalProperties=False)
    criterion = ('the nearest actual blue shirt fold in front of R1, by registered depth' if color=='blue' else
                 'the uppermost visible yellow portion of the actual shirt in the R1 wrist view')
    prompt = (
        f'Use only the attached public cameras. The operator selects {criterion}. Identify the actual connected '
        'garment in R1 wrist and R1 head or overview. Use R0 wrist to confirm its original cloth hold and '
        'distinguish that hold from the target. Keep R0 completely stationary. In the CURRENT 256×256 R1 wrist '
        'image mark the center contact face of each jaw and a real pixel on the selected fold with its stated '
        'color. Hue, registered depth and physical contact must agree. A projected overlap does not establish '
        'that cloth is between the jaws. Use short Korean evidence. If a point cannot be traced, mark (0,0). '
    )
    if phase == ALIGN:
        prompt += (
            'First the operator requests a roughly five degree CLOCKWISE R1 chassis turn in place, '
            'as seen from above, leaving the open R1 wrist and arm joints and all of R0 fixed. '
            'Set align and clear only when the complete brief clockwise sweep of the extended '
            'R1 arm and open fingertips is visibly clear. It is enough to verify the turn route before '
            'selecting the target for capture. For align and hold use axis=none and sign=0. '
        )
    elif phase == BASE_ENTRY:
        prompt += (
            'The requested clockwise alignment is complete. The operator requests R1 base straight forward '
            'along its new horizontal gripper direction, with that heading, the lift, arm, wrist and open '
            'gripper fixed. Select the uppermost actual yellow garment portion, distinct from a lower yellow '
            'trim or stripe. Mark current open pad faces and a point on the selected color. Choose close only '
            'if the fold is already physically at gripping depth between the two open pads. If the selected '
            'fold is still separated ahead, choose advance_base only if the next less-than-one-centimeter '
            'straight base pulse is clear and the gripper can approach the fold along this heading. '
            'There is no arm alignment or second base turn in this phase. Choose hold for a blocked or '
            'unresolved path. All decisions use axis=none and sign=0. '
        )
    elif phase == APPROACH:
        extend = _r1_joint_values(obs)[1]
        prompt += (
            f'R1 arm extension is {extend:.3f} m and reaches about 0.52 m. Use the local blue fold nearest the '
            'pads if that is the selected blue target, even if the panel in the image center is farther away. '
            'Choose close only when the selected color is physically between the open pad faces at their '
            'contact depth. Otherwise choose adjust with one signed local axis and clear route for a few '
            'millimeters or one degree: positive lift goes up, positive arm_extension reaches forward, '
            'positive wrist_yaw turns left from above. Choose advance_base only if the selected target is '
            'ahead along the horizontal gripper axis, beyond telescope reach, and the entire short straight '
            'forward movement of R1 with its current arm is clear. For close, advance_base or hold use '
            'axis=none and sign=0. Choose hold where clearance or the selected cloth is uncertain. '
        )
    else:
        prompt += (
            'The last image is the exact settled composite before closing. Trace the chosen garment fold '
            'from that reference into the current two closed pads. Report held_same_fold with same_fold=true '
            'only if the selected colored cloth is actually visibly captured and its two sides can be traced. '
            'A closed jaw alone or an edge that merely covers the tool is not proof. Verify R0 still holds '
            'the original garment. In route judge the next small wrist yaw of at most 2 degrees '
            'counterclockwise as seen from above, with both bases fixed, for contact/clearance and cloth slack. '
            'A real capture and a clear turn are separate findings. Return verify when the same fold is visibly held. '
            'Use axis=none and sign=0. '
        )
    with TemporaryDirectory(dir=folder) as temporary:
        root = Path(temporary)/'current'
        _,public = gates.prepare_observation(obs,root)
        images = [item for item in public if item.stem in VIEWS]
        prompt += ' Current RGB attachment order: '+', '.join(item.stem for item in images)+'.'
        for camera in ('robot_1_wrist','robot_1_head'):
            _,depth,valid = _camera_depth(obs,camera)
            image = root/f'{camera}_depth.png'
            Image.fromarray(render_depth(depth,valid)).save(image)
            images.append(image)
            prompt += f' Attachment {len(images)} is {camera} depth.'
        prompt += ' White is near, black is far, magenta is invalid and orange marks valid distances over 1.2m.'
        if before_close is not None:
            images.append(before_close)
        result = actor.invoke(prompt,images,schema)
    proof = dict(result['decision'])
    views = set(proof['views'])
    grounded = ({'robot_1_wrist','robot_0_wrist'}<=views<=set(CAMERAS)
                and bool(views & {'robot_1_head','overview'}) and bool(proof['evidence'].strip()))
    proof.update(simulation_time_s=_clock(obs),grounded=grounded,
                 color_depth_m=_mark_depth(obs,proof['target_pixel'],color),model=result.get('model'),effort=result.get('effort'))
    return proof


def _approach(geometry, obs, proof, scales):
    if (not proof['grounded'] or proof['target']!='selected_fold' or proof['support']!='anchor_only'
            or proof['route']!='clear' or proof['color_depth_m'] is None
            or abs(_clock(obs)-proof['simulation_time_s'])>1.e-6
            or atlas_skills.closed_grips(obs)!=[True,False]):
        raise ValueError('R1 접근에 필요한 현재 색상·거리·경로를 확인하지 못했습니다.')
    action = np.zeros((2,9),dtype=np.float32)
    gap = _gap_depths(obs,proof,target_kind=STRAIGHT_TARGET)
    if proof['purpose']=='close' and proof['contact']=='between_open_pads' and gap:
        near,far,_,portion = gap
        if abs(proof['color_depth_m']-(near+portion*(far-near)))>.023:
            raise ValueError('표시된 옷감과 열린 패드의 실제 깊이가 다릅니다.')
        action[1,8] = 1.
        return CLOSE,validate_action(action,STEPS),dict(purpose='close',expected_grips=[True,True])
    if proof['purpose']=='advance_base' and proof['contact']=='separate' and gap:
        near,far,_,portion = gap
        gap_m = proof['color_depth_m']-(near+portion*(far-near))
        reach = max(0.,ARM_LIMIT_M-_r1_joint_values(obs)[1])
        if gap_m<=reach+.025:
            raise ValueError('남은 팔 연장 범위 안에서 먼저 옷감에 접근합니다.')
        axis = np.asarray(view.gripper_forward_start(obs)['axis_world_xy'])
        base = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[1]
        local_axes = np.column_stack([view._rotate(base[3:],direction)[:2] for direction in np.eye(3)[:2]])
        direction = np.linalg.solve(local_axes,axis)
        action[1,:2] = .08*direction/np.linalg.norm(direction)
        move = (local_axes@action[1,:2])*scales['BASE_LINEAR_RATE']*.05*STEPS
        if not view._clear(view._clearance(geometry,obs,movement_xy=1.4*move)):
            raise ValueError('열린 집게와 착용자를 고려한 전진 여유가 부족합니다.')
        return APPROACH,validate_action(action,STEPS),dict(purpose='advance_base',expected_grips=[True,False],
                                                        nominal_forward_mm=round(1000*float(move@axis),3))
    if proof['purpose']=='adjust' and proof['contact']=='separate' and proof['axis'] in AXES and proof['sign'] in (-1,1):
        axis,sign = proof['axis'],proof['sign']
        if (axis=='arm_extension' and sign>0
                and _r1_joint_values(obs)[1]>=ARM_LIMIT_M-.004):
            raise ValueError('R1 팔 연장 한계에 도달했습니다.')
        action[1,named_actions.CHANNELS.index(axis)] = .035*sign
        return APPROACH,validate_action(action,STEPS),dict(purpose='adjust',expected_grips=[True,False],axis=axis,sign=sign)
    raise ValueError('옷감이 열린 두 패드 사이에 있거나 한 번의 접근이 명확히 필요하다는 근거가 부족합니다.')


def _base_pose(obs):
    return np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[1]


def _base_heading(obs):
    axis = view._rotate(_base_pose(obs)[3:],np.array([1.,0.,0.]))[:2]
    return axis/np.linalg.norm(axis)


def _signed_degrees(first, last):
    cross = first[0]*last[1]-first[1]*last[0]
    return float(np.degrees(np.arctan2(cross,float(first@last))))


def _base_action(geometry, obs, proof, scales, phase, entry):
    if (not proof['grounded'] or proof['support']!='anchor_only' or proof['route']!='clear'
            or atlas_skills.closed_grips(obs)!=[True,False]):
        raise ValueError('열린 R1과 R0의 기존 파지 또는 베이스 이동 경로를 확인하지 못했습니다.')
    action = np.zeros((2,9),dtype=np.float32)
    if phase == ALIGN:
        age = _clock(obs)-proof['simulation_time_s']
        rate = scales['BASE_ANGULAR_RATE']
        if proof['purpose']!='align' or not 0.<=age<=1.61 or not 0.<rate<=5.:
            raise ValueError('현재 상태에서 R1의 짧은 시계 방향 회전 경로를 확인하지 못했습니다.')
        remaining = BASE_ALIGNMENT_DEG+_signed_degrees(entry['initial_heading'],_base_heading(obs))
        angle = min(np.deg2rad(remaining),.07*rate*.05*STEPS)
        if angle<=0. or not view._clear(view._clearance(geometry,obs,yaw=-1.4*angle)):
            raise ValueError('열린 R1 집게와 착용자를 고려한 회전 여유가 부족합니다.')
        action[1,2] = -angle/(rate*.05*STEPS)
        plan = dict(purpose='clockwise_base_alignment',nominal_clockwise_deg=round(float(np.degrees(angle)),3))
    else:
        if proof['purpose']=='close':
            return _approach(geometry,obs,proof,scales)
        if (proof['purpose']!='advance_base' or proof['contact']!='separate' or proof['target']!='selected_fold'
                or proof['color_depth_m'] is None or abs(_clock(obs)-proof['simulation_time_s'])>1.e-6):
            raise ValueError('선택한 옷감이 열린 그리퍼 앞에 있고 직선 전진 경로가 남았다는 근거가 부족합니다.')
        if abs(_signed_degrees(entry['aligned_heading'],_base_heading(obs)))>2.:
            raise ValueError('정렬한 R1 베이스 방향을 유지하지 못했습니다.')
        rgb,depth,valid = _camera_depth(obs,'robot_1_wrist')
        pads = [_wrist_sample(rgb,depth,valid,proof[key]) for key in ('pad_a','pad_b')]
        if None in pads or abs(pads[0]-pads[1])>.085:
            raise ValueError('현재 R1 패드 두 곳의 깊이를 확인하지 못했습니다.')
        rate = scales['BASE_LINEAR_RATE']
        direction = entry['forward']
        distance = float((_base_pose(obs)[:2]-entry['aligned_origin'])@direction)
        gap = proof['color_depth_m']-max(pads)
        travel = min(BASE_ENTRY_SPEED*rate*.05*STEPS, BASE_ENTRY_LIMIT_M-distance, (gap-.012)/3)
        if travel<.0005 or not 0.<rate<=1.:
            raise ValueError('옷감에 접촉하지 않고 더 전진할 깊이 여유 또는 이동 범위가 남지 않았습니다.')
        axes = np.column_stack([view._rotate(_base_pose(obs)[3:],axis)[:2] for axis in np.eye(3)[:2]])
        local = np.linalg.solve(axes,direction*travel/(rate*.05*STEPS))
        action[1,:2] = local
        margins = view._clearance(geometry,obs,movement_xy=1.4*direction*travel)
        # Close docking uses the existing fingertip clearance for the grasp center as well.
        floors = dict(view.CLEARANCE_FLOORS,grasp_wearer_m=view.CLEARANCE_FLOORS['fingertip_wearer_m'])
        if not all(margins[key]>=floor for key,floor in floors.items()):
            raise ValueError('착용자, 의자 또는 R0와의 직선 접근 여유가 부족합니다.')
        plan = dict(purpose='straight_base_entry',nominal_forward_mm=round(1000*travel,3),
                    direction_world_xy=direction.tolist(),marked_color_gap_mm=round(1000*gap,3))
    return phase,validate_action(action,STEPS),dict(plan,expected_grips=[True,False])


def _retained_capture(proof, obs):
    return (proof['grounded'] and proof['target']=='selected_fold' and proof['support']=='both'
            and proof['purpose']=='verify' and proof['contact']=='held_same_fold' and proof['same_fold'] is True
            and proof['color_depth_m'] is not None and atlas_skills.closed_grips(obs)==[True,True])


def _heading(obs):
    return np.asarray(view.gripper_forward_start(obs)['axis_world_xy'])


def _ccw_degrees(before, after):
    return _signed_degrees(_heading(before),_heading(after))


def _slot_hold(folder, step, original):
    slot = folder/'rollout'/'checkpoints'/f'review-{step:06d}'/f'slot_review-{step:06d}.npz'
    with np.load(slot,allow_pickle=False) as data:
        r0,r1 = (data.get(key,np.empty(0,dtype=np.int64)) for key in ('r0_grab_idx','r1_grab_idx'))
        kept = np.array_equal(r0,original) and data['r0_grab_ci'].item()==0 and data['r0_ctl'][-1].item()==1.
        new = bool(len(r1) and data['r1_grab_ci'].item()==0 and data['r1_ctl'][-1].item()==1.)
    return bool(kept),new,[len(r0),len(r1)]


def run(folder, source, actor, sim, obs, report, actions, on_update, dispatch):
    color = source['source_r1_front_grasp_color']
    if color not in ('blue','yellow') or actor is None:
        raise ValueError('Front grasp requires a selected garment color and a public-camera actor')
    slot = practice.OUT/Path(source['slot_path']).relative_to('/output')
    original,counts,retained = native_attachments(slot)
    if not retained or atlas_skills.closed_grips(obs)!=[True,False]:
        raise ValueError('Front grasp requires original R0 attachment and an open, detached R1')
    geometry = source['source_r0_rear_geometry']
    scales = practice.read(folder/'rollout'/'run_metadata.json')['public_interface']['action_scales']
    fixed_r0 = _fixed_targets(obs)[0].copy()
    base_entry = source.get('source_r1_front_grasp_base_entry') is True
    fixed_r1_arm = _fixed_targets(obs)[1,:5].copy()
    neutral = np.zeros((2,9),dtype=np.float32)
    phase, before_close, verify_at = (ALIGN if base_entry else APPROACH),None,None
    native_new_r1 = False
    entry = dict(initial_heading=_base_heading(obs)) if base_entry else {}
    align_proof = None
    checked, notes_by_frame = set(), {}
    report.update(r0_rear_geometry=geometry, working_robot=1, working_phase=phase,
                  next_review_step=CADENCE, autonomous_active_transitions=0, autonomous_neutral_transitions=0)
    report.update({f'source_{PHASE}':True, f'source_{PHASE}_color':color, f'{PHASE}_ccw_deg':0.,
                   f'{PHASE}_capture_verified':False, f'{PHASE}_native_latch_counts':counts})
    if base_entry:
        report.update({'source_r1_front_grasp_base_entry':True, f'{PHASE}_clockwise_base_deg':0.,
                       f'{PHASE}_base_forward_mm':0.})

    def publish():
        practice.write(folder/'actions.json',actions)
        gates.write_report(folder,report,on_update)

    def finish(reason, evidence, status='uncertain'):
        report.update(closure_reason=f'{PHASE}_{reason}',closure_evidence=evidence)
        publish()
        return status

    def vision(stage):
        report.update(activity='independent_review',working_phase=stage)
        publish()
        proof = observe(folder,actor,obs,color,stage,before_close if stage in (VERIFY,ROTATE) else None)
        report[f'{PHASE}_visual_review'] = proof
        publish()
        return proof

    def feedback():
        notes = atlas_plan_hold.live_frame_notes(folder,sim.observation_step,checked=checked,valid=notes_by_frame)
        if notes:
            report['operator_plan_feedback'] = notes[-1]
            return finish('operator_feedback',notes[-1]['observation'],'operator_feedback')
        return None

    def execute(stage, action, plan, proof, *, settling_only=False):
        nonlocal obs,native_new_r1
        step = sim.observation_step
        count = min(STEPS,report['next_review_step']-step-gates.SETTLE)
        if settling_only:
            count = min(4,verify_at-step,report['next_review_step']-step)
        item = dict(index=len(actions),start_step=step,phase=stage,operator_authorized=True,
                    model=proof.get('model'),effort=proof.get('effort'),decision=dict(plan,worker=1,steps=count))
        if proof:
            item['visual_proof'] = proof
        actions.append(item)
        report.update(activity='executing_action',working_phase=stage,decision_count=len(actions))
        publish()
        before = obs
        obs,active = dispatch(sim,action,count,report,item,settling=False)
        if not active:
            return '시뮬레이터가 동작 전이를 끝까지 승인하지 않았습니다.'
        if settling_only:
            item.update(neutral_steps=count,settled_step=sim.observation_step)
        else:
            obs,active = dispatch(sim,neutral,gates.SETTLE,report,item,settling=True)
            if not active:
                return '시뮬레이터가 정착 전이를 끝까지 승인하지 않았습니다.'
            report['autonomous_active_transitions'] += count
        report['autonomous_neutral_transitions'] += count if settling_only else gates.SETTLE
        if atlas_skills.closed_grips(obs)!=plan['expected_grips']:
            return '동작 후 원래 R0 파지 또는 R1 집게의 지시 상태와 일치하지 않습니다.'
        if stage == ALIGN:
            turning = -_signed_degrees(_base_heading(before),_base_heading(obs))
            total = -_signed_degrees(entry['initial_heading'],_base_heading(obs))
            report[f'{PHASE}_clockwise_base_deg'] = round(total,4)
            item['measured_motion'] = dict(clockwise_base_deg=round(turning,4),total_clockwise_base_deg=round(total,4))
            if turning<=.025:
                return 'R1 베이스의 시계 방향 회전을 정착 관측에서 확인하지 못했습니다.'
        elif stage == BASE_ENTRY:
            travel = float((_base_pose(obs)[:2]-_base_pose(before)[:2])@entry['forward'])
            total = float((_base_pose(obs)[:2]-entry['aligned_origin'])@entry['forward'])
            report[f'{PHASE}_base_forward_mm'] = round(1000*total,3)
            item['measured_motion'] = dict(forward_mm=round(1000*travel,3),total_forward_mm=round(1000*total,3))
            if travel<=.0001:
                return 'R1 베이스의 직선 전진을 정착 관측에서 확인하지 못했습니다.'
        elif stage == ROTATE:
            turning = _ccw_degrees(before,obs)
            report[f'{PHASE}_ccw_deg'] = round(report[f'{PHASE}_ccw_deg']+turning,4)
            item['measured_motion'] = dict(ccw_deg=round(turning,4),total_ccw_deg=report[f'{PHASE}_ccw_deg'])
            if turning<=.025:
                return '정착 관측으로 R1 손목의 반시계 회전을 확인하지 못했습니다.'
        step = sim.observation_step
        if step==report['next_review_step']:
            report['activity']='saving_review_slot'
            publish()
            checkpoint = atlas_branch.capture_review_slot(folder,sim,step,obs,source['source_group'])
            item['review_slot'] = checkpoint
            report.setdefault('review_slots',[]).append(checkpoint)
            report['next_review_step'] += CADENCE
            r0,native_new_r1,counts = _slot_hold(folder,step,original)
            item['native_latch_counts'] = report[f'{PHASE}_native_latch_counts'] = counts
            if not r0 or (report[f'{PHASE}_capture_verified'] and not native_new_r1):
                return '저장된 물리 상태에서 기존 천 파지를 유지하지 못했습니다.'
        publish()
        return None

    while True:
        practice.check_window()
        if outcome := feedback():
            return outcome
        if not np.allclose(_fixed_targets(obs)[0],fixed_r0,rtol=0.,atol=1.e-5):
            return finish('native_grip_changed','R0의 기존 팔 또는 그리퍼 목표가 바뀌었습니다.')
        if phase in (ALIGN,BASE_ENTRY) and not np.allclose(_fixed_targets(obs)[1,:5],fixed_r1_arm,rtol=0.,atol=1.e-5):
            return finish('native_stop','R1 베이스 접근 동안 팔 또는 손목 목표를 유지하지 못했습니다.')
        if phase == VERIFY and sim.observation_step<verify_at:
            error = execute(VERIFY,neutral,dict(purpose='verify_settle',expected_grips=[True,True]),{},settling_only=True)
            if error:
                return finish('native_stop',error)
            continue
        if phase == ALIGN and report[f'{PHASE}_clockwise_base_deg']>=BASE_ALIGNMENT_DEG-BASE_ALIGNMENT_TOLERANCE_DEG:
            entry.update(aligned_heading=_base_heading(obs),aligned_origin=_base_pose(obs)[:2].copy(),forward=_heading(obs))
            phase = BASE_ENTRY
        if phase == ALIGN and align_proof is not None and _clock(obs)-align_proof['simulation_time_s']<=1.61:
            proof = align_proof
        else:
            proof = vision(phase)
        if outcome := feedback():
            return outcome
        if phase in (APPROACH,ALIGN,BASE_ENTRY):
            def next_action():
                if phase == APPROACH:
                    return _approach(geometry,obs,proof,scales)
                return _base_action(geometry,obs,proof,scales,phase,entry)

            try:
                stage,action,plan = next_action()
            except ValueError:
                proof = vision(phase)
                if outcome := feedback():
                    return outcome
                try:
                    stage,action,plan = next_action()
                except ValueError as exc:
                    return finish('target_unconfirmed',f"{proof['evidence']} {exc}")
            if phase == ALIGN:
                align_proof = proof
            if stage == CLOSE:
                step = sim.observation_step
                before_close = folder/'frames'/f'{step:06d}.jpg'
                verify_at = CADENCE*((step+CLOSE_CAPTURE_STEPS+CADENCE-1)//CADENCE)
                report[f'{PHASE}_close_step'] = step
            error = execute(stage,action,plan,proof)
            if error:
                return finish('native_stop',error)
            if stage == CLOSE:
                phase = VERIFY
            continue
        if not _retained_capture(proof,obs):
            proof = vision(phase)
            if outcome := feedback():
                return outcome
        observed_capture = _retained_capture(proof,obs) and native_new_r1
        if not observed_capture:
            return finish('capture_unverified',proof['evidence'])
        if phase == VERIFY:
            report[f'{PHASE}_capture_verified'] = True
            report[f'{PHASE}_capture_step'] = sim.observation_step
            phase = ROTATE
        if proof['route']!='clear':
            return finish('rotation_clearance_unconfirmed',proof['evidence'])
        if report[f'{PHASE}_ccw_deg']>=ROTATION_GOAL_DEG:
            return finish('turned',proof['evidence'],'goal_reached')
        action = neutral.copy()
        action[1,5] = WRIST_SPEED
        plan = dict(purpose='counterclockwise_wrist_yaw',axis='wrist_yaw',sign=1,expected_grips=[True,True])
        error = execute(ROTATE,validate_action(action,STEPS),plan,proof)
        if error:
            return finish('native_stop',error)
