"""Turn the R1 base in place to aim its closed gripper toward the wearer."""

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_r1_front_orbit as held, atlas_r1_left_arm_view as view


PHASE = 'r1_face_wearer'
ALIGNMENT_TOLERANCE_DEG = 3.
HELD_LIMITS = np.array([.008,.020,.04,.04,.04])
OPERATOR_CLEARANCE_SOURCE = {
    'target_run': 'atlas-demo0199-a01',
    'branch_lane': 'left',
    'source_run': 'atlas-demo0197-a01',
    'source_step': 0,
    'slot_observation_step': 0,
    'slot_sha256': 'a8e479750daabd61a44eee7cd682bf2b2b16082f8abad95514b2531f5231efc5',
}


def _aim_error(geometry, obs):
    forward = np.asarray(view.gripper_forward_start(obs)['axis_world_xy'])
    target = np.asarray(geometry['center_world_xy'],dtype=float)-view._world_pad(obs,1)[:2]
    distance = float(np.linalg.norm(target))
    if not np.isfinite(distance) or distance<.12:
        raise ValueError('The gripper pose must define a clear horizontal bearing to the wearer')
    cross = forward[0]*target[1]-forward[1]*target[0]
    return float(np.degrees(np.arctan2(cross,forward@target)))


def start(geometry, obs, *, continue_clockwise=False, source=None):
    remaining = _aim_error(geometry,obs)
    tracking = view.clockwise_yaw_start(obs,hold_current_arm=True)
    tracking.update(start_aim_error_deg=remaining,aim_error_deg=remaining,**held.holding_pose(obs))
    if continue_clockwise:
        tracking['continue_clockwise'] = True
    if source and source.get('source_r1_face_wearer_operator_clearance_override') is True:
        if not continue_clockwise or any(source.get(key)!=value for key,value in OPERATOR_CLEARANCE_SOURCE.items()):
            raise ValueError('The operator clearance exception belongs only to the verified left 197 terminal for 199')
        tracking['operator_clearance_override'] = True
    return tracking


def _targets_held(obs, tracking):
    return (atlas_skills.closed_grips(obs)==[True,True]
            and np.allclose(held._fixed_targets(obs),tracking['fixed_targets'],rtol=0.,atol=1.e-5))


def _clear_operator_sweep(margins):
    return all(margins[key]>=minimum for key,minimum in view.CLEARANCE_FLOORS.items() if key!='fingertip_r0_m')


def _gripper_envelopes(obs):
    """Approximate each observed capture envelope from its pad center and fingertip origins."""
    bases = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)
    tips = np.asarray(obs['fingertip_position_base'],dtype=float).reshape(2,2,3)
    centers = np.asarray([view._world_pad(obs,robot) for robot in range(2)])
    radii = [max(np.linalg.norm(base[:3]+view._rotate(base[3:],tip)-center) for tip in fingers)
             for base,fingers,center in zip(bases,tips,centers,strict=True)]
    if not np.isfinite(np.r_[centers.ravel(),radii]).all() or min(radii)<=0.:
        raise ValueError('The current public poses do not resolve both gripper envelopes')
    return centers,np.asarray(radii)


def _predicted_envelope_gap(obs, yaw):
    centers,radii = _gripper_envelopes(obs)
    base = np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7)[1,:3]
    offset = centers[1]-base
    target = centers[0,:2]-base[:2]
    closest = np.arctan2(offset[0]*target[1]-offset[1]*target[0],offset[:2]@target)
    angle = np.clip(closest,min(0.,yaw),max(0.,yaw))
    c,s = np.cos(angle),np.sin(angle)
    rotated = np.array([c*offset[0]-s*offset[1],s*offset[0]+c*offset[1],offset[2]])
    return float(np.linalg.norm(base+rotated-centers[0])-radii.sum())


def _observed_envelope_gap(before, moved, after):
    envelopes = [_gripper_envelopes(obs) for obs in (before,moved,after)]
    gaps = []
    for (centers0,radii0),(centers1,radii1) in zip(envelopes,envelopes[1:]):
        first = centers0[1]-centers0[0]
        change = centers1[1]-centers1[0]-first
        length = float(change@change)
        fraction = np.clip(-(first@change)/length,0.,1.) if length>0. else 0.
        gaps.append(np.linalg.norm(first+fraction*change)-np.maximum(radii0,radii1).sum())
    return float(min(gaps))


