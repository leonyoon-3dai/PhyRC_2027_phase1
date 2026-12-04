"""Pin the exact native terminal selected for the R1 lowering and yaw handoff."""

from datetime import datetime
import json
from pathlib import Path

import h5py
import numpy as np

from participant.collection.checkpoint import verify_checkpoint
from participant.ops import (
    atlas_branch_campaign as campaign, atlas_branch_source as sources, atlas_restore_practice as practice,
    atlas_visual_feedback as feedback,
)
from participant.ops.atlas_evidence_hash import sha256
from participant.ops.atlas_recorded_terminal import _verify_released_r1_slot, matches_native_settle


def _zero_motion_pose(out, rollout, actions, report, parent, clock):
    paths = dict(
        source_observation=rollout/'slot_reset/after_settle.npz',
        source_protocol=rollout/'operator.jsonl',
        source_capture=rollout/'capture.json',
        source_metadata=rollout/'run_metadata.json',
    )
    capture = practice.read(paths['source_capture'])
    metadata = practice.read(paths['source_metadata'])
    transcript = [json.loads(line) for line in paths['source_protocol'].read_text().splitlines()]
    if (actions != [] or report.get('decision_count') != 0 or report.get('capture_qc') is not False
            or capture.get('schema') != 'participant-live-capture-v2' or capture.get('complete') is not False
            or capture.get('termination_reason') != 'operator_finished' or capture.get('steps') != 0
            or metadata.get('schema') != 'participant-collection-run-v1'
            or metadata.get('simulation_time_at_ready_s') != clock
            or metadata.get('source_group') != sources.ORIGIN
            or metadata.get('initial_slot', {}).get('path') != parent['slot_path']
            or metadata.get('initial_slot', {}).get('sha256') != parent['slot_sha256']
            or metadata.get('initial_slot', {}).get('receipt_sha256') != parent['slot_receipt_sha256']
            or any(item.get('executed_steps', 0) != 0 or item.get('observation_step', 0) != 0
                   or item.get('end_step', 0) != 0 for item in transcript)):
        raise ValueError('The R1 lower-and-yaw source lacks a genuine motion-free cold restore')
    requests = [item.get('request', {}).get('tool') for item in transcript
                if item.get('event') == 'request_accepted']
    if (not requests or requests[-1] != 'finish_episode' or any(tool != 'observe' for tool in requests[:-1])
            or capture.get('requests') != len(requests)
            or transcript[-1].get('event') != 'collection_finished' or transcript[-1].get('steps') != 0):
        raise ValueError('The zero-motion R1 terminal has unexpected controller requests')
    with np.load(paths['source_observation'], allow_pickle=False) as obs:
        if obs['simulation_time_s'].item() != clock:
            raise ValueError('The R1 zero-motion observation and terminal clocks differ')
        pose = practice.recorded_pose(obs)
    drift = practice.pose_change(parent['reference_pose'], pose)
    if (report.get('within_original_pose_limit') is not True or not practice.within_pose_limit(drift)
            or not practice.matching_pose_change(drift, report.get('reset_drift'))):
        raise ValueError('The R1 zero-motion public pose does not match its acknowledged reset')
    evidence = dict(zero_motion=True, source_capture_qc=False)
    for name, path in paths.items():
        if path.resolve() != path:
            raise ValueError('The R1 zero-motion source requires canonical evidence paths')
        evidence[name] = path.relative_to(out).as_posix()
        evidence[f'{name}_sha256'] = sha256(path)
    return pose, evidence


