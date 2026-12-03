"""Translate the R1 base on a fixed line defined by its closed gripper heading."""

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_r1_front_orbit as held, atlas_r1_left_arm_view as view
from participant.ops.atlas_overview_orbit import project_base_motion


PHASE = 'r1_gripper_axis_backaway'
GRIPPER_VIEW_LEFT_PHASE = 'r1_gripper_view_left'
LINE_LIMIT_MM = 8.
SPEED = .10
VIEW_LEFT_ARM_LIMITS = np.array([.008,.020,.04,.04,.04])


def start(geometry, obs, *, gripper_view_left=False, viewer_left_bias=None):
    tracking = view.gripper_forward_start(obs)
    x,y = tracking['axis_world_xy']
    if gripper_view_left:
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
        raise ValueError('R1 moved outside the straight line set by the restored gripper direction')
    limit = view.FORWARD_LINE_MAX_STEERING_RAD
    steering = float(np.clip(-tracking['bias_rad']-.08*cross_mm,-limit,limit))
    world = np.cos(steering)*axis+np.sin(steering)*cross
    obs = dict(obs,base_pose_world=np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7))
    axes = np.column_stack([project_base_motion(geometry,obs,1,velocity)['motion_world_xy']
                            for velocity in ((1,0),(0,1))])
    if abs(np.linalg.det(axes))<.5:
        raise ValueError('The public R1 base orientation does not resolve the straight line')
    local = np.linalg.solve(axes,world)
    action = np.zeros((2,9),dtype=np.float32)
    action[1,:2] = SPEED*local/np.linalg.norm(local)
    projected = project_base_motion(geometry,obs,1,action[1,:2])
    movement = np.asarray(projected['motion_world_xy'])*linear_rate*view.STEP_SECONDS*steps
    margins = view._clearance(geometry,obs,movement_xy=1.4*movement)
    if not view._clear(margins):
        raise view.MotionClearanceError('The straight R1 path lacks wearer, chair or robot clearance')
    return validate_action(action,steps),dict(projected,purpose=tracking['phase'],expected_grips=[True,True],steering_rad=steering,
                                              predicted_clearance={key:round(value,4) for key,value in margins.items()})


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
    total_mm = round(1000*float((end-origin)@axis),3)
    tracking['sideways_left_mm' if viewer_left else 'holding_reverse_mm'] = total_mm
    tracking.update(cross_mm=round(cross_offsets[-1],3),
                    peak_absolute_base_cross_mm=round(max(tracking['peak_absolute_base_cross_mm'],
                                                         *map(abs,cross_offsets)),3))
    margins = view._clearance(geometry,after)
    limits = VIEW_LEFT_ARM_LIMITS if viewer_left else held.FIXED_JOINT_LIMITS
    stable,pose = held.measure_holding_pose(before,moved,after,tracking,limits=limits)
    verified = (stable and min(along_mm,pad_mm)>.5 and abs(cross_mm)<max(1.5,.25*along_mm)
                and max(map(abs,cross_offsets))<=LINE_LIMIT_MM
                and view._clear(margins) and view._clear(view._clearance(geometry,moved)))
    travel = (dict(r1_sideways_left_mm=round(along_mm,3),r1_pad_sideways_left_mm=round(pad_mm,3),total_sideways_left_mm=total_mm)
              if viewer_left else
              dict(r1_backaway_mm=round(along_mm,3),r1_pad_backaway_mm=round(pad_mm,3),total_backaway_mm=total_mm))
    return dict(verified_direction=bool(verified),line_cross_mm=tracking['cross_mm'],
                measured_clearance={key:round(value,4) for key,value in margins.items()},**travel,**pose)