def candidate(geometry, obs, tracking, steps, angular_rate):
    if (not 1<=steps<=2 or not 0.<angular_rate<=5. or not _targets_held(obs,tracking)
            or np.any(np.abs(view._r1_joint_values(obs)-tracking['held_r1_joints'])>=HELD_LIMITS)):
        raise ValueError('R1 gripper alignment requires a short yaw pulse with both grasps and arm targets held')
    remaining = _aim_error(geometry,obs)
    if abs(remaining)<=ALIGNMENT_TOLERANCE_DEG:
        raise ValueError('R1 gripper alignment is already within the angular tolerance')
    if tracking.get('continue_clockwise') and remaining>0.:
        raise ValueError('Clockwise rotation no longer approaches the wearer')
    sign = 1 if remaining>0 else -1
    speed = view.CLOCKWISE_YAW_SLOW_SPEED
    angle = sign*speed*angular_rate*view.STEP_SECONDS*steps
    margins = view._clearance(geometry,obs,yaw=1.4*angle)
    override = tracking.get('operator_clearance_override') is True
    clearance_check = _clear_operator_sweep if override else view._clear
    if not clearance_check(margins):
        raise view.MotionClearanceError('The R1 yaw sweep lacks wearer, chair or robot clearance')
    details = {}
    if override:
        gap = _predicted_envelope_gap(obs,1.4*angle)
        if gap<=0.:
            raise view.MotionClearanceError('The R1 yaw sweep overlaps the observed R0 gripper envelope')
        details.update(operator_clearance_override=True,r0_gripper_envelope_gap_m=round(gap,4))
    action = np.zeros((2,9),dtype=np.float32)
    action[1,2] = sign*speed
    return validate_action(action,steps),dict(
        purpose=PHASE,yaw_sign=sign,expected_grips=[True,True],aim_error_deg=round(remaining,4),
        nominal_yaw_deg=round(float(np.degrees(angle)),4),
        predicted_clearance={key:round(value,4) for key,value in margins.items()},**details)


def measure(geometry, before, moved, after, plan, tracking):
    override = tracking.get('operator_clearance_override') is True
    motion = view.measure_clockwise_yaw(geometry,before,moved,after,plan,tracking,
                                       continuous=True,held_limits=HELD_LIMITS,
                                       clearance_check=_clear_operator_sweep if override else view._clear)
    remaining = _aim_error(geometry,after)
    progress = abs(_aim_error(geometry,before))-abs(remaining)
    tracking['aim_error_deg'] = remaining
    bases = [np.asarray(scene['base_pose_world'],dtype=float).reshape(2,7) for scene in (moved,after)]
    origin = np.asarray(tracking['start_base_poses'],dtype=float)
    r0_base_drift_mm = 1000*max(np.linalg.norm(base[0,:2]-origin[0,:2]) for base in bases)
    r0_pad_drift_mm = 1000*max(np.linalg.norm(view._world_pad(scene,0)-tracking['r0_world_pad'])
                             for scene in (moved,after))
    r1_extension_drift_mm = 1000*max(abs(view._r1_joint_values(scene)[1]-view._r1_joint_values(before)[1])
                                   for scene in (moved,after))
    gap = _observed_envelope_gap(before,moved,after) if override else None
    if override:
        motion.update(operator_clearance_override=True,r0_gripper_envelope_gap_m=round(gap,4))
    verified = (motion['verified_direction'] and progress>0. and (gap is None or gap>0.)
                and (tracking.get('continue_clockwise')
                     or motion['peak_center_slip_mm']<=view.CLOCKWISE_YAW_CENTER_LIMIT_MM)
                and max(r0_base_drift_mm,r0_pad_drift_mm)<10. and r1_extension_drift_mm<5.
                and all(_targets_held(scene,tracking) for scene in (moved,after)))
    return dict(motion,verified_direction=bool(verified),aim_error_deg=round(remaining,4),
                aim_progress_deg=round(progress,4),r0_cumulative_base_drift_mm=round(r0_base_drift_mm,3),
                r0_cumulative_pad_drift_mm=round(r0_pad_drift_mm,3),
                r1_pulse_telescope_drift_mm=round(r1_extension_drift_mm,3))
