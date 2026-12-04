"""Hash-bound starting conditions for independent Atlas branches and their verified ends."""
import json
import os
from pathlib import Path
import re
import tempfile

import h5py
import numpy as np

from participant.collection.atlas_garment_entry import EMPTY as NO_ENTRY
from participant.collection.atlas_forearm_draw import EMPTY as NO_FOREARM
from participant.collection import atlas_white_stripe as stripe
from participant.collection.checkpoint import verify_checkpoint
from participant.ops.atlas_evidence_hash import sha256
from participant.collection.continuation import load_replay_prefix
from participant.ops import atlas_restore_practice as practice

ORIGIN = 'atlas-demo0026-a01'
SCHEMA = 'phyrc-atlas-branch-source-v1'


def matching_reconstruction_descriptor(computed, archived):
    """Accept host roundoff only in derived reconstruction rotation diagnostics."""
    if computed == archived:
        return True
    if not isinstance(archived, dict) or computed.keys() != archived.keys():
        return False
    if any(value != archived[key] for key, value in computed.items() if key != 'source_reconstruction'):
        return False

    rotation_fields = {'base_pose_world_rotation_deg', 'grasp_pose_base_rotation_deg'}

    def compare(left, right):
        if left == right:
            return True
        if not isinstance(left, dict) or not isinstance(right, dict) or left.keys() != right.keys():
            return False
        for key, value in left.items():
            other = right[key]
            if (key in rotation_fields and isinstance(value, list) and isinstance(other, list)
                    and len(value) == len(other) == 2
                    and all(type(item) in (float, int) for item in (*value, *other))):
                if not np.allclose(value, other, rtol=0., atol=1e-12):
                    return False
            elif not compare(value, other):
                return False
        return True

    return compare(computed.get('source_reconstruction'), archived.get('source_reconstruction'))


