"""Replay the first four recorded Atlas 171 transitions in an isolated simulator."""
import argparse
from datetime import datetime
from pathlib import Path

import h5py
import numpy as np

from participant.collection.checkpoint import verify_checkpoint
from participant.ops.atlas_evidence_hash import sha256
from participant.collection.validate_capture import validate_capture
from participant.ops import atlas_branch_campaign as campaign, atlas_branch_source as sources, atlas_restore_practice as practice
from participant.ops import atlas_visual_feedback as feedback
from participant.ops.atlas_recorded_terminal import matches_native_settle
from participant.ops.atlas_review_slot_source import verify_r1_holding_attachments


RUN = 'atlas-demo0171-a01'
TARGET = 'atlas-demo0173-a01'
RETRY_TARGET = 'atlas-demo0173-a02'
STEP = 4
DIRECTORY = Path('atlas-branches/reconstructed/171-step-000004')
RETRY_DESCRIPTOR = DIRECTORY/'source-for-0173-a02.json'
KEY = 'reconstructed-171-step-000004'
FRAME_SHA256 = '632773736b21ec8c06072088b4f33caa4b29c69a135022a134385275128f8508'
NOTE = 'ebe05752c069a953567b86c4581a68c6e322973dff9cefaa740ad7a76a5cc688'
PARENT = Path('atlas-branches/review-slots/atlas-demo0169-a01-step-000160-for-0171-a01.json')


def capture_evidence(folder, steps):
    path = folder/'validation.json'
    qc = practice.read(path)
    hashes = qc.get('sha256',{})
    if (qc.get('quality_passed') is not True or qc.get('total_transitions')!=steps
            or qc.get('validated_transitions')!=steps
            or any(sha256(folder/name)!=hashes.get(name) for name in ('policy.hdf5','audit.hdf5'))):
        raise ValueError('Four-transition reconstruction requires validated native capture files')
    return dict(validation_sha256=sha256(path),policy_sha256=hashes['policy.hdf5'],audit_sha256=hashes['audit.hdf5'])


def original(out):
    donor = out/'atlas-continuations'/RUN
    capture = donor/'rollout'
    report_path, actions_path, frame = donor/'report.json', donor/'actions.json', donor/'frames/000004.jpg'
    parent_path, selected = out/PARENT, out/feedback.BASE/NOTE
    report, history, note = practice.read(report_path), practice.read(actions_path), feedback.validate_record(selected)
    parent = practice.read(parent_path)
    parent_hash, actions_hash = sha256(parent_path), sha256(actions_path)
    if (report.get('run_id')!=RUN or report.get('branch_lane')!='left' or report.get('source_group')!=sources.ORIGIN
            or report.get('source_r1_clockwise_front_orbit') is not True
            or report.get('activity')!='closed' or report.get('capture_qc') is not True or report.get('error')
            or report.get('status')!='operator_feedback'
            or report.get('closure_reason')!='r1_clockwise_front_orbit_operator_feedback'
            or report.get('acknowledged_steps',0)<=STEP or any(s.get('step')==STEP for s in report.get('review_slots',[]))
            or report.get('parent_source')!=PARENT.as_posix() or report.get('parent_source_sha256')!=parent_hash
            or report.get('actions_sha256')!=actions_hash
            or parent.get('target_run')!=RUN or parent.get('source_step')!=160
            or parent.get('source_r1_clockwise_front_orbit') is not True
            or parent.get('source_r0_rear_geometry')!=report.get('r0_rear_geometry')
            or (note.get('run_id'),note.get('step'),note.get('phase'),note.get('frame_sha256'))
            !=(RUN,STEP,'suffix',FRAME_SHA256) or sha256(frame)!=FRAME_SHA256):
        raise ValueError('The archived left 171 run or its exact step-four visual selection differs')
    if datetime.fromisoformat(note['created_at'])<datetime.fromisoformat(report['opened_utc']):
        raise ValueError('The step-four visual selection predates its source run')
    parent_slot = out/Path(parent['slot_path']).relative_to('/output')
    parent_receipt = verify_checkpoint(parent_slot, source_group=sources.ORIGIN)
    if (parent_receipt['slot_sha256']!=parent['slot_sha256'] or parent_receipt['observation_step']!=160
            or sha256(parent_slot.parent/'receipt.json')!=parent.get('slot_receipt_sha256')):
        raise ValueError('The original left 171 checkpoint differs from its pinned parent')
    native = capture_evidence(capture,report['acknowledged_steps'])
    action = history[0]
    with h5py.File(capture/'policy.hdf5','r') as file:
        episode = file['data/demo_0']
        commands = episode['actions'][:STEP].reshape(STEP,2,9)
        acknowledged = episode['next_obs/previous_action'][:STEP]
        if (action.get('phase')!='r1_clockwise_front_orbit' or action.get('operator_authorized') is not True
                or (action.get('start_step'),action.get('action_end_step'),action.get('settled_step'))!=(0,2,STEP)
                or action.get('measured_motion',{}).get('verified_direction') is not True
                or not np.any(commands[0,1,:2]) or np.any(commands[:,0]) or np.any(commands[:,1,2:])
                or not np.array_equal(commands.reshape(STEP,18),acknowledged)
                or not np.all(episode['obs/gripper_close_command'][0])
                or not matches_native_settle(episode,action,0,2,STEP)):
            raise ValueError('Atlas 171 first pulse must be two recorded R1 planar commands and two neutral transitions')
        next_obs = episode['next_obs']
        original_pose = practice.recorded_pose({name:next_obs[name][STEP-1] for name in practice.POSE_FIELDS})
        clock = float(next_obs['simulation_time_s'][STEP-1,0])
    recipe = dict(schema='phyrc-atlas-four-transition-replay-v1',source_run=RUN,source_step=STEP,
                  source_slot=parent['slot_path'],source_slot_sha256=parent['slot_sha256'],
                  parent_source=PARENT.as_posix(),parent_source_sha256=parent_hash,
                  source_frame=frame.relative_to(out).as_posix(),source_frame_sha256=FRAME_SHA256,
                  source_report_sha256=sha256(report_path),source_actions_sha256=actions_hash,
                  selection=NOTE,selection_sha256=sha256(selected/'record.json'),original_pose=original_pose,
                  original_simulation_time_s=clock,native_capture=native,commands=commands.tolist())
    return recipe, parent


