"""Offline feedback and audit. Never runs a simulator or a model."""
from copy import deepcopy
import json
from types import SimpleNamespace as Obj
import numpy as np
import pytest
from . import guided_motion as g, continuity, motion_anchor as m
from .test_guided_motion import setup


def _point(y,z):
    return dict(central=True,near=True,along_mm=y,normal_mm=z,cameras=[1,3],overlap=[[1,3]])


def scene():
    o,data,d=setup()
    hand=dict(wrist_mm=74,upper=[_point(121,27)],lower=[_point(165,-33)])
    basis=dict(source='forearm',left=hand,right=dict(wrist_mm=71,lower=[_point(39,-69)]))
    bands=dict(left='hidden',right='hidden')
    status=dict(left=True,right=False,sustained=False)
    p=dict(stage='wrists',step=0,wrist_transition=basis,actual=data,
           memory=dict(near_cloth=[True,True],tip_bands=bands,held_at_last_decision='check'),
           multi_view_evidence=status,restore_test=dict(verified=True))
    continuity.offer(p,{})
    d.update(stage='wrists',left_state='enveloped',right_state='approaching')
    a=Obj(source=True,confirmed=False,release=False,status=status,depth=None,
          approach=Obj(verifier=Obj(confirmed={}),unresolved=set()),
          evidence=Obj(grip=[True,True],events=[],held='check',rechecked=True,sides=bands))
    return a,p,o,d


def _sample(monkeypatch,p):
    measured=deepcopy(p['wrist_transition'])
    monkeypatch.setattr(m.wrist_observer.Observer,'observe',lambda *args:measured)
    return measured


@pytest.mark.parametrize('count',[2,3])
def test_chain_integrity(tmp_path,monkeypatch,count):
    a,p,o,d=scene()
    assert p['motion_window']['waypoints']
    _sample(monkeypatch,p)
    d['jaw_goal_W_mm']=[0,0,0,0,12,0,6,1, 0,0,0,16,0,0,4,1, 0,0,0,0,0,6,3,1][:8*count]
    resolved,s=g.translate(d,p['actual'],o,packet=p)
    assert len(resolved['segments'])==2*count
    pos=np.zeros((2,3))
    s.start(tmp_path,0,pos,{})
    cmds=[]
    for k in range(30):
        why=s.assess(k,o,pos,{},[True,True])
        if why:
            assert why=='target interval complete'
            if not s.following:
                s.finish(k,pos,why)
                break
            assert not s.waypoint(a,k,o,pos,{})
            s=s.following
        action=s.command(k,o,pos)
        cmds.append(dict(action=action.tolist(),status=a.status))
        pos+=np.column_stack((action[:,:2]*.0308,action[:,3]*.077))
    assert np.allclose(pos[1]*1000,[16,12,6 if count==3 else 0])
    g.validate(tmp_path,[dict(at=0,**d)],cmds)
    path=tmp_path/'guided.jsonl'
    events=[json.loads(line)for line in path.read_text().splitlines()]
    events[1]['last_evidence']['waypoint']['now']['left'][0][1]+=20
    path.write_text(''.join(json.dumps(e)+'\n'for e in events))
    with pytest.raises(ValueError):g.validate(tmp_path,[dict(at=0,**d)],cmds)


@pytest.mark.parametrize('change',['restore','missing','held','crossing','grip','opening','alias','ineffective'])
def test_short_still_available_but_not_chained(change):
    a,p,o,d=scene()
    if change=='restore':p['restore_test']={}
    if change=='missing':p['wrist_transition']['left']['upper']=[]
    if change=='held':d['left_state']='held'
    if change=='crossing':d['crossing_fold']=True
    if change=='grip':p['memory']['near_cloth'][0]=False
    if change=='opening':p['unresolved_opening']=['right']
    if change=='alias':p['wrist_transition']['left']['lower'].append(_point(136,-38))
    if change=='ineffective':d['effect']='ineffective'
    g.translate(d,p['actual'],o,packet=p)
    d['jaw_goal_W_mm']*=2
    with pytest.raises(ValueError):g.translate(d,p['actual'],o,packet=p)


