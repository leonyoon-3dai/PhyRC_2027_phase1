"""Verify a selected R0 lift-only checkpoint for the next native motion."""

from pathlib import Path

import h5py
import numpy as np

from participant.ops import atlas_branch_campaign as campaign, atlas_branch_source as sources
from participant.ops import atlas_restore_practice as practice
from participant.ops.atlas_evidence_hash import sha256
from participant.ops.atlas_r0_back_lift_held import CADENCE, LOWER_ONLY_PHASE
from participant.ops.atlas_r0_back_r1_forward_source import _checkpoint_record
from participant.ops.atlas_r0_rear_orbit_restart_source import COUNTS, EXPECTED_GRIPS, RETAINED, _capture
from participant.ops.atlas_r1_counterclockwise_operator_source import _verify_stop, _verify_terminal
from participant.ops.atlas_recorded_terminal import _verify_released_r1_slot


def descriptor(out, donor, step, target, lane):
    return _descriptor(out, donor, step, target, lane, campaign.R0_ORBIT_LOWER_SOURCES[target],
                       dict(source_r0_rear_head_lift_back=True, source_r0_orbit_lower=True))


def local_backward_descriptor(out, donor, step, target, lane):
    return _descriptor(out, donor, step, target, lane, campaign.R0_LOCAL_BACKWARD_SOURCES[target],
                       dict(source_r0_local_backward=True))


def _descriptor(out, donor, step, target, lane, profile, motion_flags):
    if ((donor, step, lane) != (profile['donor'], profile['step'], profile['lane'])
            or donor != profile['previous'] or profile.get('periodic_source') is not True
            or profile.get('operator_selection_supersedes_stop_note') is not True):
        raise ValueError('Native motion requires its selected same-lane lift-only checkpoint')
    folder = out/'atlas-continuations'/donor
    report_path, actions_path = folder/'report.json', folder/'actions.json'
    report, actions = practice.read(report_path), practice.read(actions_path)
    total = report.get('acknowledged_steps')
    parent_relative = campaign.R0_LOWER_ONLY_SOURCES[donor]['path']
    parent_path = out/parent_relative
    parent = sources.read_source(parent_path)
    parent_hash, actions_hash = sha256(parent_path), sha256(actions_path)
    restore = report.get('source_check') or {}
    if (any(path.resolve() != path for path in (report_path, actions_path))
            or report.get('schema') != 'phyrc-atlas-paired-branch-v1' or report.get('run_id') != donor
            or report.get('branch_lane') != lane or report.get('source_group') != sources.ORIGIN
            or report.get('activity') != 'closed' or report.get('status') != 'operator_feedback'
            or report.get('closure_reason') != f'{LOWER_ONLY_PHASE}_operator_feedback'
            or report.get('error') is not None or report.get('physical_started') is not True
            or report.get('capture_qc') is not True or total != profile['previous_terminal_step'] or not 0 < step <= total
            or report.get('review_every_transitions') != CADENCE or report.get('save_review_slots') is not True
            or report.get(f'source_{LOWER_ONLY_PHASE}') is not True
            or report.get(f'{LOWER_ONLY_PHASE}_native_latch_counts') != COUNTS or report.get(RETAINED) is not True
            or report.get('parent_source') != parent_relative or report.get('actions_sha256') != actions_hash
            or report.get('parent_source_sha256') != parent_hash or report.get('source_identity_sha256') != parent_hash
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'),report.get('source_gate'))
                != (parent['source_run'],parent['source_step'],parent['slot_sha256'],parent['source_gate'])
            or (parent.get('target_run'),parent.get('branch_lane')) != (donor,lane)
            or parent.get(f'source_{LOWER_ONLY_PHASE}') is not True
            or restore.get('review_kind') != f'{LOWER_ONLY_PHASE}_native_restore'
            or restore.get('native_restore_checked') is not True or restore.get('verdict') != 'native_pose_and_jaws_match'
            or parent['source_r0_rear_geometry'] != report.get('r0_rear_geometry')):
        raise ValueError('Native motion requires the operator-stopped R0 lift-only run')
    note_path = _verify_stop(out, folder, report, profile, step, total)
    terminal_slot, terminal_path = _verify_terminal(out, folder, report, profile, total)
    review_steps = tuple(range(CADENCE, total+1, CADENCE))
    if tuple(item.get('step') for item in report['review_slots']) != review_steps or step not in review_steps:
        raise ValueError('Native motion requires the selected checkpoint and the complete native checkpoint history')
    checkpoints = {boundary:_checkpoint_record(out,donor,report,boundary) for boundary in review_steps}
    record, slot = checkpoints[step]
    if record['slot_sha256'] != profile['slot_sha256']:
        raise ValueError('Native motion differs from the pinned lift-only checkpoint')
    original_slot = out/Path(parent['slot_path']).relative_to('/output')
    for _, saved in checkpoints.values():
        _verify_released_r1_slot(saved, original_slot)
    _verify_released_r1_slot(terminal_slot, original_slot)
    rollout = folder/'rollout'
    qc = _capture(rollout, report, actions, checkpoints, total)
    with h5py.File(rollout/'policy.hdf5', 'r') as policy:
        observed = policy['data/demo_0/next_obs']
        pose = practice.recorded_pose({name:observed[name][step-1] for name in practice.POSE_FIELDS})
    if not np.array_equal(np.asarray(pose['gripper_close_command']).ravel(), EXPECTED_GRIPS):
        raise ValueError('Native motion requires the original R0 grasp and open, detached R1')
    frame = folder/'frames'/f'{step:06d}.jpg'
    inherited = {name:parent[name] for name in ('source_gate','source_r0_rear_geometry','wrist_levels',
                 'garment_entry_levels','forearm_positions','covered_white_stripes','last_draw_side')}
    return dict(schema=sources.SCHEMA, kind='recorded_terminal', periodic_source=True, operator_selected=True,
                terminal_continuity=False, physically_verified_end=False, original_fresh_evaluation=False,
                recheck_terminal_support=False, post_action_review_pending=False, target_run=target, branch_lane=lane,
                source_run=donor, source_group=sources.ORIGIN, source_step=step, slot_observation_step=step,
                source_display_step=step, display_step_offset=0, r0_autonomous_review=True, r0_crown_continue=True,
                r0_approach_and_lower=True, anchor_robot=0, source_guidance_phase=profile['phase'],
                source_r1_vertical_yellow_grasp=True, **motion_flags,
                reference_pose=pose, reference_review=restore, simulation_time_s=record['simulation_time_s'], review_slot=record,
                source_frame=frame.relative_to(out).as_posix(), source_frame_sha256=record['frame_sha256'],
                slot_path=practice.out_path(slot), slot_sha256=record['slot_sha256'], slot_receipt_sha256=record['receipt_sha256'],
                terminal_record=terminal_path.relative_to(out).as_posix(), terminal_record_sha256=sha256(terminal_path),
                source_report_sha256=sha256(report_path), source_actions_sha256=actions_hash,
                parent_source=parent_relative, parent_source_sha256=parent_hash,
                source_operator_stop_note=profile['operator_note_id'], source_operator_stop_note_sha256=sha256(note_path),
                source_validation_sha256=qc['validation_sha256'], source_policy_sha256=qc['policy_sha256'],
                source_audit_sha256=qc['audit_sha256'], **inherited)
