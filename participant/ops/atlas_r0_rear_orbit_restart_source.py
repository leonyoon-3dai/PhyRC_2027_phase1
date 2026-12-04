"""Reuse the prior lift-only run's exact start after its operator-approved stop."""

from pathlib import Path

import h5py
import numpy as np

from participant.ops import atlas_branch_campaign as campaign, atlas_branch_source as sources
from participant.ops import atlas_restore_practice as practice
from participant.ops.atlas_overview_orbit import matching_projected_plan
from participant.ops.atlas_evidence_hash import sha256
from participant.ops.atlas_r0_back_lift_held import CADENCE, LOWER_ONLY_PHASE, STEPS, lower_candidate
from participant.ops.atlas_r0_back_r1_forward_source import _checkpoint_record
from participant.ops.atlas_r1_counterclockwise_operator_source import _verify_stop, _verify_terminal
from participant.ops.atlas_reconstruct_front_orbit import capture_evidence
from participant.ops.atlas_recorded_terminal import _verify_released_r1_slot, matches_native_settle


COUNTS = [256, 0]
EXPECTED_GRIPS = (True, False)
RETAINED = 'r0_lower_only_r0_retained_r1_released'


def _capture(rollout, report, actions, checkpoints, total):
    qc = capture_evidence(rollout, total)
    scales = practice.read(rollout/'run_metadata.json')['public_interface']['action_scales']
    with h5py.File(rollout/'policy.hdf5', 'r') as policy:
        episode = policy['data/demo_0']
        native, before, after = episode['actions'], episode['obs'], episode['next_obs']
        if (len(native) != total or after['simulation_time_s'][total-1,0] != report['acknowledged_simulation_time_s']
                or not np.array_equal(before['gripper_close_command'][0].ravel(), EXPECTED_GRIPS)):
            raise ValueError('Rear-orbit restart requires the exact recorded lowering trajectory')
        settled = 0
        tracking = dict(lift_at_limit=False)
        for index, item in enumerate(actions):
            start, end, boundary = (item.get(key) for key in ('start_step','action_end_step','settled_step'))
            if (start != settled or end != start+STEPS or boundary != end+2 or boundary > total
                    or item.get('index') != index or item.get('operator_authorized') is not True
                    or item.get('phase') != LOWER_ONLY_PHASE or item.get('neutral_steps') != 2
                    or not matches_native_settle(episode, item, start, end, boundary, expected_grips=EXPECTED_GRIPS)
                    or not np.array_equal(native[start:boundary], after['previous_action'][start:boundary])):
                raise ValueError('Rear-orbit restart recorded lowering action or settling differs')
            initial_target = before['controller_target'][start]
            final_target = after['controller_target'][boundary-1]
            action, plan = lower_candidate({'controller_target':initial_target}, tracking, scales, backward=False)
            if (not matching_projected_plan(plan, item.get('decision')) or action[0,3] >= 0.
                    or not np.array_equal(np.asarray(item.get('applied_action'), dtype=native.dtype), action)):
                raise ValueError('The preceding run must contain only its authorized R0 lowering pulses')
            before_lift, after_lift = (float(value.reshape(2,9)[0,0]) for value in (initial_target, final_target))
            actual_lower_mm = 1000. * (before_lift - after_lift)
            tracking['lift_at_limit'] = (after_lift <= 1.e-6 or actual_lower_mm + .002 < plan['nominal_lower_mm']
                                         or plan['lift_at_limit'])
            if boundary in checkpoints:
                record, _ = checkpoints[boundary]
                if (item.get('review_slot') != record or item.get('native_latch_counts') != COUNTS
                        or item.get(RETAINED) is not True or after['simulation_time_s'][boundary-1,0] != record['simulation_time_s']):
                    raise ValueError('A lowering pulse differs from its saved grasp checkpoint')
            settled = boundary
        if settled != total:
            raise ValueError('Rear-orbit restart requires a complete settled lowering capture')
    return qc


def lowering_start(out, donor, step, lane, profile):
    previous = profile['previous']
    parent_relative = profile['reused_path']
    if ((donor, step, lane) != (profile['donor'], profile['step'], profile['lane'])
            or previous != profile['reused_run'] or profile.get('periodic_source') is not True
            or campaign.R0_LOWER_ONLY_SOURCES[previous]['path'] != parent_relative):
        raise ValueError('Expected the exact original lowering start on its lane')
    parent_path = out/parent_relative
    parent = sources.read_source(parent_path)
    parent_hash = sha256(parent_path)
    if ((parent['source_run'], parent['source_step'], parent['slot_observation_step'], parent['target_run'], parent['branch_lane'])
            != (donor, step, step, previous, lane) or parent['slot_sha256'] != profile['slot_sha256']
            or parent.get('source_r0_lower_only') is not True or parent.get('periodic_source') is not True
            or np.asarray(parent['reference_pose']['gripper_close_command']).ravel().tolist() != list(EXPECTED_GRIPS)):
        raise ValueError('The original lowering descriptor does not identify the selected open-R1 start')
    return parent, parent_hash


