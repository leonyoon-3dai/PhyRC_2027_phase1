"""Offline-only fixtures for isolated gripper motion and strategy prompts."""
import json
import os
from pathlib import Path

import h5py
import numpy as np
import pytest
from participant.score_first.wrist_slot import obs_hash
from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS

from . import ab_learning as ab, arm_transfer, experience as exp, grip_events
from .test_arm_transfer import packet
from .test_experience import fixture, SCOPE


def _case(tmp_path, *, opening=True, blocked=False, distance=True, follow=True,
          reversal=False, revision='transfer-v20', report='retained'):
    job = fixture(tmp_path)
    m = exp.read(job/'launch.json')
    m.update(revision=revision,run='dev18207_225566778899')
    trace=tmp_path/'A'/'output'/'rsi50'/m['run']/'result'/'rgbd.hdf5'
    trace.parent.mkdir(parents=True)
    decisions=[]
    commands=[]
    action=np.zeros((2,9),np.float32)
    with h5py.File(trace,'w') as f:
        for key,(dtype,shape) in RGBD_FIELDS.items():
            f.create_dataset(key,(4,*shape),dtype=dtype,fillvalue=0)
        for i in range(4):
            closed=opening if (i<2 or reversal and i==3) else not opening
            f['gripper_close_command'][i]=[[closed],[True]]
            f['fingertip_origin_distance'][i]=[[.065 if closed or not distance else .103],[.064]]
            f['previous_action'][i]=action
            action.fill(0)
            if i==1:
                action[0,8]=-1 if opening else 1
            obs={key:f[key][i] for key in RGBD_FIELDS}
            commands.append(dict(step=i,action=action.tolist() if i<3 else None,
                                 frame=obs_hash(obs),flag='blocked' if blocked and i==1 else None))
            decisions.append(dict(at=i,stage='arms',intent='unload',check='blue follows',
                     effect='progress',change='both stay',left_state='held',right_state='held',
                     bilateral_now=True,arms_bearing=True,goal_delta=report if i==3 else 'advanced',
                     goal_evidence='two panels remained'))
    if not follow:decisions.pop()
    for name,items in [('decisions',decisions),('commands',commands)]:
        (job/(name+'.jsonl')).write_text(''.join(json.dumps(row)+'\n' for row in items))
    exp.store(job/'launch.json',m)
    exp.store(job/'end.json',dict(exp.read(job/'end.json'),run=m['run']))
    v=exp.read(job/'verified.json')
    v.update(run=m['run'],commands=exp.sha(job/'commands.jsonl'),
             decisions=exp.sha(job/'decisions.jsonl'),launch=exp.sha(job/'launch.json'))
    exp.store(job/'verified.json',v)
    return job,trace,exp.case(job,'A')


@pytest.mark.parametrize('opening',[True,False])
def test_verified_grip_event_requires_real_change_and_retention(tmp_path,opening):
    job,trace,c=_case(tmp_path,opening=opening)
    e=c['events'][1]
    assert e['grip']['request']==('open' if opening else 'close')
    assert e['grip']['finger_origin_mm']==([65,103,103] if opening else [103,65,65])
    assert e['grip']['change_persists'] and e['outcome']=='observed_gain'
    assert c['events'][0]['outcome']=='no_pose_command'
    data=exp.snapshot(tmp_path,SCOPE)
    shown=exp.retrieve(data,'arms','arms')
    assert shown['grip_examples'][0]['grip']['follow_at']==3
    assert 'grip_examples' not in exp.retrieve(data,'arms','arms',uncertain=True)
    assert 'grip_examples' not in exp.retrieve(data,'arms','left')
    assert 3 in ab._points(e)
    with h5py.File(trace,'r+') as f:
        f['fingertip_origin_distance'][2,0,0]=.02
    with pytest.raises(ValueError,match='unverified grip'):
        exp.case(job,'A')


