"""Validate a saved open-R1 boundary before changing R0's rear motion."""

from datetime import datetime
from pathlib import Path

import h5py
import numpy as np

from participant.ops import atlas_branch_campaign as campaign, atlas_branch_source as sources
from participant.ops import atlas_restore_practice as practice, atlas_visual_feedback as feedback
from participant.ops.atlas_evidence_hash import sha256
from participant.ops.atlas_r0_back_r1_forward_source import _checkpoint_record
from participant.ops.atlas_r1_counterclockwise_operator_source import _verify_stop, _verify_terminal
from participant.ops.atlas_reconstruct_front_orbit import capture_evidence
from participant.ops.atlas_recorded_terminal import _verify_released_r1_slot, matches_native_settle
from participant.ops.atlas_shared_forward_held import BACK, CADENCE, OPEN, RELEASE_SETTLE, SPEED, STEPS


RELEASE_BOUNDARY = STEPS + RELEASE_SETTLE
COUNTS = [256, 0]
EXPECTED_GRIPS = (True, False)


def _capture(rollout, report, actions, records, selected_step, total):
    qc = capture_evidence(rollout, total)
    with h5py.File(rollout/'policy.hdf5', 'r') as policy:
        episode = policy['data/demo_0']
        native, after = episode['actions'], episode['next_obs']
        if (len(native) != total or after['simulation_time_s'][total-1,0] != report['acknowledged_simulation_time_s']
                or not np.all(episode['obs/gripper_close_command'][0])):
            raise ValueError('R0 backward lowering requires the recorded donor start and exact ending clock')
        settled = 0
        for index, item in enumerate(actions):
            opening = index == 0
            command = np.zeros((2,9), dtype=native.dtype)
            if opening:
                command[1,8] = -1.
            else:
                command[0,0] = -SPEED
            phase, neutral = (OPEN, RELEASE_SETTLE) if opening else (BACK, 2)
            start, end, boundary = (item.get(k) for k in ('start_step','action_end_step','settled_step'))
            if (start != settled or end != start+STEPS or boundary != end+neutral or boundary > total
                    or item.get('index') != index or item.get('operator_authorized') is not True
                    or item.get('phase') != phase or item.get('neutral_steps') != neutral
                    or not np.array_equal(np.asarray(item.get('applied_action'), dtype=native.dtype), command)
                    or not matches_native_settle(episode, item, start, end, boundary, expected_grips=EXPECTED_GRIPS)
                    or not np.array_equal(native[start:boundary], after['previous_action'][start:boundary])):
                raise ValueError('The donor must open R1 once, then move only R0 backward')
            if boundary in records and (item.get('review_slot') != records[boundary]
                                        or item.get('native_latch_counts') != COUNTS
                                        or item.get('original_native_attachments_retained') != [True,False]
                                        or after['simulation_time_s'][boundary-1,0] != records[boundary]['simulation_time_s']):
                raise ValueError('A donor controller boundary differs from its saved open-R1 checkpoint')
            settled = boundary
        if settled != total or selected_step not in records:
            raise ValueError('The selected checkpoint is not the recorded settled R0-only withdrawal boundary')
        pose = practice.recorded_pose({name:after[name][selected_step-1] for name in practice.POSE_FIELDS})
    return pose, dict(source_validation_sha256=qc['validation_sha256'], source_policy_sha256=qc['policy_sha256'],
                      source_audit_sha256=qc['audit_sha256'])


def _selection(out, report, profile, frame, record):
    identifier = profile['operator_note_id']
    path = out/feedback.BASE/identifier
    note = feedback.validate_record(path)
    if (note.get('id') != identifier or note.get('run_id') != profile['donor'] or note.get('phase') != 'suffix'
            or note.get('step') != profile['operator_note_step'] or note.get('step') != record['step']
            or note.get('frame_sha256') != record['frame_sha256'] or sha256(frame) != record['frame_sha256']
            or datetime.fromisoformat(note['created_at']) < datetime.fromisoformat(report['finished_utc'])):
        raise ValueError('R0 backward lowering requires the exact archived post-stop frame selection')
    return dict(source_operator_visual_selection=identifier, source_operator_visual_selection_sha256=sha256(path/'record.json'))


