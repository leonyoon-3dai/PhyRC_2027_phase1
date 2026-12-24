"""Synthetic checks and read-only A023/B024 observation replay, no live actions."""
import os,json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
from . import bilateral as gate, single_support as ss, ab_operator as op, common as c

@pytest.fixture
def scene(tmp_path,monkeypatch):
    monkeypatch.setattr(c,'LANE','A')
    v=ss.Verifier(tmp_path,paired=True)
    calls=[]
    def observe(i):
        v.observe(i,dict(rgb=np.full((5,256,256,3),i,dtype=np.uint8),
                         gripper_close_command=[[1],[1]]),
                  np.array([[0,0,-.004],[0,-.006,0]])*int(i>=2),'wrists')
    for i in range(1,4):observe(i)
    def reader(folder,effort,prompt,schema,images,kind):
        meta=json.loads(prompt.split('SINGLE_WRIST_INPUT\n')[1])
        side=meta['side'];calls.append(side)
        assert len(images)>=3 and kind=='consult' and effort=='ultra'
        assert 'enveloped' not in prompt and 'assignment' not in prompt
        tool,other=('R0','R1') if side=='left' else ('R1','R0')
        return dict(side=side,verdict='confirmed',before=1,moved=2,
            view_a='R0_head',view_b='R1_head',evidence_a='wrap',evidence_b='same',
            same_loop=True,under_and_over_in_a=True,actual_motion=True,continuity=True,
            settled_now=True,supporting=tool,opposite=other,reason='retained')
    monkeypatch.setattr(c,'ask',reader)
    side=dict(wrist_mm=60,upper=[dict(central=True,near=True,along_mm=74,normal_mm=26,cameras=[3,4])],
              lower=[dict(central=True,near=True,along_mm=130,normal_mm=-38,cameras=[1])])
    q=dict(stage='wrists',lane='A',step=3,closed=[[1],[1]],event='complete',
           history=[dict(right_state='enveloped',left_state='enveloped',effect='progress')],
           wrist_transition=dict(left=side,right=side),actual=dict(finger_origin_spacing=[70,72]),
           multi_view_evidence=dict(left=False,right=False),memory=dict(restore_checked=True),
           retention=dict(both_opposite_motions=False,advanced_load=False))
    a=SimpleNamespace(approach=SimpleNamespace(verifier=v),folder=tmp_path,history=q['history'])
    d=dict(stage='arms',bilateral_now=True,settled_both=True,left='yes',right='yes',
           left_state='held',right_state='held',arms_bearing=False,selected_slot='none',close_run=False,
           goal_delta='advanced',goal_evidence='two views',effect='progress',save=True)
    return v,a,q,d,calls,observe

def test_preclaim_audit_and_proposal_must_agree(scene):
    v,a,q,d,calls,observe=scene
    assert op.check(d,q,{})
    gate.prepare(a,q,c.fields())
    assert calls==['left','right'] and q['bilateral_check']['independent_pair']
    assert not v.confirmed and not c.lines(a.folder/'single-support.jsonl')
    assert op.check(dict(d,settled_both=False),q,{})
    assert not op.check(d,q,{}) and not gate.check(d,q)
    assert gate.check(dict(d,arms_bearing=True),q)
    assert not v.check(3,d,q,[]) and len(calls)==2 and len(v.confirmed)==2
    assert len(c.lines(a.folder/'single-support.jsonl'))==2
    observe(4)
    q.update(step=4)
    q['memory']['held_at_last_decision']='both'
    sc=gate.prepare(a,q,c.fields())
    assert 'load_test' in sc['required'] and q['bilateral_check']['continued_pair']
    assert not q['bilateral_check']['independent_pair'] and len(calls)==2
    assert not op.check(d,q,{})
    q['event']='retention evidence changed at left wrist'
    gate.prepare(a,q,c.fields())
    assert op.check(d,q,{})

