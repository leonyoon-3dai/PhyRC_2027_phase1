"""Validate the held-grip periodic source for opposing local base motion."""

from pathlib import Path

import h5py
import numpy as np

from participant.ops import (
    atlas_branch, atlas_branch_campaign as campaign, atlas_branch_source as sources,
    atlas_restore_practice as practice, atlas_review_slot_source as periodic,
)
from participant.ops.atlas_evidence_hash import sha256
from participant.ops.atlas_r0_retract_held import native_attachments
from participant.ops.atlas_r1_counterclockwise_operator_source import _verify_stop, _verify_terminal
from participant.ops.atlas_r1_left_arm_view import CLOCKWISE_YAW_SLOW_SPEED
from participant.ops.atlas_recorded_terminal import matches_native_settle


def _checkpoint_record(out, donor, report, step):
    matches = [item for item in report.get('review_slots', ()) if item.get('step') == step]
    if len(matches) != 1:
        raise ValueError('The coordinated base motion requires one exact saved review boundary')
    record = matches[0]
    atlas_branch.review_slot_members(out, donor, sources.ORIGIN, record)
    folder = out/'atlas-continuations'/donor
    key = f'review-{step:06d}'
    return record, folder/f'rollout/checkpoints/{key}/slot_{key}.npz'


def _verify_capture(rollout, report, actions, record, grasp_record, counts, total):
    validation = rollout/'validation.json'
    qc = practice.read(validation)
    hashes = qc['sha256']
    policy, audit = rollout/'policy.hdf5', rollout/'audit.hdf5'
    if (any(path.resolve() != path for path in (validation, policy, audit))
            or report.get('capture_qc') is not True or qc.get('quality_passed') is not True
            or qc.get('total_transitions') != total or qc.get('validated_transitions') != total
            or any(sha256(path) != hashes.get(path.name) for path in (policy, audit))):
        raise ValueError('The coordinated base source requires a complete native capture')
    with h5py.File(policy, 'r') as capture:
        episode = capture['data/demo_0']
        native = episode['actions']
        obs, after = episode['obs'], episode['next_obs']
        if (len(native) != total
                or after['simulation_time_s'][total-1,0] != report['acknowledged_simulation_time_s']
                or not np.array_equal(obs['gripper_close_command'][0].ravel(), [True, False])):
            raise ValueError('The coordinated base source differs from the donor trajectory')
        settled = 0
        selected = None
        for index, item in enumerate(actions):
            closing = index == 0
            phase = 'close' if closing else 'yaw'
            command = np.zeros((2,9), dtype=native.dtype)
            command[1,8 if closing else 2] = 1. if closing else CLOCKWISE_YAW_SLOW_SPEED
            start, active_end, boundary = (item.get(key) for key in ('start_step','action_end_step','settled_step'))
            neutral = grasp_record['step'] - 2 if closing else 2
            if (start != settled or active_end != start + 2 or boundary != active_end + neutral or boundary > total
                    or item.get('index') != index or item.get('operator_authorized') is not True
                    or item.get('phase') != f'r1_counterclockwise_operator_{phase}'
                    or item.get('neutral_steps') != neutral
                    or not np.array_equal(np.asarray(item.get('applied_action'), dtype=native.dtype), command)
                    or not matches_native_settle(episode, item, start, active_end, boundary)):
                raise ValueError('The donor must close the R1 gripper, then rotate only its base counterclockwise')
            if closing and (item.get('review_slot') != grasp_record or item.get('native_latch_counts') != counts):
                raise ValueError('The donor yaw did not start after its verified two-grip checkpoint')
            if boundary == record['step']:
                selected = item
            settled = boundary
        if (settled != total or selected is None or selected.get('review_slot') != record
                or selected.get('native_latch_counts') != counts
                or after['simulation_time_s'][record['step']-1,0] != record['simulation_time_s']):
            raise ValueError('The chosen source is not the exact settled, two-grip donor review')
        pose = practice.recorded_pose({name: after[name][record['step']-1] for name in practice.POSE_FIELDS})
    return pose, dict(source_validation_sha256=sha256(validation), source_policy_sha256=hashes[policy.name],
                      source_audit_sha256=hashes[audit.name])