@pytest.mark.parametrize('opts,outcome',[
    ({'distance':False},'unresolved'),({'blocked':True},'interrupted'),
    ({'revision':'bilateral-v19'},'no_pose_command'),
    ({'follow':False},'unresolved'),({'reversal':True},'unresolved'),
    ({'report':'regressed'},'counterexample')])
def test_commands_losses_and_old_logs(tmp_path,opts,outcome):
    _,_,c=_case(tmp_path,**opts)
    e=c['events'][1]
    assert e['outcome']==outcome
    t=dict(relation='applied',tool_responded=True,regression=False,
           prior_gain_retained=True,cloth_advanced=True,reviewed_gain=True,next_stage_verified=True)
    assert ab.trial_outcome(c,e,t) in ('untested','unclear')
    if outcome=='no_pose_command':assert 'grip' not in e


def test_image_selection_keeps_isolated_tools_and_never_enlarges_budget():
    events=[dict(stage='arms',at=i,until=i+1,outcome='observed_gain',support_before='arms',
            grip=dict(request=kind,follow_at=i+2)) for i,kind in enumerate(('open','close'))]
    events.extend(dict(stage=str(i),at=i,until=i+1,outcome='counterexample',support_before='arms')
                  for i in range(10,50,2))
    selected=ab.intervals(events)
    assert selected[:2]==events[:2]
    assert len({f for e in selected for f in ab._points(e)})<=14


def test_numpy_motion_context_dynamic_and_auditable():
    p=packet()
    w=p['actual']['wearer']
    for key in ('jaw_W','wrists_right_left_W','elbows_right_left_W'):
        w[key]=np.array(w[key],dtype=np.float32)
    p['stage']='arms'
    p['actual']['finger_origin_spacing']=np.array([62,73],np.float32)
    p['last_motion']=dict(spacing_change=np.array([-1,1],np.float32))
    p['last_translation']=dict(event='observed',at=5,from_step=4,
        actual_W_mm=np.array([[-1,-3,-4],[0,8,1]],np.float32),
        target_W_mm=np.array([[5,-3,-4],[0,8,1]],np.float32))
    last=dict(stage='arms',at=4,goal_delta='advanced',goal_evidence='coverage')
    t=arm_transfer.context(p,[last],'A')
    assert t['right']['elbow']==[5,5,0]
    assert t['right']['X']==[5,-1,6] and 'reversed' in t['plan']
    assert 'V9.29' in t['plan'] and 'paired base' in t['plan']
    assert 'spacing_delta_since_decision_mm' in t
    assert len(json.dumps(t,allow_nan=False))<2100
    snag=arm_transfer.context(p,[last,dict(last,goal_delta='stalled')],'A')['plan']
    assert 'tangent' in snag or 'change roll' in snag
    assert 'ITU' in arm_transfer.context(dict(p,stage='sleeves'),[last],'A')['plan']
    restored=arm_transfer.context(dict(p,restore_from={'stage':'arms'}),[last],'A')
    assert 'Resolve restoration' in restored['plan'] and 'ITU' not in restored['plan']
    assert arm_transfer._get(np.array(1),0) is None
    assert not arm_transfer._vec(np.ones((3,1)))


def test_recorded_legacy_case_identity():
    root=os.getenv('PHYRC_AB_ARCHIVE')
    if not root:pytest.skip('local archive not selected')
    root=Path(root)
    found=0
    for lane,base in (('A',root),('B',root/'parallel')):
        for path in sorted((base/'runs').glob('*/closed.json')):
            job=path.parent
            launch=exp.read(job/'launch.json')
            if launch.get('revision')=='transfer-v20' or (job/'dispute.json').exists():continue
            try:c=exp.case(job,lane)
            except (ValueError,OSError):continue
            if (root/'learning'/ab._id(c)/'accepted.json').is_file():
                assert ab._verified(root/'learning'/ab._id(c),c)['source']==c
                found+=1
                break
    assert found
