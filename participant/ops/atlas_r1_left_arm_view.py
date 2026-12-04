"""Position the open R1 beside the wearer's left arm before the hem regrasp."""

from pathlib import Path
from tempfile import TemporaryDirectory
import time

import numpy as np
from PIL import Image

from participant.collection import atlas_skills, named_actions
from participant.collection.boundary import CONTRACT, validate_action
from participant.collection.wrist_depth import render_depth
from participant.ops import atlas_gate_practice as gates
from participant.ops.atlas_overview_orbit import project_base_motion
from participant.ops.atlas_r1_hem_regrasp import _clock, _enum, _left_direction, _r1_joint_values, _rotate, _world_pad, operator_context
from participant.ops import atlas_r1_side_view as side


TRANSLATE = 'r1_left_arm_view_translate'
YAW = 'r1_left_arm_view_yaw'
FORWARD_LINE = 'r1_forward_line'
CLOCKWISE_YAW = 'r1_clockwise_yaw'
GRIPPER_FORWARD = 'r1_gripper_forward'
PHASES = (TRANSLATE, YAW)
REQUIRED_VIEWS = frozenset(('overview', 'robot_0_wrist', 'robot_1_wrist', 'robot_1_head'))
HEAD_TARGETS = ('left_upper_arm', 'left_shoulder')
BLUE_TIP = 'blue_left_wrist_tip'
BLUE_ARM_AXES = ('lift','arm_extension','wrist_yaw','wrist_pitch')
HEAD_FOV = next(camera['horizontal_fov_deg'] for camera in CONTRACT['cameras'] if camera['id']=='robot_1_head')
HEAD_AIM_DEG = 8.
TRANSLATION_TARGET_MM = 24.
MAX_YAW_PER_VIEW_DEG = 6.
FORWARD_LINE_SPEED = .12
FORWARD_LINE_MAX_STEERING_RAD = .20
FORWARD_LINE_LIMIT_MM = 2.
GRIPPER_FORWARD_LIMIT_MM = 8.
CLOCKWISE_YAW_SPEED = .045
CLOCKWISE_YAW_SLOW_SPEED = .025
CLOCKWISE_YAW_CENTER_LIMIT_MM = 5.
CLOCKWISE_YAW_FIXED_ARM_LIMITS = np.array([.004,.004,.03,.03,.03])
STEP_SECONDS = .05
CLEARANCE_FLOORS = dict(base_wearer_m=.50, base_chair_m=.45, base_r0_m=.60,
                        grasp_wearer_m=.30, fingertip_wearer_m=.20, fingertip_r0_m=.25)


class MotionClearanceError(ValueError):
    """The predicted chassis or open gripper sweep crosses a clearance floor."""


def _object(**fields):
    return dict(type='object', properties=fields, required=list(fields), additionalProperties=False)


def observe_reposition(folder, actor, obs, *, phase, previous_panel=None, feedback_notes=()):
    """Review the current R0 grip and R1 path using four public camera views."""
    if phase not in PHASES:
        raise ValueError('Unknown R1 left-arm view phase')
    pixel = dict(type='integer', minimum=0, maximum=255)
    schema = _object(
        support=_enum('anchor_only','lost','unclear'), route=_enum('clear','blocked','unsafe','unclear'),
        r0_route=_enum('clear','blocked','unsafe','unclear'),
        slack=_enum('slack','gently_straightened','taut','unconfirmed'),
        head_target=_object(kind=_enum(*HEAD_TARGETS,'none'), u=pixel, v=pixel, usable=dict(type='boolean')),
        views=dict(type='array',items=_enum(*sorted(REQUIRED_VIEWS))), evidence=dict(type='string'))
    prompt = ('R0 holds the original yellow fold and stays still during each R1 motion. R1 remains open, arm '
              'and wrist fixed. Check R0 wrist for the fold, overview for the wearer, chair and chassis, and '
              'R1 head and wrist for the whole open gripper sweep near the raised arm. Mark the wearer’s '
              'anatomical left upper arm or shoulder in 256px R1 head image coordinates (u,v); if hidden use '
              'kind=none, usable=false. Mark unusable if clipped or if the arm-to-pad clearance remains hidden. '
              'Report separate R0 rear route, visible cloth slack, and brief Korean evidence.')
    if phase == TRANSLATE:
        prompt += (' R1 proposes a short clockwise, slightly outward chassis shift toward the wearer’s '
                   'left-front side, with no turn. Clear only if that entire floor and arm corridor is visible.')
    else:
        prompt += (' R1 proposes a small in-place chassis turn toward the marked left arm. Check that the '
                   'open fingertips and links can swing clear of the chair, wearer and held fold.')
    if feedback_notes:
        prompt += operator_context(feedback_notes)
    began = time.monotonic()
    with TemporaryDirectory(dir=folder) as temporary:
        _, public = gates.prepare_observation(obs, Path(temporary)/'current')
        images = [image for image in public if image.stem in REQUIRED_VIEWS]
        prompt += ' Current image order: '+', '.join(image.stem for image in images)+'.'
        if previous_panel is not None:
            images.append(Path(previous_panel))
            prompt += ' Last attachment is the previous settled reference.'
        result = actor.invoke(prompt,images,schema)
    directive = dict(result['decision'])
    grounded = set(directive['views'])==REQUIRED_VIEWS and bool(directive['evidence'].strip())
    if not grounded:
        directive.update(route='unclear',r0_route='unclear')
    anchor = grounded and directive['support']=='anchor_only' and atlas_skills.closed_grips(obs)==[True,False]
    directive.update(reposition_phase=phase, purpose='reposition', axis='none', sign=0, anchor_retained=bool(anchor),
                     simulation_time_s=_clock(obs), contact='unconfirmed', between_open_pads=False,
                     verified_grip=False, capture_missed=False, observed='unconfirmed', fabric_motion='unconfirmed',
                     model=result.get('model'), effort=result.get('effort'), reviewer_wall_s=round(time.monotonic()-began,3),
                     reviewer_phase_wall_s=result.get('phase_wall_s'))
    return directive


