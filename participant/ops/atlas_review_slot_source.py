"""Freeze operator-selected periodic checkpoints with exact settled review evidence."""
from hashlib import sha256 as hash_bytes
import json
from pathlib import Path
import re

import h5py
import numpy as np

from participant.collection import atlas_forearm_draw as forearm, named_actions
from participant.ops.atlas_evidence_hash import sha256
from participant.collection.codex_actor import SOL_MODEL
from participant.ops import atlas_branch, atlas_branch_campaign as campaign, atlas_branch_source as sources
from participant.ops import atlas_restore_practice as practice
from participant.ops.atlas_recorded_terminal import CONTINUITY_DIR, matches_native_settle, supported_boundary


DIRECTORY = Path('atlas-branches/review-slots')
RUN = re.compile(r'atlas-demo([0-9]{4,})-a([0-9]{2,})')
DESCRIPTOR = re.compile(r'(atlas-demo[0-9]{4,}-a[0-9]{2,})-step-([0-9]{6,})-for-([0-9]{4,}-a[0-9]{2,})\.json')
STRAIGHT_AFTER_LOWER_SOURCES = campaign.R0_STRAIGHT_REAR_AFTER_LOWER_SOURCES | campaign.R0_STRAIGHT_REAR_RETRY_SOURCES
BASE_YAW_REAR_SOURCES = campaign.R0_BASE_YAW_REAR_SOURCES | campaign.R0_BASE_YAW_REAR_RETRY_SOURCES
TRACKED_REAR_SOURCES = (BASE_YAW_REAR_SOURCES | campaign.R0_FASTER_STRAIGHT_REAR_SOURCES
                       | campaign.R0_CLOCKWISE_AFTER_STRAIGHT_SOURCES | campaign.R1_BLUE_EDGE_VIEW_SOURCES
                       | campaign.R1_BLUE_EDGE_VIEW_YAW_START_SOURCES)
TRACKED_REAR_DONORS = campaign.R0_STRAIGHT_REAR_RETRY_SOURCES | campaign.R0_FASTER_STRAIGHT_REAR_SOURCES
HOLDING_YAW_HANDOFFS = campaign.R1_CLOCKWISE_FRONT_ORBIT_SOURCES | {
    run: profile for run,profile in campaign.R1_GRIPPER_AXIS_BACKAWAY_SOURCES.items() if profile.get('periodic_source')
}
GRIPPER_VIEW_HANDOFFS = campaign.R1_GRIPPER_VIEW_LEFT_SOURCES | campaign.R1_GRIPPER_VIEW_RIGHT_SOURCES
HOLDING_BACKAWAY_HANDOFFS = (campaign.R1_FORWARD_THEN_CLOCKWISE_YAW_SOURCES
                            | campaign.R1_GRIPPER_VIEW_LEFT_THEN_CLOCKWISE_YAW_SOURCES
                            | {run:profile for run,profile in GRIPPER_VIEW_HANDOFFS.items() if profile['lane']=='left'})
HOLDING_COMPOUND_HANDOFFS = {run:profile for run,profile in GRIPPER_VIEW_HANDOFFS.items()
                            if profile['lane']=='right'}
BACKAWAY_DONORS = campaign.R1_GRIPPER_AXIS_BACKAWAY_SOURCES | campaign.R1_GRIPPER_AXIS_BACKAWAY_RETRY_SOURCES
ONE_ANCHOR_HANDOFFS = {
    'atlas-demo0083-a01': ('atlas-demo0081-a01', 50, CONTINUITY_DIR/'atlas-demo0079-a01-for-0081-a01.json',
                         'r0_continue_with_retreat'),
    'atlas-demo0084-a01': ('atlas-demo0082-a01', 50, CONTINUITY_DIR/'atlas-demo0080-a01-for-0082-a01.json',
                         'r0_continue_with_retreat'),
    'atlas-demo0085-a01': ('atlas-demo0083-a01', 150, DIRECTORY/'atlas-demo0081-a01-step-000050-for-0083-a01.json',
                         'r0_left_shoulder_view'),
    'atlas-demo0086-a01': ('atlas-demo0084-a01', 150, DIRECTORY/'atlas-demo0082-a01-step-000050-for-0084-a01.json',
                         'r0_left_shoulder_view'),
    'atlas-demo0087-a01': ('atlas-demo0085-a01', 150, DIRECTORY/'atlas-demo0083-a01-step-000150-for-0085-a01.json',
                         'r0_rear_guide'),
    'atlas-demo0088-a01': ('atlas-demo0086-a01', 150, DIRECTORY/'atlas-demo0084-a01-step-000150-for-0086-a01.json',
                         'r0_rear_guide'),
    'atlas-demo0088-a02': ('atlas-demo0086-a01', 150, DIRECTORY/'atlas-demo0084-a01-step-000150-for-0086-a01.json',
                         'r0_rear_guide'),
    'atlas-demo0098-a01': ('atlas-demo0096-a02', 76, CONTINUITY_DIR/'atlas-demo0096-a01-for-0096-a02.json',
                         'r0_approach_and_lower'),
    'atlas-demo0099-a01': ('atlas-demo0097-a01', 320, CONTINUITY_DIR/'atlas-demo0091-a01-for-0097-a01.json',
                         'r0_approach_and_lower'),
    'atlas-demo0100-a01': ('atlas-demo0098-a01', 360, DIRECTORY/'atlas-demo0096-a02-step-000076-for-0098-a01.json',
                         'r0_approach_and_lower'),
    'atlas-demo0105-a01': ('atlas-demo0103-a01', 200, CONTINUITY_DIR/'atlas-demo0101-a02-for-0103-a01.json',
                         'r0_approach_and_lower'),
    'atlas-demo0106-a01': ('atlas-demo0104-a01', 200, CONTINUITY_DIR/'atlas-demo0102-a02-for-0104-a01.json',
                         'r0_approach_and_lower'),
    'atlas-demo0107-a01': ('atlas-demo0103-a01', 200, CONTINUITY_DIR/'atlas-demo0101-a02-for-0103-a01.json',
                         'r0_approach_and_lower'),
    'atlas-demo0108-a01': ('atlas-demo0104-a01', 200, CONTINUITY_DIR/'atlas-demo0102-a02-for-0104-a01.json',
                         'r0_approach_and_lower'),
    campaign.R0_REAR_ORBIT_RIGHT_RUN: ('atlas-demo0112-a01',44,CONTINUITY_DIR/'atlas-demo0108-a01-for-0112-a01.json',
                                      'r0_approach_and_lower'),
    **{target:(profile['donor'],profile['step'],Path(campaign.R0_FASTER_ORBIT_PAIR[profile['donor']]['path']),
               'r0_approach_and_lower') for target,profile in campaign.R0_CONTINUOUS_RETRACT_SOURCES.items()},
    **{target:(profile['donor'],profile['step'],Path(campaign.R0_RESUMED_ORBIT_SOURCES[profile['donor']]['path']),
               'r0_approach_and_lower') for target,profile in campaign.R0_STRAIGHT_REAR_SOURCES.items()},
    campaign.R0_FORWARD_SLACKEN_RIGHT_RUN: (
        campaign.R0_FORWARD_SLACKEN_RIGHT_SOURCE['donor'],campaign.R0_FORWARD_SLACKEN_RIGHT_SOURCE['step'],
        Path(campaign.R0_STRAIGHT_REAR_SOURCES[campaign.R0_FORWARD_SLACKEN_RIGHT_SOURCE['donor']]['path']),
        'r0_approach_and_lower'),
    **{target:(profile['donor'],profile['step'],Path(campaign.R0_ORBIT_UNTIL_FEEDBACK_SOURCES[profile['donor']]['path']),
               'r0_approach_and_lower') for target,profile in campaign.R0_LOWER_AFTER_ORBIT_SOURCES.items()},
    **{target:(profile['donor'],profile['step'],Path(campaign.R0_LOWER_AFTER_ORBIT_SOURCES[profile['donor']]['path']),
               'r0_approach_and_lower') for target,profile in STRAIGHT_AFTER_LOWER_SOURCES.items()},
    **{target:(profile['donor'],profile['step'],Path(TRACKED_REAR_DONORS[profile['donor']]['path']),
               'r0_approach_and_lower') for target,profile in TRACKED_REAR_SOURCES.items()},
    **{target:(profile['donor'],profile['step'],Path(campaign.R1_CLOCKWISE_YAW_START_RETRY_SOURCES[profile['donor']]['path']),
               'r0_approach_and_lower') for target,profile in campaign.R1_GRIPPER_FORWARD_SOURCES.items()},
    **{target:(profile['donor'],profile['step'],Path(campaign.R1_GRIPPER_FORWARD_SOURCES[profile['donor']]['path']),
               'r0_approach_and_lower') for target,profile in campaign.R1_CLOCKWISE_AFTER_GRIPPER_FORWARD_SOURCES.items()},
    **{target:(profile['donor'],profile['step'],Path(campaign.R1_CLOCKWISE_AFTER_GRIPPER_FORWARD_SOURCES[profile['donor']]['path']),
               'r0_approach_and_lower') for target,profile in campaign.R1_VERTICAL_YELLOW_GRASP_SOURCES.items()},
    **{target:(profile['donor'],profile['step'],Path(campaign.R1_CLOCKWISE_AFTER_VERTICAL_GRASP_SOURCES[profile['donor']]['path']),
               'r0_approach_and_lower') for target,profile in campaign.R1_STRAIGHT_CLOTH_GRASP_SOURCES.items()},
    **{target:(profile['donor'],profile['step'],Path(campaign.R1_CONTINUOUS_ARM_EXTENSION_SOURCES[profile['donor']]['path']),
               'r0_approach_and_lower') for target,profile in campaign.R1_SLOW_CLOCKWISE_YAW_SOURCES.items()},
    **{target:(profile['donor'],profile['step'],Path(campaign.R1_SLOW_CLOCKWISE_YAW_SOURCES[profile['donor']]['path']),
               'r0_approach_and_lower') for target,profile in campaign.R1_STRAIGHT_CLOTH_GRASP_AFTER_SLOW_YAW_SOURCES.items()},
    **{target:(profile['donor'],profile['step'],Path(campaign.R1_CONTINUOUS_ARM_EXTENSION_SOURCES[profile['donor']]['path']),
               'r0_approach_and_lower') for target,profile in campaign.R1_STRAIGHT_CLOTH_GRASP_FROM_EARLIER_EXTENSION_SOURCES.items()},
    **{target:(profile['donor'],profile['step'],Path(campaign.R1_CLOCKWISE_YAW_WHILE_HOLDING_SOURCES[profile['donor']]['path']),
               'r0_approach_and_lower') for target,profile in HOLDING_YAW_HANDOFFS.items()},
    **{target:(profile['donor'],profile['step'],Path(BACKAWAY_DONORS[profile['donor']]['path']),
               'r0_approach_and_lower') for target,profile in HOLDING_BACKAWAY_HANDOFFS.items()},
    **{target:(profile['donor'],profile['step'],Path(campaign.R1_FORWARD_THEN_CLOCKWISE_YAW_SOURCES[profile['donor']]['path']),
               'r0_approach_and_lower') for target,profile in HOLDING_COMPOUND_HANDOFFS.items()},
}
HOLDING_YAW_PHASE = 'r1_clockwise_yaw_while_holding'
HOLDING_BACKAWAY_PHASE = 'r1_gripper_axis_backaway'
HOLDING_COMPOUND_PHASE = 'r1_forward_then_clockwise_yaw'
REAR_ORBIT_TARGET = 'atlas-demo0098-a01'
REAR_ORBIT_SLOT_SHA256 = '2a555b5e4ad1d25f343e5e8fc97eb0709caf4762f5d5ea58efc6e5a77609b6d9'
FIXED_BASE_HANDOFFS = {
    'atlas-demo0099-a01': ('f3529444dc8bdf6cb9abfed22f146e47dea5831e4c64c527e324ac072401e5e4', 'arm_extension', -1),
    'atlas-demo0100-a01': ('a52a0e73cc05b594546909e568a1513b10bd0111d938db1368d342ee6e8f4b73', 'wrist_yaw', 1),
}
HEM_HANDOFF_PHASES = {
    'atlas-demo0105-a01': campaign.LEFT_FRONT_REGRASP_PHASE,
    'atlas-demo0106-a01': campaign.LEFT_FRONT_REGRASP_PHASE,
    'atlas-demo0107-a01': campaign.FIXED_BASE_BLUE_HEM_PROBE_PHASE,
    'atlas-demo0108-a01': campaign.BLUE_HEM_VIEW_CLEARANCE_PHASE,
}
HEM_SLOT_HASHES = {
    'atlas-demo0103-a01': 'dbcddb9c01dac9f747b9b9a513e773c8b73602493a0c68162c4c61fef2b709ba',
    'atlas-demo0104-a01': '5a9effd74f59281282a1c0d410dcd64e9ca36281ae2a22373b24cbb42b6e1525',
}
REAR_RETRY_FRAME_SHA256 = 'fa9b18e8b7c63b9163774f7f873af87c0bdede6502ef26b6dc83cc4dc327abbe'
REAR_RETRY_GROUND_MARKS = {
    'robot_0': (197, 184), 'robot_1': (88, 193), 'wearer': (128, 184), 'chair_rear': (128, 223),
}


