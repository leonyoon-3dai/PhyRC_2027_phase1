"""Reconstruct the operator-selected Atlas 234 boundary from a saved native slot."""

import os
from datetime import datetime
from pathlib import Path

import h5py
import numpy as np

from participant.collection.checkpoint import verify_checkpoint
from participant.collection.validate_capture import validate_capture
from participant.ops import atlas_branch, atlas_branch_source as sources, atlas_restore_practice as practice
from participant.ops import atlas_visual_feedback as feedback
from participant.ops.atlas_evidence_hash import reuse_evidence_hashes, sha256
from participant.ops.atlas_reconstruct_front_orbit import capture_evidence
from participant.ops.atlas_recorded_terminal import _verify_released_r1_slot, matches_native_settle


RUN = 'atlas-demo0234-a01'
TARGET = 'atlas-demo0236-a01'
STEP = 300
ANCHOR_STEP = 280
REPLAY_STEPS = STEP - ANCHOR_STEP
DIRECTORY = Path('atlas-branches/reconstructed/234-step-000300')
ENTRY_DESCRIPTOR = DIRECTORY/'source-for-0238-a01.json'
ENTRY_RETRY_DESCRIPTOR = DIRECTORY/'source-for-0238-a02.json'
KEY = 'reconstructed-234-step-000300'
NOTE = 'd7f229117fce3131e6bdda7c209dbd12a7417fc07b91078078234ad627d905be'
PARENT = Path('atlas-branches/review-slots/atlas-demo0232-a01-step-000120-for-0234-a01.json')
EXPECTED_GRIPS = (True, False)
NS = (*practice.POSE_FIELDS, 'controller_target', 'joint_position', 'simulation_time_s')
LANE = 'atlas-right'


def observation(values):
    return dict(practice.recorded_pose(values), controller_target=np.asarray(values['controller_target']).tolist(),
                joint_position=np.asarray(values['joint_position']).tolist(),
                simulation_time_s=float(np.asarray(values['simulation_time_s']).item()))


def native_obs(group, index):
    return observation({field:group[field][index] for field in NS})