def _image_bearing(head_target, *, kinds=HEAD_TARGETS):
    target = head_target or {}
    u, v = target.get('u'), target.get('v')
    if (target.get('kind') not in kinds or type(u) is not int or type(v) is not int
            or not 2 <= u <= 253 or not 12 <= v <= 250):
        raise ValueError('Mark a visible, vertically usable left-arm target in the current public R1 head view')
    focal = 128/np.tan(np.deg2rad(HEAD_FOV)/2)
    return float(np.degrees(np.arctan2(128-u,focal)))


def head_aligned(head_target):
    """Check measured image framing, without assuming a camera world transform."""
    try:
        return head_target['usable'] is True and abs(_image_bearing(head_target)) <= HEAD_AIM_DEG
    except (KeyError,TypeError,ValueError):
        return False


def _front_left(geometry):
    left = _left_direction(geometry)
    return (left + np.array([left[1],-left[0]]))/np.sqrt(2)


def _distance_to_chair_line(point, center, rear):
    direction = rear-center
    portion = np.clip((point-center) @ direction/(direction @ direction),0.,1.)
    return float(np.linalg.norm(point-center-portion*direction))


def _clearance(geometry, obs, movement_xy=(0.,0.), yaw=0.):
    """Public geometry margins for the chassis, grasp center and two fingertip origins."""
    bases = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)
    grasp = _world_pad(obs,1)-bases[1,:3]
    r0_pad = _world_pad(obs,0)
    tips = np.asarray(obs['fingertip_position_base'],dtype=float).reshape(2,2,3)[1]
    tips = np.array([_rotate(bases[1,3:],tip) for tip in tips])
    center, rear = (np.asarray(geometry[k],dtype=float) for k in ('center_world_xy','rear_world_xy'))
    movement = np.r_[movement_xy,0.]
    if (not np.isfinite(np.r_[bases.ravel(),grasp,r0_pad,tips.ravel(),center,rear,movement,yaw]).all()
            or np.linalg.norm(rear-center)<.1):
        raise ValueError('Public chassis, wearer, chair and fingertip geometry must be finite')
    minima = dict.fromkeys(CLEARANCE_FLOORS,float('inf'))
    for fraction in (0.,.25,.5,.75,1.):
        angle = yaw*fraction
        c, s = np.cos(angle), np.sin(angle)
        rotation = np.array(((c,-s,0.),(s,c,0.),(0.,0.,1.)))
        base = bases[1,:3]+fraction*movement
        tool = base+rotation @ grasp
        fingertips = base+tips @ rotation.T
        distances = dict(base_wearer_m=np.linalg.norm(base[:2]-center),
                         base_chair_m=_distance_to_chair_line(base[:2],center,rear),
                         base_r0_m=np.linalg.norm(base[:2]-bases[0,:2]), grasp_wearer_m=np.linalg.norm(tool[:2]-center),
                         fingertip_wearer_m=np.linalg.norm(fingertips[:,:2]-center,axis=1).min(),
                         fingertip_r0_m=min(np.linalg.norm(fingertips-r0_pad,axis=1).min(),np.linalg.norm(tool-r0_pad)))
        minima = {key: min(minima[key],float(distances[key])) for key in minima}
    return minima


def _clear(margins):
    return all(margins[key]>=minimum for key, minimum in CLEARANCE_FLOORS.items())


