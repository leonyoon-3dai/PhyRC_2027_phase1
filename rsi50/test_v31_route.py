"""Direct release is only a visual baseline. A subsequent restore must still be proved."""
import pytest
from . import arm_evidence as ae,bilateral as gate,common as c,rear_route
from .test_arm_evidence import environment
from .test_forearm_preview import prepare
from .test_v30_center import center,step,switch
from .test_rear_exchange import _manual,_route


def opening(env,lane='B',**report):
    v,r,calls,sample,frames=env
    a,p,right=center(env)
    v.arm.origin=None
    a.wrist_mode=p['wrist_mode']='adaptive'
    p['lessons'][0]['direct_center']=True
    p.update(lane=lane,stage='wrists',restore_from=dict(parent_id=53),memory=dict(restore_checked=False),
             direct_open=dict(allowed=True),bilateral_check={})
    c.write(v.folder/'launch.json',dict(revision='rear-v24',lane=lane,lessons=p['lessons'],test=dict(mode='adaptive')))
    gate.record(a,switch(2,-1),p)
    assert v.arm.origin==2 and v.arm.center_once and not v.arm.transferred
    p.pop('direct_open')
    for t in (3,4):
        sample(t,12,closed=(True,False))
        right(t,.006)
    step(p,4,'withdraw')
    p.update(closed=[[1],[0]],actual=dict(finger_origin_spacing=[60,90]),
             restore_test=dict(arm_probe=True,pending=None,command_sent=False,jaw_motion=False,fresh_forearms=False))
    r.update(before=2,moved=3,event='release',lower_free='unknown',R1_upper_linked=False,
             exchange_site='unknown',unloaded=False)
    r['left']['arm_retains']=False
    r.update(report)
    return a,p,right


@pytest.mark.parametrize('lane',['A','B'])
def test_fresh_inspection_then_restore_and_local_close(environment,lane):
    v,r,calls,sample,frames=environment
    a,p,right=opening(environment,lane)
    result=prepare(a,p)
    assert result['status']=='unverified' and result['post_open_clear']
    assert p['bilateral_check']['last_release']['detached']
    assert not v.confirmed and not p['restore_test']['fresh_forearms']
    assert not gate.check(_manual(1),p)
    assert gate.check(_manual(0),p)
    assert gate.check(switch(4,1),p)
    assert gate.check(_manual(1,right_state='held'),p)
    old=dict(r)
    for k in list(r):
        if k not in ae.REPORT['properties']:del r[k]
    r['left']['arm_retains']=True
    r.update(unloaded=True,before=4,moved=5,event='withdraw')
    for t in (5,6):
        sample(t,12,closed=(True,False))
        right(t,.025)
    step(p,6,'withdraw')
    p['restore_test'].update(command_sent=True,jaw_motion=True,pending=dict(at=4))
    prepare(a,p)
    assert p['restore_test']['fresh_forearms']
    d=dict(at=6,restore_action='worked',restore_grips='arms_retained',effect='uncertain')
    assert not v.check(6,d,p,[]) and not v.confirmed
    ae.validate(v.folder,None,d,4,restore=True)
    p.update(restore_test=dict(verified=True),memory=dict(restore_checked=True))
    for t in (7,8,9):
        sample(t,12,closed=(True,False))
        right(t,.025 if t==7 else .041)
    step(p,9,'approach')
    p['rear_route']['center_target'].update(straddled=True,target_source='right_local',peer_W_mm=[15,-271,-76],samples=5)
    r.update(old)
    r.update(before=7,moved=8,event='withdraw',upper_ready='R1',unloaded=True)
    assert prepare(a,p)['status']=='confirmed'
    d=switch(9,1)
    assert not gate.check(d,p)
    assert not v.check(9,d,p,[])
    gate.record(a,d,p)
    ae.validate(v.folder,None,d,4)
    assert not v.arm.repinch[1].get('tested')


