"""Freeze explicit operator-selected native endpoints for an independent start review."""
import argparse
from pathlib import Path

import h5py
import numpy as np

from participant.collection import atlas_forearm_draw as forearm

from participant.collection.checkpoint import sha256, verify_checkpoint
from participant.ops import atlas_branch_source as sources, atlas_restore_practice as practice


RUN = 'atlas-demo0037-a01'
STEP = 9
RELATIVE = Path('atlas-branches/selected/37-terminal-000009.json')
SLOT_SHA256 = '22aa8445d92ba6cd00a118c7ceac6aafc15fb360409e8ff71cc90f40f5a6125e'


# Only these explicitly selected historical endpoints may enter the campaign from a terminal receipt.
# Each tuple pins its local boundary, physical NPZ, and exact recorded parent descriptor.
PAIRED_SELECTIONS = {
    45: (43,'c84b24100e90993882d6ad4115971a72126b369fca36daff1deee8f932f7c53b',
         'atlas-branches/selected/37-terminal-000009.json','b42f4e33ebc54f33e984e4a7698825651512cbad789fa51b48a42a8d8bb5009b'),
    46: (42,'e46135475b7c936371d4cd685b07a0168fa12374e0f9e7afa1695813b9b8775f',
         'atlas-branches/reconstructed/35-terminal-000009/source.json','6ecab477ac2c188250ecb4a518eacb94c3bf801f603ea5bc05ff593e6c7961ec'),
}
SELECTION_PATHS = {37:RELATIVE,**{n:RELATIVE.parent/f'{n}-terminal-{row[0]:06d}.json' for n,row in PAIRED_SELECTIONS.items()}}


def supported_boundary(review,grips):
    grips=np.asarray(grips)
    return (grips.size==2 and np.all(grips==True) and review.get('verified_support') is True
            and review.get('contact_issue') in ('stable','occluded_lip')
            and all(forearm.supported(edge,set(review.get('views',()))) and edge.get('retained_after_settle') is True
                    for edge in ((review.get('forearm_evidence') or {}).get(side,{}) for side in forearm.SIDES)))


