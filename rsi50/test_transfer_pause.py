"""Offline regression for A028's two interrupted forearm probes."""
from collections import deque
from types import SimpleNamespace as NS
import numpy as np
import pytest
from . import common as c, guided_motion as gm, transfer_pause as pause, supervisor
from .test_guided_motion import setup

EVENT='retention evidence changed at left wrist; recheck both'


def prepare(tmp,at=234,n=8,hold=9,travel=16):
    o,data,raw=setup()
    o['previous_action']=np.zeros((2,9))
    d=dict(raw,at=at,stage='arms',left_state='held',right_state='held',
           bilateral_now=True,settled_both=True,arms_bearing=False,intent='paired transport',
           jaw_goal_W_mm=[0,-travel,0,0,-travel,0,n,hold])
    _,s=gm.translate(d,data,o)
    s.start(tmp,at,np.zeros((2,3)),{})
    ev=NS(held='both',grip=[True,True],rechecked=True,
          depth_only=dict(at=at+1,side='left',event=EVENT))
    verifier=NS(confirmed=dict(left=at,right=at),boundaries=deque())
    a=NS(folder=tmp,history=[d],guided=s,evidence=ev,stage='arms',release=False,source=True,
         pending='',helper=None,moves=deque([1]*(n+hold-1)),approach=NS(unresolved=[],verifier=verifier))
    return a,o,d,s


@pytest.mark.parametrize('at,n,hold,travel,k,y',[(147,6,6,15,6,[14.239,12.698]),(234,8,9,16,1,[.656,.44])])
def test_protected_handover(tmp_path,at,n,hold,travel,k,y):
    a,o,d,s=prepare(tmp_path,at,n,hold,travel)
    cmd=[{} for _ in range(at)]
    pos=np.zeros((2,3))
    for i in range(k):
        cmd.append(dict(action=s.command(at+i,o,pos).tolist(),status={'left':True}))
    pos[:,1]=-np.array(y)/1000
    t=at+k
    a.evidence.depth_only['at']=t
    a.moves=deque([1]*(n+hold-k))
    reason=s.assess(t,o,pos,{},[True,True],True)
    assert pause.start(a,t,o,EVENT,EVENT,reason,pos)
    assert len(a.moves)==hold and not np.any(a.moves)
    for i in range(t,t+hold):
        if i>t:reason=s.assess(i,o,pos,{},[True,True],True)
        assert not pause.stop(s,i,o,a.evidence.grip,pos,'',reason)
        action=s.command(i,o,pos)
        assert not action.any()
        cmd.append(dict(action=action.tolist(),status={'left':False},save=i==t))
    i=t+hold
    cue=pause.stop(s,i,o,[True,True],pos,'',s.assess(i,o,pos,{},[True,True],True))
    assert cue.startswith(EVENT)
    result=s.finish(i,pos,cue)
    assert result['transfer_stop']['neutral_ticks']==hold
    gm.validate(tmp_path,[d],cmd)
    cmd[t]['action'][0][0]=.01
    with pytest.raises(ValueError):gm.validate(tmp_path,[d],cmd)
    packet=dict(step=i,event=cue,last_translation=result)
    pause.prepare(a,packet)
    assert packet['transfer_attempt']['result']=='pending'
    fallback=dict(at=i,stage='wrists',effect='uncertain',arm_response='unresolved',bilateral_now=False)
    pause.record(a,fallback,packet)
    a.history.append(fallback)
    next_packet=dict(step=i+1,stage='wrists')
    pause.prepare(a,next_packet)
    q=next_packet['transfer_attempt']
    assert q['issued']==at and q['stopped']==t and q['observed']==i and q['result']=='unresolved'
    assert q['goal']==d['intent'] and np.allclose(np.array(q['actual_W_mm'])[:,1],-np.array(y))


@pytest.mark.parametrize('fault',['slip','pending','unverified','grip','hold','stage','cue','gap','retreat'])
def test_hazard_returns_control_immediately(tmp_path,fault):
    a,o,d,s=prepare(tmp_path)
    pos=np.array([[0,-.001,0],[0,-.001,0]])
    if fault=='slip':d['effect']='slipped'
    if fault=='pending':a.pending='guard'
    if fault=='unverified':a.evidence.rechecked=False
    if fault=='grip':a.evidence.grip[1]=False
    if fault=='hold':s.hold=0
    if fault=='stage':a.stage='wrists'
    if fault=='retreat':pos[0,1]=.001
    assert not pause.start(a,235,o,EVENT,EVENT+' / slip' if fault=='cue' else EVENT,
                           'gap lost' if fault=='gap' else None,pos)
    assert s.freeze is None