def motion_candidate(geometry, obs, phase, steps, *, linear_rate, angular_rate, head_target=None,
                     remaining_yaw_deg=None, smaller=False, target_kinds=HEAD_TARGETS, translation_speed=.08):
    """Calculate a bounded R1-only pulse and its conservative geometry margins."""
    rates = np.asarray((linear_rate,angular_rate),dtype=float)
    if (phase not in PHASES or type(steps) is not int or not 1 <= steps <= 2
            or not np.isfinite(rates).all() or not (0<linear_rate<=1. and 0<angular_rate<=5.)):
        raise ValueError('R1 left-arm view requires one or two transitions and finite native rate scales')
    arm = np.asarray(obs['joint_position'],dtype=float).reshape(2,13)[1,4:8]
    if atlas_skills.closed_grips(obs)!=[True,False] or not np.isfinite(arm).all() or abs(arm.sum())>.05:
        raise ValueError('Keep R0 closed and R1 open with a retracted arm for base repositioning')
    action = np.zeros((2,9),dtype=np.float32)
    duration = STEP_SECONDS*steps
    plan = dict(purpose='left_arm_view_translate' if phase==TRANSLATE else 'left_arm_view_yaw',
                expected_grips=[True,False])
    if phase == TRANSLATE:
        basis = [project_base_motion(geometry,obs,1,direction) for direction in ((1,0),(0,1))]
        velocity = np.array([p['clockwise_projection']+.22*p['radial_projection'] for p in basis])
        action[1,:2] = (.045 if smaller else translation_speed)*velocity/np.linalg.norm(velocity)
        motion = project_base_motion(geometry,obs,1,action[1,:2])
        world = np.asarray(motion['motion_world_xy'],dtype=float)
        if motion['clockwise_projection']<.9 or motion['radial_projection']<.1 or world @ _front_left(geometry)<=0:
            raise ValueError('R1 translation must approach the left-front side clockwise and slightly outward')
        movement = world*linear_rate*duration
        margins = _clearance(geometry,obs,1.4*movement)
        plan.update(motion,nominal_travel_mm=round(float(np.linalg.norm(movement))*1000,3))
    else:
        bearing = _image_bearing(head_target,kinds=target_kinds)
        budget = float(np.sign(bearing)*np.clip(abs(bearing)-HEAD_AIM_DEG,0.,MAX_YAW_PER_VIEW_DEG))
        remaining = budget if remaining_yaw_deg is None else remaining_yaw_deg
        if (not np.isfinite(remaining) or abs(remaining)<.1 or abs(remaining)>abs(budget)+.001 or remaining*budget<=0):
            raise ValueError('Re-observe the current head view before another signed R1 turn')
        for speed in ((.035,) if smaller else (.075,.035)):
            angle = float(np.sign(remaining)*min(abs(np.deg2rad(remaining)),duration*angular_rate*speed))
            margins = _clearance(geometry,obs,yaw=angle*1.4)
            if _clear(margins):
                break
        action[1,2] = angle/(duration*angular_rate)
        plan.update(head_target=dict(head_target), image_bearing_deg=round(bearing,3),
                    remaining_yaw_deg=round(float(remaining),4), yaw_sign=int(np.sign(angle)),
                    nominal_yaw_deg=round(float(np.degrees(angle)),4))
    if not _clear(margins):
        raise MotionClearanceError('The predicted R1 chassis or open gripper sweep lacks wearer, chair or robot clearance')
    plan['predicted_clearance'] = {key: round(value,4) for key,value in margins.items()}
    return validate_action(action,steps), plan


def allow(geometry, obs, phase, steps, directive, *, linear_rate, angular_rate, remaining_yaw_deg=None, smaller=False):
    """Authorize a motion only with recent visual proof for the same work phase."""
    age = _clock(obs)-directive.get('simulation_time_s',float('-inf'))
    if (directive.get('reposition_phase')!=phase or not 0.<=age<=2.01 or directive.get('anchor_retained') is not True
            or directive.get('support')!='anchor_only' or directive.get('route')!='clear'
            or directive.get('slack')=='taut' or set(directive.get('views',()))!=REQUIRED_VIEWS
            or not directive.get('evidence','').strip()):
        raise ValueError('R1 positioning requires recent public proof of the same path, open jaw and retained R0 grip')
    return motion_candidate(geometry,obs,phase,steps,linear_rate=linear_rate,angular_rate=angular_rate,
                            head_target=directive.get('head_target'),remaining_yaw_deg=remaining_yaw_deg,smaller=smaller)


def measure(geometry, before, after, phase, plan):
    """Confirm native travel and clearances. Confirm framing in a later image."""
    if phase not in PHASES:
        raise ValueError('Unknown R1 left-arm view phase')
    motion = side.measure_motion({'r1_side_view_geometry':geometry},before,after,
                                 side.TRANSLATE if phase==TRANSLATE else side.YAW,plan)
    margins = _clearance(geometry,after)
    motion['measured_clearance'] = {key: round(value,4) for key,value in margins.items()}
    motion['verified_direction'] = bool(motion['verified_direction'] and _clear(margins))
    if phase==YAW:
        previous = plan['remaining_yaw_deg']
        spent = max(0.,motion['r1_yaw_deg']*plan['yaw_sign'])
        remaining = np.sign(previous)*max(0.,abs(previous)-spent)
        motion['remaining_yaw_deg'] = round(float(remaining),4)
    return motion


