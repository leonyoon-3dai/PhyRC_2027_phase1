"""Grasp the camera-selected shirt surface with R1's above/below jaws."""

from pathlib import Path
from tempfile import TemporaryDirectory
import time

import numpy as np
from PIL import Image

from participant.collection import atlas_skills, named_actions
from participant.collection.boundary import CONTRACT, validate_action
from participant.collection.wrist_depth import render_depth
from participant.ops import atlas_gate_practice as gates
from participant.ops.atlas_r1_hem_regrasp import _clock, _enum, _r1_joint_values, _rotate, _world_pad


ROLL = 'r1_vertical_yellow_roll'
EXTEND = 'r1_vertical_yellow_extend'
CLOSE = 'r1_vertical_yellow_close'
VERIFY = 'r1_vertical_yellow_verify'
TARGET = 'viewer_left_yellow_v_branch'
STRAIGHT_TARGET = 'front_connected_shirt'
VIEWS = frozenset(('overview','robot_0_wrist','robot_1_head','robot_1_wrist'))
VERTICAL_COS = np.cos(np.deg2rad(13.))
AXES = ('arm_extension','lift','wrist_yaw','wrist_pitch')
VELOCITY = dict(arm_extension=.070,lift=.055,wrist_yaw=.080,wrist_pitch=.065,wrist_roll=.10)
DOCKING_VELOCITY = dict(arm_extension=.033,lift=.022,wrist_yaw=.028,wrist_pitch=.028)


def _jaw_geometry(obs):
    base = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[1]
    grasp = np.asarray(obs['grasp_pose_base'],dtype=float).reshape(2,7)[1]
    tips = np.asarray(obs['fingertip_position_base'],dtype=float).reshape(2,2,3)[1]
    if not np.isfinite(np.r_[base,grasp,tips.ravel()]).all():
        raise ValueError('R1 public jaw and chassis poses must be finite')
    axis = _rotate(base[3:],_rotate(grasp[3:],np.array([1.,0.,0.])))
    span = _rotate(base[3:],tips[0]-tips[1])
    return axis,span


def vertical(obs):
    """Judge above/below in world Z, independent of the rotating wrist camera."""
    _,span = _jaw_geometry(obs)
    width = np.linalg.norm(span)
    return bool(width>.06 and abs(span[2])/width >= VERTICAL_COS)


def _roll_direction(obs):
    axis,span = _jaw_geometry(obs)
    up = np.array([0.,0.,1.])
    span -= (span@axis)*axis
    up -= (up@axis)*axis
    if min(np.linalg.norm(up),np.linalg.norm(span)) < .05:
        raise ValueError('Open R1 jaw axis cannot be oriented vertically at this wrist pitch')
    angle = np.arctan2(np.cross(span,up)@axis,span@up)
    # Either jaw can be the upper pad. Choose the smaller rotation.
    if angle>np.pi/2:
        angle -= np.pi
    elif angle< -np.pi/2:
        angle += np.pi
    return float(angle)


def _pitch_preserves_vertical(obs,velocity,steps):
    axis,span = _jaw_geometry(obs)
    side = np.cross(np.array([0.,0.,1.]),axis)
    side /= np.linalg.norm(side)
    angle = velocity*5.5*.05*steps
    predicted = (span*np.cos(angle)+np.cross(side,span)*np.sin(angle)
                 +side*(side@span)*(1.-np.cos(angle)))
    return abs(predicted[2])/np.linalg.norm(predicted)>=VERTICAL_COS


def _pixel_schema():
    values = dict(type='integer',minimum=0,maximum=255)
    return dict(type='object',properties={'u':values,'v':values},required=['u','v'],additionalProperties=False)


def _wrist_sample(rgb,depth,valid,pixel,*,target=None):
    u,v = pixel['u'],pixel['v']
    rows,cols = slice(max(0,v-1),min(256,v+2)),slice(max(0,u-1),min(256,u+2))
    depth = depth[rows,cols]
    valid = valid[rows,cols] & (depth>0)
    r,g,b = np.moveaxis(rgb[rows,cols],-1,0)
    yellow = (r>=95)&(g>=85)&(r>b+45)&(g>b+38)&(r<=g+90)
    if target==TARGET:
        valid &= yellow
    elif target==STRAIGHT_TARGET:
        blue = (b>=95)&(b>r+40)&(b>g+40)
        valid &= yellow|blue
    return float(np.median(depth[valid])) if valid.any() else None