def _descriptor(out, donor_run, step, target_run):
    if type(step) is not int or step <= 0 or not all(isinstance(run, str) for run in (donor_run, target_run)):
        raise ValueError('Invalid periodic source identity')
    donor, target = RUN.fullmatch(donor_run), RUN.fullmatch(target_run)
    if not donor or not target:
        raise ValueError('Invalid periodic source run identity')
    number, attempt = map(int, donor.groups())
    later, later_attempt = map(int, target.groups())
    if (number <= 0 or attempt <= 0 or later_attempt <= 0 or later <= number or (later-number) % 2
            or donor_run != f'atlas-demo{number:04d}-a{attempt:02d}'
            or target_run != f'atlas-demo{later:04d}-a{later_attempt:02d}'):
        raise ValueError('A periodic source requires a later run on the same lane')
    path = out / DIRECTORY / f'{donor_run}-step-{step:06d}-for-{target[0].removeprefix("atlas-demo")}.json'
    if out != practice.OUT or path.resolve() != path:
        raise ValueError('Periodic source descriptor requires its canonical location')
    return path, 'left' if number % 2 else 'right'


def verify_r1_periodic_motion(capture, episode, report, history, step, *, gripper_forward=False, slow_yaw=False,
                              holding_yaw=False, holding_backaway=False, holding_compound=False, final_telescope_stop=False):
    """Recompute the native R1 commands and settled measures through a selected review."""
    from participant.ops import atlas_r1_left_arm_view as view, atlas_r1_hem_regrasp as hem
    from participant.ops import atlas_r1_gripper_axis_backaway as backaway
    from participant.ops import atlas_r1_front_orbit as held
    from participant.ops import atlas_r1_forward_then_clockwise_yaw as compound

    geometry=report['r0_rear_geometry']
    scales=practice.read(capture/'run_metadata.json')['public_interface']['action_scales']
    shapes=dict(base_pose_world=(2,7),grasp_pose_base=(2,7),joint_position=(2,13),
                fingertip_position_base=(2,2,3),gripper_close_command=(2,1))
    holding = holding_yaw or holding_backaway or holding_compound
    if holding:
        shapes['fingertip_origin_distance']=(2,)
    if holding_backaway or holding_compound:
        shapes['controller_target']=(2,9)
    grips=(True,holding)
    obs=episode['obs']
    next_obs=episode['next_obs']
    origin={field:obs[field][0].reshape(shape) for field,shape in shapes.items()}
    if gripper_forward:
        tracking=view.gripper_forward_start(origin)
        phase=view.GRIPPER_FORWARD
    elif holding_backaway:
        tracking=backaway.start(geometry,origin)
        phase=backaway.PHASE
    elif holding_compound:
        tracking=compound.start(geometry,origin)
        phase=compound.PHASE
    else:
        tracking=view.clockwise_yaw_start(origin,hold_current_arm=slow_yaw or holding_yaw)
        phase=HOLDING_YAW_PHASE if holding_yaw else view.CLOCKWISE_YAW
    pulses=[pulse for pulse in history if 0<=pulse.get('start_step',-1)<step]
    if [pulse['start_step'] for pulse in pulses]!=list(range(0,step,4)):
        raise ValueError('The selected R1 review requires its full settled pulse history')
    for pulse in pulses:
        start=pulse['start_step']
        end,settled=start+2,start+4
        before={field:obs[field][start].reshape(shape) for field,shape in shapes.items()}
        moved={field:next_obs[field][end-1].reshape(shape) for field,shape in shapes.items()}
        after={field:next_obs[field][settled-1].reshape(shape) for field,shape in shapes.items()}
        telescope_only_stop = False
        if gripper_forward:
            command,plan=view._forward_line_candidate(geometry,before,tracking,2,scales['BASE_LINEAR_RATE'],gripper_forward=True)
            motion=view.measure_forward_line(geometry,before,moved,after,plan,tracking,gripper_forward=True)
        elif holding_backaway:
            command,plan=backaway.candidate(geometry,before,tracking,2,scales['BASE_LINEAR_RATE'])
            if final_telescope_stop and settled==step:
                # Diagnose the original stop with only the cumulative telescope reference reset.
                # The archived action and motion judgment remain unchanged.
                joints=list(tracking['held_r1_joints'])
                joints[1]=view._r1_joint_values(before)[1]
                pulse_tracking=dict(tracking,held_r1_joints=joints)
                pulse_motion=backaway.measure(geometry,before,moved,after,plan,pulse_tracking)
            motion=backaway.measure(geometry,before,moved,after,plan,tracking)
            if final_telescope_stop and settled==step:
                telescope_only_stop = (motion.get('verified_direction') is False and pulse_motion.get('verified_direction') is True
                                       and motion['r1_held_joint_drift'][1]>=held.FIXED_JOINT_LIMITS[1])
        elif holding_compound:
            command,plan=compound.candidate(geometry,before,tracking,2,scales)
            motion=compound.measure(geometry,before,moved,after,plan,tracking)
        else:
            command,plan=view._clockwise_yaw_candidate(geometry,before,2,scales['BASE_ANGULAR_RATE'],
                                                       held_arm=tracking.get('held_r1_joints'),holding_both=holding_yaw)
            motion=view.measure_clockwise_yaw(geometry,before,moved,after,plan,tracking,continuous=True)
        drift=1000*max(float(np.linalg.norm(hem._world_pad(value,0)-hem._world_pad(before,0)))
                       for value in ((moved,after) if holding else (after,)))
        if holding:
            motion['fingertip_spans_mm']=(1000*after['fingertip_origin_distance'].astype(float)).round(3).tolist()
            motion['verified_direction']=bool(motion['verified_direction'] and drift<5.)
            provenance=(pulse.get('operator_authorized') is True and pulse.get('model') is None
                        and pulse.get('effort') is None)
        else:
            plan['motion_phase']=phase
            provenance=pulse.get('model')==SOL_MODEL and pulse.get('effort')=='ultra'
        motion['r0_pad_world_drift_mm']=round(drift,3)
        if (pulse.get('phase')!=phase or not provenance
                or (pulse.get('action_end_step'),pulse.get('settled_step'))!=(end,settled)
                or pulse.get('decision')!=dict(worker=1,steps=2,**plan)
                or not np.array_equal(np.asarray(pulse.get('applied_action'),dtype=np.float32),command)
                or not matches_native_settle(episode,pulse,start,end,settled,expected_grips=grips)
                or pulse.get('measured_motion')!=motion or not (motion['verified_direction'] or telescope_only_stop) or drift>=5.):
            raise ValueError('The selected R1 review differs from its native movement')