def evidence(number=37):
    if number not in SELECTION_PATHS:
        raise ValueError('Unrecognized recorded terminal selection')
    if number==37:
        run,step,slot_hash=RUN,STEP,SLOT_SHA256
        parent='atlas-branches/sources/26-prefix-239.json'
        parent_hash=None
    else:
        run=f'atlas-demo{number:04d}-a01'
        step,slot_hash,parent,parent_hash=PAIRED_SELECTIONS[number]
    out = practice.OUT
    folder = out/'atlas-continuations'/run
    capture = folder/'rollout'
    terminal_path = folder/'terminal-slot.json'
    report_path = folder/'report.json'
    validation = capture/'validation.json'
    policy, audit = capture/'policy.hdf5',capture/'audit.hdf5'
    frame = folder/'frames'/f'{step:06d}.jpg'
    key = f'terminal-{step:06d}'
    slot = capture/'checkpoints'/key/f'slot_{key}.npz'
    paths = (terminal_path,report_path,validation,policy,audit,frame,slot)
    if any(path.resolve() != path or not path.is_file() for path in paths):
        raise ValueError('Selected physical terminal source or canonical evidence is missing')
    terminal = practice.read(terminal_path)
    report = practice.read(report_path)
    qc = practice.read(validation)
    receipt = verify_checkpoint(slot,source_group=sources.ORIGIN)
    review = report['last_review']
    levels = dict(left_wrist=0,right_wrist=0)
    clock = terminal['simulation_time_s']
    if (terminal.get('schema') != 'phyrc-atlas-terminal-slot-v1' or terminal.get('saved') is not True
            or terminal.get('physically_verified_end') is not False or terminal['source_group'] != sources.ORIGIN
            or terminal['run_id'] != run or terminal['step'] != step or terminal['sha256'] != slot_hash
            or terminal['slot_path'] != slot.relative_to(out).as_posix() or terminal['frame_sha256'] != sha256(frame)
            or terminal['receipt_sha256'] != sha256(slot.parent/'receipt.json') or receipt['run_id'] != run
            or receipt['slot_path'] != practice.out_path(slot) or receipt['key'] != key
            or receipt['observation_step'] != step or receipt['episode_tick'] != 12*step
            or receipt['simulation_time_s'] != clock or receipt['world_time_s'] != clock or receipt['slot_sha256'] != slot_hash):
        raise ValueError('Selected physical terminal slot differs from its final receipt, clock or camera')
    if (not report.get('finished_utc') or report.get('capture_qc') is not True or report.get('status') != ('uncertain' if number==37 else 'budget_exhausted')
            or report['run_id'] != run or report['acknowledged_steps'] != step or report['acknowledged_simulation_time_s'] != clock
            or report.get('parent_source') != parent
            or (parent_hash is not None and report['parent_source_sha256']!=parent_hash)
            or (out/parent).resolve()!=out/parent or sha256(out/report['parent_source']) != report['parent_source_sha256']
            or report.get('terminal_slot') != dict(saved=True,step=step,sha256=slot_hash)
            or report.get('start_gate') != 'carried_to_hands' or report.get('verified_end_source')
            or review.get('settled_step') != step or review.get('verified_support') is not True or review.get('wrist_levels') != levels
            or qc.get('quality_passed') is not True or qc.get('validated_transitions') != step or qc.get('total_transitions') != step
            or any(qc['sha256'].get(p.name) != sha256(p) for p in (policy,audit))):
        raise ValueError('Selected physical terminal source differs from its closed capture or settled review')
    with h5py.File(policy,'r') as h:
        episode = h['data/demo_0']
        obs = episode['next_obs']
        if len(episode['actions']) != step or float(obs['simulation_time_s'][-1,0]) != clock:
            raise ValueError('Selected physical terminal HDF5 clock or action count differs')
        pose = practice.recorded_pose({key:obs[key][-1] for key in practice.POSE_FIELDS})
        if number in PAIRED_SELECTIONS:
            actions_path=folder/'actions.json'
            if (not report.get('physical_started') or report.get('closure_reason')!='draw_window_without_further_progress'
                    or report.get('source_identity_sha256')!=parent_hash or report.get('source_group')!=sources.ORIGIN
                    or actions_path.resolve()!=actions_path or sha256(actions_path)!=report.get('actions_sha256')
                    or review.get('source_anchor_lost') is not False or not supported_boundary(review,pose['gripper_close_command'])):
                raise ValueError('Closed native endpoint lacks intact, independently reviewed supports')
            last=practice.read(actions_path)[-1]
            start,end=last['start_step'],last['action_end_step']
            native=episode['actions']
            applied=np.asarray(last.get('applied_action'),dtype=native.dtype)
            if (last.get('independent_review')!=review or last.get('settled_step')!=step or not 0<=start<end==step-2
                    or review.get('start_step')!=start or review.get('action_end_step')!=end
                    or (last.get('decision') or {}).get('purpose')!=forearm.PURPOSE or applied.shape!=(2,9)
                    or not np.any(applied) or not np.all(native[start:end]==applied.reshape(18))
                    or np.any(native[end:step]) or not np.all(obs['gripper_close_command'][start:step])):
                raise ValueError('Native terminal action or two-step closed-grip settle differs from the review')
    data=dict(schema=sources.SCHEMA,kind='recorded_terminal',operator_selected=True,
                source_run=run,source_group=sources.ORIGIN,source_step=step,slot_observation_step=step,
                source_gate='carried_to_hands',wrist_levels=levels,reference_review=review,reference_pose=pose,
                source_frame=frame.relative_to(out).as_posix(),source_frame_sha256=terminal['frame_sha256'],
                slot_path=receipt['slot_path'],slot_sha256=slot_hash,slot_receipt_sha256=terminal['receipt_sha256'],
                simulation_time_s=clock,terminal_record=terminal_path.relative_to(out).as_posix(),
                terminal_record_sha256=sha256(terminal_path),source_report_sha256=sha256(report_path),
                source_validation_sha256=sha256(validation),source_policy_sha256=qc['sha256'][policy.name],
                source_audit_sha256=qc['sha256'][audit.name],parent_source=report['parent_source'],
                parent_source_sha256=report['parent_source_sha256'],original_fresh_evaluation=False,
                physically_verified_end=False)
    if number in PAIRED_SELECTIONS:
        data.update(recheck_terminal_support=True,source_actions_sha256=report['actions_sha256'])
    return data


def validate(path,data):
    number=next((n for n,relative in SELECTION_PATHS.items() if path==practice.OUT/relative),None)
    if number is None or path.resolve()!=path or data!=evidence(number):
        raise ValueError('Selected descriptor differs from the original recorded terminal evidence')
    return data


def create_source(number=37):
    data=evidence(number)
    path = sources.put_new(practice.OUT/SELECTION_PATHS[number],data)
    path.chmod(0o440)
    return path


if __name__ == '__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--demo',type=int,choices=sorted(SELECTION_PATHS),default=37)
    source = create_source(cli.parse_args().demo)
    print(source, sha256(source))