def observe_blue_tip(folder, actor, obs, *, previous_panel=None, judging=False, sleeve_side_view=False,
                     side_view_pending=False, outward_view_only=False, outward_until_feedback=False,
                     forward_line=False, clockwise_yaw=False, yaw_depth=False, gripper_forward=False,
                     reassess=None, slow_clockwise_yaw=False, single_yaw_pulse=False):
    """Locate the requested tip and find a usable open-pad view without authorizing contact."""
    pixel = dict(type='integer',minimum=0,maximum=255)
    purposes = (('yaw','hold') if clockwise_yaw else ('shift','hold') if outward_until_feedback
                else ('ready','hold') if judging
                else ('shift','hold') if outward_view_only
                else ('shift','yaw','hold') if side_view_pending
                else ('shift','yaw','arm','ready','hold'))
    schema = _object(
        purpose=_enum(*purposes),
        support=_enum('anchor_only','lost','unclear'), route=_enum('clear','blocked','unsafe','unclear'),
        target=_enum(BLUE_TIP,'unconfirmed'),
        head_target=_object(kind=_enum(BLUE_TIP,'none'),u=pixel,v=pixel,usable=dict(type='boolean')),
        wrist_target=_object(u=pixel,v=pixel,visible=dict(type='boolean')),
        later_grasp_feasible=dict(type='boolean'), arm_axis=_enum('none',*BLUE_ARM_AXES),
        sign=dict(type='integer',enum=[-1,0,1]), views=dict(type='array',items=_enum(*sorted(REQUIRED_VIEWS))),
        evidence=dict(type='string'))
    if outward_until_feedback:
        schema['properties']['outward_image_overlap_only'] = dict(type='boolean')
        schema['required'].append('outward_image_overlap_only')
    prompt = ('Use current public images to find the outermost protruding upper BLUE fabric corner on the '
              "wearer's anatomical LEFT wrist side. Trace that same outside tip in R1 head and R1 wrist and "
              'locate it relative to the left wrist and the two open pads. Do not substitute the yellow trim, '
              'the neckline, the middle of the shirt, another corner or the screen left alone. R0 stays '
              'stationary holding the same yellow fold. R1 must stay open with a visible gap to cloth and wearer. '
              'Use overview for the chassis/wearer and R0 wrist for anchor proof. Mark where the tip appears '
              'in the 256px R1 head and wrist images. Set ready only when the same tip and its relationship '
              'to the wearer and both open pads are clear, with a reachable future grasp from a noncontact '
              'side position. Centering the head image alone does not establish grasp feasibility. '
              'Never attempt a grasp. Give brief Korean camera evidence.')
    if gripper_forward:
        prompt = ('R0 stays stationary holding the same yellow fold. R1 translates along the fixed horizontal '
                  'line in the direction its open gripper points from wrist toward fingertips. R1 jaw positions, '
                  'arm joints and chassis yaw remain unchanged. Assess the next roughly 74 mm of straight '
                  'sweep, including the open fingertips, arm and chassis, against the wearer, chair, boxes '
                  'and cloth. Check the R0 wrist for the retained yellow fold. Choose shift if the corridor '
                  'is clear. Choose hold if a hazard is visible or this corridor cannot be assessed. Set '
                  'outward_image_overlap_only=true only if the sole uncertainty is a projected pad/fabric '
                  'overlap and the actual straight sweep is visibly free, without snag or fabric following. '
                  'Choose shift for this overlap-only case even if route stays unclear. Assess the full corridor '
                  'for the next sequence of roughly 7 mm pulses, each measured after settling. Keep arm_axis=none '
                  'and sign=0. Give concise Korean evidence from all four cameras.')
    elif clockwise_yaw:
        corridor = '0.41' if single_yaw_pulse else '4.1' if slow_clockwise_yaw else '8'
        arm = 'the arm held at its current extended length, with unchanged wrist and height' if slow_clockwise_yaw else 'unchanged arm and wrist joints'
        prompt = ('R0 stays stationary holding its current yellow fold. R1 rotates its chassis clockwise '
                  f'when viewed from above, around the fixed chassis center, with open jaws and {arm}. '
                  f'Use all four current public cameras to assess the next roughly {corridor} degrees of '
                  'sweep of the open fingertips, arm and chassis past the wearer, chair, '
                  'boxes and fabric. Check the R0 wrist for continued anchor support. Choose yaw when '
                  'this sweep is clear. Choose hold if a hazard is visible or the sweep cannot be assessed. '
                  'Set outward_image_overlap_only=true only if the sole uncertainty is a projected pad/fabric '
                  'overlap and the actual clockwise sweep is visibly free, without snag or fabric following. '
                  'Choose yaw for that overlap-only case even if route stays unclear. Continue without a '
                  'camera bearing target or a routine operator hold. Keep arm_axis=none and sign=0. '
                  'Give concise Korean evidence from all four cameras.')
        if single_yaw_pulse:
            prompt += (' Check just this one small settled pulse, roughly 3–4 mm at the fingertips. '
                       'Choose yaw with route=clear only when the actual local swept pulse is visibly clear. '
                       'A clear pulse authorizes no later movement; if its route is unclear, choose hold.')
    elif outward_view_only:
        direction = ('straight along a line parallel to the wearer facing front'
                     if forward_line else 'in the same slightly outward, clockwise/front-left direction')
        prompt = ('R0 remains stationary holding its current yellow fold and R1 keeps its open jaws, arm and '
                  f'head aim fixed. The operator requests continued R1 chassis translation {direction}, '
                  'away from the wearer and the held fabric. Check '
                  'the actual swept direction in overview and the R1 head and wrist images. A two-dimensional '
                  'pad/cloth silhouette overlap may obscure the gap but does not establish contact or block '
                  'an outward direction on its own. Use route=clear only if the outward step itself has visible '
                  'clearance; report a visible snag, collision or loss of R0 support and hold if its path '
                  'cannot be assessed. Keep the gap between the open pads and cloth available for later '
                  "yellow V-neck work near the wearer's anatomical left wrist. Do not approach the V-neck, close the jaws or choose an arm or "
                  'yaw motion. The target may be unconfirmed. Always use arm_axis=none and sign=0. '
                  'Give concise Korean evidence from all four cameras.')
        if outward_until_feedback:
            corridor_mm = 70 if forward_line else 65
            prompt += (' Continue the same outward R1 translation without an operator hold when the next '
                       'short corridor is visibly free. Set outward_image_overlap_only=true only if the sole '
                       'uncertainty is a projected open-pad/cloth overlap in a camera and overview and R1 '
                       'head show the outward path free, without visible cloth following, snag or collision. '
                       'Choose shift for that overlap-only case even if the route field stays unclear. '
                       'The future wrist or V-neck target need not be confirmed to continue moving away. '
                       f'Assess the next outward corridor of about {corridor_mm} mm. Each roughly 7 mm pulse has '
                       'a native direction and clearance check before the next pulse.')
        elif judging:
            prompt += (' For this settled observation, choose ready only if the open gripper is visibly '
                       'separated from the cloth in the useful view; otherwise use hold and report what obscures it.')
        else:
            prompt += (' Assess the full short outward corridor of about 30 mm. Each pulse is small '
                       'and the chassis, hand clearances and unchanged jaws will be checked after it settles.')
    elif sleeve_side_view:
        prompt += (" Identify the upper OUTER corner of the actual anatomical left sleeve, at the protruding "
                   "outside end of that sleeve nearest the left wrist. Use the sleeve silhouette to distinguish "
                   "its corner from a blue body-panel edge or the blue fabric by the yellow hem. Do not report "
                   "the sleeve corner as confirmed if its shape or relation to the left wrist is hidden.")
    depth_review = yaw_depth or gripper_forward
    if depth_review:
        motion = 'yaw' if clockwise_yaw else 'shift'
        prompt += (' Two labeled current R1 depth images match their RGB frames pixel for pixel. Compare '
                   'the pad and suspected box edge in the SAME camera. Depth is optical-axis metres: '
                   'white near 0.03 m, black at 1.20 m, orange valid farther than 1.20 m, '
                   'magenta invalid and cyan below 0.03 m. Judge separation using depth as well as the overview. '
                   'A distant box and near pad can share a line of sight. If the same-camera depth and sweep '
                   f'show clear separation, choose {motion}. The data do not establish clearance on missing or '
                   'occluded surfaces.')
        if clockwise_yaw:
            angle = '0.4' if slow_clockwise_yaw else '0.7'
            prompt += f' Each ~{angle} degree pulse settles and is checked before the next.'
        if reassess is not None:
            prompt += (' Independently reassess the stationary boundary from the current RGB and depth. '
                       f'Address the prior unresolved assessment: {reassess}')
    if not judging and not outward_view_only:
        prompt += (' Choose the next short motion if visible clearance permits. shift is a clockwise, slightly '
                   'outward front-left R1 chassis translation with no yaw. It can reveal an occluded target '
                   'when the swept path is clear. yaw aims the still-retracted R1 head at a verified tip '
                   'outside horizontal pixels 102–154 with the base center fixed.')
        if side_view_pending:
            prompt += (' First obtain an oblique side view with a real R1 chassis shift or a safe yaw sweep. '
                       'Prefer a short outward shift to reveal the sleeve and wrist relationship when '
                       'the head is already aimed near its center. Do not raise the gripper for this first step.')
        else:
            prompt += (' arm adjusts only one R1 axis at fixed base for a clearly visible tip: lift (+ up), '
                       'arm_extension (+ forward), wrist_yaw or wrist_pitch. For arm specify one axis and sign.')
        prompt += (' For other purposes use axis=none, sign=0. Choose hold when there is no clear next motion '
                   'or the tip/arm cannot be safely disambiguated.')
    began = time.monotonic()
    with TemporaryDirectory(dir=folder) as temporary:
        current = Path(temporary)/'current'
        _, public = gates.prepare_observation(obs,current)
        images = [image for image in public if image.stem in REQUIRED_VIEWS]
        prompt += ' Current image order: '+', '.join(image.stem for image in images)+'.'
        if previous_panel is not None:
            images.append(Path(previous_panel))
            prompt += f' Attachment {len(images)} is the previous settled reference.'
        if depth_review:
            metric_depth = np.asarray(obs['depth'],dtype=np.float32)
            valid_depth = np.asarray(obs['depth_valid'],dtype=bool)
            for camera in ('robot_1_wrist','robot_1_head'):
                index = CONTRACT['competition_access']['allowed_cameras'].index(camera)
                depth = render_depth(metric_depth[index,:,:,0],valid_depth[index,:,:,0])
                path = current/f'{camera}_depth.png'
                Image.fromarray(depth).save(path)
                images.append(path)
                prompt += f' Attachment {len(images)} is the current {camera} depth.'
        result = actor.invoke(prompt,images,schema)
    directive = dict(result['decision'])
    grounded = set(directive['views'])==REQUIRED_VIEWS and bool(directive['evidence'].strip())
    if not grounded:
        directive.update(route='unclear',purpose='hold')
    anchor = grounded and directive['support']=='anchor_only' and atlas_skills.closed_grips(obs)==[True,False]
    directive.update(anchor_retained=bool(anchor), model=result.get('model'), effort=result.get('effort'),
                     reviewer_wall_s=round(time.monotonic()-began,3))
    if single_yaw_pulse:
        directive['single_yaw_pulse'] = True
    return directive


