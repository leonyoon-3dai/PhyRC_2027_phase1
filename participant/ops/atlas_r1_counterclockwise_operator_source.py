"""Validate the operator-selected periodic slot before changing the R1 motion."""

from datetime import datetime
from pathlib import Path

import h5py
import numpy as np

from participant.collection.checkpoint import verify_checkpoint
from participant.ops import (
    atlas_branch, atlas_branch_campaign as campaign, atlas_branch_source as sources,
    atlas_restore_practice as practice, atlas_visual_feedback as feedback,
)
from participant.ops.atlas_evidence_hash import sha256
from participant.ops.atlas_r1_lower_then_yaw_source import _settled_pose
from participant.ops.atlas_recorded_terminal import _verify_released_r1_slot


def _verify_stop(out, folder, report, profile, step, total):
    donor = folder.name
    note_id, note_step = profile['operator_note_id'], profile['operator_note_step']
    note_path = out/feedback.BASE/note_id/'record.json'
    note = feedback.validate_record(note_path.parent)
    note_frame = folder/'frames'/f'{note_step:06d}.jpg'
    stop = report.get('operator_plan_feedback') or {}
    if (not step <= note_step <= total
            or note.get('id') != note_id or note.get('step') != note_step
            or note.get('run_id') != donor or note.get('phase') != 'suffix'
            or note_frame.resolve() != note_frame or note.get('frame_sha256') != sha256(note_frame)
            or not datetime.fromisoformat(report['opened_utc']) <= datetime.fromisoformat(note['created_at'])
                <= datetime.fromisoformat(report['finished_utc'])
            or any(stop.get(name) != note.get(name) for name in ('id','step','frame_sha256','observation'))
            or report.get('closure_evidence') != note.get('observation')):
        raise ValueError('R1 counterclockwise source requires the archived selection of the earlier slot')
    return note_path


def _verify_terminal(out, folder, report, profile, total):
    terminal_path = folder/'terminal-slot.json'
    key = f'terminal-{total:06d}'
    slot = folder/'rollout/checkpoints'/key/f'slot_{key}.npz'
    receipt_path = slot.parent/'receipt.json'
    frame = folder/'frames'/f'{total:06d}.jpg'
    terminal = practice.read(terminal_path)
    receipt = verify_checkpoint(slot, source_group=sources.ORIGIN)
    clock = report.get('acknowledged_simulation_time_s')
    approved = dict(saved=True, step=total, sha256=profile['previous_terminal_sha256'])
    if (any(path.resolve() != path for path in (terminal_path, receipt_path, frame))
            or report.get('terminal_slot') != approved
            or any(terminal.get(name) != value for name,value in approved.items())
            or terminal.get('schema') != 'phyrc-atlas-terminal-slot-v1'
            or terminal.get('run_id') != folder.name or terminal.get('source_group') != sources.ORIGIN
            or terminal.get('physically_verified_end') is not False or terminal.get('simulation_time_s') != clock
            or terminal.get('slot_path') != slot.relative_to(out).as_posix()
            or terminal.get('receipt_sha256') != sha256(receipt_path)
            or terminal.get('frame_sha256') != sha256(frame)
            or receipt.get('run_id') != folder.name or receipt.get('key') != key
            or receipt.get('observation_step') != total or receipt.get('episode_tick') != total*12
            or receipt.get('slot_sha256') != approved['sha256']
            or receipt.get('slot_path') != practice.out_path(slot)
            or receipt.get('simulation_time_s') != clock or receipt.get('world_time_s') != clock):
        raise ValueError('R1 counterclockwise source requires the exact native donor terminal')
    return slot, terminal_path


def _verify_forward_actions(actions, record, lower_first):
    boundary = None
    for item in actions:
        lowering = lower_first and item.get('start_step') == 0
        stage = 'lower' if lowering else 'forward'
        command = np.asarray(item.get('applied_action'))
        axis = 3 if lowering else 0
        if (item.get('phase') != f'r1_forward_operator_{stage}' or item.get('operator_authorized') is not True
                or command.shape != (2,9) or np.argwhere(command != 0).tolist() != [[1,axis]]
                or not 0 < (-1 if lowering else 1) * command[1,axis] <= 1
                or item['action_end_step'] != item['start_step'] + 2
                or item.get('neutral_steps') != 2 or item['settled_step'] != item['action_end_step'] + 2):
            raise ValueError('R1 counterclockwise source has a different preceding forward motion')
        if item['settled_step'] == record['step']:
            boundary = item
    if (boundary is None or boundary.get('review_slot') != record
            or boundary.get('native_latch_counts') != [256,0]
            or boundary.get('r1_forward_operator_r0_retained_r1_released') is not True):
        raise ValueError('R1 counterclockwise source must match the settled review and original grasp')


