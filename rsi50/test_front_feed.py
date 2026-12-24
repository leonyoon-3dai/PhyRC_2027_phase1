"""CPU-only front handoff and progression checks."""
from types import SimpleNamespace
import pytest
from . import front_feed as f, bilateral, arm_evidence as ae, left_transfer
from .test_arm_evidence import arm_claim, environment
from .test_forearm_preview import prepare
from .test_v30_center import center
from .test_upper_exchange import accept

ACTOR = SimpleNamespace(wrist_mode='adaptive')
GRIP = [True,True]


def proof(**extra):
    base = dict(at=20,status='confirmed',event='unload',tool='R0',before=15,moved=18,
                deep_left=True,deep_right=True,balanced=True,deep_evidence='blue, stripe and hidden return',
                unloaded=True,settled=True,remaining_secure=True,slack='slack',
                open_clear=True,panel='located',panel_evidence='middle',
                distinct_cuffs=False,cuff_evidence='',neck_and_shoulders=False,neck_evidence='')
    return dict(base,**extra)


def frame(advanced=False,free=False):
    bc = dict(arm_retest=True,prior_pair=True)
    if advanced:bc.update(upper_complete=True,arm_only=True)
    else:bc.update(forearm_preview=proof(),exchange={'repinch':{}})
    if free:bc['last_release']=dict(at=14,jaw='R0',separation_observed=True)
    w = dict(source='reset',jaw_W=[[-95,-160,100],[98,-201,115]],
             base_yaw_W_deg=[90,-125],elbows_right_left_W=[[190,-272,-157],[-199,-251,-132]])
    p = dict(left_transfer={'mode':'left_feed'},bilateral_check=bc,stage='grasp' if advanced else 'wrists',
             step=20,history=[dict(at=14)],closed=[[int(not free)],[1]],
             actual=dict(finger_origin_spacing=[88,60],wearer=w))
    f.prepare(ACTOR,p)
    return p


def seg(j=0,motion=0,switch=0):
    a = [[0.]*9,[0.]*9]
    a[j][0],a[j][8]=motion,switch
    return dict(steps=4,robots=a)


def cmd(*rows,**kw):
    return dict(arm_claim(20,stage='grasp',center_target='visible neck-adjacent blue',
                          segments=[*rows,seg()],clearance_views='two views clear'),**kw)


@pytest.mark.parametrize('lane',['A','B'])
def test_grasp_without_forced_regrip(lane):
    p = frame()
    if lane=='B':
        p['left_transfer']['mode']='center_exchange'
        p['bilateral_check']['center_exchange']=dict(stage='blocked')
    assert f.prepare(ACTOR,p)['phase']=='handoff'
    d=cmd(seg(motion=.05))
    assert not f.check(d,p) and not ae.phase(d,proof())
    assert not bilateral.check(d,p)
    assert f.transition(d,p,proof(),GRIP)
    assert not f.transition(dict(d,save=False),p,proof(),GRIP)
    assert not f.transition(dict(d,center_target=''),p,proof(),GRIP)
    assert f.check(cmd(seg(switch=-1)),p)
    assert f.check(cmd(seg(motion=.04),seg(1,.04)),p)
    assert f.check(cmd(seg(motion=-1)),p)
    assert f.check(cmd(seg(motion=.1),segments=[seg(motion=.1)]),p)
    assert not f.transition(d,p,proof(event='release'),GRIP)


@pytest.mark.parametrize('field',['settled','balanced','unloaded','deep_left','deep_right',
                                 'remaining_secure','slack','deep_evidence','at'])
def test_deny_unconfirmed_or_stale(field):
    p=frame()
    if field!='at':
        assert f.independent_error(cmd(),p,proof(**{field:False}),GRIP)
    p['bilateral_check']['forearm_preview'][field]=False
    assert f.prepare(ACTOR,p)['phase']!='handoff'
    assert f.check(cmd(),p)


def test_occluded_b_can_test_but_not_assume():
    p=frame()
    bc=p['bilateral_check']
    bc.pop('forearm_preview')
    bc['center_exchange']={'stage':'blocked'}
    p['left_transfer']['mode']='center_exchange'
    p['forearm_progress']=dict(at=20,left=dict(blue_front_mm=150,upper_mm=140,length_mm=220),
                               right=dict(blue_front_mm=190,length_mm=230))
    q=f.prepare(ACTOR,p)
    assert q['phase']=='relax' and 'blue fold' in q['advice']
    assert f.check(cmd(),p)
    bc['forearm_preview']=proof(status='unverified')
    assert f.prepare(ACTOR,p)['phase']=='reassess'
    bc['forearm_preview']=proof()
    assert f.prepare(ACTOR,p)['phase']=='handoff'
    bc['exchange']['repinch']['R1']=dict(tested=None)
    assert not f.prepare(ACTOR,p)['active']
    bc['exchange']['repinch']['R1']['tested']=19
    p['forearm_progress']['right']['delta_mm']=dict(blue_front_mm=-25,lower_mm=-20)
    assert not f.prepare(ACTOR,p)['active']