@pytest.mark.parametrize('bad',['stale','first','stationary','far','bridge','one_view','lost','handoff','contradiction'])
def test_never_grant_uncertain_pair(scene,bad):
    v,a,q,d,calls,observe=scene
    if bad=='first':q['step']=0
    if bad=='stale':q['restore_from']={'stage':'wrists'};q['memory']['restore_checked']=False
    if bad=='stationary':
        for _,j,_ in v.frames:j.fill(0)
    if bad=='far':q['wrist_transition']['right']['lower'][0]['near']=False
    if bad=='bridge':q['actual']['wearer']=dict(hand_surfaces=dict(right=dict(center=dict(bridge=[1]))))
    if bad=='one_view':
        for k in ('upper','lower'):q['wrist_transition']['right'][k][0]['cameras']=[3]
    if bad=='lost':q['history'][0]['effect']='slipped'
    if bad=='handoff':v.grip_change=3
    if bad=='contradiction':
        v.preview=lambda i,s,q:(None,dict(verdict='confirmed',supporting='R1',reason='same tool'))
    gate.prepare(a,q,c.fields())
    assert not q['bilateral_check']['independent_pair']
    assert op.check(d,q,{}) and not v.confirmed

def test_same_evidence_no_duplicate_requests(scene):
    v,a,q,d,calls,observe=scene
    gate.prepare(a,q,c.fields())
    observe(4)
    q.update(step=4)
    gate.prepare(a,q,c.fields())
    assert len(calls)==2 and not q['bilateral_check']['independent_pair']
    q['last_translation']=dict(target_W_mm=[[0,-4,0],[0,0,0]],actual_W_mm=[[0,-3,0],[0,0,0]])
    gate.prepare(a,q,c.fields())
    assert len(calls)==4
    observe(5)
    q.update(step=5,last_translation=dict(target_W_mm=[[5,0,0],[0,0,0]],actual_W_mm=[[4,0,0],[0,0,0]]))
    gate.prepare(a,q,c.fields())
    assert len(calls)==4

def test_staged_open_requires_separation(scene):
    v,a,q,d,calls,observe=scene
    v.confirmed=dict(left=1,right=1)
    q['memory']['held_at_last_decision']='both'
    gate.prepare(a,q,c.fields())
    def release(left,right):
        return dict(d,load_test=True,arms_bearing=True,arm_response='both retain slack',center_target='unknown',
                 segments=[dict(steps=3,robots=[[0]*8+[left],[0]*8+[right]])])
    assert gate.check(release(-1,-1),q)
    first=release(-1,0)
    assert not gate.check(first,q)
    assert gate.check(dict(first,save=False),q) and gate.check(dict(first,load_test=False),q)
    gate.record(a,first,q)
    observe(4)
    q.update(step=4,closed=[[0],[1]])
    gate.prepare(a,q,c.fields())
    assert gate.check(release(0,-1),q)
    q['actual']['finger_origin_spacing'][0]=82
    gate.prepare(a,q,c.fields())
    assert not gate.check(release(0,-1),q)
    mixed=release(0,-1);mixed['segments'][0]['robots'][0][0]=.2
    assert gate.check(mixed,q)

@pytest.mark.parametrize('lane,number,at',[('A',23,66),('B',24,64),('B',24,75),('A',23,76)])
def test_real_covered_hands_would_refer_for_review(scene,lane,number,at):
    home=os.getenv('PHYRC_AB_ARCHIVE')
    if not home:pytest.skip('No private motion archive')
    root=Path(home) if lane=='A' else Path(home)/'parallel'
    j=root/'runs'/f'{number:06d}'
    folder=next((j/'operator').glob(f'{at:07d}-*'),None)
    if not folder:pytest.skip('No matched local records')
    q=json.loads(next(folder.glob('*/prompt.txt')).read_text().split(op.MARKER)[1])
    v,a,_,d,calls,observe=scene
    assert not q['retention']['both_opposite_motions']
    # Use actual time-ordered measured motion, without reading any simulator state.
    v.frames.clear()
    for path in sorted((j/'operator').glob('*/*/prompt.txt')):
        tick=json.loads(path.read_text().split(op.MARKER)[1])
        if tick['step']<=at:
            v.frames.append((tick['step'],np.array(tick['actual']['wearer']['jaw_W'])/1000,None))
    # Only replay the candidate router. No simulated detection is credited.
    v.preview=lambda i,s,q:(calls.append(s) or 'unverified in mock',None)
    gate.prepare(a,q,c.fields())
    if lane=='A' and at==76:
        assert not calls and q['bilateral_check']['current']['right']['status']=='need_view'
    else:
        assert set(calls)==set(ss.SIDES),q['bilateral_check']
    assert not q['bilateral_check']['independent_pair'] and not v.confirmed
