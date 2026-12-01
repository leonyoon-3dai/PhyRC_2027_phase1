"""Freeze the operator-selected physical #37 final boundary as a branch start."""
from pathlib import Path

import h5py

from participant.collection.checkpoint import sha256, verify_checkpoint
from participant.ops import atlas_branch_source as sources, atlas_restore_practice as practice


RUN = 'atlas-demo0037-a01'
STEP = 9
RELATIVE = Path('atlas-branches/selected/37-terminal-000009.json')
SLOT_SHA256 = '22aa8445d92ba6cd00a118c7ceac6aafc15fb360409e8ff71cc90f40f5a6125e'


def evidence():
    out = practice.OUT
    folder = out/'atlas-continuations'/RUN
    capture = folder/'rollout'
    terminal_path = folder/'terminal-slot.json'
    report_path = folder/'report.json'
    validation = capture/'validation.json'
    policy, audit = capture/'policy.hdf5',capture/'audit.hdf5'
    frame = folder/'frames'/f'{STEP:06d}.jpg'
    key = f'terminal-{STEP:06d}'
    slot = capture/'checkpoints'/key/f'slot_{key}.npz'
    paths = (terminal_path,report_path,validation,policy,audit,frame,slot)
    if any(path.resolve() != path or not path.is_file() for path in paths):
        raise ValueError('Selected physical #37 source or canonical evidence is missing')
    terminal = practice.read(terminal_path)
    report = practice.read(report_path)
    qc = practice.read(validation)
    receipt = verify_checkpoint(slot,source_group=sources.ORIGIN)
    review = report['last_review']
    levels = dict(left_wrist=0,right_wrist=0)
    clock = terminal['simulation_time_s']
    if (terminal.get('schema') != 'phyrc-atlas-terminal-slot-v1' or terminal.get('saved') is not True
            or terminal.get('physically_verified_end') is not False or terminal['source_group'] != sources.ORIGIN
            or terminal['run_id'] != RUN or terminal['step'] != STEP or terminal['sha256'] != SLOT_SHA256
            or terminal['slot_path'] != slot.relative_to(out).as_posix() or terminal['frame_sha256'] != sha256(frame)
            or terminal['receipt_sha256'] != sha256(slot.parent/'receipt.json') or receipt['run_id'] != RUN
            or receipt['slot_path'] != practice.out_path(slot) or receipt['key'] != key
            or receipt['observation_step'] != STEP or receipt['episode_tick'] != 12*STEP
            or receipt['simulation_time_s'] != clock or receipt['world_time_s'] != clock or receipt['slot_sha256'] != SLOT_SHA256):
        raise ValueError('Selected physical #37 slot differs from its final receipt, clock or camera')
    if (not report.get('finished_utc') or report.get('capture_qc') is not True or report.get('status') != 'uncertain'
            or report['run_id'] != RUN or report['acknowledged_steps'] != STEP or report['acknowledged_simulation_time_s'] != clock
            or report.get('parent_source') != 'atlas-branches/sources/26-prefix-239.json'
            or sha256(out/report['parent_source']) != report['parent_source_sha256']
            or report.get('terminal_slot') != dict(saved=True,step=STEP,sha256=SLOT_SHA256)
            or report.get('start_gate') != 'carried_to_hands' or report.get('verified_end_source')
            or review.get('settled_step') != STEP or review.get('verified_support') is not True or review.get('wrist_levels') != levels
            or qc.get('quality_passed') is not True or qc.get('validated_transitions') != STEP or qc.get('total_transitions') != STEP
            or any(qc['sha256'].get(p.name) != sha256(p) for p in (policy,audit))):
        raise ValueError('Selected physical #37 source differs from its closed capture or settled review')
    with h5py.File(policy,'r') as h:
        episode = h['data/demo_0']
        obs = episode['next_obs']
        if len(episode['actions']) != STEP or float(obs['simulation_time_s'][-1,0]) != clock:
            raise ValueError('Selected physical #37 HDF5 clock or action count differs')
        pose = practice.recorded_pose({key:obs[key][-1] for key in practice.POSE_FIELDS})
    return dict(schema=sources.SCHEMA,kind='recorded_terminal',operator_selected=True,
                source_run=RUN,source_group=sources.ORIGIN,source_step=STEP,slot_observation_step=STEP,
                source_gate='carried_to_hands',wrist_levels=levels,reference_review=review,reference_pose=pose,
                source_frame=frame.relative_to(out).as_posix(),source_frame_sha256=terminal['frame_sha256'],
                slot_path=receipt['slot_path'],slot_sha256=SLOT_SHA256,slot_receipt_sha256=terminal['receipt_sha256'],
                simulation_time_s=clock,terminal_record=terminal_path.relative_to(out).as_posix(),
                terminal_record_sha256=sha256(terminal_path),source_report_sha256=sha256(report_path),
                source_validation_sha256=sha256(validation),source_policy_sha256=qc['sha256'][policy.name],
                source_audit_sha256=qc['sha256'][audit.name],parent_source=report['parent_source'],
                parent_source_sha256=report['parent_source_sha256'],original_fresh_evaluation=False,
                physically_verified_end=False)


def validate(path,data):
    if path != practice.OUT/RELATIVE or path.resolve() != path or data != evidence():
        raise ValueError('Selected #37 descriptor differs from the original recorded terminal evidence')
    return data


def create_source():
    path = sources.put_new(practice.OUT/RELATIVE,evidence())
    path.chmod(0o440)
    return path


if __name__ == '__main__':
    source = create_source()
    print(source, sha256(source))
