from types import SimpleNamespace as NS
from unittest.mock import patch
import numpy as np
from . import rear_route as r,common as c


def tool(**kw):
    g=dict(valid=True,arm_clearance_mm=63.,rear_candidate=False,high_candidate=False,above_corridor=False)
    return dict(g,**kw)


def setup(tmp_path):
    a=NS(folder=tmp_path,source={'support':'arms'},pair=[1],limbs=None,wrist_mode='adaptive',
         approach=NS(verifier=NS(arm=NS(advanced=False,origin=None))))
    p=dict(step=0,stage='wrists',closed=[[0],[1]],upper_test={})
    d=dict(route_views='Front and side views',rear_seen=True,high_seen=True,top_target=True,stage='wrists',
           save=True,segments=[dict(steps=2,robots=[[0.]*9,[0.]*9])])
    return a,p,d,r.Route()


def observe(route,a,p,t,g):
    p['step']=t
    with patch.object(r.rear_geometry,'measure',return_value=g):
        route.prepare(a,p,{})
        route.describe(p,c.fields())
    return p['rear_route']['phase']


def test_no_low_or_inherited_approach(tmp_path):
    a,p,d,route=setup(tmp_path)
    p['restore_test']={'arm_probe':True}
    ready=tool(rear_candidate=True,high_candidate=True,above_corridor=True)
    assert observe(route,a,p,0,ready)=='withdraw'
    assert 'open restoration' in p['upper_test']['next_check']
    assert not route.record(a,d,p)
    p.pop('restore_test')
    assert observe(route,a,p,1,tool(above_corridor=True))=='withdraw'
    cmd=d['segments'][0]['robots'][0]
    cmd[3]=.02
    assert route.check(d,p)
    cmd[3]=0
    cmd[8]=1
    assert route.check(d,p)
    cmd[8]=0
    assert observe(route,a,p,2,ready)=='withdraw'
    assert route.record(a,d,p) and route.phase=='raise'
    assert not route.record(a,d,p)
    assert observe(route,a,p,3,ready)=='raise'
    d['high_seen']=False
    assert not route.record(a,d,p)
    d['high_seen']=True
    assert route.record(a,d,p)
    assert observe(route,a,p,4,tool(above_corridor=True))=='approach'
    cmd[8]=1
    assert not route.check(d,p)
    d['top_target']=False
    assert route.check(d,p)
    assert observe(route,a,p,5,tool())=='withdraw'
    assert route.high is route.rear is None and route.check(d,p)


def test_midsegment_dip_invalidates_and_new_grip_resets(tmp_path):
    a,p,d,route=setup(tmp_path)
    assert observe(route,a,p,0,tool(rear_candidate=True))=='withdraw'
    assert route.record(a,d,p)
    assert observe(route,a,p,5,tool(rear_candidate=True,high_candidate=True,above_corridor=True))=='raise'
    assert route.record(a,d,p)
    with patch.object(r.rear_geometry,'measure',return_value=tool()):
        assert route.guard(6,dict(gripper_close_command=[[0],[1]]),None,np.zeros((2,9)))
    assert route.phase=='withdraw'
    p['closed']=[[1],[0]]
    assert observe(route,a,p,7,tool())=='withdraw' and route.j==1 and not route.high
    p['closed']=[[1],[1]]
    assert observe(route,a,p,8,tool())=='loaded'
    for mode in ('independent','active_test'):
        a.wrist_mode=mode
        assert not r.enabled(a,p)


def test_lateral_recovery_allowed_and_support_tool_still(tmp_path):
    a,p,d,route=setup(tmp_path)
    observe(route,a,p,0,tool(arm_clearance_mm=43))
    actions=d['segments'][0]['robots']
    actions[0][1]=.08
    assert not route.check(d,p)
    actions[1][0]=.05
    assert route.check(d,p)
    actions[1][0]=0
    for distance,blocked in [(45,False),(42,True)]:
        with patch.object(r.rear_geometry,'measure',return_value=tool(arm_clearance_mm=distance)):
            reason=route.guard(1,dict(gripper_close_command=[[0],[1]]),None,np.array(actions))
            assert bool(reason)==blocked
