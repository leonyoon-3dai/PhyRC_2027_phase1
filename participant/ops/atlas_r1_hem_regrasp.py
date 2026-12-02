"""Camera-grounded fixed-base R1 regrasp and supported left-shoulder pull."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

import numpy as np

from participant.collection import atlas_skills, named_actions
from participant.collection.atlas import CAMERAS
from participant.collection.boundary import validate_action
from participant.ops import atlas_gate_practice as gates
from participant.ops.atlas_overview_orbit import project_base_motion


APPROACH = 'r1_hem_approach'
CLOSE = 'r1_hem_close'
VERIFY = 'r1_hem_verify'
PULL = 'r1_hem_pull_left_shoulder'
PHASES = (APPROACH,CLOSE,VERIFY,PULL)
BLUE_HEM = 'blue_next_to_yellow_hem'
CLOSE_CAPTURE_STEPS = 28
APPROACH_AXES = named_actions.CHANNELS[3:8]
PULL_AXES = ('arm_extension','wrist_yaw')
GEOMETRY_VIEWS = frozenset(('overview','robot_0_head','robot_1_head'))
CONTACT_VIEWS = frozenset(('robot_0_wrist','robot_1_wrist'))


def _enum(*values):
    return dict(type='string',enum=list(values))


def _clock(obs):
    clock = np.asarray(obs['simulation_time_s'],dtype=float).reshape(-1)
    if len(clock)!=1 or not np.isfinite(clock[0]):
        raise ValueError('A finite public simulation clock is required')
    return float(clock[0])


def _r1_joint_values(obs):
    row = np.asarray(obs['joint_position'],dtype=float).reshape(2,13)[1]
    if not np.isfinite(row).all():
        raise ValueError('R1 joint positions are not finite')
    return np.r_[row[3],row[4:8].sum(),row[8:11]]


def observe_target(folder,actor,obs,*,phase=APPROACH,previous_panel=None,feedback_notes=(),probe=None):
    """Read only current public views and, for capture verification, the before-close frame."""
    if phase not in PHASES or phase==VERIFY and previous_panel is None:
        raise ValueError('R1 capture verification requires the exact before-close camera panel')
    purposes = {APPROACH:('approach','close','hold'),CLOSE:('approach','close','hold'),
                VERIFY:('pull','hold'),PULL:('pull','hold')}
    fields = dict(purpose=_enum(*purposes[phase]),support=_enum('anchor_only','both','lost','unclear'),
                  route=_enum('clear','blocked','unsafe','unclear'),r0_route=_enum('clear','blocked','unsafe','unclear'),
                  target=_enum(BLUE_HEM,'unconfirmed'),
                  contact=_enum('visible','between_open_pads','held_blue_fold','outside_closed_pads','unconfirmed'),
                  same_fold=dict(type='boolean'),axis=_enum('none',*APPROACH_AXES),
                  sign=dict(type='integer',enum=[-1,0,1]),slack=_enum('slack','gently_straightened','taut','unconfirmed'),
                  observed=_enum('unconfirmed','crown','neck_through','shoulders'),
                  fabric_motion=_enum('rearward','unchanged','bunched','unconfirmed'),
                  views=dict(type='array',items=_enum(*CAMERAS)),evidence=dict(type='string'))
    if probe=='r0_clearance':
        fields['r1_corridor_improved'] = dict(type='boolean')
    schema = dict(type='object',properties=fields,required=list(fields),additionalProperties=False)
    prompt = ('Use only these current public cameras. R0 keeps its existing yellow fold. R1 has a fixed base '
              'and should target the blue fabric immediately next to the yellow hem, distinct from the R0 fold. '
              'Trace the same local blue fold in R1 wrist and either a head view or overview, and use R0 wrist '
              'to verify the original support. The aim is toward the wearer’s anatomical LEFT shoulder, '
              'not the left side of a camera frame. Check clearances to the raised arm, head, cloth and robots. '
              'Judge slack from the visible arc or folds and straightening only. Do not infer force, attachment '
              'from a gripper command, or a garment landmark hidden by a jaw. The route field describes the R1 '
              'motion or hand path. Judge R0’s rearward route separately in r0_route, so an R1 obstruction does '
              'not mark the R0 path blocked. Use a short Korean evidence sentence. ')
    if phase in (APPROACH,CLOSE):
        prompt += ('Choose approach only for a visible blue target with a clear small R1 arm or wrist motion. '
                   'Give exactly one axis and signed direction, with no R1 base motion. Positive lift raises; '
                   'positive arm_extension extends in robot-local +X. Choose close only if that blue fold is '
                   'visibly between the two CURRENT open R1 pads in the wrist view, with corroborating geometry. '
                   'Near the pads, a patch covering a jaw, the yellow hem itself or an occlusion is not enough. '
                   'For close or hold, return axis=none and sign=0. ')
    else:
        prompt += ('Choose pull only if the current two pads visibly hold the same selected blue fold, the '
                   'original R0 fold is retained, and one short R1 arm_extension or wrist_yaw can guide '
                   'the blue cloth toward the anatomical left shoulder with clearance and without tautness. '
                   'Name and sign just one of those axes. A visible held fold and a safe pull are separate findings. '
                   'If same fabric cannot be identified, use hold. ')
    if phase==VERIFY:
        prompt += (' Report outside_closed_pads only if the selected blue fold is clearly visible outside both '
                   'closed pads, with no fold visibly captured. Occlusion is unconfirmed, not a missed capture. ')
    if previous_panel is not None:
        prompt += ('The last panel is the saved earlier reference. Compare it with the current cameras and '
                   'set same_fold only when the same blue fold immediately beside the yellow hem can be traced. ')
    prompt += ('Use overview and at least one head view together to report a visible anatomical position and '
               'compare actual fabric motion. Report unconfirmed for hidden edges or absent comparison. ')
    if feedback_notes:
        prompt += operator_context(feedback_notes)
    if probe=='r1_lift':
        prompt += ('The initial test is one short positive R1 lift, with R0 and both bases fixed. '
                   'Compare the same fold and pad gap with the previous panel when available. ')
    if probe=='r0_clearance':
        prompt += ('For the initial test R1 remains parked open. Compare the reference with current R1 head '
                   'and wrist RGB-D. Set r1_corridor_improved only if the same anatomical left arm, pad and '
                   'blue fold are visibly better separated, and the entire next short R1 arm or wrist path '
                   'can be evaluated. Mark false when a surface is occluded or the wrist depth is missing. ')
    amount = dict(zip(APPROACH_AXES,_r1_joint_values(obs).round(4).tolist(),strict=True))
    prompt += ' Current R1 lift/telescope positions in metres and wrist angles in radians: '+json.dumps(amount)+'. '
    began = time.monotonic()
    with TemporaryDirectory(dir=folder) as temporary:
        _,images = gates.prepare_observation(obs,Path(temporary)/'current')
        prompt += ' Current camera image order: '+', '.join(image.stem for image in images)+'.'
        if probe=='r0_clearance':
            from participant.collection.wrist_depth import append_wrist_depth_panel

            images, depth = append_wrist_depth_panel(obs, images, Path(temporary))
            prompt += (' The depth panel follows the five current RGB views. Grayscale encodes optical-axis depth '
                       'in metres. Magenta marks invalid pixels and cannot establish an open path. ')
            prompt += ' current_wrist_depth_panel: ' + json.dumps(depth, allow_nan=False)
        if previous_panel is not None:
            images.append(Path(previous_panel))
            prompt += ' The last attachment is the earlier settled RGB reference.'
        result = actor.invoke(prompt,images,schema)
    directive = dict(result['decision'])
    directive.setdefault('observed','unconfirmed')
    directive.setdefault('fabric_motion','unconfirmed')
    directive.setdefault('r0_route','unclear')
    views = set(directive['views'])
    grounded = CONTACT_VIEWS<=views<=set(CAMERAS) and bool(views & GEOMETRY_VIEWS) and bool(directive['evidence'].strip())
    grips = atlas_skills.closed_grips(obs)
    anchor = grounded and grips[:1]==[True] and directive['support'] in ('anchor_only','both')
    blue = anchor and directive['target']==BLUE_HEM
    geometry_grounded = grounded and len(views & GEOMETRY_VIEWS)>=2
    if probe=='r0_clearance':
        wrist = next(item for item in depth['panels'] if item['camera']=='robot_1_wrist')
        directive['r1_corridor_improved'] = bool(
            previous_panel is not None and geometry_grounded and 'robot_1_head' in views
            and wrist['pixel_counts']['within_range'] > 0 and directive.get('r1_corridor_improved') is True
            and directive['route']=='clear' and blue)
    if not geometry_grounded:
        directive['observed'] = 'unconfirmed'
        directive['r0_route'] = 'unclear'
    if not geometry_grounded or previous_panel is None:
        directive['fabric_motion'] = 'unconfirmed'
    directive.update(anchor_retained=bool(anchor),simulation_time_s=_clock(obs),
                     between_open_pads=blue and grips==[True,False] and directive['contact']=='between_open_pads'
                     and directive['support']=='anchor_only',
                     verified_grip=blue and grips==[True,True] and directive['contact']=='held_blue_fold'
                     and directive['support']=='both' and directive['same_fold'] is True and previous_panel is not None,
                     capture_missed=phase==VERIFY and blue and grips==[True,True]
                     and directive['contact']=='outside_closed_pads' and directive['same_fold'] is True,
                     model=result.get('model'),effort=result.get('effort'),reviewer_wall_s=round(time.monotonic()-began,3),
                     reviewer_phase_wall_s=result.get('phase_wall_s'))
    return directive


def operator_context(notes):
    observations = [{key: note[key] for key in ('step', 'side', 'observation')} for note in notes]
    return (' Treat these frame-linked operator observations as clues to recheck in the current images. '
            'They cannot establish a clear path, verified grip, or permission to move any additional part. '
            'Operator observations: ' + json.dumps(observations, ensure_ascii=False) + '. ')


def _rotate(quaternion, vector):
    q = np.asarray(quaternion,dtype=float)
    norm = np.linalg.norm(q)
    if not np.isfinite(norm) or norm<.001:
        raise ValueError('A finite public robot quaternion is required')
    q = q/norm
    return vector+2*np.cross(q[1:],np.cross(q[1:],vector)+q[0]*vector)


def _left_direction(geometry):
    rear = np.asarray(geometry['rear_world_xy'],dtype=float)-geometry['center_world_xy']
    radius = np.linalg.norm(rear)
    if not np.isfinite(radius) or radius<.1:
        raise ValueError('The public wearer geometry does not establish anatomical left')
    return np.array([rear[1],-rear[0]])/radius


def _pull_projection(geometry,obs,axis,sign):
    base = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[1]
    grasp = np.asarray(obs['grasp_pose_base'],dtype=float).reshape(2,7)[1]
    forward = np.array([1.,0.,0.])
    if axis=='arm_extension':
        motion = _rotate(base[3:],forward)
    else:
        up = _rotate(base[3:],np.array([0.,0.,1.]))
        tool = _rotate(base[3:],_rotate(grasp[3:],forward))
        motion = np.cross(up,tool)
    return float(sign*motion[:2] @ _left_direction(geometry))


def _r0_orbit(geometry,obs,action):
    candidate = validate_action(np.asarray(action,dtype=np.float32),2)
    if np.any(candidate[1]) or np.any(candidate[0,2:]) or not 0<np.linalg.norm(candidate[0,:2])<=.075001:
        raise ValueError('R0 continuation requires its short planar orbit with the original jaw unchanged')
    motion = project_base_motion(geometry,obs,0,candidate[0,:2])
    if motion['clockwise_projection']<.70 or motion['radial_projection']< -1e-6:
        raise ValueError('R0 continuation must stay clockwise and non-inward')
    return candidate[0]


def candidate(geometry,obs,phase,directive,*,r0_action=None):
    """Pack one bounded pulse, fail closed at the native jaw and pull boundaries."""
    grips = atlas_skills.closed_grips(obs)
    if phase not in PHASES or grips[:1]!=[True]:
        raise ValueError('R0 must retain the original grip throughout R1 regrasp')
    action = np.zeros((2,9),dtype=np.float32)
    if phase==VERIFY:
        if r0_action is not None or grips!=[True,True]:
            raise ValueError('Park both robots while verifying the new R1 fabric grasp')
        return action,dict(purpose='verify',expected_grips=[True,True])
    views = set(directive['views'])
    elapsed = _clock(obs)-directive['simulation_time_s']
    if phase==APPROACH and r0_action is not None:
        if (grips!=[True,False] or directive['anchor_retained'] is not True or directive.get('r0_route')!='clear'
                or directive['contact']=='between_open_pads' or not {'robot_0_wrist'}<=views<=set(CAMERAS)
                or len(views & GEOMETRY_VIEWS)<2 or not directive['evidence'].strip() or not 0.<=elapsed<=2.01):
            raise ValueError('Separate R0 orbit requires its own clear route outside of R1 docking')
        action[0] = _r0_orbit(geometry,obs,r0_action)
        return validate_action(action,2),dict(purpose='r0_during_approach',expected_grips=[True,False])
    if (directive['anchor_retained'] is not True or directive['route']!='clear' or directive['target']!=BLUE_HEM
            or not CONTACT_VIEWS<=views<=set(CAMERAS) or not views & GEOMETRY_VIEWS
            or not directive['evidence'].strip() or elapsed<0.):
        raise ValueError('R1 regrasp requires visible R0 support, the blue fold and camera clearance')
    if phase==CLOSE:
        if (r0_action is not None or grips!=[True,False] or directive['purpose']!='close'
                or directive['contact']!='between_open_pads' or directive['between_open_pads'] is not True or elapsed>1e-6):
            raise ValueError('Close only on the exact frame showing the selected blue fold between the open R1 pads')
        action[1,8] = 1.
        return validate_action(action,2),dict(purpose='close',expected_grips=[True,True],
                                            minimum_capture_transitions=CLOSE_CAPTURE_STEPS)
    if phase==APPROACH:
        if (grips!=[True,False] or directive['purpose']!='approach' or directive['contact']!='visible'
                or directive['support']!='anchor_only' or elapsed>.85):
            raise ValueError('R1 approach requires a recent view of the undocked blue fold and open jaws')
        axes,limit = APPROACH_AXES,.035
    else:
        if (grips!=[True,True] or directive['purpose']!='pull' or directive['contact']!='held_blue_fold'
                or directive['verified_grip'] is not True or directive['same_fold'] is not True or elapsed>2.01
                or directive['slack'] not in ('slack','gently_straightened')):
            raise ValueError('Pull only on recent vision-backed same-fold capture with visible safe slack')
        axes,limit = PULL_AXES,.018
    axis,sign = directive['axis'],directive['sign']
    if axis not in axes or type(sign) is not int or sign not in (-1,1):
        raise ValueError('Select one approved signed R1 arm or wrist axis')
    plan = dict(purpose='pull' if phase==PULL else 'approach',axis=axis,sign=sign,
                normalized_velocity=limit*sign,expected_grips=grips)
    if phase==PULL:
        projection = _pull_projection(geometry,obs,axis,sign)
        if not np.isfinite(projection) or projection<=.12:
            raise ValueError('The selected arm pulse does not move toward the anatomical left shoulder')
        plan['left_projection'] = round(projection,4)
        if r0_action is not None:
            if directive.get('r0_route')!='clear' or len(views & GEOMETRY_VIEWS)<2:
                raise ValueError('Coordinated pull requires separate R0 route clearance in two geometry views')
            action[0] = _r0_orbit(geometry,obs,r0_action)
    action[1,named_actions.CHANNELS.index(axis)] = limit*sign
    return validate_action(action,2),plan


def _world_pad(obs,robot):
    base = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[robot]
    local = np.asarray(obs['grasp_pose_base'],dtype=float).reshape(2,7)[robot,:3]
    return base[:3]+_rotate(base[3:],local)


def measure(geometry,before,after,phase,plan):
    """Measure actual pad/joint response without classifying cloth or force."""
    delta = (_world_pad(after,1)-_world_pad(before,1))*1000
    r0 = (_world_pad(after,0)-_world_pad(before,0))*1000
    bases = atlas_skills.measured_motion(before,after)['base_pose_world']
    rotations = atlas_skills.measured_rotation(before,after)
    rotation = rotations['grasp_pose_base'][1]
    left_mm = float(delta[:2] @ _left_direction(geometry))
    grips = atlas_skills.closed_grips(after)
    result = dict(grippers_after=grips,r1_pad_world_delta_mm=delta.round(3).tolist(),
                  r0_pad_world_delta_mm=r0.round(3).tolist(),r1_pad_left_mm=round(left_mm,3),
                  r1_pad_rotation_deg=round(float(np.degrees(rotation)),4),
                  r1_base_drift_mm=round(float(np.linalg.norm(bases[1])*1000),3),
                  r1_base_rotation_deg=round(float(np.degrees(rotations['base_pose_world'][1])),4))
    base_steady = result['r1_base_drift_mm']<2.5 and result['r1_base_rotation_deg']<.25
    moving = plan.get('axis') in APPROACH_AXES
    if moving:
        axis = APPROACH_AXES.index(plan['axis'])
        response = float((_r1_joint_values(after)-_r1_joint_values(before))[axis])
        radians = axis>=2
        measured = float(np.degrees(response)) if radians else response*1000
        result.update(joint_change=round(measured,4),joint_change_unit='deg' if radians else 'mm',
                      verified_direction=grips==plan['expected_grips'] and base_steady
                      and measured*plan['sign']>(.05 if radians else .10) and (phase!=PULL or left_mm>.10))
    else:
        result['verified_direction'] = grips==plan['expected_grips'] and base_steady
    return result