def _gap_depths(obs,proof,*,target_kind=TARGET):
    pixels = [proof[key] for key in ('pad_a','pad_b','target_pixel')]
    a,b,target = (np.array([point['u'],point['v']],dtype=float) for point in pixels)
    axis = b-a
    size = np.linalg.norm(axis)
    if size<10.:
        return None
    fraction = float((target-a)@axis/(size*size))
    off_axis = float(np.linalg.norm(target-a-fraction*axis))
    if not .08<=fraction<=.92 or off_axis>max(7.,.18*size):
        return None
    index = CONTRACT['competition_access']['allowed_cameras'].index('robot_1_wrist')
    rgb = np.asarray(obs['rgb'],dtype=int)[index]
    depth = np.asarray(obs['depth'],dtype=np.float32)[index,:,:,0]
    valid = np.asarray(obs['depth_valid'],dtype=bool)[index,:,:,0]
    za,zb,zt = (_wrist_sample(rgb,depth,valid,point,target=target_kind if i==2 else None)
                for i,point in enumerate(pixels))
    if None in (za,zb,zt) or abs(za-zb)>.085:
        return None
    return za,zb,zt,fraction


def observe(folder,actor,obs,*,phase,previous_panel=None,straight=False,grasp_at_pose=False,operator_local_step=False):
    """Ground a single local motion or settled capture in the same public RGB-D views."""
    if phase not in (ROLL,EXTEND,CLOSE,VERIFY) or phase==VERIFY and previous_panel is None:
        raise ValueError('Vertical R1 capture review requires the actual before-close reference')
    if straight and phase==ROLL:
        raise ValueError('Straight R1 capture preserves its restored wrist orientation')
    if grasp_at_pose and (straight or phase not in (CLOSE,VERIFY)):
        raise ValueError('At-pose R1 capture allows closure and settled verification only')
    if operator_local_step and (not straight or phase!=EXTEND):
        raise ValueError('A local operator extension review requires the straight approach phase')
    review_views = VIEWS|{'robot_0_head'} if operator_local_step else VIEWS
    target = STRAIGHT_TARGET if straight or grasp_at_pose else TARGET
    target_description = 'connected shirt patch' if target==STRAIGHT_TARGET else 'selected yellow V branch'
    options = {ROLL:('roll','hold'),EXTEND:('extend','correct','close','hold'),
               CLOSE:('close','hold'),VERIFY:('verify','hold')}
    if straight:
        options[EXTEND] = ('extend','close','hold')
    axes = () if grasp_at_pose else ('arm_extension',) if straight else AXES
    fields = dict(purpose=_enum(*options[phase]),support=_enum('anchor_only','both','lost','unclear'),
                  route=_enum('clear','blocked','unsafe','unclear'),target=_enum(target,'unconfirmed'),
                  contact=_enum('separate','between_open_pads','held_same_branch','outside_closed_pads','unconfirmed'),
                  same_fold=dict(type='boolean'),axis=_enum('none',*axes),
                  sign=dict(type='integer',enum=[0] if grasp_at_pose else [-1,0,1]),
                  target_pixel=_pixel_schema(),pad_a=_pixel_schema(),pad_b=_pixel_schema(),
                  views=dict(type='array',items=_enum(*sorted(review_views))),evidence=dict(type='string'))
    if phase==EXTEND:
        fields.update(near_docking=dict(type='boolean'),batch_clear=dict(type='boolean'))
    schema = dict(type='object',properties=fields,required=list(fields),additionalProperties=False)
    if grasp_at_pose:
        target_prompt = ('Identify only an actual blue or yellow piece of the connected shirt already physically '
                         'in the current open R1 pad gap. It can be any visible connected shirt patch at the '
                         'gripping faces. Distinguish a folded patch already in the gap from cloth in front '
                         'of, behind or to one side of the pads, and from the original R0 grip. ')
    else:
        target_prompt = ('Follow the actual blue or yellow piece of the same front-facing shirt in the straight '
                     'path of the open R1 pad gap. Trace visible shirt continuity and distinguish the intended '
                     'patch from the more distant panel, wearer, furniture and R0’s grasp. ' if straight else
                     'The target is the viewer-left branch of the visible frontal yellow V beside the dark '
                     'opening, as seen from R1, distinguished by tracing its visible continuation. Do not '
                     'substitute the yellow logo, a disconnected bright patch, or R0’s yellow grip. Do not '
                     'infer garment anatomy when the connection is hidden. ')
    prompt = ('Use only the current registered public images. R0 stays fixed and holds its original yellow fold. '
              'R1 chassis remains fixed. '+target_prompt+'Use R0 wrist for R0 support and use '
              'overview, R1 head and R1 wrist to corroborate geometry. The wrist camera rotates with the jaws: '
              'above/below means world vertical and can appear side-by-side in the wrist image. '
              'Use the RGB-D alignment to distinguish physically separate surfaces from projected overlap. '
              'Invalid depth or occlusion gives no observed clearance. Give concise Korean camera evidence. ')
    if phase==ROLL:
        direction = 'positive' if _roll_direction(obs)>=0 else 'negative'
        prompt += (f'Only the still-open R1 wrist rolls {direction} around its own tool axis. Assess the next '
                   'roughly 32 degrees of open fingertip sweep, or the remaining smaller angle to vertical. '
                   'No extension, lift, or approach. Choose roll only if the entire short swept volume is clear '
                   'of cloth, person, chair and robots. An unconfirmed V target alone need not prevent a clear '
                   'roll. Use axis=none and sign=0. ')
    elif phase==VERIFY:
        prompt += ('Compare the current settled closed jaws with the earlier exact before-close frame. Choose '
                   f'verify only if the same {target_description} is visibly clamped between the two closed '
                   'pads and R0 retains its own fold. Check the pad faces and fabric contact in R1 wrist and '
                   'corroborate with R1 head or overview. A similar patch nearby or grip command is not '
                   f'evidence. Report outside_closed_pads and same_fold=true only if the exact {target_description} '
                   'is visibly outside both pads and is free of any contact. Mark route=clear only if these '
                   'closed jaws can reopen locally without contacting the cloth or wearer. An occluded '
                   'capture is not a missed capture. There is no pull. Use axis=none and sign=0. ')
    elif grasp_at_pose:
        prompt += ('The only proposed action is one R1 jaw closure at this exact current pose. No telescope, '
                   'lift, wrist, base, approach or alignment changes are allowed. Choose close only when '
                   'an actual connected piece of shirt is already between both inner gripping surfaces '
                   'at their depth, and closing would capture that piece with no body or other obstruction. '
                   'Produce pixel coordinates of both inner gripping faces at the same grasp cross-section '
                   'and the intervening fabric in this exact R1 wrist RGB-D image. Both pads and the target '
                   'must have valid registered depth and genuine visible geometry; projected overlap, a '
                   'cloth edge beyond the pads, or cloth resting outside one pad is not enough. Corroborate '
                   'in head or overview. Choose hold if the required current evidence is absent. Use '
                   'axis=none and sign=0. ')
    elif operator_local_step:
        prompt += ('The operator requests one short positive telescope pulse of roughly 7 mm with the chassis, '
                   'lift, wrists and open jaws unchanged. Assess only that immediate movement, not the whole '
                   'path to the shirt. Mark the current two visible open contact faces in the R1 wrist image '
                   'even when the shirt target is unconfirmed. Use registered pad depths, both head images and '
                   'overview to assess the local swept volume. Use blocked or unsafe if the pad or attached arm '
                   'would meet a visible obstacle. Use unclear when leftover depth gaps leave the route uncertain '
                   'and state whether actual contact, an immediate obstacle or neither is visible. Never propose '
                   'alignment. Close is eligible only if exact current RGB-D shows the same connected shirt '
                   'already between both pad faces at their measured contact depth. Set batch_clear=false. ')
    elif straight:
        prompt += ('Only forward R1 arm extension is permitted, in its native horizontal telescope direction. '
                   'The chassis, height, wrist and open jaw spacing stay fixed. Choose extend only if the '
                   'same connected shirt patch is visibly ahead of and reachable along the open gap, both '
                   'open pads have a clear swept volume and no body surface or other obstruction is on this '
                   'entire next short approach. The pulse is up to 8.5 mm when well separated and about 4 mm '
                   'near docking. Set near_docking to request the shorter pulse. Set batch_clear=true only '
                   'when the entire next 34 mm in the fixed telescope corridor is demonstrably free and '
                   'the front shirt stays far away. For extend, mark two current R1 wrist gripping faces '
                   'and an actual blue/yellow pixel where the shirt crosses the projected open gap ahead. '
                   'If the patch lies off the fixed line, choose hold, without lift, roll, yaw, pitch or base '
                   'movement. Do not close at first projected overlap or when a pad contacts outside fabric. '
                   'Choose close only when the connected shirt patch is already physically between the two '
                   'open gripping faces at their depth. Mark the two pad contact-face pixels and the actual '
                   'blue or yellow fabric pixel between them in current R1 wrist RGB-D. For extend use '
                   'axis=arm_extension, sign=1; for close or hold use axis=none, sign=0. ')
    else:
        prompt += ('The open pad pair is above/below in world. Choose extend only if the same visible V branch '
                   'is ahead of the open gap and the next local positive telescoping arm travel is clear '
                   'before contact. If it is clearly off that line or above/below the reachable gap, '
                   'choose correct on one clear needed R1 lift, wrist_yaw or wrist_pitch axis with ±1 sign '
                   'to bring the selected branch toward the gap. The next small correction preserves the '
                   'near-vertical jaws. When well separated, one pulse is 8.5 mm extension/lift, 2.5 degrees '
                   'yaw, or 2.1 degrees pitch. Set batch_clear only when the full same-axis path of TWO of '
                   'those pulses is visibly clear and the target stays separate throughout. Set near_docking '
                   'when the cloth is close enough to merit a smaller 4 mm or 0.9 degree pulse. Assess that '
                   'smaller pulse and set batch_clear=false in this case. If even that pulse is uncertain, '
                   'choose hold. Never steer the chassis. Choose close only when that exact branch '
                   'is already between the inner surfaces of both current open pads at their contact depth, '
                   'with clear local closure. For close mark two pad contact-face pixels and one yellow target '
                   'pixel between them in the current 256×256 R1 wrist view. For extend mark axis=arm_extension, '
                   'sign=1. For close or hold mark axis=none, sign=0. Choose hold if visibility or clearance '
                   'does not establish a safe step. ')
    if previous_panel is not None:
        prompt += ' The final attachment is the earlier settled reference image. '
    began = time.monotonic()
    with TemporaryDirectory(dir=folder) as temporary:
        root = Path(temporary)/'current'
        _,staged = gates.prepare_observation(obs,root)
        images = [path for path in staged if path.stem in review_views]
        prompt += 'Current RGB attachments: '+', '.join(path.stem for path in images)+'. '
        for camera in ('robot_1_wrist','robot_1_head'):
            index = CONTRACT['competition_access']['allowed_cameras'].index(camera)
            depth = np.asarray(obs['depth'],dtype=np.float32)[index,:,:,0]
            valid = np.asarray(obs['depth_valid'],dtype=bool)[index,:,:,0]
            panel = root/f'{camera}_depth.png'
            Image.fromarray(render_depth(depth,valid)).save(panel)
            images.append(panel)
            prompt += f'Attachment {len(images)} is the current {camera} depth. '
        prompt += ('Depth is optical Z, grayscale white near 0.03 m to black at 1.20 m. '
                   'Orange is valid farther, magenta invalid and cyan below the near range. ')
        if previous_panel is not None:
            images.append(Path(previous_panel))
        result = actor.invoke(prompt,images,schema)
    proof = dict(result['decision'])
    grounded = VIEWS<=set(proof['views'])<=review_views and bool(proof['evidence'].strip())
    if not grounded:
        proof.update(route='unclear',purpose='hold')
    grips = atlas_skills.closed_grips(obs)
    anchor = grounded and grips[:1]==[True] and proof['support'] in ('anchor_only','both')
    proof.update(anchor_retained=bool(anchor),simulation_time_s=_clock(obs),
                 capture_verified=bool(phase==VERIFY and anchor and grips==[True,True]
                    and proof['support']=='both' and proof['purpose']=='verify' and proof['target']==target
                    and proof['contact']=='held_same_branch' and proof['same_fold'] is True),
                 capture_missed=bool(phase==VERIFY and anchor and grips==[True,True]
                    and proof['support']=='anchor_only' and proof['route']=='clear' and proof['target']==target
                    and proof['contact']=='outside_closed_pads' and proof['same_fold'] is True),
                 model=result.get('model'),effort=result.get('effort'),reviewer_wall_s=round(time.monotonic()-began,3))
    if (straight and phase==EXTEND and grounded and proof['purpose']=='extend' and proof['route']=='clear'
            and proof['target']==target and proof['near_docking'] is False and proof['batch_clear'] is True):
        if depths := _gap_depths(obs,proof,target_kind=target):
            za,zb,zt,_ = depths
            proof['forward_gap_mm'] = round(1000*(zt-max(za,zb)),3)
    if operator_local_step:
        proof['operator_local_step'] = True
    return proof


