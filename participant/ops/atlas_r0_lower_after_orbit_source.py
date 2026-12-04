"""Verify the exact periodic orbit-and-lower checkpoint before lift-only motion."""

from pathlib import Path

import h5py
import numpy as np

from participant.ops import atlas_branch_campaign as campaign, atlas_branch_source as sources
from participant.ops import atlas_r0_rear_head_lift_back as orbit
from participant.ops import atlas_restore_practice as practice
from participant.ops.atlas_overview_orbit import matching_projected_plan
from participant.ops.atlas_evidence_hash import sha256
from participant.ops.atlas_r0_back_r1_forward_source import _checkpoint_record
from participant.ops.atlas_r1_counterclockwise_operator_source import _verify_stop, _verify_terminal
from participant.ops.atlas_reconstruct_front_orbit import capture_evidence
from participant.ops.atlas_recorded_terminal import _verify_released_r1_slot, matches_native_settle


COUNTS = [256, 0]
GRIPS = (True, False)
PHASE = orbit.ORBIT_LOWER_PHASE
RETAINED = f'{PHASE}_r0_retained_r1_released'
ORBIT_FIELDS = (*practice.POSE_FIELDS,'fingertip_position_base','joint_position','controller_target')


def _observation(group, index):
    return {name:group[name][index] for name in ORBIT_FIELDS}


def _capture(rollout, report, actions, checkpoints, step, total, *, backward=False):
    qc = capture_evidence(rollout, total)
    phase = orbit.ORBIT_BACK_LOWER_PHASE if backward else PHASE
    retained = f'{phase}_r0_retained_r1_released'
    scales = practice.read(rollout/'run_metadata.json')['public_interface']['action_scales']
    geometry = report['r0_rear_geometry']
    with h5py.File(rollout/'policy.hdf5', 'r') as policy:
        episode = policy['data/demo_0']
        native, before, after = episode['actions'], episode['obs'], episode['next_obs']
        if (len(native) != total or after['simulation_time_s'][total-1,0] != report['acknowledged_simulation_time_s']
                or not np.array_equal(before['gripper_close_command'][0].ravel(), GRIPS)):
            raise ValueError('Lift-only source differs from the recorded orbit trajectory and initial grips')
        initial = _observation(before,0)
        tracking = orbit.start(geometry,initial)
        initial_targets = orbit._fixed_targets(initial)
        tracking['lift_at_limit'] = bool(initial_targets[0,0] <= 1.e-6)
        if backward:
            tracking['orbit_heading_offset_rad'] = -float(np.radians(orbit.BACKWARD_ORBIT_HEADING_DEG))
        settled = 0
        for index, item in enumerate(actions):
            begin, end, boundary = (item.get(key) for key in ('start_step','action_end_step','settled_step'))
            if (begin != settled or end != begin+orbit.STEPS or boundary != end+2 or boundary > total
                    or item.get('index') != index or item.get('operator_authorized') is not True
                    or item.get('phase') != phase or item.get('neutral_steps') != 2
                    or not matches_native_settle(episode,item,begin,end,boundary,expected_grips=GRIPS)
                    or not np.array_equal(native[begin:boundary],after['previous_action'][begin:boundary])):
                raise ValueError('Donor action or neutral settle differs from the captured R0 clockwise orbit and lift')
            obs = _observation(before,begin)
            moved = _observation(after,end-1)
            result = _observation(after,boundary-1)
            command, plan = orbit.orbit_lower_candidate(geometry,obs,tracking,scales,backward=backward)
            if (not matching_projected_plan(plan, item.get('decision'))
                    or backward and (command[0,0] >= 0. or command[0,3] >= 0.)
                    or not np.array_equal(np.asarray(item.get('applied_action'),dtype=native.dtype),command)):
                raise ValueError('Donor must retain its exact authorized R0-only orbit and lowering command')
            motion = orbit.measure(geometry,obs,moved,result,tracking,'orbit')
            if motion['verified_direction'] is not True:
                raise ValueError('An acknowledged donor action did not advance the clockwise arc')
            fixed = orbit._fixed_targets(result)
            if (not np.allclose(fixed[0,1:],initial_targets[0,1:],rtol=0.,atol=1.e-5)
                    or not np.allclose(fixed[1],initial_targets[1],rtol=0.,atol=1.e-5)):
                raise ValueError('Donor must retain the fixed arm targets apart from the authorized R0 lift')
            lift_before, lift_after = float(orbit._fixed_targets(obs)[0,0]), float(fixed[0,0])
            lift_delta_mm = 1000. * (lift_before - lift_after)
            tracking['lift_at_limit'] = (lift_after <= 1.e-6 or plan['lift_at_limit']
                                         or lift_delta_mm + .002 < plan['nominal_lower_mm'])
            if boundary in checkpoints:
                record, _ = checkpoints[boundary]
                if (item.get('review_slot') != record or item.get('native_latch_counts') != COUNTS
                        or item.get(retained) is not True or after['simulation_time_s'][boundary-1,0] != record['simulation_time_s']):
                    raise ValueError('Donor action differs from its settled orbit-and-lower checkpoint')
            settled = boundary
        if settled != total or step not in checkpoints and not (backward and step == total):
            raise ValueError('Lift-only source must identify the exact selected settled donor checkpoint')
        pose = practice.recorded_pose({name:after[name][step-1] for name in practice.POSE_FIELDS})
    return pose, dict(source_validation_sha256=qc['validation_sha256'],source_policy_sha256=qc['policy_sha256'],
                      source_audit_sha256=qc['audit_sha256'])