def stripe_frames(out,landmarks):
    if not isinstance(landmarks,dict) or not set(landmarks)<=set(stripe.SIDES):
        raise ValueError('Unknown anatomical white stripe references')
    frames={}
    for side,ref in landmarks.items():
        if (not isinstance(ref,dict) or set(ref)!={'ordinal','run_id','step','sha256'}
                or type(ref['ordinal']) is not int or ref['ordinal']<1 or type(ref['step']) is not int or ref['step']<0
                or not isinstance(ref['run_id'],str) or not practice.RUN.fullmatch(ref['run_id'])
                or not isinstance(ref['sha256'],str) or not re.fullmatch('[0-9a-f]{64}',ref['sha256'])):
            raise ValueError('Malformed white stripe reference')
        p=out/'atlas-continuations'/ref['run_id']/'frames'/f'{ref["step"]:06d}.jpg'
        if p.resolve()!=p or not p.is_file() or sha256(p)!=ref['sha256']:
            raise ValueError('White stripe reference differs from its native boundary')
        frames[side]=p
    return frames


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
    reconstructed_grasp=path==out/'atlas-branches/reconstructed/234-step-000300/source.json'
    reconstructed_grasp_entry=path==out/'atlas-branches/reconstructed/234-step-000300/source-for-0238-a01.json'
    reconstructed_grasp_retry=path==out/'atlas-branches/reconstructed/234-step-000300/source-for-0238-a02.json'
    verified_grasp_replay=reconstructed_grasp or reconstructed_grasp_entry or reconstructed_grasp_retry
    verified_release_replay=path==out/'atlas-branches/reconstructed/243-step-000060/source.json'
    verified_lower_from_forward_replay=path==out/'atlas-branches/reconstructed/256-step-000020/source.json'
    if data['schema']!=SCHEMA or data['source_group']!=ORIGIN:
        raise ValueError('Invalid branch lineage')
    if path.parent==originals:
        if path!=original_sources()[data['kind']]:
            raise ValueError('Unrecognized original branch source')
    elif path==out/'atlas-branches/reconstructed/171-step-000004/source.json':
        from participant.ops import atlas_reconstruct_front_orbit as reconstruction

        if not matching_reconstruction_descriptor(reconstruction.descriptor(out), data):
            raise ValueError('Unrecognized reconstructed Atlas 171 starting pose')
    elif path==out/'atlas-branches/reconstructed/171-step-000004/source-for-0173-a02.json':
        from participant.ops import atlas_reconstruct_front_orbit as reconstruction

        if not matching_reconstruction_descriptor(reconstruction.retry_descriptor(out), data):
            raise ValueError('Unrecognized Atlas 173 pre-physics retry source')
    elif verified_release_replay:
        from participant.ops import atlas_reconstruct_r1_release as reconstruction

        if not matching_reconstruction_descriptor(reconstruction.descriptor(out), data):
            raise ValueError('Unrecognized Atlas 243 reconstructed source')
    elif verified_lower_from_forward_replay:
        from participant.ops import atlas_reconstruct_r0_lower_from_forward as reconstruction

        if not matching_reconstruction_descriptor(reconstruction.descriptor(out), data):
            raise ValueError('Unrecognized Atlas 256 reconstructed source')
    elif verified_grasp_replay:
        from participant.ops import atlas_reconstruct_r1_grasp as reconstruction

        validate = (reconstruction.entry_retry_descriptor if reconstructed_grasp_retry else
                    reconstruction.entry_descriptor if reconstructed_grasp_entry else reconstruction.descriptor)
        validated = validate(out)
        if not matching_reconstruction_descriptor(validated, data):
            raise ValueError('Reconstructed R1 grasp source differs from the validated native replay')
    elif path.parent==out/'atlas-branches/review-slots':
        from participant.ops import atlas_review_slot_source
        atlas_review_slot_source.validate(path,data)
    elif data.get('source_r1_lower_then_yaw') is True:
        from participant.ops import atlas_r1_lower_then_yaw_source

        atlas_r1_lower_then_yaw_source.validate(path,data)
    elif data.get('source_post_close_translation_steps') is not None:
        from participant.ops import atlas_post_close_translation
        atlas_post_close_translation.validate(path, data)
    elif data.get('source_r1_forward_operator') is True:
        from participant.ops import atlas_r1_forward_operator_source

        atlas_r1_forward_operator_source.validate(path,data)
    elif data.get('source_r0_orbit_back_lower') is True:
        from participant.ops import atlas_branch_campaign, atlas_r0_lower_after_forward_source

        target = data.get('target_run')
        profile = atlas_branch_campaign.R0_ORBIT_BACK_LOWER_SOURCES.get(target)
        if not profile or path != out/profile['path'] or data != atlas_r0_lower_after_forward_source.terminal_descriptor(out,target):
            raise ValueError('Clockwise backward arc source differs from the exact approved terminal')
    elif data['kind']=='recorded_terminal':
        from participant.ops import atlas_recorded_terminal
        atlas_recorded_terminal.validate(path,data)
    elif data['kind']=='reconstructed_terminal':
        from participant.ops import atlas_reconstruct_terminal as reconstruction
        evidence=out/data['derivation_report']
        if (path!=out/reconstruction.DIRECTORY/'source.json' or evidence.resolve()!=evidence
                or evidence.name!='report.json' or evidence.parent.parent!=path.parent
                or evidence.parent.name not in ('attempt-01','attempt-02')
                or reconstruction.descriptor(evidence.parent)!=data):
            raise ValueError('Unrecognized reconstructed manual starting pose')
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
        total=qc['validated_transitions']
        if (sha256(qc_path)!=receipt['suffix_qc_sha256'] or not qc.get('quality_passed')
                or not 0<data['source_step']<=total or qc.get('total_transitions',total)!=total
                or any(sha256(path.parent/'rollout'/name)!=qc['sha256'][name] for name in ('policy.hdf5','audit.hdf5'))):
            raise ValueError('Branch end capture QC differs')
        key=f"branch-end-{data['source_step']:06d}"
        expected=path.parent/'rollout/checkpoints'/key/('slot_'+key+'.npz')
        pictures=[path.parent/'frames'/f"{data['source_step']:06d}.jpg",
                  path.parent/'end-validation/restored.jpg']
        if data['source_gate']=='full_dressing_visual':
            if receipt['neutral_steps']!=10:
                raise ValueError('Full dressing handoff requires its complete 0.5 second hold')
            pictures.extend(path.parent/'end-validation'/f'hold-{n:02d}.jpg' for n in range(1,10))
        pictures.append(path.parent/'end-validation/settled.jpg')
        proof=receipt['review']
        garment=data.get('garment_entry_levels',NO_ENTRY)
        cold_garment=proof.get('garment_entry_levels',NO_ENTRY)
        positions=data.get('forearm_positions',NO_FOREARM)
        cold_positions=proof.get('forearm_positions',NO_FOREARM)
        landmarks=data.get('covered_white_stripes',{})
        stripe_frames(out,landmarks)
        inherited=practice.read(parent).get('covered_white_stripes',{})
        if (landmarks!=receipt.get('covered_white_stripes',{}) or not stripe.retained(landmarks,proof)
                or any(s not in landmarks or landmarks[s]['ordinal']<ref['ordinal'] for s,ref in inherited.items())
                or any(ref!=inherited.get(s) and (ref['run_id']!=data['source_run'] or ref['step']>=data['source_step']
                       or ref['ordinal']<=inherited.get(s,{}).get('ordinal',0)) for s,ref in landmarks.items())):
            raise ValueError('Covered white stripe differs from its independent cold review or source lineage')
        if (data['slot_path']!=practice.out_path(expected) or data['source_frame']!=pictures[0].relative_to(out).as_posix()
                or any(f.is_symlink() for f in pictures) or [sha256(f) for f in pictures]!=receipt['frames_sha256']
                or not practice.within_pose_limit(receipt['reset_drift']) or not proof['verified_support']
                or not proof['target_attained'] or any(proof['wrist_levels'][s]<v for s,v in data['wrist_levels'].items())
                or garment!=receipt.get('garment_entry_levels',NO_ENTRY) or set(garment)!=set(NO_ENTRY)
                or any(type(v) is not int or not 0<=v<=2 or cold_garment.get(s,-1)<v for s,v in garment.items())
                or positions!=receipt.get('forearm_positions',NO_FOREARM) or set(positions)!=set(NO_FOREARM)
                or data.get('last_draw_side')!=receipt.get('last_draw_side') or data.get('last_draw_side') not in (None,*NO_FOREARM)
                or any(type(v) not in (float,int) or not 0<=v<=1 or cold_positions.get(s,-1)<v for s,v in positions.items())):
            raise ValueError('Verified end no longer matches its independent physical review')
    else:
        raise ValueError('Unsupported source path')
    frame=out/data['source_frame']
    if frame.resolve()!=frame or out not in frame.parents or sha256(frame)!=data['source_frame_sha256']:
        raise ValueError('Branch source camera frame differs')
    if data['kind']!='seed_prefix':
        slot=out/Path(data['slot_path']).relative_to('/output')
        receipt=verify_checkpoint(slot,source_group=data['source_group'])
        expected_step=(0 if data['kind']=='reconstructed_terminal' else
                       data['slot_observation_step'] if (verified_grasp_replay or verified_release_replay
                                                       or verified_lower_from_forward_replay)
                       else data['source_step'])
        if (receipt['slot_sha256']!=data['slot_sha256'] or receipt['observation_step']!=expected_step
                or sha256(slot.parent/'receipt.json')!=data['slot_receipt_sha256']):
            raise ValueError('Branch source physical checkpoint differs')
        if data['kind']=='verified_end' and (receipt['key']!=key or receipt['slot_path']!=practice.out_path(expected)
                or receipt.get('run_id','rollout')!='rollout'):
            raise ValueError('Verified physical checkpoint belongs to a different branch')
    return data


if __name__=='__main__':
    for kind,path in original_sources().items():
        print(kind,path)
