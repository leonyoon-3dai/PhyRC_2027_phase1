"""Supported regrasp and V-neck positioning from a reviewed slot."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory
import time

import numpy as np

from participant.collection import atlas_forearm_draw as forearm, atlas_skills, named_actions
from participant.collection.atlas import CAMERAS
from participant.collection.boundary import validate_action
from participant.collection.codex_actor import ActorError
from participant.ops import atlas_branch_campaign as campaign
from participant.ops import atlas_gate_practice as gates, atlas_restore_practice as practice


CADENCE = 50
AUTONOMOUS_CADENCE = 40
R1_OUTWARD_VIEW_TRAVEL_MM = 25.
R1_OUTWARD_VIEW_MAX_PULSES = 5
R1_EXTENSION_SPEED = .055
R1_EXTENSION_LIMIT_M = .52
R1_PRE_CLOSE_EXTENSION_SPEED = .070
R1_PRE_CLOSE_TRANSITIONS = 20
VELOCITY_LIMIT = .12
GRASP_TEST_LIMIT = .06
BASE_AXES = named_actions.CHANNELS[:2]
GEOMETRY_VIEWS = frozenset(('overview', 'robot_0_head', 'robot_1_head'))
LANDMARK_PHASES = ('crown', 'neck_through', 'shoulders')
ORBIT_PHASES = ('left_shoulder_orbit','left_shoulder_extra')
CROWN_HANDOFF = 'r0_release_lift'
CROWN_CONTINUE = 'r0_crown_continue'
CROWN_RETREAT = 'r0_guide_r1_retreat'
CROWN_SHOULDER = 'r0_guide_r1_left_view'
REAR_GUIDE = 'r0_guide_over_rear'
WRIST_PROBE = 'r0_wrist_probe'
WRIST_CHECK = 'r0_wrist_probe_check'
ARM_LOWER = 'r0_arm_lower'
ARM_LOWER_CHECK = 'r0_arm_lower_check'
ARM_LOWER_LIMIT = .04
ADJUSTMENT_PHASES = (WRIST_PROBE, WRIST_CHECK, ARM_LOWER, ARM_LOWER_CHECK)
GUIDE_APPROACH = 'r0_approach_wearer'
GUIDE_TURN = 'r0_turn_arm_toward_rear'
GUIDE_LOWER = 'r0_lower_arm_and_wrist'
GUIDE_PHASES = (GUIDE_APPROACH, GUIDE_TURN, GUIDE_LOWER)
GUIDE_ORBIT = 'r0_clockwise_rear_orbit'
GUIDE_STRAIGHT_REAR = 'r0_straight_rear'
GUIDE_BASE_YAW_REAR = 'r0_base_yaw_rear'
BASE_YAW_CENTER_SLIP_LIMIT_MM = 5.
BASE_YAW_RETRY_COMMAND = .045
STRAIGHT_REAR_MAX_STEERING_RAD = .40
STRAIGHT_REAR_LINE_LIMIT_MM = 2.
STRAIGHT_REAR_LINE_TOLERANCE_MM = 1.
GUIDE_FORWARD_SLACKEN = 'r0_forward_slacken'
GUIDE_FIXED_REAR = 'r0_fixed_base_rear_arm'
GUIDE_RETRACT = 'r0_retract_toward_rear'
GUIDE_SETTLE = 'r0_autonomous_neutral'
R1_ORBIT_TRANSLATE = 'r1_orbit_view_translate'
R1_ORBIT_YAW = 'r1_orbit_view_yaw'
R1_ORBIT_PHASES = (R1_ORBIT_TRANSLATE,R1_ORBIT_YAW)
R1_VIEW_PAD_CLEARANCE_M = .30
R1_VIEW_GRIP_SEPARATION_M = .25
CROWN_ROOM_PHASES = (CROWN_RETREAT, CROWN_SHOULDER)
CROWN_LEAD_INSTRUCTIONS = {
    CROWN_HANDOFF: ('R0 already holds the yellow body hem. Verify cloth between its pads, slack for R1 to release, '
                    'and simultaneous clearance from the head, arms and chair in overview and a head camera. '
                    'Choose handoff to send all three commands in the same short pulse: keep the R0 jaw command zero '
                    'and lift R0 upward, open the R1 jaw with -1, and translate R1 away from the wearer on one base '
                    'axis. Only choose a listed outward sign when the actual wearer is visibly clear of that path. '
                    'Keep all remaining channels zero and landmark=false.'),
    CROWN_CONTINUE: ('Continue directly from the last settled lift with the same R0 hem grip. Use the visible '
                     'position and movement of the fabric against the wearer’s head, arms and shoulders to guide it '
                     'upward and over the head, then down toward the shoulders when the head is clear. If the previous '
                     'direction still has room and a different maneuver is not clearly needed, repeat its signed axis. '
                     'Start with a small positive R0 lift. Choose stop only for a visible support loss, dangerous '
                     'tension, or unavailable safe movement, and identify the specific obstruction. Choose confirm '
                     'only if the head and both hands emerge, each hand through its own sleeve, and the shirt has '
                     'settled around both shoulders.'),
    CROWN_RETREAT: ('While R0 continues guiding the garment with its existing grip, use one bounded outward '
                    'R1 base translation in the same move to make room around the wearer. R1 is already open. '
                    'Set exactly one of R1 base_forward or base_left nonzero and the other to zero. '
                    'Keep both gripper commands zero and both bases unrotated; no R1 arm or wrist changes. '
                    'Check clearance of both motions from the wearer, the chair, and the moving fabric. The R1 '
                    'wrist and body should finish clear of the garment and the route R0 needs around the head. '
                    'After at least one measured retreat, choose park_r1 with landmark=true only when the current '
                    'overview and head views show that clearance. With park_r1 keep the entire R1 row zero and '
                    'use the same short R0 move. Otherwise choose move with both R0 motion and R1 retreat. '
                    'Choose stop for lost support or an unsafe route and name what obstructs it.'),
    CROWN_SHOULDER: ('While R0 continues its existing grip and the last safe garment motion, move the already '
                      'open R1 base around the wearer toward the outside of their anatomical left shoulder. '
                      'Advance clockwise along the side with a little outward clearance from the wearer. For R1 '
                      'use the signed base_forward/base_left components with combined magnitude at most 0.12. '
                      'Keep both grippers unchanged, R1 arms and wrists parked, and both bases unrotated. '
                      'Check the work path from the head, arms, fabric and chair in the overview and both heads. '
                      'After measured lateral motion, choose park_r1 with landmark=true only if the actual '
                      'wearer-left shoulder or the side next to it is clearly visible in robot_1_head and the '
                      'open R1 is out of the R0 work path. Set the whole R1 row to zero, and keep moving R0. '
                      'Keep moving with both rows if R1 still needs to clear the view. Stop only if support is '
                      'lost or the safe route is unavailable; describe the actual obstruction.'),
    'crown': ('Keep the original R0 grip and guide the actual blue V-neck opening above and past the crown. '
              'Trace the collar seam in overview and a head camera. Use a small movement of the R0 arm or wrist '
              'that advances the collar without catching the face, head or arms. Confirm when that same opening '
              'is visibly above and past the crown.'),
    'neck_through': ('Keep the original R0 grip. Ease the same V-neck opening down so the head and neck emerge '
                     'and the chest stays inside. Confirm when head and neck are visibly through the actual collar.'),
    'shoulders': ('Guide the hem down with R0 and settle the garment over both shoulders. Confirm when the head '
                  'and neck remain out of the V-neck, both hands and wrists emerge from separate sleeves, and the '
                  'V-neck faces forward. Record the visible obstruction if you cannot safely make further progress.'),
}
STAGE_INSTRUCTIONS = {
    'orbit_release': ('Keep R0 completely still and visibly supporting its cloth. Open only the R1 jaw at '
                      'its current pose, with no other motion. Check clearance for opening the jaw in place '
                      'and set landmark=true if that local opening is clear. Shoulder visibility and the '
                      'subsequent base path are checked after the jaw opens.'),
    'left_shoulder_orbit': ('R1 is the working robot, with R0 completely stationary and both grips held. '
                            'In the fixed overview trace the wearer/chair center. Move R1 clockwise around the '
                            'wearer toward the anatomical left flank with slack and clearance from the head, arm '
                            'and chair. Use only one short base translation. Confirm only when the actual wearer-left '
                            'shoulder is clearly identifiable in the overview and R1 head view and side access '
                            'is clear. The blue garment or gripper housing does not identify the shoulder. '
                            'Use landmark=true for a verified clockwise move or a visible left shoulder on confirm.'),
    'left_shoulder_extra': ('The actual left shoulder has been identified. With R1 still open and R0 supporting '
                            'cloth and parked, take one more short base-only move on the same clockwise line '
                            'to make room for the side regrasp. Keep the shoulder and free side visible.'),
    'base_retreat': ('Keep both jaws closed and the other robot completely still. Inspect the wearer, chair and '
                     'hem slack. Move the working base a single small step along a suggested outward translation '
                     'only if it visibly increases room beside the wearer, with no arm, wrist, yaw or jaw motion. '
                     'Cite two geometry views and the anchor wrist; set landmark=true only if these views confirm '
                     'the outward direction, clearance and retained slack.'),
    'release': 'Open only the working jaw. First show the other closed pad visibly supporting the existing fold.',
    'position': ('While the working jaw is open, approach its own point just to its side of the center of the '
                 'yellow hem. The other working target is on the opposite side of the same center. Move one '
                 'short axis at a time. Close only when the intended yellow edge is visibly between the pads.'),
    'test_grasp': ('Perform a short confirmation translation on one base or arm axis up to 0.06, '
                   'with both grippers closed and the anchor stationary. Choose a clear line that gently '
                   'tests whether the working pad carries its intended near-center hem fold. No rotation.'),
    'confirm_grasp': ('Compare the last attached reference panel, from before the test pull, with the current '
                      'settled camera views. Confirm only if the same distinct near-center hem fold followed '
                      'the working pad, remained in its closed pads and the stationary anchor still bears '
                      'its cloth. A closed command or proximity alone is insufficient.'),
    'crown': ('Keep both new grips closed. Trace the opening bounded by the actual V-neck seam. Use one '
              'working robot at a time to guide it over the crown with visible space from the head, face, '
              'and chair. Confirm when that same opening is visibly above and past the crown.'),
    'neck_through': ('Keep both new grips closed. Guide the verified V-neck opening down around the neck '
                     'in short, clear motions. Confirm only when the head is visibly through the same collar.'),
    'shoulders': ('With the head through the same V-neck and both grips closed, settle the garment over '
                  'both shoulders without covering the face or changing openings. Confirm when both '
                  'shoulders bear the cloth and the V-neck stays on the front.'),
}


def _schema(fields):
    return {'type': 'object', 'additionalProperties': False, 'properties': fields, 'required': list(fields)}


def _enum(*choices):
    return {'type': 'string', 'enum': list(choices)}


def _views():
    return {'type': 'array', 'items': _enum(*CAMERAS)}


def _outward_unit(poses, robot):
    axis=poses[robot,:2]-poses[1-robot,:2]
    length=np.linalg.norm(axis)
    if not np.isfinite(length) or length<=.001:
        raise ValueError('Public base poses do not establish two distinct sides')
    return axis/length


def outward_base_directions(obs, robot):
    poses=np.asarray(obs['base_pose_world'],dtype=float)
    if poses.shape!=(2,7) or not np.isfinite(poses).all() or robot not in (0,1):
        raise ValueError('Invalid public base pose for the outward retreat')
    quat=poses[robot,3:]
    norm=np.linalg.norm(quat)
    if norm<=.001:
        raise ValueError('Invalid public base orientation')
    w,x,y,z=quat/norm
    horizontal=np.asarray(((1-2*(y*y+z*z),2*(x*y+w*z)),
                           (2*(x*y-w*z),1-2*(x*x+z*z))))
    projection=horizontal @ _outward_unit(poses,robot)
    return {axis:int(np.sign(value)) for axis,value in zip(BASE_AXES,projection,strict=True) if abs(value)>=.25}


def _shoulder_velocity_hint(geometry, obs):
    from participant.ops.atlas_overview_orbit import project_base_motion

    basis = [project_base_motion(geometry, obs, 1, direction) for direction in ((1,0),(0,1))]
    tangent = np.array([item['clockwise_projection'] + .25*item['radial_projection'] for item in basis])
    velocity = .10*tangent/np.linalg.norm(tangent)
    return dict(zip(BASE_AXES, velocity.round(3).tolist(), strict=True))


def _check_shoulder_motion(report, decision, obs, action):
    from participant.ops.atlas_overview_orbit import orbit_geometry, project_base_motion

    geometry = report.get('r1_shoulder_geometry')
    if geometry is None:
        marks = decision['overview_ground_marks']
        bases = [(marks[name]['u'],marks[name]['v']) for name in ('robot_0','robot_1')]
        if bases[1][0] >= bases[0][0]:
            raise ValueError('The initial left-side camera geometry requires R1 to the left of R0')
        wearer = (marks['wearer']['u'],marks['wearer']['v'])
        geometry = report['r1_shoulder_geometry'] = orbit_geometry(obs, bases, wearer)
    projection = project_base_motion(geometry, obs, 1, action[1,:2])
    if projection['clockwise_projection'] < .45 or projection['radial_projection'] < -1e-6:
        raise ValueError('Choose a clockwise left-side step with non-inward clearance around the wearer')
    return projection


def _rear_directions(geometry, obs):
    center = np.asarray(geometry['center_world_xy'],dtype=float)
    rear = np.asarray(geometry['rear_world_xy'],dtype=float)-center
    radial = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[0,:2]-center
    rear /= np.linalg.norm(rear)
    radial /= np.linalg.norm(radial)
    tangent = np.array([radial[1],-radial[0]])
    return rear, float(tangent @ rear)


def _rear_velocity_hint(geometry, obs):
    from participant.ops.atlas_overview_orbit import project_base_motion

    _, alignment = _rear_directions(geometry,obs)
    if abs(alignment) < .10:
        return {}
    sign = np.sign(alignment)
    basis = [project_base_motion(geometry,obs,0,direction) for direction in ((1,0),(0,1))]
    local = np.array([sign*p['clockwise_projection'] + .16*p['radial_projection'] for p in basis])
    velocity = .09*local/np.linalg.norm(local)
    return dict(zip(BASE_AXES,velocity.round(3).tolist(),strict=True))


def _fit_rear_geometry(obs, marks):
    from participant.ops.atlas_overview_orbit import orbit_geometry

    bases = [(marks[name]['u'],marks[name]['v']) for name in ('robot_0','robot_1')]
    if bases[1][0] >= bases[0][0]:
        raise ValueError('The initial camera geometry requires R1 to the left of R0')
    wearer = (marks['wearer']['u'],marks['wearer']['v'])
    rear = (marks['chair_rear']['u'],marks['chair_rear']['v'])
    return orbit_geometry(obs,bases,wearer,rear_pixel=rear)


def _rear_motion_geometry(report, decision, obs, action):
    from participant.ops.atlas_overview_orbit import project_base_motion

    geometry = report.get('r0_rear_geometry')
    if geometry is None:
        geometry = report['r0_rear_geometry'] = _fit_rear_geometry(obs,decision['overview_ground_marks'])
    rear, tangent_alignment = _rear_directions(geometry,obs)
    result = project_base_motion(geometry,obs,0,action[0,:2])
    motion = np.asarray(result['motion_world_xy'])
    rear_projection = float(motion @ rear / np.linalg.norm(motion))
    if (abs(tangent_alignment) < .10 or np.sign(tangent_alignment)*result['clockwise_projection'] < .50
            or result['radial_projection'] < -1e-6 or rear_projection <= 0):
        raise ValueError('The R0 base step must go around the chair toward its rear with outward clearance')
    return dict(result,rear_projection=rear_projection)


def _r0_world_pad(obs):
    base = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[0]
    local = np.asarray(obs['grasp_pose_base'],dtype=float).reshape(2,7)[0,:3]
    q = base[3:]/np.linalg.norm(base[3:])
    rotated = local + 2*np.cross(q[1:],np.cross(q[1:],local)+q[0]*local)
    return base[:3]+rotated


def _rear_yaw_projection(geometry, obs):
    rear,_ = _rear_directions(geometry,obs)
    base = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[0,:2]
    x,y = _r0_world_pad(obs)[:2]-base
    return float(np.array([-y,x]) @ rear)


def _measured_rear_motion(report, before, after):
    geometry = report['r0_rear_geometry']
    center = np.asarray(geometry['center_world_xy'],dtype=float)
    rear, _ = _rear_directions(geometry,before)
    start = np.asarray(before['base_pose_world'],dtype=float).reshape(2,7)[0,:2]-center
    end = np.asarray(after['base_pose_world'],dtype=float).reshape(2,7)[0,:2]-center
    pad = (_r0_world_pad(after)-_r0_world_pad(before))*1000
    return dict(rear_gain_mm=round(float((end-start) @ rear)*1000,3),
                radial_change_mm=round(float(np.linalg.norm(end)-np.linalg.norm(start))*1000,3),
                r0_pad_change_world_mm=pad.round(3).tolist())


def _plan_wrist_probe(folder, actor, obs, phase, steps, report, previous, *, matched_descent=False):
    compare = phase in (WRIST_CHECK, ARM_LOWER_CHECK)
    arm_lower = phase in (ARM_LOWER, ARM_LOWER_CHECK)
    choices = ('advance','stop') if compare else ('adjust','stop')
    fields = dict(purpose=_enum(*choices), worker={'type':'integer','minimum':0,'maximum':0},
                  steps={'type':'integer','minimum':steps,'maximum':steps}, action={},views=_views(),
                  support=_enum('anchor_only','lost','unclear'),route=_enum('clear','blocked','unclear'),
                  evidence={'type':'string'})
    schema = named_actions.response_schema(_schema(fields))
    for robot in named_actions.ROBOTS:
        for axis, prop in schema['properties']['action']['properties'][robot]['properties'].items():
            low = high = 0
            if phase == ARM_LOWER and robot == 'robot_0' and axis == 'lift':
                low = -ARM_LOWER_LIMIT
            elif phase == WRIST_PROBE and robot == 'robot_0' and axis in ('wrist_yaw','wrist_pitch'):
                low, high = -GRASP_TEST_LIMIT, GRASP_TEST_LIMIT
            prop.update(minimum=low, maximum=high)
    prompt = ('R1 remains open and stationary. R0 keeps the same yellow fabric fold in its pads. '
              'Use robot_0_wrist, overview and one head view for the held fold, fabric edge, head and arm clearance. ')
    if phase == ARM_LOWER_CHECK:
        drop = report['arm_lower_motion']['r0_pad_change_world_mm'][2]
        prompt += ('The last attachment is the view before lowering the arm. '
                   f'The measured change in world gripper height is {drop:+.2f} mm. Compare the settled views. '
                   'Choose advance if the original fold remains supported and the current head, arms and chair '
                   'leave a clear route for the next clothing movement. Use stop for cloth tension, contact, '
                   'support loss or an unclear route. The garment opening may be obscured. Keep all commands zero.')
    elif phase == ARM_LOWER:
        lift = f'exactly {-ARM_LOWER_LIMIT}' if matched_descent else f'magnitude at most {ARM_LOWER_LIMIT}'
        prompt += ('The operator asks to lower the whole R0 arm slightly. Choose adjust with one small negative '
                   f'R0 lift ({lift}), for exactly {steps} active transitions. Keep the wrist '
                   'angles, arm extension, both bases and both jaws fixed. Check the clear downward path from the '
                   'gripper and cloth to the wearer head and arms. Choose stop with all channels zero if that '
                   'downward path is blocked or the current cloth support cannot be verified.')
    elif compare:
        prompt += ('The last attachment is the before image. Compare it with the current settled views. '
                   'Choose advance only when the same fabric edge visibly follows toward the rear of the crown, '
                   'while the held fold and arm coverage are retained and the route is clear. Choose stop if the '
                   'cloth bunches, stays at the same place, moves the wrong way, or if the change cannot be judged. '
                   'A changed wrist angle by itself is not fabric progress. Keep all commands zero.')
    else:
        prompt += ('Choose one small R0 wrist pitch or yaw change to steer the held fabric toward the back of the '
                   'crown. Keep the base, lift, arm extension and both jaws steady. Choose adjust with exactly one '
                   f'signed wrist axis at most {GRASP_TEST_LIMIT} and {steps} active transitions, followed by settling. '
                   'Choose stop with all channels zero if the wrist path lacks clearance or support is uncertain.')
    prompt += ' Name the visible reason in a short Korean sentence. ' + named_actions.NAMED_DESCRIPTION
    if previous:
        prompt += '\nPrevious observation: ' + previous
    if feedback := report.get('operator_plan_feedback'):
        prompt += '\nLatest operator direction: ' + feedback['observation']
    with TemporaryDirectory(dir=folder) as temporary:
        public, images = gates.prepare_observation(obs,Path(temporary)/'current')
        if compare:
            motion = 'arm_lower_motion' if arm_lower else 'wrist_probe_motion'
            images.append(folder/report[motion]['frame'])
        return actor.invoke(prompt+'\nCurrent public observation: '+json.dumps(public,ensure_ascii=False),images,schema)


def _checked_wrist_probe(decision, phase, grips, steps):
    action = validate_action(named_actions.pack(decision['action']),decision['steps'])
    kind = decision['purpose']
    if type(decision['worker']) is not int or decision['worker'] != 0 or decision['steps'] != steps:
        raise ValueError('The wrist probe requires R0 at the exact action boundary')
    if kind == 'stop' and not np.any(action):
        return action
    views = set(decision['views'])
    if (grips != [True,False] or decision['support'] != 'anchor_only' or decision['route'] != 'clear'
            or not {'overview','robot_0_wrist'} <= views or not views <= set(CAMERAS)
            or len(views & GEOMETRY_VIEWS) < 2 or not decision['evidence'].strip()):
        raise ValueError('The wrist probe requires the existing R0 fold, open R1 and a clear camera-grounded route')
    wrist = action[0,5:7]
    if (phase == WRIST_PROBE and kind == 'adjust' and np.count_nonzero(action) == 1
            and 0 < np.max(np.abs(wrist)) <= GRASP_TEST_LIMIT+1e-7):
        return action
    if (phase == ARM_LOWER and kind == 'adjust' and np.count_nonzero(action) == 1
            and 0 < -action[0,3] <= ARM_LOWER_LIMIT+1e-7):
        return action
    if phase in (WRIST_CHECK, ARM_LOWER_CHECK) and kind == 'advance' and not np.any(action):
        return action
    raise ValueError('Use one bounded R0 adjustment axis and zero motion for the comparison')


def _r0_guidance_candidate(geometry, obs, phase):
    from participant.ops.atlas_overview_orbit import project_base_motion

    action = np.zeros((2,9))
    if phase == GUIDE_APPROACH:
        radial = np.array([project_base_motion(geometry,obs,0,v)['radial_projection'] for v in ((1,0),(0,1))])
        action[0,:2] = -.045*radial/np.linalg.norm(radial)
    elif phase == GUIDE_TURN:
        rear_per_radian = _rear_yaw_projection(geometry,obs)
        if abs(rear_per_radian) < .05:
            raise ValueError('The public R0 pose does not give a useful rearward direction for a small turn')
        action[0,2] = .02*np.sign(rear_per_radian)
    elif phase == GUIDE_LOWER:
        action[0,3] = -.03
        action[0,6] = .025
    else:
        raise ValueError('Unknown R0 guide movement')
    return action


def _plan_r0_guidance(folder, actor, obs, phase, steps, report, previous):
    action = _r0_guidance_candidate(report['r0_rear_geometry'],obs,phase)
    verification_images = []
    if phase == GUIDE_APPROACH and report.get('r0_verified_approach') is True:
        from participant.ops import atlas_verified_approach

        action, proof, verification_images = atlas_verified_approach.load(folder,report,obs,action,steps)
        report['verified_approach_evidence'] = proof
    fields = dict(purpose=_enum('move','stop','confirm') if phase == GUIDE_LOWER else _enum('move','stop'),
                  views=_views(),support=_enum('anchor_only','lost','unclear'),
                  route=_enum('clear','blocked','unclear'),evidence={'type':'string'})
    commands = {robot:dict(zip(named_actions.CHANNELS,row.tolist(),strict=True))
                for robot,row in zip(named_actions.ROBOTS,action,strict=True)}
    instruction = {
        GUIDE_APPROACH:'a very short R0 base translation toward the seated wearer. Check the R0 mast, extended arm, '
                       'held cloth and gripper path against the chair, head and arms before permitting it.',
        GUIDE_TURN:'a tiny turn of the R0 base in place that sweeps the extended arm toward the wearer rear. Check '
                   'the swept path of the arm, cloth and gripper against the head, arms, chair and parked R1.',
        GUIDE_LOWER:'a small R0 lift descent with a slight downward wrist pitch. Check that the held fold and '
                    'fabric have room below and that the motion feeds cloth around the head without catching.',
    }[phase]
    prompt = ('Review current public views before allowing '+instruction+' R1 is open and stationary. '
              'R0 keeps the existing yellow fold. Use R0 wrist, overview and a head view. Choose move only '
              'with visible cloth support and a clear route; choose stop for a specific obstruction, '
              'unsafe tension, uncertain clearance or lost support. Do not generate a different command. '
              'Answer with brief Korean evidence and the actual camera names. Candidate R0 normalized velocities: '
              + json.dumps({k:round(v,4) for k,v in commands['robot_0'].items() if v})
              + f'. Each of the {steps} active transitions lasts 0.05 simulation seconds, then the robot settles. '
                'The command values are dimensionless fractions of the actuator rates. Assess the short swept '
                'path of this pulse independently of whether the whole neck or opening is visible.')
    metadata = folder / 'rollout' / 'run_metadata.json'
    if metadata.is_file():
        rates = practice.read(metadata)['public_interface']['action_scales']
        duration_s = .05*steps
        if phase == GUIDE_APPROACH:
            travel_mm = 1000*np.linalg.norm(action[0,:2])*rates['BASE_LINEAR_RATE']*duration_s
            prompt += f' Nominal base translation for this pulse is {travel_mm:.2f} mm.'
        elif phase == GUIDE_TURN:
            yaw_deg = np.degrees(abs(action[0,2])*rates['BASE_ANGULAR_RATE']*duration_s)
            prompt += f' Nominal in-place base rotation is {yaw_deg:.3f} degrees.'
        else:
            lift_mm = 1000*abs(action[0,3])*rates['LIFT_RATE']*duration_s
            pitch_deg = np.degrees(abs(action[0,6])*rates['WRIST_RATE']*duration_s)
            prompt += f' Nominal lift descent is {lift_mm:.2f} mm with {pitch_deg:.3f} degrees of wrist pitch.'
    before = (report.get('last_r0_guidance_motion') or {})
    if phase == GUIDE_LOWER:
        prompt += (' Confirm only if the face and neck emerge and both arms are in separate sleeves with the cloth '
                   'settled at the shoulders. The shirt opening may be obscured during intermediate progress.')
    if phase == GUIDE_LOWER and before.get('phase') == GUIDE_LOWER:
        prompt += (' The last attached panel is before the last lowering. Continue only if the same visible fabric '
                   'moves usefully with safe slack; stop for repeated lowering that only bunches the cloth.')
    if previous:
        prompt += '\nPrevious observation: '+previous
    if note := report.get('operator_plan_feedback'):
        prompt += '\nLatest operator direction: '+note['observation']
    if verification_images:
        pulse = report['verified_approach_evidence']
        prompt += (
            ' The FIRST five images are the current five public camera views. The LAST three panels show the '
            'same-source isolated trial in this order: before the pulse, immediately after the exact two-transition '
            'pulse, and after two neutral settling transitions. The current and test reset poses were matched. '
            f'The test measured {-pulse["trial_radial_change_mm"]:.2f} mm toward the wearer. '
            'Treat these panels as direct evidence of the response to this exact short pulse. If they show the '
            'same retained yellow fold and no visible snag, compression, or slip, and the current views show '
            'no new obstruction or contact, choose move with route=clear for this single pulse. Do not demand '
            'a view of every part of the head under the garment. Use only current evidence for other movements.'
        )
    with TemporaryDirectory(dir=folder) as temporary:
        _, images = gates.prepare_observation(obs,Path(temporary)/'current')
        images.extend(verification_images)
        if phase == GUIDE_LOWER and before.get('phase') == GUIDE_LOWER:
            images.append(folder/before['frame'])
        result = actor.invoke(prompt,images,_schema(fields))
    decision = result['decision']
    if decision['purpose'] != 'move':
        commands = {r:dict.fromkeys(named_actions.CHANNELS,0.) for r in named_actions.ROBOTS}
    decision = dict(decision, action=commands,worker=0,steps=steps,
                    landmark=decision['purpose']=='confirm',command_basis='bounded_public_geometry')
    return dict(result,decision=decision)


def _checked_r0_guidance(report, decision, obs, phase, grips, steps):
    action = validate_action(named_actions.pack(decision['action']),decision['steps'])
    if type(decision['worker']) is not int or decision['worker'] != 0 or decision['steps'] != steps:
        raise ValueError('R0 guidance requires the exact action boundary')
    if decision['purpose']=='stop' and not np.any(action):
        return action
    views = set(decision['views'])
    if (grips != [True,False] or decision['support'] != 'anchor_only' or decision['route'] != 'clear'
            or not {'overview','robot_0_wrist'} <= views or not views <= set(CAMERAS)
            or len(views & GEOMETRY_VIEWS) < 2 or not decision['evidence'].strip()):
        raise ValueError('R0 guidance requires the original fold, open R1 and current camera clearance')
    if phase==GUIDE_LOWER and decision['purpose']=='confirm' and not np.any(action):
        return action
    if phase == GUIDE_APPROACH and report.get('r0_verified_approach') is True:
        expected = np.asarray(report['verified_approach_evidence']['command'],dtype=np.float32)
    else:
        expected = _r0_guidance_candidate(report['r0_rear_geometry'],obs,phase)
    if decision['purpose']=='move' and np.allclose(action,expected,rtol=1e-6,atol=1e-8):
        return action
    raise ValueError('R0 guidance requires its bounded phase command')


def _measure_r0_guidance(report, phase, obs, settled):
    geometry = report['r0_rear_geometry']
    motion = _measured_rear_motion(report,obs,settled)
    if phase == GUIDE_APPROACH:
        verified = motion['radial_change_mm'] < -.15
    elif phase == GUIDE_TURN:
        rear,_ = _rear_directions(geometry,obs)
        pad_rear = float(np.asarray(motion['r0_pad_change_world_mm'][:2]) @ rear)
        motion['r0_pad_rear_gain_mm'] = round(pad_rear,3)
        verified = pad_rear > .15
    else:
        before,after = (np.asarray(v['joint_position']).reshape(2,13)[0] for v in (obs,settled))
        lift_mm = float((after[3]-before[3])*1000)
        rotation = atlas_skills.measured_rotation(obs,settled)['grasp_pose_base'][0]
        motion.update(r0_lift_change_mm=round(lift_mm,3),r0_pad_rotation_deg=round(float(np.degrees(rotation)),3))
        verified = lift_mm < -.15 and motion['r0_pad_change_world_mm'][2] < -.15 and motion['r0_pad_rotation_deg'] > .05
    return dict(motion,verified_direction=verified)


def _plan_rear_guide(folder, actor, obs, steps, report, previous):
    moved = bool(report.get('r0_rear_moves'))
    geometry = report.get('r0_rear_geometry')
    kinds = ('move','adjust','confirm','stop') if moved else ('move','stop')
    fields = dict(purpose=_enum(*kinds),worker={'type':'integer','minimum':0,'maximum':0},
                  steps={'type':'integer','minimum':steps,'maximum':steps},action={},views=_views(),
                  support=_enum('anchor_only','lost','unclear'),route=_enum('clear','blocked','unclear'),
                  landmark={'type':'boolean'},evidence={'type':'string'},prediction={'type':'string'})
    if geometry is None:
        point = _schema({key:{'type':'integer','minimum':0,'maximum':255} for key in ('u','v')})
        fields['overview_ground_marks'] = _schema(dict(robot_0=point,robot_1=point,wearer=point,chair_rear=point))
    schema = named_actions.response_schema(_schema(fields))
    for robot in named_actions.ROBOTS:
        for axis, prop in schema['properties']['action']['properties'][robot]['properties'].items():
            bound = 0.
            if robot == 'robot_0' and axis in named_actions.CHANNELS[:2]:
                bound = VELOCITY_LIMIT
            elif robot == 'robot_0' and axis in named_actions.CHANNELS[3:-1]:
                bound = GRASP_TEST_LIMIT
            prop.update(minimum=-bound,maximum=bound)

    prompt = (f'G5 R0 rear guide, local step {report["acknowledged_steps"]}. R1 stays completely stationary '
              'with its jaw open. Verify in R0 wrist that the original yellow-hem fold stays between the closed '
              'R0 pads. Keep both gripper channels zero. In overview and a useful head view inspect the actual '
              'chair back, rear floor corridor, wearer head and arms, R1 and the R0 arm reach. Take a small sideways '
              'R0 base step around the outside of the chair toward the wearer rear, with no base yaw and no motion '
              'of R1. Combined R0 planar velocity magnitude is at most 0.12. Aim to move the held fabric above and '
              'across the crown, then behind the head. Compare same-fold movement and retained cloth on each arm. '
              'On the first move keep arm and wrist steady. After measured rear progress, use at most one small '
              'R0 arm or wrist axis for compensation, alone as adjust or with move. Donor lift and extension targets '
              'were already near maximum. Use current height first and judge the fabric position, clearance and '
              'support. When the fabric reaches the far side of the head, use a small downward adjustment if clear. '
              'If a garment opening is obscured, use visible fabric-to-head motion and available clearance. '
              'Confirm completion only when the face and neck emerge and both arms are in separate sleeves with '
              'the cloth settled at the shoulders. Stop only for a real obstruction, slip, unsafe tension or loss '
              'of a clear route; name the actual issue. Cite overview, robot_0_wrist and at least one head view. '
              f'Use exactly {steps} active transitions and expect two neutral settling transitions. Confirm and stop '
              'are stationary. Give concise Korean evidence and prediction. ' + named_actions.NAMED_DESCRIPTION)
    if geometry is None:
        prompt += ('\nOn the 256 by 256 overview image 0, mark the two chassis footprint centers, the wearer floor '
                   'projection under the pelvis, and the floor point just behind the chair back in the anatomical '
                   'rear direction. Use floor coordinates. R0 is on the right of R1 in this image.')
    elif hint := _rear_velocity_hint(geometry,obs):
        prompt += ('\nNumerical R0 base candidate toward the marked rear with slightly outward clearance: '
                   + json.dumps(hint) + '. Use it only when the current view supports its path.')
    if previous:
        prompt += '\nRecent observation: ' + previous
    if guidance := report.get('operator_guidance'):
        prompt += '\nOperator direction: ' + guidance
    if note := report.get('operator_plan_feedback'):
        prompt += '\nLatest operator feedback for this frame: ' + note['observation']
    with TemporaryDirectory(dir=folder) as temporary:
        public, images = gates.prepare_observation(obs,Path(temporary)/'current')
        return actor.invoke(prompt+'\nCurrent public observation: '+json.dumps(public,ensure_ascii=False),images,schema)


def _checked_rear_guide(report, decision, obs, grips, steps):
    action = validate_action(named_actions.pack(decision['action']),decision['steps'])
    kind = decision['purpose']
    if (type(decision['worker']) is not int or decision['worker'] != 0 or decision['steps'] != steps
            or np.any(action[1]) or action[0,2] != 0 or action[0,-1] != 0):
        raise ValueError('Rear guidance keeps R1, R0 base yaw and both jaws unchanged')
    if kind == 'stop' and not np.any(action):
        return action, None
    views = set(decision['views'])
    if (grips != [True,False] or decision['support'] != 'anchor_only' or decision['route'] != 'clear'
            or not {'overview','robot_0_wrist'} <= views or not views <= set(CAMERAS)
            or len(views & GEOMETRY_VIEWS) < 2 or not decision['evidence'].strip()):
        raise ValueError('Rear guidance requires the original R0 grip and a clear camera-grounded rear route')
    moved = bool(report.get('r0_rear_moves'))
    arm = action[0,3:-1]
    count = np.count_nonzero(arm)
    if count > int(moved) or np.max(np.abs(arm)) > GRASP_TEST_LIMIT+1e-7:
        raise ValueError('Rear guidance starts with a steady arm and permits one small corrective arm axis afterward')
    base_speed = np.linalg.norm(action[0,:2])
    if kind == 'move' and 0 < base_speed <= VELOCITY_LIMIT+1e-7:
        return action, _rear_motion_geometry(report,decision,obs,action)
    if moved and base_speed == 0:
        if kind == 'adjust' and count == 1 or kind == 'confirm' and decision['landmark'] is True and count == 0:
            return action, None
    raise ValueError('Rear guidance requires a bounded base step, a clear single-axis adjustment or completion')


def _plan_crown_lead(folder, actor, obs, phase, steps, report, previous):
    handoff = phase == CROWN_HANDOFF
    room = phase in CROWN_ROOM_PHASES
    shoulder = phase == CROWN_SHOULDER
    continuing = phase == CROWN_CONTINUE or room
    verify_lift = phase == 'crown' and 'crown_handoff_verified' not in report
    if handoff:
        choices = ('handoff', 'stop')
    elif room:
        moved = report.get('r1_shoulder_moves') if shoulder else report.get('r1_retreat_pulses')
        choices = ('move', 'park_r1', 'stop') if moved else ('move', 'stop')
    else:
        choices = ('move', 'confirm', 'stop')
    fields = dict(
        purpose=_enum(*choices), worker={'type':'integer','minimum':0,'maximum':0},
        steps={'type':'integer','minimum':steps,'maximum':steps}, action={}, views=_views(),
        support=_enum('both','anchor_only','lost','unclear'), route=_enum('clear','blocked','unclear'),
        landmark={'type':'boolean'}, evidence={'type':'string'}, prediction={'type':'string'})
    if not continuing:
        fields['collar_followed'] = {'type':'boolean'}
    if shoulder and not report.get('r1_shoulder_geometry'):
        point = _schema({key:{'type':'integer','minimum':0,'maximum':255} for key in ('u','v')})
        fields['overview_ground_marks'] = _schema(dict(robot_0=point, robot_1=point, wearer=point))
    schema = named_actions.response_schema(_schema(fields))
    outward = outward_base_directions(obs, 1) if phase in (CROWN_HANDOFF, CROWN_RETREAT) else {}
    for index, robot in enumerate(named_actions.ROBOTS):
        channels = schema['properties']['action']['properties'][robot]['properties']
        for axis, channel in channels.items():
            low = high = 0
            if handoff and index == 0 and axis == 'lift':
                high = VELOCITY_LIMIT
            elif handoff and index == 1 and axis == 'gripper':
                low = -1
            elif (handoff or room) and index == 1 and axis in outward:
                value = outward[axis]*VELOCITY_LIMIT
                low, high = min(0, value), max(0, value)
            elif shoulder and index == 1 and axis in BASE_AXES:
                low, high = -VELOCITY_LIMIT, VELOCITY_LIMIT
            elif not handoff and index == 0 and axis in named_actions.CHANNELS[3:-1]:
                low, high = -VELOCITY_LIMIT, VELOCITY_LIMIT
            channel.update(minimum=low, maximum=high)

    instruction = CROWN_LEAD_INSTRUCTIONS[phase]
    if shoulder:
        instruction += (' Cite both wrists, the overview and both head cameras. Keep the R0 base parked '
                        'and use exactly one R0 arm or wrist axis with support=anchor_only. The working direction '
                        'is around the floor projection of the wearer, not directly toward the wearer.')
        motion = report['source_r0_motion']
        instruction += f' The donor R0 axis was {motion["axis"]} {float(motion["amount"]):+.3f}.'
        geometry = report.get('r1_shoulder_geometry')
        if geometry:
            guess = _shoulder_velocity_hint(geometry, obs)
            instruction += (f' The measured clockwise motion totals {report.get("r1_shoulder_clockwise_mm",0):.1f} mm. '
                            'A public-pose clockwise and slightly outward R1 command is '+json.dumps(guess)+
                            '. Use it only if the actual path is clear in the cameras.')
        else:
            instruction += (' In the 256 by 256 overview (image 0), mark each chassis footprint center and '
                            'the wearer center projected onto the floor below the pelvis by the chair. '
                            'Use the chassis floor centers, not the arms or top housings. R1 starts on image left.')
    elif handoff or room:
        instruction += (' The candidate outward robot_1 base signs from current localization are '
                        + json.dumps(outward) + '. Cite both wrists, overview and at least one head camera.')
        if room:
            instruction += (' Keep the R0 base parked and use exactly one R0 arm or wrist axis. Begin with '
                            'the existing positive R0 lift if its path is clear. Report support=anchor_only '
                            'only when the same cloth stays between the R0 pads. Measured signed R1 outward '
                            f'travel since this run started is {report.get("r1_retreat_mm",0):.1f} mm.')
    else:
        instruction += (' R1 stays parked and open with all channels zero. Keep the R0 base parked, preserve '
                        'its existing grip with gripper zero, and use exactly one R0 arm or wrist axis per move. '
                        'Cite robot_0_wrist, overview and at least one head view. Report support=anchor_only when '
                        'the same cloth is physically supported in the R0 pads.')
    if verify_lift:
        instruction += (' The last attached image shows the settled start just before release and lift. Set '
                        'collar_followed=true only if comparison shows the actual blue collar moved toward the '
                        'crown, the same fold stayed in the R0 pads, and cloth stayed on both arms. If cloth '
                        'bunched or only the yellow hem moved, stop and describe the observation.')
    elif not continuing:
        instruction += ' Set collar_followed=false when the initial comparison is not requested.'
    focus = ('Check cloth grip and clearance. Continue safely when the shape of an opening is obscured.' if continuing
             else 'The yellow trim is the shirt body hem. Track the blue V-neck as the head opening.')
    prompt = (f'G5 R0 crown lead, step {report["acknowledged_steps"]}, stage {phase}. ' + focus + ' Use only '
              'current public geometry and actual cloth support. The official demonstration informs the role '
              'handoff; local camera evidence determines the maneuver. '
              + instruction + f' Use exactly {steps} physical transitions followed by two neutral transitions. '
              f'Limit each moving velocity to {VELOCITY_LIMIT}. Confirm or stop uses all zero channels and '
              'does not advance simulation. Use landmark=true only for visible completion or verified R1 parking. '
              'Give concise Korean evidence and prediction.\n' + named_actions.NAMED_DESCRIPTION)
    if previous:
        prompt += '\nPrevious observation: ' + previous
    if report.get('operator_guidance'):
        prompt += '\nOperator guidance to check in current images: ' + report['operator_guidance']
    if report.get('operator_plan_feedback'):
        prompt += '\nLatest operator feedback for this run: ' + report['operator_plan_feedback']['observation']
    with TemporaryDirectory(dir=folder) as temporary:
        public, images = gates.prepare_observation(obs, Path(temporary) / 'current')
        if verify_lift:
            images.append(folder / 'frames' / '000000.jpg')
        return actor.invoke(prompt + '\nCurrent public observation: ' + json.dumps(public, ensure_ascii=False),
                            images, schema)


def _checked_crown_lead(decision, phase, grips, steps, outward, *, verify_lift=False, retreat_moved=False):
    action = validate_action(named_actions.pack(decision['action']), decision['steps'])
    kind = decision['purpose']
    if type(decision['worker']) is not int or decision['worker'] != 0 or decision['steps'] != steps:
        raise ValueError('G5 requires the R0 lead and the exact action boundary')
    if kind == 'stop' and not np.any(action):
        return action
    views = set(decision['views'])
    if (not {'overview','robot_0_wrist'} <= views or not views <= set(CAMERAS)
            or len(views & GEOMETRY_VIEWS) < 2 or decision['route'] != 'clear'
            or not decision['evidence'].strip()):
        raise ValueError('G5 requires the R0 support view and two clear geometry views')
    if phase == CROWN_HANDOFF:
        base_axis = np.flatnonzero(action[1,:2])
        if (kind == 'handoff' and grips == [True,True] and decision['support'] == 'both'
                and 'robot_1_wrist' in views and 0 < action[0,3] <= VELOCITY_LIMIT+1e-7
                and np.count_nonzero(action[0]) == 1 and action[1,-1] == -1
                and not np.any(action[1,2:-1]) and len(base_axis) == 1):
            axis = int(base_axis[0])
            if 0 < action[1,axis]*outward.get(BASE_AXES[axis],0) <= VELOCITY_LIMIT+1e-7:
                return action
        raise ValueError('G5 handoff requires bounded R0 lift, R1 opening and a signed outward base pulse')
    if (grips != [True,False] or decision['support'] != 'anchor_only'
            or np.any(action[0,:3]) or action[0,-1] != 0):
        raise ValueError('G5 crown motion requires the existing R0 grip and open R1')
    arm_motion = (np.count_nonzero(action[0,3:-1]) == 1
                  and np.max(np.abs(action[0,3:-1])) <= VELOCITY_LIMIT+1e-7)
    if phase in CROWN_ROOM_PHASES:
        required = {'robot_1_wrist','robot_0_head','robot_1_head'} if phase == CROWN_SHOULDER else {'robot_1_wrist'}
        if (required <= views and arm_motion and kind == 'park_r1'
                and retreat_moved and decision['landmark'] is True and not np.any(action[1])):
            return action
        base_axis = np.flatnonzero(action[1,:2])
        if required <= views and arm_motion and kind == 'move' and not np.any(action[1,2:]):
            if phase == CROWN_SHOULDER and 0 < np.linalg.norm(action[1,:2]) <= VELOCITY_LIMIT+1e-7:
                return action
            if phase == CROWN_RETREAT and len(base_axis) == 1:
                axis = int(base_axis[0])
                if 0 < action[1,axis]*outward.get(BASE_AXES[axis],0) <= VELOCITY_LIMIT+1e-7:
                    return action
        raise ValueError('G5 clearance needs simultaneous R0 motion and an open R1 outward move, or verified parking')
    if np.any(action[1]):
        raise ValueError('R1 must stay parked once it clears the R0 route')
    if verify_lift and decision['collar_followed'] is not True:
        raise ValueError('The collar following the initial lift is unconfirmed')
    if kind == 'confirm' and decision['landmark'] is True and not np.any(action):
        return action
    if kind == 'move' and arm_motion:
        return action
    raise ValueError('G5 requires a bounded single R0 arm axis or a verified stationary landmark')


def _plan(folder, actor, obs, phase, worker, steps, report, previous, grasp_test_start, *, retreat_start=None):
    choices = {
        'orbit_release': ('release',),
        'base_retreat': ('move',),
        'left_shoulder_orbit': ('move','confirm') if report.get('left_shoulder_moves') else ('move',),
        'left_shoulder_extra': ('move',),
        'release': ('release',),
        'position': ('move', 'close'),
        'test_grasp': ('move',),
        'confirm_grasp': ('confirm',),
    }.get(phase, ('move', 'confirm'))
    schema = named_actions.response_schema(_schema(dict(
        purpose=_enum(*choices, 'stop'), worker={'type': 'integer', 'minimum': 0, 'maximum': 1},
        steps={'type': 'integer', 'minimum': steps, 'maximum': steps}, action={}, views=_views(),
        support=_enum('both', 'anchor_only', 'lost', 'unclear'),
        route=_enum('clear', 'blocked', 'unclear'), landmark={'type': 'boolean'},
        evidence={'type': 'string'}, prediction={'type': 'string'})))
    if worker is not None:
        schema['properties']['worker'].update(minimum=worker, maximum=worker)
    side_regrasp=report.get('outward_side_regrasp') is True
    open_orbit=report.get('open_gripper_orbit') is True
    orbit=phase in ORBIT_PHASES
    fixed_direction=report.get('source_orbit_command') if orbit and open_orbit else None
    if side_regrasp:
        directions=outward_base_directions(obs,worker) if phase=='base_retreat' else {}
        for index,robot in enumerate(named_actions.ROBOTS):
            channels=schema['properties']['action']['properties'][robot]['properties']
            for axis in named_actions.CHANNELS:
                if orbit and index==worker and axis in BASE_AXES:
                    if fixed_direction:
                        sign=fixed_direction['sign'] if fixed_direction['axis']==axis else 0
                        channels[axis].update(minimum=min(0,sign*VELOCITY_LIMIT),maximum=max(0,sign*VELOCITY_LIMIT))
                    else:
                        channels[axis].update(minimum=-VELOCITY_LIMIT,maximum=VELOCITY_LIMIT)
                elif orbit or phase=='base_retreat' or axis in named_actions.CHANNELS[:3]:
                    sign=directions.get(axis,0) if index==worker else 0
                    channels[axis].update(minimum=min(0,sign*VELOCITY_LIMIT),maximum=max(0,sign*VELOCITY_LIMIT))
    if orbit and not report.get('left_shoulder_orbit_geometry'):
        point=_schema({key:{'type':'integer','minimum':0,'maximum':255} for key in ('u','v')})
        marks=_schema(dict(robot_0=point,robot_1=point,wearer=point))
        schema['properties']['overview_ground_marks']=marks
        schema['required'].append('overview_ground_marks')
    velocity_limit = GRASP_TEST_LIMIT if phase == 'test_grasp' else VELOCITY_LIMIT
    stage=STAGE_INSTRUCTIONS[phase]
    if open_orbit and phase=='left_shoulder_orbit':
        stage=stage.replace('both grips held','R0 visibly holding the cloth while R1 stays open')
    if phase=='orbit_release' and (report.get('source_check') or {}).get('verdict')=='anchor_retained':
        stage+=(' The independent restore check verified the R0 anchor and found R1 may be empty. '
                'It is valid to report anchor_only at this opening step, even if the R1 jaw command is still closed.')
    prompt = (
        f'G4 current step {report["acknowledged_steps"]}, stage {phase}. The operator observed cloth '
        'at both elbows in the donor images. Treat that as the plan starting point and inspect current '
        'geometry. Use wrist cameras to prove cloth held between pads and overview/head cameras for the '
        'yellow hem center, true V-neck seam and clearance. Always name the anchor wrist camera and a '
        'geometry camera. Cite both wrist views when closing, testing or confirming a new grip. From the crown '
        'stage onward use two geometry views. Describe the visible anchor, working pad and landmark '
        'briefly. Choose support=anchor_only only while the working jaw is open. Stop if any required '
        'support or clearance is unconfirmed. '
        + stage
        + f' The action reserves exactly {steps} physical transitions then two neutral transitions. '
          'For release and close use only the working gripper at -1 or +1. For move use exactly one '
        + f'working velocity axis up to {velocity_limit} magnitude and gripper zero. All channels on the other '
          'robot are zero. For confirm or stop echo the reserved count and set both rows to zero. '
          'Those decisions do not advance the simulator. Set landmark=true for close only '
          'if the pad straddles its intended cloth edge, and for confirm only if the stage is visually '
          'established in the current frame. Give Korean evidence and a brief prediction. '
        + (f' Working robot is robot_{worker}, on the wearer {"left" if worker else "right"}.'
           if worker is not None else ' Choose one working robot and keep the other stationary.')
        + '\n' + named_actions.NAMED_DESCRIPTION)
    if previous:
        prompt += '\nPrevious settled observation or prediction: ' + previous
    if orbit:
        prompt += ('\nThe overview is camera image 0. For clockwise movement, use the radial line from the wearer '
                   'to the working base in this image and move tangentially clockwise without closing the gap. '
                   'Name overview and robot_1_head. On the first move, mark u,v pixels in this 256-by-256 overview '
                   'for the floor projection of each robot chassis center and the wearer center under the pelvis at '
                   'the chair, estimated from its visible supports. Mark the floor projection of the chassis '
                   'center, not its top or the arm. Pixel origin is upper left. R1 starts on the screen left '
                   'of R0 in these saved views. Check the identity of each chassis before marking it.')
        if report.get('left_shoulder_orbit_geometry'):
            options=_clockwise_axis_options(report['left_shoulder_orbit_geometry'],obs)
            if fixed_direction:
                options=[direction for direction in options if direction==fixed_direction]
            prompt += (' Previously measured ground center in world XY meters: '+
                       json.dumps(report['left_shoulder_orbit_geometry']['center_world_xy'])+
                       '. The signed base candidates that pass the current public geometry check are '+
                       json.dumps(options)+'. Choose only a camera-supported candidate with slack and clearance.')
        if open_orbit:
            prompt += (' R1 remains open with zero gripper command; confirm cloth in the parked R0 pads. '
                       'Follow the recorded signed axis. Do not apply a hand or arm motion while orbiting.')
    elif side_regrasp and phase=='base_retreat':
        prompt += '\nCandidate robot-local outward signs from the public pose: '+json.dumps(directions)
    elif side_regrasp:
        prompt += '\nKeep the base parked. Use only the arm, wrist and gripper from this side.'
        if phase=='release':
            prompt += (' Compare the attached before-retreat panel with the current views. Cite two geometry views '
                       'and set landmark=true only if the retreat gave room for a side approach and the anchor is still holding.')
    if report.get('operator_guidance'):
        prompt += '\nOperator guidance to check in the current images: ' + report['operator_guidance']
    with TemporaryDirectory(dir=folder) as temporary:
        public, images = gates.prepare_observation(obs, Path(temporary) / 'current')
        if phase == 'confirm_grasp':
            images.append(folder / 'frames' / f'{grasp_test_start:06d}.jpg')
        elif phase=='release' and side_regrasp and retreat_start is not None:
            images.append(folder/'frames'/f'{retreat_start:06d}.jpg')
        return actor.invoke(prompt + '\nCurrent public observation: ' + json.dumps(public, ensure_ascii=False),
                            images, schema)


def _checked_plan(decision, phase, worker, grips, steps, *, side_regrasp=False, retreat_directions=None,
                  open_orbit=False,initial_anchor_only=False):
    action = validate_action(named_actions.pack(decision['action']), decision['steps'])
    robot, kind = decision['worker'], decision['purpose']
    if type(robot) is not int or robot not in (0, 1) or (worker is not None and robot != worker):
        raise ValueError('Unexpected working robot')
    if decision['steps'] != steps or np.any(action[1-robot]):
        raise ValueError('Decision changed the requested boundary or moved the anchor robot')
    if kind == 'stop' and not np.any(action):
        return action
    views = set(decision['views'])
    if (not views <= set(CAMERAS) or not views & GEOMETRY_VIEWS or f'robot_{1-robot}_wrist' not in views
            or phase in LANDMARK_PHASES and len(views & GEOMETRY_VIEWS) < 2
            or not grips[1-robot] or not decision['evidence'].strip()):
        raise ValueError('Current anchor needs wrist and geometry evidence')
    expected_support = 'both' if grips[robot] else 'anchor_only'
    supported=(decision['support']==expected_support or phase=='orbit_release' and open_orbit
               and initial_anchor_only and decision['support']=='anchor_only')
    if not supported or decision['route'] != 'clear':
        raise ValueError('Current support or clearance is unconfirmed')
    if side_regrasp and phase not in ('base_retreat',*ORBIT_PHASES) and np.any(action[:,:3]):
        raise ValueError('The bases must stay parked after the outward retreat')
    if phase=='orbit_release':
        if (open_orbit and robot==1 and kind=='release' and all(grips) and decision['landmark'] is True
                and np.count_nonzero(action[robot])==1 and action[robot,-1]==-1):
            return action
        raise ValueError('Opening before the orbit needs both grips closed and a stationary supported R0')
    if phase in ORBIT_PHASES:
        active=np.flatnonzero(action[robot])
        expected_grips=[True,False] if open_orbit else [True,True]
        if (not side_regrasp or robot!=1 or list(grips)!=expected_grips or not {'overview','robot_1_head'}<=views
                or decision['landmark'] is not True):
            raise ValueError('Left orbit needs the designated grip state, overview and left head evidence')
        if kind=='confirm' and phase=='left_shoulder_orbit' and not np.any(action):
            return action
        if (kind=='move' and len(active)==1 and active[0]<len(BASE_AXES)
                and abs(action[robot,active[0]])<=VELOCITY_LIMIT+1e-7):
            return action
        raise ValueError('Clockwise orbit requires one bounded base axis and parked arms and jaws')
    if phase=='base_retreat':
        active=np.flatnonzero(action[robot])
        if (side_regrasp and kind=='move' and all(grips) and len(views & GEOMETRY_VIEWS)>=2
                and decision['landmark'] is True and len(active)==1 and active[0]<len(BASE_AXES)):
            channel=active[0]
            sign=(retreat_directions or {}).get(BASE_AXES[channel],0)
            if 0<sign*float(action[robot,channel])<=VELOCITY_LIMIT+1e-7:
                return action
        raise ValueError('Retreat needs a verified outward axis, two geometry views and both grips closed')
    if kind == 'release' and phase == 'release' and grips[robot] and action[robot, -1] == -1:
        if not np.any(action[robot, :-1]) and (
                not side_regrasp or decision['landmark'] is True and len(views & GEOMETRY_VIEWS)>=2):
            return action
    elif kind == 'close' and phase == 'position' and not grips[robot] and action[robot, -1] == 1:
        if decision['landmark'] is True and f'robot_{robot}_wrist' in views and not np.any(action[robot, :-1]):
            return action
    elif kind == 'move' and phase == 'test_grasp' and grips[robot]:
        axes = np.flatnonzero(action[robot])
        if (len(axes) == 1 and named_actions.CHANNELS[axes[0]] in forearm.AXES
                and abs(action[robot, axes[0]]) <= GRASP_TEST_LIMIT + 1e-7 and f'robot_{robot}_wrist' in views):
            return action
    elif kind == 'move' and (phase == 'position' and not grips[robot] or phase in LANDMARK_PHASES and grips[robot]):
        if (action[robot, -1] == 0 and np.count_nonzero(action[robot, :-1]) == 1
                and np.max(np.abs(action[robot, :-1])) <= VELOCITY_LIMIT + 1e-7):
            return action
    elif kind == 'confirm' and (phase == 'confirm_grasp' or phase in LANDMARK_PHASES):
        if (grips[robot] and decision['landmark'] is True and not np.any(action)
                and (phase != 'confirm_grasp' or f'robot_{robot}_wrist' in views)):
            return action
    raise ValueError('Decision did not establish the required stage or command')


def _record_clearance(report, item, obs):
    decision=item['decision']
    robot=decision['worker']
    step=item['start_step']
    record=dict(robot=robot,phase=item['phase'],step=step,frame=f'frames/{step:06d}.jpg',
                observed_at=practice.now(),views=decision['views'],route=decision['route'],
                evidence=decision['evidence'],grippers_closed=atlas_skills.closed_grips(obs),
                working_base_xy_m=np.asarray(obs['base_pose_world'])[robot,:2].tolist())
    report.setdefault('clearance_checks',[]).append(record)
    item['clearance_check']=record
    return record


def _orbit_command(report, decision, obs, action):
    from participant.ops.atlas_overview_orbit import evaluate_orbit_motion, orbit_geometry

    geometry=report.get('left_shoulder_orbit_geometry')
    if geometry is None:
        marks=decision['overview_ground_marks']
        bases=[tuple(marks[name][key] for key in ('u','v')) for name in ('robot_0','robot_1')]
        if bases[1][0]>=bases[0][0]:
            raise ValueError('The initial overview must identify R1 on the screen left of the stationary robot')
        wearer=tuple(marks['wearer'][key] for key in ('u','v'))
        geometry=report['left_shoulder_orbit_geometry']=orbit_geometry(obs,bases,wearer)
    if report.get('open_gripper_orbit'):
        index=int(np.flatnonzero(action[1,:2])[0])
        signed_axis=dict(axis=BASE_AXES[index],sign=int(np.sign(action[1,index])))
        if signed_axis!=report['source_orbit_command']:
            raise ValueError('Open-gripper orbit requires the inherited signed base axis')
    return evaluate_orbit_motion(geometry,obs,1,action)


def _clockwise_axis_options(geometry,obs):
    from participant.ops.atlas_overview_orbit import evaluate_orbit_motion

    candidates=[]
    for index,axis in enumerate(BASE_AXES):
        for sign in (-1,1):
            action=np.zeros((2,9))
            action[1,index]=.06*sign
            try:
                evaluate_orbit_motion(geometry,obs,1,action)
            except ValueError:
                continue
            candidates.append(dict(axis=axis,sign=sign))
    return candidates


def _observed_orbit(geometry, before, after):
    center=np.asarray(geometry['center_world_xy'],dtype=float)
    first=np.asarray(before['base_pose_world'],dtype=float)[1,:2]-center
    last=np.asarray(after['base_pose_world'],dtype=float)[1,:2]-center
    cross=first[0]*last[1]-first[1]*last[0]
    radial_mm=1000*(np.linalg.norm(last)-np.linalg.norm(first))
    angle=np.arctan2(-cross,float(first @ last))
    clockwise_mm=angle*np.linalg.norm(first)*1000
    return dict(clockwise_travel_mm=round(float(clockwise_mm),3),clockwise_angle_deg=round(float(np.degrees(angle)),4),
                radial_change_mm=round(float(radial_mm),3),
                direction_reference='public_overview_ground_and_robot_base_poses')


def _dispatch(sim, action, count, report, item, *, settling):
    start = sim.observation_step
    practice.wait_for_fresh(report)
    began = time.monotonic()
    result = sim.dispatch('act', {'action': action.tolist(), 'steps': count})
    report['last_dispatch_wall_s'] = round(time.monotonic() - began, 3)
    ack = sim.observation_step
    obs = result['observation']
    if start < ack <= start + count:
        report.update(acknowledged_steps=ack, acknowledged_simulation_time_s=float(obs['simulation_time_s']))
        if settling:
            item['neutral_steps'] = ack - start
            item['settled_step' if ack == start + count else 'settle_ack_step'] = ack
        else:
            item.update(applied_action=action.tolist(), action_end_step=ack)
    return obs, bool(result.get('active') and ack == start + count)


def _review(folder, previous, step, item, grips, phase, worker, *, anchor_robot=None, autonomous=False,
            clockwise_orbit=False,fixed_base_arm=False,r1_orbit_view=False,lowering=False,over_head=False,
            retracting=False,straight_rear=False,slackening=False,base_yaw_rear=False):
    from participant.ops import atlas_branch, atlas_plan_hold

    fields = dict(support=_enum('both', 'anchor_only', 'lost', 'unclear'), views=_views(),
                  route=_enum('clear', 'blocked', 'unsafe', 'unclear'),
                  observed=_enum('unconfirmed', 'crown', 'neck_through', 'shoulders'), evidence={'type': 'string'})
    if autonomous:
        fields['fabric_motion'] = _enum('rearward', 'down_clear', 'unchanged', 'bunched', 'unconfirmed')
    if clockwise_orbit or fixed_base_arm or straight_rear or slackening or base_yaw_rear:
        fields['fabric_slack'] = _enum('slack', 'gently_straightened', 'taut', 'unconfirmed')
    if fixed_base_arm:
        fields['arm_recovery'] = _enum('small_reverse','none')
    if r1_orbit_view:
        fields['r1_head_view'] = _enum('grip_and_cloth','cloth_only','obstructed','unconfirmed')
    if over_head:
        fields['overhead_step'] = _enum('follow_arc','lift_once','head_through','unclear')
    continuing = autonomous or phase in (CROWN_CONTINUE, REAR_GUIDE, GUIDE_FORWARD_SLACKEN,
                                         *ADJUSTMENT_PHASES, *CROWN_ROOM_PHASES, *GUIDE_PHASES)
    focus = ('check garment movement around the head and arms, visible clearance and changes in the drape. '
             if continuing else 'trace the actual V-neck, crown, neck and both shoulders. ')
    prompt = (
        f'Compare earlier settled step {previous} and the current settled step {step}, in that order. '
        f'The working stage is {phase}.' + (f' The working pad is robot_{worker}.' if worker is not None else '')
        + ' Use wrist cameras to establish real cloth support in closed pads and overview/head cameras to '
        + focus + 'Verify what the CURRENT images '
          'show. A working jaw can intentionally be open during regrasp; only report anchor_only if the '
          'other pad still visibly bears the cloth. Mark unsafe for slip risk, unsafe tension or '
          'collision, and blocked for a visible obstruction to the current route. Name the wrist '
          'camera for each supported pad and at least one geometry camera. Use two geometry views '
          'to report an anatomical landmark. Give Korean evidence. Do not infer support from a closed command or infer anatomy from '
          'the working stage name. No official placement or milestone is being awarded by this check.')
    if anchor_robot == 0:
        r1_role = 'changing its camera angle between R0 motions' if r1_orbit_view else (
            'making room beside the wearer' if phase in CROWN_ROOM_PHASES else 'parked')
        prompt += (f' In G5, R1 is intentionally open and {r1_role}. R0 leads while holding the same yellow hem. '
                   'Report anchor_only if the R0 pads still visibly support cloth.')
        if not continuing:
            prompt += ' Judge collar motion independently of the yellow body hem.'
    if autonomous:
        prompt += (' Compare the same visible fabric edge against the crown and arms across the two endpoints. '
                   'Report rearward or down_clear only for observed cloth movement, bunched if compaction worsens, '
                   'unchanged for a stable edge, and unconfirmed when occlusion prevents comparison. '
                   'A static grip or changed robot pose does not establish cloth movement.')
    if lowering:
        prompt += (' Compare the result of small downward R0 lift pulses. Note any new contact of the gripper, '
                   'arm, or fabric with the wearer, visible snag or tension, and any shift of the held fold. '
                   'Use blocked or unsafe for concrete visible evidence and unclear when a view is obscured.')
    if retracting:
        prompt += (' Compare short R0 arm-extension retractions with the bases, lift, wrists and grippers fixed. '
                   'Look for a retained fold, new cloth tension, snagging or contact with the wearer. '
                   'Use blocked or unsafe for visible obstruction, contact or slipping and unclear for occlusion.')
    if base_yaw_rear:
        prompt += (' R0 turns its base in place so its extended arm and held fold sweep toward the wearer rear. '
                   'There are no base translation, joint or gripper commands. Check the swept arm and cloth '
                   'against the head, arms and chair, and distinguish cloth following from robot rotation.')
    if slackening:
        prompt += (' R0 is moving a little toward the wearer along its arm to ease fabric tension. Compare the '
                   'same held fold, visible slack, and space between the wearer and the pad or arm. Distinguish '
                   'looser fabric from visible new contact or bunching, and report unconfirmed when occluded.')
    if over_head:
        route = ('by rotating its base in place toward the rear' if base_yaw_rear else
                 'straight to the rear, parallel to the wearer’s head-to-back axis' if straight_rear else 'clockwise toward the rear')
        prompt += (f' Trace the actual neckline while R0 guides it over the crown {route}. '
                   'Choose lift_once only if a short vertical lift of the held fold would help clear '
                   'the crown, with visible slack, retained support and space above the fold and gripper. Choose '
                   'head_through only if two geometry cameras show the head through the actual neckline. Choose '
                   'follow_arc for a visible path around the crown and unclear when the route is obscured.')
    if clockwise_orbit or fixed_base_arm or straight_rear or slackening or base_yaw_rear:
        prompt += (' Compare visible folds, curvature and straightening between the same held fold and wearer. '
                   'Describe visible slack or tautness with the current wrist and geometry views. '
                   'Report unconfirmed when occluded. Do not infer grip force, contact load or garment stiffness. '
                   'Treat an occluded route as unclear and reserve blocked or unsafe for a visible obstruction, '
                   'slip or collision.')
        if clockwise_orbit:
            prompt += ' Check fabric following independently of the R0 base motion.'
        elif not base_yaw_rear:
            prompt += (' Both bases were commanded stationary. Distinguish visible fabric movement toward the '
                       'wearer rear from a changed wrist angle or arm reach.')
            if recent := item.get('fixed_arm_review_recent_motion'):
                prompt += (' The last rearward arm pulse used '+json.dumps(recent)+'. Report small_reverse only '
                           'when the same grip is retained, the cloth visibly bunched or became taut, and a much '
                           'smaller reverse pulse on this exact axis has visible room to ease the fold safely. '
                           'Otherwise report arm_recovery=none.')
            else:
                prompt += ' With no prior rearward arm pulse, report arm_recovery=none.'
    if r1_orbit_view:
        prompt += (' Compare the actual robot_1_head panels for whether the held yellow fold and the R0 pads '
                   'are both visible. Use grip_and_cloth only if both are visible in the current R1 head image, '
                   'cloth_only if the pads are cropped or occluded, and obstructed if further R1 aiming visibly '
                   'risks bringing its open gripper or links into the scene. Judge the R0 motion route separately.')
    panels = [folder / 'frames' / f'{n:06d}.jpg' for n in (previous, step)]
    began = time.monotonic()
    result = atlas_branch._fast_visual_call(folder / f'branch-review-{step:06d}', panels, prompt, fields,
                                           atlas_plan_hold.frame_notes(folder, step))
    raw = result['decision']
    views = set(raw['views'])
    wrists = {f'robot_{r}_wrist' for r in (0, 1) if grips[r]}
    grounded = bool(views <= set(CAMERAS) and views & GEOMETRY_VIEWS and raw['evidence'].strip())
    if clockwise_orbit or fixed_base_arm or straight_rear or slackening or base_yaw_rear:
        if raw['route'] in ('blocked','unsafe') and not (grounded and len(views & GEOMETRY_VIEWS)>=2):
            raw = dict(raw,route='unclear')
        if raw['support']=='lost' and not (grounded and 'robot_0_wrist' in views):
            raw = dict(raw,support='unclear')
    both = grounded and grips == [True, True] and wrists <= views and raw['support'] == 'both'
    anchor_robot = 1-worker if anchor_robot is None and worker is not None else anchor_robot
    anchor = (grounded and anchor_robot is not None and grips[anchor_robot] and not grips[1-anchor_robot]
              and f'robot_{anchor_robot}_wrist' in views and raw['support'] == 'anchor_only')
    support = ('lost' if raw['support'] == 'lost' else 'unsafe' if raw['route'] == 'unsafe'
               else 'retained' if both and raw['route'] == 'clear' else 'unclear')
    proof = atlas_branch._fast_review_proof(dict(raw, support=support), test_side=None,
                                           elapsed=time.monotonic()-began, timing=result.get('phase_wall_s'))
    if continuing and anchor and raw['route'] == 'clear':
        proof['contact_issue'] = 'stable'
    if autonomous:
        proof['fabric_motion'] = raw['fabric_motion'] if grounded and len(views & GEOMETRY_VIEWS)>=2 else 'unconfirmed'
    if clockwise_orbit or fixed_base_arm or base_yaw_rear:
        proof['fabric_slack'] = raw['fabric_slack'] if anchor and len(views & GEOMETRY_VIEWS)>=2 else 'unconfirmed'
    if fixed_base_arm:
        proof['arm_recovery'] = raw['arm_recovery'] if anchor and len(views & GEOMETRY_VIEWS)>=2 else 'none'
    if r1_orbit_view:
        proof['r1_head_view'] = raw['r1_head_view'] if grounded and 'robot_1_head' in views else 'unconfirmed'
    if over_head:
        proof['overhead_step'] = raw['overhead_step'] if grounded and len(views & GEOMETRY_VIEWS)>=2 else 'unclear'
    observed = raw['observed'] if grounded and len(views & GEOMETRY_VIEWS) >= 2 else 'unconfirmed'
    return dict(proof, review_kind='neck_dressing', model=result.get('model'), effort=result.get('effort'),
                verdict='uncertain', gate='collar_at_crown',
                settled_step=step, start_step=item['start_step'], action_end_step=item['action_end_step'],
                action_purpose=item['decision']['purpose'], review_span=[previous, step],
                working_landmark=observed, anchor_retained=anchor or both, route=raw['route'],
                source_anchor_lost=raw['support'] == 'lost', physical_gain=False, forearm_advance=False,
                branch_advance=False)


def _clockwise_rear_angle(geometry, obs):
    rear,_ = _rear_directions(geometry,obs)
    radial = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[0,:2]-geometry['center_world_xy']
    return float(np.degrees(np.arctan2(radial[1]*rear[0]-radial[0]*rear[1],float(radial @ rear))))


def _clockwise_rear_action(geometry, obs, *, alternate=False, outward_correction=False):
    from participant.ops.atlas_overview_orbit import project_base_motion

    rear_angle = _clockwise_rear_angle(geometry,obs)
    if not np.isfinite(rear_angle) or not 6.<rear_angle<=180.:
        raise ValueError('No further clockwise motion toward the marked rear is supported by the public pose')
    basis = [project_base_motion(geometry,obs,0,axis) for axis in ((1,0),(0,1))]
    outward = .08 if alternate else .16
    speed = .05 if alternate else .075
    if outward_correction:
        outward,speed = .38,.05
    velocity = np.array([p['clockwise_projection']+outward*p['radial_projection'] for p in basis])
    action = np.zeros((2,9),dtype=np.float32)
    action[0,:2] = speed*velocity/np.linalg.norm(velocity)
    motion = project_base_motion(geometry,obs,0,action[0,:2])
    rear,_ = _rear_directions(geometry,obs)
    if (motion['clockwise_projection']<.70 or motion['radial_projection'] < -1e-6
            or np.asarray(motion['motion_world_xy']) @ rear <= 0.):
        raise ValueError('The clockwise base command does not preserve clearance while approaching the rear')
    return action


def _straight_rear_action(geometry, obs, *, steering_rad=0., speed_scale=1.):
    """Translate R0 parallel to the wearer rear axis with its arm and heading fixed."""
    from participant.ops.atlas_overview_orbit import project_base_motion

    rear,_ = _rear_directions(geometry,obs)
    if not -STRAIGHT_REAR_MAX_STEERING_RAD <= steering_rad <= STRAIGHT_REAR_MAX_STEERING_RAD:
        raise ValueError('The straight rear correction exceeds its steering bound')
    cross = np.array([-rear[1],rear[0]])
    direction = np.cos(steering_rad)*rear + np.sin(steering_rad)*cross
    axes = np.column_stack([project_base_motion(geometry,obs,0,axis)['motion_world_xy']
                            for axis in ((1,0),(0,1))])
    if abs(np.linalg.det(axes)) < .5:
        raise ValueError('The public base orientation does not resolve a planar rear axis')
    local = np.linalg.solve(axes,direction)
    action = np.zeros((2,9),dtype=np.float32)
    action[0,:2] = (.055*speed_scale)*local/np.linalg.norm(local)
    motion = project_base_motion(geometry,obs,0,action[0,:2])
    world = np.asarray(motion['motion_world_xy'])
    if motion['radial_projection']< -1e-6 or float(world@direction)/np.linalg.norm(world)<.999:
        raise ValueError('The straight rearward command would approach the wearer or leave the rear axis')
    return action


def _measured_straight_rear(geometry, before, after):
    rear,_ = _rear_directions(geometry,before)
    cross = np.array([-rear[1],rear[0]])
    start,end = (np.asarray(obs['base_pose_world']).reshape(2,7)[0,:2] for obs in (before,after))
    base = (end-start)*1000
    pad = (_r0_world_pad(after)-_r0_world_pad(before))*1000
    base_rear,pad_rear = float(base@rear),float(pad[:2]@rear)
    base_cross,pad_cross = float(base@cross),float(pad[:2]@cross)
    return dict(base_rear_mm=round(base_rear,3),base_cross_mm=round(base_cross,3),
                pad_rear_mm=round(pad_rear,3),pad_cross_mm=round(pad_cross,3),
                r0_pad_change_world_mm=pad.round(3).tolist(),
                verified_direction=base_rear>.15 and pad_rear>.15
                and abs(base_cross)<=max(.25,.30*base_rear) and abs(pad_cross)<=max(.25,.30*pad_rear))


def _straight_rear_tracking_action(geometry, origin, obs, bias_rad, *, speed_scale=1.):
    cross_mm = _measured_straight_rear(geometry,origin,obs)['base_cross_mm']
    if abs(cross_mm) > STRAIGHT_REAR_LINE_LIMIT_MM:
        raise ValueError('The measured R0 base is outside the straight rear corridor')
    steering_rad = float(np.clip(-bias_rad-.16*cross_mm,-STRAIGHT_REAR_MAX_STEERING_RAD,STRAIGHT_REAR_MAX_STEERING_RAD))
    action = _straight_rear_action(geometry,obs,steering_rad=steering_rad,speed_scale=speed_scale)
    return action, dict(steering_rad=steering_rad, bias_rad=bias_rad, cross_before_mm=cross_mm)


def _straight_rear_tracking_result(geometry, origin, moved, obs, plan, motion, peak_mm):
    net = _measured_straight_rear(geometry,origin,obs)
    active_cross = _measured_straight_rear(geometry,origin,moved)['base_cross_mm']
    measured_angle = np.arctan2(motion['base_cross_mm'],motion['base_rear_mm'])
    bias = plan['bias_rad']
    if motion['base_rear_mm'] > .15:
        observed_bias = measured_angle - plan['steering_rad']
        bias = float(np.clip(bias+.45*(observed_bias-bias),-STRAIGHT_REAR_MAX_STEERING_RAD,STRAIGHT_REAR_MAX_STEERING_RAD))
    peak_mm = max(peak_mm,abs(active_cross),abs(net['base_cross_mm']))
    return dict(rear_mm=net['base_rear_mm'], cross_mm=net['base_cross_mm'],
                pad_rear_mm=net['pad_rear_mm'], pad_cross_mm=net['pad_cross_mm'],
                active_end_cross_mm=active_cross,
                peak_absolute_base_cross_mm=peak_mm, bias_rad=bias,
                within_line=peak_mm <= STRAIGHT_REAR_LINE_TOLERANCE_MM,
                within_corridor=peak_mm <= STRAIGHT_REAR_LINE_LIMIT_MM)


def _measured_clockwise_rear(report, before, after):
    geometry = report['r0_rear_geometry']
    center = np.asarray(geometry['center_world_xy'])
    start,end = (np.asarray(obs['base_pose_world']).reshape(2,7)[0,:2]-center for obs in (before,after))
    arc = np.arctan2(start[1]*end[0]-start[0]*end[1],float(start @ end))
    travel = float(1000*arc*np.linalg.norm(start))
    motion = _measured_rear_motion(report,before,after)
    rear,_ = _rear_directions(geometry,before)
    pad_gain = float(np.asarray(motion['r0_pad_change_world_mm'][:2]) @ rear)
    return dict(motion,clockwise_travel_mm=round(travel,3),clockwise_angle_deg=round(float(np.degrees(arc)),4),
                r0_pad_rear_gain_mm=round(pad_gain,3),remaining_clockwise_rear_deg=round(_clockwise_rear_angle(geometry,after),3),
                verified_direction=travel>.15 and motion['radial_change_mm']>=-.25 and motion['rear_gain_mm']>.10)


def _r1_view_heading(obs):
    base = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[1]
    forward = _rotated_public_vector(base[3:],np.array([1.,0.,0.]))[:2]
    target = _r0_world_pad(obs)[:2]-base[:2]
    if not np.isfinite(target).all() or np.linalg.norm(target)<.1:
        raise ValueError('Public poses do not define a distinct R1-to-R0 grip bearing')
    return float(np.arctan2(forward[0]*target[1]-forward[1]*target[0],float(forward @ target)))


def _r1_view_clearance(geometry, obs, yaw=0.):
    base = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[1]
    local = np.asarray(obs['grasp_pose_base'],dtype=float).reshape(2,7)[1,:3]
    pivot_to_pad = _rotated_public_vector(base[3:],local)
    center = np.asarray(geometry['center_world_xy'],dtype=float)
    target = _r0_world_pad(obs)
    if (not np.isfinite(yaw) or not np.isfinite(np.r_[base[:3],pivot_to_pad,center,target]).all()):
        raise ValueError('Public poses do not define finite R1 pad clearance')
    wearer_gap,grip_gap = float('inf'),float('inf')
    for angle in (0.,yaw/2,yaw):
        c,s = np.cos(angle),np.sin(angle)
        vector = np.array((c*pivot_to_pad[0]-s*pivot_to_pad[1],s*pivot_to_pad[0]+c*pivot_to_pad[1],pivot_to_pad[2]))
        pad = base[:3]+vector
        wearer_gap = min(wearer_gap,float(np.linalg.norm(pad[:2]-center)))
        grip_gap = min(grip_gap,float(np.linalg.norm(pad-target)))
    return wearer_gap,grip_gap


def _r1_view_action(geometry, obs, phase, steps, angular_rate):
    from participant.ops import atlas_r1_side_view

    heading = _r1_view_heading(obs)
    if phase == R1_ORBIT_TRANSLATE:
        wearer_gap,grip_gap = _r1_view_clearance(geometry,obs)
        if wearer_gap<R1_VIEW_PAD_CLEARANCE_M or grip_gap<R1_VIEW_GRIP_SEPARATION_M:
            raise ValueError('Current R1 pad clearance is insufficient for a camera shift')
        action = atlas_r1_side_view._translation_action(geometry,obs)
        return action,dict(heading_error_deg=round(float(np.degrees(heading)),3))
    arm = np.asarray(obs['joint_position'],dtype=float).reshape(2,13)[1,4:8]
    if not np.isfinite(arm).all() or abs(arm.sum())>.05:
        raise ValueError('An extended R1 arm cannot safely sweep toward the held fold')
    if abs(heading)<=np.deg2rad(26.):
        raise ValueError('The public horizontal grip bearing is already within the head-view target')
    if not np.isfinite(angular_rate) or angular_rate<=0:
        raise ValueError('The public R1 yaw rate is invalid')
    for speed in (.10,.05):
        command = speed*np.sign(heading)
        clearance = _r1_view_clearance(geometry,obs,.05*steps*angular_rate*command)
        if clearance[0]>=R1_VIEW_PAD_CLEARANCE_M and clearance[1]>=R1_VIEW_GRIP_SEPARATION_M:
            action = np.zeros((2,9),dtype=np.float32)
            action[1,2] = command
            return action,dict(heading_error_deg=round(float(np.degrees(heading)),3),yaw_sign=int(np.sign(heading)),
                               predicted_wearer_clearance_m=round(clearance[0],4),
                               predicted_grip_separation_m=round(clearance[1],4))
    raise ValueError('Further R1 yaw does not preserve public wearer and held-grip clearance')


def _measure_r1_orbit_view(geometry, before, after, phase, planned):
    from participant.ops import atlas_r1_side_view

    side_phase = atlas_r1_side_view.TRANSLATE if phase==R1_ORBIT_TRANSLATE else atlas_r1_side_view.YAW
    motion = atlas_r1_side_view.measure_motion({'r1_side_view_geometry':geometry},before,after,side_phase,planned)
    current = float(np.degrees(_r1_view_heading(after)))
    improvement = abs(float(np.degrees(_r1_view_heading(before))))-abs(current)
    wearer_gap,grip_gap = _r1_view_clearance(geometry,after)
    clear = wearer_gap>=R1_VIEW_PAD_CLEARANCE_M and grip_gap>=R1_VIEW_GRIP_SEPARATION_M
    motion.update(heading_error_deg=round(current,3),heading_improvement_deg=round(improvement,3),
                  measured_wearer_clearance_m=round(wearer_gap,4),measured_grip_separation_m=round(grip_gap,4),
                  verified_direction=motion['verified_direction'] and clear and
                  (phase==R1_ORBIT_TRANSLATE or improvement>.05))
    return motion


FIXED_ARM_CHANNELS = {'arm_extension':4,'wrist_yaw':5}


def _rotated_public_vector(quaternion, vector):
    q = np.asarray(quaternion,dtype=float)
    length = np.linalg.norm(q)
    if not np.isfinite(length) or length < .001:
        raise ValueError('Invalid public robot quaternion')
    q = q/length
    return vector + 2*np.cross(q[1:],np.cross(q[1:],vector)+q[0]*vector)


def _fixed_rear_arm_action(geometry, obs, axis, *, smaller=False, relief_sign=None):
    """Choose signed small arm axes using only present public poses and joint positions."""
    base = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[0]
    grasp = np.asarray(obs['grasp_pose_base'],dtype=float).reshape(2,7)[0]
    joints = np.asarray(obs['joint_position'],dtype=float).reshape(2,13)[0]
    rear,_ = _rear_directions(geometry,obs)
    forward = _rotated_public_vector(base[3:],np.array([1.,0.,0.]))
    up = _rotated_public_vector(base[3:],np.array([0.,0.,1.]))
    tool_axis = _rotated_public_vector(base[3:],_rotated_public_vector(grasp[3:],np.array([1.,0.,0.])))
    tangent = np.cross(up,tool_axis)
    along = float(forward[:2] @ rear)
    wrist = float(tangent[:2] @ rear)
    extension = float(joints[4:8].sum())
    if not np.isfinite([along,wrist,extension,joints[8]]).all():
        raise ValueError('Current public arm pose is invalid for fixed-base guidance')
    channel = FIXED_ARM_CHANNELS[axis]
    projection = along if axis=='arm_extension' else wrist
    if relief_sign is None and abs(projection)<=.15:
        raise ValueError('No fixed-base arm axis has a supported rear projection')
    sign = int(np.sign(projection)) if relief_sign is None else relief_sign
    if axis=='arm_extension' and not (extension>.004 if sign<0 else extension<.516):
        raise ValueError('The telescope has insufficient public joint travel for this pulse')
    action = np.zeros((2,9),dtype=np.float32)
    amount = .012 if relief_sign is not None else .014 if smaller else .022
    action[0,channel] = amount*sign
    return action,dict(axis=axis,normalized_velocity=round(amount*sign,4),rear_projection=round(projection*sign,4),
                       extension_m=round(extension,5),wrist_yaw_deg=round(float(np.degrees(joints[8])),4),
                       mode='clearance_relief' if relief_sign is not None else 'rearward')


def _fixed_base_drift(before, after):
    measured = atlas_skills.measured_motion(before,after)['base_pose_world']
    rotations = atlas_skills.measured_rotation(before,after)['base_pose_world']
    return dict(**{f'r{robot}_base_drift_mm':round(float(1000*np.linalg.norm(measured[robot])),3)
                   for robot in (0,1)},
                **{f'r{robot}_base_rotation_deg':round(float(np.degrees(rotations[robot])),4) for robot in (0,1)})


def _base_yaw_rear_action(geometry, obs, sign, *, smaller=False, magnitude=.015):
    """Turn R0 about its base center with its arm pose and jaw command held."""
    gain = _rear_yaw_projection(geometry,obs)*sign
    if not np.isfinite(gain) or gain <= .05:
        raise ValueError('The approved R0 yaw no longer projects far enough toward the wearer rear')
    action = np.zeros((2,9),dtype=np.float32)
    action[0,2] = (.009 if smaller else magnitude)*sign
    return action


def _measure_base_yaw_rear(geometry, before, after, sign):
    rear,_ = _rear_directions(geometry,before)
    first,last = (np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[0] for obs in (before,after))
    forward,bearing = (_rotated_public_vector(pose[3:],np.array([1.,0.,0.]))[:2] for pose in (first,last))
    yaw = float(np.arctan2(forward[0]*bearing[1]-forward[1]*bearing[0],forward@bearing))
    pad_before,pad_after = map(_r0_world_pad,(before,after))
    x,y = pad_before[:2]-first[:2]
    c,s = np.cos(yaw),np.sin(yaw)
    yaw_delta = np.array([(c-1.)*x-s*y,s*x+(c-1.)*y])
    slip = float(1000*np.linalg.norm(last[:2]-first[:2]))
    yaw_deg = float(np.degrees(yaw))
    yaw_gain = float(1000*(yaw_delta@rear))
    pad_gain = float(1000*((pad_after[:2]-pad_before[:2])@rear))
    drift = _fixed_base_drift(before,after)
    return dict(**drift,r0_base_center_slip_mm=round(slip,3),r0_signed_yaw_deg=round(yaw_deg,4),
                r0_yaw_only_pad_rear_gain_mm=round(yaw_gain,3),r0_pad_rear_gain_mm=round(pad_gain,3),
                verified_direction=slip < 2.5 and drift['r1_base_drift_mm'] < 2.5
                and yaw_deg*sign > .015 and yaw_gain > .15 and pad_gain > .15)


def _measure_fixed_rear_arm(report, before, after, action):
    geometry = report['r0_rear_geometry']
    motion = _measured_rear_motion(report,before,after)
    rear,_ = _rear_directions(geometry,before)
    first,last = (np.asarray(obs['grasp_pose_base'],dtype=float).reshape(2,7)[0,:3] for obs in (before,after))
    base = np.asarray(before['base_pose_world'],dtype=float).reshape(2,7)[0]
    arm_delta = _rotated_public_vector(base[3:],last-first)*1000
    arm_gain = float(arm_delta[:2] @ rear)
    world_gain = float(np.asarray(motion['r0_pad_change_world_mm'][:2]) @ rear)
    joints = (np.asarray(obs['joint_position']).reshape(2,13)[0] for obs in (before,after))
    j0,j1 = joints
    telescope_mm = float((j1[4:8]-j0[4:8]).sum()*1000)
    wrist_deg = float(np.degrees(j1[8]-j0[8]))
    response = {'arm_extension':bool(telescope_mm*np.sign(action[0,4])>.10),
                'wrist_yaw':bool(wrist_deg*np.sign(action[0,5])>.05)}
    drift = _fixed_base_drift(before,after)
    bases_settled = max(drift['r0_base_drift_mm'],drift['r1_base_drift_mm'])<2.5 and max(
        drift['r0_base_rotation_deg'],drift['r1_base_rotation_deg'])<.25
    return dict(motion,**drift,r0_pad_rear_gain_mm=round(world_gain,3),r0_arm_only_rear_gain_mm=round(arm_gain,3),
                r0_telescope_change_mm=round(telescope_mm,3),r0_wrist_yaw_change_deg=round(wrist_deg,4),
                joint_response=response,bases_settled=bases_settled,verified_direction=bases_settled and world_gain>.15 and arm_gain>.10
                and any(response.values()))


def _autonomous_guide_action(geometry, obs, phase, turn_sign, *, alternate_orbit=False):
    if phase == GUIDE_ORBIT:
        return _clockwise_rear_action(geometry,obs,alternate=alternate_orbit)
    if phase == GUIDE_TURN and turn_sign is not None:
        action = np.zeros((2, 9), dtype=np.float32)
        action[0, 2] = .015*turn_sign
        return action
    if phase == GUIDE_RETRACT:
        from participant.ops.atlas_overview_orbit import project_base_motion

        projection = project_base_motion(geometry, obs, 0, (-1, 0))
        rear, _ = _rear_directions(geometry, obs)
        direction = np.asarray(projection['motion_world_xy'])
        if projection['radial_projection'] < .20 or direction @ rear <= .15:
            raise ValueError('Public pose does not support retraction away from the wearer and toward the rear')
        action = np.zeros((2, 9), dtype=np.float32)
        action[0, 4] = -.025
        return action
    action = _r0_guidance_candidate(geometry, obs, phase).astype(np.float32)
    if phase == GUIDE_LOWER:
        action[0, 3] = -.024
        action[0, 6] = .02
    return action


def _run_autonomous_guidance(folder, source, sim, obs, report, actions, on_update):
    """Execute bounded, measured motions and invoke the reviewer only at the display cadence."""
    from participant.ops import atlas_branch, atlas_plan_hold, atlas_recorded_terminal

    offset = report.get('display_step_offset')
    phase = source.get('source_guidance_phase') or source.get('source_r0_resume_phase')
    straight_rear = source.get('source_straight_rear') is True
    track_rear_line = source.get('source_straight_rear_track_line') is True
    straight_speed_scale = source.get('source_straight_rear_speed_scale',1.)
    if 'source_straight_rear_speed_scale' in source and (
            not (straight_rear and track_rear_line) or type(straight_speed_scale) is not float
            or straight_speed_scale != 1.10):
        raise ValueError('The straight rear speed must match the approved line-tracking profile')
    # Native straight and orbit pulses bracket the retry heading. Start near
    # their estimated correction and refine it using each settled displacement.
    initial_cross_ratio = {'left': .15, 'right': .18}.get(source.get('branch_lane'))
    base_yaw_rear = phase == GUIDE_BASE_YAW_REAR
    base_yaw_sign = source.get('source_base_yaw_first_sign')
    base_yaw_calibrated = 'source_base_yaw_command_magnitude' in source
    base_yaw_magnitude = source.get('source_base_yaw_command_magnitude',.015)
    if base_yaw_calibrated and (not base_yaw_rear or type(base_yaw_magnitude) is not float
                               or base_yaw_magnitude != BASE_YAW_RETRY_COMMAND):
        raise ValueError('The calibrated yaw magnitude must match the approved retry')
    over_head = base_yaw_rear or phase == GUIDE_ORBIT and source.get('source_orbit_dress_over_head') is True
    clockwise_orbit = phase == GUIDE_ORBIT and not straight_rear
    user_closes = source.get('source_orbit_until_feedback') is True
    if user_closes and not (clockwise_orbit and over_head):
        raise ValueError('Feedback-controlled closure requires the approved clockwise dressing profile')
    orbit_speed_scale = source.get('source_orbit_speed_scale', 1.)
    if type(orbit_speed_scale) not in (float, int) or orbit_speed_scale not in (1., 1.10) or (
            orbit_speed_scale != 1. and not over_head):
        raise ValueError('Clockwise speed must match the approved overhead dressing profile')
    orbit_lift_pending = False
    r1_orbit_view = source.get('source_r1_orbit_view') is True
    continued_orbit = clockwise_orbit and (r1_orbit_view or source.get('target_run') in atlas_recorded_terminal.PENDING_ORBIT_RESUME_TARGETS)
    fixed_base_arm = phase == GUIDE_FIXED_REAR
    if (type(offset) is not int or offset < 0 or offset != source.get('display_step_offset')
            or phase not in (*GUIDE_PHASES,GUIDE_ORBIT,GUIDE_FIXED_REAR,GUIDE_BASE_YAW_REAR)
            or source.get('r0_autonomous_review') is not True
            or r1_orbit_view and not clockwise_orbit or straight_rear and not over_head
            or base_yaw_rear and (straight_rear or type(base_yaw_sign) is not int or base_yaw_sign not in (-1,1))
            or track_rear_line and (not straight_rear or initial_cross_ratio is None)):
        raise ValueError('Autonomous guidance requires its validated source phase and displayed offset')
    if straight_rear:
        phase = GUIDE_STRAIGHT_REAR
    geometry = source['source_r0_rear_geometry']
    review_step = AUTONOMOUS_CADENCE-offset % AUTONOMOUS_CADENCE
    turn_sign = source.get('source_r0_resume_turn_sign')
    if turn_sign is not None and (type(turn_sign) is not int or turn_sign not in (-1, 1)):
        raise ValueError('The saved turn recovery has an invalid signed direction')
    turn_retried = turn_sign is not None
    inherited_orbit = source.get('source_guidance_motion') or {}
    orbit_alternate = orbit_speed_scale != 1. and inherited_orbit.get('alternate_tangent') is True
    orbit_outward = orbit_speed_scale != 1. and inherited_orbit.get('outward_correction') is True
    orbit_initial_settle = gates.SETTLE if continued_orbit and source.get('source_terminal_action_unsettled') is True else 0
    view_phase = R1_ORBIT_TRANSLATE if r1_orbit_view else None
    view_due = bool(view_phase)
    view_state = dict(status='positioning',translation_attempts=0,yaw_attempts=0,clockwise_travel_mm=0.,total_yaw_deg=0.)
    view_yaw_rate = 2.86
    metadata = folder/'rollout/run_metadata.json'
    if r1_orbit_view and metadata.is_file():
        view_yaw_rate = practice.read(metadata)['public_interface']['action_scales']['BASE_ANGULAR_RATE']
    fixed_axis = source.get('source_fixed_base_first_axis')
    fixed_first_sign = source.get('source_fixed_base_first_sign')
    if fixed_base_arm and (fixed_axis not in FIXED_ARM_CHANNELS or (fixed_first_sign is not None and (
            type(fixed_first_sign) is not int or fixed_first_sign not in (-1,1)))):
        raise ValueError('Fixed-base guidance requires its approved first arm axis and valid direction')
    fixed_origin = obs
    fixed_recent = None
    fixed_relief_sign = None
    fixed_smaller = False
    fixed_stalled = False
    base_yaw_smaller = False
    base_yaw_at_limit = False
    base_yaw_failed = False
    boundary = 0
    neutral = np.zeros((2, 9), dtype=np.float32)
    reason = '승인된 출발 자세에서 작은 동작과 실제 변위를 확인합니다.'
    report.update(r0_rear_geometry=geometry,working_phase=phase,working_robot=0,next_review_step=review_step,
                  feedback_before_close=False,operator_working_baseline='both_elbows',autonomous_active_transitions=0,
                  autonomous_neutral_transitions=0,source_guidance_phase=phase)
    if orbit_speed_scale != 1.:
        report['source_orbit_speed_scale'] = orbit_speed_scale
    if straight_rear:
        report['source_straight_rear'] = True
    if straight_speed_scale != 1.:
        report['source_straight_rear_speed_scale'] = straight_speed_scale
    if track_rear_line:
        rear_axis,_ = _rear_directions(geometry,obs)
        line_origin = obs
        base_origin = np.asarray(obs['base_pose_world']).reshape(2,7)[0,:2]
        line_tracking = dict(origin_world_xy=base_origin.tolist(), rear_axis_world_xy=rear_axis.tolist(),
                             bias_rad=float(np.arctan(initial_cross_ratio)), rear_mm=0., cross_mm=0.,
                             peak_absolute_base_cross_mm=0., within_line=True, within_corridor=True)
        report.update(source_straight_rear_track_line=True,r0_straight_rear_line=line_tracking)
    if user_closes:
        report['source_orbit_until_feedback'] = True
    if 'source_guidance_motion' in source:
        report['source_guidance_motion'] = source['source_guidance_motion']
    if 'source_r1_parked' in source:
        report['r1_parked'] = source['source_r1_parked']
    if r1_orbit_view:
        report.update(source_r1_orbit_view=True,r1_orbit_view=view_state,working_phase=view_phase,working_robot=1)
    if fixed_base_arm:
        report['source_fixed_base_first_axis'] = fixed_axis
        if fixed_first_sign is not None:
            report['source_fixed_base_first_sign'] = fixed_first_sign
    if base_yaw_rear:
        report['source_base_yaw_first_sign'] = base_yaw_sign
    if base_yaw_calibrated:
        report['source_base_yaw_command_magnitude'] = base_yaw_magnitude

    def publish(*, save_actions=False):
        if save_actions:
            practice.write(folder/'actions.json',actions)
        gates.write_report(folder,report,on_update)

    checked_notes, valid_notes = set(), {}

    def feedback_notes():
        return atlas_plan_hold.live_frame_notes(folder,sim.observation_step,checked=checked_notes,valid=valid_notes)

    def close_on_feedback(note):
        feedback_reason = 'straight_rear_operator_feedback' if straight_rear else 'clockwise_orbit_operator_feedback'
        report.update(closure_reason=feedback_reason,closure_evidence=note['observation'],
                      operator_plan_feedback=note)
        publish(save_actions=True)
        return 'operator_feedback'

    def wait_for_user(cause):
        if notes := feedback_notes():
            return close_on_feedback(notes[-1])

        def accept_note():
            note = report['plan_hold']['operator_feedback'][-1]
            return dict(outcome='continue',evidence=note['observation'],cue=note)

        reply = atlas_plan_hold.reassessment_hold(folder,report,sim,cause,accept_note,
                                                 lambda: publish(save_actions=True),operator_only=True)
        return close_on_feedback(reply['cue'])

    def park_view(reason):
        nonlocal view_phase
        view_phase = None
        view_state.update(status='parked',parked_step=sim.observation_step,park_reason=reason)
        report['r1_parked'] = dict(step=sim.observation_step,evidence=reason)

    while True:
        practice.check_window()
        if (user_closes or straight_speed_scale != 1.) and (notes := feedback_notes()):
            return close_on_feedback(notes[-1])
        if atlas_skills.closed_grips(obs) != [True,False]:
            if user_closes:
                return wait_for_user('그리퍼 상태가 바뀌어 정착 자세에서 사용자 피드백을 기다립니다.')
            report.update(closure_reason='neck_dressing_gripper_ack_mismatch',closure_evidence=reason)
            publish(save_actions=True)
            return 'lost' if atlas_skills.closed_grips(obs)[:1] != [True] else 'uncertain'
        start = sim.observation_step
        remaining = review_step-start
        if remaining < gates.SETTLE+1:
            phase = GUIDE_SETTLE
            reason = '정확한 정착 판독 경계까지 중립 명령으로 유지합니다.'
        initial_orbit_settle = orbit_initial_settle>0
        execute_phase = GUIDE_SETTLE if initial_orbit_settle else (
            view_phase if view_phase and view_due and phase==GUIDE_ORBIT else phase)
        viewing = execute_phase in R1_ORBIT_PHASES
        used_orbit_alternate = orbit_alternate
        used_orbit_outward = orbit_outward
        fixed_plan = None
        view_plan = None
        track_plan = None
        if execute_phase != GUIDE_SETTLE:
            count = gates.batched_draw_steps(remaining,gates.SETTLE)
            try:
                if viewing:
                    action,view_plan = _r1_view_action(geometry,obs,execute_phase,count,view_yaw_rate)
                elif execute_phase == GUIDE_FIXED_REAR:
                    action,fixed_plan = _fixed_rear_arm_action(geometry,obs,fixed_axis,smaller=fixed_smaller,
                                                              relief_sign=fixed_relief_sign)
                    if (boundary==0 and fixed_first_sign is not None
                            and np.sign(action[0,FIXED_ARM_CHANNELS[fixed_axis]])!=fixed_first_sign):
                        raise ValueError('The measured pose no longer supports the approved first sign')
                elif execute_phase == GUIDE_STRAIGHT_REAR:
                    if track_rear_line:
                        action,track_plan = _straight_rear_tracking_action(
                            geometry,line_origin,obs,line_tracking['bias_rad'],speed_scale=straight_speed_scale)
                    else:
                        action = _straight_rear_action(geometry,obs)
                    count = min(count,2)
                elif execute_phase == GUIDE_BASE_YAW_REAR:
                    action = _base_yaw_rear_action(geometry,obs,base_yaw_sign,smaller=base_yaw_smaller,
                                                   magnitude=base_yaw_magnitude)
                    count = min(count,2)
                elif execute_phase == GUIDE_ORBIT and used_orbit_outward:
                    action = _clockwise_rear_action(geometry,obs,outward_correction=True)
                else:
                    action = _autonomous_guide_action(geometry,obs,execute_phase,turn_sign,alternate_orbit=used_orbit_alternate)
            except ValueError as exc:
                if viewing:
                    park_view(str(exc))
                    reason = '안전한 시야 변경 범위에서 R1을 정차하고 R0를 이어갑니다.'
                    continue
                phase = GUIDE_LOWER if execute_phase in (GUIDE_APPROACH,GUIDE_TURN) else GUIDE_SETTLE
                if fixed_base_arm:
                    fixed_stalled = True
                    fixed_relief_sign = None
                reason = '현재 공개 자세에서 그 방향을 확인할 수 없어 더 작은 대체 동작으로 전환합니다.'
                continue
        else:
            action = neutral
            count = min(orbit_initial_settle if initial_orbit_settle else 20,remaining)
            if initial_orbit_settle:
                reason = '출발 직전 동작의 잔류 움직임이 가라앉도록 먼저 중립 전이를 적용합니다.'
        if execute_phase == GUIDE_ORBIT and orbit_speed_scale != 1.:
            action[0,:2] *= orbit_speed_scale
        if execute_phase == GUIDE_ORBIT and orbit_lift_pending:
            action[0,3] = .02
            count = min(count, 2)
            orbit_lift_pending = False
            reason = '영상에서 확인한 목둘레 여유를 따라 짧게 올리며 R0를 시계 방향으로 이동합니다.'
        if fixed_base_arm and (np.any(action[:,:3]) or np.any(action[1]) or action[0,-1]!=0
                               or np.count_nonzero(action)>1):
            raise RuntimeError('Fixed-base guidance must keep both bases, R1 and the grip commands zero')
        if viewing and (np.any(action[0]) or np.any(action[1,3:])):
            raise RuntimeError('R1 viewing changes only its base while R0 and both grips stay commanded still')
        if base_yaw_rear and np.count_nonzero(action) != bool(action[0,2]):
            raise RuntimeError('In-place dressing must command only R0 base yaw')
        moving = bool(np.any(action))
        item = dict(index=len(actions),start_step=start,phase=execute_phase,model=None,effort=None,
                    decision=dict(worker=1 if viewing else 0,purpose='move' if moving else 'settle',steps=count,
                                  evidence=reason,command_basis='bounded_public_geometry'))
        actions.append(item)
        if fixed_plan is not None:
            item['fixed_arm_plan'] = fixed_plan
        if view_plan is not None:
            item['r1_orbit_view_plan'] = view_plan
        if track_plan is not None:
            item['straight_rear_line_plan'] = track_plan
        report.update(decision_count=len(actions),working_phase=execute_phase,activity='executing_action',
                      working_robot=1 if viewing else 0,autonomous_recovery=reason)
        publish(save_actions=True)
        before = obs
        moved, active = _dispatch(sim,action,count,report,item,settling=False)
        if not active:
            raise RuntimeError('Autonomous action boundary differs from its native acknowledgement')
        if moving:
            report['autonomous_active_transitions'] += count
            obs,active = _dispatch(sim,neutral,gates.SETTLE,report,item,settling=True)
            if not active:
                raise RuntimeError('Autonomous settling boundary differs from its native acknowledgement')
            report['autonomous_neutral_transitions'] += gates.SETTLE
        else:
            obs = moved
            item.update(neutral_steps=count,settled_step=sim.observation_step)
            report['autonomous_neutral_transitions'] += count
        if atlas_skills.closed_grips(moved) != [True,False] or atlas_skills.closed_grips(obs) != [True,False]:
            if user_closes:
                return wait_for_user('동작 후 그리퍼 상태가 바뀌어 사용자 피드백을 기다립니다.')
            report.update(closure_reason='neck_dressing_gripper_ack_mismatch',
                          closure_evidence='동작 뒤 R0 닫힘과 R1 열림이 유지되지 않았습니다.')
            publish(save_actions=True)
            return 'lost' if atlas_skills.closed_grips(obs)[:1] != [True] else 'uncertain'

        if fixed_base_arm:
            report['r0_fixed_base_total_drift'] = _fixed_base_drift(fixed_origin,obs)
            if not moving:
                item['measured_motion'] = _fixed_base_drift(before,obs)
        if base_yaw_rear:
            net = _measure_base_yaw_rear(geometry,fixed_origin,obs,base_yaw_sign)
            peak = max(net['r0_base_center_slip_mm'],report.get('r0_base_yaw_peak_center_slip_mm',0.))
            report.update(r0_base_yaw_rear_total_motion=net,r0_base_yaw_peak_center_slip_mm=peak)
            base_yaw_at_limit = peak > BASE_YAW_CENTER_SLIP_LIMIT_MM
            if base_yaw_at_limit:
                phase = GUIDE_SETTLE
        if initial_orbit_settle:
            orbit_initial_settle -= count
            item['measured_motion'] = _fixed_base_drift(before,obs)
            report['orbit_initial_settle'] = dict(step=sim.observation_step,**item['measured_motion'])
            reason = '중립 정착을 확인한 뒤 시계 방향으로 짧게 이동합니다.'
        if viewing:
            motion = _measure_r1_orbit_view(geometry,before,obs,execute_phase,view_plan)
            item['measured_motion'] = motion
            view_state['heading_error_deg'] = motion['heading_error_deg']
            view_state['last_motion'] = dict(motion,phase=execute_phase,settled_step=sim.observation_step)
            view_due = False
            if execute_phase==R1_ORBIT_TRANSLATE:
                view_state['translation_attempts'] += 1
                view_state['clockwise_travel_mm'] = round(view_state['clockwise_travel_mm']+motion['clockwise_travel_mm'],3)
                if not motion['verified_direction']:
                    park_view('R1 이동 뒤 시계 방향과 간격을 확인하지 못했습니다.')
                elif view_state['clockwise_travel_mm']>=8. or view_state['translation_attempts']>=3:
                    view_phase = R1_ORBIT_YAW
                    view_state['status'] = 'aiming'
            else:
                view_state['yaw_attempts'] += 1
                view_state['total_yaw_deg'] = round(view_state['total_yaw_deg']+abs(motion['r1_yaw_deg']),3)
                if not motion['verified_direction']:
                    park_view('R1 회전 후 시선 개선과 간격을 확인하지 못했습니다.')
                elif abs(motion['heading_error_deg'])<=26. or view_state['yaw_attempts']>=16:
                    park_view('현재 간격을 지키며 가능한 범위에서 시야를 조정했습니다.')
            reason = 'R1을 정차한 채 R0의 시계 방향 유도를 이어갑니다.'
        elif moving:
            if execute_phase == GUIDE_FIXED_REAR:
                motion = _measure_fixed_rear_arm(report,before,obs,action)
                if fixed_relief_sign is not None:
                    motion['verified_clearance_relief_response'] = motion['bases_settled'] and motion['joint_response'][fixed_axis]
                    fixed_relief_sign = None
                    phase = GUIDE_SETTLE
                else:
                    fixed_recent = dict(axis=fixed_plan['axis'],normalized_velocity=fixed_plan['normalized_velocity'])
                    if not motion['verified_direction']:
                        if fixed_smaller or not motion['bases_settled']:
                            fixed_stalled = True
                            phase = GUIDE_SETTLE
                        else:
                            fixed_smaller = True
                            reason = '뒤쪽 손끝 변위가 작아 같은 축을 더 작게 한 번 확인합니다.'
                    else:
                        fixed_stalled = False
            elif execute_phase == GUIDE_ORBIT:
                view_due = r1_orbit_view
                motion = _measured_clockwise_rear(report,before,obs)
                if not motion['verified_direction']:
                    if continued_orbit and motion['radial_change_mm']<-.25 and not used_orbit_outward:
                        orbit_outward = True
                        reason = '실제 베이스 간격이 줄어 바깥 성분을 더한 짧은 시계 방향 동작으로 보정합니다.'
                    elif used_orbit_alternate or used_orbit_outward:
                        phase = GUIDE_SETTLE
                    else:
                        orbit_alternate = True
                        reason = '시계 방향 실제 변위가 작아 더 짧고 접선에 가까운 동작을 한 번 확인합니다.'
                totals = report.setdefault('r0_clockwise_orbit_totals',dict(clockwise_travel_mm=0.,clockwise_angle_deg=0.,
                                                                          radial_change_mm=0.,rear_gain_mm=0.))
                if continued_orbit:
                    totals.setdefault('r0_pad_rear_gain_mm',0.)
                for key in totals:
                    totals[key] = round(totals[key]+motion[key],4)
                motion['alternate_tangent'] = used_orbit_alternate
                if continued_orbit:
                    motion['outward_correction'] = used_orbit_outward
            elif execute_phase == GUIDE_STRAIGHT_REAR:
                motion = _measured_straight_rear(geometry,before,obs)
                totals = report.setdefault('r0_straight_rear_totals',dict.fromkeys(
                    ('base_rear_mm','base_cross_mm','pad_rear_mm','pad_cross_mm'),0.))
                for key in totals:
                    totals[key] = round(totals[key]+motion[key],3)
                if track_plan is not None:
                    result = _straight_rear_tracking_result(geometry,line_origin,moved,obs,track_plan,motion,
                                                            line_tracking['peak_absolute_base_cross_mm'])
                    item['straight_rear_line_result'] = result
                    line_tracking.update(result)
                    if not result['within_corridor'] or min(motion['base_rear_mm'],motion['pad_rear_mm']) <= .15:
                        phase = GUIDE_SETTLE
                elif not motion['verified_direction']:
                    phase = GUIDE_SETTLE
            elif execute_phase == GUIDE_BASE_YAW_REAR:
                motion = _measure_base_yaw_rear(geometry,before,obs,base_yaw_sign)
                if base_yaw_calibrated:
                    active_motion = _measure_base_yaw_rear(geometry,before,moved,base_yaw_sign)
                    settled_motion = _measure_base_yaw_rear(geometry,moved,obs,base_yaw_sign)
                    motion.update(r0_active_yaw_deg=active_motion['r0_signed_yaw_deg'],
                                  r0_neutral_yaw_deg=settled_motion['r0_signed_yaw_deg'])
                    if not motion['verified_direction']:
                        base_yaw_failed = True
                        phase = GUIDE_SETTLE
                elif not motion['verified_direction']:
                    if base_yaw_smaller or motion['r0_base_center_slip_mm'] >= 2.5:
                        phase = GUIDE_SETTLE
                    base_yaw_smaller = True
            elif execute_phase == GUIDE_RETRACT:
                motion = _measured_rear_motion(report,before,obs)
                rear,_ = _rear_directions(geometry,before)
                gain = float(np.asarray(motion['r0_pad_change_world_mm'][:2]) @ rear)
                motion.update(r0_pad_rear_gain_mm=round(gain,3),verified_direction=gain>.15)
                if not motion['verified_direction']:
                    phase = GUIDE_SETTLE
            else:
                motion = _measure_r0_guidance(report,execute_phase,before,obs)
                if execute_phase == GUIDE_APPROACH:
                    phase = GUIDE_TURN
                elif execute_phase == GUIDE_TURN:
                    if motion['verified_direction'] or turn_retried:
                        phase = GUIDE_LOWER
                    else:
                        turn_sign = -int(np.sign(action[0,2]))
                        turn_retried = True
                        reason = '측정된 손끝 이동이 뒤쪽 방향과 달라 한 번만 작은 반대 회전을 사용합니다.'
                elif execute_phase == GUIDE_LOWER:
                    if not motion['verified_direction']:
                        phase = GUIDE_RETRACT
            item['measured_motion'] = motion
            report['last_r0_guidance_motion'] = dict(motion,phase=execute_phase,settled_step=sim.observation_step)
            report.setdefault('r0_guidance_motions',{})[execute_phase] = report['last_r0_guidance_motion']
            if phase != execute_phase:
                reason = ('작은 동작 후 측정된 변위에 따라 다음 단계로 진행합니다.' if motion['verified_direction']
                          else '요청 방향의 변위가 확인되지 않아 다른 작은 동작이나 중립 유지를 사용합니다.')
        publish(save_actions=True)
        if sim.observation_step != review_step:
            continue

        report['activity'] = 'saving_review_slot'
        publish()
        slot = atlas_branch.capture_review_slot(folder,sim,review_step,obs,source['source_group'])
        report.setdefault('review_slots',[]).append(slot)
        item['review_slot'] = slot
        report['activity'] = 'independent_review'
        if fixed_recent is not None:
            item['fixed_arm_review_recent_motion'] = fixed_recent
        publish(save_actions=True)
        try:
            options = {'clockwise_orbit':True} if clockwise_orbit else {}
            if fixed_base_arm:
                options['fixed_base_arm'] = True
            if r1_orbit_view:
                options['r1_orbit_view'] = True
            if over_head:
                options['over_head'] = True
            if straight_rear:
                options['straight_rear'] = True
            if base_yaw_rear:
                options['base_yaw_rear'] = True
            evidence = _review(folder,boundary,review_step,item,[True,False],execute_phase,0,
                               anchor_robot=0,autonomous=True,**options)
        except (ActorError,TimeoutError,TimeoutExpired) as exc:
            report['last_autonomous_review_error'] = dict(step=review_step,error=str(exc))
            phase = GUIDE_SETTLE if straight_rear or user_closes or base_yaw_rear else GUIDE_ORBIT if clockwise_orbit else GUIDE_RETRACT
            orbit_alternate = clockwise_orbit
            reason = '독립 판독 응답을 받지 못해 현재 공개 자세에서 더 작은 바깥·뒤쪽 동작을 확인합니다.'
            if fixed_base_arm:
                phase = GUIDE_FIXED_REAR
                fixed_smaller = True
                if fixed_stalled:
                    fixed_axis = 'wrist_yaw' if fixed_axis=='arm_extension' else 'arm_extension'
        else:
            item['independent_review'] = report['last_review'] = evidence
            if r1_orbit_view:
                view_state['last_reviewed_view'] = evidence.get('r1_head_view','unconfirmed')
                if view_phase and view_state['last_reviewed_view'] in ('grip_and_cloth','obstructed'):
                    park_view(evidence['evidence'])
            if evidence['source_anchor_lost'] or evidence['contact_issue']=='unsafe' or evidence['route']=='blocked':
                if user_closes:
                    return wait_for_user(evidence['evidence'])
                report.update(closure_reason='neck_dressing_review_hazard',closure_evidence=evidence['evidence'])
                publish(save_actions=True)
                return 'lost' if evidence['source_anchor_lost'] else 'uncertain'
            supported_route = evidence['anchor_retained'] and evidence['route']=='clear'
            if (over_head and supported_route and evidence.get('overhead_step')=='head_through'
                    and evidence.get('working_landmark') in ('neck_through','shoulders')):
                if user_closes:
                    return wait_for_user(evidence['evidence'])
                report.update(closure_reason='neck_through_visual',closure_evidence=evidence['evidence'])
                publish(save_actions=True)
                return 'neck_through_visual'
            if straight_rear:
                phase = (GUIDE_STRAIGHT_REAR if evidence['anchor_retained'] and evidence.get('fabric_slack')!='taut'
                         and evidence.get('fabric_motion')!='bunched'
                         and (not track_rear_line or line_tracking['within_corridor']) else GUIDE_SETTLE)
            elif base_yaw_rear:
                phase = (GUIDE_BASE_YAW_REAR if evidence['anchor_retained'] and evidence.get('fabric_slack')!='taut'
                         and evidence.get('fabric_motion')!='bunched' and not base_yaw_at_limit
                         and not base_yaw_failed else GUIDE_SETTLE)
            elif fixed_base_arm:
                adverse = evidence.get('fabric_slack')=='taut' or evidence.get('fabric_motion')=='bunched'
                if adverse:
                    phase = GUIDE_SETTLE
                    if (fixed_recent and evidence.get('arm_recovery')=='small_reverse'
                            and evidence['anchor_retained'] and evidence['route']=='clear'):
                        fixed_axis = fixed_recent['axis']
                        fixed_relief_sign = -int(np.sign(fixed_recent['normalized_velocity']))
                        phase = GUIDE_FIXED_REAR
                else:
                    phase = GUIDE_FIXED_REAR
                    fixed_smaller = (evidence['route']!='clear' or not evidence['anchor_retained']
                                     or evidence.get('fabric_slack')!='slack')
                    if fixed_stalled:
                        fixed_axis = 'wrist_yaw' if fixed_axis=='arm_extension' else 'arm_extension'
                fixed_stalled = False
            elif clockwise_orbit:
                rear_angle = _clockwise_rear_angle(geometry,obs)
                if (evidence.get('fabric_slack')=='taut' or evidence.get('fabric_motion')=='bunched'
                        or not 6.<rear_angle<=180.):
                    phase = GUIDE_SETTLE
                    orbit_lift_pending = False
                else:
                    phase = GUIDE_ORBIT
                    orbit_lift_pending = (over_head and supported_route and evidence.get('overhead_step')=='lift_once'
                                          and evidence.get('fabric_slack')=='slack')
                    latest_orbit = report.get('r0_guidance_motions',{}).get(GUIDE_ORBIT,{})
                    retained_slack = (continued_orbit and evidence['anchor_retained']
                                      and evidence.get('fabric_slack')=='slack'
                                      and latest_orbit.get('verified_direction') is True
                                      and latest_orbit.get('settled_step',0)>boundary)
                    if retained_slack and orbit_speed_scale == 1.:
                        orbit_alternate = False
                        orbit_outward = False
                    else:
                        orbit_alternate = (orbit_alternate or evidence['route']!='clear' or not evidence['anchor_retained']
                                           or evidence.get('fabric_slack')=='gently_straightened')
            elif (evidence['anchor_retained'] and evidence['route']=='clear'
                    and evidence.get('fabric_motion') in ('rearward','down_clear')):
                phase = GUIDE_LOWER
            else:
                phase = GUIDE_RETRACT
            reason = evidence['evidence']
        boundary = review_step
        review_step += AUTONOMOUS_CADENCE
        report['next_review_step'] = review_step
        publish(save_actions=True)


def _initial_arm_lower(folder, actor, sim, obs, report, actions, publish, *, operator_approved=False,
                       replaying=False):
    """Lower the restored R0 once, then independently review the settled fold."""
    practice.check_window()
    steps = 2
    item = dict(index=len(actions), start_step=0, phase=ARM_LOWER)
    if operator_approved:
        commands = {robot: dict.fromkeys(named_actions.CHANNELS, 0.) for robot in named_actions.ROBOTS}
        commands['robot_0']['lift'] = -ARM_LOWER_LIMIT
        evidence = ('110번의 첫 하강 명령을 재현합니다.' if replaying else
                    '운영자가 오버뷰에서 머리 위 공간을 확인하고 짧은 R0 하강을 승인했습니다.')
        decision = dict(purpose='adjust', worker=0, steps=steps, action=commands, views=['overview'],
                        support='anchor_only', route='operator_approved', evidence=evidence)
        item.update(model=None, effort=None, operator_authorized=True)
        report['operator_r0_lower'] = True
    else:
        report.update(activity='model_request', working_phase=ARM_LOWER, working_robot=0)
        publish()
        began = time.monotonic()
        result = _plan_wrist_probe(folder, actor, obs, ARM_LOWER, steps, report,
                                  'This is the restored terminal. Lower R0 once before continuing the lane plan.',
                                  matched_descent=True)
        decision = result['decision']
        item.update(model=result.get('model', report['model']), effort=result.get('effort', report['effort']),
                    actor_wall_s=round(time.monotonic()-began, 3))
        report.update(actor_calls=report.get('actor_calls', 0)+1, last_actor_wall_s=item['actor_wall_s'])
    item['decision'] = decision
    actions.append(item)
    report['decision_count'] = len(actions)
    clearance = _record_clearance(report, item, obs)

    def stop(reason, *, lost=False):
        report.update(closure_reason='initial_r0_lower_unconfirmed', closure_evidence=reason)
        publish()
        return obs, 'lost' if lost else 'uncertain'

    try:
        grips = atlas_skills.closed_grips(obs)
        if operator_approved:
            if grips != [True, False]:
                raise ValueError('The approved descent requires R0 closed and R1 open')
            action = validate_action(named_actions.pack(decision['action']), steps)
        else:
            action = _checked_wrist_probe(decision, ARM_LOWER, grips, steps)
        if decision['purpose'] == 'adjust' and not np.isclose(action[0,3], -ARM_LOWER_LIMIT, rtol=0, atol=1e-7):
            raise ValueError('Both lanes require the same bounded R0 lift command')
    except (KeyError, TypeError, ValueError) as exc:
        item['held_without_motion'] = str(exc)
        clearance['outcome'] = 'rejected'
        return stop(str(exc))
    if decision['purpose'] == 'stop':
        item['held_without_motion'] = decision['evidence'] or 'Downward clearance is unconfirmed'
        clearance['outcome'] = 'held'
        return stop(item['held_without_motion'], lost=decision['support']=='lost')

    report.update(activity='executing_action', working_phase=ARM_LOWER, working_robot=0)
    publish()
    before = obs
    obs, active = _dispatch(sim, action, steps, report, item, settling=False)
    if not active:
        raise RuntimeError('Initial R0 lowering did not reach its native acknowledgement')
    neutral = np.zeros((2,9), dtype=np.float32)
    obs, active = _dispatch(sim, neutral, gates.SETTLE, report, item, settling=True)
    if not active:
        raise RuntimeError('Initial R0 lowering did not reach its settled acknowledgement')
    report['autonomous_active_transitions'] += steps
    report['autonomous_neutral_transitions'] += gates.SETTLE
    pad_delta = 1000*(_r0_world_pad(obs)-_r0_world_pad(before))
    lift_delta = 1000*(np.asarray(obs['joint_position']).reshape(2,13)[0,3]
                       - np.asarray(before['joint_position']).reshape(2,13)[0,3])
    clearance.update(outcome='applied', lift_command=float(action[0,3]),
                     r0_lift_change_mm=round(float(lift_delta),3), r0_pad_change_world_mm=pad_delta.round(3).tolist())
    report['arm_lower_motion'] = dict(clearance, settled_step=sim.observation_step)
    grips = atlas_skills.closed_grips(obs)
    if grips != [True, False]:
        return stop('하강 후 그리퍼 상태가 복원 상태와 다릅니다.', lost=not grips[0])
    if not (lift_delta < -.15 and pad_delta[2] < -.15):
        return stop('정착 후 R0 리프트와 집게의 하강 변위를 확인하지 못했습니다.')
    report.update(activity='independent_review', working_phase=ARM_LOWER_CHECK)
    publish()
    proof = _review(folder, 0, sim.observation_step, item, grips, ARM_LOWER_CHECK, 0, anchor_robot=0)
    item['independent_review'] = report['initial_r0_lower_review'] = proof
    if not (proof['anchor_retained'] and proof['route']=='clear'):
        return stop(proof['evidence'], lost=proof['source_anchor_lost'])
    publish()
    return obs, None


def _run_repeated_r0_axis(folder, source, actor, sim, obs, report, actions, on_update):
    """Apply bounded single-axis R0 pulses and review their settled checkpoints."""
    from participant.ops import atlas_branch, atlas_plan_hold

    retracting = source.get('source_continuous_r0_retract') is True
    slackening = source.get('source_forward_slacken') is True
    phase = GUIDE_FORWARD_SLACKEN if slackening else GUIDE_RETRACT if retracting else ARM_LOWER
    review_phase = phase if slackening or retracting else ARM_LOWER_CHECK
    purpose = 'continuous_r0_forward' if slackening else 'continuous_r0_retract' if retracting else 'continuous_r0_lower'
    total_field = ('continued_r0_forward_mm' if slackening else 'continued_r0_retraction_mm'
                   if retracting else 'continued_r0_descent_mm')
    threshold = .10 if retracting or slackening else .15
    report.update(autonomous_active_transitions=0, autonomous_neutral_transitions=0)
    if slackening:
        report['source_forward_slacken'] = True
    elif retracting:
        report['source_continuous_r0_retract'] = True
    else:
        report.update(source_continuous_r0_lower=True, lower_review_origin=0)

    def publish():
        practice.write(folder/'actions.json',actions)
        gates.write_report(folder,report,on_update)

    if source.get('source_reconstruct_r0_lower') is True:
        archived = source['source_reconstruction']
        obs, result = _initial_arm_lower(folder,actor,sim,obs,report,actions,publish,operator_approved=True,replaying=True)
        if result:
            return result
        step = sim.observation_step
        drift = practice.pose_change(archived['reference_pose'],obs)
        report['reconstructed_lower_pose_drift'] = drift
        if step != archived['step'] or not practice.within_pose_limit(drift):
            raise RuntimeError('Replayed descent did not match the recorded settled 110 boundary')
        report.update(activity='independent_review', working_phase=ARM_LOWER_CHECK)
        publish()
        comparison = atlas_branch.review_neck_restore(
            folder/'reconstructed-lower-reviewer',
            [practice.OUT/archived['source_frame'], folder/'frames'/f'{step:06d}.jpg'],
            open_gripper_orbit=False, notes=(), r0_crown_continue=True)
        report['reconstructed_lower_comparison'] = comparison
        if not comparison.get('anchor_retained'):
            report.update(closure_reason='reconstructed_lower_anchor_unconfirmed', closure_evidence=comparison['evidence'])
            publish()
            return 'uncertain'
        report.update(lower_review_origin=step, activity='saving_review_slot')
        publish()
        report['reconstructed_lower_slot'] = atlas_branch.capture_review_slot(folder,sim,step,obs,source['source_group'])

    if slackening:
        start_base = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[0]
        arm_axis = _rotated_public_vector(start_base[3:],np.array([1.,0.,0.]))[:2]
        arm_axis /= np.linalg.norm(arm_axis)
        wearer = np.asarray(source['source_r0_rear_geometry']['center_world_xy'],dtype=float)
        initial_pad = _r0_world_pad(obs)[:2]

    def position(observation):
        if slackening:
            base_xy = np.asarray(observation['base_pose_world']).reshape(2,7)[0,:2]
            return -float(base_xy@arm_axis)
        if retracting:
            return float(np.asarray(observation['joint_position']).reshape(2,13)[0,4:8].sum())
        return float(_r0_world_pad(observation)[2])

    boundary = sim.observation_step
    initial_position = position(obs)
    next_review = boundary + AUTONOMOUS_CADENCE
    report.update(next_review_step=next_review, working_phase=phase, working_robot=0)
    publish()
    neutral = np.zeros((2,9),dtype=np.float32)
    action = neutral.copy()
    if slackening:
        action[0,0] = .035
    else:
        action[0,4 if retracting else 3] = -.02 if retracting else -ARM_LOWER_LIMIT/2
    steps = 2
    action = validate_action(action,steps)
    checked, valid = set(), {}

    def finish_on_feedback(note):
        report.update(closure_reason=f'{purpose}_operator_feedback', closure_evidence=note['observation'],
                      operator_plan_feedback=note)
        publish()
        return 'operator_feedback'

    def wait_on_contact(reason):
        def accept_note():
            note = report['plan_hold']['operator_feedback'][-1]
            return dict(outcome='continue',evidence=note['observation'],cue=note)

        reply = atlas_plan_hold.reassessment_hold(folder,report,sim,reason,accept_note,publish,operator_only=True)
        return finish_on_feedback(reply['cue'])

    while True:
        practice.check_window()
        step = sim.observation_step
        notes = atlas_plan_hold.live_frame_notes(folder,step,checked=checked,valid=valid)
        if notes:
            return finish_on_feedback(notes[-1])
        if atlas_skills.closed_grips(obs) != [True, False]:
            return wait_on_contact('R0 또는 R1 그리퍼 상태가 바뀌어 동작을 멈췄습니다.')
        before_position = position(obs)
        if retracting and before_position <= .004:
            return wait_on_contact('R0 팔의 남은 수축 범위가 작아 정착 자세에서 멈췄습니다.')
        if slackening:
            base = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[0]
            forward = _rotated_public_vector(base[3:],np.array([1.,0.,0.]))[:2]
            toward = wearer-base[:2]
            if np.linalg.norm(toward) <= .50 or float(forward@toward) < .8*np.linalg.norm(toward):
                return wait_on_contact('현재 자세에서 사람 쪽 전진 방향이나 베이스 여유가 부족합니다.')
            before_pad = _r0_world_pad(obs)[:2]
        item = dict(index=len(actions),start_step=step,phase=phase,model=None,effort=None,operator_authorized=True,
                    decision=dict(worker=0,steps=steps,purpose=purpose))
        actions.append(item)
        report.update(decision_count=len(actions), activity='executing_action', working_phase=phase)
        publish()
        obs, active = _dispatch(sim,action,steps,report,item,settling=False)
        if not active:
            raise RuntimeError('R0 pulse did not reach its native acknowledgement')
        obs, active = _dispatch(sim,neutral,gates.SETTLE,report,item,settling=True)
        if not active:
            raise RuntimeError('R0 pulse did not reach its settled acknowledgement')
        report['autonomous_active_transitions'] += steps
        report['autonomous_neutral_transitions'] += gates.SETTLE
        settled_position = position(obs)
        delta_mm = 1000*(settled_position-before_position)
        if slackening:
            pad = _r0_world_pad(obs)[:2]
            pad_forward = 1000*float((pad-before_pad)@arm_axis)
            item.update(r0_base_forward_mm=round(-delta_mm,3),r0_pad_forward_mm=round(pad_forward,3))
            report['continued_r0_pad_forward_mm'] = round(1000*float((pad-initial_pad)@arm_axis),3)
            delta_mm = max(delta_mm,-pad_forward)
        else:
            field = 'r0_telescope_change_mm' if retracting else 'r0_pad_vertical_change_mm'
            item[field] = round(delta_mm,3)
        report[total_field] = round(1000*(initial_position-settled_position),3)
        step = sim.observation_step
        periodic = step==next_review
        if periodic:
            report['activity'] = 'saving_review_slot'
            publish()
            slot = atlas_branch.capture_review_slot(folder,sim,step,obs,source['source_group'])
            item['review_slot'] = slot
            report['review_slots'].append(slot)
        if periodic or not delta_mm < -threshold:
            report.update(activity='independent_review', working_phase=review_phase)
            publish()
            review_options = {'slackening':True} if slackening else {'retracting':True} if retracting else {'lowering':True}
            proof = _review(folder,boundary,step,item,atlas_skills.closed_grips(obs),review_phase,0,
                            anchor_robot=0,**review_options)
            item['independent_review'] = report['last_review'] = proof
            if periodic:
                boundary, next_review = step, next_review+AUTONOMOUS_CADENCE
                report['next_review_step'] = next_review
            publish()
            if (not proof['anchor_retained'] or proof['route'] in ('blocked','unsafe')
                    or not delta_mm < -threshold):
                return wait_on_contact(proof['evidence'])
        publish()


def _run_r1_blue_edge_view(folder, source, actor, sim, obs, report, actions, on_update):
    from participant.ops import atlas_branch, atlas_plan_hold
    from participant.ops import atlas_r1_hem_regrasp as hem, atlas_r1_left_arm_view as view

    geometry = source['source_r0_rear_geometry']
    scales = practice.read(folder/'rollout/run_metadata.json')['public_interface']['action_scales']
    sleeve_side_view = source.get('source_r1_blue_sleeve_side_view') is True
    outward_view_only = source.get('source_r1_outward_view_only') is True
    outward_until_feedback = source.get('source_r1_outward_until_feedback') is True
    forward_line = source.get('source_r1_forward_line') is True
    clockwise_yaw = source.get('source_r1_clockwise_yaw') is True
    yaw_continue = source.get('source_r1_clockwise_yaw_continue') is True
    slow_clockwise_yaw = source.get('source_r1_slow_clockwise_yaw') is True
    gripper_forward = source.get('source_r1_gripper_forward') is True
    if outward_until_feedback and not outward_view_only:
        raise ValueError('Continuous R1 viewing requires the outward-only motion profile')
    if forward_line and not outward_until_feedback:
        raise ValueError('R1 front-line motion requires continued outward viewing')
    if clockwise_yaw and (not outward_until_feedback or forward_line or sleeve_side_view):
        raise ValueError('R1 clockwise yaw requires the continuous yaw-only profile')
    if yaw_continue and not clockwise_yaw:
        raise ValueError('Continued R1 yaw requires the clockwise yaw-only profile')
    if slow_clockwise_yaw and not yaw_continue:
        raise ValueError('Slow clockwise yaw requires the continued R1 yaw-only profile')
    if gripper_forward and (not outward_until_feedback or forward_line or clockwise_yaw or sleeve_side_view):
        raise ValueError('R1 gripper-forward translation requires its continuous translation-only profile')
    line_tracking = (view.gripper_forward_start(obs) if gripper_forward else
                     view.forward_line_start(geometry,obs) if forward_line else None)
    yaw_tracking = view.clockwise_yaw_start(obs,hold_current_arm=slow_clockwise_yaw) if clockwise_yaw else None
    held_arm = yaw_tracking['held_r1_joints'] if slow_clockwise_yaw else None
    continuous_purpose = 'yaw' if clockwise_yaw else 'shift'
    depth_reassessment = yaw_continue or gripper_forward
    reassessment_phase = view.GRIPPER_FORWARD if gripper_forward else view.CLOCKWISE_YAW
    motion_fault = ('R1 집게가 가리키는 방향의 직진 또는 열린 집게 간격을 정착 관측에서 확인하지 못했습니다.'
                    if gripper_forward else
                    'R1의 시계방향 회전, 회전 중심 또는 열린 집게 간격을 정착 관측에서 확인하지 못했습니다.')
    outward_bounded = outward_view_only and not outward_until_feedback
    side_view_pending = sleeve_side_view
    neutral = np.zeros((2,9),dtype=np.float32)
    boundary, next_review = 0, AUTONOMOUS_CADENCE
    checked, valid = set(), {}
    outward_travel, outward_pulses = 0., 0
    pending_outward_review = None
    report.update(source_guidance_phase=campaign.R1_BLUE_EDGE_VIEW_PHASE,working_phase=campaign.R1_BLUE_EDGE_VIEW_PHASE,
                  working_robot=1,r0_rear_geometry=geometry,next_review_step=next_review,
                  autonomous_active_transitions=0,autonomous_neutral_transitions=0)
    if sleeve_side_view:
        report['source_r1_blue_sleeve_side_view'] = True
    if outward_view_only and clockwise_yaw:
        report.update(source_r1_outward_view_only=True,source_r1_clockwise_yaw=True,
                      working_phase=view.CLOCKWISE_YAW,r1_clockwise_yaw_tracking=yaw_tracking)
    elif outward_view_only:
        report.update(source_r1_outward_view_only=True,r1_outward_view_travel_mm=0.,r1_outward_view_pulses=0)
    if outward_until_feedback:
        report['source_r1_outward_until_feedback'] = True
    if forward_line:
        report.update(source_r1_forward_line=True,r1_forward_line_tracking=line_tracking)
    if yaw_continue:
        report['source_r1_clockwise_yaw_continue'] = True
    if slow_clockwise_yaw:
        report['source_r1_slow_clockwise_yaw'] = True
    if gripper_forward:
        report.update(source_r1_gripper_forward=True,working_phase=view.GRIPPER_FORWARD,
                      r1_gripper_forward_tracking=line_tracking)

    def publish():
        practice.write(folder/'actions.json',actions)
        gates.write_report(folder,report,on_update)

    def finish(note):
        reason = 'r1_gripper_forward_operator_feedback' if gripper_forward else 'r1_blue_edge_operator_feedback'
        report.update(closure_reason=reason,operator_plan_feedback=note,
                      closure_evidence=note['observation'])
        publish()
        return 'operator_feedback'

    def notes():
        return atlas_plan_hold.live_frame_notes(folder,sim.observation_step,checked=checked,valid=valid)

    def hold(reason, *, ready=False, cause='safety_stop'):
        report['r1_blue_edge_position'] = dict(ready_for_operator=ready,step=sim.observation_step,evidence=reason)
        publish()
        if current_notes := notes():
            return finish(current_notes[-1])
        if depth_reassessment:
            report.update(closure_reason=f'{reassessment_phase}_{cause}',closure_evidence=reason)
            publish()
            return 'uncertain'

        def accept_note():
            note = report['plan_hold']['operator_feedback'][-1]
            return dict(outcome='continue',evidence=note['observation'],cue=note)

        reply = atlas_plan_hold.reassessment_hold(folder,report,sim,reason,accept_note,publish,operator_only=True)
        return finish(reply['cue'])

    def observe(*, independent=False, reassess=None):
        step = sim.observation_step
        report['activity'] = ('replanning_on_same_frame' if reassess is not None else
                              'independent_review' if independent else 'model_request')
        publish()
        suffix = '-reassess' if reassess is not None else ''
        reviewer = practice.make_actor(folder/f'blue-edge-review-{step:06d}{suffix}') if independent else actor
        try:
            return view.observe_blue_tip(folder,reviewer,obs,
                                         previous_panel=folder/'frames'/f'{boundary:06d}.jpg' if step>boundary else None,
                                         judging=independent,sleeve_side_view=sleeve_side_view,
                                         side_view_pending=side_view_pending,outward_view_only=outward_view_only,
                                         outward_until_feedback=outward_until_feedback,forward_line=forward_line,
                                         clockwise_yaw=clockwise_yaw,yaw_depth=yaw_continue,
                                         gripper_forward=gripper_forward,reassess=reassess,
                                         slow_clockwise_yaw=slow_clockwise_yaw,
                                         single_yaw_pulse=slow_clockwise_yaw and reassess is not None)
        finally:
            if independent:
                reviewer.close()

    def review_path(*, independent=False):
        nonlocal obs
        if not depth_reassessment:
            return observe(independent=independent)
        try:
            first = observe(independent=independent)
        except (ActorError,TimeoutError,TimeoutExpired) as exc:
            if notes():
                raise
            first = None
            reason = f'Prior review unavailable ({type(exc).__name__}).'
        else:
            if (view.continuous_motion_approved(first,continuous_purpose) or first['route'] in ('blocked','unsafe')
                    or first.get('support')=='lost' or notes()):
                return first
            reason = first['evidence']
        practice.check_window()
        step = sim.observation_step
        current = sim.dispatch('observe',{})
        if sim.observation_step!=step or current['simulation_time_s']!=obs['simulation_time_s']:
            raise RuntimeError('Stationary R1 reassessment changed the native boundary')
        obs = current
        retry = dict(step=step,first_review=first,reason=reason)
        report.setdefault(f'{reassessment_phase}_reassessments',[]).append(retry)
        try:
            proof = observe(independent=True,reassess=reason)
        except (ActorError,TimeoutError,TimeoutExpired) as exc:
            retry['error'] = type(exc).__name__
            raise
        retry['review'] = proof
        return proof

    while True:
        practice.check_window()
        if current_notes := notes():
            return finish(current_notes[-1])
        if atlas_skills.closed_grips(obs)!=[True,False]:
            return hold('R0 파지 또는 R1 열린 집게 상태가 바뀌었습니다.')
        if outward_bounded and (outward_travel >= R1_OUTWARD_VIEW_TRAVEL_MM or outward_pulses >= R1_OUTWARD_VIEW_MAX_PULSES):
            try:
                proof = observe(independent=True)
            except (ActorError,TimeoutError,TimeoutExpired) as exc:
                return hold(f'바깥쪽 이동은 마쳤으나 천과 집게 사이 간격을 독립적으로 확인하지 못했습니다. {exc}')
            report['r1_blue_edge_review'] = proof
            separated = proof['purpose']=='ready' and proof['anchor_retained'] and proof['route']=='clear'
            return hold(proof['evidence'],ready=separated)
        if pending_outward_review is None:
            try:
                directive = review_path()
            except (ActorError,TimeoutError,TimeoutExpired) as exc:
                subject = ('R1 집게 방향 직진 경로' if gripper_forward else
                           'R1 회전 경로' if yaw_continue else '현재 파란 끝단과 접근 경로')
                return hold(f'{subject} 판독을 완료하지 못했습니다. {exc}',cause='review_unavailable')
            report['actor_calls'] = report.get('actor_calls',0)+1
            report['last_actor_wall_s'] = directive['reviewer_wall_s']
        else:
            directive, pending_outward_review = pending_outward_review, None
        report['r1_blue_edge_plan'] = directive
        if (outward_until_feedback and not (clockwise_yaw or gripper_forward) and directive['anchor_retained']
                and (directive['route']=='clear' or view.outward_overlap_only(directive))):
            directive = dict(directive,purpose='shift')
        if side_view_pending and directive['purpose'] not in ('shift','yaw'):
            return hold(f"왼쪽 소매 끝의 측면 시야를 확보할 안전한 이동을 확인하지 못했습니다. {directive['evidence']}")
        if depth_reassessment and not view.continuous_motion_approved(directive,continuous_purpose):
            cause = 'safety_stop' if directive['route'] in ('blocked','unsafe') or directive.get('support')=='lost' else 'route_unverified'
            return hold(directive['evidence'],cause=cause)
        if clockwise_yaw and directive['purpose']!='yaw':
            return hold(f"R1의 다음 제자리 시계방향 회전 경로를 확인하지 못했습니다. {directive['evidence']}")
        if outward_view_only and directive['purpose']!=continuous_purpose:
            return hold(f"천과 열린 집게의 간격을 유지하는 다음 바깥쪽 이동을 확인하지 못했습니다. {directive['evidence']}")
        if not outward_view_only and view.blue_tip_ready(directive,obs):
            try:
                proof = observe(independent=True)
            except (ActorError,TimeoutError,TimeoutExpired) as exc:
                return hold(f'열린 집게의 대기 위치를 독립적으로 확인하지 못했습니다. {exc}')
            report['r1_blue_edge_review'] = proof
            return hold(proof['evidence'],ready=view.blue_tip_ready(proof,obs))
        if directive['purpose'] in ('ready','hold'):
            return hold(directive['evidence'])

        # A clear outward corridor can use the full measured positioning batch.
        pulses = (1 if directive.get('single_yaw_pulse') else AUTONOMOUS_CADENCE if outward_until_feedback
                  else R1_OUTWARD_VIEW_MAX_PULSES if outward_bounded
                  else 3 if directive['purpose']=='shift' else 1)
        for _ in range(pulses):
            practice.check_window()
            if current_notes := notes():
                return finish(current_notes[-1])
            start = sim.observation_step
            count = gates.batched_draw_steps(next_review-start,gates.SETTLE)
            try:
                action,plan = view.blue_tip_action(geometry,obs,directive,scales,count,
                                                   outward_view_only=outward_view_only,
                                                   outward_until_feedback=outward_until_feedback,
                                                   forward_line=line_tracking,clockwise_yaw=clockwise_yaw,
                                                   gripper_forward=gripper_forward,clockwise_held_arm=held_arm)
            except ValueError as exc:
                return hold(f"{directive['evidence']} 이동 검증에서 보류했습니다. {exc}")
            if np.any(action[0]) or action[1,8]!=0:
                raise RuntimeError('R1 blue-tip positioning cannot move R0 or command either gripper')
            if clockwise_yaw and (np.any(action[1,:2]) or np.any(action[1,3:]) or action[1,2]>=0):
                raise RuntimeError('R1 clockwise viewing requires only negative chassis yaw')
            if outward_view_only and not clockwise_yaw and np.any(action[1,2:]):
                raise RuntimeError('R1 outward viewing cannot turn or move arm joints')
            phase = plan.get('motion_phase',campaign.R1_BLUE_EDGE_VIEW_PHASE)
            item = dict(index=len(actions),start_step=start,phase=phase,model=directive.get('model'),
                        effort=directive.get('effort'),decision=dict(worker=1,steps=count,**plan))
            if directive.get('single_yaw_pulse'):
                item['single_yaw_authorization'] = True
            actions.append(item)
            report.update(decision_count=len(actions),activity='executing_action')
            publish()
            before = obs
            moved, active = _dispatch(sim,action,count,report,item,settling=False)
            if not active:
                raise RuntimeError('Open R1 positioning did not reach its native acknowledgement')
            obs, active = _dispatch(sim,neutral,gates.SETTLE,report,item,settling=True)
            if not active:
                raise RuntimeError('Open R1 positioning did not reach its settled acknowledgement')
            report['autonomous_active_transitions'] += count
            report['autonomous_neutral_transitions'] += gates.SETTLE
            if clockwise_yaw:
                motion = view.measure_clockwise_yaw(geometry,before,moved,obs,plan,yaw_tracking,continuous=yaw_continue)
            elif forward_line or gripper_forward:
                motion = view.measure_forward_line(geometry,before,moved,obs,plan,line_tracking,gripper_forward=gripper_forward)
            elif phase in view.PHASES:
                motion = view.measure(geometry,before,obs,phase,plan)
            else:
                motion = hem.measure(geometry,before,obs,hem.APPROACH,plan)
            r0_drift = float(1000*np.linalg.norm(hem._world_pad(obs,0)-hem._world_pad(before,0)))
            motion['r0_pad_world_drift_mm'] = round(r0_drift,3)
            direction_ok = motion['verified_direction'] and r0_drift < 5. and atlas_skills.closed_grips(obs)==[True,False]
            if outward_view_only and not (clockwise_yaw or gripper_forward):
                start_clearance = view._clearance(geometry,before)
                measured = motion['measured_clearance']
                separation_increased = all(measured[key]>start_clearance[key] for key in
                                           ('grasp_wearer_m','fingertip_wearer_m','fingertip_r0_m'))
                motion['outward_separation_increased'] = separation_increased
                direction_ok = direction_ok and separation_increased and motion['radial_change_mm']>0.
                outward_travel += motion['r1_base_translation_mm']
                outward_pulses += 1
                report.update(r1_outward_view_travel_mm=round(outward_travel,3),r1_outward_view_pulses=outward_pulses)
            item['measured_motion'] = report['last_r1_blue_edge_motion'] = motion
            if side_view_pending and direction_ok and phase in view.PHASES:
                side_view_pending = False
                report['r1_blue_sleeve_side_view_motion'] = dict(motion,phase=phase,step=sim.observation_step)
            if sim.observation_step==next_review:
                report['activity'] = 'saving_review_slot'
                publish()
                slot = atlas_branch.capture_review_slot(folder,sim,next_review,obs,source['source_group'])
                report.setdefault('review_slots',[]).append(slot)
                item['review_slot'] = slot
                try:
                    proof = review_path(independent=True) if direction_ok or not depth_reassessment else observe(independent=True)
                except (ActorError,TimeoutError,TimeoutExpired) as exc:
                    return hold(f'R1 위치 이동의 정기 판독을 완료하지 못했습니다. {exc}',cause='review_unavailable')
                item['independent_review'] = report['last_review'] = dict(
                    proof,review_kind=campaign.R1_BLUE_EDGE_VIEW_PHASE,settled_step=next_review,
                    review_span=[boundary,next_review],start_step=start,action_end_step=item['action_end_step'])
                boundary, next_review = next_review, next_review+AUTONOMOUS_CADENCE
                report['next_review_step'] = next_review
                if outward_until_feedback:
                    if depth_reassessment and not direction_ok:
                        return hold(motion_fault)
                    if not direction_ok or not proof['anchor_retained'] or proof['route'] in ('blocked','unsafe'):
                        cause = ('route_unverified' if depth_reassessment and proof['route'] not in ('blocked','unsafe')
                                 and proof.get('support')!='lost' else 'safety_stop')
                        return hold(proof['evidence'],cause=cause)
                    pending_outward_review = proof
                elif (not direction_ok or view.blue_tip_ready(proof,obs) or not proof['anchor_retained']
                        or proof['route'] in ('blocked','unsafe')):
                    return hold(proof['evidence'],ready=direction_ok and view.blue_tip_ready(proof,obs))
                publish()
                break
            if not direction_ok:
                if clockwise_yaw or gripper_forward:
                    return hold(motion_fault)
                return hold('R1의 안전한 이동 방향이나 열린 집게 상태를 정착 관측에서 확인하지 못했습니다.')
            publish()
            if outward_bounded and (outward_travel >= R1_OUTWARD_VIEW_TRAVEL_MM or outward_pulses >= R1_OUTWARD_VIEW_MAX_PULSES):
                break


def _review_r1_extension(folder, phase, previous, step, item):
    from participant.ops import atlas_branch

    fields = dict(support=_enum('retained','lost','unclear'),
                  contact=_enum('none','obstruction','snag','unclear'),
                  views=_views(),evidence={'type':'string'})
    prompt = (f'Compare the two five-camera public panels at transitions {previous} and {step}. R0 holds '
              'its original fold. R1 only lengthens its arm with an open gripper, unchanged lift and wrist '
              'settings and no chassis command. Using current geometry and wrist views, report obstruction '
              'only for directly visible interference with the wearer, chair, other robot or arm mechanism. '
              'Report snag only for visibly caught, dragged or tensed cloth. While the open pads approach '
              'fabric, projected overlap, a cropped object, missing depth, or simple proximity do not show '
              'actual obstruction or lost support. Use unclear when visibility is insufficient. Identify '
              'actual loss of the original R0 fold only if confirmed in the R0 wrist, and describe the '
              'visible scene in Korean. No grasp or target identification is needed.')
    panels = [folder/'frames'/f'{value:06d}.jpg' for value in (previous,step)]
    result = atlas_branch._fast_visual_call(folder/f'r1-extension-review-{step:06d}',panels,prompt,fields,())
    proof = dict(result['decision'])
    views = set(proof['views'])
    grounded = views<=set(CAMERAS) and bool(proof['evidence'].strip())
    obstruction = (grounded and proof['contact'] in ('obstruction','snag') and 'robot_1_wrist' in views
                   and bool(views & GEOMETRY_VIEWS))
    lost = grounded and proof['support']=='lost' and 'robot_0_wrist' in views
    return dict(proof,review_kind=phase,settled_step=step,start_step=item['start_step'],
                action_end_step=item['action_end_step'],review_span=[previous,step],
                verified_obstruction=bool(obstruction),source_anchor_lost=bool(lost),
                model=result.get('model'),effort=result.get('effort'))


def _run_r1_continuous_arm_extension(folder, source, sim, obs, report, actions, on_update):
    from participant.ops import atlas_branch, atlas_plan_hold
    from participant.ops.atlas_r1_hem_regrasp import _r1_joint_values, _world_pad

    if source.get('source_r1_continuous_arm_extension') is not True:
        raise ValueError('R1 continuous extension requires its approved source configuration')
    phase = campaign.R1_CONTINUOUS_ARM_EXTENSION_PHASE
    steps = 2
    neutral = np.zeros((2,9),dtype=np.float32)
    action = neutral.copy()
    action[1,4] = R1_EXTENSION_SPEED
    action = validate_action(action,steps)
    origin = _r1_joint_values(obs)
    bases = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)
    origin_base = bases[1,:3]
    axis = _rotated_public_vector(bases[1,3:],np.array([1.,0.,0.]))
    joints_to_keep = [0,2,3,4]
    fixed_limits = np.array([.007,.05,.05,.05])
    checked, valid = set(), {}
    boundary, next_review = 0, AUTONOMOUS_CADENCE
    report.update(source_r1_continuous_arm_extension=True,source_guidance_phase=phase,working_phase=phase,
                  working_robot=1,next_review_step=next_review,r1_extension_mm=0.,
                  autonomous_active_transitions=0,autonomous_neutral_transitions=0)

    def publish():
        practice.write(folder/'actions.json',actions)
        gates.write_report(folder,report,on_update)

    def finish(cause,evidence,*,status='uncertain'):
        report.update(closure_reason=f'{phase}_{cause}',closure_evidence=evidence)
        publish()
        return status

    pending = {}
    deferred = None
    reviewer = ThreadPoolExecutor(max_workers=2,thread_name_prefix='r1-extension-review')

    def collect_reviews():
        hazard = None
        for job,item in tuple(pending.items()):
            if not job.done():
                continue
            del pending[job]
            try:
                proof = job.result()
            except Exception as exc:
                item['review_error'] = f'{type(exc).__name__}: {exc}'
                item['review_status'] = 'unavailable'
                continue
            item['independent_review'] = proof
            item['review_status'] = 'completed'
            if proof['settled_step'] >= report.get('last_review',{}).get('settled_step',-1):
                report['last_review'] = proof
            if proof['source_anchor_lost'] or proof['verified_obstruction']:
                hazard = proof
        return hazard

    def schedule_review():
        nonlocal deferred
        if deferred is not None and len(pending)<2:
            previous,step,item = deferred
            deferred = None
            job = reviewer.submit(_review_r1_extension,folder,phase,previous,step,item.copy())
            pending[job] = item
            item['review_status'] = 'running'

    try:
        try:
            while True:
                practice.check_window()
                start = sim.observation_step
                notes = atlas_plan_hold.live_frame_notes(folder,start,checked=checked,valid=valid)
                if notes:
                    report['operator_plan_feedback'] = notes[-1]
                    return finish('operator_feedback',notes[-1]['observation'],status='operator_feedback')
                if proof := collect_reviews():
                    cause = 'anchor_lost' if proof['source_anchor_lost'] else 'obstruction'
                    return finish(cause,proof['evidence'])
                schedule_review()
                if atlas_skills.closed_grips(obs)!=[True,False]:
                    return finish('grip_changed','R0 파지 또는 R1 열린 집게 상태가 바뀌었습니다.')
                control = np.asarray(obs['controller_target'],dtype=float).reshape(2,9)[1,1]
                if control>=R1_EXTENSION_LIMIT_M-1e-4:
                    if _r1_joint_values(obs)[1]<R1_EXTENSION_LIMIT_M-.008:
                        return finish('motion_unverified','팔의 연장 목표는 한계에 도달했으나 실측 위치는 따라가지 못했습니다.')
                    return finish('physical_limit','R1 팔이 네이티브 최대 연장 목표에 도달했습니다.',status='completed')
                before = obs
                item = dict(index=len(actions),start_step=start,phase=phase,operator_authorized=True,model=None,effort=None,
                            decision=dict(purpose=phase,worker=1,axis='arm_extension',sign=1,steps=steps,
                                          expected_grips=[True,False]))
                actions.append(item)
                report.update(decision_count=len(actions),activity='executing_action')
                publish()
                moved,active = _dispatch(sim,action,steps,report,item,settling=False)
                if not active:
                    raise RuntimeError('R1 telescope pulse was not acknowledged')
                obs,active = _dispatch(sim,neutral,gates.SETTLE,report,item,settling=True)
                if not active:
                    raise RuntimeError('R1 telescope settling was not acknowledged')
                report['autonomous_active_transitions'] += steps
                report['autonomous_neutral_transitions'] += gates.SETTLE

                joints = _r1_joint_values(obs)
                delta = 1000*(joints[1]-_r1_joint_values(before)[1])
                pad = 1000*(_world_pad(obs,1)-_world_pad(before,1))
                forward = float(pad@axis)
                side = float(np.linalg.norm(pad-forward*axis))
                base,settled = (np.asarray(frame['base_pose_world'],dtype=float).reshape(2,7) for frame in (before,obs))
                chassis = 1000*np.linalg.norm(settled[:,:3]-base[:,:3],axis=1)
                unit = [value[:,3:]/np.linalg.norm(value[:,3:],axis=1,keepdims=True) for value in (base,settled)]
                rotation = np.degrees(2*np.arccos(np.clip(np.abs(np.sum(unit[0]*unit[1],axis=1)),0.,1.)))
                joint_drift = np.abs(joints[joints_to_keep]-origin[joints_to_keep])
                anchor = 1000*float(np.linalg.norm(_world_pad(obs,0)-_world_pad(before,0)))
                center_drift = 1000*float(np.linalg.norm(settled[1,:3]-origin_base))
                fixed = (atlas_skills.closed_grips(moved)==atlas_skills.closed_grips(obs)==[True,False]
                         and np.max(chassis)<5. and np.max(rotation)<.35 and anchor<5.
                         and np.all(joint_drift<fixed_limits))
                progress = min(delta,forward)>.20 and side<max(2.5,.5*forward)
                motion = dict(telescope_delta_mm=round(delta,3),pad_forward_mm=round(forward,3),
                              pad_cross_mm=round(side,3),r0_pad_drift_mm=round(anchor,3),
                              chassis_drift_mm=chassis.round(3).tolist(),chassis_rotation_deg=rotation.round(4).tolist(),
                              r1_fixed_joint_drift=joint_drift.round(6).tolist(),r1_base_offset_mm=round(center_drift,3),
                              verified_direction=bool(fixed and progress))
                item['measured_motion'] = report['last_r1_extension_motion'] = motion
                report.update(r1_extension_mm=round(1000*(joints[1]-origin[1]),3),
                              r1_telescope_position_mm=round(1000*joints[1],3))
                step = sim.observation_step
                if step==next_review:
                    report['activity'] = 'saving_review_slot'
                    publish()
                    slot = atlas_branch.capture_review_slot(folder,sim,step,obs,source['source_group'])
                    report.setdefault('review_slots',[]).append(slot)
                    item['review_slot'] = slot
                    if deferred is not None:
                        deferred[2]['review_status'] = 'superseded'
                    deferred = (boundary,step,item)
                    item['review_status'] = 'queued'
                    schedule_review()
                    boundary, next_review = step,step+AUTONOMOUS_CADENCE
                    report['next_review_step'] = next_review
                if not fixed:
                    return finish('fixed_pose_fault','정착 관측에서 집게 상태, R0 파지 자세 또는 고정한 관절을 유지하지 못했습니다.')
                if not progress:
                    target = np.asarray(obs['controller_target'],dtype=float).reshape(2,9)[1,1]
                    if target>=R1_EXTENSION_LIMIT_M-1e-4 and joints[1]>=R1_EXTENSION_LIMIT_M-.008:
                        return finish('physical_limit','R1 팔의 네이티브 연장 한계에 도달했습니다.',status='completed')
                    return finish('motion_unverified','전진 명령 뒤 R1 팔과 열린 집게의 실제 전진을 확인하지 못했습니다.')
                publish()
        finally:
            collect_reviews()
            if deferred is not None:
                deferred[2]['review_status'] = 'cancelled_after_stop'
            for job,item in pending.items():
                item['review_status'] = 'cancelled_after_stop' if job.cancel() else 'in_progress_at_stop'
            publish()
    finally:
        reviewer.shutdown(wait=False,cancel_futures=True)


def _run_r1_vertical_yellow(folder, source, actor, sim, obs, report, actions, on_update):
    from participant.ops import atlas_branch, atlas_plan_hold, atlas_r1_vertical_yellow as skill
    from participant.ops.atlas_r1_hem_regrasp import CLOSE_CAPTURE_STEPS

    if source.get('source_r1_vertical_yellow_grasp') is not True:
        raise ValueError('R1 vertical yellow grasp requires its immutable source profile')
    straight = source.get('source_r1_straight_cloth_grasp') is True
    grasp_at_pose = source.get('source_r1_grasp_at_pose') is True
    operator_extend = source.get('source_r1_operator_extend_and_grasp') is True
    operator_yaw = source.get('source_r1_operator_yaw_and_grasp') is True
    operator_close = source.get('source_r1_operator_close') is True
    operator_extend_before_close = source.get('source_r1_operator_extend_before_close') is True
    native_close = operator_close or operator_extend_before_close
    operator_decides = operator_extend or operator_yaw
    if ((straight and grasp_at_pose) or (operator_decides and not straight) or (operator_extend and operator_yaw)
            or (native_close and (straight or grasp_at_pose or operator_decides))
            or (operator_close and operator_extend_before_close)):
        raise ValueError('R1 capture requires one approved approach or at-pose profile')
    capture_only = grasp_at_pose or operator_yaw or native_close
    hold_r1_joints = straight or grasp_at_pose or native_close
    skill_options = {'grasp_at_pose':True} if capture_only else {'straight':True} if straight else {}
    geometry = source['source_r0_rear_geometry']
    scales = practice.read(folder/'rollout/run_metadata.json')['public_interface']['action_scales']
    neutral = np.zeros((2,9),dtype=np.float32)
    alignment_axes = (3,5,6)
    alignment_joints = (3,8,9)
    alignment_rates = np.array([scales['LIFT_RATE'],scales['WRIST_RATE'],scales['WRIST_RATE']])
    alignment_limits = np.array([.18,.80,.35])
    initial_joints = np.asarray(obs['joint_position'],dtype=float).reshape(2,13)[1]
    origin_alignment = initial_joints[list(alignment_joints)]
    fixed_joints = (*alignment_joints,10)
    origin_base = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[1,:3]
    phase = skill.CLOSE if capture_only else skill.EXTEND if straight or skill.vertical(obs) else skill.ROLL
    boundary, next_review = 0, AUTONOMOUS_CADENCE
    before_close, verify_at, directive = None, None, None
    approach_pulses = 0
    checked, valid = set(), {}
    report.update(source_r1_vertical_yellow_grasp=True,source_guidance_phase=campaign.R1_VERTICAL_YELLOW_GRASP_PHASE,
                  working_phase=phase,working_robot=1,r0_rear_geometry=geometry,next_review_step=next_review,
                  autonomous_active_transitions=0,autonomous_neutral_transitions=0)
    if straight:
        report['source_r1_straight_cloth_grasp'] = True
    if grasp_at_pose:
        report['source_r1_grasp_at_pose'] = True
    if operator_extend:
        report['source_r1_operator_extend_and_grasp'] = True
    if operator_yaw:
        report['source_r1_operator_yaw_and_grasp'] = True
    if operator_close:
        report['source_r1_operator_close'] = True
    if operator_extend_before_close:
        report['source_r1_operator_extend_before_close'] = True

    def publish():
        practice.write(folder/'actions.json',actions)
        gates.write_report(folder,report,on_update)

    def finish(cause, evidence, *, status='uncertain'):
        report.update(closure_reason=f'r1_vertical_yellow_grasp_{cause}',closure_evidence=evidence,
                      terminal_r1_gripper_closed=atlas_skills.closed_grips(obs)[1])
        publish()
        return status

    def operator_note():
        notes = atlas_plan_hold.live_frame_notes(folder,sim.observation_step,checked=checked,valid=valid)
        if not notes:
            return None
        report['operator_plan_feedback'] = notes[-1]
        return finish('operator_feedback',notes[-1]['observation'],status='operator_feedback')

    def decision_pause(cause,evidence):
        if not operator_decides:
            return finish(cause,evidence)
        report['r1_grasp_operator_decision'] = dict(step=sim.observation_step,cause=cause,evidence=evidence)
        publish()
        if result := operator_note():
            return result

        def accept_note():
            note = report['plan_hold']['operator_feedback'][-1]
            return dict(outcome='continue',evidence=note['observation'],cue=note)

        result = atlas_plan_hold.reassessment_hold(folder,report,sim,evidence,accept_note,publish,operator_only=True)
        report['operator_plan_feedback'] = result['cue']
        return finish('operator_feedback',result['cue']['observation'],status='operator_feedback')

    def review(stage, *, independent, retry=False):
        step = sim.observation_step
        activity = 'replanning_on_same_frame' if retry else 'independent_review' if independent else 'model_request'
        report.update(activity=activity,working_phase=stage)
        publish()
        key = f'vertical-yellow-review-{step:06d}' + ('-recheck' if retry else '')
        reviewer = practice.make_actor(folder/key) if independent else actor
        options = dict(skill_options)
        if operator_extend and stage==skill.EXTEND and step==0:
            options['operator_local_step'] = True
        try:
            previous = before_close if stage==skill.VERIFY else folder/'frames'/f'{boundary:06d}.jpg' if step>boundary else None
            result = skill.observe(folder,reviewer,obs,phase=stage,previous_panel=previous,**options)
        finally:
            if independent:
                reviewer.close()
        report['last_r1_vertical_yellow_review'] = result
        return result

    def assess(stage, *, independent):
        nonlocal obs
        try:
            first = review(stage,independent=independent)
        except (ActorError,TimeoutError,TimeoutExpired) as exc:
            first, reason = None, str(exc)
        else:
            if (first['route'] in ('blocked','unsafe') or first.get('support')=='lost'
                    or (first['route']=='clear' and first['anchor_retained']
                        and (first['purpose']!='hold' or first.get('capture_missed') is True))):
                return first
            reason = first['evidence']
        practice.check_window()
        step = sim.observation_step
        current = sim.dispatch('observe',{})
        if sim.observation_step!=step or current['simulation_time_s']!=obs['simulation_time_s']:
            raise RuntimeError('R1 vertical yellow grasp reassessment changed the native boundary')
        obs = current
        log = dict(step=step,phase=stage,first_review=first,reason=reason)
        report.setdefault('r1_vertical_yellow_reassessments',[]).append(log)
        proof = review(stage,independent=True,retry=True)
        log['review'] = proof
        return proof

    def execute(stage, action, count, plan, proof, *, settle_steps=0):
        nonlocal obs
        start = sim.observation_step
        item = dict(index=len(actions),start_step=start,phase=stage,model=proof.get('model'),effort=proof.get('effort'),
                    decision=dict(plan,worker=1,steps=count))
        if native_close and stage in (skill.EXTEND,skill.CLOSE):
            item['operator_authorized'] = True
        actions.append(item)
        report.update(decision_count=len(actions),activity='executing_action',working_phase=stage)
        publish()
        before = obs
        obs,active = _dispatch(sim,action,count,report,item,settling=False)
        if not active:
            raise RuntimeError('R1 vertical yellow grasp action was not acknowledged')
        if settle_steps:
            obs,active = _dispatch(sim,neutral,settle_steps,report,item,settling=True)
            if not active:
                raise RuntimeError('R1 vertical yellow grasp settling was not acknowledged')
        if np.any(action):
            report['autonomous_active_transitions'] += count
            report['autonomous_neutral_transitions'] += settle_steps
        else:
            item.update(neutral_steps=count,settled_step=sim.observation_step)
            report['autonomous_neutral_transitions'] += count
        motion = skill.measure(geometry,before,obs,stage,plan)
        current_base = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[1,:3]
        drift = 1000*float(np.linalg.norm(current_base-origin_base))
        motion.update(r1_base_offset_mm=round(drift,3),grippers_after=atlas_skills.closed_grips(obs))
        motion['verified_direction'] = bool(motion['verified_direction'] and drift<10.
                                            and motion['grippers_after']==plan['expected_grips'])
        if hold_r1_joints:
            current = np.asarray(obs['joint_position'],dtype=float).reshape(2,13)[1,list(fixed_joints)]
            change = np.abs(current-initial_joints[list(fixed_joints)])
            motion['r1_fixed_joint_drift'] = change.round(6).tolist()
            motion['verified_direction'] = bool(motion['verified_direction'] and np.all(change<[.004,.035,.035,.035])
                                                and (stage!=skill.EXTEND or skill.vertical(obs)))
        item['measured_motion'] = report['last_r1_vertical_yellow_motion'] = motion
        publish()
        return motion['verified_direction']

    if native_close:
        practice.check_window()
        if result := operator_note():
            return result
        if sim.observation_step!=0 or atlas_skills.closed_grips(obs)!=[True,False] or not skill.vertical(obs):
            return finish('source_posture_unverified','복원한 R0 닫힘과 R1의 열린 위아래 집게 자세가 일치하지 않습니다.')
        if operator_extend_before_close:
            from participant.ops import atlas_r1_left_arm_view as view

            steps = 2
            rate = float(scales['ARM_RATE'])
            if not np.isfinite(rate) or rate<=0.:
                raise ValueError('The native R1 extension rate must be finite and positive')
            extension_plan = dict(purpose='operator_extend_before_close',axis='arm_extension',sign=1,
                                  expected_grips=[True,False])
            while sim.observation_step<R1_PRE_CLOSE_TRANSITIONS:
                practice.check_window()
                if result := operator_note():
                    return result
                target = np.asarray(obs['controller_target'],dtype=float).reshape(2,9)[1,1]
                speed = min(R1_PRE_CLOSE_EXTENSION_SPEED,(R1_EXTENSION_LIMIT_M-target)/(rate*.05*steps))
                length = speed*rate*.05*steps
                if not np.isfinite(length) or length<=.0002:
                    return finish('physical_limit','R1 팔의 남은 네이티브 연장 범위가 부족해 닫기 전에 정지했습니다.')
                projected = dict(obs,grasp_pose_base=np.asarray(obs['grasp_pose_base'],dtype=float).reshape(2,7).copy(),
                                 fingertip_position_base=np.asarray(obs['fingertip_position_base'],dtype=float).reshape(2,2,3).copy())
                projected['grasp_pose_base'][1,0] += 1.4*length
                projected['fingertip_position_base'][1,:,0] += 1.4*length
                if not (view._clear(view._clearance(geometry,obs)) and view._clear(view._clearance(geometry,projected))):
                    return finish('safety_stop','R1 팔을 더 내밀 때 착용자, 의자 또는 로봇과의 네이티브 여유가 부족합니다.')
                action = neutral.copy()
                action[1,named_actions.CHANNELS.index('arm_extension')] = speed
                if not execute(skill.EXTEND,validate_action(action,steps),steps,extension_plan,{},settle_steps=gates.SETTLE):
                    return finish('safety_stop','R1 팔의 실제 전진 또는 고정한 자세가 정착 관측에서 확인되지 않아 닫지 않았습니다.')
            if sim.observation_step!=R1_PRE_CLOSE_TRANSITIONS:
                raise RuntimeError('The operator R1 closing sequence missed exactly 20 recorded extension transitions')
        if result := operator_note():
            return result
        close_step = sim.observation_step
        before_close = folder/'frames'/f'{close_step:06d}.jpg'
        report.update(r1_vertical_yellow_close_step=close_step,operator_close_before_review=True)
        action = neutral.copy()
        action[1,named_actions.CHANNELS.index('gripper')] = 1.
        plan = dict(purpose='operator_direct_close',expected_grips=[True,True],minimum_capture_transitions=CLOSE_CAPTURE_STEPS)
        if not execute(skill.CLOSE,validate_action(action,1),1,plan,{},settle_steps=gates.SETTLE):
            return finish('safety_stop','R1 닫힘 또는 고정한 로봇 자세가 네이티브 정착 관측에서 확인되지 않았습니다.')
        phase, verify_at = skill.VERIFY,close_step+CLOSE_CAPTURE_STEPS

    if operator_yaw:
        from participant.ops import atlas_r1_operator_yaw_grasp as yaw_grasp

        report['working_phase'] = yaw_grasp.PHASE
        obs,outcome,evidence = yaw_grasp.run(folder,actor,sim,obs,report,actions,publish,_dispatch,operator_note)
        if outcome=='operator_feedback':
            return outcome
        if outcome=='hold':
            return decision_pause('yaw_unconfirmed',evidence)
        if outcome!='rotated':
            raise RuntimeError('Unexpected completion of R1 clockwise grasp prelude')

    while True:
        practice.check_window()
        if result := operator_note():
            return result
        if hold_r1_joints and phase!=skill.VERIFY and not skill.vertical(obs):
            return decision_pause('source_posture_unverified','R1의 열린 집게가 위아래 자세인지 확인되지 않아 동작을 시작하지 않았습니다.')
        start = sim.observation_step
        periodic = start==next_review
        final_review = phase==skill.VERIFY and start==verify_at
        if atlas_skills.closed_grips(obs)!=[True,phase==skill.VERIFY]:
            return finish('safety_stop','정착 관측에서 R0 파지 또는 R1 집게 상태가 예상과 다릅니다.')
        if periodic:
            report['activity'] = 'saving_review_slot'
            publish()
            slot = atlas_branch.capture_review_slot(folder,sim,start,obs,source['source_group'])
            report.setdefault('review_slots',[]).append(slot)
            actions[-1]['review_slot'] = slot
            next_review += AUTONOMOUS_CADENCE
            report['next_review_step'] = next_review
            if operator_extend_before_close and phase==skill.VERIFY and not final_review:
                actions[-1]['review_deferred_to_capture_step'] = verify_at
                boundary, periodic = start,False
        if periodic or final_review or (directive is None and phase!=skill.VERIFY):
            settling_grip = phase==skill.VERIFY and not final_review
            try:
                directive = review(phase,independent=True) if settling_grip else assess(phase,independent=bool(start))
            except (ActorError,TimeoutError,TimeoutExpired) as exc:
                if not settling_grip:
                    subject = ('현재 자세의 천 파지' if capture_only else
                               '천의 직진 파지' if straight else '노란 V자 파지')
                    return decision_pause('review_unavailable',f'현재 {subject} 경로 또는 파지 상태를 판독하지 못했습니다. {exc}')
                directive = None
                report['last_r1_vertical_yellow_review_error'] = dict(step=start,error=str(exc))
            approach_pulses = 0
            if periodic:
                item = actions[-1]
                report['last_review'] = item['independent_review'] = dict(
                    directive or report['last_r1_vertical_yellow_review_error'],
                    review_kind=campaign.R1_VERTICAL_YELLOW_GRASP_PHASE,settled_step=start,
                    review_span=[boundary,start],start_step=item['start_step'],action_end_step=item['action_end_step'])
                boundary = start
            if result := operator_note():
                return result
            if directive and (directive['route'] in ('blocked','unsafe') or directive.get('support')=='lost'):
                return decision_pause('safety_stop',directive['evidence'])
            if directive and not settling_grip and not final_review and not directive['anchor_retained']:
                return decision_pause('target_unconfirmed',directive['evidence'])
        if final_review:
            report['r1_vertical_yellow_capture_review'] = directive
            if skill.grip_verified(directive,obs,**skill_options):
                return finish('verified',directive['evidence'],status='goal_reached')
            if not capture_only and not operator_decides and directive.get('capture_missed') is True and directive['route']=='clear':
                release = neutral.copy()
                release[1,8] = -1.
                if not execute(skill.VERIFY,release,1,dict(purpose='reopen_missed_capture',expected_grips=[True,False]),
                               directive,settle_steps=min(gates.SETTLE,next_review-start-1)):
                    return finish('safety_stop','놓친 파지 이후 R1 집게를 열었으나 정착 상태를 확인하지 못했습니다.')
            return decision_pause('capture_unverified',directive['evidence'])
        if phase==skill.VERIFY:
            count = min(4,next_review-start,verify_at-start)
            if not execute(phase,neutral,count,dict(purpose='verify_settle',expected_grips=[True,True]),directive or {}):
                return finish('safety_stop','파지 정착 동안 R0 파지 또는 R1 집게 상태를 유지하지 못했습니다.')
            continue
        if phase==skill.EXTEND and skill.close_ready(directive,obs,**skill_options):
            phase = skill.CLOSE
        try:
            count = gates.batched_draw_steps(next_review-start,gates.SETTLE)
            if operator_extend and phase==skill.EXTEND and start==0 and directive.get('operator_local_step'):
                action,plan = skill.operator_extension_candidate(geometry,obs,directive,steps=count,
                                                                rate=scales['ARM_RATE'],speed=R1_EXTENSION_SPEED)
            else:
                action,plan = skill.candidate(geometry,obs,phase,directive,steps=count,**skill_options)
            count = plan['steps']
        except ValueError as exc:
            return decision_pause('target_unconfirmed',f"{directive['evidence']} {exc}")
        allowed = {skill.ROLL:{7},skill.EXTEND:{4} if straight else {3,4,5,6},skill.CLOSE:{8}}[phase]
        channels = set(np.flatnonzero(action[1]))
        if (np.any(action[0]) or len(channels)!=1 or not channels<=allowed or not 1<=count<=2
                or action[1,4]<0. or (phase==skill.CLOSE and (action[1,8]<=0. or count!=1))
                or start+count+gates.SETTLE>next_review):
            raise RuntimeError('R1 vertical yellow grasp received a command outside its approved axis or boundary')
        if phase==skill.EXTEND and not straight:
            current = np.asarray(obs['joint_position'],dtype=float).reshape(2,13)[1,alignment_joints]
            predicted = current+action[1,alignment_axes]*alignment_rates*.05*count
            if np.any(np.abs(predicted-origin_alignment)>alignment_limits):
                return finish('safety_stop','R1 집게 정렬이 허용된 높이 또는 손목 보정 범위를 벗어납니다.')
        if phase==skill.CLOSE:
            before_close = folder/'frames'/f'{start:06d}.jpg'
            report['r1_vertical_yellow_close_step'] = start
            verify_at = start+CLOSE_CAPTURE_STEPS
        if not execute(phase,action,count,plan,directive,settle_steps=gates.SETTLE):
            return finish('safety_stop','R0 파지, R1 집게 상태 또는 승인된 R1 움직임을 정착 관측에서 확인하지 못했습니다.')
        if phase==skill.CLOSE:
            phase, directive = skill.VERIFY, None
        elif phase==skill.ROLL and skill.vertical(obs):
            phase, directive = skill.EXTEND, None
        elif phase==skill.EXTEND:
            approach_pulses += 1
            reviewed_pulses = plan.get('authorized_pulses',1)
            if approach_pulses>=(min(4,reviewed_pulses) if straight else reviewed_pulses):
                directive = None


def _run_coordinated_hem(folder, source, sim, obs, report, actions, on_update, *, actor=None):
    from participant.ops import atlas_branch, atlas_plan_hold, atlas_r1_hem_regrasp as hem

    if source.get('display_step_offset') != 0 or report.get('display_step_offset') != 0:
        raise ValueError('The coordinated hem trials start at displayed transition zero')
    geometry = source['source_r0_rear_geometry']
    neutral = np.zeros((2,9),dtype=np.float32)
    reposition = source.get('source_guidance_phase')==campaign.LEFT_FRONT_REGRASP_PHASE
    probe = {campaign.FIXED_BASE_BLUE_HEM_PROBE_PHASE: 'r1_lift',
             campaign.BLUE_HEM_VIEW_CLEARANCE_PHASE: 'r0_clearance'}.get(source.get('source_guidance_phase'))
    r0_probes = r1_probes = 0
    r1_access = False
    view_phases = ()
    phase = hem.APPROACH
    if reposition:
        from participant.ops import atlas_r1_left_arm_view as view

        view_phases = (view.TRANSLATE,view.YAW)
        rates = practice.read(folder/'rollout/run_metadata.json')['public_interface']['action_scales']
        phase = view.TRANSLATE
        view_state = dict(clockwise_travel_mm=0.,yaw_deg=0.,yaw_travel_deg=0.,verified_pulses=0,failed_pulses=0)
        report['r1_left_arm_view'] = view_state
    boundary, next_review = 0, AUTONOMOUS_CADENCE
    close_step, before_close, verify_at = None, None, None
    directive = {}
    r0_due, r0_failed = False, 0
    remaining_yaw = None
    feedback_checked, feedback_records = set(), {}
    reviewed_feedback = ()
    feedback_review = 0
    report.update(r0_rear_geometry=geometry,working_phase=phase,working_robot=1,
                  next_review_step=next_review,operator_working_baseline='both_elbows',
                  feedback_before_close=False,autonomous_active_transitions=0,autonomous_neutral_transitions=0)

    def publish():
        practice.write(folder/'actions.json',actions)
        gates.write_report(folder,report,on_update)

    def current_notes(step):
        return atlas_plan_hold.live_frame_notes(folder, step, checked=feedback_checked, valid=feedback_records)

    def review(stage, reference, kind, notes=None):
        nonlocal reviewed_feedback
        step = sim.observation_step
        if notes is None:
            notes = current_notes(step)
        reviewed_feedback = tuple(note['id'] for note in notes)
        report.update(activity='independent_review',working_phase=stage,working_robot=1)
        publish()
        began = time.monotonic()
        reviewer = None
        try:
            reviewer = practice.make_actor(folder/f'hem-{kind}-{step:06d}')
            observe = view.observe_reposition if stage in view_phases else hem.observe_target
            options = {'probe': probe} if probe and stage == hem.APPROACH else {}
            result = observe(folder,reviewer,obs,phase=stage,previous_panel=reference,feedback_notes=notes,**options)
        except (ActorError,TimeoutError,TimeoutExpired) as exc:
            report['last_autonomous_review_error'] = dict(step=step,error=str(exc))
            return {}
        finally:
            if reviewer is not None:
                reviewer.close()
        valid_views = set(result['views'])
        lost = result['support']=='lost' and 'robot_0_wrist' in valid_views
        unsafe = 'unsafe' in (result['route'],result.get('r0_route')) and len(valid_views & GEOMETRY_VIEWS)>=2
        retained = result['verified_grip']
        issue = 'unsafe' if unsafe else 'slipped_wrist' if lost else 'stable' if result['anchor_retained'] else 'uncertain'
        evidence = dict(result,review_kind='neck_dressing',settled_step=step,review_span=[boundary,step],
                        source_support=retained,verified_support=retained,source_anchor_lost=lost,
                        contact_issue=issue,working_landmark=result.get('observed','unconfirmed'),
                        fabric_slack=result['slack'],reviewer_wall_s=round(time.monotonic()-began,3))
        if notes:
            evidence['operator_feedback_ids'] = list(reviewed_feedback)
            report['last_live_feedback_review'] = dict(step=step, notes=notes)
        report['r1_hem_target_review'] = evidence
        if kind == 'periodic':
            item = actions[-1]
            evidence.update(start_step=item['start_step'],action_end_step=item['action_end_step'],
                            action_purpose=item['decision']['purpose'])
            actions[-1]['independent_review'] = evidence
            report['last_review'] = evidence
        return evidence

    def hazard(evidence):
        if evidence.get('source_anchor_lost') or evidence.get('contact_issue')=='unsafe':
            report.update(closure_reason='neck_dressing_review_hazard',closure_evidence=evidence['evidence'])
            publish()
            return 'lost' if evidence['source_anchor_lost'] else 'uncertain'
        return None

    if source.get('source_initial_r0_lower') is True:
        report['source_initial_r0_lower'] = True
        obs, result = _initial_arm_lower(folder,actor,sim,obs,report,actions,publish,
                                         operator_approved=source.get('source_operator_r0_lower') is True)
        if result:
            return result
    directive = review(phase,None,'target')
    if result := hazard(directive):
        return result
    while True:
        practice.check_window()
        start = sim.observation_step
        notes = current_notes(start)
        if tuple(note['id'] for note in notes) != reviewed_feedback:
            feedback_review += 1
            reference = before_close if before_close is not None else folder/'frames'/f'{boundary:06d}.jpg'
            directive = review(phase,reference,f'feedback-{feedback_review:04d}',notes)
            if result := hazard(directive):
                return result
        if reposition and phase==view.YAW:
            target = directive.get('head_target') or {}
            aligned = view.head_aligned(target)
            limited = (target.get('usable') is True and (view_state.get('yaw_clearance_limited')
                       or view_state['yaw_travel_deg']>=28.))
            if aligned or limited:
                view_state['front_view_step' if aligned else 'parked_for_yaw_clearance_step'] = start
                view_state['head_target'] = target
                phase = hem.APPROACH
                directive = review(phase,folder/'frames'/f'{boundary:06d}.jpg','left-arm-approach')
                if result := hazard(directive):
                    return result
        grips = atlas_skills.closed_grips(obs)
        if not grips[0] or grips[1] != (phase in (hem.VERIFY,hem.PULL)):
            report.update(closure_reason='neck_dressing_gripper_ack_mismatch',
                          closure_evidence='집게 상태가 마지막 동작 기록과 일치하지 않습니다.')
            publish()
            return 'lost' if not grips[0] else 'uncertain'
        remaining = next_review-start
        if verify_at is not None:
            remaining = min(remaining,verify_at-start)
        r0 = None
        r0_route = directive.get('r0_route')
        last_orbit = report.get('last_r0_guidance_motion',source.get('source_guidance_motion',{}))
        retain_prior_orbit = (not probe and phase in (hem.APPROACH,*view_phases) and r0_route=='unclear' and directive.get('slack')=='slack'
                             and directive.get('anchor_retained') and last_orbit.get('verified_direction') is True)
        if probe=='r0_clearance' and r0_probes and directive.get('r1_corridor_improved') is True:
            r1_access = True
        r0_allowed = not probe or (probe=='r0_clearance' and phase==hem.APPROACH and not r1_access and r0_probes<2)
        r1_close = not probe or (probe=='r1_lift' and bool(r1_probes)) or r1_access
        r1_approach = (not probe or (probe=='r1_lift' and not r1_probes and directive.get('axis')=='lift'
                                     and directive.get('sign')==1)
                       or (probe=='r0_clearance' and r1_access and not r1_probes
                           and directive.get('r1_corridor_improved') is True))
        docking = directive.get('contact')=='between_open_pads' or directive.get('purpose')=='close'
        slack_ok = (directive.get('slack') in ('slack', 'gently_straightened') if probe
                    else directive.get('slack')!='taut')
        if (r0_allowed and phase != hem.VERIFY and not docking and r0_failed < 2 and (r0_route=='clear' or retain_prior_orbit)
                and slack_ok and directive.get('fabric_motion')!='bunched'):
            try:
                r0 = _clockwise_rear_action(geometry,obs,alternate=retain_prior_orbit or bool(r0_failed))
            except ValueError as exc:
                report['r0_hem_motion_limit'] = str(exc)
        action, execute_phase = neutral, GUIDE_SETTLE
        plan = dict(purpose='settle',expected_grips=grips)
        if remaining > gates.SETTLE:
            try:
                if phase in view_phases and directive and view_state['failed_pulses']<2:
                    if phase!=view.YAW or view_state['yaw_travel_deg']<28.:
                        action,plan = view.allow(geometry,obs,phase,gates.batched_draw_steps(remaining,gates.SETTLE),
                                                 directive,linear_rate=rates['BASE_LINEAR_RATE'],
                                                 angular_rate=rates['BASE_ANGULAR_RATE'],remaining_yaw_deg=remaining_yaw,
                                                 smaller=bool(view_state['failed_pulses']))
                        execute_phase = phase
                elif phase==hem.APPROACH and r1_close and directive.get('purpose')=='close':
                    action,plan = hem.candidate(geometry,obs,hem.CLOSE,directive)
                    execute_phase = hem.CLOSE
                    close_step = start
                    before_close = folder/'frames'/f'{start:06d}.jpg'
                    verify_at = start+plan['minimum_capture_transitions']
                elif (phase==hem.VERIFY and verify_at is None and directive.get('capture_missed') and directive.get('route')=='clear'
                      and abs(float(obs['simulation_time_s'])-directive['simulation_time_s'])<=1e-6):
                    action = neutral.copy()
                    action[1,8] = -1.
                    plan = dict(purpose='reopen',expected_grips=[True,False])
                    execute_phase = hem.VERIFY
                elif phase==hem.PULL:
                    action,plan = hem.candidate(geometry,obs,phase,directive,r0_action=r0)
                    execute_phase = phase
                elif (phase==hem.APPROACH and r1_approach and (not r0_due or r0 is None)
                      and directive.get('purpose')=='approach'):
                    action,plan = hem.candidate(geometry,obs,phase,directive)
                    execute_phase = phase
            except ValueError as exc:
                report['r1_hem_motion_limit'] = str(exc)
                if (phase in view_phases and phase==view.YAW and isinstance(exc,view.MotionClearanceError)
                        and (directive.get('head_target') or {}).get('usable') is True):
                    view_state['yaw_clearance_limited'] = True
                    continue
            if execute_phase==GUIDE_SETTLE and phase in (hem.APPROACH,*view_phases) and r0 is not None:
                if retain_prior_orbit:
                    action,execute_phase = r0,GUIDE_ORBIT
                    plan = dict(purpose='continue_measured_orbit',expected_grips=[True,False])
                else:
                    try:
                        action,plan = hem.candidate(geometry,obs,hem.APPROACH,directive,r0_action=r0)
                        execute_phase = GUIDE_ORBIT
                    except ValueError as exc:
                        report['r0_hem_motion_limit'] = str(exc)
        if execute_phase==GUIDE_SETTLE and phase==hem.VERIFY:
            execute_phase = hem.VERIFY
        moving = bool(np.any(action))
        count = gates.batched_draw_steps(remaining,gates.SETTLE) if moving else min(4,remaining)
        if count <= 0:
            raise RuntimeError('Coordinated hem action has an invalid transition boundary')
        item = dict(index=len(actions),start_step=start,phase=execute_phase,model=None,effort=None,
                    decision=dict(worker=0 if execute_phase==GUIDE_ORBIT else 1,steps=count,**plan))
        actions.append(item)
        report.update(decision_count=len(actions),activity='executing_action',working_phase=execute_phase,
                      working_robot=item['decision']['worker'])
        publish()
        before = obs
        obs,active = _dispatch(sim,action,count,report,item,settling=False)
        if not active:
            raise RuntimeError('Coordinated hem action did not reach its native acknowledgement')
        if moving:
            obs,active = _dispatch(sim,neutral,gates.SETTLE,report,item,settling=True)
            if not active:
                raise RuntimeError('Coordinated hem settling did not reach its native acknowledgement')
            report['autonomous_active_transitions'] += count
            report['autonomous_neutral_transitions'] += gates.SETTLE
        else:
            item.update(neutral_steps=count,settled_step=sim.observation_step)
            report['autonomous_neutral_transitions'] += count
        if atlas_skills.closed_grips(obs) != plan['expected_grips']:
            report.update(closure_reason='neck_dressing_gripper_ack_mismatch',closure_evidence='동작 뒤 집게 상태가 다릅니다.')
            publish()
            return 'lost' if not atlas_skills.closed_grips(obs)[0] else 'uncertain'

        probe_review_due = False
        if probe and np.any(action[0]):
            r0_probes += 1
            probe_review_due = True
        if probe and plan['purpose']=='approach':
            r1_probes += 1
            probe_review_due = True
        if probe:
            report['initial_motion_probe'] = dict(profile=probe,r0_pulses=r0_probes,r1_pulses=r1_probes)
        if np.any(action[0]):
            orbit = _measured_clockwise_rear(report,before,obs)
            item['r0_orbit_motion'] = orbit
            report['last_r0_guidance_motion'] = dict(orbit,phase=GUIDE_ORBIT,settled_step=sim.observation_step)
            r0_failed = 0 if orbit['verified_direction'] else r0_failed+1
            r0_due = False
        view_review_due = False
        if execute_phase in view_phases:
            motion = view.measure(geometry,before,obs,execute_phase,plan)
            view_state['last_motion'] = item['r1_left_arm_view_motion'] = dict(
                motion,phase=execute_phase,settled_step=sim.observation_step)
            verified = motion['verified_direction']
            view_state['failed_pulses'] = 0 if verified else view_state['failed_pulses']+1
            if verified:
                view_state['verified_pulses'] += 1
                if phase==view.TRANSLATE:
                    view_state['clockwise_travel_mm'] = round(view_state['clockwise_travel_mm']+motion['clockwise_travel_mm'],3)
                    if view_state['clockwise_travel_mm']>=view.TRANSLATION_TARGET_MM:
                        phase, view_review_due = view.YAW, True
                else:
                    remaining_yaw = motion['remaining_yaw_deg']
                    yaw = plan['remaining_yaw_deg']-remaining_yaw
                    view_state['yaw_deg'] = round(view_state['yaw_deg']+yaw,3)
                    view_state['yaw_travel_deg'] = round(view_state['yaw_travel_deg']+abs(yaw),3)
                    view_review_due = abs(remaining_yaw)<=1.5
        elif np.any(action[1]):
            motion = hem.measure(geometry,before,obs,execute_phase,plan)
            report['last_r1_hem_motion'] = item['measured_motion'] = dict(motion,phase=execute_phase,settled_step=sim.observation_step)
            if plan['purpose']=='approach':
                r0_due = True
            if plan['purpose']=='pull' and not motion['verified_direction']:
                directive = dict(directive,purpose='hold')
        if execute_phase == hem.CLOSE:
            phase, directive = hem.VERIFY, {}
            report['r1_hem_close_step'] = close_step
        elif plan['purpose']=='reopen':
            phase, directive, before_close = hem.APPROACH, {}, None
        step = sim.observation_step
        periodic = step==next_review
        if periodic:
            report['activity'] = 'saving_review_slot'
            publish()
            slot = atlas_branch.capture_review_slot(folder,sim,step,obs,source['source_group'])
            report['review_slots'].append(slot)
            item['review_slot'] = slot
        if probe_review_due or view_review_due or step==verify_at or periodic and (phase!=hem.VERIFY or verify_at is None):
            reference_step = start if probe_review_due else boundary
            reference = before_close if before_close is not None else folder/'frames'/f'{reference_step:06d}.jpg'
            kind = 'periodic' if periodic else 'initial-probe' if probe_review_due else 'left-arm-view' if view_review_due else 'capture'
            recent = review(phase,reference,kind)
            if result := hazard(recent):
                return result
            directive = recent
            if phase in view_phases:
                remaining_yaw = None
                view_state['failed_pulses'] = 0
            if phase==hem.VERIFY:
                verify_at = None
                report['r1_hem_capture_review'] = recent
                if recent.get('verified_grip'):
                    phase = hem.PULL
            if periodic:
                r0_failed = 0
        elif periodic:
            # The closed jaws are still settling. Record the scheduled view without using it to load R1.
            recent = review(hem.VERIFY,before_close,'periodic')
            if result := hazard(recent):
                return result
        if periodic:
            boundary, next_review = step, next_review+AUTONOMOUS_CADENCE
            report['next_review_step'] = next_review
        report['r1_hem_phase'] = phase
        publish()


def run_decisions(folder, source, actor, sim, obs, report, actions, *, on_update=None):
    """Run supported maneuvers and save/review each scheduled settled boundary."""
    from participant.ops import atlas_branch, atlas_r1_side_view

    autonomous = report.get('r0_autonomous_review') is True
    cadence = AUTONOMOUS_CADENCE if autonomous else CADENCE
    if (sim.observation_step != 0 or report.get('max_transitions') is not None
            or report.get('review_every_transitions') != cadence or report.get('save_review_slots') is not True):
        raise ValueError('Neck dressing requires an uncapped local-zero run with the approved checkpoint cadence')
    source_check=report.get('source_check') or {}
    crown_lead = report.get('r0_crown_lead') is True
    crown_continue = report.get('r0_crown_continue') is True
    crown_retreat = report.get('r0_continue_with_retreat') is True
    crown_shoulder = report.get('r0_left_shoulder_view') is True
    crown_rear = report.get('r0_rear_guide') is True
    crown_wrist = report.get('r0_wrist_probe') is True
    crown_lower = report.get('r0_arm_lower') is True
    crown_guidance = report.get('r0_approach_and_lower') is True
    view_first = report.get('r1_view_before_r0_approach') is True
    verified_approach = report.get('r0_verified_approach') is True
    holding_yaw = source.get('source_r1_clockwise_yaw_while_holding') is True
    front_orbit = source.get('source_r1_clockwise_front_orbit') is True
    backaway = source.get('source_r1_gripper_axis_backaway') is True
    gripper_axis_forward = source.get('source_r1_gripper_axis_forward_while_holding') is True
    forward_then_yaw = source.get('source_r1_forward_then_clockwise_yaw') is True
    view_left_then_yaw = source.get('source_r1_gripper_view_left_then_clockwise_yaw') is True
    view_left = source.get('source_r1_gripper_view_left') is True
    view_right = source.get('source_r1_gripper_view_right') is True
    wearer_right = source.get('source_r1_wearer_right') is True
    face_wearer = source.get('source_r1_face_wearer') is True
    held_extension = source.get('source_r1_held_extension') is True
    held_lift = source.get('source_r1_held_lift') is True
    release_retract_face = source.get('source_r1_release_retract_face') is True
    release_resume_open = release_retract_face and source.get('source_r1_release_retract_face_resume_open') is True
    frontal_face = source.get('source_r1_frontal_face') is True
    close_approach = source.get('source_r1_close_approach') is True
    r1_open_withdraw = source.get('source_r1_open_withdraw') is True
    r1_front_grasp_ccw = source.get('source_r1_front_grasp_ccw') is True
    r1_lower_then_yaw = source.get('source_r1_lower_then_yaw') is True
    r1_forward_operator = source.get('source_r1_forward_operator') is True
    r1_counterclockwise_operator = source.get('source_r1_counterclockwise_operator') is True
    clockwise_rear_held = source.get('source_r0_clockwise_rear_held') is True
    retract_held = source.get('source_r0_retract_held') is True
    back_lift_held = source.get('source_r0_back_lift_held') is True
    rear_head_lift_back = source.get('source_r0_rear_head_lift_back') is True
    r0_orbit_back_lower = source.get('source_r0_orbit_back_lower') is True
    shared_forward = source.get('source_shared_forward_held') is True
    r0_back_r1_forward = source.get('source_r0_back_r1_forward') is True
    r1_release_r0_back = source.get('source_r1_release_r0_back') is True
    r0_backward_lower = source.get('source_r0_backward_lower') is True
    r0_lower_only = source.get('source_r0_lower_only') is True
    r0_slow_forward = source.get('source_r0_slow_forward') is True
    r0_local_backward = source.get('source_r0_local_backward') is True
    r0_back_r1_raise = source.get('source_r0_back_r1_raise') is True
    rear_r1_motion = any(source.get(key) is True for key in ('source_r0_rear_r1_yaw_held','source_r0_rear_r1_lower_held',
                                                            'source_r0_rear_r1_forward_held'))
    both_closed = any((holding_yaw,front_orbit,backaway,forward_then_yaw,view_left_then_yaw,
                       view_left,view_right,wearer_right,face_wearer,held_extension,held_lift,gripper_axis_forward,
                       release_retract_face and not release_resume_open,clockwise_rear_held,shared_forward,
                       r0_back_r1_forward,r1_release_r0_back,rear_r1_motion,
                       (r0_backward_lower or r0_lower_only or r0_back_r1_raise)
                       and source.get('source_r0_keep_both_grips') is True,
                       r1_forward_operator and (source.get('source_r1_forward_without_review_holds') is True
                                               or source.get('source_r1_raise_with_grips') is True
                                               or source.get('source_r1_forward_with_grips') is True)))
    if crown_retreat and not (crown_continue and source.get('r0_continue_with_retreat') is True):
        raise ValueError('Simultaneous R1 retreat requires the approved G5 continuation checkpoint')
    if crown_shoulder and not (crown_continue and not crown_retreat and source.get('r0_left_shoulder_view') is True):
        raise ValueError('The R1 left shoulder view requires the approved G5 continuation checkpoint')
    if crown_rear and not (crown_continue and not crown_shoulder and not crown_retreat
                           and source.get('r0_rear_guide') is True):
        raise ValueError('The R0 rear guide requires the approved G5 continuation checkpoint')
    if crown_wrist and not (crown_continue and not (crown_shoulder or crown_retreat or crown_rear)
                             and source.get('r0_wrist_probe') is True):
        raise ValueError('The R0 wrist probe requires the approved G5 terminal continuation checkpoint')
    if crown_lower and not (crown_continue and not (crown_shoulder or crown_retreat or crown_rear or crown_wrist)
                            and source.get('r0_arm_lower') is True):
        raise ValueError('Lowering the R0 arm requires the approved G5 terminal continuation checkpoint')
    if crown_guidance and not (crown_continue and not any((crown_shoulder,crown_retreat,crown_rear,crown_wrist,crown_lower))
                                and source.get('r0_approach_and_lower') is True):
        raise ValueError('R0 guidance requires the approved G5 terminal continuation checkpoint')
    if view_first and not (crown_guidance and not verified_approach and source.get('target_run') == 'atlas-demo0096-a01'):
        raise ValueError('The R1 view-first sequence requires the approved 96 profile')
    if verified_approach and not (crown_guidance and source.get('target_run') == 'atlas-demo0095-a01'):
        raise ValueError('The matching approach trial requires the approved 95 profile')
    open_head_views = source.get('source_open_gripper_head_views') is True
    open_dual_reverse = source.get('source_open_dual_reverse') is True
    if open_head_views or open_dual_reverse:
        phase = 'open_dual_reverse' if open_dual_reverse else 'open_gripper_head_views'
        expected_grips = [False, False] if open_dual_reverse else [True, True]
        if (not (crown_guidance and crown_continue and crown_lead and autonomous)
                or open_head_views and open_dual_reverse
                or (source.get('source_r0_keep_both_grips') is True) != open_head_views
                or source_check.get('review_kind') != f'{phase}_native_restore'
                or source_check.get('native_restore_checked') is not True
                or source_check.get('verdict') != 'native_pose_and_jaws_match'
                or source_check.get('anchor_robot') != 0
                or atlas_skills.closed_grips(obs) != expected_grips):
            raise ValueError('Open-gripper motion requires its approved native restore and jaw configuration')
        from participant.ops import atlas_open_gripper_head_views

        execute = atlas_open_gripper_head_views.run_dual_reverse if open_dual_reverse else atlas_open_gripper_head_views.run
        reviewer = practice.make_actor(folder / ('dual-reverse-reviewer' if open_dual_reverse else 'head-views-reviewer'))
        try:
            return execute(folder, source, sim, obs, report, actions, on_update, _dispatch, reviewer=reviewer)
        finally:
            reviewer.close()
    open_orbit=report.get('open_gripper_orbit') is True
    initial_anchor_only=(open_orbit and source_check.get('anchor_retained') is True
                         and source_check.get('anchor_robot')==0 and not source_check.get('verified_support'))
    if crown_continue:
        direct_close_restore = ((source.get('source_r1_operator_close') is True
                                 or source.get('source_r1_operator_extend_before_close') is True)
                                and source_check.get('native_restore_checked') is True
                                and source_check.get('review_kind')=='operator_close_native_restore')
        holding_yaw_restore = (holding_yaw and source_check.get('native_restore_checked') is True
                               and source_check.get('review_kind')=='holding_yaw_native_restore')
        front_orbit_restore = (front_orbit and source_check.get('native_restore_checked') is True
                                and source_check.get('review_kind')=='front_orbit_native_restore')
        backaway_restore = (backaway and source_check.get('native_restore_checked') is True
                             and source_check.get('review_kind')=='gripper_axis_backaway_native_restore')
        forward_held_restore = (gripper_axis_forward and source_check.get('native_restore_checked') is True
                                and source_check.get('review_kind')=='gripper_axis_forward_held_native_restore'
                                and source_check.get('verified_support') is True)
        forward_then_yaw_restore = (forward_then_yaw and source_check.get('native_restore_checked') is True
                                     and source_check.get('review_kind')=='forward_then_clockwise_yaw_native_restore')
        view_left_then_yaw_restore = (view_left_then_yaw and source_check.get('native_restore_checked') is True
                                       and source_check.get('review_kind')=='gripper_view_left_then_clockwise_yaw_native_restore')
        view_left_restore = (view_left and source_check.get('native_restore_checked') is True
                             and source_check.get('review_kind')=='gripper_view_left_native_restore')
        view_right_restore = (view_right and source_check.get('native_restore_checked') is True
                              and source_check.get('review_kind')=='gripper_view_right_native_restore')
        wearer_right_restore = (wearer_right and source_check.get('native_restore_checked') is True
                                and source_check.get('review_kind')=='wearer_right_native_restore'
                                and source_check.get('verified_support') is True)
        face_wearer_restore = (face_wearer and source_check.get('native_restore_checked') is True
                               and source_check.get('review_kind')=='face_wearer_native_restore'
                               and source_check.get('verified_support') is True)
        held_extension_restore = (held_extension and source_check.get('native_restore_checked') is True
                                  and source_check.get('review_kind')=='held_extension_native_restore'
                                  and source_check.get('verified_support') is True)
        held_lift_restore = (held_lift and source_check.get('native_restore_checked') is True
                             and source_check.get('review_kind')=='held_lift_native_restore'
                             and source_check.get('verified_support') is True)
        release_retract_face_restore = (release_retract_face and source_check.get('native_restore_checked') is True
                                        and source_check.get('review_kind')=='release_retract_face_native_restore'
                                        and source_check.get('anchor_retained') is True)
        frontal_face_restore = (frontal_face and source_check.get('native_restore_checked') is True
                                and source_check.get('review_kind')=='frontal_face_native_restore'
                                and source_check.get('anchor_retained') is True)
        close_approach_restore = (close_approach and source_check.get('native_restore_checked') is True
                                  and source_check.get('review_kind')=='close_approach_native_restore')
        r1_open_withdraw_restore = (r1_open_withdraw and source_check.get('native_restore_checked') is True
                                    and source_check.get('review_kind')=='r1_open_withdraw_native_restore')
        r1_front_grasp_ccw_restore = (r1_front_grasp_ccw and source_check.get('native_restore_checked') is True
                                     and source_check.get('review_kind')=='r1_front_grasp_ccw_native_restore')
        r1_lower_then_yaw_restore = (r1_lower_then_yaw and source_check.get('native_restore_checked') is True
                                    and source_check.get('review_kind')=='r1_lower_then_yaw_native_restore')
        r1_forward_operator_restore = (r1_forward_operator and source_check.get('native_restore_checked') is True
                                       and source_check.get('review_kind') == 'r1_forward_operator_native_restore')
        r1_counterclockwise_operator_restore = (r1_counterclockwise_operator
                                               and source_check.get('native_restore_checked') is True
                                               and source_check.get('review_kind') == 'r1_counterclockwise_operator_native_restore')
        clockwise_rear_held_restore = (clockwise_rear_held and source_check.get('native_restore_checked') is True
                                       and source_check.get('review_kind')=='r0_clockwise_rear_held_native_restore')
        retract_held_restore = (retract_held and source_check.get('native_restore_checked') is True
                                and source_check.get('review_kind')=='r0_retract_held_native_restore')
        back_lift_held_restore = (back_lift_held and source_check.get('native_restore_checked') is True
                                  and source_check.get('review_kind')=='r0_back_lift_held_native_restore')
        rear_restore_kind = ('r0_orbit_back_lower_native_restore' if r0_orbit_back_lower
                             else 'r0_rear_head_lift_back_native_restore')
        rear_head_lift_back_restore = (rear_head_lift_back and source_check.get('native_restore_checked') is True
                                       and source_check.get('review_kind') == rear_restore_kind)
        shared_forward_restore = (shared_forward and source_check.get('native_restore_checked') is True
                                  and source_check.get('review_kind')=='shared_forward_held_native_restore')
        r0_back_r1_forward_restore = (r0_back_r1_forward and source_check.get('native_restore_checked') is True
                                      and source_check.get('review_kind') == 'r0_back_r1_forward_native_restore')
        r1_release_r0_back_restore = (r1_release_r0_back and source_check.get('native_restore_checked') is True
                                      and source_check.get('review_kind') == 'r1_release_r0_back_native_restore')
        r0_backward_lower_restore = (r0_backward_lower and source_check.get('native_restore_checked') is True
                                     and source_check.get('review_kind') == 'r0_backward_lower_native_restore')
        r0_lower_only_restore = (r0_lower_only and source_check.get('native_restore_checked') is True
                                 and source_check.get('review_kind') == 'r0_lower_only_native_restore')
        r0_slow_forward_restore = (r0_slow_forward and source_check.get('native_restore_checked') is True
                                   and source_check.get('review_kind') == 'r0_slow_forward_native_restore')
        r0_local_backward_restore = (r0_local_backward and source_check.get('native_restore_checked') is True
                                     and source_check.get('review_kind') == 'r0_local_backward_native_restore')
        rear_r1_motion_restore = (rear_r1_motion and source_check.get('native_restore_checked') is True
                                  and source_check.get('review_kind')=='r0_rear_r1_native_restore')
        if not (crown_lead and source.get('r0_crown_continue') is True
                and atlas_skills.closed_grips(obs) == [True,both_closed]
                and (source_check.get('anchor_retained') is True or direct_close_restore or holding_yaw_restore
                     or front_orbit_restore or backaway_restore or forward_then_yaw_restore
                     or view_left_then_yaw_restore or view_left_restore or view_right_restore
                     or wearer_right_restore or face_wearer_restore or held_extension_restore or held_lift_restore
                     or forward_held_restore or release_retract_face_restore or frontal_face_restore or close_approach_restore
                     or clockwise_rear_held_restore or retract_held_restore or back_lift_held_restore or rear_head_lift_back_restore
                     or shared_forward_restore or r0_back_r1_forward_restore or rear_r1_motion_restore or r1_open_withdraw_restore
                     or r1_release_r0_back_restore or r0_backward_lower_restore or r0_lower_only_restore
                     or r0_slow_forward_restore or r0_local_backward_restore
                     or r1_front_grasp_ccw_restore or r1_lower_then_yaw_restore or r1_forward_operator_restore
                     or r1_counterclockwise_operator_restore)
                and (not wearer_right or wearer_right_restore) and (not face_wearer or face_wearer_restore)
                and (not held_extension or held_extension_restore) and (not held_lift or held_lift_restore)
                and (not gripper_axis_forward or forward_held_restore)
                and (not release_retract_face or release_retract_face_restore)
                and (not frontal_face or frontal_face_restore)
                and (not close_approach or close_approach_restore)
                and (not r1_open_withdraw or r1_open_withdraw_restore)
                and (not r1_front_grasp_ccw or r1_front_grasp_ccw_restore)
                and (not r1_lower_then_yaw or r1_lower_then_yaw_restore)
                and (not r1_forward_operator or r1_forward_operator_restore)
                and (not r1_counterclockwise_operator or r1_counterclockwise_operator_restore)
                and (not clockwise_rear_held or clockwise_rear_held_restore)
                and (not retract_held or retract_held_restore)
                and (not back_lift_held or back_lift_held_restore)
                and (not rear_head_lift_back or rear_head_lift_back_restore)
                and (not shared_forward or shared_forward_restore)
                and (not r0_back_r1_forward or r0_back_r1_forward_restore)
                and (not r1_release_r0_back or r1_release_r0_back_restore)
                and (not r0_backward_lower or r0_backward_lower_restore)
                and (not r0_lower_only or r0_lower_only_restore)
                and (not r0_slow_forward or r0_slow_forward_restore)
                and (not r0_local_backward or r0_local_backward_restore)
                and (not rear_r1_motion or rear_r1_motion_restore)
                and source_check.get('anchor_robot') == 0):
            raise ValueError('G5 continuation requires the approved restored jaw configuration and source support')
    elif atlas_skills.closed_grips(obs) != [True, True] or not (source_check.get('verified_support') or initial_anchor_only):
        raise ValueError('Neck dressing requires the reviewed starting support for this maneuver')
    if autonomous:
        if not (crown_guidance and crown_continue and not view_first and not verified_approach):
            raise ValueError('Autonomous guidance requires the resumed R0-only dressing profile')
        if any(source.get(key) is True for key in ('source_continuous_r0_lower','source_continuous_r0_retract','source_forward_slacken')):
            return _run_repeated_r0_axis(folder,source,actor,sim,obs,report,actions,on_update)
        if source.get('source_guidance_phase')==campaign.R1_BLUE_EDGE_VIEW_PHASE:
            return _run_r1_blue_edge_view(folder,source,actor,sim,obs,report,actions,on_update)
        if source.get('source_guidance_phase')==campaign.R1_CONTINUOUS_ARM_EXTENSION_PHASE:
            return _run_r1_continuous_arm_extension(folder,source,sim,obs,report,actions,on_update)
        if source.get('source_guidance_phase')==campaign.R1_VERTICAL_YELLOW_GRASP_PHASE:
            if rear_r1_motion:
                from participant.ops import atlas_r0_rear_r1_yaw_held

                return atlas_r0_rear_r1_yaw_held.run(folder,source,sim,obs,report,actions,on_update,_dispatch)
            if shared_forward or r0_back_r1_forward or r1_release_r0_back:
                from participant.ops import atlas_shared_forward_held

                return atlas_shared_forward_held.run(folder,source,sim,obs,report,actions,on_update,_dispatch)
            if clockwise_rear_held:
                from participant.ops import atlas_r0_clockwise_rear_held

                return atlas_r0_clockwise_rear_held.run(folder,source,sim,obs,report,actions,on_update,_dispatch)
            if retract_held:
                from participant.ops import atlas_r0_retract_held

                return atlas_r0_retract_held.run(folder,source,sim,obs,report,actions,on_update,_dispatch)
            if back_lift_held or r0_backward_lower or r0_lower_only or r0_slow_forward or r0_local_backward:
                from participant.ops import atlas_r0_back_lift_held

                return atlas_r0_back_lift_held.run(folder,source,sim,obs,report,actions,on_update,_dispatch)
            if rear_head_lift_back:
                from participant.ops import atlas_r0_rear_head_lift_back

                return atlas_r0_rear_head_lift_back.run(folder,source,sim,obs,report,actions,on_update,_dispatch)
            if close_approach:
                from participant.ops import atlas_r1_close_approach

                return atlas_r1_close_approach.run(folder,source,sim,obs,report,actions,on_update,_dispatch)
            if r1_open_withdraw:
                from participant.ops import atlas_r1_open_withdraw

                return atlas_r1_open_withdraw.run(folder,source,sim,obs,report,actions,on_update,_dispatch)
            if r1_front_grasp_ccw:
                from participant.ops import atlas_r1_front_grasp_ccw

                return atlas_r1_front_grasp_ccw.run(folder,source,actor,sim,obs,report,actions,on_update,_dispatch)
            if r1_lower_then_yaw or r1_forward_operator or r1_counterclockwise_operator:
                from participant.ops import atlas_r1_lower_then_yaw

                return atlas_r1_lower_then_yaw.run(folder,source,sim,obs,report,actions,on_update,_dispatch)
            if frontal_face:
                from participant.ops import atlas_r1_front_alignment

                return atlas_r1_front_alignment.run(folder,source,sim,obs,report,actions,on_update,_dispatch)
            if release_retract_face:
                from participant.ops import atlas_r1_release_retract_face

                return atlas_r1_release_retract_face.run(folder,source,sim,obs,report,actions,on_update,_dispatch)
            if both_closed:
                from participant.ops import (atlas_r1_face_wearer, atlas_r1_held_extension,
                                             atlas_r1_forward_then_clockwise_yaw, atlas_r1_front_orbit,
                                             atlas_r1_gripper_axis_backaway, atlas_r1_held_lift, atlas_r1_holding_yaw)

                profile = next((module for enabled,module in ((held_lift,atlas_r1_held_lift),
                                (held_extension,atlas_r1_held_extension),
                                (face_wearer,atlas_r1_face_wearer),
                                (forward_then_yaw or view_left_then_yaw,atlas_r1_forward_then_clockwise_yaw),
                                (backaway or view_left or view_right or wearer_right or gripper_axis_forward,
                                 atlas_r1_gripper_axis_backaway),
                                (front_orbit,atlas_r1_front_orbit)) if enabled),None)
                return atlas_r1_holding_yaw.run(folder,source,sim,obs,report,actions,on_update,_dispatch,
                                               profile=profile)
            return _run_r1_vertical_yellow(folder,source,actor,sim,obs,report,actions,on_update)
        if source.get('source_guidance_phase') in (campaign.BLUE_HEM_REGRASP_PHASE, campaign.LEFT_FRONT_REGRASP_PHASE,
                                                   campaign.FIXED_BASE_BLUE_HEM_PROBE_PHASE,
                                                   campaign.BLUE_HEM_VIEW_CLEARANCE_PHASE):
            return _run_coordinated_hem(folder,source,sim,obs,report,actions,on_update,actor=actor)
        return _run_autonomous_guidance(folder,source,sim,obs,report,actions,on_update)
    side_regrasp=report.get('outward_side_regrasp') is True
    opening_phase='base_retreat' if side_regrasp else 'release'
    if crown_lead:
        if side_regrasp or open_orbit or report.get('clockwise_left_shoulder'):
            raise ValueError('G5 crown lead cannot inherit G4 orbit or regrasp')
        if view_first:
            phase = atlas_r1_side_view.TRANSLATE
        elif crown_guidance:
            phase = GUIDE_APPROACH
        elif crown_lower:
            phase = ARM_LOWER
        elif crown_wrist:
            phase = WRIST_PROBE
        elif crown_rear:
            phase = REAR_GUIDE
        elif crown_shoulder:
            phase = CROWN_SHOULDER
        elif crown_retreat:
            phase = CROWN_RETREAT
        else:
            phase = CROWN_CONTINUE if crown_continue else CROWN_HANDOFF
        report['feedback_before_close'] = True
    elif open_orbit:
        inherited_axis=source.get('source_orbit_command') or {}
        inherited_geometry=source.get('source_orbit_geometry')
        if (not inherited_geometry or inherited_axis.get('axis') not in BASE_AXES
                or inherited_axis.get('sign') not in (-1,1)):
            raise ValueError('The open-gripper orbit requires the validated source direction and public geometry')
        report.update(left_shoulder_orbit_geometry=inherited_geometry,source_orbit_command=inherited_axis)
        phase='orbit_release'
    else:
        phase='left_shoulder_orbit' if report.get('clockwise_left_shoulder') else opening_phase
    workers = [0] if crown_lead else [1, 0]
    completed = []
    grasp_test_start = None
    retreat_start=None
    orbit_start=None
    orbit_replanned_at=None
    room_replanned_at=None
    resume_after_lower = REAR_GUIDE if crown_lower else None
    boundary = 0
    previous = 'The last settled R0 action raised its current grip with a positive lift axis.' if crown_continue else ''
    if crown_rear:
        previous = 'R0 is already high and extended. Change the garment path with a short rearward base move.'
        if marks := source.get('source_rear_ground_marks'):
            try:
                report['r0_rear_geometry'] = _fit_rear_geometry(obs,marks)
                report['r0_rear_geometry']['basis'] = 'source_overview_marks_refit_on_restored_depth'
            except ValueError as exc:
                report['rear_mark_refit'] = str(exc)
    if crown_wrist:
        report['r0_rear_geometry'] = source['source_r0_rear_geometry']
        previous = 'The donor carried the held fold at almost constant height. Test one wrist angle after the cold support check.'
    if crown_lower:
        report['r0_rear_geometry'] = source['source_r0_rear_geometry']
        previous = 'Keep the attained wrist angle. Start with a small lowering of the whole R0 arm.'
    if crown_guidance:
        report['r0_rear_geometry'] = source['source_r0_rear_geometry']
        previous = 'R0 retained the same fold after a small descent at the donor boundary.'
    if view_first:
        report['r1_side_view_geometry'] = source['source_r0_rear_geometry']
        previous = 'R1 is open and parked. Hold all R0 targets while R1 finds a usable side view.'
    if crown_shoulder:
        motion = source['source_r0_motion']
        report['source_r0_motion'] = motion
        previous = f'The last settled donor R0 motion was {motion["axis"]} {float(motion["amount"]):+.3f}. Continue that direction when clear.'
    neutral = np.zeros((2, 9), dtype=np.float32)
    report.update(working_phase=phase, working_robot=1 if view_first else workers[0], regrasped_robots=completed,
                  next_review_step=CADENCE, operator_working_baseline='both_elbows')

    def publish(*, save_actions=False):
        if save_actions:
            practice.write(folder / 'actions.json', actions)
        gates.write_report(folder, report, on_update)

    def wait_for_feedback(cause):
        from participant.ops import atlas_plan_hold

        def accept_note():
            note = report['plan_hold']['operator_feedback'][-1]
            return dict(outcome='continue', evidence=note['observation'], cue=note)

        reply = atlas_plan_hold.reassessment_hold(folder, report, sim, cause, accept_note,
                                                 lambda: publish(save_actions=True), operator_only=True)
        report['operator_plan_feedback'] = dict(step=sim.observation_step, **reply['cue'])
        if crown_continue and reply['cue']['observation'].strip().casefold() == atlas_plan_hold.ARM_LOWER_FEEDBACK.casefold():
            report['pending_arm_lower'] = dict(step=sim.observation_step,feedback_id=reply['cue']['id'])
        return cause

    while True:
        practice.check_window()
        start = sim.observation_step
        worker = 1 if phase in atlas_r1_side_view.PHASES else workers[0] if workers else None
        grips = atlas_skills.closed_grips(obs)
        if grips == [True,False] and (requested := report.pop('pending_arm_lower',None)):
            if phase not in (ARM_LOWER, ARM_LOWER_CHECK):
                resume_after_lower = REAR_GUIDE if phase in (WRIST_PROBE, WRIST_CHECK) else phase
            phase = ARM_LOWER
            report['operator_arm_lower'] = requested
        grip_ok = (grips == [True, phase == CROWN_HANDOFF] if crown_lead else
                   len(grips) == 2 and (all(grips) if worker is None else grips[1-worker]))
        if not grip_ok:
            if crown_lead:
                previous = wait_for_feedback('예상한 그리퍼 상태와 현재 상태가 달라 정착 자세에서 멈췄습니다.')
                continue
            report['closure_reason'] = 'neck_dressing_anchor_lost'
            return 'lost'
        steps = gates.batched_draw_steps(boundary + CADENCE - start, gates.SETTLE)
        report.update(activity='model_request', working_phase=phase, working_robot=worker)
        publish()
        began = time.monotonic()
        try:
            if phase in atlas_r1_side_view.PHASES:
                result = atlas_r1_side_view.plan(folder,actor,obs,phase,steps,report,previous)
            elif phase in GUIDE_PHASES:
                result = _plan_r0_guidance(folder,actor,obs,phase,steps,report,previous)
            elif phase in ADJUSTMENT_PHASES:
                result = _plan_wrist_probe(folder,actor,obs,phase,steps,report,previous)
            elif phase == REAR_GUIDE:
                result = _plan_rear_guide(folder,actor,obs,steps,report,previous)
            elif crown_lead:
                result = _plan_crown_lead(folder, actor, obs, phase, steps, report, previous)
            else:
                result = _plan(folder, actor, obs, phase, worker, steps, report, previous, grasp_test_start,
                               retreat_start=retreat_start)
        except ActorError as exc:
            if not crown_continue or 'inference timed out' not in str(exc):
                raise
            report['actor_timeouts'] = report.get('actor_timeouts',0)+1
            previous = wait_for_feedback('다음 동작 요청이 제한시간을 넘겼습니다. 같은 자세와 기록에서 피드백을 기다립니다.')
            continue
        except ValueError as exc:
            if phase not in (*GUIDE_PHASES,*atlas_r1_side_view.PHASES):
                raise
            previous = wait_for_feedback(f'현재 자세에서 요청하신 방향을 확인하지 못했습니다. {exc}')
            continue
        decision = result['decision']
        elapsed = round(time.monotonic() - began, 3)
        item = dict(index=len(actions), start_step=start, decision=decision, phase=phase,
                    model=result.get('model', report.get('model')), effort=result.get('effort', 'ultra'),
                    actor_wall_s=elapsed)
        actions.append(item)
        report.update(decision_count=len(actions), actor_calls=report.get('actor_calls', 0)+1,
                      last_actor_wall_s=elapsed)
        clearance=None
        if crown_lead or (side_regrasp and (phase in ('base_retreat','orbit_release','release',*ORBIT_PHASES)
                                          or decision['route']!='clear')):
            clearance=_record_clearance(report,item,obs)
        verify_lift = crown_lead and phase == 'crown' and 'crown_handoff_verified' not in report
        try:
            if phase in atlas_r1_side_view.PHASES:
                action, side_plan = atlas_r1_side_view.checked_plan(report,decision,obs,phase,grips,steps)
                if side_plan is not None:
                    clearance['planned_r1_side_view'] = side_plan
            elif phase in GUIDE_PHASES:
                action = _checked_r0_guidance(report,decision,obs,phase,grips,steps)
            elif phase in ADJUSTMENT_PHASES:
                action = _checked_wrist_probe(decision,phase,grips,steps)
            elif phase == REAR_GUIDE:
                action, rear_plan = _checked_rear_guide(report,decision,obs,grips,steps)
                if rear_plan is not None:
                    clearance['planned_rear_motion'] = rear_plan
            elif crown_lead:
                outward = outward_base_directions(obs, 1) if phase in (CROWN_HANDOFF, CROWN_RETREAT) else {}
                room_moved = report.get('r1_shoulder_moves') if phase == CROWN_SHOULDER else report.get('r1_retreat_pulses')
                action = _checked_crown_lead(decision, phase, grips, steps, outward,
                                             verify_lift=verify_lift, retreat_moved=bool(room_moved))
                if verify_lift and decision['purpose'] != 'stop':
                    report['crown_handoff_verified'] = dict(step=start, views=decision['views'],
                                                            evidence=decision['evidence'])
            else:
                retreat_directions=outward_base_directions(obs,worker) if phase=='base_retreat' else None
                action = _checked_plan(decision,phase,worker,grips,steps,side_regrasp=side_regrasp,
                                       retreat_directions=retreat_directions,open_orbit=open_orbit,
                                       initial_anchor_only=initial_anchor_only)
            if phase in ORBIT_PHASES and decision['purpose']=='move':
                clearance['planned_orbit']=_orbit_command(report,decision,obs,action)
            elif phase == CROWN_SHOULDER and decision['purpose']=='move':
                clearance['planned_shoulder_view_motion'] = _check_shoulder_motion(report, decision, obs, action)
            elif phase=='left_shoulder_orbit' and decision['purpose']=='confirm' and orbit_start is None:
                raise ValueError('Confirm the shoulder after one measured clockwise movement')
        except (KeyError, TypeError, ValueError) as exc:
            item['held_without_motion'] = str(exc)
            if clearance is not None:
                clearance.update(outcome='rejected',reason=str(exc))
            if (phase in (*CROWN_ROOM_PHASES, REAR_GUIDE, *ADJUSTMENT_PHASES)
                    and room_replanned_at != start and decision.get('route') == 'clear'
                    and decision.get('support') == 'anchor_only'):
                room_replanned_at = start
                previous = decision['evidence'] + ' The command was rejected before motion: ' + str(exc)
                if phase == CROWN_RETREAT:
                    previous += '. Choose only one signed R1 base axis if the same route is clear.'
                report['activity'] = 'replanning_on_same_frame'
                publish(save_actions=True)
                continue
            if crown_lead:
                previous = wait_for_feedback(f'{decision.get("evidence", "")} 제어 확인: {exc}'.strip())
                continue
            if (phase in ORBIT_PHASES and decision.get('route')=='clear'
                    and decision.get('support')==('anchor_only' if open_orbit else 'both')
                    and orbit_replanned_at!=start):
                orbit_replanned_at=start
                previous=decision['evidence']+' The motion was held without dispatch. '+str(exc)
                publish(save_actions=True)
                continue
            report.update(closure_reason='neck_dressing_plan_unconfirmed', closure_evidence=str(exc))
            publish(save_actions=True)
            return 'lost' if decision.get('support') == 'lost' else 'uncertain'
        kind = decision['purpose']
        previous = decision['evidence']
        if kind == 'stop':
            item['held_without_motion'] = previous or 'No clear supported next maneuver'
            if clearance is not None:
                clearance['outcome']='held'
            if crown_lead:
                previous = wait_for_feedback(item['held_without_motion'])
                if phase == WRIST_CHECK:
                    phase = WRIST_PROBE
                continue
            report.update(closure_reason='neck_dressing_plan_declined', closure_evidence=item['held_without_motion'])
            publish(save_actions=True)
            return 'lost' if decision['support'] == 'lost' else 'uncertain'
        if phase in atlas_r1_side_view.PHASES and kind in ('center','park'):
            item['confirmed_without_motion'] = previous
            if kind == 'park':
                report['r1_parked'] = dict(step=start, views=decision['views'], evidence=previous)
                phase = GUIDE_APPROACH
            else:
                phase = atlas_r1_side_view.YAW
            clearance['outcome'] = 'confirmed'
            publish(save_actions=True)
            continue
        if kind == 'advance' and phase == WRIST_CHECK:
            item['confirmed_without_motion'] = previous
            report['wrist_probe_followed'] = dict(step=start,views=decision['views'],evidence=previous)
            phase = REAR_GUIDE
            publish(save_actions=True)
            continue
        if kind == 'advance' and phase == ARM_LOWER_CHECK:
            item['confirmed_without_motion'] = previous
            phase = resume_after_lower or CROWN_CONTINUE
            report['arm_lower_review'] = dict(step=start,views=decision['views'],evidence=previous,resumed_phase=phase)
            publish(save_actions=True)
            continue
        if kind == 'confirm':
            item['confirmed_without_motion'] = previous
            if phase=='left_shoulder_orbit':
                report['left_shoulder_visibility']=dict(step=start,frame=f'frames/{start:06d}.jpg',
                    views=decision['views'],evidence=previous)
                clearance['outcome']='left_shoulder_visible'
                retreat_start=orbit_start
                phase='left_shoulder_extra' if open_orbit else 'release'
            elif phase == 'confirm_grasp':
                completed.append(dict(robot=workers.pop(0), step=start, test_start=grasp_test_start,
                                      evidence=previous))
                phase=opening_phase if workers else 'crown'
                grasp_test_start = None
                retreat_start=None
            elif phase in ('shoulders', CROWN_CONTINUE, REAR_GUIDE, GUIDE_LOWER):
                if crown_lead:
                    report['working_landmark'] = 'shoulders'
                    previous = wait_for_feedback(previous)
                    continue
                report.update(working_landmark='shoulders', closure_reason='neck_dressing_working_goal_observed',
                              closure_evidence=previous)
                publish(save_actions=True)
                return 'uncertain'
            else:
                report['working_landmark'] = phase
                phase = LANDMARK_PHASES[LANDMARK_PHASES.index(phase)+1]
            publish(save_actions=True)
            continue

        report.update(activity='executing_action', working_robot=decision['worker'])
        publish(save_actions=True)
        moved, active = _dispatch(sim, action, steps, report, item, settling=False)
        publish(save_actions=True)
        if not active:
            raise RuntimeError('Neck action boundary differs from the native acknowledgement')
        settled, active = _dispatch(sim, neutral, gates.SETTLE, report, item, settling=True)
        item['measured_motion'] = atlas_skills.measured_motion(obs, moved)
        outward_mm=None
        observed_orbit=None
        if clearance is not None:
            end_step=sim.observation_step
            clearance.update(outcome='settled',settled_step=end_step,settled_frame=f'frames/{end_step:06d}.jpg',
                             grippers_after=atlas_skills.closed_grips(settled))
            if phase in ('base_retreat', CROWN_HANDOFF) or phase == CROWN_RETREAT and kind == 'move':
                before=np.asarray(obs['base_pose_world'],dtype=float)
                after=np.asarray(settled['base_pose_world'],dtype=float)
                robot=decision['worker'] if phase=='base_retreat' else 1
                delta=after[robot,:2]-before[robot,:2]
                outward_mm=float(delta @ _outward_unit(before,robot))*1000
                axis=int(np.flatnonzero(action[robot])[0])
                clearance.update(signed_outward_travel_mm=round(outward_mm,3),
                                 horizontal_base_travel_mm=round(float(np.linalg.norm(delta))*1000,3),
                                 settled_base_xy_m=after[robot,:2].tolist(),
                                 direction_reference='public_robot_base_separation',
                                 command_axis=BASE_AXES[axis],command_amount=float(action[robot,axis]))
                if phase == CROWN_HANDOFF:
                    lift_mm = atlas_skills.measured_motion(obs, settled)['grasp_pose_base'][0][2]*1000
                    clearance.update(retreating_robot=1, r0_pad_lift_mm=round(lift_mm, 3))
                    report['crown_handoff_motion'] = dict(clearance)
                elif phase == CROWN_RETREAT:
                    measured = atlas_skills.measured_motion(obs, settled)
                    clearance.update(retreating_robot=1, r0_pad_change_m=measured['grasp_pose_base'][0])
                    report['last_r1_retreat'] = dict(clearance)
            elif phase in ORBIT_PHASES:
                observed_orbit=_observed_orbit(report['left_shoulder_orbit_geometry'],obs,settled)
                clearance.update(observed_orbit)
            elif phase == CROWN_SHOULDER and kind == 'move':
                observed_orbit = _observed_orbit(report['r1_shoulder_geometry'],obs,settled)
                measured = atlas_skills.measured_motion(obs, settled)
                clearance.update(observed_orbit, r0_pad_change_m=measured['grasp_pose_base'][0])
                report['last_r1_shoulder_motion'] = dict(clearance)
            elif phase == REAR_GUIDE:
                rear_motion = _measured_rear_motion(report,obs,settled)
                clearance.update(rear_motion)
                report['last_r0_rear_motion'] = dict(clearance)
            elif phase == WRIST_PROBE:
                delta = (_r0_world_pad(settled)-_r0_world_pad(obs))*1000
                rotation = atlas_skills.measured_rotation(obs,settled)['grasp_pose_base'][0]
                wrist_axis = int(np.flatnonzero(action[0])[0])
                clearance.update(r0_pad_change_world_mm=delta.round(3).tolist(),
                                 r0_pad_rotation_deg=round(float(np.degrees(rotation)),3),
                                 wrist_axis=named_actions.CHANNELS[wrist_axis],
                                 wrist_command=float(action[0,wrist_axis]))
                report['wrist_probe_motion'] = dict(clearance)
            elif phase == ARM_LOWER:
                pad_delta = (_r0_world_pad(settled)-_r0_world_pad(obs))*1000
                lift_delta = (np.asarray(settled['joint_position']).reshape(2,13)[0,3]
                              - np.asarray(obs['joint_position']).reshape(2,13)[0,3])*1000
                clearance.update(r0_lift_change_mm=round(float(lift_delta),3),
                                 r0_pad_change_world_mm=pad_delta.round(3).tolist(),
                                 lift_command=float(action[0,3]))
                report['arm_lower_motion'] = dict(clearance)
            elif phase in atlas_r1_side_view.PHASES:
                side_motion = atlas_r1_side_view.measure_motion(report,obs,settled,phase,side_plan)
                clearance.update(side_motion)
                report['last_r1_side_view_motion']=dict(clearance)
                report.setdefault('r1_side_view_motion',{})[phase]=dict(clearance)
            elif phase in GUIDE_PHASES:
                guided_motion = _measure_r0_guidance(report,phase,obs,settled)
                clearance.update(guided_motion)
                report['last_r0_guidance_motion'] = dict(clearance)
                report.setdefault('r0_guidance_motions',{})[phase] = dict(clearance)
        obs = settled
        if phase in atlas_r1_side_view.PHASES:
            previous += ' R1 actual settled view adjustment: '+json.dumps(side_motion)+'.'
        elif phase in GUIDE_PHASES:
            previous += (' Measured R0 pad movement (world mm): '+json.dumps(guided_motion['r0_pad_change_world_mm'])+'.')
        elif phase == REAR_GUIDE:
            previous += (' Actual R0 pad motion in world XYZ (mm): '
                         + json.dumps(rear_motion['r0_pad_change_world_mm'])+'.')
        elif crown_continue:
            axis = int(np.flatnonzero(action[0])[0])
            previous += f' Previous R0 motion: {named_actions.CHANNELS[axis]} {float(action[0,axis]):+.3f}.'
        publish(save_actions=True)
        if not active:
            raise RuntimeError('Neck settling boundary differs from the native acknowledgement')

        robot = decision['worker']
        expected = list(grips)
        if kind == 'handoff':
            expected = [True, False]
        elif kind in ('release', 'close'):
            expected[robot] = kind == 'close'
        current_grips = atlas_skills.closed_grips(obs)
        if sim.observation_step == boundary + CADENCE:
            step = sim.observation_step
            report['activity'] = 'saving_review_slot'
            publish()
            slot = atlas_branch.capture_review_slot(folder, sim, step, obs, source['source_group'])
            report.setdefault('review_slots', []).append(slot)
            item['review_slot'] = slot
            report['activity'] = 'independent_review'
            publish(save_actions=True)
            review_options = {'anchor_robot': 0} if crown_lead else {}
            evidence = _review(folder, boundary, step, item, current_grips, phase, worker, **review_options)
            item['independent_review'] = report['last_review'] = evidence
            boundary = step
            report['next_review_step'] = step + CADENCE
            publish(save_actions=True)
            if evidence['source_anchor_lost'] or evidence['contact_issue'] == 'unsafe':
                if crown_lead:
                    previous = wait_for_feedback(evidence['evidence'])
                    continue
                report.update(closure_reason='neck_dressing_review_hazard', closure_evidence=evidence['evidence'])
                return 'lost' if evidence['source_anchor_lost'] else 'uncertain'
            if not crown_lead and (evidence['route'] != 'clear'
                                  or not (evidence['verified_support'] or evidence['anchor_retained'])):
                report.update(closure_reason='neck_dressing_review_unconfirmed', closure_evidence=evidence['evidence'])
                return 'uncertain'
        if atlas_skills.closed_grips(moved) != expected or current_grips != expected:
            if crown_lead:
                if phase == CROWN_HANDOFF and current_grips == [True, False]:
                    phase = 'crown'
                previous = wait_for_feedback('동작 직후 또는 정착 영상의 그리퍼 상태가 예상과 다릅니다.')
                continue
            report['closure_reason'] = 'neck_dressing_gripper_ack_mismatch'
            anchor_robot = 0 if crown_lead else 1-robot
            return 'lost' if len(current_grips) != 2 or not current_grips[anchor_robot] else 'uncertain'
        if phase == CROWN_HANDOFF:
            if outward_mm < .2 or lift_mm < .2:
                previous = wait_for_feedback('R1 후퇴 또는 R0 상승 변위가 충분히 측정되지 않았습니다.')
            phase = 'crown'
        elif phase == WRIST_PROBE:
            phase = WRIST_CHECK
        elif phase == ARM_LOWER:
            motion = report['arm_lower_motion']
            if motion['r0_lift_change_mm'] >= -.15 or motion['r0_pad_change_world_mm'][2] >= -.15:
                previous = wait_for_feedback('리프트와 그리퍼가 실제로 내려간 변위를 확인하지 못했습니다.')
            else:
                phase = ARM_LOWER_CHECK
        elif phase in atlas_r1_side_view.PHASES:
            if not side_motion['verified_direction']:
                previous = wait_for_feedback('정착 뒤 R1 시야 변경 동작의 실제 변위를 확인하지 못했습니다.')
            elif phase == atlas_r1_side_view.TRANSLATE:
                phase = atlas_r1_side_view.YAW
        elif phase in GUIDE_PHASES:
            if not guided_motion['verified_direction']:
                previous = wait_for_feedback('정착 뒤 요청한 방향의 실제 변위를 확인하지 못했습니다.')
            elif phase != GUIDE_LOWER:
                phase = GUIDE_PHASES[GUIDE_PHASES.index(phase)+1]
        elif phase == REAR_GUIDE:
            if kind == 'move':
                if rear_motion['rear_gain_mm'] < .15 or rear_motion['radial_change_mm'] < -.25:
                    previous = wait_for_feedback('R0가 착용자와의 간격을 지키며 등 뒤 쪽으로 움직였는지 확인하지 못했습니다.')
                else:
                    report['r0_rear_moves'] = report.get('r0_rear_moves',0)+1
                    report['r0_rear_gain_mm'] = round(report.get('r0_rear_gain_mm',0)+rear_motion['rear_gain_mm'],3)
        elif phase in CROWN_ROOM_PHASES:
            if kind == 'park_r1':
                report['r1_parked'] = dict(step=sim.observation_step, views=decision['views'], evidence=decision['evidence'])
                phase = CROWN_CONTINUE
            elif phase == CROWN_SHOULDER:
                if observed_orbit['clockwise_travel_mm'] < .2 or observed_orbit['radial_change_mm'] < -.2:
                    previous = wait_for_feedback('R1이 착용자에게 접근하지 않으면서 왼쪽 옆으로 움직였는지 확인하지 못했습니다.')
                else:
                    report['r1_shoulder_moves'] = report.get('r1_shoulder_moves',0) + 1
                    report['r1_shoulder_clockwise_mm'] = round(report.get('r1_shoulder_clockwise_mm',0)
                                                              + observed_orbit['clockwise_travel_mm'],3)
            elif outward_mm < .2:
                previous = wait_for_feedback('R1이 착용자 바깥쪽으로 물러난 변위를 확인하지 못했습니다.')
            else:
                report['r1_retreat_pulses'] = report.get('r1_retreat_pulses',0) + 1
                report['r1_retreat_mm'] = round(report.get('r1_retreat_mm',0) + outward_mm,3)
        elif phase in ORBIT_PHASES:
            if observed_orbit['clockwise_travel_mm']<.2 or observed_orbit['radial_change_mm']<-.2:
                report['closure_reason']='neck_dressing_clockwise_motion_not_verified'
                return 'uncertain'
            report['left_shoulder_moves']+=1
            if orbit_start is None:
                orbit_start=start
            if phase=='left_shoulder_extra':
                report['left_shoulder_extra_step']=sim.observation_step
                phase='position'
        elif phase=='orbit_release':
            phase='left_shoulder_orbit'
        elif phase=='base_retreat':
            if outward_mm is None or outward_mm<.2:
                report['closure_reason']='neck_dressing_outward_retreat_not_measured'
                return 'uncertain'
            retreat_start=start
            phase='release'
        elif kind == 'release':
            phase = 'position'
        elif kind == 'close':
            phase = 'test_grasp'
        elif phase == 'test_grasp':
            if not forearm.measured(action, item['measured_motion']):
                report['closure_reason'] = 'neck_dressing_regrasp_test_not_measured'
                return 'uncertain'
            grasp_test_start = start
            phase = 'confirm_grasp'
