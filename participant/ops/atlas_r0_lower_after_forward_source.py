"""Verify a saved R0 local translation boundary selected for lift-only lowering."""

from datetime import datetime
from pathlib import Path

import h5py
import numpy as np

from participant.ops import atlas_branch_campaign as campaign, atlas_branch_source as sources
from participant.ops import atlas_restore_practice as practice, atlas_visual_feedback as feedback
from participant.ops.atlas_overview_orbit import matching_projected_plan
from participant.ops.atlas_evidence_hash import sha256
from participant.ops.atlas_r0_back_lift_held import (
    CADENCE, LOCAL_BACKWARD_PHASE, SLOW_FORWARD_PHASE, STEPS, local_base_candidate, start,
)
from participant.ops.atlas_r0_back_r1_forward_source import _checkpoint_record
from participant.ops.atlas_r1_counterclockwise_operator_source import _verify_stop, _verify_terminal
from participant.ops.atlas_r1_front_orbit import _fixed_targets
from participant.ops.atlas_reconstruct_front_orbit import capture_evidence
from participant.ops.atlas_recorded_terminal import _verify_released_r1_slot, matches_native_settle


COUNTS = [256, 0]
GRIPS = (True, False)


def _capture(rollout, report, actions, records, step, total, *, backward):
    phase = LOCAL_BACKWARD_PHASE if backward else SLOW_FORWARD_PHASE
    retained = f'{phase}_r0_retained_r1_released'
    qc = capture_evidence(rollout, total)
    scales = practice.read(rollout/'run_metadata.json')['public_interface']['action_scales']
    with h5py.File(rollout/'policy.hdf5', 'r') as policy:
        episode = policy['data/demo_0']
        native, before, after = episode['actions'], episode['obs'], episode['next_obs']
        if (len(native) != total or after['simulation_time_s'][total-1,0] != report['acknowledged_simulation_time_s']
                or not np.array_equal(before['gripper_close_command'][0].ravel(), GRIPS)):
            raise ValueError('Lift-only source differs from the recorded donor trajectory and initial grips')
        initial = {name:before[name][0] for name in (*practice.POSE_FIELDS,'joint_position','controller_target')}
        tracking = start(initial, base_local=True)
        if not matching_projected_plan(
                {'backward_world_xy': tracking['backward_world_xy']},
                {'backward_world_xy': report[f'{phase}_tracking']['backward_world_xy']}):
            raise ValueError('Donor direction differs from its recorded initial base heading')
        command, plan = local_base_candidate(tracking, scales, backward=backward)
        settled = 0
        for index, item in enumerate(actions):
            begin, end, boundary = (item.get(key) for key in ('start_step','action_end_step','settled_step'))
            if (begin != settled or end != begin+STEPS or boundary != end+2 or boundary > total
                    or item.get('index') != index or item.get('operator_authorized') is not True
                    or item.get('phase') != phase or item.get('neutral_steps') != 2
                    or not matching_projected_plan(plan, item.get('decision'))
                    or not np.array_equal(np.asarray(item.get('applied_action'),dtype=native.dtype),command)
                    or not matches_native_settle(episode,item,begin,end,boundary,expected_grips=GRIPS)
                    or not np.array_equal(native[begin:boundary],after['previous_action'][begin:boundary])):
                raise ValueError('Donor must retain the exact authorized R0-only local base action')
            if backward:
                targets = _fixed_targets({'controller_target':after['controller_target'][boundary-1]})
                if (not np.allclose(targets, tracking['fixed_targets'], rtol=0., atol=1.e-5)
                        or (item.get('measured_motion') or {}).get('r0_pulse_backward_mm', 0.) <= 0.):
                    raise ValueError('Donor backward pulse did not preserve arm targets and advance along the approved direction')
            if boundary in records and (item.get('review_slot') != records[boundary]
                                        or item.get('native_latch_counts') != COUNTS or item.get(retained) is not True
                                        or after['simulation_time_s'][boundary-1,0] != records[boundary]['simulation_time_s']):
                raise ValueError('Donor action differs from its settled local base checkpoint')
            settled = boundary
        if settled != total or (step != total and step not in records):
            raise ValueError('Lift-only source must identify the selected settled donor checkpoint')
        pose = practice.recorded_pose({name:after[name][step-1] for name in practice.POSE_FIELDS})
    return pose, dict(source_validation_sha256=qc['validation_sha256'],source_policy_sha256=qc['policy_sha256'],
                      source_audit_sha256=qc['audit_sha256'])


