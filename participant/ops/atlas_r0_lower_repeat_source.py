"""Freeze a repeat of a closed R0 lowering run at its original native start."""

from datetime import datetime

from participant.ops import atlas_branch_campaign as campaign, atlas_visual_feedback as feedback
from participant.ops.atlas_evidence_hash import sha256
from participant.ops.atlas_r0_rear_orbit_restart_source import closed_lowering_evidence, lowering_start


def repeat_selection(out, donor, step, profile, parent, report, stop_id):
    note_id = profile['operator_note_id']
    note_path = out/feedback.BASE/note_id/'record.json'
    note = feedback.validate_record(note_path.parent)
    if (note_path.resolve() != note_path or note_id in (stop_id,parent.get('source_operator_visual_selection'))
            or (note.get('id'),note.get('run_id'),note.get('source_run_id'),note.get('phase'),note.get('step'))
                != (note_id,donor,donor,'suffix',step)
            or profile['operator_note_step'] != step
            or note.get('frame_sha256') != parent['source_frame_sha256']
            or datetime.fromisoformat(note['created_at']) <= datetime.fromisoformat(report['finished_utc'])):
        raise ValueError('Repeat selection must identify the exact original frame after the preceding run ended')
    return dict(source_operator_visual_selection=note_id,source_operator_visual_selection_sha256=sha256(note_path))


def descriptor(out, donor, step, target, lane):
    profile = campaign.R0_LOWER_ONLY_SOURCES[target]
    if profile.get('lower_only_start_reuse') is not True or profile.get('operator_selection_supersedes_stop_note'):
        raise ValueError('Repeating R0 lowering requires a separate selection of the original start')
    parent, parent_hash = lowering_start(out, donor, step, lane, profile)
    if profile['reused_sha256'] != parent_hash:
        raise ValueError('The original lowering source descriptor differs from its approved hash')
    stop_id = profile['previous_feedback_note_id']
    stop_profile = dict(operator_note_id=stop_id, operator_note_step=profile['previous_feedback_note_step'])
    report, stop_path, evidence, commands = closed_lowering_evidence(out, lane, profile, parent, parent_hash, stop_profile)
    if (report['run_id'],report['acknowledged_steps']) != (profile['r0_lower_repeat_of'],profile['r0_lower_repeat_transitions']):
        raise ValueError('Repeat length differs from the fully verified preceding lowering run')
    selection = repeat_selection(out, donor, step, profile, parent, report, stop_id)
    parent_relative = profile['reused_path']
    return dict(parent, target_run=target, source_r0_lower_only_start_reuse=True,
                source_r0_lower_repeat_of=profile['r0_lower_repeat_of'],
                source_r0_lower_repeat_transitions=profile['r0_lower_repeat_transitions'],
                source_r0_lower_repeat_actions=commands,
                parent_source=parent_relative, parent_source_sha256=parent_hash,
                source_reused_start=parent_relative, source_reused_start_sha256=parent_hash,
                **selection,
                source_operator_stop_note=stop_id,source_operator_stop_note_sha256=sha256(stop_path),
                source_prior_lower_repeat_stop=dict(run_id=profile['previous'],step=report['acknowledged_steps'],
                                                  operator_note_id=stop_id,evidence=evidence))