def blue_tip_ready(directive, obs):
    wrist = directive['wrist_target']
    return (directive['purpose']=='ready' and directive['route']=='clear' and directive['anchor_retained']
            and directive['target']==BLUE_TIP and directive['head_target']['kind']==BLUE_TIP
            and directive['head_target']['usable'] is True and wrist['visible'] is True
            and 8<=wrist['u']<=247 and 8<=wrist['v']<=247 and directive['later_grasp_feasible'] is True
            and atlas_skills.closed_grips(obs)==[True,False])


def outward_overlap_only(directive):
    return directive['route']=='unclear' and directive.get('outward_image_overlap_only') is True


def continuous_motion_approved(directive, purpose):
    return (directive['purpose']==purpose and directive['anchor_retained']
            and (directive['route']=='clear' or not directive.get('single_yaw_pulse') and outward_overlap_only(directive)))


def forward_line_start(geometry, obs):
    left = _left_direction(geometry)
    return _line_start(obs,np.array([left[1],-left[0]]))


def gripper_forward_start(obs):
    base = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[1]
    grasp = np.asarray(obs['grasp_pose_base'],dtype=float).reshape(2,7)[1]
    forward = _rotate(base[3:],_rotate(grasp[3:],np.array([1.,0.,0.])))[:2]
    length = np.linalg.norm(forward)
    if not np.isfinite(length) or length<.25:
        raise ValueError('The native R1 gripper does not define a horizontal approach direction')
    return _line_start(obs,forward/length)