def closed_lowering_evidence(out, lane, profile, parent, parent_hash, stop_profile):
    previous = profile['previous']
    parent_relative = profile['reused_path']
    folder = out/'atlas-continuations'/previous
    report_path, actions_path = folder/'report.json', folder/'actions.json'
    report, actions = practice.read(report_path), practice.read(actions_path)
    total = report.get('acknowledged_steps')
    restore = report.get('source_check') or {}
    if (any(path.resolve() != path for path in (report_path, actions_path))
            or report.get('schema') != 'phyrc-atlas-paired-branch-v1' or report.get('run_id') != previous
            or report.get('branch_lane') != lane or report.get('source_group') != sources.ORIGIN
            or report.get('activity') != 'closed' or report.get('status') != 'operator_feedback'
            or report.get('closure_reason') != 'r0_lower_only_operator_feedback'
            or report.get('error') is not None or report.get('physical_started') is not True
            or report.get('capture_qc') is not True or total != profile['previous_terminal_step'] or not total
            or report.get('review_every_transitions') != CADENCE or report.get('save_review_slots') is not True
            or report.get('source_r0_lower_only') is not True
            or report.get('r0_lower_only_native_latch_counts') != COUNTS or report.get(RETAINED) is not True
            or report.get('parent_source') != parent_relative or report.get('actions_sha256') != sha256(actions_path)
            or report.get('parent_source_sha256') != parent_hash or report.get('source_identity_sha256') != parent_hash
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'),report.get('source_gate'))
                != (parent['source_run'],parent['source_step'],parent['slot_sha256'],parent['source_gate'])
            or restore.get('review_kind') != 'r0_lower_only_native_restore'
            or restore.get('native_restore_checked') is not True or restore.get('verdict') != 'native_pose_and_jaws_match'):
        raise ValueError('Rear-orbit restart requires the operator-stopped lift-only run from that exact start')

    note_path = _verify_stop(out, folder, report, stop_profile, 0, total)
    terminal_slot, terminal_path = _verify_terminal(out, folder, report, profile, total)
    review_steps = tuple(range(CADENCE, total+1, CADENCE))
    if tuple(item.get('step') for item in report['review_slots']) != review_steps:
        raise ValueError('Rear-orbit restart requires verified grasp checkpoints throughout the preceding run')
    checkpoints = {boundary:_checkpoint_record(out, previous, report, boundary) for boundary in review_steps}
    original_slot = out/Path(parent['slot_path']).relative_to('/output')
    for _, saved in checkpoints.values():
        _verify_released_r1_slot(saved, original_slot)
    _verify_released_r1_slot(terminal_slot, original_slot)
    qc = _capture(folder/'rollout', report, actions, checkpoints, total)
    frame = folder/'frames'/f'{total:06d}.jpg'
    terminal_receipt = terminal_slot.parent/'receipt.json'
    evidence = {path.relative_to(out).as_posix():sha256(path) for path in
                (report_path, actions_path, terminal_path, terminal_slot, terminal_receipt, frame)}
    for name, key in (('validation.json','validation_sha256'),('policy.hdf5','policy_sha256'),('audit.hdf5','audit_sha256')):
        evidence[(folder/'rollout'/name).relative_to(out).as_posix()] = qc[key]
    return report, note_path, evidence, [item['applied_action'] for item in actions]


def descriptor(out, donor, step, target, lane):
    profile = campaign.R0_REAR_ORBIT_RESTART_SOURCES[target]
    if profile.get('operator_selection_supersedes_stop_note') is not True:
        raise ValueError('Rear-orbit restart requires the archive of the operator stop')
    parent_relative = profile['reused_path']
    previous = profile['previous']
    parent, parent_hash = lowering_start(out, donor, step, lane, profile)
    report, note_path, evidence, _ = closed_lowering_evidence(out, lane, profile, parent, parent_hash, profile)
    result = {key:value for key, value in parent.items() if key != 'source_r0_lower_only'}
    result.update(target_run=target, source_guidance_phase=profile['phase'], source_r0_rear_head_lift_back=True,
                  source_r0_rear_orbit_only=True, source_r0_rear_orbit_start_reuse=True,
                  parent_source=parent_relative, parent_source_sha256=parent_hash,
                  source_reused_start=parent_relative, source_reused_start_sha256=parent_hash,
                  source_operator_stop_note=profile['operator_note_id'], source_operator_stop_note_sha256=sha256(note_path),
                  post_action_review_pending=False, recheck_terminal_support=False,
                  source_prior_orbit_restart_stop=dict(run_id=previous, step=report['acknowledged_steps'],
                      operator_note_id=profile['operator_note_id'], evidence=evidence))
    return result