def descriptor(out, donor, step, target, lane):
    profile = campaign.R0_LOWER_ONLY_SOURCES[target]
    if ((donor,step,lane) != (profile['donor'],profile['step'],profile['lane']) or donor != profile['previous']
            or profile.get('periodic_source') is not True or profile.get('lower_after_orbit') is not True
            or profile.get('operator_selection_supersedes_stop_note') is not True):
        raise ValueError('Lift-only source requires the selected same-lane orbit-and-lower checkpoint')
    folder = out/'atlas-continuations'/donor
    report_path, actions_path = folder/'report.json', folder/'actions.json'
    report, actions = practice.read(report_path), practice.read(actions_path)
    total = report.get('acknowledged_steps')
    parent_relative = campaign.R0_ORBIT_LOWER_SOURCES[donor]['path']
    parent_path = out/parent_relative
    parent = sources.read_source(parent_path)
    parent_hash, actions_hash = sha256(parent_path), sha256(actions_path)
    restore = report.get('source_check') or {}
    if (any(path.resolve() != path for path in (report_path,actions_path))
            or report.get('schema') != 'phyrc-atlas-paired-branch-v1' or report.get('run_id') != donor
            or report.get('branch_lane') != lane or report.get('source_group') != sources.ORIGIN
            or report.get('activity') != 'closed' or report.get('status') != 'operator_feedback'
            or report.get('closure_reason') != f'{PHASE}_operator_feedback'
            or report.get('error') is not None or report.get('physical_started') is not True
            or report.get('capture_qc') is not True or total != profile['previous_terminal_step'] or not 0 < step <= total
            or report.get('review_every_transitions') != orbit.CADENCE or report.get('save_review_slots') is not True
            or report.get(f'source_{PHASE}') is not True or report.get(RETAINED) is not True
            or report.get(f'{PHASE}_native_latch_counts') != COUNTS or report.get(f'{PHASE}_stage') != 'orbit'
            or report.get('parent_source') != parent_relative or report.get('actions_sha256') != actions_hash
            or report.get('parent_source_sha256') != parent_hash or report.get('source_identity_sha256') != parent_hash
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'),report.get('source_gate'))
                != (parent['source_run'],parent['source_step'],parent['slot_sha256'],parent['source_gate'])
            or (parent.get('target_run'),parent.get('branch_lane')) != (donor,lane)
            or parent.get(f'source_{PHASE}') is not True
            or restore.get('review_kind') != 'r0_rear_head_lift_back_native_restore'
            or restore.get('native_restore_checked') is not True or restore.get('verdict') != 'native_pose_and_jaws_match'
            or parent['source_r0_rear_geometry'] != report.get('r0_rear_geometry')):
        raise ValueError('Lift-only source requires the closed, authorized R0 orbit-and-lower run')
    note_path = _verify_stop(out,folder,report,profile,step,total)
    terminal_slot, terminal_path = _verify_terminal(out,folder,report,profile,total)
    review_steps = tuple(range(orbit.CADENCE,total+1,orbit.CADENCE))
    if tuple(item.get('step') for item in report['review_slots']) != review_steps or step not in review_steps:
        raise ValueError('Lift-only source requires complete periodic donor checkpoints')
    checkpoints = {boundary:_checkpoint_record(out,donor,report,boundary) for boundary in review_steps}
    selected_record, selected_slot = checkpoints[step]
    if selected_record['slot_sha256'] != profile['slot_sha256']:
        raise ValueError('Lift-only source differs from its pinned periodic orbit-and-lower checkpoint')
    original_slot = out/Path(parent['slot_path']).relative_to('/output')
    for _, saved in checkpoints.values():
        _verify_released_r1_slot(saved,original_slot)
    _verify_released_r1_slot(terminal_slot,original_slot)
    pose, capture = _capture(folder/'rollout',report,actions,checkpoints,step,total)
    inherited = {name:parent[name] for name in ('source_gate','source_r0_rear_geometry','wrist_levels',
                 'garment_entry_levels','forearm_positions','covered_white_stripes','last_draw_side')}
    frame = folder/'frames'/f'{step:06d}.jpg'
    return dict(schema=sources.SCHEMA,kind='recorded_terminal',periodic_source=True,operator_selected=True,
                terminal_continuity=False,physically_verified_end=False,original_fresh_evaluation=False,
                recheck_terminal_support=False,post_action_review_pending=False,target_run=target,branch_lane=lane,
                source_run=donor,source_group=sources.ORIGIN,source_step=step,slot_observation_step=step,
                source_display_step=step,display_step_offset=0,r0_autonomous_review=True,r0_crown_continue=True,
                r0_approach_and_lower=True,anchor_robot=0,source_guidance_phase=profile['phase'],
                source_r1_vertical_yellow_grasp=True,source_r0_lower_only=True,
                reference_pose=pose,reference_review=restore,simulation_time_s=selected_record['simulation_time_s'],
                review_slot=selected_record,source_frame=frame.relative_to(out).as_posix(),
                source_frame_sha256=selected_record['frame_sha256'],slot_path=practice.out_path(selected_slot),
                slot_sha256=selected_record['slot_sha256'],slot_receipt_sha256=selected_record['receipt_sha256'],
                terminal_record=terminal_path.relative_to(out).as_posix(),terminal_record_sha256=sha256(terminal_path),
                source_report_sha256=sha256(report_path),source_actions_sha256=actions_hash,
                parent_source=parent_relative,parent_source_sha256=parent_hash,
                source_operator_stop_note=profile['operator_note_id'],source_operator_stop_note_sha256=sha256(note_path),
                **inherited,**capture)