def original(out):
    donor = out/'atlas-continuations'/RUN
    capture = donor/'rollout'
    report_path, actions_path, frame = donor/'report.json', donor/'actions.json', donor/'frames/000300.jpg'
    note_path, parent_path = out/feedback.BASE/NOTE, out/PARENT
    report, actions, parent = (practice.read(path) for path in (report_path,actions_path,parent_path))
    note = feedback.validate_record(note_path)
    original_slot = out/Path(parent['slot_path']).relative_to('/output')
    terminal = practice.read(donor/'terminal-slot.json')
    stop = report.get('operator_plan_feedback') or {}
    stop_frame = donor/'frames'/f"{note['step']:06d}.jpg"
    total = report['acknowledged_steps']
    if (report.get('run_id')!=RUN or report.get('branch_lane')!='right' or report.get('source_group')!=sources.ORIGIN
            or report.get('source_r1_open_withdraw') is not True or report.get('activity')!='closed'
            or report.get('capture_qc') is not True or report.get('error') or report.get('status')!='operator_feedback'
            or report.get('closure_reason')!='r1_open_withdraw_operator_feedback'
            or not STEP<note['step']<=total or any(s['step']==STEP for s in report.get('review_slots',[]))
            or note.get('run_id')!=RUN or note.get('phase')!='suffix' or note.get('frame_sha256')!=sha256(stop_frame)
            or any(stop.get(field)!=note.get(field) for field in ('id','step','frame_sha256','observation'))
            or stop.get('observation')!=report.get('closure_evidence')
            or not datetime.fromisoformat(report['opened_utc'])<=datetime.fromisoformat(note['created_at'])<=datetime.fromisoformat(report['finished_utc'])
            or terminal.get('run_id')!=RUN or terminal.get('saved') is not True or terminal.get('step')!=total
            or (report.get('terminal_slot') or {}).get('sha256')!=terminal.get('sha256')
            or report.get('parent_source')!=PARENT.as_posix() or report.get('parent_source_sha256')!=sha256(parent_path)
            or report.get('actions_sha256')!=sha256(actions_path) or parent.get('target_run')!=RUN
            or parent.get('source_r0_rear_geometry')!=report.get('r0_rear_geometry')):
        raise ValueError('Original Atlas 234 capture, settled stop or parent differs')
    previous = next(s for s in report['review_slots'] if s['step']==ANCHOR_STEP)
    members = atlas_branch.review_slot_members(out,RUN,sources.ORIGIN,previous)
    anchor = next(path for path in members if path.suffix=='.npz')
    end_slot = out/terminal['slot_path']
    if (sha256(end_slot)!=terminal['sha256'] or sha256(original_slot)!=parent['slot_sha256']
            or sha256(end_slot.parent/'receipt.json')!=terminal['receipt_sha256']):
        raise ValueError('Saved Atlas 234 end or inherited slot differs from its report')
    _verify_released_r1_slot(anchor,original_slot)
    _verify_released_r1_slot(end_slot,original_slot)
    quality = capture_evidence(capture,total)

    with h5py.File(capture/'policy.hdf5','r') as h:
        episode = h['data/demo_0']
        native = episode['actions'][ANCHOR_STEP:STEP]
        acknowledged = episode['next_obs/previous_action'][ANCHOR_STEP:STEP]
        start = native_obs(episode['next_obs'],ANCHOR_STEP-1)
        finish = native_obs(episode['next_obs'],STEP-1)
        if len(native)!=REPLAY_STEPS or not np.array_equal(native,acknowledged):
            raise ValueError('Recorded Atlas 234 actions differ from their native acknowledgement')
        for step in range(ANCHOR_STEP,STEP,4):
            item = actions[step//4]
            if (item.get('phase')!='r1_open_withdraw' or item.get('operator_authorized') is not True
                    or tuple(item.get(k) for k in ('start_step','action_end_step','settled_step'))!=(step,step+2,step+4)
                    or not matches_native_settle(episode,item,step,step+2,step+4,expected_grips=EXPECTED_GRIPS)):
                raise ValueError('Recorded Atlas 234 actions differ from the authorized withdrawal pulses')
    commands = native.reshape(REPLAY_STEPS,2,9)
    if np.any(commands[:,0]) or np.any(commands[:,1,2:]):
        raise ValueError('Original replay interval contains unexpected robot or non-base controls')
    return dict(schema='phyrc-atlas-selected-native-replay-v1',source_run=RUN,source_step=STEP,anchor_step=ANCHOR_STEP,
                replay_steps=REPLAY_STEPS,source_slot='/output/'+anchor.relative_to(out).as_posix(),
                source_slot_sha256=previous['slot_sha256'],source_slot_receipt_sha256=previous['receipt_sha256'],
                parent_source=PARENT.as_posix(),parent_source_sha256=sha256(parent_path),
                source_frame=frame.relative_to(out).as_posix(),source_frame_sha256=sha256(frame),
                source_report_sha256=sha256(report_path),source_actions_sha256=sha256(actions_path),
                source_operator_stop_note=NOTE,source_operator_stop_note_sha256=sha256(note_path/'record.json'),
                native_capture=quality,anchor_observation=start,original_observation=finish,commands=commands.tolist()), parent


def replay():
    out = practice.OUT
    folder = out/DIRECTORY
    with reuse_evidence_hashes():
        recipe, _ = original(out)
    os.environ['PHYRC_ATLAS_AUTOMATIC_PRACTICE']='1'
    practice.check_window()
    room = practice.resources()
    if not practice.has_headroom(room):
        raise RuntimeError('Insufficient resources for the isolated Atlas 234 replay')
    practice.prepare(room['uuid'],lane_name=LANE)
    folder.mkdir(parents=True,exist_ok=False)
    sources.put_new(folder/'recipe.json',recipe)
    opts = ('--initial-slot',recipe['source_slot'])
    with practice.simulation(folder,'replay',sources.ORIGIN,REPLAY_STEPS+4,opts,guided=True,
                             prompt='Reconstruct Atlas 234 observation 300 from its recorded native actions only.') as (sim,obs):
        for offset in range(0,REPLAY_STEPS,2):
            result=sim.dispatch('act',{'action':recipe['commands'][offset],'steps':2})
            if not result.get('active') or sim.observation_step!=offset+2:
                raise RuntimeError('A native replay pulse missed its recorded boundary')
            obs=result['observation']
        practice.panel(folder,'replayed.jpg',obs,REPLAY_STEPS)
        held=sim.dispatch('hold',{'hold_id':KEY,'reason':'Archived Atlas 234 selected step 300'})
        if (held.get('held') is not True or held.get('hold_id')!=KEY or sim.observation_step!=REPLAY_STEPS
                or float(held['observation']['simulation_time_s'])!=float(obs['simulation_time_s'])):
            raise RuntimeError('Replay hold changed the selected boundary before saving')
        receipt=sim.dispatch('save_checkpoint',{'key':KEY})['checkpoint']
    practice.write(folder/'replay/validation.json',validate_capture(folder/'replay'))
    return receipt


def slot_at(folder):
    return folder/'replay/checkpoints'/KEY/f'slot_{KEY}.npz'


def compare(before, after):
    drifts = practice.pose_change(before,after)
    targets = np.asarray(after['controller_target']).reshape(2,9)-np.asarray(before['controller_target']).reshape(2,9)
    joints = np.asarray(after['joint_position']).reshape(2,13)-np.asarray(before['joint_position']).reshape(2,13)
    return dict(drifts, fixed_controller_target_max_abs=np.abs(targets[:,:6]).max(axis=1).tolist(),
                arm_joint_position_max_abs=np.abs(joints[:,3:]).max(axis=1).tolist())


def qualifies(drift):
    return (practice.within_pose_limit(drift)
            and max(drift['fixed_controller_target_max_abs'])<=1.e-6
            and max(drift['arm_joint_position_max_abs'])<=.010)


def verify_initial(capture, slot_path, digest, receipt_digest):
    initial = practice.read(capture/'run_metadata.json').get('initial_slot') or {}
    if (initial.get('path'),initial.get('sha256'),initial.get('receipt_sha256'))!=(slot_path,digest,receipt_digest):
        raise ValueError('Reconstruction used a different input slot')


def verify_replay(out, recipe, parent):
    folder = out/DIRECTORY
    capture = folder/'replay'
    quality = capture_evidence(capture,REPLAY_STEPS)
    slot = slot_at(folder)
    receipt = verify_checkpoint(slot,source_group=sources.ORIGIN)
    verify_initial(capture,recipe['source_slot'],recipe['source_slot_sha256'],recipe['source_slot_receipt_sha256'])
    with h5py.File(capture/'policy.hdf5','r') as h:
        episode = h['data/demo_0']
        first = native_obs(episode['obs'],0)
        last = native_obs(episode['next_obs'],-1)
        native = episode['actions'][:]
        if (not np.array_equal(native,episode['next_obs/previous_action'][:])
                or not np.array_equal(native.reshape(REPLAY_STEPS,2,9),recipe['commands'])
                or not np.all(episode['next_obs/gripper_close_command'][:]==EXPECTED_GRIPS)):
            raise ValueError('Derived replay differs from its native actions or jaw states')
    if (receipt['run_id']!='replay' or receipt['key']!=KEY or receipt['hold_id']!=KEY
            or receipt['observation_step']!=REPLAY_STEPS or receipt['episode_tick']!=REPLAY_STEPS*12
            or receipt['simulation_time_s']!=last['simulation_time_s'] or receipt['world_time_s']!=last['simulation_time_s']
            or receipt['slot_path']!='/output/'+slot.relative_to(out).as_posix()
            or abs((last['simulation_time_s']-first['simulation_time_s'])-REPLAY_STEPS/20)>1.e-6):
        raise ValueError('Replay receipt does not identify the saved observation 20')
    _verify_released_r1_slot(slot,out/Path(parent['slot_path']).relative_to('/output'))
    drift = compare(recipe['original_observation'],last)
    return dict(receipt=receipt,last=last,drift=drift,quality=quality)


def cold():
    out = practice.OUT
    folder = out/DIRECTORY
    with reuse_evidence_hashes():
        recipe,parent = original(out)
        result = verify_replay(out,recipe,parent)
    print('Original to replay:',result['drift'],flush=True)
    if not qualifies(result['drift']):
        raise ValueError('Replayed Atlas 234 boundary does not meet native pose and arm tolerances')
    os.environ['PHYRC_ATLAS_AUTOMATIC_PRACTICE']='1'
    practice.check_window()
    room = practice.resources()
    if not practice.has_headroom(room):
        raise RuntimeError('Insufficient resources for the independent Atlas 234 cold restore')
    practice.prepare(room['uuid'],lane_name=LANE)
    with practice.simulation(folder,'cold',sources.ORIGIN,6,('--initial-slot',result['receipt']['slot_path']),guided=True,
                             prompt='Verify the reconstructed Atlas 234 pose in a fresh simulator.') as (sim,obs):
        practice.panel(folder,'restored.jpg',obs,0)
        neutral = sim.dispatch('act',{'action':np.zeros((2,9)).tolist(),'steps':2})
        if not neutral.get('active') or sim.observation_step!=2:
            raise RuntimeError('Independent cold restore missed its two neutral observations')
        practice.panel(folder,'settled.jpg',neutral['observation'],2)
    practice.write(folder/'cold/validation.json',validate_capture(folder/'cold'))
    return descriptor(out)


def descriptor(out):
    from participant.ops import atlas_branch_campaign as campaign

    folder = out/DIRECTORY
    recipe_path = folder/'recipe.json'
    recipe, parent = original(out)
    if recipe!=practice.read(recipe_path):
        raise ValueError('Frozen Atlas 234 replay recipe differs from its source')
    result = verify_replay(out,recipe,parent)
    receipt = result['receipt']
    receipt_hash = sha256(slot_at(folder).parent/'receipt.json')
    cold_capture = folder/'cold'
    cold_quality = capture_evidence(cold_capture,2)
    verify_initial(cold_capture,receipt['slot_path'],receipt['slot_sha256'],receipt_hash)
    with h5py.File(cold_capture/'policy.hdf5','r') as h:
        episode = h['data/demo_0']
        cold_initial = native_obs(episode['obs'],0)
        cold_settled = native_obs(episode['next_obs'],1)
        if (episode['actions'].shape!=(2,18) or np.any(episode['actions'][:])
                or not np.all(episode['next_obs/gripper_close_command'][:]==EXPECTED_GRIPS)):
            raise ValueError('Independent cold restore changed commands or jaw state')
    original_to_cold = compare(recipe['original_observation'],cold_initial)
    replay_to_cold = compare(result['last'],cold_initial)
    cold_to_settle = compare(cold_initial,cold_settled)
    drifts = dict(original_to_replay=result['drift'],original_to_cold=original_to_cold,
                  replay_to_cold=replay_to_cold,cold_to_settle=cold_to_settle)
    if not all(qualifies(drift) for drift in drifts.values()):
        raise ValueError(f'Atlas 234 replay or independent cold restore differs from the native boundary: {drifts}')
    native = recipe['native_capture']
    return dict(schema=sources.SCHEMA,kind='recorded_terminal',reconstructed_source=True,operator_selected=True,
                terminal_continuity=False,physically_verified_end=False,original_fresh_evaluation=False,
                exact_historical_physics=False,post_action_review_pending=False,recheck_terminal_support=False,
                target_run=TARGET,branch_lane='right',source_group=sources.ORIGIN,source_run=RUN,
                source_step=STEP,slot_observation_step=REPLAY_STEPS,source_display_step=STEP,display_step_offset=0,
                r0_autonomous_review=True,r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,
                source_guidance_phase=campaign.R1_VERTICAL_YELLOW_GRASP_PHASE,source_r1_vertical_yellow_grasp=True,
                source_r1_front_grasp_ccw=True,source_r1_front_grasp_color='yellow',
                source_gate=parent['source_gate'],reference_pose=practice.recorded_pose(cold_initial),
                simulation_time_s=receipt['simulation_time_s'],
                reference_review=dict(review_kind='reconstructed_native_boundary',native_pose_and_jaws_match=True),
                source_r0_rear_geometry=parent['source_r0_rear_geometry'],wrist_levels=parent['wrist_levels'],
                garment_entry_levels=parent['garment_entry_levels'],forearm_positions=parent['forearm_positions'],
                covered_white_stripes=parent.get('covered_white_stripes',{}),last_draw_side=parent.get('last_draw_side'),
                source_frame=recipe['source_frame'],source_frame_sha256=recipe['source_frame_sha256'],
                source_report_sha256=recipe['source_report_sha256'],source_actions_sha256=recipe['source_actions_sha256'],
                source_validation_sha256=native['validation_sha256'],source_policy_sha256=native['policy_sha256'],
                source_audit_sha256=native['audit_sha256'],parent_source=recipe['parent_source'],
                parent_source_sha256=recipe['parent_source_sha256'],slot_path=receipt['slot_path'],
                slot_sha256=receipt['slot_sha256'],slot_receipt_sha256=receipt_hash,
                source_operator_stop_note=recipe['source_operator_stop_note'],
                source_operator_stop_note_sha256=recipe['source_operator_stop_note_sha256'],
                source_reconstruction=dict(recipe_sha256=sha256(recipe_path),native_latch_counts=[256,0],
                                           anchor_step=ANCHOR_STEP,replay_steps=REPLAY_STEPS,pose_drift=result['drift'],
                                           comparisons=drifts,replay_qc=result['quality'],cold_qc=cold_quality,
                                           frames_sha256={name:sha256(folder/name) for name in
                                                          ('replayed.jpg','restored.jpg','settled.jpg')},
                                           metadata_sha256={label:sha256(folder/label/'run_metadata.json')
                                                            for label in ('replay','cold')},
                                           capture_sha256={label:sha256(folder/label/'capture.json')
                                                           for label in ('replay','cold')}))


def freeze():
    with reuse_evidence_hashes():
        return sources.put_new(practice.OUT/DIRECTORY/'source.json',descriptor(practice.OUT))


def entry_descriptor(out):
    """Authorize a new approach from the exact frozen Atlas 236 start."""
    original_path = out/DIRECTORY/'source.json'
    original = sources.read_source(original_path)
    return dict(original, target_run='atlas-demo0238-a01', source_r1_front_grasp_base_entry=True,
                source_reused_start=original_path.relative_to(out).as_posix(),
                source_reused_start_sha256=sha256(original_path))


def freeze_entry():
    with reuse_evidence_hashes():
        return sources.put_new(practice.OUT/ENTRY_DESCRIPTOR,entry_descriptor(practice.OUT))


def entry_retry_descriptor(out):
    """Use the identical frozen starting state and approach for the 238 retry."""
    return dict(sources.read_source(out/ENTRY_DESCRIPTOR),target_run='atlas-demo0238-a02')


def freeze_entry_retry():
    with reuse_evidence_hashes():
        return sources.put_new(practice.OUT/ENTRY_RETRY_DESCRIPTOR,entry_retry_descriptor(practice.OUT))