def test_retreat_while_stopped_preempts_hold(tmp_path):
    a,o,d,s=prepare(tmp_path)
    pos=np.array([[0.,-.002,0],[0,-.001,0]])
    assert pause.start(a,235,o,EVENT,EVENT,None,pos)
    pos[0,1]=-.001
    assert 'retreated' in pause.stop(s,236,o,[True,True],pos,'',None)
    assert 'grip' in pause.stop(s,236,o,[True,False],pos,'',None)


def test_only_depth_change_can_start(tmp_path,monkeypatch):
    monkeypatch.setattr(supervisor.policy,'follows',lambda *args:True)
    ev=supervisor.Evidence(tmp_path)
    ev.held='both'
    ev.consulted_near=True
    ev.grip=[True,True]
    ev.sides=dict(left='hidden',right='hidden')
    ev.observe(235,dict(rgb=[]),None,None,dict(left=False),dict(left=True),dict(left={},right={}))
    assert ev.depth_only['event']==EVENT
    ev.sides['left']='straddle'
    ev.observe(236,dict(rgb=[]),None,None,dict(left=False),dict(left=True),dict(left={},right={}))
    assert ev.depth_only is None


def test_recheck_is_not_cached_after_stationary_stop(tmp_path):
    from . import bilateral
    old=dict(step=7,signature=('same',),opposite=1)
    v=NS(unresolved_tests={'left':old},arm=NS(ring=[(8,dict(closed=[True,True],travel=[True,False]))]))
    assert bilateral._same_unresolved(v,'left',('same',),8)
    assert not bilateral._same_unresolved(v,'left',('different',),8)
    v.arm.ring.append((9,dict(closed=[True,True],travel=[False,True])))
    assert not bilateral._same_unresolved(v,'left',('same',),9)
    from . import single_support
    verifier=single_support.Verifier(tmp_path,paired=True)
    verifier.confirmed={'left':6,'right':6}
    verifier.prev={'alerts':{'retention evidence changed'}}
    q=dict(event=EVENT,last_translation=dict(transfer_stop=dict(at=7)))
    assert verifier._challenge('left',{},q) and verifier._challenge('right',{},q)


def test_actor_tick_cannot_resume_after_depth_stop(tmp_path,monkeypatch):
    from . import actor
    a,o,d,s=prepare(tmp_path)
    pos=np.array([[0,-.00066,0],[0,-.00044,0]])
    o.update(rgb=np.zeros((5,256,256,3),np.uint8))
    monkeypatch.setattr(actor,'AB',True)
    monkeypatch.setattr(actor,'jaws',lambda obs:pos)
    monkeypatch.setattr(actor,'guard',lambda *args:None)
    monkeypatch.setattr(actor.ab_operator,'observe',lambda *args:None)
    a.approach.observe=lambda *args:None
    a.approach.watch=NS(sections={})
    a.evidence.observe=lambda i,*args:EVENT if i==235 else None
    a.initial=o
    a.samples=deque(maxlen=80)
    a.status=dict(sustained=False,left=True)
    a.depth=NS(update=lambda *args:dict(sustained=False,left=False,reference_steps=[]))
    a.plan03=True
    a.limbs=a.guidance=a.monitor=a.restore=a.ledger=None
    a.rear=actor.rear_route.Route()
    a.rear_boundary=False
    a.protected=a.confirmed=True
    a.state=lambda *args,**kwargs:None
    class Reviewed(Exception):pass
    def review(i,obs,cue):
        assert i==244 and EVENT in cue and a.guided is None and not a.moves
        raise Reviewed
    a.model=review
    for i in range(235,244):
        action,save=actor.Policy.tick(a,i,o)
        assert not np.any(action) and (i!=235 or save)
    with pytest.raises(Reviewed):actor.Policy.tick(a,244,o)
