"""Upper-v23 isolated grip exchange. All visual reviews are local test doubles."""
import pytest
from . import arm_evidence as ae,bilateral as gate,common as c
from .test_arm_evidence import arm_claim,environment
from .test_forearm_preview import start,prepare,open_one

def change(t,a,b):
    return arm_claim(t,segments=[dict(steps=1,robots=[[0]*8+[a],[0]*8+[b]])])

def setup(env):
    v,r,calls,sample,frames=env
    a,p=start(env)
    c.write(v.folder/'launch.json',dict(revision='upper-v23'))
    p.update(upper_hem={},event='retention evidence occluded at left')
    p['memory']['held_at_last_decision']='check'
    v.confirmed.clear()
    r.update(lower_free='R0',upper_ready='unknown',exchange_site='lower',R0_upper_linked=False,R1_upper_linked=False,
             exchange_evidence='R0 wrist and R1 head show unloaded lower loop, opposite grip secure')
    sample(1,17,move=True)
    sample(2,17)
    return a,p

def accept(a,p,d):
    v=a.approach.verifier
    assert not gate.check(d,p)
    assert not v.check(p['step'],d,p,[])
    gate.record(a,d,p)
    ae.validate(v.folder,None,d,0)

def test_unload_reposition_regrasp_then_opposite(environment):
    v,r,calls,sample,frames=environment
    a,p=setup(environment)
    assert prepare(a,p)['lower_free']=='R0'
    assert gate.check(change(2,0,-1),p)
    assert gate.check(change(2,-1,-1),p)
    accept(a,p,open_one(2))
    opened=(False,True)
    sample(3,17,closed=opened,opened=True)
    sample(4,17,closed=opened)
    p.update(step=4,closed=[[0],[1]],actual=dict(finger_origin_spacing=[90,60]))
    r.update(before=2,moved=3,event='release',lower_free='unknown')
    assert prepare(a,p)['status']=='confirmed'
    assert gate.check(change(4,0,-1),p)
    assert gate.check(change(4,1,0),p)
    move=change(4,0,0)
    move['segments'][0]['robots'][1][0]=.1
    assert gate.check(move,p)
    move['segments'][0]['robots'].reverse()
    assert p['bilateral_check']['last_release']['detached']
    p['bilateral_check']['last_release']['detached']=False
    assert gate.check(move,p)
    p['bilateral_check']['last_release']['detached']=True
    accept(a,p,move)
    sample(5,20,closed=opened,move=True)
    sample(6,20,closed=opened)
    p['step']=6
    r.update(before=4,moved=5,event='withdraw',upper_ready='R0')
    assert prepare(a,p)['status']=='confirmed'
    accept(a,p,change(6,1,0))
    sample(7,20)
    p.update(step=7,closed=[[1],[1]])
    assert prepare(a,p)['status']!='confirmed'
    probe=change(7,0,0)
    probe.update(arms_bearing=False,bilateral_now=False)
    probe['segments'][0]['robots'][0][0]=.1
    assert gate.check(probe,p)
    p['actual']['finger_origin_spacing'][0]=61
    assert not gate.check(probe,p)
    assert gate.check(change(7,0,-1),p)
    sample(8,18,move=True)
    sample(9,18)
    r.update(before=7,moved=8,event='unload',upper_ready='unknown',R0_upper_linked=True)
    p['step']=9
    assert prepare(a,p)['status']=='confirmed'
    assert v.arm.repinch[0]['tested']==9
    assert gate.check(change(9,0,-1),p)
    sample(10,18,move=True)
    sample(11,18)
    for t in (10,11):
        frames[t]['jaws'][1,0]=.005
        v.frames[t][1][1,0]=.005
    dict(v.arm.ring)[10]['travel']=[False,True]
    frames[10]['previous_action'][:]=0
    frames[10]['previous_action'][1,1]=.04
    r.update(before=9,moved=10,tool='R1',lower_free='R1',exchange_site='outer_upper',R1_upper_linked=True)
    p['step']=11
    assert prepare(a,p)['status']=='confirmed'
    assert len(calls)==5
    accept(a,p,change(11,0,-1))

@pytest.mark.parametrize('bad',['unknown','tool','lost','one_view','insecure','unsettled','hard_alert',
                                'no_origin','ambiguous','unlinked_outer','conflicting_upper'])
def test_no_unsupported_opening(environment,bad):
    v,r,calls,sample,frames=environment
    a,p=setup(environment)
    if bad=='unknown':r['lower_free']='unknown'
    if bad=='tool':r['lower_free']='R1'
    if bad=='ambiguous':r['exchange_site']='unknown'
    if bad=='unlinked_outer':r['exchange_site']='outer_upper'
    if bad=='conflicting_upper':r['R0_upper_linked']=True
    if bad=='lost':r['left']['arm_retains']=False
    if bad=='one_view':r['right']['view_b']=r['right']['view_a']
    if bad=='insecure':r['remaining_secure']=False
    if bad=='unsettled':r['settled']=False
    if bad=='hard_alert':p['event']='grip loss'
    if bad=='no_origin':v.arm.origin=None
    prepare(a,p)
    assert gate.check(open_one(2),p) or v.check(2,open_one(2),p,[])
    sample(3,17)
    p['step']=3
    prepare(a,p)
    assert len(calls)<=1
    assert not (v.folder/'single-support.jsonl').exists()


def test_later_task_leaves_exchange_only_on_independent_completion(environment):
    v,r,calls,sample,frames=environment
    a,p=setup(environment)
    d=arm_claim(2,stage='grasp')
    assert not ae.completed(d,r,[True,True])
    r.update(lower_free='unknown',exchange_site='unknown',R0_upper_linked=True,R1_upper_linked=True)
    assert prepare(a,p)['status']=='confirmed'
    accept(a,p,d)
    assert v.arm.advanced
    sample(3,17)
    p.update(stage='grasp',step=3)
    assert not prepare(a,p) and p['bilateral_check']['upper_complete']
    assert not v.arm.upper and 'exchange' not in p['bilateral_check']
    p['closed']=[[0],[1]]
    assert gate.check(change(3,0,-1),p)


def test_independent_does_not_receive_experiment(environment):
    a,p=setup(environment)
    a.wrist_mode='independent'
    assert not prepare(a,p)
    assert 'exchange' not in p['bilateral_check']