def replay():
    """Capture a new receipt at exactly replay observation four."""
    out = practice.OUT
    folder = out/DIRECTORY
    recipe, _ = original(out)
    room = practice.resources()
    if not practice.has_headroom(room):
        raise RuntimeError('Insufficient resources for an isolated four-transition reconstruction')
    practice.prepare(room['uuid'],lane_name='atlas-replay-171')
    folder.mkdir(parents=True,exist_ok=False)
    sources.put_new(folder/'recipe.json',recipe)
    opts = ['--initial-slot',recipe['source_slot']]
    with practice.simulation(folder,'replay',sources.ORIGIN,12,opts,guided=True,
                             prompt='Replay the archived first 4 controller transitions without model actions.') as (sim, _):
        for end, command in ((2,recipe['commands'][0]),(STEP,recipe['commands'][2])):
            result = sim.dispatch('act',{'action':command,'steps':2})
            if not result.get('active') or sim.observation_step!=end:
                raise RuntimeError('A four-transition replay boundary was not acknowledged')
        settled = result['observation']
        practice.panel(folder,'replayed.jpg',settled,STEP)
        held = sim.dispatch('hold',{'hold_id':KEY,'reason':'archived Atlas 171 step-four reconstruction'})
        if (held.get('held') is not True or held.get('hold_id')!=KEY or sim.observation_step!=STEP
                or float(held['observation']['simulation_time_s'])!=float(settled['simulation_time_s'])):
            raise ValueError('The reconstruction changed its boundary before saving')
        receipt = sim.dispatch('save_checkpoint',{'key':KEY})['checkpoint']
    qc = validate_capture(folder/'replay')
    practice.write(folder/'replay/validation.json',qc)
    return receipt


