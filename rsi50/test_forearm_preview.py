"""Public 20 Hz fixtures and a local audit double, without a model or simulator."""
from types import SimpleNamespace
import numpy as np
import pytest

from . import arm_evidence as ae, bilateral as gate, common as c
from .test_arm_evidence import environment, arm_claim


def start(env):
    v,report,calls,sample,_=env
    sample(0,12)
    v.arm.origin=0
    v.confirmed={'left':0,'right':0}
    a=SimpleNamespace(folder=v.folder,approach=SimpleNamespace(verifier=v),history=[])
    p=dict(stage='arms',step=2,history=[dict(at=0)],lane='B',closed=[[1],[1]],
           event='complete',memory=dict(held_at_last_decision='both',restore_checked=True),
           actual=dict(finger_origin_spacing=[60,60]))
    return a,p


def prepare(a,p):
    gate.prepare(a,p,c.fields())
    return p['bilateral_check'].get('forearm_preview')


def open_one(i):
    return arm_claim(i,segments=[dict(steps=1,robots=[[0]*8+[-1],[0]*9])])


def test_screen_once_then_accept_signed_report_for_same_observation(environment):
    v,r,calls,sample,_=environment
    a,p=start(environment)
    sample(1,6,move=True)
    sample(2,6)
    assert prepare(a,p)['status']=='confirmed'
    assert prepare(a,p)['unloaded'] and len(calls)==1
    assert not v.arm.transferred and v.confirmed=={'left':0,'right':0}
    assert not (v.folder/'single-support.jsonl').exists()
    assert (v.folder/'forearm-preview/0000002/audit.json').is_file()
    d=open_one(2)
    assert not gate.check(d,p) and not v.check(2,d,p,[])
    assert v.arm.transferred and len(calls)==1
    assert (v.folder/'single-support/0000002-forearms/audit.json').is_file()
    assert not (v.folder/'forearm-preview/0000002').exists()
    ae.validate(v.folder,None,d,0)
    # After opening the old wrist evidence and the pre-opening check cannot prove support.
    sample(3,6,closed=(False,True),opened=True)
    p.update(step=3,closed=[[0],[1]])
    assert not prepare(a,p)
    assert v.check(3,arm_claim(3),p,[]) and len(calls)==1
    sample(4,6,closed=(False,True))
    r.update(before=2,moved=3,event='release')
    assert not v.check(4,arm_claim(4),p,[]) and len(calls)==2


@pytest.mark.parametrize('bad',['one_view','remaining','settled','unloading','no_accept'])
def test_stale_or_inconclusive_never_opens_or_repeats_review(environment,bad):
    v,r,calls,sample,_=environment
    a,p=start(environment)
    if bad=='one_view':r['right']['view_b']=r['right']['view_a']
    if bad=='remaining':r['remaining_secure']=False
    if bad=='settled':r['settled']=False
    if bad=='unloading':r['unloaded']=False
    sample(1,7,move=True)
    sample(2,7)
    item=prepare(a,p)
    assert item['status']==('confirmed' if bad=='no_accept' else 'unverified')
    if bad!='no_accept':
        assert gate.check(open_one(2),p) and v.check(2,open_one(2),p,[])
    sample(3,7)
    p['step']=3
    assert prepare(a,p)['status']=='unchanged'
    assert gate.check(open_one(3),p) and v.check(3,open_one(3),p,[])
    assert len(calls)==1 and not v.arm.transferred
    assert not (v.folder/'single-support.jsonl').exists()
    sample(4,5,move=True)
    sample(5,5)
    r.update(before=3,moved=4)
    p['step']=5
    assert prepare(a,p)['before']==3 and len(calls)==2


@pytest.mark.parametrize('case',['stationary','passive','still_moving','widen','missing',
                                'alert','restore','not_paired','stop'])
def test_ignore_noise_and_incomplete_observations(environment,case):
    v,r,calls,sample,_=environment
    a,p=start(environment)
    x=12 if case=='stationary' else 21 if case=='widen' else 7
    sample(1,x,move=case!='passive')
    sample(2,x,move=case=='still_moving')
    if case=='missing':v.arm.ring.popleft()
    if case=='alert':p['event']='possible grip loss'
    if case=='restore':p.update(restore_from={'stage':'arms'},memory=dict(restore_checked=False))
    if case=='not_paired':v.arm.origin=None
    if case=='stop':p['last_translation']=dict(transfer_stop=dict(at=1))
    screen=prepare(a,p)
    assert not calls and (not screen or screen['status']=='pending')


def test_axial_relief_instead_of_width_from_actual_sensor(environment):
    v,r,calls,sample,_=environment
    a,p=start(environment)
    sample(1,18,move=True)
    sample(2,18)
    p['executed_motion']=dict(actual=dict(jaws_W_mm=[[0,6,0],[0,0,0]]))
    assert prepare(a,p)['status']=='confirmed' and len(calls)==1


def test_new_alert_cannot_recycle_previous_test_or_report(environment):
    v,r,calls,sample,_=environment
    a,p=start(environment)
    sample(1,6,move=True)
    p['step']=1
    assert prepare(a,p)['status']=='pending' and gate.check(open_one(1),p)
    sample(2,6)
    p['step']=2
    assert prepare(a,p)['status']=='confirmed'
    sample(3,6)
    p.update(step=3,event='possible grip loss')
    assert gate.check(open_one(3),p)
    assert not prepare(a,p)
    assert v.check(3,open_one(3),p,[]) and len(calls)==1


def test_no_movement_after_rejected_opposite_motion():
    x=np.zeros((2,3))
    v=SimpleNamespace(unresolved_tests={'left':dict(signature=('same',),step=8,opposite=1)},
                      arm=SimpleNamespace(ring=[(9,dict(closed=[True,True],travel=[False,True]))]),
                      frames=[(8,x,None),(9,x.copy(),None)])
    assert gate._same_unresolved(v,'left',('same',),9)
    v.frames[-1][1][1,0]=.001
    assert not gate._same_unresolved(v,'left',('same',),9)
