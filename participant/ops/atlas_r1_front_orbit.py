"""Move the R1 chassis on a wearer-centered clockwise arc with both grasps held."""

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_r1_left_arm_view as view, atlas_r1_side_view as side
from participant.ops.atlas_overview_orbit import project_base_motion


PHASE = 'r1_clockwise_front_orbit'
FRONT_TOLERANCE_DEG = 3.
SPEED = .10
RADIAL_LIMIT_MM = 18.
FIXED_JOINT_LIMITS = np.array([.008,.012,.04,.04,.04])


def _radial(geometry, obs):
    bases = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)
    radius = bases[1,:2]-geometry['center_world_xy']
    length = float(np.linalg.norm(radius))
    if not np.isfinite(length) or length<.12:
        raise ValueError('The public R1 pose must define a wearer-centered radius')
    return radius/length,length


def _clockwise_deg(radial, target):
    cross = radial[1]*target[0]-radial[0]*target[1]
    return float(np.degrees(np.arctan2(cross,radial@target)))


def _fixed_targets(obs):
    return np.asarray(obs['controller_target'],dtype=float).reshape(2,9)[:,:6]


def holding_pose(obs):
    return dict(held_r1_joints=view._r1_joint_values(obs).tolist(),fixed_targets=_fixed_targets(obs).tolist(),
                start_base_poses=np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7).tolist(),
                r0_world_pad=view._world_pad(obs,0).tolist())


def start(geometry, obs):
    center = np.asarray(geometry['center_world_xy'],dtype=float)
    front = center-np.asarray(geometry['rear_world_xy'],dtype=float)
    norm = np.linalg.norm(front)
    if not np.isfinite(norm) or norm<.1:
        raise ValueError('The approved wearer geometry must define front and rear')
    front /= norm
    radial,radius = _radial(geometry,obs)
    remaining = _clockwise_deg(radial,front)
    if remaining < -FRONT_TOLERANCE_DEG:
        raise ValueError('The settled R1 base would need to turn counterclockwise for the short approach to front')
    return dict(radius_m=radius,front_world_xy=front.tolist(),initial_radial_world_xy=radial.tolist(),
                start_remaining_deg=remaining,remaining_deg=remaining,clockwise_deg=0.,radius_error_mm=0.,
                **holding_pose(obs))


def candidate(geometry, obs, tracking, steps, linear_rate):
    if (not 1<=steps<=2 or not 0.<linear_rate<=1. or atlas_skills.closed_grips(obs)!=[True,True]
            or not np.allclose(_fixed_targets(obs),tracking['fixed_targets'],rtol=0.,atol=1.e-5)):
        raise ValueError('The clockwise front orbit requires a short pulse and both original closed-gripper targets')
    radial,radius = _radial(geometry,obs)
    error_mm = 1000*(radius-tracking['radius_m'])
    if abs(error_mm)>RADIAL_LIMIT_MM:
        raise ValueError('The R1 base moved outside its wearer-centered circle tolerance')
    tangent = np.array([radial[1],-radial[0]])
    direction = tangent-float(np.clip(.06*error_mm,-.25,.25))*radial
    obs = dict(obs,base_pose_world=np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7))
    axes = np.column_stack([project_base_motion(geometry,obs,1,axis)['motion_world_xy']
                            for axis in ((1,0),(0,1))])
    if abs(np.linalg.det(axes))<.5:
        raise ValueError('The public R1 orientation does not resolve the clockwise tangent command')
    local = np.linalg.solve(axes,direction)
    action = np.zeros((2,9),dtype=np.float32)
    action[1,:2] = SPEED*local/np.linalg.norm(local)
    projected = project_base_motion(geometry,obs,1,action[1,:2])
    movement = np.asarray(projected['motion_world_xy'])*linear_rate*view.STEP_SECONDS*steps
    margins = view._clearance(geometry,obs,movement_xy=1.4*movement)
    if not view._clear(margins):
        raise view.MotionClearanceError('The clockwise front orbit lacks wearer, chair or robot clearance')
    return validate_action(action,steps),dict(projected,purpose=PHASE,expected_grips=[True,True],
                                              predicted_clearance={key:round(value,4) for key,value in margins.items()})


def measure_holding_pose(before, moved, after, tracking, *, limits=FIXED_JOINT_LIMITS):
    joints = np.array([view._r1_joint_values(value) for value in (moved,after)])
    fixed_delta = np.max(np.abs(joints-tracking['held_r1_joints']),axis=0)
    extension_pulse_delta = np.max(np.abs(joints[:,1]-view._r1_joint_values(before)[1]))
    poses = np.array([np.asarray(value['base_pose_world'],dtype=float).reshape(2,7) for value in (moved,after)])
    initial = np.asarray(tracking['start_base_poses'],dtype=float)
    qdot = np.abs(poses[:,1,3:]@initial[1,3:])/(np.linalg.norm(poses[:,1,3:],axis=1)*np.linalg.norm(initial[1,3:]))
    base_turn = float(np.degrees(2*np.arccos(np.clip(np.min(qdot),0.,1.))))
    r0_still = (1000*np.linalg.norm(poses[:,0,:2]-initial[0,:2],axis=1).max()<10.
                and all(1000*np.linalg.norm(view._world_pad(value,0)-tracking['r0_world_pad'])<10.
                        for value in (moved,after)))
    same_grasp = all(atlas_skills.closed_grips(value)==[True,True]
                     and np.allclose(_fixed_targets(value),tracking['fixed_targets'],rtol=0.,atol=1.e-5)
                     for value in (moved,after))
    stable = (base_turn<2. and r0_still and same_grasp and np.all(fixed_delta<limits)
              and extension_pulse_delta<.005)
    return bool(stable),dict(r1_heading_drift_deg=round(base_turn,4),r1_held_joint_drift=fixed_delta.round(6).tolist())


def measure(geometry, before, moved, after, plan, tracking):
    motion = side.measure_motion({'r1_side_view_geometry':geometry},before,after,side.TRANSLATE,plan,
                                 expected_grips=(True,True))
    active,end = [_radial(geometry,value) for value in (moved,after)]
    remaining = _clockwise_deg(end[0],np.asarray(tracking['front_world_xy']))
    radius_errors = [1000*(radius-tracking['radius_m']) for _,radius in (active,end)]
    tracking.update(remaining_deg=round(remaining,4),radius_error_mm=round(radius_errors[-1],3),
                    clockwise_deg=round(tracking['start_remaining_deg']-remaining,4))
    margins = view._clearance(geometry,after)
    stable,pose = measure_holding_pose(before,moved,after,tracking)
    verified = (motion['clockwise_travel_mm']>.5 and max(map(abs,radius_errors))<=RADIAL_LIMIT_MM
                and abs(motion['r1_yaw_deg'])<.65 and stable
                and view._clear(margins) and view._clear(view._clearance(geometry,moved)))
    return dict(motion,verified_direction=bool(verified),remaining_front_deg=tracking['remaining_deg'],
                clockwise_deg=tracking['clockwise_deg'],radius_error_mm=tracking['radius_error_mm'],
                measured_clearance={key:round(value,4) for key,value in margins.items()},**pose)