@pytest.mark.parametrize('missing',['open_clear','remaining_secure','R0_anchor','settled','continuous_wrap'])
def test_unresolved_release_no_motion_no_duplicates(environment,missing):
    v,r,calls,sample,frames=environment
    a,p,right=opening(environment)
    if missing=='continuous_wrap':r['right'][missing]=False
    else:r[missing]=False
    assert not prepare(a,p)['post_open_clear']
    assert gate.check(_manual(1),p)
    sample(5,12,closed=(True,False))
    right(5,.006)
    frames[5]['previous_action'][:]=0
    dict(v.arm.ring)[5].update(ae.sensors(frames[5]))
    step(p,5,'withdraw')
    assert prepare(a,p)['status']=='unchanged' and len(calls)==1
    if missing=='settled':
        sample(6,12,closed=(True,False))
        right(6,.006)
        step(p,6,'withdraw')
        p['history']=[dict(at=5,request_review=True)]
        r['settled']=True
        assert prepare(a,p)['post_open_clear'] and len(calls)==2
        assert not gate.check(_manual(1),p)


def test_cannot_skip_rear_or_restore():
    route=rear_route.Route()
    q=dict(geometry=dict(valid=True,rear_candidate=True),direct_center=True,restore_priority=True,
           checked_release=True,restore_ready=True)
    d=dict(rear_seen=True,restore_action='worked',restore_grips='arms_retained')
    assert route.can_raise(d,q)
    assert not route.can_raise(d,dict(q,checked_release=False))
    assert not route.can_raise(d,dict(q,restore_ready=False))
    assert not route.can_raise(d,dict(q,geometry=dict(valid=True,rear_candidate=False)))


@pytest.mark.parametrize('lane',['A','B'])
def test_first_command_at_zero(environment,lane):
    from types import SimpleNamespace as NS
    from . import direct_open
    v,r,calls,sample,frames=environment
    a=NS(wrist_mode='adaptive',folder=v.folder,history=[],approach=NS(verifier=v))
    job,parent,source=direct_open.START[lane]
    lesson=dict(operator_update='center',left_priority=True,rear_entry=True,post_wrap_only=True,
                retain_wrap=True,upper_mission='overhead-v28',direct_center=True,exchange_goal='R1',
                direct_release=[job,parent,source])
    p=dict(step=0,job=job,lane=lane,stage='check',closed=[[1],[1]],history=[],memory=dict(restore_checked=False),
           wrist_mode='adaptive',lessons=[lesson],restore_test=dict(first_view=True),
           restore_from=dict(parent_id=parent,parent_step=source,stage='wrists'),left_transfer=dict(mode='center_exchange'),
           actual=dict(finger_origin_spacing=[60,60]),rear_route=_route(None,'loaded'),
           upper_hem=dict(at=0,R0=dict(side='left',yellow=dict(cameras=[1],inward_mm=70))))
    sample(0,12)
    gate.prepare(a,p,c.fields())
    direct_open.offer(p,c.fields())
    assert p['direct_open']['allowed']
    d=switch(0,-1)
    d.update(stage='wrists',load_test=False,arms_bearing=False,settled_both=False,bilateral_now=False,
             wrap_test='unload',restore_action='untried',restore_grips='untested',restore_basis='pending',
             release_observation='clear',release_evidence='secure left purchase, two wrists covered')
    for s in ('left','right'):
        d.update({s+'_state':'enveloped',s+'_wrap':'covered',s+'_exposure_view':'none'})
    assert direct_open.isolated(d) and not direct_open.check(d,p,gate.check)
    direct_open.record(a,d,p)
    gate.record(a,d,p)
    assert a.direct_at==v.arm.direct_at==v.arm.origin==0 and not v.arm.transferred
    for t in (1,2):
        sample(t,12,closed=(True,False))
        if t==1:
            frames[t]['previous_action'][1,8]=-1
            dict(v.arm.ring)[t].update(ae.sensors(frames[t]))
    step(p,2,'withdraw')
    p.update(stage='wrists',closed=[[1],[0]],actual=dict(finger_origin_spacing=[60,90]),
             restore_test=dict(arm_probe=True,pending=None,command_sent=False,jaw_motion=False,fresh_forearms=False))
    p.pop('direct_open')
    r.update(tool='R1',event='release',lower_free='unknown',upper_ready='unknown',R0_anchor=True,
             R0_upper_linked=False,R1_upper_linked=False,exchange_site='unknown',exchange_evidence='pads separate',
             center_a='unknown',center_b='unknown',center_clear=False,center_linked=False,center_evidence='unknown',
             deep_left=False,deep_right=False,balanced=False,deep_evidence='uncertain',unloaded=False)
    assert prepare(a,p)['post_open_clear']
    assert p['bilateral_check']['last_release']['at']==0 and not gate.check(_manual(1),p)