def test_protect_closed_recovery_not_a_claim():
    p=frame(True)
    p['history'][-1].update(effect='slipped')
    assert f.prepare(ACTOR,p)['phase']=='protect'
    assert f.check(cmd(),p)
    d=dict(stage='wrists',segments=[seg(motion=.1),seg()],arm_response='wrist and head clearance')
    assert not f.check(d,p)
    assert f.check(dict(d,segments=[seg(switch=-1),seg()]),p)
    assert f.check(dict(d,bilateral_now=True),p)
    assert f.check(dict(d,segments=[seg(motion=.1),seg(1,.2),seg()]),p)
    assert not f.check(dict(d,segments=[seg()]),p)


def test_front_single_release_and_reclose():
    p=frame(True)
    op=cmd(seg(switch=-1))
    assert not f.check(op,p) and not bilateral.check(op,p)
    assert not f.independent_error(op,p,proof(),GRIP)
    for kw in (dict(tool='R1'),dict(moved=12),dict(panel='unknown'),dict(balanced=False)):
        assert f.independent_error(op,p,proof(**kw),GRIP)
    assert f.check(cmd(seg(switch=-1),seg(switch=1)),p)
    assert f.check(cmd(seg(switch=-1),seg(1,switch=-1)),p)
    assert f.check(cmd(seg(switch=-1),seg(1,.1)),p)
    p=frame(True,True)
    assert f.check(cmd(seg(1,switch=-1)),p)
    assert f.check(cmd(seg(1,.1)),p)
    close=cmd(seg(switch=1))
    assert not f.check(close,p) and not bilateral.check(close,p)
    grip=[False,True]
    assert f.independent_error(close,p,proof(event='release'),grip)
    assert not f.independent_error(close,p,proof(event='withdraw'),grip)
    move=cmd(seg(motion=.05))
    assert not f.check(move,p)
    assert f.independent_error(move,p,proof(event='release',open_clear=False),grip)
    assert not f.independent_error(move,p,proof(event='release'),grip)
    p['bilateral_check']['last_release']['separation_observed']=False
    assert f.check(move,p) and f.check(close,p)


def test_real_sleeve_and_neck_progress():
    p=frame(True)
    d=cmd(seg(motion=.05),seg(1,.05),stage='sleeves')
    assert not left_transfer.check(d,p)
    assert ae.phase(d,proof())
    linked=proof(panel='linked')
    assert not ae.phase(d,linked) and not f.independent_error(d,p,linked,GRIP)
    d['stage']='head'
    assert ae.phase(d,linked)
    cuffs=proof(deep_left=False,distinct_cuffs=True,cuff_evidence='separate hands and cuffs')
    assert not ae.phase(d,cuffs) and not f.independent_error(d,p,cuffs,GRIP)
    d['stage']='finish'
    assert ae.phase(d,cuffs)
    assert not ae.phase(d,dict(cuffs,neck_and_shoulders=True,neck_evidence='both shoulders and V'))


def test_direct_review_after_closed_b_handoff(environment):
    v,r,calls,sample,frames=environment
    a,p,_=center(environment)
    a.wrist_mode='adaptive'
    r.update(deep_left=True,balanced=True,deep_evidence='left and right covered after relief')
    assert prepare(a,p)['status']=='confirmed'
    assert f.prepare(a,p)['phase']=='handoff'
    p['left_transfer']['mode']='front'
    d=cmd(at=2)
    assert not f.check(d,p)
    accept(a,p,d)
    assert v.arm.advanced and len(calls)==1
    for k in list(r):
        if k not in ae.REPORT['properties'] and k not in ae.DEEP:del r[k]
    r.update(event='unload',tool='R0',panel='located',panel_evidence='blue by neck',
             before=2,moved=3)
    sample(3,25,move=True)
    sample(4,25)
    p.pop('rear_route')
    p.update(step=4,stage='grasp',history=[dict(at=2)])
    assert not prepare(a,p)
    assert not v.arm.upper and v.arm.deep and p['bilateral_check']['upper_complete']
    assert f.prepare(a,p)['phase']=='front_probe'
    d=cmd(seg(switch=-1),at=4)
    assert not f.check(d,p)
    accept(a,p,d)
    assert len(calls)==2