def verify_r1_holding_attachments(slot_path, origin_slot, counts):
    """Match both attachment memberships against the original closed-grip source."""
    with (np.load(slot_path,allow_pickle=False) as slot,
          np.load(origin_slot,allow_pickle=False) as origin):
        observed = []
        for robot in ('r0','r1'):
            indices = slot[f'{robot}_grab_idx']
            offsets = slot[f'{robot}_grab_off']
            group = slot[f'{robot}_grab_ci'].item()
            if (slot[f'{robot}_ctl'][-1]!=1. or group!=0 or group!=origin[f'{robot}_grab_ci'].item()
                    or indices.ndim!=1 or not indices.size or indices.dtype.kind not in 'iu'
                    or np.unique(indices).size!=indices.size or not np.array_equal(indices,origin[f'{robot}_grab_idx'])
                    or offsets.shape!=(indices.size,3) or not np.isfinite(offsets).all()):
                raise ValueError('The selected R1 holding review lacks the original native cloth attachments')
            observed.append(indices.size)
        if observed!=counts:
            raise ValueError('The selected R1 holding review differs from its native attachment counts')


def verify_r1_extension_motion(episode, history, step):
    """Replay the signed public telescope and fixed-pose measurements through the selected slot."""
    from participant.ops import atlas_neck_dressing as neck
    from participant.ops import atlas_r1_hem_regrasp as hem

    phase = campaign.R1_CONTINUOUS_ARM_EXTENSION_PHASE
    command = np.zeros((2,9),dtype=np.float32)
    command[1,4] = neck.R1_EXTENSION_SPEED
    fields = ('base_pose_world','grasp_pose_base','joint_position','fingertip_position_base','gripper_close_command')
    origin = {key:episode['obs'][key][0] for key in fields}
    origin_base = origin['base_pose_world'].astype(float).reshape(2,7)[1]
    forward_axis = neck._rotated_public_vector(origin_base[3:],np.array([1.,0.,0.]))
    fixed = [0,2,3,4]
    fixed_origin = hem._r1_joint_values(origin)[fixed]
    pulses = [pulse for pulse in history if 0<=pulse.get('start_step',-1)<step]
    if [pulse['start_step'] for pulse in pulses]!=list(range(0,step,4)):
        raise ValueError('The selected R1 extension requires its full native settled pulse history')
    for pulse in pulses:
        start = pulse['start_step']
        end,settled = start+2,start+4
        before = {key:episode['obs'][key][start] for key in fields}
        after = {key:episode['next_obs'][key][settled-1] for key in fields}
        joints = hem._r1_joint_values(after)
        travel = 1000*(joints[1]-hem._r1_joint_values(before)[1])
        pad = 1000*(hem._world_pad(after,1)-hem._world_pad(before,1))
        forward = float(pad@forward_axis)
        cross = float(np.linalg.norm(pad-forward*forward_axis))
        first,last = (np.asarray(obs['base_pose_world'],dtype=float).reshape(2,7) for obs in (before,after))
        chassis = 1000*np.linalg.norm(last[:,:3]-first[:,:3],axis=1)
        rotations = [pose[:,3:]/np.linalg.norm(pose[:,3:],axis=1,keepdims=True) for pose in (first,last)]
        angle = np.degrees(2*np.arccos(np.clip(np.abs(np.sum(rotations[0]*rotations[1],axis=1)),0.,1.)))
        anchor = 1000*float(np.linalg.norm(hem._world_pad(after,0)-hem._world_pad(before,0)))
        joint_drift = np.abs(joints[fixed]-fixed_origin)
        drift = 1000*float(np.linalg.norm(last[1,:3]-origin_base[:3]))
        direction = bool(min(travel,forward)>.20 and cross<max(2.5,.5*forward)
                         and np.max(chassis)<5. and np.max(angle)<.35 and anchor<5.
                         and np.all(joint_drift<np.array([.007,.05,.05,.05])))
        expected = dict(telescope_delta_mm=round(travel,3),pad_forward_mm=round(forward,3),pad_cross_mm=round(cross,3),
                        r0_pad_drift_mm=round(anchor,3),chassis_drift_mm=chassis.round(3).tolist(),
                        chassis_rotation_deg=angle.round(4).tolist(),r1_fixed_joint_drift=joint_drift.round(6).tolist(),
                        r1_base_offset_mm=round(drift,3),verified_direction=direction)
        decision = dict(purpose=phase,worker=1,axis='arm_extension',sign=1,steps=2,expected_grips=[True,False])
        if (pulse.get('phase')!=phase or pulse.get('operator_authorized') is not True
                or (pulse.get('action_end_step'),pulse.get('settled_step'))!=(end,settled)
                or pulse.get('decision')!=decision
                or not np.array_equal(np.asarray(pulse.get('applied_action'),dtype=np.float32),command)
                or not matches_native_settle(episode,pulse,start,end,settled,expected_grips=(True,False))
                or not direction or pulse.get('measured_motion')!=expected):
            raise ValueError('The selected R1 extension slot differs from the native position and open-grip motion')