def close_ready(proof,obs,*,straight=False,grasp_at_pose=False):
    target = STRAIGHT_TARGET if straight or grasp_at_pose else TARGET
    eligible = (proof.get('anchor_retained') is True and proof.get('support')=='anchor_only'
                and proof.get('route')=='clear' and proof.get('purpose')=='close'
                and proof.get('target')==target and proof.get('contact')=='between_open_pads'
                and abs(_clock(obs)-proof['simulation_time_s'])<=1e-6
                and atlas_skills.closed_grips(obs)==[True,False] and vertical(obs))
    if not eligible or not (depths := _gap_depths(obs,proof,target_kind=target)):
        return False
    za,zb,zt,fraction = depths
    if grasp_at_pose:
        pad_depth = za+fraction*(zb-za)
        return abs(zt-pad_depth)<=.018
    return min(za,zb)-.028<=zt<=max(za,zb)+.028


def grip_verified(proof,obs,*,straight=False,grasp_at_pose=False):
    return bool(proof.get('capture_verified') is True and proof.get('anchor_retained') is True
                and (not (straight or grasp_at_pose) or proof.get('target')==STRAIGHT_TARGET)
                and atlas_skills.closed_grips(obs)==[True,True]
                and abs(_clock(obs)-proof['simulation_time_s'])<=1e-6)


