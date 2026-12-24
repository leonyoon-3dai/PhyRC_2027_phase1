import json,os
from types import SimpleNamespace as T
from pathlib import Path
import pytest
import numpy as np
from . import guided_motion as gm, stall_audit, live_strategy, runtime_recovery as recovery, common as c, arm_transfer, bilateral


@pytest.mark.parametrize('stage',['arms','grasp','sleeves','head','finish'])
def test_late_stall(stage):
    d=dict(at=2,stage=stage,left_state='held',right_state='held',arms_bearing=True,
           bilateral_now=True,goal_delta='stalled',effect='ineffective',check='cuffs follow',
           goal_evidence='The edge moved alone.',physical_test='Translate the two bases for 12 mm.')
    h=[d,dict(d,at=8)]
    p=dict(job=4,lane='B',step=14,stage=stage,closed=[[1],[1]],single_support=dict(confirmed={'left':2,'right':2}))
    p['strategy_review']=live_strategy.build(p,h,None)
    request=stall_audit.build(p,h,None)
    assert request['state']['phase']==stage and request['state']['loaded']
    assert request['protect']==['left','right']
    assert not stall_audit.build(p,h,dict(request=request))
    assert not stall_audit.build(p,[d,dict(d,goal_delta='advanced')],None)
    assert not stall_audit.build(p,[d,dict(d,effect='waiting')],None)
    assert not stall_audit.build(p,[d,dict(d,effect='recovered')],None)
    assert 'earlier transfer' in live_strategy.check(dict(d,physical_test='Translate the two bases for 24 mm.'),p['strategy_review'])
    assert not live_strategy.check(dict(close_run=True),p['strategy_review'])


def test_runtime_recovery_keeps_wrist_origin_and_defers_frozen_test(tmp_path):
    prior=tmp_path/'000024';prior.mkdir()
    s=dict(id=23,at=225,stage='wrists')
    plan=dict(source=s,lessons=[{'operator_update':'saved geometry'}],path='early',mandate={'decision':'old'})
    incident=dict(lane=c.LANE,site=['ValueError','bilateral.py','_motion',68],source='23@225',plan=plan,package='v19')
    c.write(prior/'runtime-fault.json',incident)
    checked=[]
    r=recovery.recover(prior,checked.append)
    assert r['source']==s and checked==[s] and r['test']['slot']=='23@225'
    assert 'mandate' not in r and r['lessons'][0]==plan['lessons'][0]
    plan['test']=dict(mode='independent',target='both_wrists')
    c.write(prior/'runtime-fault.json',incident)
    r=recovery.recover(prior,checked.append)
    assert r['test']['mode']=='adaptive' and plan['lessons'][0] not in r['lessons']
    assert c.read(prior/'recovery-status.json')['deferred_test']==plan['test']


def test_fault_alternative_no_blind_reset(tmp_path,monkeypatch):
    prior=tmp_path/'000024';prior.mkdir()
    s=dict(id=23,at=225,stage='wrists')
    p=dict(lane=c.LANE,site=['ValueError','x','y',1],source='23@225',plan=dict(source=s),package='v20')
    c.write(prior/'runtime-fault.json',p)
    def reject(slot):raise ValueError('bad receipt')
    assert recovery.recover(prior,reject) is None
    old=tmp_path/'000023';old.mkdir()
    c.write(old/'runtime-fault.json',p)
    c.write(old/'launch.json',dict(route='reference'))
    monkeypatch.setattr(recovery,'_alternatives',lambda *_:[s,dict(s,at=221)])
    monkeypatch.setattr(c,'job_id',lambda i:tmp_path/f'{i:06d}')
    assert recovery.recover(prior,lambda x:x)['source']['at']==221


def test_actual_stroke_return_type(tmp_path):
    state=T(target=np.array([[0,0,0],[20,-8,5.]]),axes=np.eye(3),step=20,job=tmp_path,
            observed=lambda _:np.array([[-.04,.468,-.055],[4.024,-3.671,-.334]]),
            window=T(idle=0,rechecks=0,passed=False,record=None),trial=None,side=None)
    r=gm.Stroke.finish(state,23,None,'depth cue')
    assert json.loads(json.dumps(r))==c.lines(tmp_path/'guided.jsonl')[0]
    assert bilateral._motion({'last_translation':r})==(1,)


@pytest.mark.parametrize('lane,num,end',[('A',24,23),('B',25,87)])
def test_real_live_projection(lane,num,end):
    base=os.getenv('PHYRC_AB_ARCHIVE')
    if not base:pytest.skip('Stored RGB-D operator observations')
    j=Path(base)/('parallel' if lane=='B' else '')/'runs'/f'{num:06d}'
    ds=c.lines(j/'decisions.jsonl')
    checked=[]
    for d in ds:
        if d['at']>end:break
        f=j/'operator'/d['folder']
        q=json.loads((f/c.read(f/'accepted.json')['attempt']/'prompt.txt').read_text().split('ULTRA_OPERATOR_INPUT\n')[-1])
        r=q.get('last_translation')
        if not r:continue
        for k in ('actual_W_mm','target_W_mm','remaining_W_mm'):r[k]=np.array(r[k])
        assert bilateral._motion(q)
        m=arm_transfer.context(q,[x for x in ds if x['at']<d['at']],lane)
        for side in ('left','right'):
            assert m[side]['elbow'][1] is not None and m[side]['X'][1] is not None
        checked.append(d['at'])
    assert checked==([11] if lane=='A' else [12,23,35,37,48,58,87])


def test_ineffective_preservation_reopens_review_once():
    from . import stall_review
    previous=dict(state=dict(problem='return hidden'),at=35)
    prior=dict(request=previous,answer=dict(recommend='preserve'))
    h=[dict(at=35),dict(at=55,effect='uncertain',goal_delta='retained',goal_evidence='corner visible')]
    assert stall_audit._same(prior,previous['state'],h)
    h[-1].update(effect='ineffective')
    assert not stall_audit._same(prior,previous['state'],h)
    previous['reconsider']=dict(at=35)
    assert stall_audit._same(prior,previous['state'],h)
    packet=dict(independent_stall_review=dict(advice=dict(recommend='change_origin')))
    assert stall_review.check(packet,dict(effect='ineffective'))
    assert not stall_review.check(packet,dict(close_run=True))
    assert not stall_review.check(packet,dict(changed_premise='A loose panel now permits a new load path.'))
