"""Validate the periodic held-grip source for opening R1 before R0 withdraws."""

from pathlib import Path

import h5py
import numpy as np

from participant.ops import (
    atlas_branch_campaign as campaign, atlas_branch_source as sources, atlas_restore_practice as practice,
    atlas_review_slot_source as periodic,
)
from participant.ops.atlas_evidence_hash import sha256
from participant.ops.atlas_r0_back_r1_forward_source import _checkpoint_record
from participant.ops.atlas_r1_counterclockwise_operator_source import _verify_stop, _verify_terminal
from participant.ops.atlas_recorded_terminal import matches_native_settle
from participant.ops.atlas_shared_forward_held import SPEED


def _capture(rollout, report, actions, record, total):
    policy, audit, validation = (rollout/name for name in ('policy.hdf5','audit.hdf5','validation.json'))
    qc = practice.read(validation)
    hashes = qc['sha256']
    if (any(path.resolve()!=path for path in (policy,audit,validation))
            or report.get('capture_qc') is not True or qc.get('quality_passed') is not True
            or qc.get('total_transitions') != total or qc.get('validated_transitions') != total
            or any(sha256(path) != hashes.get(path.name) for path in (policy,audit))):
        raise ValueError('R1 release requires the original completed two-base native capture')
    with h5py.File(policy,'r') as file:
        episode = file['data/demo_0']
        native, after = episode['actions'], episode['next_obs']
        command = np.zeros((2,9),dtype=native.dtype)
        command[:,0] = [-SPEED,SPEED]
        if len(native) != total or after['simulation_time_s'][total-1,0] != report['acknowledged_simulation_time_s']:
            raise ValueError('The preceding two-base capture length or clock differs from the stopped run')
        settled = 0
        selected = None
        for index,item in enumerate(actions):
            start,end,boundary = (item.get(key) for key in ('start_step','action_end_step','settled_step'))
            if (start != settled or end != start+2 or boundary != end+2 or boundary > total
                    or item.get('index') != index or item.get('operator_authorized') is not True
                    or item.get('phase') != 'r0_back_r1_forward' or item.get('neutral_steps') != 2
                    or not np.array_equal(np.asarray(item.get('applied_action'),dtype=native.dtype),command)
                    or not matches_native_settle(episode,item,start,end,boundary,expected_grips=(True,True))):
                raise ValueError('The preceding capture differs from the authorized R0 backward and R1 forward actions')
            if boundary == record['step']:
                selected = item
            settled = boundary
        if (settled != total or selected is None or selected.get('review_slot') != record
                or selected.get('native_latch_counts') != [256,256]
                or selected.get('original_native_attachments_retained') != [True,True]
                or after['simulation_time_s'][record['step']-1,0] != record['simulation_time_s']):
            raise ValueError('R1 release requires the selected settled checkpoint with both original holds')
        pose = practice.recorded_pose({name:after[name][record['step']-1] for name in practice.POSE_FIELDS})
    return pose, dict(source_validation_sha256=sha256(validation),source_policy_sha256=hashes[policy.name],
                      source_audit_sha256=hashes[audit.name])


