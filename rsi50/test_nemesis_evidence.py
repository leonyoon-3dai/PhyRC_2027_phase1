"""All evidence fixtures stay local and use no model or simulator process."""
import json
from pathlib import Path

import h5py
import numpy as np
import pytest
from . import nemesis_evidence as ne


def write(path,doc):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(doc))


def lines(path,docs):
    path.write_text(''.join(json.dumps(d)+'\n' for d in docs))


@pytest.fixture
def job(tmp_path):
    j=tmp_path/'parallel/runs/000002'
    source=b"def guard(d):\n    if d < .049:\n        return 'too close'\n"
    code=tmp_path/'releases/previous/rsi50/actor.py'
    code.parent.mkdir(parents=True)
    code.write_bytes(source)
    write(j/'launch.json',dict(run='foo',lane='B',policy={'actor.py':ne._digest(source)}))
    write(j/'end.json',dict(start=123,end=133,wait=7.2))
    write(j/'closed.json',dict(finished=135))
    zero=np.zeros((2,9))
    cmd=zero.copy()
    cmd[1,0]=.01
    actions=np.array([cmd,zero])
    lines(j/'commands.jsonl',[dict(step=i,action=a) for i,a in enumerate([*actions.tolist(),None])])
    path=tmp_path/'parallel/B/output/rsi50/foo/result/rgbd.hdf5'
    path.parent.mkdir(parents=True)
    with h5py.File(path,'w') as f:
        f.attrs['complete']=True
        f['actions']=actions.astype(np.float32)
        f['previous_action']=np.array([zero,cmd,zero]).astype(np.float32)
        f['simulation_time_s']=np.array([2.,2.05,2.10])
        poses=np.zeros((3,2,7))
        poses[:,:,3]=1
        poses[1,1,0]=.004
        f['base_pose_world']=poses
        f['grasp_pose_base']=np.zeros_like(poses)
    lines(j/'decisions.jsonl',[dict(at=0,stage='wrists',physical_test='test fold',folder='0-aa',
            segments=[dict(steps=2,robots=cmd.tolist())]),
        dict(at=2,stage='wrists',effect='ineffective',folder='2-bb',goal_delta='stalled',
             goal_evidence='fold did not move')])
    lines(j/'interventions.jsonl',[dict(at=0,until=2,blocked=['too close'],actual={'jaws_W_mm':[[0,0,0],[0,0,0]]})])
    return j


def test_trace_block_vs_original_plan(job):
    data=ne.collect(job)
    assert data['timing']['sim_s']==.1 and data['timing']['after_end_to_close_s']==2
    assert data['trace']['usable']
    event,=data['events']
    assert event['nonzero_steps']==1 and event['planned_steps']==2 and event['applied_steps']==2
    assert event['raw_plan_equal'] is False
    assert event['path_mm']==[0,8] and event['net_world_mm'][1]==[0,0,0]
    assert event['cloth_report']=='fold did not move'
    assert data['guards'][0]['when']=='d < 0.049'
    assert data['guards'][0]['source']=='actor.py:2'
    assert len(json.dumps(data['summary'],ensure_ascii=False,separators=(',',':')))<=3500
    json.dumps(data,allow_nan=False)


def test_wrong_version_never_assigns_current_threshold(job):
    original=ne._read(job/'launch.json')
    original['policy']['actor.py']='unknown'
    write(job/'launch.json',original)
    report=ne.collect(job)
    assert not report['code']['actor.py']['matched'] and 'when' not in report['guards'][0]


def test_trace_mismatch_suppresses_measured_path(job):
    c=ne._rows(job/'commands.jsonl')
    c[0]['action'][0][1]=1
    lines(job/'commands.jsonl',c)
    report=ne.collect(job)
    assert report['trace']['previous_actions_match'] and not report['trace']['actions_match']
    assert 'path_mm' not in report['events'][0]


def test_all_attempts_partial_receipts_and_distinct_roles(job):
    operator=job/'operator/0-aa'
    write(operator/'a/receipt.json',dict(status='error',requested_effort='ultra',error='TimeoutError',wall_s=5.1))
    write(operator/'b/receipt.json',dict(status='verified',effort='ultra',wall_s=2,
            usage=dict(input_tokens=250,cached_input_tokens=150,output_tokens=30,reasoning_output_tokens=20)))
    write(operator/'accepted.json',dict(attempt='b'))
    write(operator/'c/events.jsonl',dict(type='started'))
    write(job/'single-support/0-right/c/receipt.json',dict(status='verified',effort='ultra',wall_s=1,
            usage=dict(input_tokens=50,output_tokens=2)))
    maximum=job.parents[2]/'learning/abc'
    write(maximum/'d/receipt.json',dict(status='verified',effort='max',wall_s=33,
            usage=dict(input_tokens=100,output_tokens=4)))
    calls,attempts=ne._calls(job,maximum)
    assert len(attempts)==5 and len(calls)==3
    op=calls['operator']
    assert (op['attempts'],op['accepted'],op['verified'],op['failed'],op['incomplete'])==(3,1,1,1,1)
    assert (op['missing_usage'],op['missing_wall'],op['wall_s'])==(2,1,7.1)
    assert (op['input_tokens'],op['output_tokens'])==(250,30)
    assert calls['learning']['effort']=={'max':1}


def test_secure_prompt_observations_and_partial_window(job):
    for tick,name in ((0,'0-aa'),(2,'2-bb')):
        root=job/'operator'/name
        write(root/'accepted.json',dict(attempt='f0'))
        packet=dict(step=tick,actual=dict(wrist_view=[dict(cloth_25th_nearest=tick+10)]))
        b=b'role\nULTRA_OPERATOR_INPUT\n'+json.dumps(packet).encode()
        write(root/'f0/receipt.json',dict(status='verified',effort='ultra',prompt_sha256=ne._digest(b)))
        (root/'f0/prompt.txt').write_bytes(b)
    assert ne.collect(job)['events'][0]['surface_change_mm']['cloth25']==[2]
    (root/'f0/prompt.txt').write_bytes(b+' '.encode())
    assert 'surface_change_mm' not in ne.collect(job)['events'][0]
    lines(job/'decisions.jsonl',ne._rows(job/'decisions.jsonl')[:1])
    assert ne.collect(job)['events'][0]['goal'] is None
