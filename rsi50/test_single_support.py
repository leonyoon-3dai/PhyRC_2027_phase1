"""Isolated CPU review tests. No operator, scorer or simulator."""
from copy import deepcopy
import numpy as np
import pytest
from . import single_support as s

CLAIM = dict(left_state='held',right_state='approaching',effect='progress',
             bilateral_now=False,left='PRIVATE_CLAIM')
PACKET = dict(multi_view_evidence=dict(left=False,right=False),history=['HISTORY_SECRET'])


@pytest.fixture
def audit(tmp_path,monkeypatch):
    monkeypatch.setattr(s.c,'LANE','A')
    calls = []
    reply = dict(side='left',verdict='confirmed',view_a='R0_head',view_b='R0_wrist',
                 evidence_a='upper and lower',evidence_b='loop around arm',same_loop=True,under_and_over_in_a=True,
                 supporting='R0',
                 opposite='R1',before=1,moved=2,actual_motion=True,continuity=True,
                 settled_now=True,reason='survives')
    def ask(dst,effort,prompt,schema,images,kind):
        assert (effort,kind)==('ultra','consult')
        assert len(images)<=16 and all(p.parent==dst for p in images)
        assert not any(x in prompt for x in ('PRIVATE_CLAIM','HISTORY_SECRET','left_state','held_at_last'))
        s.c.jsonschema.validate(reply,schema)
        calls.append((prompt,images))
        s.c.write(dst/'accepted.json',dict(attempt='test',effort='ultra'))
        return dict(reply)
    monkeypatch.setattr(s.c,'ask',ask)
    v=s.Verifier(tmp_path)
    v.limbs=np.array([[[0,0,0],[0,-.07,-.03],[0,-.25,-.13]]]*2)
    v.sections={side:dict(at_tip20=dict(lips_minus_tip_W=[[0,-100,10],[0,-110,-90]]))
                for side in s.SIDES}
    return v,calls,reply


def observe(v,i,moving=True):
    rgb=np.full((5,256,256,3),i,dtype=np.uint8)
    pos=np.zeros((2,3))
    if moving:
        pos[1,0]=i//2*.001
    v.observe(i,dict(rgb=rgb),pos,'enter')
    rgb.fill(0)
    pos.fill(0)


def probe(v):
    for i in range(1,4):
        observe(v,i)


def test_independent_review_and_reference(audit,tmp_path):
    v,calls,_=audit
    probe(v)
    original=deepcopy(CLAIM)
    assert v.check(3,CLAIM,PACKET,['parent-image']) is None
    assert CLAIM==original
    assert v.packet()['confirmed']==dict(left=3)
    assert s.c.read(tmp_path/'single-support/0000003-left/audit.json')['accepted']['attempt']=='test'
    for i in (4,5,6):
        observe(v,i)
        assert v.check(i,CLAIM,PACKET,[]) is None
        assert v.packet()['confirmed']==dict(left=3)
    assert len(calls)==1


@pytest.mark.parametrize('bad',[dict(side='right'),dict(view_b='R0_head'),dict(under_and_over_in_a=False),dict(supporting='R1'),dict(same_loop=False),
    dict(settled_now=False),dict(continuity=False),dict(before=0),dict(moved=3),
    dict(opposite='R0'),dict(actual_motion=False),dict(evidence_b=' '),
    dict(verdict='lost'),dict(verdict='unverified')])
def test_reject_once_per_observation(audit,bad,tmp_path):
    v,calls,reply=audit
    reply.update(bad)
    probe(v)
    reason=v.check(3,CLAIM,PACKET,[])
    assert reason and reason==v.check(3,dict(CLAIM,effect='uncertain'),PACKET,[])
    assert len(calls)==len(s.c.lines(tmp_path/'single-support.jsonl'))==1
    assert v.check(3,dict(CLAIM,left_state='enveloped'),PACKET,[]) is None
    assert not v.packet()['confirmed']


def test_no_probe_or_no_travel(audit):
    v,calls,_=audit
    for i in (0,1,2,3):
        observe(v,i,moving=False)
        assert v.check(i,CLAIM,PACKET,[])
    assert calls==[]


def test_lost_requires_new_probe(audit):
    v,calls,reply=audit
    probe(v)
    assert not v.check(3,CLAIM,PACKET,[])
    observe(v,4)
    assert not v.check(4,dict(CLAIM,left_state='lost'),PACKET,[])
    assert not v.packet()['confirmed']
    observe(v,5)
    assert v.check(5,CLAIM,PACKET,[])
    assert len(calls)==1
    for i in (6,7):
        observe(v,i)
    reply.update(before=5,moved=6)
    assert not v.check(7,CLAIM,PACKET,[])
    assert len(calls)==2 and v.packet()['confirmed']==dict(left=7)