def descriptor(out, donor, step, target, lane):
    profile = campaign.R0_BACK_R1_FORWARD_SOURCES[target]
    if ((donor,step,lane) != (profile['donor'],profile['step'],profile['lane'])
            or donor != profile['previous'] or profile.get('periodic_source') is not True):
        raise ValueError('The coordinated base source differs from the selected lane and step')
    folder = out/'atlas-continuations'/donor
    report_path, actions_path = folder/'report.json', folder/'actions.json'
    report, actions = practice.read(report_path), practice.read(actions_path)
    total = report.get('acknowledged_steps')
    parent_relative = campaign.R1_COUNTERCLOCKWISE_OPERATOR_SOURCES[donor]['path']
    parent_path = out/parent_relative
    parent = sources.read_source(parent_path)
    parent_hash, actions_hash = sha256(parent_path), sha256(actions_path)
    restore = report.get('source_check') or {}
    grasp_step = report.get('r1_counterclockwise_operator_capture_step')
    counts = report.get('r1_counterclockwise_operator_native_latch_counts')
    if (any(path.resolve() != path for path in (report_path, actions_path))
            or report.get('schema') != 'phyrc-atlas-paired-branch-v1' or report.get('run_id') != donor
            or report.get('branch_lane') != lane or report.get('source_group') != sources.ORIGIN
            or report.get('activity') != 'closed' or report.get('status') != 'operator_feedback'
            or report.get('closure_reason') != 'r1_counterclockwise_operator_feedback'
            or report.get('error') is not None or report.get('physical_started') is not True
            or total != profile['previous_terminal_step']
            or not grasp_step == report.get('review_every_transitions') == 40 or not grasp_step < step <= total
            or report.get('save_review_slots') is not True
            or report.get('source_r1_counterclockwise_operator') is not True
            or report.get('r1_counterclockwise_operator_capture_verified') is not True
            or report.get('r1_counterclockwise_operator_r0_original_attachment_retained') is not True
            or counts != [256, 256]
            or report.get('actions_sha256') != actions_hash
            or report.get('parent_source') != parent_relative or report.get('parent_source_sha256') != parent_hash
            or report.get('source_identity_sha256') != parent_hash
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'),report.get('source_gate'))
                != (parent['source_run'],parent['source_step'],parent['slot_sha256'],parent['source_gate'])
            or parent.get('target_run') != donor or parent.get('branch_lane') != lane
            or parent.get('source_r1_counterclockwise_operator') is not True
            or restore.get('review_kind') != 'r1_counterclockwise_operator_native_restore'
            or restore.get('native_restore_checked') is not True
            or restore.get('verdict') != 'native_pose_and_jaws_match'):
        raise ValueError('The coordinated base source requires the stopped R1 counterclockwise run with both grasps')
    note_path = _verify_stop(out, folder, report, profile, step, total)
    terminal_slot, terminal_path = _verify_terminal(out, folder, report, profile, total)
    record, selected_slot = _checkpoint_record(out, donor, report, step)
    grasp_record, grasp_slot = _checkpoint_record(out, donor, report, grasp_step)
    if record.get('slot_sha256') != profile['slot_sha256']:
        raise ValueError('The coordinated base source differs from the pinned periodic slot')
    original, _, retained = native_attachments(out/Path(parent['slot_path']).relative_to('/output'))
    with np.load(grasp_slot, allow_pickle=False) as grasp:
        if not retained or not np.array_equal(grasp['r0_grab_idx'], original):
            raise ValueError('The donor did not retain the original R0 hold while closing R1')
    for saved in (grasp_slot, selected_slot, terminal_slot):
        periodic.verify_r1_holding_attachments(saved, grasp_slot, counts)
    pose, capture = _verify_capture(folder/'rollout', report, actions, record, grasp_record, counts, total)
    inherited = {name: parent[name] for name in ('source_gate','source_r0_rear_geometry','wrist_levels',
                 'garment_entry_levels','forearm_positions','covered_white_stripes','last_draw_side')}
    frame = folder/'frames'/f'{step:06d}.jpg'
    return dict(schema=sources.SCHEMA, kind='recorded_terminal', periodic_source=True, operator_selected=True,
                terminal_continuity=False, physically_verified_end=False, original_fresh_evaluation=False,
                recheck_terminal_support=False, post_action_review_pending=False, target_run=target, branch_lane=lane,
                source_run=donor, source_group=sources.ORIGIN, source_step=step, slot_observation_step=step,
                source_display_step=step, display_step_offset=0, r0_autonomous_review=True, r0_crown_continue=True,
                r0_approach_and_lower=True, anchor_robot=0, source_guidance_phase=profile['phase'],
                source_r1_vertical_yellow_grasp=True, source_r0_back_r1_forward=True,
                reference_pose=pose, reference_review=restore, simulation_time_s=record['simulation_time_s'],
                review_slot=record, source_frame=frame.relative_to(out).as_posix(),
                source_frame_sha256=record['frame_sha256'], slot_path=practice.out_path(selected_slot),
                slot_sha256=record['slot_sha256'], slot_receipt_sha256=record['receipt_sha256'],
                terminal_record=terminal_path.relative_to(out).as_posix(), terminal_record_sha256=sha256(terminal_path),
                source_report_sha256=sha256(report_path), source_actions_sha256=actions_hash,
                parent_source=parent_relative, parent_source_sha256=parent_hash,
                source_operator_stop_note=profile['operator_note_id'], source_operator_stop_note_sha256=sha256(note_path),
                **inherited, **capture)