def operator_extension_candidate(geometry,obs,proof,*,steps,rate,speed):
    """Check one authorized local telescope pulse against public clearance evidence."""
    from participant.ops import atlas_r1_left_arm_view as view

    if (proof.get('operator_local_step') is not True or proof.get('anchor_retained') is not True
            or proof.get('support')!='anchor_only' or proof.get('route') not in ('clear','unclear')
            or proof.get('purpose') not in ('extend','hold') or proof.get('contact') not in ('separate','unconfirmed')
            or abs(_clock(obs)-proof['simulation_time_s'])>1e-6 or not 1<=steps<=2
            or not 0.<rate<=2. or not 0.<speed<=.055
            or atlas_skills.closed_grips(obs)!=[True,False] or not vertical(obs)):
        raise ValueError('The local pulse requires current R0 support and settled open R1 pads without confirmed contact')

    travel = 1.4*rate*.05*steps*speed
    camera = 'robot_1_wrist'
    index = CONTRACT['competition_access']['allowed_cameras'].index(camera)
    rgb = np.asarray(obs['rgb'],dtype=int)[index]
    depth = np.asarray(obs['depth'],dtype=float)[index,:,:,0]
    valid = np.asarray(obs['depth_valid'],dtype=bool)[index,:,:,0] & (depth>0.)
    v,u = np.indices(depth.shape)
    fov = next(spec['horizontal_fov_deg'] for spec in CONTRACT['cameras'] if spec['id']==camera)
    focal = 128/np.tan(np.deg2rad(fov)/2)
    xyz = np.stack(((u-128)*depth/focal,(v-128)*depth/focal,depth),axis=-1)
    red,green,blue = np.moveaxis(rgb,-1,0)
    cloth = valid & (((blue>=95)&(blue>red+40)&(blue>green+40))
                     | ((red>=95)&(green>=85)&(red>blue+45)&(green>blue+38)&(red<=green+90)))
    neutral = valid & (np.ptp(rgb,axis=-1)<=45)
    pad_centers = []
    for key in ('pad_a','pad_b'):
        pixel = proof[key]
        neighborhood = (np.abs(u-pixel['u'])<=3)&(np.abs(v-pixel['v'])<=3)
        pad = neutral & neighborhood & (depth>.08) & (depth<.40)
        if not pad.any():
            raise ValueError('The reviewed open pad faces require valid current registered depth')
        pad_centers.append(np.median(xyz[pad],axis=0))
    if np.linalg.norm(pad_centers[0]-pad_centers[1])<.06:
        raise ValueError('The local pulse requires two distinct open pad faces')
    closest = min((float(np.linalg.norm(xyz[cloth]-center,axis=1).min()) for center in pad_centers),default=None) if cloth.any() else None
    if closest is not None and closest<=travel:
        raise ValueError('Current registered depth shows cloth within the local forward pulse range')

    projected = dict(obs,grasp_pose_base=np.asarray(obs['grasp_pose_base'],dtype=float).reshape(2,7).copy(),
                     fingertip_position_base=np.asarray(obs['fingertip_position_base'],dtype=float).reshape(2,2,3).copy())
    projected['grasp_pose_base'][1,0] += travel
    projected['fingertip_position_base'][1,:,0] += travel
    if not (view._clear(view._clearance(geometry,obs)) and view._clear(view._clearance(geometry,projected))):
        raise ValueError('The next local pulse lacks native wearer, chair or robot clearance')

    action = np.zeros((2,9),dtype=np.float32)
    action[1,4] = speed
    return validate_action(action,steps),dict(purpose='operator_local_extend',axis='arm_extension',sign=1,
                                             expected_grips=[True,False],steps=steps,authorized_pulses=1,
                                             visible_fabric_pad_distance_mm=None if closest is None else round(1000*closest,3))