def descriptor(out):
    """Bind the separate physical replay to the original exact action and image."""
    folder = out/DIRECTORY
    recipe_path, replay_frame = folder/'recipe.json', folder/'replayed.jpg'
    recipe, parent = original(out)
    replay_folder = folder/'replay'
    qc = capture_evidence(replay_folder,STEP)
    slot = replay_folder/'checkpoints'/KEY/f'slot_{KEY}.npz'
    receipt_path, metadata = slot.parent/'receipt.json', replay_folder/'run_metadata.json'
    receipt = verify_checkpoint(slot,source_group=sources.ORIGIN)
    initial = practice.read(metadata).get('initial_slot') or {}
    with h5py.File(replay_folder/'policy.hdf5','r') as file:
        episode = file['data/demo_0']
        observations = episode['next_obs']
        pose = practice.recorded_pose({name:observations[name][STEP-1] for name in practice.POSE_FIELDS})
        clock = float(observations['simulation_time_s'][STEP-1,0])
        grip_history = observations['gripper_close_command'][:]
        initial_grips = episode['obs/gripper_close_command'][0]
        commands_match = np.array_equal(episode['actions'][:].reshape(STEP,2,9),recipe['commands'])
    drift = practice.pose_change(recipe['original_pose'],pose)
    if (practice.read(recipe_path)!=recipe or receipt!=practice.read(receipt_path)
            or receipt['run_id']!='replay' or receipt['key']!=KEY or receipt['hold_id']!=KEY
            or receipt['observation_step']!=STEP or receipt['episode_tick']!=STEP*12
            or receipt['simulation_time_s']!=clock or receipt['world_time_s']!=clock
            or receipt['slot_path']!=practice.out_path(slot)
            or abs(clock-recipe['original_simulation_time_s'])>1.e-6
            or (initial.get('path'),initial.get('sha256'),initial.get('receipt_sha256'))
            !=(recipe['source_slot'],recipe['source_slot_sha256'],parent['slot_receipt_sha256'])
            or not commands_match or grip_history.shape!=(STEP,2) or not np.all(grip_history)
            or not np.all(initial_grips) or not drift['grip_intent_matches']
            or max(drift['base_pose_world_translation_m']+drift['grasp_pose_base_translation_m'])>.005
            or max(drift['base_pose_world_rotation_deg']+drift['grasp_pose_base_rotation_deg'])>1.):
        raise ValueError(f'Physical replay does not match the original four-transition action and settled pose: {drift}')
    original_slot = out/Path(recipe['source_slot']).relative_to('/output')
    verify_r1_holding_attachments(slot,original_slot,[256,256])
    native = recipe['native_capture']
    return dict(schema=sources.SCHEMA,kind='recorded_terminal',reconstructed_source=True,operator_selected=True,
                terminal_continuity=False,physically_verified_end=False,original_fresh_evaluation=False,
                target_run=TARGET,branch_lane='left',source_group=sources.ORIGIN,source_run=RUN,
                source_step=STEP,slot_observation_step=STEP,source_display_step=STEP,display_step_offset=0,
                r0_autonomous_review=True,r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0,
                source_guidance_phase=campaign.R1_VERTICAL_YELLOW_GRASP_PHASE,
                source_r1_vertical_yellow_grasp=True,source_r1_gripper_axis_backaway=True,
                source_gate=parent['source_gate'],reference_pose=pose,simulation_time_s=clock,
                reference_review=dict(review_kind='reconstructed_native_boundary',native_pose_and_jaws_match=True),
                source_r0_rear_geometry=parent['source_r0_rear_geometry'],wrist_levels=parent['wrist_levels'],
                garment_entry_levels=parent['garment_entry_levels'],forearm_positions=parent['forearm_positions'],
                covered_white_stripes=parent.get('covered_white_stripes',{}),last_draw_side=parent.get('last_draw_side'),
                source_frame=recipe['source_frame'],source_frame_sha256=recipe['source_frame_sha256'],
                source_report_sha256=recipe['source_report_sha256'],source_actions_sha256=recipe['source_actions_sha256'],
                source_validation_sha256=native['validation_sha256'],source_policy_sha256=native['policy_sha256'],
                source_audit_sha256=native['audit_sha256'],parent_source=recipe['parent_source'],
                parent_source_sha256=recipe['parent_source_sha256'],slot_path=receipt['slot_path'],
                slot_sha256=receipt['slot_sha256'],slot_receipt_sha256=sha256(receipt_path),
                source_operator_visual_selection=recipe['selection'],source_operator_visual_selection_sha256=recipe['selection_sha256'],
                source_reconstruction=dict(recipe_sha256=sha256(recipe_path),frame_sha256=sha256(replay_frame),
                                           metadata_sha256=sha256(metadata),capture_sha256=sha256(replay_folder/'capture.json'),
                                           pose_drift=drift,**qc))


def retry_descriptor(out):
    """Authorize one retry of the recorded guard rejection before physics opened."""
    folder = out/'atlas-continuations'/TARGET
    state_path, client_log = folder/'state.json', out/'atlas/runs'/TARGET/'client.log'
    original_path = out/DIRECTORY/'source.json'
    state = practice.read(state_path)
    transcript = client_log.read_text().splitlines()
    error = 'G5 continuation requires the approved terminal with fresh anchor review pending'
    if (any(path.resolve()!=path for path in (folder,state_path,client_log,original_path))
            or {path.name for path in folder.iterdir()}-{'state.json','worker.lock'}
            or (state.get('run_id'),state.get('step'),state.get('status'),state.get('activity'),state.get('reason'))
            !=(TARGET,0,'error','closed','technical_error')
            or state.get('fresh_evaluation') is not False or state.get('evaluation_enabled') is not False
            or not transcript or transcript[-1]!=f'ValueError: {error}'
            or not any('participant/ops/atlas_branch.py' in line and 'in run' in line for line in transcript)):
        raise ValueError('Atlas 173 retry requires the recorded pre-physics guard failure')
    original = sources.read_source(original_path)
    proof = dict(run_id=TARGET, state_sha256=sha256(state_path), client_log_sha256=sha256(client_log),
                 original_descriptor_sha256=sha256(original_path))
    return dict(original,target_run=RETRY_TARGET,source_startup_retry=proof)


def freeze(*, retry=False):
    if retry:
        return sources.put_new(practice.OUT/RETRY_DESCRIPTOR,retry_descriptor(practice.OUT))
    return sources.put_new(practice.OUT/DIRECTORY/'source.json',descriptor(practice.OUT))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument('--freeze',action='store_true',help='Verify the closed replay and freeze its 173 source descriptor')
    commands.add_argument('--freeze-retry',action='store_true',help='Freeze the same physical input for the 173-a02 startup retry')
    args = parser.parse_args()
    print(freeze(retry=args.freeze_retry) if args.freeze or args.freeze_retry else replay()['slot_path'])