def _operator_evidence(out, folder, report, profile, step, total, record, *, distinct_selection, terminal_source):
    if not distinct_selection:
        stop = _verify_stop(out, folder, report, profile, 1 if terminal_source else step, total)
        return dict(source_operator_stop_note=profile['operator_note_id'], source_operator_stop_note_sha256=sha256(stop))
    note_id = profile['operator_note_id']
    previous_note = profile['previous_feedback_note_id']
    path = out/feedback.BASE/note_id/'record.json'
    note = feedback.validate_record(path.parent)
    stop_profile = dict(operator_note_id=previous_note, operator_note_step=profile['previous_feedback_note_step'])
    stop = _verify_stop(out, folder, report, stop_profile, step, total)
    if (note_id == previous_note or path.resolve() != path
            or (note.get('id'),note.get('phase'),note.get('step')) != (note_id,'suffix',step)
            or profile['operator_note_step'] != step
            or note.get('run_id') != folder.name or note.get('source_run_id') != folder.name
            or note.get('frame_sha256') != record['frame_sha256']
            or datetime.fromisoformat(note['created_at']) <= datetime.fromisoformat(report['finished_utc'])):
        raise ValueError('Lift-only source needs a separate post-stop selection of the exact saved checkpoint')
    return dict(source_operator_visual_selection=note_id, source_operator_visual_selection_sha256=sha256(path),
                source_operator_stop_note=previous_note, source_operator_stop_note_sha256=sha256(stop))