def _settled_pose(rollout, actions, report, step, clock):
    qc_path = rollout/'validation.json'
    qc = practice.read(qc_path)
    hashes = qc.get('sha256', {})
    if (report.get('capture_qc') is not True or qc.get('quality_passed') is not True
            or qc.get('total_transitions') != step or qc.get('validated_transitions') != step
            or any(hashes.get(name) != sha256(rollout/name) for name in ('policy.hdf5','audit.hdf5'))):
        raise ValueError('The R1 terminal must match a complete native capture')
    with h5py.File(rollout/'policy.hdf5', 'r') as capture:
        episode = capture['data/demo_0']
        before, after = episode['obs'], episode['next_obs']
        if len(episode['actions']) != step or after['simulation_time_s'][step-1,0] != clock:
            raise ValueError('The R1 suffix and terminal clocks differ')
        settled = 0
        for item in actions:
            start, end, boundary = (item.get(key) for key in ('start_step','action_end_step','settled_step'))
            command = np.asarray(item.get('applied_action'))
            if (type(start) is not int or type(end) is not int or type(boundary) is not int
                    or not settled == start < end < boundary <= step
                    or command.shape != (2,9) or np.any(command[0]) or command[1,8] != 0.
                    or not np.array_equal(before['gripper_close_command'][start].ravel(), [True,False])
                    or not matches_native_settle(episode,item,start,end,boundary,expected_grips=(True,False))):
                raise ValueError('The R1 terminal does not retain the original anchor and open gripper')
            settled = boundary
        if settled != step:
            raise ValueError('The R1 terminal is not the last settled action')
        pose = practice.recorded_pose({key: after[key][step-1] for key in practice.POSE_FIELDS})
    return pose, dict(source_validation_sha256=sha256(qc_path), source_policy_sha256=hashes['policy.hdf5'],
                      source_audit_sha256=hashes['audit.hdf5'])


