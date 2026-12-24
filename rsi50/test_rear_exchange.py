"""Rear exchange uses fresh paired evidence. No simulator or model calls."""
from types import SimpleNamespace
import pytest

from . import arm_evidence as ae, bilateral as gate, common as c
from .test_arm_evidence import environment,arm_claim
from .test_forearm_preview import prepare
from .test_upper_exchange import change,setup


def _route(tool,phase):
    return dict(free_tool=tool,phase=phase,review_ready=phase in ('approach','return'))


def _report(r):
    r.update(lower_free='unknown',exchange_site='unknown',upper_ready='unknown',
             R0_upper_linked=False,R1_upper_linked=False,
             exchange_evidence='R0 wrist clear of the body and R1 head confirms retained blue.')


def _manual(j,**extra):
    robots=[[0]*9,[0]*9]
    robots[j][1]=.02
    return dict(close_run=False,stage='wrists',segments=[dict(steps=1,robots=robots)],
                arm_response='observe unloaded loop',**extra)


def _open_restore(env):
    v,r,calls,sample,_=env
    c.write(v.folder/'launch.json',dict(revision='rear-v24'))
    a=SimpleNamespace(approach=SimpleNamespace(verifier=v),folder=v.folder,history=[],wrist_mode='adaptive')
    p=dict(upper_hem={},rear_route=_route('R0','withdraw'),stage='wrists',step=0,
           closed=[[0],[1]],event='observe',history=[],lane='A',
           memory=dict(restore_checked=False),restore_from=dict(parent_id=34,parent_step=117),
           restore_test=dict(arm_probe=True,pending=None,command_sent=False,jaw_motion=False),
           actual=dict(finger_origin_spacing=[90,60]))
    opened=(False,True)
    sample(0,3,closed=opened)
    assert not prepare(a,p)
    assert gate.check(_manual(1),p)
    assert not gate.check(_manual(0),p)
    assert gate.check(change(0,1,0),p)
    sample(1,15,closed=opened,move=True)
    p['step']=1
    p['restore_test'].update(command_sent=True,jaw_motion=True,pending=dict(at=0))
    prepare(a,p)
    assert not calls and not p['restore_test']['fresh_forearms']
    sample(2,15,closed=opened)
    r.update(event='withdraw')
    p['step']=2
    prepare(a,p)
    assert p['restore_test']['fresh_forearms'] and len(calls)==1
    d=dict(at=2,restore_action='worked',restore_grips='arms_retained',effect='uncertain')
    assert not v.check(2,d,p,[]) and not v.confirmed
    ae.validate(v.folder,None,d,0,restore=True)
    p.update(restore_test=dict(verified=True),memory=dict(restore_checked=True))
    _report(r)
    return a,p


def test_restore_traverse_reapproach_and_audit_context(environment):
    v,r,calls,sample,frames=environment
    a,p=_open_restore(environment)
    opened=(False,True)
    sample(3,15,closed=opened)
    p['step']=3
    assert prepare(a,p)['status']=='unchanged'
    for i,phase in ((4,'withdraw'),(6,'raise')):
        sample(i,10*i,closed=opened,move=True)
        sample(i+1,10*i,closed=opened)
        p.update(step=i+1,rear_route=_route('R0',phase))
        assert prepare(a,p)['status']=='pending'
        assert not gate.check(_manual(0),p)
        assert gate.check(_manual(1),p)
        assert gate.check(change(i+1,1,0),p)
    # The release view may precede the local motion ring.
    for i in range(8,93):sample(i,60,closed=opened)
    sample(93,35,closed=opened,move=True)
    sample(94,35,closed=opened)
    p.update(step=94,rear_route=_route('R0','approach'))
    r.update(before=92,moved=93,upper_ready='R0')
    assert prepare(a,p)['status']=='confirmed' and len(calls)==2
    d=change(94,1,0)
    assert gate.check(change(94,0,-1),p)
    assert not gate.check(d,p)
    assert not v.check(94,d,p,[])
    gate.record(a,d,p)
    ae.validate(v.folder,None,d,0)
    audit=c.read(v.folder/'single-support/0000094-forearms/audit.json')
    assert [x['at'] for x in audit['prior_views']]==[2,5,7]
    assert audit['frames'][0]['at']==92
    frames[5]['rgb'].fill(0)
    with pytest.raises(ValueError,match='support audit'):ae.validate(v.folder,None,d,0)


def test_unchanged_appearance_and_lost_or_ambiguous_signal(environment):
    v,r,calls,sample,_=environment
    a,p=_open_restore(environment)
    p.update(rear_route=_route('R0','return'))
    r.update(upper_ready='R0',remaining_secure=False)
    for i in (3,5,7):
        sample(i,10*i,closed=(False,True),move=True)
        sample(i+1,10*i,closed=(False,True))
        p.update(step=i+1)
        r.update(before=i-1,moved=i)
        if i==7:
            p['upper_hem']=dict(R0=dict(yellow=dict(cameras=[1,3])))
            r.update(remaining_secure=True,settled=False)
        assert prepare(a,p)['status']==('unchanged' if i==5 else 'unverified')
        assert gate.check(change(i+1,1,0),p)
    assert len(calls)==3


def test_outside_right_first_release_and_return(environment):
    v,r,calls,sample,frames=environment
    a,p=setup(environment)
    c.write(v.folder/'launch.json',dict(revision='rear-v24'))
    p['rear_route']=_route(None,'loaded')
    # Independent right unload with no left tool actuation.
    def right(t,x):
        frames[t]['jaws'][:]=[[0,.012,0],[x,0,0]]
        v.frames[t][1][:]=frames[t]['jaws']
        frames[t]['previous_action'][:]=0
        if t in (1,5):frames[t]['previous_action'][1,0]=.1
        if t==3:frames[t]['previous_action'][1,8]=-1
        dict(v.arm.ring)[t].update(ae.sensors(frames[t]))
    for t in (1,2):right(t,.006)
    r.update(lower_free='R1',tool='R1',exchange_site='outer_upper',R1_upper_linked=True)
    assert prepare(a,p)['status']=='confirmed'
    d=change(2,0,-1)
    assert gate.check(change(2,-1,0),p)
    assert not gate.check(d,p) and not v.check(2,d,p,[])
    gate.record(a,d,p)
    for t in (3,4):
        sample(t,12,closed=(True,False))
        right(t,.006)
    p.update(step=4,closed=[[1],[0]],rear_route=_route('R1','withdraw'),
             actual=dict(finger_origin_spacing=[60,90]))
    r.update(before=2,moved=3,event='release',lower_free='unknown',R1_upper_linked=False)
    assert prepare(a,p)['status']=='confirmed' and p['bilateral_check']['last_release']['detached']
    assert not gate.check(_manual(1),p) and gate.check(_manual(0),p)
    for t in (5,6):
        sample(t,12,closed=(True,False))
        right(t,.025)
    p.update(step=6,rear_route=_route('R1','return'))
    r.update(before=4,moved=5,event='withdraw',upper_ready='R1')
    assert prepare(a,p)['status']=='confirmed'
    assert not gate.check(change(6,0,1),p)
    assert gate.check(change(6,-1,0),p)
    p['rear_route']['review_ready']=False
    assert gate.check(change(6,0,1),p)
    assert len(calls)==3