def candidate(geometry,obs,phase,proof,*,steps=2,straight=False,grasp_at_pose=False):
    """Pack only one R1 channel, with exact-boundary closure authorization."""
    action = np.zeros((2,9),dtype=np.float32)
    grips = atlas_skills.closed_grips(obs)
    if grasp_at_pose and (straight or phase not in (CLOSE,VERIFY)):
        raise ValueError('At-pose R1 capture allows closure and settled verification only')
    if phase==VERIFY and grips==[True,True]:
        return action,dict(purpose='verify',expected_grips=grips,steps=steps)
    age = _clock(obs)-proof.get('simulation_time_s',-100.)
    if (grips!=[True,False] or proof.get('anchor_retained') is not True or proof.get('support')!='anchor_only'
            or proof.get('route')!='clear' or set(proof.get('views',()))!=VIEWS or age < -1e-6
            or type(steps) is not int or not 1<=steps<=2):
        raise ValueError('R1 motion requires supported cloth, open jaws and a clear current sweep')
    if phase==CLOSE:
        if not close_ready(proof,obs,straight=straight,grasp_at_pose=grasp_at_pose):
            raise ValueError('The same shirt target must be measured between the current open pads before closing')
        action[1,named_actions.CHANNELS.index('gripper')] = 1.
        return validate_action(action,1),dict(purpose='close',expected_grips=[True,True],steps=1,
                                             minimum_capture_transitions=28)
    if straight:
        far_batch = (proof.get('near_docking') is False and proof.get('batch_clear') is True
                     and proof.get('forward_gap_mm',0.)>=75.)
        if (phase!=EXTEND or not vertical(obs) or proof['purpose']!='extend' or age>(.61 if far_batch else 1e-6)
                or proof.get('target')!=STRAIGHT_TARGET or proof['contact']!='separate'
                or proof['axis']!='arm_extension' or proof['sign']!=1 or _r1_joint_values(obs)[1]>.49):
            raise ValueError('Straight R1 capture requires a current clear forward extension toward actual shirt fabric')
        axis,sign,authorized = 'arm_extension',1,4 if far_batch else 1
        speed = VELOCITY[axis] if proof.get('near_docking') is False else DOCKING_VELOCITY[axis]
    elif phase==ROLL and proof['purpose']=='roll' and age<=2.01 and not vertical(obs):
        axis,sign = 'wrist_roll',1 if _roll_direction(obs)>=0 else -1
        speed,authorized = VELOCITY[axis],10
    elif (phase==EXTEND and vertical(obs) and proof.get('target')==TARGET
            and proof['contact']=='separate' and proof['axis'] in AXES and proof['sign'] in (-1,1)):
        axis,sign = proof['axis'],proof['sign']
        near = proof.get('near_docking') is not False
        speed = DOCKING_VELOCITY[axis] if near else VELOCITY[axis]
        authorized = 2 if not near and proof.get('batch_clear') is True else 1
        if age>(.21 if authorized==2 else 1e-6):
            raise ValueError('The selected R1 pulse is outside its current visually cleared approach segment')
        if axis=='arm_extension':
            if proof['purpose']!='extend' or sign!=1 or _r1_joint_values(obs)[1]>.49:
                raise ValueError('R1 extension requires a short clear forward corridor toward the same visible branch')
        elif proof['purpose']!='correct':
            raise ValueError('A wrist or lift correction requires its own visually cleared approach segment')
        elif axis=='wrist_pitch' and not _pitch_preserves_vertical(obs,speed*sign,steps):
            raise ValueError('The proposed R1 wrist pitch would tilt the above/below jaw pair out of tolerance')
    else:
        raise ValueError('Current evidence does not authorize a vertical-jaw approach action')
    action[1,named_actions.CHANNELS.index(axis)] = speed*sign
    return validate_action(action,steps),dict(purpose=proof['purpose'],axis=axis,sign=sign,
                                             expected_grips=grips,steps=steps,authorized_pulses=authorized)