def _line_start(obs, front):
    origin = np.asarray(obs['base_pose_world']).reshape(2,7)[1,:2]
    # Recent native R1 translations at the donor pose averaged about one degree of cross drift.
    return dict(origin_world_xy=origin.tolist(),axis_world_xy=front.tolist(),bias_rad=.018,
                forward_mm=0.,cross_mm=0.,peak_absolute_base_cross_mm=0.,within_line=True)


def _forward_line_candidate(geometry, obs, tracking, steps, linear_rate, *, gripper_forward=False):
    arm = np.asarray(obs['joint_position'],dtype=float).reshape(2,13)[1,4:8]
    if (not 1<=steps<=2 or not 0.<linear_rate<=1. or not np.isfinite(arm).all() or abs(arm.sum())>.05):
        raise ValueError('R1 front-line translation requires a retracted arm and a short native pulse')
    front = np.asarray(tracking['axis_world_xy'])
    cross = np.array([-front[1],front[0]])
    base = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[1,:2]
    cross_mm = float((base-tracking['origin_world_xy']) @ cross)*1000
    cross_limit = GRIPPER_FORWARD_LIMIT_MM if gripper_forward else FORWARD_LINE_LIMIT_MM
    if abs(cross_mm)>cross_limit:
        raise ValueError('Measured R1 chassis no longer follows the approved front line')
    limit = FORWARD_LINE_MAX_STEERING_RAD
    steering = float(np.clip(-tracking['bias_rad']-.08*cross_mm,-limit,limit))
    direction = np.cos(steering)*front + np.sin(steering)*cross
    axes = np.column_stack([project_base_motion(geometry,obs,1,axis)['motion_world_xy']
                            for axis in ((1,0),(0,1))])
    if abs(np.linalg.det(axes))<.5:
        raise ValueError('Public R1 orientation does not resolve the front-line command')
    local = np.linalg.solve(axes,direction)
    action = np.zeros((2,9),dtype=np.float32)
    action[1,:2] = FORWARD_LINE_SPEED*local/np.linalg.norm(local)
    motion = project_base_motion(geometry,obs,1,action[1,:2])
    if not gripper_forward and motion['radial_projection']<=0.:
        raise ValueError('The front-line command would reduce chassis clearance to the wearer')
    movement = np.asarray(motion['motion_world_xy'])*linear_rate*STEP_SECONDS*steps
    margins = _clearance(geometry,obs,movement_xy=1.4*movement)
    if not _clear(margins):
        raise MotionClearanceError('The forward R1 swept path lacks wearer, chair or robot clearance')
    purpose = GRIPPER_FORWARD if gripper_forward else FORWARD_LINE
    return validate_action(action,steps),dict(motion,purpose=purpose,expected_grips=[True,False],
                                              steering_rad=steering,
                                              predicted_clearance={key:round(value,4) for key,value in margins.items()})


