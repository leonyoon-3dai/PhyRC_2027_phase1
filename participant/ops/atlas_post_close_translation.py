"""Select a QC-verified checkpoint for a specific operator-requested motion."""

from datetime import datetime
from pathlib import Path

import h5py

from participant.collection.checkpoint import verify_checkpoint
from participant.ops import atlas_branch_campaign as campaign, atlas_branch_source as sources
from participant.ops import atlas_restore_practice as practice, atlas_visual_feedback as feedback
from participant.ops.atlas_evidence_hash import sha256
from participant.ops.atlas_reconstruct_front_orbit import capture_evidence
from participant.ops.atlas_recorded_terminal import _verify_released_r1_slot


def descriptor(target):
    profile = campaign.POST_CLOSE_TRANSLATION_SOURCES[target]
    donor, step, lane = (profile[k] for k in ('donor', 'step', 'lane'))
    out = practice.OUT
    folder = out / 'atlas-continuations' / donor
    report_path = folder / 'report.json'
    report = practice.read(report_path)
    actions = folder / 'actions.json'
    terminal_path = folder / 'terminal-slot.json'
    terminal = practice.read(terminal_path)
    parent_path = out / report['parent_source']
    parent = sources.read_source(parent_path)
    parent_hash = sha256(parent_path)
    if 'r0_rear_geometry' in profile and parent.get('source_r0_rear_geometry') != profile['r0_rear_geometry']:
        raise ValueError('The selected motion requires the verified wearer heading for this lane')
    periodic = profile.get('periodic_source') is True
    total = report['acknowledged_steps']
    boundary = next(x for x in report['review_slots'] if x['step'] == step) if periodic else terminal
    key = f'review-{step:06d}'
    slot = (folder / 'rollout/checkpoints' / key / f'slot_{key}.npz' if periodic
            else out / terminal['slot_path'])
    receipt_path = slot.parent / 'receipt.json'
    receipt = verify_checkpoint(slot, source_group=sources.ORIGIN)
    frame = folder / 'frames' / f'{step:06d}.jpg'
    frame_hash, receipt_hash = sha256(frame), sha256(receipt_path)
    expected = dict(saved=True, step=step, sha256=profile['slot_sha256'])
    clock = boundary['simulation_time_s']
    if periodic:
        slot_ok = (step < total and receipt.get('run_id') == 'rollout' and receipt.get('key') == key
                   and boundary.get('slot_sha256') == expected['sha256']
                   and boundary.get('receipt_sha256') == receipt_hash and boundary.get('frame_sha256') == frame_hash)
    else:
        slot_ok = (terminal.get('step') == step and report.get('terminal_slot') == expected
                   and terminal.get('sha256') == expected['sha256'] and receipt.get('run_id') == donor
                   and terminal.get('receipt_sha256') == receipt_hash and terminal.get('frame_sha256') == frame_hash
                   and report.get('acknowledged_simulation_time_s') == clock)
    donor_closure = profile.get('donor_closure_reason')
    expected_status = profile.get('donor_status',
                                  'uncertain' if donor_closure else 'operator_feedback' if periodic else 'completed')
    if (terminal.get('schema') != 'phyrc-atlas-terminal-slot-v1'
            or not slot_ok or terminal.get('saved') is not True or terminal.get('run_id') != donor
            or report.get('run_id') != donor or report.get('branch_lane') != lane
            or report.get('activity') != 'closed' or report.get('status') != expected_status
            or donor_closure and report.get('closure_reason') != donor_closure
            or 'donor_reason' in profile and report.get('reason') != profile['donor_reason']
            or frame_hash != profile.get('frame_sha256', frame_hash)
            or receipt_hash != profile.get('receipt_sha256', receipt_hash)
            or report.get('capture_qc') is not True or report.get('physical_started') is not True
            or report.get('error') is not None
            or receipt.get('world_time_s') != clock or receipt.get('simulation_time_s') != clock
            or receipt.get('slot_sha256') != expected['sha256'] or receipt.get('observation_step') != step
            or receipt.get('slot_path') != practice.out_path(slot)
            or report.get('actions_sha256') != sha256(actions)
            or report.get('parent_source_sha256') != parent_hash or report.get('source_identity_sha256') != parent_hash
            or parent.get('target_run') != donor or parent.get('branch_lane') != lane):
        raise ValueError('The selected translation requires its original same-lane validated terminal')
    approval_path = out / feedback.BASE / profile['operator_note_id'] / 'record.json'
    approval = feedback.validate_record(approval_path.parent)
    if ((approval.get('id'), approval.get('run_id'), approval.get('phase'), approval.get('step'),
         approval.get('frame_sha256')) != (profile['operator_note_id'], donor, 'suffix', step, frame_hash)
            or datetime.fromisoformat(approval['created_at']) <= datetime.fromisoformat(report['finished_utc'])):
        raise ValueError('Translation approval must identify the exact post-close terminal frame')
    keep_both = profile.get('r0_keep_both_grips') is True
    r1_held = any(profile.get(flag) is True for flag in
                  ('r1_forward_without_review_holds', 'r1_raise_with_grips', 'r1_forward_with_grips'))
    both_grips = keep_both or r1_held or profile.get('r0_back_r1_forward') is True
    open_dual_reverse = profile.get('open_dual_reverse') is True
    if open_dual_reverse:
        from participant.ops.atlas_open_gripper_head_views import verify_open_detached_slot

        verify_open_detached_slot(slot)
    elif both_grips:
        from participant.ops.atlas_review_slot_source import verify_r1_holding_attachments

        grasp_step = report.get('r1_counterclockwise_operator_capture_step')
        if parent['reference_pose']['gripper_close_command'] == [[True], [True]]:
            grasp_slot = out / Path(parent['slot_path']).relative_to('/output')
        else:
            if (report.get('r1_counterclockwise_operator_capture_verified') is not True
                    or type(grasp_step) is not int or not (0 < grasp_step < step)):
                raise ValueError('The selected boundary requires a previously verified R1 grasp')
            grasp_key = f'review-{grasp_step:06d}'
            grasp_slot = folder / 'rollout/checkpoints' / grasp_key / f'slot_{grasp_key}.npz'
        verify_r1_holding_attachments(slot, grasp_slot, [256, 256])
    else:
        _verify_released_r1_slot(slot, out / Path(parent['slot_path']).relative_to('/output'))
    rollout = folder / 'rollout'
    evidence = capture_evidence(rollout, total)
    with h5py.File(rollout / 'policy.hdf5', 'r') as capture:
        episode = capture['data/demo_0']
        obs = episode['next_obs']
        if len(episode['actions']) != total or float(obs['simulation_time_s'][step - 1, 0]) != clock:
            raise ValueError('The native capture and checkpoint clocks differ')
        pose = practice.recorded_pose({key: obs[key][step - 1] for key in practice.POSE_FIELDS})
    expected_grippers = [[False], [False]] if open_dual_reverse else [[True], [both_grips]]
    if pose['gripper_close_command'] != expected_grippers:
        raise ValueError('The translation requires the original gripper commands at the selected boundary')
    retry = {}
    if profile.get('pre_physics_retry'):
        original_path = out / profile['retry_original_path']
        original = sources.read_source(original_path)
        if (original.get('target_run') != profile['previous'] or original.get('slot_sha256') != expected['sha256']
                or original.get('source_run') != donor or original.get('source_step') != step):
            raise ValueError('Startup retry must reuse the exact original operator-selected pose')
        retry['source_startup_retry'] = {'original_descriptor_sha256': sha256(original_path)}
    inherited = {k: parent[k] for k in ('source_gate', 'source_r0_rear_geometry', 'wrist_levels',
                 'garment_entry_levels', 'forearm_positions', 'covered_white_stripes', 'last_draw_side')}
    return dict(
        schema=sources.SCHEMA, kind='recorded_terminal', operator_selected=True, terminal_continuity=True,
        physically_verified_end=False, original_fresh_evaluation=False, recheck_terminal_support=False,
        post_action_review_pending=False, target_run=target, branch_lane=lane, source_run=donor,
        source_group=sources.ORIGIN, source_step=step, slot_observation_step=step, source_display_step=step,
        display_step_offset=0, r0_autonomous_review=True, r0_crown_continue=True, r0_approach_and_lower=True,
        anchor_robot=0, source_guidance_phase=profile['phase'], source_r1_vertical_yellow_grasp=True,
        source_r1_forward_operator=profile.get('r1_forward_operator') is True,
        **({'source_r1_counterclockwise_operator': True, 'source_r1_grasp_then_lower': True}
           if profile.get('r1_grasp_then_lower') else {}),
        **({'source_r1_counterclockwise_operator': True, 'source_r1_grasp_then_raise': True}
           if profile.get('r1_grasp_then_raise') else {}),
        **({'source_r1_forward_operator_lower': True, 'source_r1_forward_operator_lower_only': True}
           if profile.get('r1_forward_operator_lower_only') else {}),
        **({'source_r1_grasp_lower_forward': True} if profile.get('r1_grasp_lower_forward') else {}),
        **({'source_r1_forward_and_lower': True} if profile.get('r1_forward_and_lower') else {}),
        **({'source_r1_forward_without_review_holds': True} if profile.get('r1_forward_without_review_holds') else {}),
        **({'source_r1_raise_with_grips': True} if profile.get('r1_raise_with_grips') else {}),
        **({'source_r1_forward_with_grips': True} if profile.get('r1_forward_with_grips') else {}),
        **({'allow_restore_translation_drift': True} if profile.get('allow_restore_translation_drift') else {}),
        **({'source_r0_clockwise_rear_held': True} if profile.get('r0_clockwise_rear_held') else {}),
        **({'source_r0_counterclockwise_rear_held': True} if profile.get('r0_counterclockwise_rear_held') else {}),
        **({'source_open_gripper_head_views': True} if profile.get('open_gripper_head_views') else {}),
        **({'source_open_dual_reverse': True} if open_dual_reverse else {}),
        **({'source_r0_keep_both_grips': True} if keep_both else {}),
        **({'source_r0_backward_lower': True} if profile.get('r0_backward_lower') else {}),
        **({'source_r0_lower_r1_forward': True} if profile.get('r0_lower_r1_forward') else {}),
        **({'source_r0_lower_r1_raise': True} if profile.get('r0_lower_r1_raise') else {}),
        **({'source_r0_back_r1_forward': True} if profile.get('r0_back_r1_forward') else {}),
        **({'source_r0_back_r1_raise': True} if profile.get('r0_back_r1_raise') else {}),
        **({'source_opposed_without_review_holds': True}
           if profile.get('opposed_without_review_holds') else {}),
        **({'source_r0_backward_lower_without_review_holds': True}
           if profile.get('r0_backward_lower_without_review_holds') else {}),
        source_r0_local_backward=profile.get('r0_local_backward') is True,
        **({'source_r0_lower_only': True} if profile.get('r0_lower_only') else {}),
        source_post_close_translation_steps=profile['post_close_translation_steps'],
        reference_pose=pose, reference_review=report['source_check'], simulation_time_s=clock,
        source_frame=frame.relative_to(out).as_posix(), source_frame_sha256=frame_hash,
        slot_path=receipt['slot_path'], slot_sha256=expected['sha256'], slot_receipt_sha256=receipt_hash,
        terminal_record=terminal_path.relative_to(out).as_posix(), terminal_record_sha256=sha256(terminal_path),
        source_report_sha256=sha256(report_path), source_actions_sha256=sha256(actions),
        parent_source=report['parent_source'], parent_source_sha256=parent_hash,
        source_operator_visual_selection=profile['operator_note_id'],
        source_operator_visual_selection_sha256=sha256(approval_path), **inherited, **retry,
        source_validation_sha256=evidence['validation_sha256'], source_policy_sha256=evidence['policy_sha256'],
        source_audit_sha256=evidence['audit_sha256'], **({'periodic_source': True} if periodic else {}))


def validate(path, data):
    target = data.get('target_run')
    profile = campaign.POST_CLOSE_TRANSLATION_SOURCES.get(target)
    if not profile or path != practice.OUT / profile['path'] or descriptor(target) != data:
        raise ValueError('Post-close translation differs from its operator-approved native terminal')


def freeze(target):
    path = practice.OUT / campaign.POST_CLOSE_TRANSLATION_SOURCES[target]['path']
    return sources.put_new(path, descriptor(target))
