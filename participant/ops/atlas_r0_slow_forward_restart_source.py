"""Reuse the exact pre-orbit starting pose after the rear hold ends."""

from datetime import datetime
from pathlib import Path

import h5py
import numpy as np

from participant.ops import atlas_branch_campaign as campaign, atlas_branch_source as sources
from participant.ops import atlas_restore_practice as practice, atlas_visual_feedback as feedback
from participant.ops.atlas_evidence_hash import sha256
from participant.ops.atlas_r0_back_r1_forward_source import _checkpoint_record
from participant.ops.atlas_r0_clockwise_rear_held import SPEED, _clockwise
from participant.ops.atlas_r0_rear_head_lift_back import CADENCE, ORBIT_SPEED_MULTIPLIER, PHASE, STEPS
from participant.ops.atlas_r1_counterclockwise_operator_source import _verify_terminal
from participant.ops.atlas_reconstruct_front_orbit import capture_evidence
from participant.ops.atlas_recorded_terminal import _verify_released_r1_slot, matches_native_settle


COUNTS = [256, 0]
EXPECTED_GRIPS = (True, False)
RETAINED = f'{PHASE}_r0_retained_r1_released'


def _verify_rear_hold_stop(out, folder, report, profile, total):
    note_id = profile['operator_note_id']
    note_path = out/feedback.BASE/note_id/'record.json'
    note = feedback.validate_record(note_path.parent)
    hold = report.get('plan_hold') or {}
    stop = report.get('operator_plan_feedback') or {}
    selected = hold.get('operator_feedback') or []
    frame = folder/'frames'/f'{total:06d}.jpg'
    if (profile['operator_note_step'] != total
            or (note.get('id'), note.get('run_id'), note.get('phase'), note.get('step')) != (note_id, folder.name, 'suffix', total)
            or frame.resolve() != frame or note.get('frame_sha256') != sha256(frame)
            or not datetime.fromisoformat(report['opened_utc']) <= datetime.fromisoformat(note['created_at'])
                <= datetime.fromisoformat(report['finished_utc'])
            or (hold.get('step'), hold.get('frame_sha256')) != (total, note['frame_sha256'])
            or hold.get('status') != 'released' or hold.get('wake_reason') != 'new_feedback'
            or not selected or stop != selected[-1]
            or any(stop.get(key) != note.get(key) for key in ('id','side','observation'))
            or report.get('closure_evidence') != note.get('observation')):
        raise ValueError('Slow-forward restart requires archived operator feedback at the released rear hold')
    return note_path


def _capture(rollout, report, actions, checkpoints, total):
    qc = capture_evidence(rollout, total)
    center = report['r0_rear_geometry']['center_world_xy']
    with h5py.File(rollout/'policy.hdf5', 'r') as policy:
        episode = policy['data/demo_0']
        native, before, after = episode['actions'], episode['obs'], episode['next_obs']
        arm = before['controller_target'][0].reshape(2,9)[:,:6]
        if (len(native) != total or after['simulation_time_s'][total-1,0] != report['acknowledged_simulation_time_s']
                or not np.array_equal(before['gripper_close_command'][0].ravel(), EXPECTED_GRIPS)
                or not np.allclose(after['controller_target'][:].reshape(total,2,9)[:,:,:6], arm, rtol=0., atol=1.e-5)):
            raise ValueError('Slow-forward restart requires the recorded fixed-arm orbit and exact ending clock')
        settled = 0
        for index, item in enumerate(actions):
            start, end, boundary = (item.get(key) for key in ('start_step','action_end_step','settled_step'))
            action = np.asarray(item.get('applied_action'), dtype=native.dtype)
            decision = item.get('decision') or {}
            if (start != settled or end != start+STEPS or boundary != end+2 or boundary > total
                    or item.get('index') != index or item.get('operator_authorized') is not True
                    or item.get('phase') != PHASE or item.get('neutral_steps') != 2
                    or decision.get('motion_stage') != 'orbit' or decision.get('expected_grips') != list(EXPECTED_GRIPS)
                    or decision.get('orbit_speed_multiplier') != ORBIT_SPEED_MULTIPLIER
                    or action.shape != (2,9) or np.any(action[0,3:]) or np.any(action[1])
                    or not np.isclose(np.linalg.norm(action[0,:2]), SPEED*ORBIT_SPEED_MULTIPLIER, atol=1.e-7)
                    or action[0,2] > 0.
                    or not matches_native_settle(episode, item, start, end, boundary, expected_grips=EXPECTED_GRIPS)
                    or not np.array_equal(native[start:boundary], after['previous_action'][start:boundary])):
                raise ValueError('The preceding run contains an action other than the authorized R0 clockwise orbit')
            first = before['base_pose_world'][start].reshape(2,7)[0,:2] - center
            last = after['base_pose_world'][boundary-1].reshape(2,7)[0,:2] - center
            if _clockwise(first, last) <= 0. or item.get('measured_motion', {}).get('verified_direction') is not True:
                raise ValueError('The preceding run did not settle on the clockwise orbit at every pulse')
            if boundary in checkpoints:
                record, _ = checkpoints[boundary]
                if (item.get('review_slot') != record or item.get('native_latch_counts') != COUNTS
                        or item.get(RETAINED) is not True or after['simulation_time_s'][boundary-1,0] != record['simulation_time_s']):
                    raise ValueError('An orbit pulse differs from its saved grasp checkpoint')
            settled = boundary
        if settled != total:
            raise ValueError('Slow-forward restart requires the complete settled orbit capture')
    return qc