def _evidence(out, donor_run, step, target_run, lane):
    folder = out / 'atlas-continuations' / donor_run
    capture = folder / 'rollout'
    report_path, actions_path = folder / 'report.json', folder / 'actions.json'
    validation = capture / 'validation.json'
    policy, audit = capture / 'policy.hdf5', capture / 'audit.hdf5'
    if any(path.resolve() != path or not path.is_file() for path in (report_path, actions_path, validation, policy, audit)):
        raise ValueError('Periodic source lacks canonical closed capture evidence')
    report = practice.read(report_path)
    total = report.get('acknowledged_steps')
    cadence = report.get('review_every_transitions')
    limit = report.get('max_transitions')
    one_anchor_target = ONE_ANCHOR_HANDOFFS.get(target_run)
    one_anchor = one_anchor_target is not None and one_anchor_target[:2] == (donor_run, step)
    profile = one_anchor_target[3] if one_anchor else None
    shoulder_view = profile == 'r0_left_shoulder_view'
    rear_guide = profile == 'r0_rear_guide'
    rear_orbit = target_run == REAR_ORBIT_TARGET
    descent_orbit = target_run == campaign.R0_REAR_ORBIT_RIGHT_RUN
    retraction = campaign.R0_CONTINUOUS_RETRACT_SOURCES.get(target_run)
    straight_rear = campaign.R0_STRAIGHT_REAR_SOURCES.get(target_run)
    forward_slacken = (campaign.R0_FORWARD_SLACKEN_RIGHT_SOURCE
                       if target_run==campaign.R0_FORWARD_SLACKEN_RIGHT_RUN else None)
    lower_after_orbit = campaign.R0_LOWER_AFTER_ORBIT_SOURCES.get(target_run)
    straight_after_lower = STRAIGHT_AFTER_LOWER_SOURCES.get(target_run)
    yaw_after_straight = BASE_YAW_REAR_SOURCES.get(target_run)
    faster_straight_rear = campaign.R0_FASTER_STRAIGHT_REAR_SOURCES.get(target_run)
    tracked_rear = TRACKED_REAR_SOURCES.get(target_run)
    gripper_forward = campaign.R1_GRIPPER_FORWARD_SOURCES.get(target_run)
    clockwise_after_gripper = campaign.R1_CLOCKWISE_AFTER_GRIPPER_FORWARD_SOURCES.get(target_run)
    vertical_yellow_grasp = campaign.R1_VERTICAL_YELLOW_GRASP_SOURCES.get(target_run)
    grasp_after_slow_yaw = campaign.R1_STRAIGHT_CLOTH_GRASP_AFTER_SLOW_YAW_SOURCES.get(target_run)
    grasp_from_earlier_extension = campaign.R1_STRAIGHT_CLOTH_GRASP_FROM_EARLIER_EXTENSION_SOURCES.get(target_run)
    straight_cloth_grasp = (campaign.R1_STRAIGHT_CLOTH_GRASP_SOURCES.get(target_run)
                            or grasp_after_slow_yaw or grasp_from_earlier_extension)
    slow_yaw_after_extension = campaign.R1_SLOW_CLOCKWISE_YAW_SOURCES.get(target_run)
    extension_donor = slow_yaw_after_extension or grasp_from_earlier_extension
    holding_yaw_donor = HOLDING_YAW_HANDOFFS.get(target_run)
    holding_backaway_donor = HOLDING_BACKAWAY_HANDOFFS.get(target_run)
    holding_compound_donor = HOLDING_COMPOUND_HANDOFFS.get(target_run)
    telescope_stop = bool(holding_backaway_donor and donor_run=='atlas-demo0173-a02')
    holding_donor = holding_yaw_donor or holding_backaway_donor or holding_compound_donor
    holding_phase = (HOLDING_BACKAWAY_PHASE if holding_backaway_donor
                     else HOLDING_COMPOUND_PHASE if holding_compound_donor else HOLDING_YAW_PHASE)
    holding_flag = f'source_{holding_phase}'
    archived_selection = grasp_from_earlier_extension or holding_donor
    r1_yaw_donor = gripper_forward or vertical_yellow_grasp or (straight_cloth_grasp if not extension_donor else None)
    r1_periodic = r1_yaw_donor or clockwise_after_gripper or extension_donor or holding_donor
    r1_parent_phase = (campaign.R1_CONTINUOUS_ARM_EXTENSION_PHASE if extension_donor
                       else campaign.R1_VERTICAL_YELLOW_GRASP_PHASE if holding_donor
                       else campaign.R1_BLUE_EDGE_VIEW_PHASE)
    clockwise_after_straight = target_run in campaign.R0_CLOCKWISE_AFTER_STRAIGHT_SOURCES
    faster_straight_donor = tracked_rear and donor_run in campaign.R0_FASTER_STRAIGHT_REAR_SOURCES
    donor_speed_scale = TRACKED_REAR_DONORS.get(donor_run,{}).get('straight_rear_speed_scale',1.)
    descent_boundary = descent_orbit or straight_after_lower
    orbit_boundary = retraction or straight_rear or lower_after_orbit
    straight_boundary = forward_slacken or tracked_rear
    fixed_base = FIXED_BASE_HANDOFFS.get(target_run)
    hem_phase = HEM_HANDOFF_PHASES.get(target_run)
    motion_profile = (rear_orbit or fixed_base is not None or hem_phase is not None
                      or descent_boundary or orbit_boundary or straight_boundary or r1_periodic)
    offset = report.get('display_step_offset', 0) if motion_profile else 0
    origin = report.get('lower_review_origin',0) if descent_boundary else 0
    if motion_profile and (not one_anchor or offset != (44 if rear_orbit else 0) or cadence != 40
                            or report.get('r0_autonomous_review') is not True
                            or descent_orbit and (origin!=4 or report.get('source_continuous_r0_lower') is not True
                                                 or report.get('source_guidance_phase')!=campaign.BLUE_HEM_VIEW_CLEARANCE_PHASE)
                            or straight_after_lower and (origin!=0 or report.get('source_continuous_r0_lower') is not True
                                                          or report.get('source_guidance_phase')!=campaign.REAR_ORBIT_PHASE
                                                          or report.get('model')!=SOL_MODEL or report.get('effort')!='ultra'
                                                          or report.get('review_model')!=SOL_MODEL or report.get('review_effort')!='ultra')
                            or orbit_boundary and (report.get('source_orbit_speed_scale')!=1.10
                                                    or report.get('source_guidance_phase')!=campaign.REAR_ORBIT_PHASE)
                            or lower_after_orbit and (report.get('source_orbit_until_feedback') is not True
                                                      or report.get('model')!=SOL_MODEL or report.get('effort')!='ultra'
                                                      or report.get('review_model')!=SOL_MODEL or report.get('review_effort')!='ultra')
                            or straight_boundary and (report.get('source_straight_rear') is not True
                                                       or report.get('source_guidance_phase')!='r0_straight_rear'
                                                       or report.get('model')!=SOL_MODEL or report.get('effort')!='ultra'
                                                       or report.get('review_model')!=SOL_MODEL or report.get('review_effort')!='ultra')
                            or tracked_rear and report.get('source_straight_rear_track_line') is not True
                            or r1_yaw_donor and (report.get('source_r1_clockwise_yaw_continue') is not True
                                                    or report.get('source_r1_clockwise_yaw') is not True)
                            or grasp_after_slow_yaw and report.get('source_r1_slow_clockwise_yaw') is not True
                            or clockwise_after_gripper and report.get('source_r1_gripper_forward') is not True
                            or extension_donor and report.get('source_r1_continuous_arm_extension') is not True
                            or holding_donor and report.get(holding_flag) is not True
                            or r1_periodic and (report.get('source_guidance_phase')!=r1_parent_phase
                                                or report.get('model')!=SOL_MODEL or report.get('effort')!='ultra'
                                                or report.get('review_model')!=SOL_MODEL or report.get('review_effort')!='ultra')
                            or faster_straight_donor and report.get('source_straight_rear_speed_scale')!=donor_speed_scale
                            or fixed_base and report.get('source_guidance_phase') != 'r0_clockwise_rear_orbit'
                            or hem_phase and report.get('source_guidance_phase') != campaign.BLUE_HEM_REGRASP_PHASE):
        raise ValueError('The one-anchor motion requires its original reviewed run and displayed boundary')
    donor_profile = ('r0_approach_and_lower' if motion_profile else 'r0_left_shoulder_view' if rear_guide
                     else 'r0_continue_with_retreat' if shoulder_view else None)
    if (report.get('schema') != 'phyrc-atlas-paired-branch-v1' or report.get('run_id') != donor_run
            or report.get('branch_lane') != lane or report.get('source_group') != sources.ORIGIN
            or report.get('activity') != 'closed' or not report.get('finished_utc') or report.get('status') == 'running'
            or report.get('physical_started') is not True or report.get('capture_qc') is not True
            or type(total) is not int or not 0 < step <= total or report.get('save_review_slots') is not True
            or type(cadence) is not int or cadence <= 0 or (step+offset-origin) % cadence
            or limit is not None and (type(limit) is not int or step >= limit)):
        raise ValueError('Periodic source was not saved on a scheduled boundary of a closed lane')
    closure = (report.get('status'),report.get('closure_reason'))
    controlled_stop = closure==('stopped_by_window',None) and report.get('reason')=='campaign_drain_requested'
    closed_as_expected = (closure==('operator_feedback','continuous_r0_lower_operator_feedback') if descent_orbit
                          else controlled_stop or faster_straight_donor and closure==('operator_feedback','straight_rear_operator_feedback')
                          or r1_yaw_donor and closure==('operator_feedback','r1_blue_edge_operator_feedback')
                          or clockwise_after_gripper and closure==('operator_feedback','r1_gripper_forward_operator_feedback')
                          or extension_donor and closure==('operator_feedback','r1_continuous_arm_extension_operator_feedback')
                          or (holding_yaw_donor or holding_backaway_donor)
                             and closure==('uncertain',f'{holding_phase}_native_motion_stop')
                          or holding_compound_donor and closure==('operator_feedback',f'{holding_phase}_operator_feedback'))
    if one_anchor and (not closed_as_expected or report.get('error') is not None
                       or report.get('r0_crown_continue') is not True or report.get('neck_dressing') is not True
                       or donor_profile and report.get(donor_profile) is not True
                       or report.get('parent_source') != one_anchor_target[2].as_posix()):
        raise ValueError('A one-anchor source requires the approved R0 branch and its clean closed capture')
    slots = [record for record in report.get('review_slots', []) if record.get('step') == step]
    if len(slots) != 1:
        raise ValueError('Closed lane lacks one exact registered periodic slot')
    record = slots[0]
    if rear_orbit and record.get('slot_sha256') != REAR_ORBIT_SLOT_SHA256:
        raise ValueError('Rear orbit requires the approved immutable periodic slot')
    if descent_orbit and record.get('slot_sha256')!=campaign.R0_REAR_ORBIT_RIGHT_SOURCE['slot_sha256']:
        raise ValueError('Rear orbit requires the verified first 40-transition descent slot')
    if straight_after_lower and record.get('slot_sha256')!=straight_after_lower['slot_sha256']:
        raise ValueError('Straight rear movement requires the exact native 40-transition descent slot')
    if r1_periodic and record.get('slot_sha256')!=r1_periodic['slot_sha256']:
        raise ValueError('R1 continuation requires the exact selected review slot')
    if telescope_stop and (total!=step or (report.get('terminal_slot') or {}).get('sha256')!=record['slot_sha256']):
        raise ValueError('The left R1 source must match both saved copies of the exact settled boundary')
    changed_motion = orbit_boundary or straight_boundary
    if changed_motion and record.get('slot_sha256')!=changed_motion['slot_sha256']:
        raise ValueError('The changed R0 motion requires the selected native reviewed slot')
    if faster_straight_donor and closure[0]=='operator_feedback':
        feedback=report.get('operator_plan_feedback') or {}
        if (feedback.get('step')!=step or feedback.get('frame_sha256')!=record['frame_sha256']
                or feedback.get('observation')!=report.get('closure_evidence')
                or not re.fullmatch('[0-9a-f]{64}',feedback.get('id',''))):
            raise ValueError('The continuation requires feedback attached to the exact selected source frame')
    if archived_selection:
        from datetime import datetime
        from participant.ops import atlas_visual_feedback as feedback

        selected = out/feedback.BASE/archived_selection['operator_note_id']
        selection = feedback.validate_record(selected)
        created = datetime.fromisoformat(selection['created_at'])
        finished = datetime.fromisoformat(report['finished_utc'])
        selected_during_donor = (holding_compound_donor and not holding_compound_donor.get('r1_gripper_view_right')
                                 and datetime.fromisoformat(report['opened_utc'])<=created<=finished)
        if (selection.get('run_id')!=donor_run or selection.get('step')!=step or selection.get('phase')!='suffix'
                or selection.get('frame_sha256')!=record['frame_sha256']
                or not selected_during_donor and created<=finished):
            raise ValueError('The archived R1 review requires a new exact reviewed-frame operator selection')
    elif r1_periodic and closure[0]=='operator_feedback':
        feedback=report.get('operator_plan_feedback') or {}
        if (feedback.get('step')!=step or feedback.get('frame_sha256')!=record['frame_sha256']
                or feedback.get('observation')!=report.get('closure_evidence')
                or not re.fullmatch('[0-9a-f]{64}',feedback.get('id',''))):
            raise ValueError('R1 continuation requires selection on the exact reviewed frame')
        if grasp_after_slow_yaw and (feedback.get('id')!=grasp_after_slow_yaw['operator_note_id']
                or (total==step and (report.get('terminal_slot') or {}).get('sha256')!=record['slot_sha256'])):
            raise ValueError('The cloth grasp requires the exact approved slow clockwise review and terminal identity')
    if fixed_base and record.get('slot_sha256') != fixed_base[0]:
        raise ValueError('Fixed-base motion requires the approved immutable periodic slot')
    if hem_phase and record.get('slot_sha256') != HEM_SLOT_HASHES[donor_run]:
        raise ValueError('Blue hem regrasp requires the approved immutable 200-transition slot')
    atlas_branch.review_slot_members(out, donor_run, sources.ORIGIN, record)
    actions_hash = sha256(actions_path)
    qc = practice.read(validation)
    capture_hashes = qc.get('sha256', {})
    if (report.get('actions_sha256') != actions_hash or qc.get('quality_passed') is not True
            or qc.get('total_transitions') != total or qc.get('validated_transitions') != total
            or any(capture_hashes.get(path.name) != sha256(path) for path in (policy, audit))):
        raise ValueError('Periodic source differs from the validated native capture or action history')
    history = practice.read(actions_path)
    actions = [item for item in history if item.get('settled_step') == step
               and 'applied_action' in item and not item.get('held_without_motion')]
    if len(actions) != 1 or actions[0].get('review_slot') != record:
        raise ValueError('Periodic slot differs from its exact settled action')
    action = actions[0]
    start, end = action.get('start_step'), action.get('action_end_step')
    review = action.get('independent_review') or {}
    review_action_bounds = (review.get('start_step'),review.get('action_end_step'))
    interrupted_review = telescope_stop and not review and action.get('review_status')=='in_progress_at_stop'
    # The two original hem runs saved review span and clock before adding redundant action bounds.
    original_hem_review = (hem_phase and review_action_bounds==(None,None)
                           and review.get('review_span')==[step-cadence,step]
                           and review.get('simulation_time_s')==record['simulation_time_s'])
    holding_review = holding_donor and review_action_bounds==(None,None)
    if (type(start) is not int or type(end) is not int or not 0 <= start < end < step
            or action.get('neutral_steps') != step-end or not interrupted_review and step != review.get('settled_step')
            or not (original_hem_review or holding_review) and (start,end) != review_action_bounds
            or not r1_periodic and review.get('source_anchor_lost') is not False
            or not interrupted_review and not review.get('evidence')):
        raise ValueError('Periodic slot lacks independent evidence at its exact settled action')
    if holding_donor:
        if not interrupted_review and (action.get('review_status')!='completed' or review.get('review_kind')!=holding_phase
                or review.get('support')!='both' or review.get('hazard')!='none'
                or review.get('verified_grip_loss') is not False or review.get('verified_obstruction') is not False
                or review.get('review_span')!=[step-cadence,step]
                or review.get('model')!=SOL_MODEL or review.get('effort')!='ultra'
                or not {'overview','robot_0_wrist','robot_1_wrist'}<=set(review.get('views',()))
                or not set(review.get('views',()))<=set(atlas_branch.CAMERAS)):
            raise ValueError('The selected R1 review requires independently verified retained cloth on both grips')
    elif extension_donor:
        from participant.ops import atlas_r1_left_arm_view as view

        if (action.get('review_status')!='completed' or report.get('last_review')!=review
                or review.get('review_kind')!=r1_parent_phase or review.get('support')!='retained'
                or review.get('contact')!='none' or review.get('source_anchor_lost') is not False
                or review.get('verified_obstruction') is not False or review.get('review_span')!=[step-cadence,step]
                or review.get('model')!=SOL_MODEL or review.get('effort')!='ultra'
                or set(review.get('views',()))!=view.REQUIRED_VIEWS):
            raise ValueError('The handoff requires the exact completed unobstructed R1 extension review')
    elif r1_periodic:
        from participant.ops import atlas_r1_left_arm_view as view

        if (review.get('review_kind')!=campaign.R1_BLUE_EDGE_VIEW_PHASE or review.get('support')!='anchor_only'
                or review.get('anchor_retained') is not True or review.get('route')!='clear'
                or review.get('model')!=SOL_MODEL or review.get('effort')!='ultra'
                or review.get('review_span')!=[step-cadence,step] or set(review.get('views',[]))!=view.REQUIRED_VIEWS):
            raise ValueError('The selected R1 slot lacks its independent retained-anchor and clear-route evidence')
    elif one_anchor:
        applied = np.asarray(action.get('applied_action'), dtype=np.float32)
        phase = 'r0_guide_r1_left_view' if rear_guide else 'r0_crown_continue'
        expected_boundary = (step-3, step-2)
        if changed_motion:
            phase='r0_straight_rear' if straight_boundary else campaign.REAR_ORBIT_PHASE
            expected_boundary=(step-4,step-2)
            decision=action.get('decision') or {}
            motion=action.get('measured_motion') or {}
            saved_command=(applied.shape==(2,9)
                           and np.isclose(np.linalg.norm(applied[0,:2]),.055*donor_speed_scale,rtol=0,atol=1e-6)
                           and not np.any(applied[0,2:]) and not np.any(applied[1])
                           and decision.get('worker')==0 and decision.get('steps')==2 and decision.get('purpose')=='move'
                           and (straight_boundary or motion.get('alternate_tangent') is True)
                           and motion.get('verified_direction') is True
                           and review.get('model')==SOL_MODEL and review.get('effort')=='ultra'
                           and review.get('review_span')==[step-cadence,step])
        elif descent_boundary:
            phase = 'r0_arm_lower'
            expected_boundary = (step-4,step-2)
            decision = action.get('decision') or {}
            command = np.zeros((2,9),dtype=np.float32)
            command[0,3] = -.02
            saved_command = (np.array_equal(applied,command) and decision.get('worker')==0
                             and decision.get('steps')==2 and decision.get('purpose')=='continuous_r0_lower'
                             and review.get('model')==SOL_MODEL and review.get('effort')=='ultra'
                             and review.get('review_span')==[origin,step])
        elif rear_orbit:
            phase = 'r0_retract_toward_rear'
            expected_boundary = (step-4, step-2)
            decision = action.get('decision') or {}
            command = np.zeros((2, 9), dtype=np.float32)
            command[0, named_actions.CHANNELS.index('arm_extension')] = -.025
            saved_command = (np.array_equal(applied, command) and decision.get('worker') == 0
                             and decision.get('steps') == 2 and decision.get('purpose') == 'move'
                             and decision.get('command_basis') == 'bounded_public_geometry'
                             and review.get('review_span') == [36, 76])
        elif fixed_base or hem_phase:
            phase = 'r0_clockwise_rear_orbit'
            expected_boundary = (step-4, step-2)
            decision = action.get('decision') or {}
            saved_command = (applied.shape == (2,9) and 0 < np.linalg.norm(applied[0,:2]) <= .0750001
                             and not np.any(applied[0,2:]) and not np.any(applied[1])
                             and decision.get('worker') == 0 and decision.get('steps') == 2
                             and decision.get('purpose') == 'move'
                             and review.get('review_span') == [step-40,step]
                             and review.get('fabric_slack') == 'slack'
                             and review.get('fabric_motion') == 'unchanged')
            if hem_phase:
                saved_command = (saved_command and decision.get('expected_grips')==[True,False]
                                 and review.get('support')=='anchor_only' and review.get('verified_grip') is False
                                 and review.get('capture_missed') is False and review.get('contact')=='visible'
                                 and review.get('same_fold') is True and review.get('target')=='blue_next_to_yellow_hem')
            else:
                saved_command = (saved_command and decision.get('evidence')
                                 and decision.get('command_basis')=='bounded_public_geometry')
        elif shoulder_view or rear_guide:
            r0_arm = (applied.shape == (2, 9) and np.count_nonzero(applied[0]) == 1
                      and 0 < np.max(np.abs(applied[0, 3:8])) <= .1200001)
            if rear_guide:
                decision = action.get('decision') or {}
                saved_command = (r0_arm and 0 < np.linalg.norm(applied[1, :2]) <= .1200001 and not np.any(applied[1, 2:])
                                 and decision.get('worker') == 0 and decision.get('steps') == 1
                                 and decision.get('purpose') == 'move' and decision.get('route') == 'clear'
                                 and decision.get('support') == 'anchor_only'
                                 and np.array_equal(np.asarray(named_actions.pack(decision.get('action')), dtype=np.float32), applied))
            else:
                saved_command = r0_arm and not np.any(applied[1])
        else:
            command = np.zeros((2, 9), dtype=np.float32)
            command[0, 3] = .08  # R0 lift with both gripper intents unchanged
            saved_command = np.array_equal(applied, command)
        views = set(review.get('views', []))
        allowed_contacts = ('stable','uncertain') if fixed_base or descent_boundary or changed_motion else ('stable',)
        allowed_routes = ('clear','unclear') if fixed_base or hem_phase or descent_boundary or changed_motion else ('clear',)
        if ((start, end) != expected_boundary or action.get('phase') != phase or not saved_command
                or review.get('review_kind') != 'neck_dressing' or review.get('anchor_retained') is not True
                or review.get('verified_support') is not False or review.get('contact_issue') not in allowed_contacts
                or review.get('route') not in allowed_routes or not {'robot_0_wrist', 'robot_1_wrist'} <= views
                or not views & {'overview', 'robot_0_head', 'robot_1_head'} or not views <= set(atlas_branch.CAMERAS)):
            raise ValueError('Periodic review lacks the approved R0 motion or retained one-anchor evidence')
    clock = record['simulation_time_s']
    grips = (True, not one_anchor or bool(holding_donor))
    with h5py.File(policy, 'r') as capture_file:
        episode = capture_file['data/demo_0']
        obs = episode['next_obs']
        if (len(episode['actions']) != total or float(obs['simulation_time_s'][step-1, 0]) != clock
                or not matches_native_settle(episode, action, start, end, step, expected_grips=grips)
                or one_anchor and not np.array_equal(episode['obs/gripper_close_command'][start].ravel(), grips)
                or not one_anchor and not supported_boundary(review, obs['gripper_close_command'][step-1])):
            raise ValueError('Periodic slot lacks matching native motion, clock and retained supports')
        pose = practice.recorded_pose({key: obs[key][step-1] for key in practice.POSE_FIELDS})
        if shoulder_view:
            native_r0 = episode['actions'][start].reshape(2, 9)[0]
            axis = int(np.flatnonzero(native_r0)[0])
            r0_motion = dict(axis=named_actions.CHANNELS[axis], amount=float(native_r0[axis]))
        if extension_donor:
            verify_r1_extension_motion(episode,history,step)
        elif r1_periodic:
            verify_r1_periodic_motion(capture,episode,report,history,step,gripper_forward=bool(clockwise_after_gripper),
                                      slow_yaw=bool(grasp_after_slow_yaw),holding_yaw=bool(holding_yaw_donor),
                                      holding_backaway=bool(holding_backaway_donor),holding_compound=bool(holding_compound_donor),
                                      final_telescope_stop=telescope_stop)
        elif motion_profile and not (descent_boundary or orbit_boundary):
            from participant.ops import atlas_neck_dressing as neck

            keys = ('base_pose_world','grasp_pose_base')
            before = {key:episode['obs/'+key][start].reshape(2,7) for key in keys}
            after = {key:obs[key][step-1].reshape(2,7) for key in keys}
            if tracked_rear:
                geometry=report['r0_rear_geometry']
                origin_obs={key:episode['obs/'+key][0].reshape(2,7) for key in keys}
                moved={key:obs[key][end-1].reshape(2,7) for key in keys}
                plan=action.get('straight_rear_line_plan') or {}
                result=action.get('straight_rear_line_result') or {}
                earlier=next((item for item in reversed(history) if item.get('settled_step')==start),{})
                preceding=earlier.get('straight_rear_line_result') or {}
                expected_command,expected_plan=neck._straight_rear_tracking_action(
                    geometry,origin_obs,before,preceding['bias_rad'],speed_scale=donor_speed_scale)
                measured=neck._measured_straight_rear(geometry,before,after)
                expected_result=neck._straight_rear_tracking_result(
                    geometry,origin_obs,moved,after,expected_plan,measured,preceding['peak_absolute_base_cross_mm'])
                if (not np.array_equal(applied,expected_command) or plan!=expected_plan
                        or result!=expected_result or result.get('within_line') is not True):
                    raise ValueError('The checkpoint differs from its original tracked rear-line action and measured position')
                if yaw_after_straight:
                    pad_offset=neck._r0_world_pad(after)[:2]-after['base_pose_world'][0,:2]
                    rear,_=neck._rear_directions(geometry,after)
                    rear_derivative=float(np.array([-pad_offset[1],pad_offset[0]])@rear)
                    if rear_derivative*yaw_after_straight['source_base_yaw_first_sign']<=.15:
                        raise ValueError('The selected checkpoint does not support the approved first base yaw direction')
            elif forward_slacken:
                geometry=report['r0_rear_geometry']
                expected_command=neck._straight_rear_action(geometry,before)
                if not np.array_equal(applied,expected_command):
                    raise ValueError('The checkpoint differs from its original straight rear command')
                measured=neck._measured_straight_rear(geometry,before,after)
            elif rear_orbit:
                measured = neck._measured_rear_motion(report,before,after)
                rear, _ = neck._rear_directions(report['r0_rear_geometry'],before)
                gain = float(np.asarray(measured['r0_pad_change_world_mm'][:2]) @ rear)
                measured.update(r0_pad_rear_gain_mm=round(gain,3),verified_direction=gain>.15)
            elif fixed_base:
                alternate = (action.get('measured_motion') or {}).get('alternate_tangent')
                expected_command = neck._clockwise_rear_action(report['r0_rear_geometry'],before,alternate=alternate)
                if type(alternate) is not bool or not np.array_equal(applied,expected_command):
                    raise ValueError('Fixed-base checkpoint differs from its original bounded orbit command')
                measured = dict(neck._measured_clockwise_rear(report,before,after),alternate_tangent=alternate)
            else:
                expected_command = neck._clockwise_rear_action(report['r0_rear_geometry'],before)
                if not np.array_equal(applied,expected_command):
                    raise ValueError('Left-front checkpoint differs from its original bounded R0 orbit command')
                measured = neck._measured_clockwise_rear(report,before,after)
            motion_key = 'r0_orbit_motion' if hem_phase else 'measured_motion'
            if action.get(motion_key) != measured or not measured['verified_direction']:
                raise ValueError('The checkpoint differs from its original measured R0 motion')

    parent_relative = report.get('parent_source')
    if not isinstance(parent_relative, str):
        raise ValueError('Periodic source lacks a pinned parent')
    relative = Path(parent_relative)
    parent_path = out / relative
    if (relative.is_absolute() or '..' in relative.parts or relative.as_posix() != parent_relative
            or parent_path.resolve() != parent_path or not parent_path.is_file()):
        raise ValueError('Periodic source parent must be a canonical output-relative source')
    if relative.parent == DIRECTORY:
        parent_name = DESCRIPTOR.fullmatch(parent_path.name)
        if not parent_name or f'atlas-demo{parent_name[3]}' != donor_run:
            raise ValueError('Periodic parent was reserved for a different run')
    parent_hash = sha256(parent_path)
    if parent_hash != report.get('parent_source_sha256') or parent_hash != report.get('source_identity_sha256'):
        raise ValueError('Periodic source parent evidence has changed')
    parent = sources.read_source(parent_path)
    if (report.get('source_run') != parent['source_run'] or report.get('source_step') != parent['source_step']
            or report.get('source_slot_sha256') != parent.get('slot_sha256') or report.get('source_gate') != parent['source_gate']
            or parent.get('target_run', donor_run) != donor_run or parent.get('branch_lane', lane) != lane):
        raise ValueError('Periodic source originates from a different parent or lane')
    if one_anchor and (parent.get('r0_crown_continue') is not True or parent.get('anchor_robot') != 0
                       or parent.get('target_run') != donor_run or parent.get('branch_lane') != lane
                       or donor_profile and parent.get(donor_profile) is not True):
        raise ValueError('Periodic one-anchor source requires the original same-lane R0 source')
    if motion_profile and (parent.get('r0_autonomous_review') is not True or parent.get('display_step_offset') != offset
                      or not parent.get('source_r0_rear_geometry')
                      or not descent_boundary and parent['source_r0_rear_geometry'] != report.get(
                          'r0_rear_geometry',parent['source_r0_rear_geometry'] if extension_donor else None)
                      or descent_orbit and (parent.get('source_continuous_r0_lower') is not True
                                            or parent.get('source_reconstruct_r0_lower') is not True
                                            or parent.get('source_guidance_phase')!=campaign.BLUE_HEM_VIEW_CLEARANCE_PHASE)
                      or straight_after_lower and (parent.get('source_continuous_r0_lower') is not True
                                                    or parent.get('source_orbit_dress_over_head') is not True
                                                    or parent.get('source_guidance_phase')!=campaign.REAR_ORBIT_PHASE)
                      or orbit_boundary and (parent.get('source_orbit_dress_over_head') is not True
                                              or parent.get('source_orbit_speed_scale')!=1.10
                                              or parent.get('source_guidance_phase')!=campaign.REAR_ORBIT_PHASE)
                      or lower_after_orbit and parent.get('source_orbit_until_feedback') is not True
                      or straight_boundary and (parent.get('source_orbit_dress_over_head') is not True
                                                 or parent.get('source_straight_rear') is not True
                                                 or parent.get('source_guidance_phase')!=campaign.REAR_ORBIT_PHASE)
                      or tracked_rear and parent.get('source_straight_rear_track_line') is not True
                      or r1_yaw_donor and (parent.get('source_r1_clockwise_yaw_continue') is not True
                                              or parent.get('source_r1_clockwise_yaw') is not True)
                      or grasp_after_slow_yaw and parent.get('source_r1_slow_clockwise_yaw') is not True
                      or clockwise_after_gripper and parent.get('source_r1_gripper_forward') is not True
                      or extension_donor and parent.get('source_r1_continuous_arm_extension') is not True
                      or holding_donor and parent.get(holding_flag) is not True
                      or r1_periodic and parent.get('source_guidance_phase')!=r1_parent_phase
                      or faster_straight_donor and parent.get('source_straight_rear_speed_scale')!=donor_speed_scale
                      or fixed_base and parent.get('source_guidance_phase') != 'r0_clockwise_rear_orbit'
                      or hem_phase and parent.get('source_guidance_phase') != campaign.BLUE_HEM_REGRASP_PHASE):
        raise ValueError('The one-anchor motion requires its original geometry and displayed review cadence')
    minima = {}
    for key, default in (('wrist_levels', dict.fromkeys(forearm.SIDES, 0)),
                         ('garment_entry_levels', dict.fromkeys(forearm.SIDES, 0)), ('forearm_positions', forearm.EMPTY)):
        minima[key] = dict(parent.get(key, default))
        missing_level = 0 if hem_phase or r1_periodic else -1
        if any(review.get(key, {}).get(side, missing_level) < level for side, level in minima[key].items()):
            raise ValueError('Periodic review lost an independently verified parent relationship')
    landmarks = parent.get('covered_white_stripes', {})
    if not forearm.stripe.retained(landmarks, review):
        raise ValueError('Periodic review lost an independently verified covered stripe')
    frame = folder / 'frames' / f'{step:06d}.jpg'
    key = f'review-{step:06d}'
    slot = capture / 'checkpoints' / key / f'slot_{key}.npz'
    if holding_donor:
        origin_slot = out/parent['slot_path'].removeprefix('/output/')
        verify_r1_holding_attachments(slot,origin_slot,action.get('native_latch_counts'))
    if interrupted_review:
        review=dict(review_kind=holding_phase,settled_step=step,review_status=action['review_status'])
    data = dict(schema=sources.SCHEMA, kind='recorded_terminal', periodic_source=True, operator_selected=True,
                terminal_continuity=False, physically_verified_end=False, original_fresh_evaluation=False,
                post_action_review_pending=False, recheck_terminal_support=True, target_run=target_run, branch_lane=lane,
                source_run=donor_run, source_group=sources.ORIGIN, source_step=step, slot_observation_step=step,
                source_gate=parent['source_gate'], reference_review=review, reference_pose=pose,
                covered_white_stripes=landmarks, last_draw_side=(review.get('draw_side') or review.get('action_side')
                                                               or parent.get('last_draw_side')),
                source_frame=frame.relative_to(out).as_posix(), source_frame_sha256=record['frame_sha256'],
                slot_path='/output/' + slot.relative_to(out).as_posix(), slot_sha256=record['slot_sha256'],
                slot_receipt_sha256=record['receipt_sha256'], simulation_time_s=clock, review_slot=record,
                source_report_sha256=sha256(report_path), source_actions_sha256=actions_hash,
                source_validation_sha256=sha256(validation), source_policy_sha256=capture_hashes[policy.name],
                source_audit_sha256=capture_hashes[audit.name], parent_source=parent_relative,
                parent_source_sha256=parent_hash, **minima)
    if one_anchor:
        data.update(r0_crown_continue=True, anchor_robot=0)
        data[profile] = True
    if shoulder_view:
        data['source_r0_motion'] = r0_motion
    if motion_profile:
        tracked_profile = tracked_rear or r1_periodic
        phase = tracked_profile['phase'] if tracked_profile else (
            hem_phase or (campaign.FIXED_BASE_REAR_ARM_PHASE if fixed_base else campaign.REAR_ORBIT_PHASE))
        data.update(r0_autonomous_review=True,display_step_offset=0,source_guidance_phase=phase,
                    source_display_step=step+offset,source_r0_rear_geometry=parent['source_r0_rear_geometry'])
    if descent_orbit:
        data.update(source_orbit_dress_over_head=True,source_lower_transitions=step-origin)
    if retraction:
        data['source_continuous_r0_retract']=True
    if straight_rear or straight_after_lower:
        data.update(source_straight_rear=True,source_orbit_dress_over_head=True)
    if straight_after_lower and straight_after_lower.get('straight_rear_track_line'):
        axis_reference=campaign.R0_STRAIGHT_REAR_AXIS_REFERENCE
        reference_bytes=(out/axis_reference['path']).read_bytes()
        if hash_bytes(reference_bytes).hexdigest()!=axis_reference['sha256']:
            raise ValueError('The approved public rear-axis reference has changed')
        reference=json.loads(reference_bytes)['source_r0_rear_geometry']
        rear_axis=np.subtract(reference['rear_world_xy'],reference['center_world_xy'])
        geometry=data['source_r0_rear_geometry']
        center=geometry['center_world_xy']
        lane_radius=np.linalg.norm(np.subtract(geometry['rear_world_xy'],center))
        axis_length=np.linalg.norm(rear_axis)
        if not np.isfinite([axis_length,lane_radius]).all() or min(axis_length,lane_radius)<=0.:
            raise ValueError('The approved public rear-axis geometry is degenerate')
        corrected_rear=np.add(center,rear_axis*(lane_radius/axis_length)).tolist()
        data.update(source_straight_rear_track_line=True,source_straight_rear_axis_reference=axis_reference,
                    source_r0_rear_geometry=dict(center_world_xy=center,rear_world_xy=corrected_rear))
    if lower_after_orbit:
        data.update(source_continuous_r0_lower=True,source_orbit_dress_over_head=True)
    if forward_slacken:
        data.update(source_forward_slacken=True,source_orbit_dress_over_head=True)
    if fixed_base:
        data.update(source_fixed_base_first_axis=fixed_base[1],source_fixed_base_first_sign=fixed_base[2])
    if yaw_after_straight:
        data['source_base_yaw_first_sign']=yaw_after_straight['source_base_yaw_first_sign']
        if 'source_base_yaw_command_magnitude' in yaw_after_straight:
            data['source_base_yaw_command_magnitude']=yaw_after_straight['source_base_yaw_command_magnitude']
    if faster_straight_rear:
        data.update(source_straight_rear=True,source_straight_rear_track_line=True,
                    source_straight_rear_axis_reference=parent['source_straight_rear_axis_reference'],
                    source_straight_rear_speed_scale=faster_straight_rear['straight_rear_speed_scale'],
                    source_orbit_dress_over_head=True)
    if clockwise_after_straight:
        data['source_orbit_dress_over_head']=True
    if tracked_rear and tracked_rear.get('r1_blue_sleeve_side_view'):
        data['source_r1_blue_sleeve_side_view']=True
    if gripper_forward:
        data.update(source_r1_gripper_forward=True,source_r1_outward_view_only=True,source_r1_outward_until_feedback=True)
    if clockwise_after_gripper or slow_yaw_after_extension:
        data.update(source_r1_clockwise_yaw=True,source_r1_clockwise_yaw_continue=True,
                    source_r1_outward_view_only=True,source_r1_outward_until_feedback=True)
    if slow_yaw_after_extension:
        data['source_r1_slow_clockwise_yaw']=True
    if vertical_yellow_grasp or straight_cloth_grasp:
        data['source_r1_vertical_yellow_grasp']=True
    if holding_yaw_donor:
        data['source_r1_vertical_yellow_grasp']=True
        flag = 'source_r1_gripper_axis_backaway' if holding_yaw_donor.get('r1_gripper_axis_backaway') else 'source_r1_clockwise_front_orbit'
        data[flag]=True
    if holding_backaway_donor:
        data['source_r1_vertical_yellow_grasp']=True
        flag=next(name for name in ('r1_forward_then_clockwise_yaw','r1_gripper_view_left_then_clockwise_yaw',
                                    'r1_gripper_view_left','r1_gripper_view_right') if holding_backaway_donor.get(name))
        flag='source_'+flag
        data[flag]=True
    if holding_compound_donor:
        data['source_r1_vertical_yellow_grasp']=True
        flag='source_r1_gripper_view_right' if holding_compound_donor.get('r1_gripper_view_right') else 'source_r1_gripper_view_left'
        data[flag]=True
    if straight_cloth_grasp:
        from participant.ops import atlas_r1_vertical_yellow as skill

        with h5py.File(policy,'r') as capture_file:
            observation=capture_file['data/demo_0/next_obs']
            jaw_pose={key:observation[key][step-1] for key in
                      ('base_pose_world','grasp_pose_base','fingertip_position_base')}
            if not skill.vertical(jaw_pose):
                raise ValueError('Straight R1 cloth grasp requires the saved above/below open jaw pose')
        data['source_r1_straight_cloth_grasp']=True
    if archived_selection:
        data.update(source_operator_visual_selection=selection['id'],source_operator_visual_selection_sha256=sha256(selected/'record.json'))
    if hem_phase:
        data['source_guidance_motion'] = dict(measured,phase='r0_clockwise_rear_orbit',step=step,settled=True)
    if one_anchor and target_run == 'atlas-demo0088-a02':
        if record['frame_sha256'] != REAR_RETRY_FRAME_SHA256:
            raise ValueError('The rear retry ground marks require their original reviewed overview frame')
        data['source_rear_ground_marks'] = {name: dict(u=u, v=v) for name, (u, v) in REAR_RETRY_GROUND_MARKS.items()}
    return data


def freeze_periodic_source(out, donor_run, step, target_run):
    """Pin the operator's exact settled source for one later same-lane run."""
    out = Path(out).absolute()
    path, lane = _descriptor(out, donor_run, step, target_run)
    path = sources.put_new(path, _evidence(out, donor_run, step, target_run, lane))
    if path.stat().st_mode & 0o222:
        path.chmod(0o440)
    return path


def validate(path, data):
    name = DESCRIPTOR.fullmatch(path.name)
    if not name:
        raise ValueError('Invalid periodic source descriptor path')
    out = practice.OUT
    donor_run, step, target_run = name[1], int(name[2]), 'atlas-demo' + name[3]
    expected, lane = _descriptor(out, donor_run, step, target_run)
    if path != expected or data != _evidence(out, donor_run, step, target_run, lane):
        raise ValueError('Periodic source descriptor differs from its exact settled evidence')
    return data