def descriptor(out, donor, step, target, lane):
    profile = campaign.R1_RELEASE_R0_BACK_SOURCES[target]
    if ((donor,step,lane)!=(profile['donor'],profile['step'],profile['lane'])
            or donor!=profile['previous'] or profile.get('periodic_source') is not True):
        raise ValueError('R1 release requires its selected lane and native periodic step')
    folder=out/'atlas-continuations'/donor
    report_path,actions_path=folder/'report.json',folder/'actions.json'
    report,actions=(practice.read(path) for path in (report_path,actions_path))
    total=report.get('acknowledged_steps')
    parent_relative=campaign.R0_BACK_R1_FORWARD_SOURCES[donor]['path']
    parent_path=out/parent_relative
    parent=sources.read_source(parent_path)
    parent_hash,actions_hash=sha256(parent_path),sha256(actions_path)
    restore=report.get('source_check') or {}
    if (any(path.resolve()!=path for path in (report_path,actions_path))
            or report.get('schema')!='phyrc-atlas-paired-branch-v1' or report.get('run_id')!=donor
            or report.get('branch_lane')!=lane or report.get('source_group')!=sources.ORIGIN
            or report.get('activity')!='closed' or report.get('status')!='operator_feedback'
            or report.get('closure_reason')!='r0_back_r1_forward_operator_feedback'
            or report.get('error') is not None or report.get('physical_started') is not True
            or total!=profile['previous_terminal_step'] or not step<=total
            or report.get('review_every_transitions')!=40 or report.get('save_review_slots') is not True
            or report.get('source_r0_back_r1_forward') is not True
            or report.get('r0_back_r1_forward_native_latch_counts')!=[256,256]
            or report.get('r0_back_r1_forward_original_attachments_retained')!=[True,True]
            or report.get('actions_sha256')!=actions_hash or report.get('parent_source')!=parent_relative
            or report.get('parent_source_sha256')!=parent_hash or report.get('source_identity_sha256')!=parent_hash
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'),report.get('source_gate'))
                != (parent['source_run'],parent['source_step'],parent['slot_sha256'],parent['source_gate'])
            or parent.get('target_run')!=donor or parent.get('branch_lane')!=lane
            or parent.get('source_r0_back_r1_forward') is not True
            or restore.get('review_kind')!='r0_back_r1_forward_native_restore'
            or restore.get('native_restore_checked') is not True or restore.get('verdict')!='native_pose_and_jaws_match'):
        raise ValueError('R1 release requires the stopped two-base run with its original holds')
    note_path=_verify_stop(out,folder,report,profile,step,total)
    terminal_slot,terminal_path=_verify_terminal(out,folder,report,profile,total)
    record,slot=_checkpoint_record(out,donor,report,step)
    if record['slot_sha256']!=profile['slot_sha256']:
        raise ValueError('R1 release differs from the pinned periodic checkpoint')
    original_slot=out/Path(parent['slot_path']).relative_to('/output')
    for saved in (slot,terminal_slot):
        periodic.verify_r1_holding_attachments(saved,original_slot,[256,256])
    pose,capture=_capture(folder/'rollout',report,actions,record,total)
    inherited={name:parent[name] for name in ('source_gate','source_r0_rear_geometry','wrist_levels',
               'garment_entry_levels','forearm_positions','covered_white_stripes','last_draw_side')}
    frame=folder/'frames'/f'{step:06d}.jpg'
    return dict(schema=sources.SCHEMA,kind='recorded_terminal',periodic_source=True,operator_selected=True,
                terminal_continuity=False,physically_verified_end=False,original_fresh_evaluation=False,
                recheck_terminal_support=False,post_action_review_pending=False,target_run=target,branch_lane=lane,
                source_run=donor,source_group=sources.ORIGIN,source_step=step,slot_observation_step=step,
                source_display_step=step,display_step_offset=0,r0_autonomous_review=True,r0_crown_continue=True,
                r0_approach_and_lower=True,anchor_robot=0,source_guidance_phase=profile['phase'],
                source_r1_vertical_yellow_grasp=True,source_r1_release_r0_back=True,
                reference_pose=pose,reference_review=restore,simulation_time_s=record['simulation_time_s'],
                review_slot=record,source_frame=frame.relative_to(out).as_posix(),
                source_frame_sha256=record['frame_sha256'],slot_path=practice.out_path(slot),
                slot_sha256=record['slot_sha256'],slot_receipt_sha256=record['receipt_sha256'],
                terminal_record=terminal_path.relative_to(out).as_posix(),terminal_record_sha256=sha256(terminal_path),
                source_report_sha256=sha256(report_path),source_actions_sha256=actions_hash,
                parent_source=parent_relative,parent_source_sha256=parent_hash,
                source_operator_stop_note=profile['operator_note_id'],source_operator_stop_note_sha256=sha256(note_path),
                **inherited,**capture)
