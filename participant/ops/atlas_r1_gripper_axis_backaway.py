"""Translate the R1 base along a fixed line while preserving both grasps."""

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_r1_front_orbit as held, atlas_r1_left_arm_view as view
from participant.ops.atlas_overview_orbit import project_base_motion


PHASE = 'r1_gripper_axis_backaway'
GRIPPER_AXIS_FORWARD_PHASE = 'r1_gripper_axis_forward_while_holding'
GRIPPER_VIEW_LEFT_PHASE = 'r1_gripper_view_left'
GRIPPER_VIEW_RIGHT_PHASE = 'r1_gripper_view_right'
WEARER_RIGHT_PHASE = 'r1_wearer_right'
LINE_LIMIT_MM = 8.
SPEED = .10
SIDEWAYS_ARM_LIMITS = np.array([.008,.020,.04,.04,.04])


def start(geometry, obs, *, gripper_view_left=False, viewer_left_bias=None, gripper_view_right=False,
          wearer_right=False, gripper_axis_forward=False):
    if wearer_right:
        tracking = view._line_start(obs,-view._left_direction(geometry))
        tracking.update(phase=WEARER_RIGHT_PHASE,wearer_right_mm=0.,**held.holding_pose(obs))
        return tracking
    tracking = view.gripper_forward_start(obs)
    x,y = tracking['axis_world_xy']
    if gripper_axis_forward:
        tracking['phase'] = GRIPPER_AXIS_FORWARD_PHASE
    elif gripper_view_right:
        tracking.update(axis_world_xy=[-y,x],phase=GRIPPER_VIEW_RIGHT_PHASE,sideways_right_mm=0.)
    elif gripper_view_left:
        bias = tracking['bias_rad'] if viewer_left_bias is None else viewer_left_bias
        tracking.update(axis_world_xy=[y,-x],phase=GRIPPER_VIEW_LEFT_PHASE,bias_rad=bias,sideways_left_mm=0.)
    else:
        tracking.update(axis_world_xy=[-x,-y],phase=PHASE,holding_reverse_mm=0.)
    tracking.update(held.holding_pose(obs))
    return tracking


def _position(obs):
    return np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[1,:2]


def candidate(geometry, obs, tracking, steps, linear_rate):
    if (not 1<=steps<=2 or not 0.<linear_rate<=1. or atlas_skills.closed_grips(obs)!=[True,True]
            or not np.allclose(held._fixed_targets(obs),tracking['fixed_targets'],rtol=0.,atol=1.e-5)):
        raise ValueError('R1 straight translation requires a short pulse and both original closed-gripper targets')
    axis = np.asarray(tracking['axis_world_xy'],dtype=float)
    cross = np.array([-axis[1],axis[0]])
    cross_mm = 1000*float((_position(obs)-tracking['origin_world_xy'])@cross)
    if abs(cross_mm)>LINE_LIMIT_MM:
        raise ValueError('R1 moved outside its approved straight line')
    limit = view.FORWARD_LINE_MAX_STEERING_RAD
    steering = float(np.clip(-tracking['bias_rad']-.08*cross_mm,-limit,limit))
    world = np.cos(steering)*axis+np.sin(steering)*cross
    obs = dict(obs,base_pose_world=np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7))
    axes = np.column_stack([project_base_motion(geometry,obs,1,velocity)['motion_world_xy']
                            for velocity in ((1,0),(0,1))])
    if abs(np.linalg.det(axes))<.5:
        raise ValueError('The public R1 base orientation does not resolve the straight line')
    local = np.linalg.solve(axes,world)
    local /= np.linalg.norm(local)
    action = np.zeros((2,9),dtype=np.float32)
    speeds = (SPEED,.075,.05) if tracking['phase']==GRIPPER_AXIS_FORWARD_PHASE else (SPEED,)
    for speed in speeds:
        action[1,:2] = speed*local
        projected = project_base_motion(geometry,obs,1,action[1,:2])
        movement = np.asarray(projected['motion_world_xy'])*linear_rate*view.STEP_SECONDS*steps
        margins = view._clearance(geometry,obs,movement_xy=1.4*movement)
        if view._clear(margins):
            return validate_action(action,steps),dict(projected,purpose=tracking['phase'],expected_grips=[True,True],
                steering_rad=steering,predicted_clearance={key:round(value,4) for key,value in margins.items()})
    raise view.MotionClearanceError('The straight R1 path lacks wearer, chair or robot clearance')


def measure(geometry, before, moved, after, plan, tracking):
    axis = np.asarray(tracking['axis_world_xy'],dtype=float)
    cross = np.array([-axis[1],axis[0]])
    initial,active,end = (_position(value) for value in (before,moved,after))
    pulse = 1000*(end-initial)
    along_mm,cross_mm = float(pulse@axis),float(pulse@cross)
    pad_mm = 1000*float((view._world_pad(after,1)-view._world_pad(before,1))[:2]@axis)
    origin = tracking['origin_world_xy']
    cross_offsets = [1000*float((point-origin)@cross) for point in (active,end)]
    if along_mm>.5:
        bias = np.arctan2(cross_mm,along_mm)-plan['steering_rad']
        limit = view.FORWARD_LINE_MAX_STEERING_RAD
        tracking['bias_rad'] = float(np.clip(.55*tracking['bias_rad']+.45*bias,-limit,limit))
    viewer_left = tracking['phase']==GRIPPER_VIEW_LEFT_PHASE
    viewer_right = tracking['phase']==GRIPPER_VIEW_RIGHT_PHASE
    wearer_right = tracking['phase']==WEARER_RIGHT_PHASE
    forward = tracking['phase']==GRIPPER_AXIS_FORWARD_PHASE
    total_mm = round(1000*float((end-origin)@axis),3)
    total_key, direction = {
        GRIPPER_AXIS_FORWARD_PHASE:('forward_mm','forward'),
        GRIPPER_VIEW_LEFT_PHASE:('sideways_left_mm','sideways_left'),
        GRIPPER_VIEW_RIGHT_PHASE:('sideways_right_mm','sideways_right'),
        WEARER_RIGHT_PHASE:('wearer_right_mm','wearer_right'),
        PHASE:('holding_reverse_mm','backaway'),
    }[tracking['phase']]
    tracking[total_key] = total_mm
    tracking.update(cross_mm=round(cross_offsets[-1],3),
                    peak_absolute_base_cross_mm=round(max(tracking['peak_absolute_base_cross_mm'],
                                                         *map(abs,cross_offsets)),3))
    margins = view._clearance(geometry,after)
    limits = SIDEWAYS_ARM_LIMITS if viewer_left or viewer_right or wearer_right else held.FIXED_JOINT_LIMITS
    stable,pose = held.measure_holding_pose(before,moved,after,tracking,limits=limits)
    progress = along_mm if forward or viewer_right or wearer_right else min(along_mm,pad_mm)
    verified = (stable and progress>.5 and abs(cross_mm)<max(1.5,.25*along_mm)
                and max(map(abs,cross_offsets))<=LINE_LIMIT_MM
                and view._clear(margins) and view._clear(view._clearance(geometry,moved)))
    travel = {f'r1_{direction}_mm':round(along_mm,3),f'r1_pad_{direction}_mm':round(pad_mm,3),
              f'total_{direction}_mm':total_mm}
    return dict(verified_direction=bool(verified),line_cross_mm=tracking['cross_mm'],
                measured_clearance={key:round(value,4) for key,value in margins.items()},**travel,**pose)