def test_contradiction_rechecks_and_revokes(audit):
    v,calls,reply=audit
    probe(v)
    assert not v.check(3,CLAIM,PACKET,[])
    observe(v,4)
    reply.update(verdict='lost')
    assert v.check(4,CLAIM,dict(PACKET,event='retention evidence changed'),[])
    assert not v.packet()['confirmed'] and len(calls)==2
    assert v.check(4,CLAIM,PACKET,[])
    assert len(calls)==2


def test_budget(audit):
    v,calls,reply=audit
    for i in range(100):
        observe(v,i)
    reply.update(before=20,moved=98)
    assert not v.check(99,CLAIM,PACKET,[])
    assert len(calls[0][1])==16


def test_b_unaffected(monkeypatch,tmp_path):
    monkeypatch.setattr(s.c,'LANE','B')
    v=s.Verifier(tmp_path)
    probe(v)
    assert not v.frames and not v.check(3,CLAIM,PACKET,[])
    assert not list(tmp_path.iterdir())


def test_depth_loss_one_review_only(audit):
    v,calls,reply=audit
    probe(v)
    assert not v.check(3,CLAIM,dict(PACKET,multi_view_evidence=dict(left=True)),[])
    for i in (4,5):
        observe(v,i)
        assert not v.check(i,CLAIM,PACKET,[])
    assert len(calls)==2 and v.packet()['confirmed']==dict(left=4)


def test_both_requires_independent_second_proof(audit):
    v,calls,reply=audit
    probe(v)
    assert not v.check(3,CLAIM,PACKET,[])
    observe(v,4)
    reply.update(side='right',verdict='unverified',reason='flat fold')
    assert 'flat fold' in v.check(4,dict(CLAIM,right_state='held',bilateral_now=True),PACKET,[])
    assert len(calls)==2 and v.packet()['confirmed']==dict(left=3)


def test_persistent_occlusion_only_challenges_once(audit):
    v,calls,_=audit
    probe(v)
    assert not v.check(3,CLAIM,PACKET,[])
    for i in (4,5,6):
        observe(v,i)
        assert not v.check(i,CLAIM,dict(PACKET,event='retention evidence occluded at left wrist'),[])
    assert len(calls)==2
    observe(v,7)
    assert not v.check(7,dict(CLAIM,left_state='unknown'),PACKET,[])
    assert not v.packet()['confirmed']
    assert v.packet()['last']['left']['verdict']=='revoked'


def test_public_geometry_limits_visual_claim(audit):
    v,calls,_=audit
    v.sections={}
    probe(v)
    p=dict(PACKET,actual=dict(wearer=dict(hand_surfaces=dict(left=dict(
        wrist_at=74,center=dict(above=[105,49,[3,4],[3,4]],below=None,bridge=None))))))
    assert 'No measured split' in v.check(3,CLAIM,p,[])
    assert not calls and not v.confirmed


def test_arm_axis_split_after_scoop(audit):
    v,calls,_=audit
    # The approach-angle gap is negative after the underside has curled.
    v.sections={'left':dict(at_tip20=dict(
        lips_minus_tip_W=[[0,-247.8,-208],[0,-87.5,33.2]],signed_gap_30deg=-155.))}
    observe(v,1)
    v.sections={}
    observe(v,2)
    observe(v,3)
    assert not v.check(3,CLAIM,PACKET,[]) and len(calls)==1


def test_split_in_front_of_hand_cannot_support(audit):
    v,calls,_=audit
    v.sections={'left':dict(at_tip20=dict(
        lips_minus_tip_W=[[0,130,39],[0,306,-63]],signed_gap_30deg=124.))}
    probe(v)
    assert 'No measured split' in v.check(3,CLAIM,PACKET,[])
    assert not calls


def test_split_before_grip_change_is_stale(audit):
    v,calls,_=audit
    observe(v,1)
    v.sections={}
    for i in (2,3):
        v.observe(i,dict(rgb=np.zeros((5,256,256,3),dtype=np.uint8),
                         gripper_close_command=[True,False]),np.zeros((2,3)),'enter')
    assert 'No measured split' in v.check(3,CLAIM,PACKET,[])
    assert not calls


@pytest.mark.parametrize('source',['depth','center'])
def test_off_tip_wrap_can_be_verified(audit,source):
    v,calls,_=audit
    v.sections={}
    probe(v)
    p=dict(PACKET,multi_view_evidence=dict(left=source=='depth'))
    if source=='center':
        p['actual']=dict(wearer=dict(hand_surfaces=dict(left=dict(wrist_at=74,
            center=dict(above=[85,38,[3],[3]],below=[103,-34,[3],[]],bridge=False)))))
    assert not v.check(3,CLAIM,p,[]) and len(calls)==1