def descriptor(out, target_run):
    if out != practice.OUT:
        raise ValueError('The R1 terminal requires its canonical Atlas directory')
    profile = campaign.R1_LOWER_THEN_YAW_SOURCES[target_run]
    donor, lane, step = (profile[name] for name in ('donor','lane','step'))
    folder = out/'atlas-continuations'/donor
    rollout = folder/'rollout'
    report_path, actions_path, terminal_path = (folder/name for name in ('report.json','actions.json','terminal-slot.json'))
    report, actions, terminal = (practice.read(path) for path in (report_path,actions_path,terminal_path))
    parent_relative = campaign.R1_FRONT_GRASP_CCW_SOURCES[donor]['path']
    parent_path = out/parent_relative
    parent = sources.read_source(parent_path)
    parent_hash = sha256(parent_path)
    note_id = profile['operator_note_id']
    note_path = out/feedback.BASE/note_id/'record.json'
    note = feedback.validate_record(note_path.parent)
    note_step = profile['operator_note_step']
    key = f'terminal-{step:06d}'
    slot = rollout/'checkpoints'/key/f'slot_{key}.npz'
    receipt_path = slot.parent/'receipt.json'
    frame = folder/'frames'/f'{step:06d}.jpg'
    note_frame = folder/'frames'/f'{note_step:06d}.jpg'
    receipt = verify_checkpoint(slot,source_group=sources.ORIGIN)
    frame_hash, actions_hash, receipt_hash = (sha256(path) for path in (frame,actions_path,receipt_path))
    slot_hash, clock = profile['slot_sha256'], terminal['simulation_time_s']
    approved_slot = dict(saved=True, step=step, sha256=slot_hash)
    source_check = report.get('source_check') or {}
    if (any(path.resolve() != path for path in (report_path,actions_path,terminal_path,frame,note_frame,receipt_path))
            or donor != profile['previous'] or profile['previous_terminal_step'] != step
            or profile['previous_terminal_sha256'] != slot_hash or (step == 0) != bool(profile.get('zero_motion_terminal'))
            or report.get('run_id') != donor or report.get('branch_lane') != lane
            or report.get('schema') != 'phyrc-atlas-paired-branch-v1' or report.get('activity') != 'closed'
            or report.get('status') != 'operator_feedback' or report.get('closure_reason') != 'r1_front_grasp_ccw_operator_feedback'
            or report.get('error') is not None or report.get('physical_started') is not True
            or report.get('acknowledged_steps') != step or report.get('acknowledged_simulation_time_s') != clock
            or report.get('terminal_slot') != approved_slot or report.get('actions_sha256') != actions_hash
            or report.get('source_group') != sources.ORIGIN or report.get('parent_source') != parent_relative
            or report.get('parent_source_sha256') != parent_hash or report.get('source_identity_sha256') != parent_hash
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'))
                != (parent['source_run'],parent['source_step'],parent['slot_sha256'])
            or parent.get('target_run') != donor or parent.get('branch_lane') != lane
            or parent.get('source_r1_front_grasp_base_entry') is not True
            or source_check.get('review_kind') != 'r1_front_grasp_ccw_native_restore'
            or source_check.get('native_restore_checked') is not True
            or source_check.get('verdict') != 'native_pose_and_jaws_match'):
        raise ValueError('The R1 lower-and-yaw start does not match the approved terminated front-grasp run')
    if (not 0 <= note_step <= step or note.get('id') != note_id or note.get('run_id') != donor
            or note.get('step') != note_step or note.get('phase') != 'suffix'
            or note.get('frame_sha256') != sha256(note_frame)
            or not datetime.fromisoformat(report['opened_utc']) <= datetime.fromisoformat(note['created_at'])
                <= datetime.fromisoformat(report['finished_utc'])
            or any(report['operator_plan_feedback'].get(name) != note.get(name)
                   for name in ('id','step','frame_sha256','observation'))
            or report.get('closure_evidence') != note.get('observation')):
        raise ValueError('The R1 terminal lacks its exact archived user stop')
    if (terminal.get('schema') != 'phyrc-atlas-terminal-slot-v1'
            or any(terminal.get(k) != v for k,v in approved_slot.items())
            or terminal.get('run_id') != donor or terminal.get('source_group') != sources.ORIGIN
            or terminal.get('physically_verified_end') is not False
            or terminal.get('slot_path') != slot.relative_to(out).as_posix()
            or terminal.get('receipt_sha256') != receipt_hash or terminal.get('frame_sha256') != frame_hash
            or receipt.get('run_id') != donor or receipt.get('key') != key
            or receipt.get('observation_step') != step or receipt.get('episode_tick') != step*12
            or receipt.get('simulation_time_s') != clock or receipt.get('world_time_s') != clock
            or receipt.get('slot_path') != practice.out_path(slot) or receipt.get('slot_sha256') != slot_hash):
        raise ValueError('The R1 terminal receipt differs from its pinned native checkpoint')
    _verify_released_r1_slot(slot,out/Path(parent['slot_path']).relative_to('/output'))
    pose, evidence = (_settled_pose(rollout,actions,report,step,clock) if step
                      else _zero_motion_pose(out,rollout,actions,report,parent,clock))
    if pose['gripper_close_command'] != [[True],[False]]:
        raise ValueError('The R1 terminal public pose lacks the original R0 hold or the open R1 jaw')
    inherited = {name: parent[name] for name in ('source_gate','source_r0_rear_geometry','wrist_levels',
                 'garment_entry_levels','forearm_positions','covered_white_stripes','last_draw_side')}
    return dict(schema=sources.SCHEMA, kind='recorded_terminal', operator_selected=True, terminal_continuity=True,
                physically_verified_end=False, original_fresh_evaluation=False, recheck_terminal_support=False,
                post_action_review_pending=False, target_run=target_run, branch_lane=lane, source_run=donor,
                source_group=sources.ORIGIN, source_step=step, slot_observation_step=step, source_display_step=step,
                display_step_offset=0, r0_autonomous_review=True, r0_crown_continue=True, r0_approach_and_lower=True,
                anchor_robot=0, source_guidance_phase=campaign.R1_VERTICAL_YELLOW_GRASP_PHASE,
                source_r1_vertical_yellow_grasp=True, source_r1_lower_then_yaw=True, reference_pose=pose,
                reference_review=source_check, simulation_time_s=clock, closure_reason=report['closure_reason'],
                source_frame=frame.relative_to(out).as_posix(), source_frame_sha256=frame_hash,
                slot_path=receipt['slot_path'], slot_sha256=slot_hash, slot_receipt_sha256=receipt_hash,
                terminal_record=terminal_path.relative_to(out).as_posix(), terminal_record_sha256=sha256(terminal_path),
                source_report_sha256=sha256(report_path), source_actions_sha256=actions_hash,
                parent_source=parent_relative, parent_source_sha256=parent_hash,
                source_operator_stop_note=note_id, source_operator_stop_note_sha256=sha256(note_path),
                **inherited, **evidence)


def validate(path, data):
    target = data.get('target_run')
    profile = campaign.R1_LOWER_THEN_YAW_SOURCES.get(target)
    out = practice.OUT
    if not profile or path != out/profile['path'] or descriptor(out,target) != data:
        raise ValueError('The R1 lower-and-yaw descriptor differs from its pinned native terminal')
    return data


def freeze(target_run):
    out = practice.OUT
    path = out/campaign.R1_LOWER_THEN_YAW_SOURCES[target_run]['path']
    if path.resolve() != path:
        raise ValueError('The R1 lower-and-yaw source requires its canonical path')
    path = sources.put_new(path, descriptor(out,target_run))
    if path.stat().st_mode & 0o222:
        path.chmod(0o440)
    return path
