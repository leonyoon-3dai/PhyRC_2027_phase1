"""Verify the exact periodic R0 withdrawal-and-lowering boundary."""

from pathlib import Path

import h5py
import numpy as np

from participant.ops import atlas_branch_campaign as campaign, atlas_branch_source as sources
from participant.ops import atlas_restore_practice as practice
from participant.ops.atlas_overview_orbit import matching_projected_plan
from participant.ops.atlas_evidence_hash import sha256
from participant.ops.atlas_r0_back_lift_held import CADENCE, LOWER_PHASE, STEPS, lower_candidate
from participant.ops.atlas_r0_back_r1_forward_source import _checkpoint_record
from participant.ops.atlas_r1_counterclockwise_operator_source import _verify_stop, _verify_terminal
from participant.ops.atlas_reconstruct_front_orbit import capture_evidence
from participant.ops.atlas_recorded_terminal import _verify_released_r1_slot, matches_native_settle


COUNTS = [256, 0]
EXPECTED_GRIPS = (True, False)
RETAINED = 'r0_backward_lower_r0_retained_r1_released'


def _capture(rollout, report, actions, records, selected_step, total):
    qc = capture_evidence(rollout, total)
    scales = practice.read(rollout/'run_metadata.json')['public_interface']['action_scales']
    axis = report['r0_backward_lower_tracking']['backward_world_xy']
    with h5py.File(rollout/'policy.hdf5', 'r') as policy:
        episode = policy['data/demo_0']
        native, before, after = episode['actions'], episode['obs'], episode['next_obs']
        if (len(native) != total or after['simulation_time_s'][total-1,0] != report['acknowledged_simulation_time_s']
                or not np.array_equal(before['gripper_close_command'][0].ravel(), EXPECTED_GRIPS)):
            raise ValueError('Lift-only source differs from the recorded donor trajectory and initial jaws')
        settled = 0
        tracking = dict(backward_world_xy=axis, lift_at_limit=bool(before['controller_target'][0].reshape(2,9)[0,0] <= 1.e-6))
        for index, item in enumerate(actions):
            start, end, boundary = (item.get(k) for k in ('start_step','action_end_step','settled_step'))
            if (start != settled or end != start+STEPS or boundary != end+2 or boundary > total
                    or item.get('index') != index or item.get('operator_authorized') is not True
                    or item.get('phase') != LOWER_PHASE or item.get('neutral_steps') != 2
                    or not matches_native_settle(episode, item, start, end, boundary, expected_grips=EXPECTED_GRIPS)
                    or not np.array_equal(native[start:boundary], after['previous_action'][start:boundary])):
                raise ValueError('Lift-only source contains an unexpected donor action or pause')
            initial_target = before['controller_target'][start]
            final_target = after['controller_target'][boundary-1]
            action, plan = lower_candidate({'controller_target':initial_target}, tracking, scales)
            if (not matching_projected_plan(plan, item.get('decision'))
                    or not np.array_equal(np.asarray(item.get('applied_action'), dtype=native.dtype), action)):
                raise ValueError('Donor must continue its exact authorized R0-only rearward and lowering pulses')
            before_lift, after_lift = (float(value.reshape(2,9)[0,0]) for value in (initial_target, final_target))
            actual_lower_mm = 1000. * (before_lift - after_lift)
            tracking['lift_at_limit'] = (after_lift <= 1.e-6 or actual_lower_mm + .002 < plan['nominal_lower_mm']
                                         or plan['lift_at_limit'])
            if boundary in records and (item.get('review_slot') != records[boundary]
                                        or item.get('native_latch_counts') != COUNTS or item.get(RETAINED) is not True
                                        or after['simulation_time_s'][boundary-1,0] != records[boundary]['simulation_time_s']):
                raise ValueError('A donor pulse differs from its settled withdrawal-and-lowering checkpoint')
            settled = boundary
        if settled != total or selected_step not in records:
            raise ValueError('Lift-only source must identify the selected settled donor checkpoint')
        pose = practice.recorded_pose({name:after[name][selected_step-1] for name in practice.POSE_FIELDS})
    return pose, dict(source_validation_sha256=qc['validation_sha256'], source_policy_sha256=qc['policy_sha256'],
                      source_audit_sha256=qc['audit_sha256'])


