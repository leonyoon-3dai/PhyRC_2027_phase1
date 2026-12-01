"""Hash-bound starting conditions for independent Atlas branches and their verified ends."""
import json
import os
from pathlib import Path
import tempfile

import h5py
import numpy as np

from participant.collection.checkpoint import verify_checkpoint, sha256
from participant.collection.continuation import load_replay_prefix
from participant.ops import atlas_restore_practice as practice

ORIGIN = 'atlas-demo0026-a01'
SCHEMA = 'phyrc-atlas-branch-source-v1'


def put_new(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    content = (json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+'\n').encode()
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as stream:
        os.fchmod(stream.fileno(),0o640)
        stream.write(content)
    temp = Path(stream.name)
    try:
        try:
            os.link(temp,path)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes()!=content:
                raise ValueError('Existing frozen branch source has different contents')
            if not path.stat().st_mode & 0o040:
                path.chmod(0o640)
    finally:
        temp.unlink()
    return path


def original_sources():
    out=practice.OUT
    result={}
    trace=out/'operator-traces'/ORIGIN
    capture=out/'collections'/ORIGIN
    index=practice.read(trace/'replay-checkpoints.json')['milestones']
    replay=load_replay_prefix(practice.ROOT,ORIGIN,239)
    probes=[json.loads(line) for line in (trace/'decisions.jsonl').read_bytes().splitlines() if line]
    for step,kind in ((239,'seed_prefix'),(203,'snapshot')):
        frame=trace/'segment-frames'/f'{step:06d}.jpg'
        probe=next(r for r in probes if r.get('type')=='atlas_probe' and r.get('settled_step')==step)
        with h5py.File(capture/'policy.hdf5','r') as h:
            obs=h['data/demo_0/next_obs']
            pose={k:np.asarray(obs[k][step-1]).reshape(2,-1).tolist() for k in practice.POSE_FIELDS}
        source=dict(schema=SCHEMA,kind=kind,source_run=ORIGIN,source_group=ORIGIN,source_step=step,
            source_gate='carried_to_hands',source_frame=frame.relative_to(out).as_posix(),source_frame_sha256=sha256(frame),
            reference_pose=pose,reference_review=probe,source_policy_sha256=replay.public_lineage['source_policy_sha256'],
            source_validation_sha256=replay.public_lineage['source_validation_sha256'],source_transitions=278,
            reset_seed=replay.trusted_metadata['reset_seed'],original_start='nearest_table',
            wrist_levels=dict(left_wrist=0,right_wrist=0),original_fresh_evaluation=False)
        if kind=='snapshot':
            receipt=index['carried_to_hands']['receipt']
            slot=out/Path(receipt['slot_path']).relative_to('/output')
            if verify_checkpoint(slot,source_group=ORIGIN)!=receipt or receipt['observation_step']!=step:
                raise ValueError('Original 26/203 held checkpoint identity mismatch')
            source.update(slot_path=receipt['slot_path'],slot_sha256=receipt['slot_sha256'],slot_receipt_sha256=sha256(slot.parent/'receipt.json'))
        else:
            import hashlib
            source.update(prefix_steps=step,prefix_action_sha256=hashlib.sha256(replay.actions.tobytes()).hexdigest())
        filename='26-prefix-239.json' if kind=='seed_prefix' else '26-slot-203.json'
        result[kind]=put_new(out/'atlas-branches/sources'/filename,source)
    return result


def read_source(path):
    path=path.absolute()
    if path.resolve()!=path:
        raise ValueError('Branch source path must be canonical')
    data=practice.read(path)
    out=practice.OUT
    originals=out/'atlas-branches/sources'
    if data['schema']!=SCHEMA or data['source_group']!=ORIGIN:
        raise ValueError('Invalid branch lineage')
    if path.parent==originals:
        if path!=original_sources()[data['kind']]:
            raise ValueError('Unrecognized original branch source')
    elif path.parent.parent==out/'atlas-continuations' and practice.RUN.fullmatch(path.parent.name) and path.name=='end-source.json':
        receipt=practice.read(path.parent/'end-validation.json')
        if (data['kind']!='verified_end' or data['source_run']!=path.parent.name or receipt.get('qualified') is not True
                or data['end_validation_sha256']!=sha256(path.parent/'end-validation.json')
                or receipt['slot_sha256']!=data['slot_sha256'] or receipt['wrist_levels']!=data['wrist_levels']
                or receipt['source_gate']!=data['source_gate'] or data['source_step']!=receipt['local_step']):
            raise ValueError('Branch end lacks its verified cold reset')
        parent=out/data['parent_source']
        if (parent==path or parent.resolve()!=parent or out not in parent.parents
                or sha256(parent)!=data['parent_source_sha256']):
            raise ValueError('Changed branch parent source')
        qc_path=path.parent/'rollout/validation.json'
        qc=practice.read(qc_path)
        if (sha256(qc_path)!=receipt['suffix_qc_sha256'] or not qc.get('quality_passed')
                or qc['validated_transitions']!=data['source_step']
                or any(sha256(path.parent/'rollout'/name)!=qc['sha256'][name] for name in ('policy.hdf5','audit.hdf5'))):
            raise ValueError('Branch end capture QC differs')
        key=f"branch-end-{data['source_step']:06d}"
        expected=path.parent/'rollout/checkpoints'/key/('slot_'+key+'.npz')
        pictures=[path.parent/'frames'/f"{data['source_step']:06d}.jpg",
                  path.parent/'end-validation/restored.jpg',path.parent/'end-validation/settled.jpg']
        proof=receipt['review']
        if (data['slot_path']!=practice.out_path(expected) or data['source_frame']!=pictures[0].relative_to(out).as_posix()
                or any(f.is_symlink() for f in pictures) or [sha256(f) for f in pictures]!=receipt['frames_sha256']
                or not practice.within_pose_limit(receipt['reset_drift']) or not proof['verified_support']
                or not proof['target_attained'] or any(proof['wrist_levels'][s]<v for s,v in data['wrist_levels'].items())):
            raise ValueError('Verified end no longer matches its independent physical review')
    else:
        raise ValueError('Unsupported source path')
    frame=out/data['source_frame']
    if frame.resolve()!=frame or out not in frame.parents or sha256(frame)!=data['source_frame_sha256']:
        raise ValueError('Branch source camera frame differs')
    if data['kind']!='seed_prefix':
        slot=out/Path(data['slot_path']).relative_to('/output')
        receipt=verify_checkpoint(slot,source_group=data['source_group'])
        if (receipt['slot_sha256']!=data['slot_sha256'] or receipt['observation_step']!=data['source_step']
                or sha256(slot.parent/'receipt.json')!=data['slot_receipt_sha256']):
            raise ValueError('Branch source physical checkpoint differs')
    return data


if __name__=='__main__':
    for kind,path in original_sources().items():
        print(kind,path)