def measure_forward_line(geometry, before, moved, after, plan, tracking, *, gripper_forward=False):
    motion = side.measure_motion({'r1_side_view_geometry':geometry},before,after,side.TRANSLATE,plan)
    front = np.asarray(tracking['axis_world_xy'])
    cross = np.array([-front[1],front[0]])
    start,active,end = (np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[1,:2]
                        for obs in (before,moved,after))
    travel = 1000*(end-start)
    pad = 1000*(_world_pad(after,1)-_world_pad(before,1))[:2]
    along_mm, cross_mm = float(travel@front), float(travel@cross)
    pad_along_mm = float(pad@front)
    origin = np.asarray(tracking['origin_world_xy'])
    offsets = [float((base-origin)@cross)*1000 for base in (active,end)]
    peak = max(tracking['peak_absolute_base_cross_mm'],*(abs(offset) for offset in offsets))
    if along_mm>.15:
        measured_bias = np.arctan2(cross_mm,along_mm)-plan['steering_rad']
        bias = tracking['bias_rad']+.45*(measured_bias-tracking['bias_rad'])
        limit = FORWARD_LINE_MAX_STEERING_RAD
        tracking['bias_rad'] = float(np.clip(bias,-limit,limit))
    cross_limit = GRIPPER_FORWARD_LIMIT_MM if gripper_forward else FORWARD_LINE_LIMIT_MM
    tracking.update(forward_mm=round(float((end-origin)@front)*1000,3),cross_mm=round(offsets[-1],3),
                    peak_absolute_base_cross_mm=round(peak,3),within_line=peak<=cross_limit/2)
    margins = _clearance(geometry,after)
    stable = (atlas_skills.closed_grips(before)==atlas_skills.closed_grips(after)==[True,False]
              and max(motion['r0_base_drift_mm'],motion['r0_pad_drift_mm']) < 5.
              and abs(motion['r1_yaw_deg']) < .25)
    if gripper_forward:
        stable = (stable and abs(cross_mm)<max(1.5,.25*along_mm)
                  and atlas_skills.closed_grips(moved)==[True,False] and _clear(_clearance(geometry,moved)))
    return dict(motion,forward_mm=round(along_mm,3),cross_mm=round(cross_mm,3),
                pad_forward_mm=round(pad_along_mm,3),line_cross_mm=tracking['cross_mm'],
                measured_clearance={key:round(value,4) for key,value in margins.items()},
                verified_direction=stable and min(along_mm,pad_along_mm)>.15 and peak<=cross_limit
                and _clear(margins))


def clockwise_yaw_start(obs, *, hold_current_arm=False):
    origin = np.asarray(obs['base_pose_world']).reshape(2,7)[1,:2]
    tracking = dict(origin_world_xy=origin.tolist(),clockwise_deg=0.,center_slip_mm=0.,peak_center_slip_mm=0.)
    if hold_current_arm:
        held = _r1_joint_values(obs)
        tracking.update(held_r1_joints=held.tolist(),held_arm_extension_m=float(held[1]))
    return tracking


def _clockwise_yaw_candidate(geometry, obs, steps, angular_rate, *, held_arm=None, holding_both=False,
                             held_limits=CLOCKWISE_YAW_FIXED_ARM_LIMITS):
    joints = _r1_joint_values(obs)
    if holding_both and (held_arm is None or atlas_skills.closed_grips(obs)!=[True,True]):
        raise ValueError('Supported R1 yaw requires both closed grippers and the restored arm pose')
    if not 1<=steps<=2 or not 0.<angular_rate<=5.:
        raise ValueError('R1 clockwise yaw requires a short native pulse')
    if held_arm is None and abs(joints[1])>.05:
        raise ValueError('R1 clockwise yaw requires a retracted arm')
    if held_arm is not None and np.any(np.abs(joints-held_arm)>=held_limits):
        raise ValueError('Slow R1 clockwise yaw requires the restored lift, arm length and wrist joints')
    speed = CLOCKWISE_YAW_SPEED if held_arm is None else CLOCKWISE_YAW_SLOW_SPEED
    angle = -speed*angular_rate*STEP_SECONDS*steps
    margins = _clearance(geometry,obs,yaw=1.4*angle)
    if not _clear(margins):
        raise MotionClearanceError('The R1 clockwise sweep lacks wearer, chair or robot clearance')
    action = np.zeros((2,9),dtype=np.float32)
    action[1,2] = -speed
    return validate_action(action,steps),dict(purpose=CLOCKWISE_YAW,yaw_sign=-1,expected_grips=[True,holding_both],
                                              nominal_yaw_deg=round(float(np.degrees(angle)),4),
                                              predicted_clearance={key:round(value,4) for key,value in margins.items()})


def measure_clockwise_yaw(geometry, before, moved, after, plan, tracking, *, continuous=False,
                          held_limits=CLOCKWISE_YAW_FIXED_ARM_LIMITS, clearance_check=_clear):
    expected_grips = list(plan.get('expected_grips',[True,False]))
    motion = side.measure_motion({'r1_side_view_geometry':geometry},before,after,side.YAW,plan,
                                 expected_grips=expected_grips)
    origin = np.asarray(tracking['origin_world_xy'])
    offsets = [1000*float(np.linalg.norm(np.asarray(obs['base_pose_world']).reshape(2,7)[1,:2]-origin))
               for obs in (moved,after)]
    peak = max(tracking['peak_center_slip_mm'],*offsets)
    tracking.update(clockwise_deg=round(tracking['clockwise_deg']-motion['r1_yaw_deg'],4),
                    center_slip_mm=round(offsets[-1],3),peak_center_slip_mm=round(peak,3))
    center_ok = peak<=CLOCKWISE_YAW_CENTER_LIMIT_MM
    if continuous:
        start = np.asarray(before['base_pose_world']).reshape(2,7)[1,:2]
        active = np.asarray(moved['base_pose_world']).reshape(2,7)[1,:2]
        pulse_peak = max(1000*float(np.linalg.norm(active-start)),motion['r1_base_translation_mm'])
        motion['r1_pulse_peak_center_slip_mm'] = round(pulse_peak,3)
        center_ok = pulse_peak<3.
    arm_ok = True
    if 'held_r1_joints' in tracking:
        origin_joints = np.asarray(tracking['held_r1_joints'])
        active_delta, settled_delta = (np.abs(_r1_joint_values(obs)-origin_joints) for obs in (moved,after))
        max_delta = np.maximum(active_delta,settled_delta)
        arm_ok = bool(np.all(max_delta<held_limits) and atlas_skills.closed_grips(moved)==expected_grips)
        motion['r1_held_joint_drift'] = max_delta.round(6).tolist()
    margins = _clearance(geometry,after)
    return dict(motion,clockwise_deg=tracking['clockwise_deg'],center_slip_mm=tracking['center_slip_mm'],
                peak_center_slip_mm=tracking['peak_center_slip_mm'],
                measured_clearance={key:round(value,4) for key,value in margins.items()},
                verified_direction=motion['verified_direction'] and center_ok and arm_ok
                and clearance_check(margins) and clearance_check(_clearance(geometry,moved)))


