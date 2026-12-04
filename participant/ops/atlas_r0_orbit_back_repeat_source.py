"""Verify and freeze the exact original start and commands of a clockwise-arc repeat."""

from pathlib import Path

from participant.ops import atlas_branch_campaign as campaign, atlas_branch_source as sources, atlas_restore_practice as practice
from participant.ops.atlas_evidence_hash import sha256
from participant.ops.atlas_r0_back_r1_forward_source import _checkpoint_record
from participant.ops.atlas_r0_lower_after_orbit_source import _capture, COUNTS
from participant.ops.atlas_r0_lower_repeat_source import repeat_selection
from participant.ops.atlas_r0_rear_head_lift_back import CADENCE, ORBIT_BACK_LOWER_PHASE
from participant.ops.atlas_r1_counterclockwise_operator_source import _verify_stop, _verify_terminal
from participant.ops.atlas_recorded_terminal import _verify_released_r1_slot


def descriptor(out, target):
    profile = campaign.R0_ORBIT_BACK_LOWER_SOURCES[target]
    previous = profile['previous']
    relative = profile['reused_path']
    if (profile.get('orbit_back_lower_start_reuse') is not True or profile['reused_run'] != previous
            or campaign.R0_ORBIT_BACK_LOWER_SOURCES[previous]['path'] != relative):
        raise ValueError('Clockwise arc repeat requires the exact preceding run and its original source')
    parent_path = out/relative
    parent = sources.read_source(parent_path)
    parent_hash = sha256(parent_path)
    donor, step, lane = (profile[key] for key in ('donor','step','lane'))
    if (parent_hash != profile['reused_sha256'] or parent.get('source_r0_orbit_back_lower') is not True
            or parent.get('terminal_continuity') is not True or parent.get('periodic_source') is True
            or (parent['source_run'],parent['source_step'],parent['slot_observation_step'],parent['target_run'],parent['branch_lane'])
                != (donor,step,step,previous,lane) or parent['slot_sha256'] != profile['slot_sha256']):
        raise ValueError('Clockwise arc repeat does not match the original native terminal start')
    folder = out/'atlas-continuations'/previous
    report_path, actions_path = folder/'report.json', folder/'actions.json'
    report, actions = practice.read(report_path), practice.read(actions_path)
    actions_hash = sha256(actions_path)
    total = report['acknowledged_steps']
    restore = report.get('source_check') or {}
    phase = ORBIT_BACK_LOWER_PHASE
    if (any(path.resolve() != path for path in (report_path,actions_path))
            or report.get('schema') != 'phyrc-atlas-paired-branch-v1' or report.get('run_id') != previous
            or previous != profile['r0_orbit_repeat_of'] or report.get('branch_lane') != lane
            or report.get('source_group') != sources.ORIGIN or report.get('activity') != 'closed'
            or report.get('status') != 'operator_feedback' or report.get('closure_reason') != f'{phase}_operator_feedback'
            or report.get('error') is not None or report.get('physical_started') is not True
            or report.get('capture_qc') is not True or total != profile['previous_terminal_step']
            or total != profile['r0_orbit_repeat_transitions'] or total <= 0
            or report.get('review_every_transitions') != CADENCE or report.get('save_review_slots') is not True
            or report.get(f'source_{phase}') is not True or report.get(f'{phase}_stage') != 'orbit'
            or report.get(f'{phase}_native_latch_counts') != COUNTS
            or report.get(f'{phase}_r0_retained_r1_released') is not True
            or report.get('parent_source') != relative or report.get('actions_sha256') != actions_hash
            or report.get('parent_source_sha256') != parent_hash or report.get('source_identity_sha256') != parent_hash
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'),report.get('source_gate'))
                != (donor,step,parent['slot_sha256'],parent['source_gate'])
            or report.get('r0_rear_geometry') != parent['source_r0_rear_geometry']
            or restore.get('review_kind') != f'{phase}_native_restore' or restore.get('native_restore_checked') is not True
            or restore.get('verdict') != 'native_pose_and_jaws_match'):
        raise ValueError('Clockwise arc repeat requires the approved, QC-passed prior run from this exact start')
    stop_id = profile['previous_feedback_note_id']
    stop_profile = dict(operator_note_id=stop_id, operator_note_step=profile['previous_feedback_note_step'])
    stop_path = _verify_stop(out,folder,report,stop_profile,0,total)
    terminal_slot, terminal_path = _verify_terminal(out,folder,report,profile,total)
    review_steps = tuple(range(CADENCE,total+1,CADENCE))
    if tuple(item.get('step') for item in report['review_slots']) != review_steps:
        raise ValueError('Clockwise arc repeat requires the complete previous periodic checkpoints')
    checkpoints = {boundary:_checkpoint_record(out,previous,report,boundary) for boundary in review_steps}
    original = out/Path(parent['slot_path']).relative_to('/output')
    for _, saved in checkpoints.values():
        _verify_released_r1_slot(saved,original)
    _verify_released_r1_slot(terminal_slot,original)
    rollout = folder/'rollout'
    _, qc = _capture(rollout,report,actions,checkpoints,total,total,backward=True)
    terminal_receipt = terminal_slot.parent/'receipt.json'
    frame = folder/'frames'/f'{total:06d}.jpg'
    evidence = {path.relative_to(out).as_posix():sha256(path) for path in
                (report_path,actions_path,terminal_path,terminal_slot,terminal_receipt,frame)}
    for name, key in (('validation.json','source_validation_sha256'),('policy.hdf5','source_policy_sha256'),
                      ('audit.hdf5','source_audit_sha256')):
        evidence[(rollout/name).relative_to(out).as_posix()] = qc[key]
    selection = repeat_selection(out,donor,step,profile,parent,report,stop_id)
    return dict(parent,target_run=target,source_r0_orbit_back_lower_start_reuse=True,
                source_r0_orbit_repeat_of=previous,source_r0_orbit_repeat_transitions=total,
                source_r0_orbit_repeat_actions=[item['applied_action'] for item in actions],
                parent_source=relative,parent_source_sha256=parent_hash,
                source_reused_start=relative,source_reused_start_sha256=parent_hash,
                source_operator_stop_note=stop_id,source_operator_stop_note_sha256=sha256(stop_path),
                source_prior_orbit_repeat_stop=dict(run_id=previous,step=total,operator_note_id=stop_id,evidence=evidence),
                **selection)
