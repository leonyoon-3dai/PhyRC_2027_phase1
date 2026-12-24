from types import SimpleNamespace as NS
import numpy as np
from . import wrap_continuity as wc, bilateral, common as c, arm_evidence as ae
import pytest

def packet():
    return dict(lessons=[dict(retain_wrap=True,operator_update='HITL',rear_entry=True)],
                step=0,stage='wrists',closed=[[1],[1]],memory={})

def decision():
    return dict(left_wrap='covered',right_wrap='covered',left_state='enveloped',right_state='enveloped',
                left='blue near stripes',right='right side covered',left_exposure_view='none',right_exposure_view='none',
                bilateral_now=False,arms_bearing=False,wrap_test='capture',effect='progress')

def test_limited_to_activated_adaptive_live_evidence(tmp_path):
    p=packet()
    p['lessons'][0]['parent_wrap_observed']={'left':{'at':12},'right':{'at':12}}
    a=NS(folder=tmp_path,wrist_mode='independent')
    assert not wc.prepare(a,p,c.fields())['properties'] and 'wrap_context' not in p
    a.wrist_mode='adaptive'
    schema=wc.prepare(a,p,c.fields())
    assert 'wrap_test' in schema['properties'] and not p['wrap_context']['pair']
    d=decision()
    wc.record(a,p,d)
    wc.prepare(a,p,c.fields())
    assert p['wrap_context']['pair'] and not c.lines(tmp_path/'wrap-continuity.jsonl')[0]['both_held']
    del p['lessons'][0]['retain_wrap']
    assert not wc.enabled(p['lessons'],'adaptive')

def test_coverage_through_occlusion_only_direct_escape_is_loss():
    d=decision()
    p=dict(wrap_context={'pair':True})
    st=wc.next_state({},d,5)
    d.update(left_wrap='occluded',left_state='unknown')
    assert not wc.check(d,p)
    st=wc.next_state(st,d,8)
    assert st['protected']==['left','right'] and st['observed']['left']==5
    d.update(left_state='lost')
    assert wc.check(d,p)
    d.update(left_wrap='outside')
    assert wc.check(d,p)
    d.update(left_exposure_view='R1_head',left='left wrist visibly outside bottom opening')
    assert not wc.check(d,p)
    st=wc.next_state(st,d,12)
    assert st['protected']==['right'] and st['exposed']==['left']
    assert wc.next_state(st,decision(),13)['exposed']==[]

def test_closed_window_only_after_restore_probe():
    v=NS(grip=[True,True],grip_change=None,frames=[1],arm=ae.Evidence())
    v.arm.upper=True
    p=dict(packet(),step=25,wrap_context={'pair':True},restore_from={'parent_id':34},history=[dict(decision(),at=14)])
    wc.observe_origin(v,p)
    assert v.arm.origin is None
    p['memory']['restore_checked']=True
    wc.observe_origin(v,p)
    assert v.arm.origin==14 and not v.arm.transferred
    v.arm.origin=None
    p['wrap_context']['exposed']=['left']
    wc.observe_origin(v,p)
    assert v.arm.origin is None

def test_wrap_alone_never_opens_or_grants_support():
    d=dict(decision(),segments=[dict(robots=[[0]*8+[-1],[0]*9])],close_run=False,save=True)
    p=dict(packet(),wrap_context={'pair':True},bilateral_check={'arm_retest':True,'exchange':{'repinch':{}},
            'forearm_preview':{'at':0,'status':'unverified'}})
    assert bilateral.check(d,p)
    d.update(arms_bearing=True,bilateral_now=True)
    assert wc.check(d,p)
    p['bilateral_check']['forearm_preview']=dict(status='confirmed',at=-1)
    assert wc.check(d,p)

def test_depth_ray_flicker_only():
    sides=dict(left='hidden',right='above')
    o={'gripper_close_command':np.ones((2,1))}
    a=NS(wrap_state={'protected':['left','right']},stage='wrists',approach=NS(unresolved=set()),
         evidence=NS(sides=sides,grip=[True,True]),release=False,moves=[np.zeros((2,9))],pending='',
         status=dict(right=True))
    event='new opening or depth cue at right; check actual layers'
    def check():return wc.defer_depth(a,o,{},sides,event,event)
    assert check()
    a.moves[0][0,8]=-1
    assert not check()
    a.moves[0][0,8]=0
    a.evidence.grip[0]=False
    assert not check()
    a.evidence.grip[0]=True
    a.evidence.sides=dict(left='straddle',right='above')
    assert not check()
    a.evidence.sides=sides
    event='possible grip loss R0; verify cloth and closure'
    assert not check()
