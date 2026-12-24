"""CPU-only equality checks on documented public observations."""
from copy import deepcopy
import json
import os
from pathlib import Path

import h5py
import numpy as np
import pytest

from . import nemesis_state as state


def _write(path, obj):
    path.write_text(json.dumps(obj, allow_nan=False) + '\n')


def _job(base, number, *, edit=None, restored=True, code='controller'):
    name = f'dev18207_{number:012x}'
    job = base/'runs'/f'{number:06d}'
    result = base/'B'/'output'/'rsi50'/name/'result'
    job.mkdir(parents=True)
    result.mkdir(parents=True)
    source = None
    if restored:
        parent = 'dev18207_aaaabbbbcccc'
        receipt = result.parent.parent/parent/'slots'/'1673'/'receipt.json'
        receipt.parent.mkdir(parents=True, exist_ok=True)
        _write(receipt, dict(parent=parent, step=1673, observation_sha256='a'*64,
                             slot_sha256='b'*64, exact_physics_checkpoint=False))
        # The private scene itself is deliberately absent.
        source = dict(at=1673, run=parent, root=parent, frame='a'*64,
                      digest=state._file(receipt))
    _write(job/'launch.json', dict(id=number,run=name,lane='B',source=source,
        cp3='c'*40,image='sha256:'+'d'*64,seed=18207,friction=.5,
        policy={'actor.py':state._digest(code)},files={'sim.py':'e'*64,'port.txt':str(number)}))
    data = {key:np.zeros(shape,dtype=dtype) for key,(dtype,shape) in state.RGBD_FIELDS.items()}
    if edit:
        edit(data)
    with h5py.File(result/'rgbd.hdf5','w') as f:
        f.attrs.update(complete=True, branch=restored, n_obs=2, n_actions=1, policy_hz=20)
        for k,a in data.items():
            ds = f.create_dataset(k,shape=(2,*a.shape),dtype=a.dtype,compression='lzf')
            ds[0] = a
            if k == 'rgb':
                ds[1,0,0,0,0] = number
    _write(job/'commands.jsonl',dict(step=0,frame=state.obs_hash(data)))
    _write(result/'completion.json',dict(run=name,steps=1,valid=True))
    return job,result.parent


def test_equal_public_start_never_promises_physics(tmp_path):
    job,path = _job(tmp_path,1)
    a = state.capture(job)
    assert a==state.capture(path)==json.loads(json.dumps(a,allow_nan=False))
    assert not state.compare(a,a)['distinct_runs']
    b = state.capture(_job(tmp_path,2)[0])
    comparison = state.compare(a,b)
    assert comparison['distinct_runs'] and comparison['observed_match']
    assert comparison['context_match'] and not comparison['strict']
    assert 'FEM' in comparison['reason']
    assert not a['physics']['complete'] and str(tmp_path) not in json.dumps(a)


def test_actor_code_and_origin_separate_from_observations(tmp_path):
    a = state.capture(_job(tmp_path,1)[0])
    b = state.capture(_job(tmp_path,2,restored=False,code='replacement')[0])
    diff = state.compare(a,b)
    assert diff['observed_match'] and not diff['context_match']
    assert diff['match']['environment']
    assert not diff['match']['policy'] and not diff['match']['source']


def test_assignment_is_separate_from_policy_and_environment(tmp_path):
    a = state.capture(_job(tmp_path,1)[0])
    job,_ = _job(tmp_path,2)
    launch = job/'launch.json'
    m = state._read(launch)
    m['test'] = dict(mode='independent')
    _write(launch,m)
    diff = state.compare(a,state.capture(job))
    assert diff['context_match'] and not diff['match']['assignment']
    m['model'] = 'changed'
    m['seed'] += 1
    _write(launch,m)
    diff = state.compare(a,state.capture(job))
    assert diff['observed_match'] and not diff['context_match']
    assert not diff['match']['policy'] and not diff['match']['environment']


def test_differences_are_assigned_to_camera_and_robot(tmp_path):
    def perturb(obs):
        obs['depth_valid'][3,0,0,0] = True
        obs['joint_velocity'][1,3] = np.nextafter(np.float32(0),np.float32(1))
    a = state.capture(_job(tmp_path,1)[0])
    b = state.capture(_job(tmp_path,2,edit=perturb)[0])
    out = state.compare(a,b)
    assert not out['observed_match'] and out['context_match']
    assert out['differences']==dict(cameras=['R0_head'],robots=['R1'],
                                    fields=['depth_valid','joint_velocity'])


def test_incomplete_or_mutated_capture_never_matches(tmp_path):
    a = state.capture(_job(tmp_path,1)[0])
    bad = deepcopy(a)
    bad['fields']['depth'] = 'damaged'
    for obj in [None,{},bad]:
        out = state.compare(obj,obj)
        assert not out['strict'] and not out['observed_match']


def test_missing_provenance_or_corrupt_boundary(tmp_path):
    job,path = _job(tmp_path,1)
    with h5py.File(path/'result'/'rgbd.hdf5','r+') as f:
        f['depth'][0,0,0,0,0]=.01
    with pytest.raises(ValueError,match='boundary'):
        state.capture(job)
    m = state._read(job/'launch.json')
    m['source']['digest'] = '0'*64
    _write(job/'launch.json',m)
    with pytest.raises(ValueError,match='receipt'):
        state.capture(job)


def test_archived_identical_slot_distinct_fresh_observations():
    base = os.environ.get('PHYRC_NEMESIS_ARCHIVE')
    if not base:
        pytest.skip('Set PHYRC_NEMESIS_ARCHIVE to the closed B lane archive')
    a,b,c = [state.capture(Path(base)/'runs'/f'{n:06d}') for n in (2,3,4)]
    same_slot = state.compare(a,c)
    assert same_slot['context_match'] and same_slot['distinct_runs']
    assert not same_slot['strict'] and not same_slot['observed_match']
    assert set(same_slot['differences']['cameras'])==set(state.CAMERAS)
    assert same_slot['differences']['robots']==['R0','R1']
    assert not state.compare(a,b)['match']['source']