def descriptor(out, donor, step, target, lane):
    profile = campaign.R1_COUNTERCLOCKWISE_OPERATOR_SOURCES[target]
    if ((donor,step,lane) != (profile['donor'],profile['step'],profile['lane'])
            or donor != profile['previous'] or not profile.get('periodic_source')):
        raise ValueError('R1 counterclockwise source differs from the selected lane and periodic step')
    folder = out/'atlas-continuations'/donor
    rollout = folder/'rollout'
    report_path, actions_path = (folder/name for name in ('report.json','actions.json'))
    report, actions = (practice.read(path) for path in (report_path,actions_path))
    total = report.get('acknowledged_steps')
    parent_profile = campaign.R1_FORWARD_OPERATOR_SOURCES[donor]
    parent_relative = parent_profile['path']
    parent_path = out/parent_relative
    parent = sources.read_source(parent_path)
    parent_hash, actions_hash = sha256(parent_path), sha256(actions_path)
    lower_first = parent_profile.get('r1_forward_operator_lower') is True
    restore = report.get('source_check') or {}
    if (any(path.resolve() != path for path in (report_path,actions_path))
            or report.get('schema') != 'phyrc-atlas-paired-branch-v1' or report.get('run_id') != donor
            or report.get('branch_lane') != lane or report.get('source_group') != sources.ORIGIN
            or report.get('activity') != 'closed' or report.get('status') != 'operator_feedback'
            or report.get('closure_reason') != 'r1_forward_operator_feedback'
            or report.get('error') is not None or report.get('physical_started') is not True
            or total != profile['previous_terminal_step'] or not step <= total
            or report.get('review_every_transitions') != 40 or report.get('save_review_slots') is not True
            or report.get('source_r1_forward_operator') is not True
            or report.get('source_r1_forward_operator_lower') is not lower_first
            or report.get('actions_sha256') != actions_hash or report.get('parent_source') != parent_relative
            or report.get('parent_source_sha256') != parent_hash or report.get('source_identity_sha256') != parent_hash
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'),report.get('source_gate'))
                != (parent['source_run'],parent['source_step'],parent['slot_sha256'],parent['source_gate'])
            or parent.get('target_run') != donor or parent.get('branch_lane') != lane
            or parent.get('source_r1_forward_operator') is not True
            or restore.get('review_kind') != 'r1_forward_operator_native_restore'
            or restore.get('native_restore_checked') is not True
            or restore.get('verdict') != 'native_pose_and_jaws_match'):
        raise ValueError('R1 counterclockwise source must follow the closed operator-directed forward run')
    note_path = _verify_stop(out, folder, report, profile, step, total)
    terminal_slot, terminal_path = _verify_terminal(out, folder, report, profile, total)
    records = [item for item in report.get('review_slots', ()) if item.get('step') == step]
    if len(records) != 1 or records[0].get('slot_sha256') != profile['slot_sha256']:
        raise ValueError('R1 counterclockwise source lacks its pinned periodic checkpoint')
    record = records[0]
    atlas_branch.review_slot_members(out, donor, sources.ORIGIN, record)
    key = f'review-{step:06d}'
    slot = rollout/'checkpoints'/key/f'slot_{key}.npz'
    frame = folder/'frames'/f'{step:06d}.jpg'
    original_slot = out/Path(parent['slot_path']).relative_to('/output')
    _verify_released_r1_slot(slot, original_slot)
    _verify_released_r1_slot(terminal_slot, original_slot)
    _, capture = _settled_pose(rollout, actions, report, total, report['acknowledged_simulation_time_s'])
    _verify_forward_actions(actions, record, lower_first)
    clock = record['simulation_time_s']
    with h5py.File(rollout/'policy.hdf5', 'r') as data:
        obs = data['data/demo_0/next_obs']
        if obs['simulation_time_s'][step-1,0] != clock:
            raise ValueError('R1 counterclockwise checkpoint clock differs from the policy capture')
        pose = practice.recorded_pose({name: obs[name][step-1] for name in practice.POSE_FIELDS})
    inherited = {name: parent[name] for name in ('source_gate','source_r0_rear_geometry','wrist_levels',
                 'garment_entry_levels','forearm_positions','covered_white_stripes','last_draw_side')}
    return dict(schema=sources.SCHEMA, kind='recorded_terminal', periodic_source=True, operator_selected=True,
                terminal_continuity=False, physically_verified_end=False, original_fresh_evaluation=False,
                recheck_terminal_support=False, post_action_review_pending=False, target_run=target, branch_lane=lane,
                source_run=donor, source_group=sources.ORIGIN, source_step=step, slot_observation_step=step,
                source_display_step=step, display_step_offset=0, r0_autonomous_review=True, r0_crown_continue=True,
                r0_approach_and_lower=True, anchor_robot=0, source_guidance_phase=profile['phase'],
                source_r1_vertical_yellow_grasp=True,source_r1_counterclockwise_operator=True,
                reference_pose=pose, reference_review=restore, simulation_time_s=clock, review_slot=record,
                source_frame=frame.relative_to(out).as_posix(), source_frame_sha256=record['frame_sha256'],
                slot_path=practice.out_path(slot), slot_sha256=record['slot_sha256'],
                slot_receipt_sha256=record['receipt_sha256'], terminal_record=terminal_path.relative_to(out).as_posix(),
                terminal_record_sha256=sha256(terminal_path), source_report_sha256=sha256(report_path),
                source_actions_sha256=actions_hash, parent_source=parent_relative, parent_source_sha256=parent_hash,
                source_operator_stop_note=profile['operator_note_id'], source_operator_stop_note_sha256=sha256(note_path),
                **inherited, **capture)
