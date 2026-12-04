"""Freeze the native terminal for an operator-directed R1 base advance."""

from datetime import datetime
from pathlib import Path

from participant.collection.checkpoint import verify_checkpoint
from participant.ops import (
    atlas_branch_campaign as campaign, atlas_branch_source as sources, atlas_restore_practice as practice,
    atlas_visual_feedback as feedback,
)
from participant.ops.atlas_evidence_hash import sha256
from participant.ops.atlas_r1_lower_then_yaw_source import _settled_pose
from participant.ops.atlas_recorded_terminal import _verify_released_r1_slot


def descriptor(target_run):
    out = practice.OUT
    profile = campaign.R1_FORWARD_OPERATOR_SOURCES[target_run]
    donor, lane, step = (profile[key] for key in ('donor','lane','step'))
    if (donor != profile['previous'] or step <= 0 or profile['previous_terminal_step'] != step
            or profile['previous_terminal_sha256'] != profile['slot_sha256']):
        raise ValueError('R1 forward requires the selected positive terminal from the preceding lane run')
    parent_relative = campaign.R1_LOWER_THEN_YAW_SOURCES[donor]['path']
    parent_path = out/parent_relative
    parent = sources.read_source(parent_path)
    parent_hash = sha256(parent_path)
    folder = out/'atlas-continuations'/donor
    rollout = folder/'rollout'
    report_path, actions_path, terminal_path = (folder/name for name in ('report.json','actions.json','terminal-slot.json'))
    report, actions, terminal = (practice.read(path) for path in (report_path,actions_path,terminal_path))
    note_id, note_step = profile['operator_note_id'], profile['operator_note_step']
    note_path = out/feedback.BASE/note_id/'record.json'
    note = feedback.validate_record(note_path.parent)
    key = f'terminal-{step:06d}'
    slot = rollout/'checkpoints'/key/f'slot_{key}.npz'
    receipt_path = slot.parent/'receipt.json'
    frame = folder/'frames'/f'{step:06d}.jpg'
    note_frame = folder/'frames'/f'{note_step:06d}.jpg'
    receipt = verify_checkpoint(slot,source_group=sources.ORIGIN)
    frame_hash, actions_hash, receipt_hash = (sha256(path) for path in (frame,actions_path,receipt_path))
    slot_hash, clock = profile['slot_sha256'], terminal['simulation_time_s']
    approved_slot = dict(saved=True,step=step,sha256=slot_hash)
    source_check = report.get('source_check') or {}
    if (any(path.resolve() != path for path in (report_path,actions_path,terminal_path,frame,note_frame,receipt_path))
            or report.get('run_id') != donor or report.get('branch_lane') != lane
            or report.get('schema') != 'phyrc-atlas-paired-branch-v1' or report.get('activity') != 'closed'
            or report.get('status') != 'operator_feedback' or report.get('closure_reason') != 'r1_lower_then_yaw_operator_feedback'
            or report.get('error') is not None or report.get('physical_started') is not True
            or report.get('source_r1_lower_then_yaw') is not True
            or report.get('acknowledged_steps') != step or report.get('acknowledged_simulation_time_s') != clock
            or report.get('terminal_slot') != approved_slot or report.get('actions_sha256') != actions_hash
            or report.get('source_group') != sources.ORIGIN or report.get('parent_source') != parent_relative
            or report.get('parent_source_sha256') != parent_hash or report.get('source_identity_sha256') != parent_hash
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'))
                != (parent['source_run'],parent['source_step'],parent['slot_sha256'])
            or parent.get('target_run') != donor or parent.get('branch_lane') != lane
            or parent.get('source_r1_lower_then_yaw') is not True
            or source_check.get('review_kind') != 'r1_lower_then_yaw_native_restore'
            or source_check.get('native_restore_checked') is not True
            or source_check.get('verdict') != 'native_pose_and_jaws_match'):
        raise ValueError('R1 forward requires the operator-stopped R1 lowering and rotation run on this lane')
    if (not 0 <= note_step <= step or note.get('id') != note_id or note.get('run_id') != donor
            or note.get('step') != note_step or note.get('phase') != 'suffix'
            or note.get('frame_sha256') != sha256(note_frame)
            or not datetime.fromisoformat(report['opened_utc']) <= datetime.fromisoformat(note['created_at'])
                <= datetime.fromisoformat(report['finished_utc'])
            or any((report.get('operator_plan_feedback') or {}).get(name) != note.get(name)
                   for name in ('id','step','frame_sha256','observation'))
            or report.get('closure_evidence') != note.get('observation')):
        raise ValueError('The R1 forward source lacks its exact archived operator stop')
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
        raise ValueError('The R1 forward receipt differs from its selected native checkpoint')
    _verify_released_r1_slot(slot,out/Path(parent['slot_path']).relative_to('/output'))
    pose, evidence = _settled_pose(rollout,actions,report,step,clock)
    if pose['gripper_close_command'] != [[True],[False]]:
        raise ValueError('The R1 forward source lacks the original R0 hold and open R1 gripper')
    inherited = {name: parent[name] for name in ('source_gate','source_r0_rear_geometry','wrist_levels',
                 'garment_entry_levels','forearm_positions','covered_white_stripes','last_draw_side')}
    return dict(schema=sources.SCHEMA,kind='recorded_terminal',operator_selected=True,terminal_continuity=True,
                physically_verified_end=False,original_fresh_evaluation=False,recheck_terminal_support=False,
                post_action_review_pending=False,target_run=target_run,branch_lane=lane,source_run=donor,
                source_group=sources.ORIGIN,source_step=step,slot_observation_step=step,source_display_step=step,
                display_step_offset=0,r0_autonomous_review=True,r0_crown_continue=True,r0_approach_and_lower=True,
                anchor_robot=0,source_guidance_phase=profile['phase'],source_r1_vertical_yellow_grasp=True,
                source_r1_forward_operator=True,source_r1_forward_operator_lower=profile.get('r1_forward_operator_lower') is True,
                reference_pose=pose,reference_review=source_check,simulation_time_s=clock,
                closure_reason=report['closure_reason'],source_frame=frame.relative_to(out).as_posix(),
                source_frame_sha256=frame_hash,slot_path=receipt['slot_path'],slot_sha256=slot_hash,
                slot_receipt_sha256=receipt_hash,terminal_record=terminal_path.relative_to(out).as_posix(),
                terminal_record_sha256=sha256(terminal_path),source_report_sha256=sha256(report_path),
                source_actions_sha256=actions_hash,parent_source=parent_relative,parent_source_sha256=parent_hash,
                source_operator_stop_note=note_id,source_operator_stop_note_sha256=sha256(note_path),
                **inherited,**evidence)


def validate(path,data):
    target_run = data.get('target_run')
    profile = campaign.R1_FORWARD_OPERATOR_SOURCES.get(target_run)
    if not profile or path != practice.OUT/profile['path'] or descriptor(target_run) != data:
        raise ValueError('The R1 forward source differs from its pinned native terminal')
    return data


def freeze(target_run):
    path = practice.OUT/campaign.R1_FORWARD_OPERATOR_SOURCES[target_run]['path']
    if path.resolve() != path:
        raise ValueError('The R1 forward source requires its canonical path')
    path = sources.put_new(path,descriptor(target_run))
    if path.stat().st_mode & 0o222:
        path.chmod(0o440)
    return path