def descriptor(out, donor, step, target, lane):
    profile = campaign.R0_LOWER_ONLY_SOURCES[target]
    if ((donor, step, lane) != (profile['donor'], profile['step'], profile['lane'])
            or donor != profile['previous'] or profile.get('periodic_source') is not True
            or profile.get('operator_selection_supersedes_stop_note') is not True):
        raise ValueError('Lift-only source requires the selected same-lane saved withdrawal-and-lowering checkpoint')
    folder = out/'atlas-continuations'/donor
    report_path, actions_path = folder/'report.json', folder/'actions.json'
    report, actions = practice.read(report_path), practice.read(actions_path)
    total = report.get('acknowledged_steps')
    parent_relative = campaign.R0_BACKWARD_LOWER_SOURCES[donor]['path']
    parent_path = out/parent_relative
    parent = sources.read_source(parent_path)
    parent_hash, actions_hash = sha256(parent_path), sha256(actions_path)
    restore = report.get('source_check') or {}
    if (any(path.resolve() != path for path in (report_path, actions_path))
            or report.get('schema') != 'phyrc-atlas-paired-branch-v1' or report.get('run_id') != donor
            or report.get('branch_lane') != lane or report.get('source_group') != sources.ORIGIN
            or report.get('activity') != 'closed' or report.get('status') != 'operator_feedback'
            or report.get('closure_reason') != 'r0_backward_lower_operator_feedback'
            or report.get('error') is not None or report.get('physical_started') is not True
            or report.get('capture_qc') is not True
            or total != profile['previous_terminal_step'] or not 0 < step <= total
            or report.get('review_every_transitions') != CADENCE or report.get('save_review_slots') is not True
            or report.get('source_r0_backward_lower') is not True
            or report.get('r0_backward_lower_native_latch_counts') != COUNTS or report.get(RETAINED) is not True
            or report.get('parent_source') != parent_relative or report.get('actions_sha256') != actions_hash
            or report.get('parent_source_sha256') != parent_hash or report.get('source_identity_sha256') != parent_hash
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'),report.get('source_gate'))
                != (parent['source_run'],parent['source_step'],parent['slot_sha256'],parent['source_gate'])
            or parent.get('target_run') != donor or parent.get('branch_lane') != lane
            or parent.get('source_r0_backward_lower') is not True
            or restore.get('review_kind') != 'r0_backward_lower_native_restore'
            or restore.get('native_restore_checked') is not True or restore.get('verdict') != 'native_pose_and_jaws_match'):
        raise ValueError('Lift-only source requires the closed R0 withdrawal-and-lowering run')
    note_path = _verify_stop(out, folder, report, profile, step, total)
    terminal_slot, terminal_path = _verify_terminal(out, folder, report, profile, total)
    review_steps = tuple(range(CADENCE, total+1, CADENCE))
    if tuple(item.get('step') for item in report['review_slots']) != review_steps or step not in review_steps:
        raise ValueError('Lift-only source requires the complete periodic donor checkpoints')
    checkpoints = {boundary:_checkpoint_record(out, donor, report, boundary) for boundary in review_steps}
    selected_record, selected_slot = checkpoints[step]
    if selected_record['slot_sha256'] != profile['slot_sha256']:
        raise ValueError('Lift-only source differs from its pinned periodic checkpoint')
    original_slot = out/Path(parent['slot_path']).relative_to('/output')
    for _, saved in checkpoints.values():
        _verify_released_r1_slot(saved, original_slot)
    _verify_released_r1_slot(terminal_slot, original_slot)
    records = {boundary:record for boundary,(record,_) in checkpoints.items()}
    pose, capture = _capture(folder/'rollout', report, actions, records, step, total)
    inherited = {name:parent[name] for name in ('source_gate','source_r0_rear_geometry','wrist_levels',
                 'garment_entry_levels','forearm_positions','covered_white_stripes','last_draw_side')}
    frame = folder/'frames'/f'{step:06d}.jpg'
    return dict(schema=sources.SCHEMA, kind='recorded_terminal', periodic_source=True, operator_selected=True,
                terminal_continuity=False, physically_verified_end=False, original_fresh_evaluation=False,
                recheck_terminal_support=False, post_action_review_pending=False, target_run=target, branch_lane=lane,
                source_run=donor, source_group=sources.ORIGIN, source_step=step, slot_observation_step=step,
                source_display_step=step, display_step_offset=0, r0_autonomous_review=True, r0_crown_continue=True,
                r0_approach_and_lower=True, anchor_robot=0, source_guidance_phase=profile['phase'],
                source_r1_vertical_yellow_grasp=True, source_r0_lower_only=True,
                reference_pose=pose, reference_review=restore, simulation_time_s=selected_record['simulation_time_s'],
                review_slot=selected_record, source_frame=frame.relative_to(out).as_posix(),
                source_frame_sha256=selected_record['frame_sha256'], slot_path=practice.out_path(selected_slot),
                slot_sha256=selected_record['slot_sha256'], slot_receipt_sha256=selected_record['receipt_sha256'],
                terminal_record=terminal_path.relative_to(out).as_posix(), terminal_record_sha256=sha256(terminal_path),
                source_report_sha256=sha256(report_path), source_actions_sha256=actions_hash,
                parent_source=parent_relative, parent_source_sha256=parent_hash,
                source_operator_stop_note=profile['operator_note_id'], source_operator_stop_note_sha256=sha256(note_path),
                **inherited, **capture)
