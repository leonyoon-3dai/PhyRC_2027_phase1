"""Advance the closed R1 chassis briefly, then turn that chassis clockwise in place."""

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_r1_front_orbit as held, atlas_r1_left_arm_view as view
from participant.ops.atlas_overview_orbit import project_base_motion


PHASE = 'r1_forward_then_clockwise_yaw'
GRIPPER_VIEW_LEFT_PHASE = 'r1_gripper_view_left_then_clockwise_yaw'
FORWARD_PULSES = 2
FORWARD_SPEED = .10
HELD_LIMITS = np.array([.008,.020,.04,.04,.04])


def _forward_axis(geometry, obs):
    obs = dict(obs,base_pose_world=np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7))
    return np.asarray(project_base_motion(geometry,obs,1,(1.,0.))['motion_world_xy'],dtype=float)


def start(geometry, obs, *, gripper_view_left=False):
    forward = _forward_axis(geometry,obs)
    forward /= np.linalg.norm(forward)
    stage = 'sideways_left' if gripper_view_left else 'forward'
    if gripper_view_left:
        gripper = view.gripper_forward_start(obs)['axis_world_xy']
        forward = np.array([gripper[1],-gripper[0]],dtype=float)
    return dict(stage=stage,forward_pulses=0,forward_mm=0.,forward_world_xy=forward.tolist(),
                gripper_view_left=bool(gripper_view_left),
                **held.holding_pose(obs))


def _targets_held(obs, tracking):
    return (atlas_skills.closed_grips(obs)==[True,True]
            and np.allclose(held._fixed_targets(obs),tracking['fixed_targets'],rtol=0.,atol=1.e-5))


def candidate(geometry, obs, tracking, steps, scales):
    purpose = GRIPPER_VIEW_LEFT_PHASE if tracking['gripper_view_left'] else PHASE
    if not 1<=steps<=2 or not _targets_held(obs,tracking):
        raise ValueError('R1 forward and yaw require both original closed-gripper and arm targets')
    if tracking['stage']=='yaw':
        action,plan = view._clockwise_yaw_candidate(geometry,obs,steps,scales['BASE_ANGULAR_RATE'],
                                                    held_arm=tracking['held_r1_joints'],holding_both=True,
                                                    held_limits=HELD_LIMITS)
        return action,dict(plan,purpose=purpose,stage='yaw')

    rate = scales['BASE_LINEAR_RATE']
    if not 0.<rate<=1. or tracking['forward_pulses']>=FORWARD_PULSES:
        raise ValueError('R1 forward is reserved for the two short source maneuvers')
    local = np.array([FORWARD_SPEED,0.])
    projected = _forward_axis(geometry,obs)*FORWARD_SPEED
    if tracking['gripper_view_left']:
        public = dict(obs,base_pose_world=np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7))
        axes = np.column_stack([project_base_motion(geometry,public,1,axis)['motion_world_xy']
                                for axis in ((1.,0.),(0.,1.))])
        if abs(np.linalg.det(axes))<.5:
            raise ValueError('The native R1 chassis orientation does not resolve viewer-left motion')
        local = np.linalg.solve(axes,tracking['forward_world_xy'])
        local *= FORWARD_SPEED/np.linalg.norm(local)
        projected = axes@local
    movement = projected*rate*view.STEP_SECONDS*steps
    margins = view._clearance(geometry,obs,movement_xy=1.4*movement)
    if not view._clear(margins):
        raise view.MotionClearanceError('The initial R1 translation lacks wearer, chair or robot clearance')
    action = np.zeros((2,9),dtype=np.float32)
    action[1,:2] = local
    return validate_action(action,steps),dict(purpose=purpose,stage=tracking['stage'],expected_grips=[True,True],
                                              predicted_clearance={key:round(value,4) for key,value in margins.items()})


def measure(geometry, before, moved, after, plan, tracking):
    if plan['stage']=='yaw':
        measured = view.measure_clockwise_yaw(geometry,before,moved,after,plan,tracking['yaw'],
                                               continuous=True,held_limits=HELD_LIMITS)
        extension_before = view._r1_joint_values(before)[1]
        pulse_delta_mm = 1000*max(abs(view._r1_joint_values(value)[1]-extension_before) for value in (moved,after))
        pad_offset_mm = 1000*max(np.linalg.norm(view._world_pad(value,0)-tracking['r0_world_pad']) for value in (moved,after))
        measured['verified_direction'] = bool(measured['verified_direction'] and pulse_delta_mm<6.
                                              and pad_offset_mm<10.
                                              and all(_targets_held(value,tracking) for value in (moved,after)))
        return dict(measured,stage='yaw',forward_mm=tracking['forward_mm'],r1_pulse_telescope_drift_mm=round(pulse_delta_mm,3),
                    r0_pad_offset_mm=round(pad_offset_mm,3))

    axis = np.asarray(tracking['forward_world_xy'],dtype=float)
    cross = np.array([-axis[1],axis[0]])
    origin,end = (np.asarray(value['base_pose_world'],dtype=float).reshape(2,7)[1,:2] for value in (before,after))
    travel = 1000*(end-origin)
    advance,cross_mm = float(travel@axis),float(travel@cross)
    stable,pose = held.measure_holding_pose(before,moved,after,tracking)
    measured_clearance = view._clearance(geometry,after)
    verified = (stable and advance>.5 and abs(cross_mm)<max(1.5,.25*advance)
                and pose['r1_heading_drift_deg']<.6 and view._clear(measured_clearance)
                and view._clear(view._clearance(geometry,moved)))
    if verified:
        tracking['forward_pulses'] += 1
        tracking['forward_mm'] = round(tracking['forward_mm']+advance,3)
        if tracking['forward_pulses']==FORWARD_PULSES:
            tracking.update(stage='yaw',yaw=view.clockwise_yaw_start(after,hold_current_arm=True))
            tracking['yaw']['held_r1_joints'] = tracking['held_r1_joints']
            tracking['yaw']['held_arm_extension_m'] = tracking['held_r1_joints'][1]
    return dict(stage=plan['stage'],verified_direction=bool(verified),forward_mm=tracking['forward_mm'],
                r1_forward_pulse_mm=round(advance,3),r1_forward_cross_mm=round(cross_mm,3),**pose,
                measured_clearance={key:round(value,4) for key,value in measured_clearance.items()})