def measure(geometry,before,after,phase,plan):
    """Measure the commanded axis, fixed chassis, original grip pose and vertical jaw direction."""
    first,last = (_r1_joint_values(obs) for obs in (before,after))
    axis = plan.get('axis')
    ordered = ('lift','arm_extension','wrist_yaw','wrist_pitch','wrist_roll')
    index = ordered.index(axis) if axis in ordered else None
    change = last-first
    delta = float(change[index]) if index is not None else 0.
    initial,final = (np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7) for obs in (before,after))
    base_drift = np.linalg.norm(initial[:,:3]-final[:,:3],axis=1)
    r0_drift = float(np.linalg.norm(_world_pad(after,0)-_world_pad(before,0)))
    unit_q = [pose[:,3:]/np.linalg.norm(pose[:,3:],axis=1,keepdims=True) for pose in (initial,final)]
    chassis_deg = np.degrees(2*np.arccos(np.clip(np.abs(np.sum(unit_q[0]*unit_q[1],axis=1)),0.,1.)))
    still = max(base_drift)<.005 and max(chassis_deg)<.35 and r0_drift<.005
    grips = atlas_skills.closed_grips(after)==plan['expected_grips']
    complete = vertical(after)
    if phase==ROLL:
        direction = plan['sign']*delta>.002 and abs(_roll_direction(after))<abs(_roll_direction(before))+.01
    elif phase==EXTEND:
        moved = _world_pad(after,1)-_world_pad(before,1)
        base_x = _rotate(initial[1,3:],np.array([1.,0.,0.]))
        direction = plan['sign']*delta > (.0002 if index in (0,1) else .0015) and complete
        if axis=='arm_extension':
            direction = direction and moved@base_x>.00015
    else:
        direction = True
    return dict(verified_direction=bool(still and grips and direction),roll_complete=complete,
                measured_axis=axis,axis_delta=round(delta,6),r0_pad_drift_mm=round(1000*r0_drift,3),
                chassis_drift_mm=[round(1000*value,3) for value in base_drift],
                chassis_rotation_deg=chassis_deg.round(4).tolist())
