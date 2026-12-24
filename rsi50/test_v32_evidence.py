"""B-only operational wrap continuity. No simulator or live model calls."""
import pytest
from . import arm_evidence as ae,common as c
from .test_arm_evidence import environment
from .test_v31_route import opening,step,switch


WORK=dict(prior_wraps=True,left_return='occluded',right_return='visible',no_slip=True,
          anchor_secure=True,working_evidence='Previously seated, no escape. Left underside hidden. R0 secure.')


def trial(env):
    v,r,calls,sample,frames=env
    a,p,right=opening(env)
    p['lessons'][0]['working_support']=True
    launch=c.read(v.folder/'launch.json')
    c.write(v.folder/'launch.json',dict(launch,lessons=p['lessons']))
    v.arm.working=ae.working_mode(p)
    v.arm.direct=v.arm.rear=v.arm.deep=v.arm.upper=True
    v.arm.center=p['rear_route']['center_target']
    r.update(WORK)
    r['left'].update(continuous_wrap=False,past_fist=False,view_b='unknown',evidence_b='')
    return p,right


def test_working_not_independent(environment):
    v,r,*_=environment
    p,right=trial(environment)
    assert ae.working_mode(p) and not ae.working_mode(dict(p,lane='A'))
    assert not ae.working_mode(dict(p,wrist_mode='independent'))
    result=v.arm.preview(v,p)
    assert result['status']=='working' and result['post_open_clear']
    assert not v.arm.transferred and not v.confirmed
    assert v.arm.review(v,4,v.arm.origin)[0]
    audit=c.read(v.folder/'forearm-preview/0000004/audit.json')
    assert audit['working_support'] and not audit['confirmed']


@pytest.mark.parametrize('changes',[dict(prior_wraps=False),dict(right_return='exposed'),dict(left_return='unknown'),
        dict(no_slip=False),dict(settled=False),dict(anchor_secure=False),dict(R0_anchor=False),
        dict(open_clear=False),dict(working_evidence='')])
def test_loss_stops_withdrawal(environment,changes):
    v,r,*_=environment
    p,_=trial(environment)
    r.update(changes)
    z=v.arm.preview(v,p)
    assert z['status']=='unverified' and not z['post_open_clear']


def test_working_restore_then_fresh_close(environment):
    v,r,calls,sample,frames=environment
    p,right=trial(environment)
    v.arm.preview(v,p)
    old=dict(r)
    for k in list(r):
        if k not in ae.REPORT['properties'] and k not in ae.WORKING:del r[k]
    for t in (5,6):
        sample(t,12,closed=(True,False))
        right(t,.025)
    r.update(before=4,moved=5,event='withdraw')
    why,_=v.arm.review(v,6,4,restore=True)
    assert why and v.arm.working_clear
    d=dict(at=6,restore_action='worked',restore_grips='arms_retained',effect='uncertain',opening_match='changed')
    ae.validate_restore(v.folder,dict(at=4,observed_at=6),d)
    ae.validate(v.folder,None,d,4,restore=True)
    for t in (7,8,9):
        sample(t,12,closed=(True,False))
        right(t,.025 if t==7 else .041)
    step(p,9,'approach')
    v.arm.center=p['rear_route']['center_target']
    v.arm.center.update(straddled=True,target_source='right_local')
    r.update(old)
    r.update(before=7,moved=8,event='withdraw',upper_ready='R1')
    z=v.arm.preview(v,p)
    assert z['status']=='working' and z['working_support']
    d=dict(switch(9,1),stage='wrists',load_test=False,bilateral_now=False,arms_bearing=False,
           settled_both=False,left_state='enveloped',right_state='enveloped')
    assert not ae.exchange_error(d,z,[True,False],working=True)
    assert ae.exchange_error(d,z,[True,False])
    ae.validate(v.folder,None,d,7,working_close=True)
    with pytest.raises(ValueError):ae.validate(v.folder,None,dict(d,arms_bearing=True),7,working_close=True)