def descriptor(out, donor, step, target, lane):
    profile = campaign.R0_SLOW_FORWARD_RESTART_SOURCES[target]
    previous = profile['previous']
    parent_relative = profile['reused_path']
    if ((donor, step, lane) != (profile['donor'], profile['step'], profile['lane'])
            or previous != profile['reused_run'] or profile.get('periodic_source') is not True
            or profile.get('operator_selection_supersedes_stop_note') is not True
            or campaign.R0_REAR_ORBIT_RESTART_SOURCES[previous]['path'] != parent_relative):
        raise ValueError('Slow-forward restart requires the previous orbit start on the same lane')
    parent_path = out/parent_relative
    parent = sources.read_source(parent_path)
    parent_hash = sha256(parent_path)
    if ((parent['source_run'], parent['source_step'], parent['slot_observation_step'], parent['target_run'], parent['branch_lane'])
            != (donor, step, step, previous, lane) or parent['slot_sha256'] != profile['slot_sha256']
            or parent.get('source_r0_rear_orbit_start_reuse') is not True or parent.get('periodic_source') is not True
            or np.asarray(parent['reference_pose']['gripper_close_command']).ravel().tolist() != list(EXPECTED_GRIPS)):
        raise ValueError('The original orbit descriptor does not identify the selected open-R1 start')

    folder = out/'atlas-continuations'/previous
    report_path, actions_path = folder/'report.json', folder/'actions.json'
    report, actions = practice.read(report_path), practice.read(actions_path)
    total = report.get('acknowledged_steps')
    restore = report.get('source_check') or {}
    if (any(path.resolve() != path for path in (report_path, actions_path))
            or report.get('schema') != 'phyrc-atlas-paired-branch-v1' or report.get('run_id') != previous
            or report.get('branch_lane') != lane or report.get('source_group') != sources.ORIGIN
            or report.get('activity') != 'closed' or report.get('status') != 'operator_feedback'
            or report.get('closure_reason') != f'{PHASE}_operator_feedback'
            or report.get('error') is not None or report.get('physical_started') is not True
            or report.get('capture_qc') is not True or total != profile['previous_terminal_step'] or not total
            or report.get('review_every_transitions') != CADENCE or report.get('save_review_slots') is not True
            or report.get(f'source_{PHASE}') is not True or report.get('source_r0_rear_orbit_only') is not True
            or report.get('source_r0_rear_orbit_start_reuse') is not True
            or report.get(f'{PHASE}_stage') != 'rear_hold' or report.get(f'{PHASE}_rear_arrival_step') != total
            or report.get(f'{PHASE}_native_latch_counts') != COUNTS or report.get(RETAINED) is not True
            or report.get('parent_source') != parent_relative or report.get('actions_sha256') != sha256(actions_path)
            or report.get('parent_source_sha256') != parent_hash or report.get('source_identity_sha256') != parent_hash
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'),report.get('source_gate'))
                != (parent['source_run'],parent['source_step'],parent['slot_sha256'],parent['source_gate'])
            or report.get('r0_rear_geometry') != parent['source_r0_rear_geometry']
            or restore.get('review_kind') != f'{PHASE}_native_restore'
            or restore.get('native_restore_checked') is not True or restore.get('verdict') != 'native_pose_and_jaws_match'):
        raise ValueError('Slow-forward restart requires the operator-stopped clockwise rear hold from that exact start')

    note_path = _verify_rear_hold_stop(out, folder, report, profile, total)
    terminal_slot, terminal_path = _verify_terminal(out, folder, report, profile, total)
    review_steps = tuple(range(CADENCE, total+1, CADENCE))
    if tuple(item.get('step') for item in report['review_slots']) != review_steps:
        raise ValueError('Slow-forward restart requires the complete preceding periodic checkpoints')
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

    orbit_flags = {f'source_{PHASE}', 'source_r0_rear_orbit_only', 'source_r0_rear_orbit_start_reuse'}
    result = {key:value for key, value in parent.items() if key not in orbit_flags}
    result.update(target_run=target, source_guidance_phase=profile['phase'], source_r0_slow_forward=True,
                  source_r0_slow_forward_start_reuse=True, parent_source=parent_relative, parent_source_sha256=parent_hash,
                  source_reused_start=parent_relative, source_reused_start_sha256=parent_hash,
                  source_operator_stop_note=profile['operator_note_id'], source_operator_stop_note_sha256=sha256(note_path),
                  post_action_review_pending=False, recheck_terminal_support=False,
                  source_prior_orbit_restart_stop=dict(run_id=previous, step=total,
                      operator_note_id=profile['operator_note_id'], evidence=evidence))
    return result