def descriptor(out, donor, step, target, lane):
    profile = campaign.R0_BACKWARD_LOWER_SOURCES[target]
    if ((donor, step, lane) != (profile['donor'], profile['step'], profile['lane'])
            or donor != profile['previous'] or profile.get('periodic_source') is not True):
        raise ValueError('R0 backward lowering requires the selected same-lane periodic checkpoint')
    folder = out/'atlas-continuations'/donor
    report_path, actions_path = folder/'report.json', folder/'actions.json'
    report, actions = practice.read(report_path), practice.read(actions_path)
    total = report.get('acknowledged_steps')
    parent_relative = campaign.R1_RELEASE_R0_BACK_SOURCES[donor]['path']
    parent_path = out/parent_relative
    parent = sources.read_source(parent_path)
    parent_hash, actions_hash = sha256(parent_path), sha256(actions_path)
    restore = report.get('source_check') or {}
    previous_feedback = profile.get('previous_feedback_note_id')
    operator_stop = bool(previous_feedback)
    expected_status = 'operator_feedback' if operator_stop else 'uncertain'
    closure_reason = profile.get('previous_closure_reason', 'r1_release_r0_back_operator_feedback')
    if (any(path.resolve() != path for path in (report_path, actions_path))
            or report.get('schema') != 'phyrc-atlas-paired-branch-v1' or report.get('run_id') != donor
            or report.get('branch_lane') != lane or report.get('source_group') != sources.ORIGIN
            or report.get('activity') != 'closed' or report.get('status') != expected_status
            or (not operator_stop and report.get('operator_plan_feedback') is not None)
            or report.get('closure_reason') != closure_reason
            or ('previous_closure_evidence' in profile
                and report.get('closure_evidence') != profile['previous_closure_evidence'])
            or report.get('error') is not None or report.get('physical_started') is not True
            or report.get('capture_qc') is not True
            or total != profile['previous_terminal_step'] or not RELEASE_BOUNDARY < step <= total
            or report.get('review_every_transitions') != CADENCE or report.get('save_review_slots') is not True
            or report.get('source_r1_release_r0_back') is not True
            or report.get('r1_release_r0_back_release_verified_step') != RELEASE_BOUNDARY
            or report.get('r1_release_r0_back_native_latch_counts') != COUNTS
            or report.get('r1_release_r0_back_r1_native_detached') is not True
            or report.get('r1_release_r0_back_original_attachments_retained') != [True,False]
            or report.get('actions_sha256') != actions_hash
            or report.get('parent_source') != parent_relative or report.get('parent_source_sha256') != parent_hash
            or report.get('source_identity_sha256') != parent_hash
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'),report.get('source_gate'))
                != (parent['source_run'],parent['source_step'],parent['slot_sha256'],parent['source_gate'])
            or parent.get('target_run') != donor or parent.get('branch_lane') != lane
            or parent.get('source_r1_release_r0_back') is not True
            or restore.get('review_kind') != 'r1_release_r0_back_native_restore'
            or restore.get('native_restore_checked') is not True or restore.get('verdict') != 'native_pose_and_jaws_match'):
        raise ValueError('R0 backward lowering requires the closed withdrawal with its approved native stop')
    terminal_slot, terminal_path = _verify_terminal(out, folder, report, profile, total)
    if operator_stop:
        stop = report['operator_plan_feedback']
        _verify_stop(out, folder, report,
                     dict(operator_note_id=previous_feedback, operator_note_step=stop['step']), step, total)
    review_steps = (RELEASE_BOUNDARY, *range(CADENCE, total+1, CADENCE))
    if tuple(item.get('step') for item in report['review_slots']) != review_steps:
        raise ValueError('R0 backward lowering requires every saved withdrawal boundary')
    checkpoints = {boundary:_checkpoint_record(out, donor, report, boundary) for boundary in review_steps}
    selected_record, selected_slot = checkpoints[step]
    if selected_record['slot_sha256'] != profile['slot_sha256']:
        raise ValueError('R0 backward lowering differs from the pinned periodic checkpoint')
    original_slot = out/Path(parent['slot_path']).relative_to('/output')
    for _, saved in checkpoints.values():
        _verify_released_r1_slot(saved, original_slot)
    _verify_released_r1_slot(terminal_slot, original_slot)
    records = {boundary:record for boundary,(record,_) in checkpoints.items()}
    pose, capture = _capture(folder/'rollout', report, actions, records, step, total)
    inherited = {name:parent[name] for name in ('source_gate','source_r0_rear_geometry','wrist_levels',
                 'garment_entry_levels','forearm_positions','covered_white_stripes','last_draw_side')}
    frame = folder/'frames'/f'{step:06d}.jpg'
    selection = _selection(out, report, profile, frame, selected_record)
    return dict(schema=sources.SCHEMA, kind='recorded_terminal', periodic_source=True, operator_selected=True,
                terminal_continuity=False, physically_verified_end=False, original_fresh_evaluation=False,
                recheck_terminal_support=False, post_action_review_pending=False, target_run=target, branch_lane=lane,
                source_run=donor, source_group=sources.ORIGIN, source_step=step, slot_observation_step=step,
                source_display_step=step, display_step_offset=0, r0_autonomous_review=True, r0_crown_continue=True,
                r0_approach_and_lower=True, anchor_robot=0, source_guidance_phase=profile['phase'],
                source_r1_vertical_yellow_grasp=True, source_r0_backward_lower=True,
                reference_pose=pose, reference_review=restore, simulation_time_s=selected_record['simulation_time_s'],
                review_slot=selected_record, source_frame=frame.relative_to(out).as_posix(),
                source_frame_sha256=selected_record['frame_sha256'], slot_path=practice.out_path(selected_slot),
                slot_sha256=selected_record['slot_sha256'], slot_receipt_sha256=selected_record['receipt_sha256'],
                terminal_record=terminal_path.relative_to(out).as_posix(), terminal_record_sha256=sha256(terminal_path),
                source_report_sha256=sha256(report_path), source_actions_sha256=actions_hash,
                parent_source=parent_relative, parent_source_sha256=parent_hash,
                **selection, **inherited, **capture)