def _descriptor(out, donor, step, target, lane, profile, *, terminal_source):
    backward = terminal_source or profile.get('lower_after_local_backward') is True
    distinct_selection = backward and not terminal_source
    phase = LOCAL_BACKWARD_PHASE if backward else SLOW_FORWARD_PHASE
    retained = f'{phase}_r0_retained_r1_released'
    if ((donor,step,lane) != (profile['donor'],profile['step'],profile['lane']) or donor != profile['previous']
            or (profile.get('periodic_source') is True) == terminal_source
            or (not backward and profile.get('lower_after_forward') is not True)
            or (profile.get('operator_selection_supersedes_stop_note') is True) == distinct_selection):
        raise ValueError('Lift-only source requires the selected same-lane local base checkpoint')
    folder = out/'atlas-continuations'/donor
    report_path, actions_path = folder/'report.json', folder/'actions.json'
    report, actions = practice.read(report_path), practice.read(actions_path)
    total = report.get('acknowledged_steps')
    parent_profiles = campaign.R0_LOCAL_BACKWARD_SOURCES if backward else campaign.R0_SLOW_FORWARD_RESTART_SOURCES
    parent_relative = parent_profiles[donor]['path']
    parent_path = out/parent_relative
    parent = sources.read_source(parent_path)
    parent_hash, actions_hash = sha256(parent_path), sha256(actions_path)
    restore = report.get('source_check') or {}
    if (any(path.resolve() != path for path in (report_path,actions_path))
            or report.get('schema') != 'phyrc-atlas-paired-branch-v1' or report.get('run_id') != donor
            or report.get('branch_lane') != lane or report.get('source_group') != sources.ORIGIN
            or report.get('activity') != 'closed' or report.get('status') != 'operator_feedback'
            or report.get('closure_reason') != f'{phase}_operator_feedback'
            or report.get('error') is not None or report.get('physical_started') is not True
            or report.get('capture_qc') is not True or total != profile['previous_terminal_step'] or not 0 < step <= total
            or report.get('review_every_transitions') != CADENCE or report.get('save_review_slots') is not True
            or report.get(f'source_{phase}') is not True or report.get(retained) is not True
            or report.get(f'{phase}_native_latch_counts') != COUNTS
            or report.get('parent_source') != parent_relative or report.get('actions_sha256') != actions_hash
            or report.get('parent_source_sha256') != parent_hash or report.get('source_identity_sha256') != parent_hash
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'),report.get('source_gate'))
                != (parent['source_run'],parent['source_step'],parent['slot_sha256'],parent['source_gate'])
            or parent.get('target_run') != donor or parent.get('branch_lane') != lane
            or parent.get(f'source_{phase}') is not True or restore.get('review_kind') != f'{phase}_native_restore'
            or restore.get('native_restore_checked') is not True or restore.get('verdict') != 'native_pose_and_jaws_match'):
        raise ValueError('Lift-only source requires the closed approved R0 local base run')

    terminal_slot, terminal_path = _verify_terminal(out,folder,report,profile,total)
    review_steps = tuple(range(CADENCE,total+1,CADENCE))
    if (tuple(item.get('step') for item in report['review_slots']) != review_steps
            or (step != total if terminal_source else step not in review_steps)):
        raise ValueError('Lift-only source requires the complete periodic donor checkpoints')
    checkpoints = {boundary:_checkpoint_record(out,donor,report,boundary) for boundary in review_steps}
    if terminal_source:
        terminal = practice.read(terminal_path)
        selected_record = dict(slot_sha256=terminal['sha256'], receipt_sha256=terminal['receipt_sha256'],
                               frame_sha256=terminal['frame_sha256'], simulation_time_s=terminal['simulation_time_s'])
        selected_slot = terminal_slot
    else:
        selected_record, selected_slot = checkpoints[step]
    if selected_record['slot_sha256'] != profile['slot_sha256']:
        raise ValueError('Lift-only source differs from its pinned periodic checkpoint')
    operator = _operator_evidence(out,folder,report,profile,step,total,selected_record,
                                  distinct_selection=distinct_selection,terminal_source=terminal_source)
    original_slot = out/Path(parent['slot_path']).relative_to('/output')
    for _, saved in checkpoints.values():
        _verify_released_r1_slot(saved,original_slot)
    _verify_released_r1_slot(terminal_slot,original_slot)
    records = {boundary:record for boundary,(record,_) in checkpoints.items()}
    pose, capture = _capture(folder/'rollout',report,actions,records,step,total,backward=backward)
    inherited = {name:parent[name] for name in ('source_gate','source_r0_rear_geometry','wrist_levels',
                 'garment_entry_levels','forearm_positions','covered_white_stripes','last_draw_side')}
    frame = folder/'frames'/f'{step:06d}.jpg'
    motion = (dict(source_r0_rear_head_lift_back=True, source_r0_orbit_back_lower=True) if terminal_source
              else dict(source_r0_lower_only=True, review_slot=selected_record))
    return dict(schema=sources.SCHEMA,kind='recorded_terminal',periodic_source=not terminal_source,operator_selected=True,
                terminal_continuity=terminal_source,physically_verified_end=False,original_fresh_evaluation=False,
                recheck_terminal_support=False,post_action_review_pending=False,target_run=target,branch_lane=lane,
                source_run=donor,source_group=sources.ORIGIN,source_step=step,slot_observation_step=step,
                source_display_step=step,display_step_offset=0,r0_autonomous_review=True,r0_crown_continue=True,
                r0_approach_and_lower=True,anchor_robot=0,source_guidance_phase=profile['phase'],
                source_r1_vertical_yellow_grasp=True,
                reference_pose=pose,reference_review=restore,simulation_time_s=selected_record['simulation_time_s'],
                source_frame=frame.relative_to(out).as_posix(),
                source_frame_sha256=selected_record['frame_sha256'],slot_path=practice.out_path(selected_slot),
                slot_sha256=selected_record['slot_sha256'],slot_receipt_sha256=selected_record['receipt_sha256'],
                terminal_record=terminal_path.relative_to(out).as_posix(),terminal_record_sha256=sha256(terminal_path),
                source_report_sha256=sha256(report_path),source_actions_sha256=actions_hash,
                parent_source=parent_relative,parent_source_sha256=parent_hash,
                **motion,**operator,**inherited,**capture)


def descriptor(out, donor, step, target, lane):
    return _descriptor(out, donor, step, target, lane, campaign.R0_LOWER_ONLY_SOURCES[target], terminal_source=False)


def terminal_descriptor(out, target):
    profile = campaign.R0_ORBIT_BACK_LOWER_SOURCES[target]
    if profile.get('orbit_back_lower_start_reuse'):
        from participant.ops import atlas_r0_orbit_back_repeat_source

        return atlas_r0_orbit_back_repeat_source.descriptor(out,target)
    return _descriptor(out, profile['donor'], profile['step'], target, profile['lane'], profile, terminal_source=True)


def freeze_terminal_source(out, target):
    path = out/campaign.R0_ORBIT_BACK_LOWER_SOURCES[target]['path']
    if path.resolve() != path:
        raise ValueError('R0 rear arc terminal descriptor location is not canonical')
    result = sources.put_new(path, terminal_descriptor(out, target))
    result.chmod(0o440)
    return result