def blue_tip_action(geometry, obs, directive, scales, steps, *, outward_view_only=False,
                    outward_until_feedback=False, forward_line=None, clockwise_yaw=False, gripper_forward=False,
                    clockwise_held_arm=None):
    """Pack only signed R1 positioning channels. Neither jaw ever changes."""
    kind = directive['purpose']
    approved_gap = directive['route']=='clear' or (
        outward_view_only and outward_until_feedback and outward_overlap_only(directive))
    if (not directive['anchor_retained'] or not approved_gap
            or atlas_skills.closed_grips(obs)!=[True,False]):
        raise ValueError('R1 positioning requires a visible R0 hold and a clear open-gripper path')
    if clockwise_yaw:
        if not (outward_view_only and outward_until_feedback and forward_line is None and kind=='yaw' and not gripper_forward):
            raise ValueError('R1 clockwise viewing requires a continuous yaw-only profile')
        action,plan = _clockwise_yaw_candidate(geometry,obs,steps,scales['BASE_ANGULAR_RATE'],held_arm=clockwise_held_arm)
        return action,dict(plan,motion_phase=CLOCKWISE_YAW)
    if clockwise_held_arm is not None:
        raise ValueError('The held-arm R1 profile requires clockwise yaw')
    if outward_view_only and kind!='shift':
        raise ValueError('The outward view requires R1 chassis translation only')
    if forward_line is not None and not (outward_view_only and outward_until_feedback):
        raise ValueError('R1 front-line motion requires continued outward viewing')
    if gripper_forward and forward_line is None:
        raise ValueError('R1 gripper-forward motion requires its fixed starting direction')
    if kind in ('shift','yaw'):
        if kind=='yaw' and (directive['target']!=BLUE_TIP or not directive['head_target']['usable']):
            raise ValueError('R1 camera yaw requires the same visible blue tip')
        phase = TRANSLATE if kind=='shift' else YAW
        if forward_line is not None:
            phase = GRIPPER_FORWARD if gripper_forward else FORWARD_LINE
            action,plan = _forward_line_candidate(geometry,obs,forward_line,steps,scales['BASE_LINEAR_RATE'],
                                                  gripper_forward=gripper_forward)
        else:
            action,plan = motion_candidate(geometry,obs,phase,steps,linear_rate=scales['BASE_LINEAR_RATE'],
                                           angular_rate=scales['BASE_ANGULAR_RATE'],head_target=directive['head_target'],
                                           target_kinds=(BLUE_TIP,),translation_speed=.11)
        if outward_view_only and not gripper_forward:
            pad = _world_pad(obs,1)[:2]
            motion = np.asarray(plan['motion_world_xy'])
            wearer = np.asarray(geometry['center_world_xy'])
            anchor = _world_pad(obs,0)[:2]
            if min(float(motion@(pad-wearer)),float(motion@(pad-anchor)))<=0.:
                raise MotionClearanceError('The R1 pad path must increase separation from the wearer and R0 fold')
        return action,dict(plan,motion_phase=phase)
    axis,sign = directive['arm_axis'],directive['sign']
    if (kind!='arm' or directive['target']!=BLUE_TIP or not directive['wrist_target']['visible']
            or axis not in BLUE_ARM_AXES or type(sign) is not int or sign not in (-1,1)):
        raise ValueError('Select one visible, signed R1 arm action toward the same blue tip')
    linear = axis in ('lift','arm_extension')
    limit = .06 if linear else .035
    rate = scales['LIFT_RATE' if axis=='lift' else 'ARM_RATE' if linear else 'WRIST_RATE']
    sweep = 1.4*STEP_SECONDS*steps*rate*limit*(1. if linear else .35)
    margins = _clearance(geometry,obs)
    if any(margins[key]-sweep < CLEARANCE_FLOORS[key] for key in
           ('grasp_wearer_m','fingertip_wearer_m','fingertip_r0_m')):
        raise MotionClearanceError('The R1 arm sweep would enter its conservative wearer or R0 clearance')
    action = np.zeros((2,9),dtype=np.float32)
    action[1,named_actions.CHANNELS.index(axis)] = limit*sign
    return validate_action(action,steps),dict(purpose='blue_tip_arm',axis=axis,sign=sign,expected_grips=[True,False])