def test_lag_compensation_and_waypoint_miss(tmp_path):
    a,p,o,d=scene()
    d['jaw_goal_W_mm']=[0,0,0,0,12,0,6,0]*2
    _,s=g.translate(d,p['actual'],o,packet=p)
    start=np.zeros((2,3))
    s.start(tmp_path,0,start,{})
    assert np.isclose(s.command(2,o,start)[1,1]*30.8,2.5)
    start[1,1]=.011
    assert np.isclose(s.command(5,o,start)[1,1]*30.8,1.)
    start[1,1]=.007
    assert 'reinspect' in s.waypoint(a,6,o,start,{})
    assert s.assess(6,o,start,{},[True,True])=='target interval complete'
    assert 'incomplete' in s.waypoint(a,6,o,start,{})


@pytest.mark.parametrize('fault',[None,'restore','first','grip','retention','fold','occlusion','other','band','split','both','claimed'])
def test_repeated_depth_requires_same_measurement(tmp_path,monkeypatch,fault):
    a,p,o,d=scene()
    if fault=='first':p['multi_view_evidence']=dict(a.status,left=False)
    _,s=g.translate(d,p['actual'],o,packet=p)
    point=np.zeros((2,3))
    s.start(tmp_path,0,point,{})
    event='new opening or depth cue at left; check actual layers'
    a.evidence.events.append(dict(at=2,side='left',was='hidden',now='hidden',depth=True))
    w=_sample(monkeypatch,p)
    if fault=='restore':a.evidence.rechecked=False
    if fault=='grip':a.evidence.grip[1]=False
    if fault=='retention':event='retention evidence changed at left wrist; recheck both'
    if fault=='fold':w['left']['upper'][0]['along_mm']-=14
    if fault=='occlusion':w['left']['lower'].clear()
    if fault=='other':w['right']['lower'][0]['normal_mm']+=14
    if fault=='band':a.evidence.events[0]['was']='above'
    if fault=='split':a.evidence.sides=dict(left='straddle',right='hidden')
    if fault=='both':a.status=dict(a.status,right=True)
    if fault=='claimed':a.approach.verifier.confirmed['left']=1
    cmds=[]
    for k in range(3):
        assert not s.assess(k,o,point,{},a.evidence.grip)
        if k==2:
            assert s.repeated(a,k,o,event)==(fault is None)
            if fault:return
        action=s.command(k,o,point)
        cmds.append(dict(action=action.tolist(),save=k==2,status=dict(a.status,left=k!=1)))
    s.finish(3,point,'another event')
    g.validate(tmp_path,[dict(at=0,**d)],cmds)
    cmds[2]['save']=False
    with pytest.raises(ValueError):g.validate(tmp_path,[dict(at=0,**d)],cmds)


@pytest.mark.parametrize('change',['grip','occluded','view','recheck','gap','support'])
def test_no_next_leg_on_conflict(tmp_path,monkeypatch,change):
    from .test_gap_evidence import _slice
    a,p,o,d=scene()
    w=_sample(monkeypatch,p)
    d['jaw_goal_W_mm']=[0,0,0,0,12,0,6,0]*2
    _,s=g.translate(d,p['actual'],o,packet=p)
    pos=np.zeros((2,3))
    sec={'right':_slice()}
    s.start(tmp_path,0,pos,sec)
    pos[1,1]=.012
    if change=='grip':a.evidence.grip=[True,False]
    if change=='occluded':w['left']['upper']=[]
    if change=='view':w['left']['upper'][0]['cameras']=[1]
    if change=='recheck':a.evidence.rechecked=False
    if change=='gap':sec['right']=_slice(42)
    if change=='support':a.evidence.held='lost'
    reason=s.assess(6,o,pos,sec,a.evidence.grip)
    if reason=='target interval complete':
        assert s.waypoint(a,6,o,pos,sec)
    else:assert reason
    assert s.following.step is None
