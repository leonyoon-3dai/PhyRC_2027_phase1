"""Center exchange tests use public fields and a local independent reviewer double."""
from copy import deepcopy

import pytest
from . import arm_evidence as ae, bilateral as gate, common as c, rear_geometry as rg
from .test_arm_evidence import environment
from .test_forearm_preview import prepare
from .test_upper_exchange import change,setup,accept
from .test_rear_exchange import _route,_manual


def step(p,t,phase):
    p.update(step=t,rear_route=_route('R1' if phase!='loaded' else None,phase))
    p['rear_route']['center_target']=dict(at=t,clear_candidate=True,old_inner=t==2,near_target=t>=6,
        straddled=t==6,target_W_mm=[14,-271,-76],cameras=[1,4])


def center(env,disturb=False):
    v,r,calls,sample,frames=env
    a,p=setup(env)
    p.update(lessons=[dict(left_priority=True,rear_entry=True,retain_wrap=True,post_wrap_only=True,
             operator_update='center',upper_mission='overhead-v28')],left_transfer=dict(mode='center_exchange'))
    c.write(v.folder/'launch.json',dict(revision='rear-v24',lane='B',lessons=p['lessons'],test=dict(mode='adaptive')))
    step(p,2,'loaded')
    def right(t,x):
        frames[t]['jaws'][:]=[[0,.012,0],[x,0,0]]
        v.frames[t][1][:]=frames[t]['jaws']
        frames[t]['previous_action'][:]=0
        if t in (1,5,8):frames[t]['previous_action'][1,0]=.1
        if disturb and t==1:frames[t]['previous_action'][0,0]=.1
        if t==3:frames[t]['previous_action'][1,8]=-1
        dict(v.arm.ring)[t].update(ae.sensors(frames[t]))
    for t in (1,2):right(t,.006)
    r.update(lower_free='R1',tool='R1',exchange_site='inner_upper',R1_upper_linked=True,R0_anchor=True,
             center_a='R0_wrist',center_b='R1_head',center_linked=True,center_clear=True,
             center_evidence='same continuous center with room',deep_left=False,deep_right=True,
             balanced=False,deep_evidence='left remains short, right deep')
    return a,p,right


def switch(t,command):
    d=change(t,0,command)
    d['segments'].append(dict(steps=2,robots=[[0]*9,[0]*9]))
    return d


def test_center_end_to_end(environment):
    v,r,calls,sample,frames=environment
    a,p,right=center(environment)
    z=prepare(a,p)
    assert z['status']=='confirmed' and z['deep_right'] and not z['balanced']
    d=switch(2,-1)
    assert gate.check(change(2,0,-1),p)
    assert gate.check(change(2,-1,0),p)
    assert gate.check(d,dict(p,lane='A'))
    assert gate.check(d,dict(p,left_transfer=dict(mode='left_feed')))
    for field,bad in dict(center_a='R1_head',R0_anchor=False,center_linked=False,center_clear=False,
                           exchange_site='outer_upper',lower_free='unknown',center_evidence='').items():
        q=deepcopy(p)
        q['bilateral_check']['forearm_preview'][field]=bad
        assert gate.check(d,q)
    for field,bad in dict(old_inner=False,cameras=[1],clear_candidate=False,at=1).items():
        q=deepcopy(p)
        q['bilateral_check']['center_exchange'][field]=bad
        assert gate.check(d,q)
    accept(a,p,d)
    for t in (3,4):
        sample(t,12,closed=(True,False))
        right(t,.006)
    step(p,4,'withdraw')
    p.update(closed=[[1],[0]],actual=dict(finger_origin_spacing=[60,90]))
    r.update(before=2,moved=3,event='release',lower_free='unknown',R1_upper_linked=False,exchange_site='unknown')
    assert prepare(a,p)['status']=='confirmed' and p['bilateral_check']['last_release']['detached']
    assert not gate.check(_manual(1),p) and gate.check(_manual(0),p)
    assert gate.check(switch(4,1),p)
    for t in (5,6):
        sample(t,12,closed=(True,False))
        right(t,.025)
    step(p,6,'approach')
    r.update(before=4,moved=5,event='withdraw',upper_ready='R1')
    assert prepare(a,p)['status']=='confirmed'
    q=deepcopy(p)
    q['bilateral_check']['center_exchange']['straddled']=False
    assert gate.check(switch(6,1),q)
    accept(a,p,switch(6,1))
    for t in (7,8,9):
        sample(t,12)
        right(t,.025 if t==7 else .034)
        if t==7:
            p.update(closed=[[1],[1]],actual=dict(finger_origin_spacing=[60,60]))
            step(p,7,'loaded')
            prepare(a,p)
            assert p['bilateral_check']['center_exchange']['stage']=='test_capture'
            assert gate.check(_manual(0),p)
    step(p,9,'loaded')
    r.update(before=7,moved=8,event='unload',upper_ready='unknown',R1_upper_linked=True)
    assert prepare(a,p)['status']=='confirmed'
    assert p['bilateral_check']['center_exchange']['stage']=='linked'
    assert gate.check(switch(9,-1),p)


def test_center_unilateral_only(environment):
    a,p,right=center(environment,True)
    prepare(a,p)
    assert gate.check(switch(2,-1),p)


def test_center_not_inherited(environment):
    a,p,right=center(environment)
    p['lessons'][0]['center_recheck']=True
    p['restore_from']=dict(parent_id=52,parent_step=217)
    prepare(a,p)
    assert p['bilateral_check']['center_exchange']['stage']=='test_capture'
    assert gate.check(switch(2,-1),p)


def test_actual_center_geometry():
    # Positions from public B052@217 with synthetic opposing pad geometry.
    def pose(x,y,z):
        return dict(valid=True,point_W_mm=[[x,y,z],[x-20,y,z],[x+20,y,z],[x,y,z+50],[x,y,z+80]],arm_clearance_mm=69)
    a=pose(-94,-218,-23)
    b=pose(123,-312,-83)
    k=dict(inward_mm=35,normal_mm=15)
    u=dict(at=217,linked_pair=dict(cameras=[1,4],left_W_mm=[-34,-241,-60],right_W_mm=[14,-272,-76]),
           R0=dict(k,yellow=k),R1=dict(k,yellow=k))
    p=dict(step=217,upper_hem=u,actual=dict(wearer=dict(source='reset',wrists_right_left_W=[[189,-25,-17],[-190,-31,-14]])))
    goal=rg.center_target(p,a,b)
    assert goal['old_inner'] and goal['clear_candidate'] and not goal['near_target']
    b=pose(14,-272,-76)
    goal=rg.center_target(p,a,b)
    assert goal['near_target'] and goal['straddled'] and not goal['old_inner']
    assert not rg.center_target(p,pose(-70,-272,-76),b)['clear_candidate']
    u['linked_pair']['cameras']=[1]
    assert not rg.center_target(p,a,b)['clear_candidate']
