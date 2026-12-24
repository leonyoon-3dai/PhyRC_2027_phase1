"""CPU-only decision checks. Optional tests read archived observations."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from . import arm_transfer as at, stall_audit, stall_review as review, transfer_watch as watch
from .test_arm_transfer import packet as scene
from .test_passage_watch import _row, _packet


def _progress():
    return dict(anchor_at=0, left=dict(change='stable',cumulative_change='advance_candidate'),
                right=dict(change='unclear',cumulative_change='stable'))


@pytest.mark.parametrize('lane,tick,action',[('A',240,'lagging side'),('B',430,'left unloading')])
def test_routes_and_distant_candidates(lane,tick,action):
    p=scene()
    p.update(restore_from=dict(parent_lane='A',parent_id=29,parent_step=tick),
             memory=dict(restore_checked=True),forearm_progress=_progress())
    p['wrist_transition']['right']['lower']=[
        dict(central=True,near=False,depth_mm=d,normal_mm=-45,cameras=cams)
        for d,cams in [(218,[1,3]),(231,[1])]]
    out=at.context(p,[],lane)
    assert 'cumulative_change' in out['progress_rule']
    assert action in out['plan'] and 'right' in out['plan']
    if lane=='B':
        assert 'BOTH grips closed' in out['plan'] and 'independent confirmation' in out['plan']
    assert out['right']['yellow'][1]==[None,0,2]
    assert out['right']['far_rim']['lower']==[[218,-45,[1,3]],[231,-45,[1]]]
    assert action not in at.context(dict(p,closed=[[0],[1]]),[],lane)['plan']
    assert 'clear of skin' in at.context(dict(p,closed=[[0],[1]]),[],lane)['plan']
    p['restore_from']['parent_lane']='B'
    assert action not in at.context(p,[],lane)['plan']


def _roll(j,value):
    rows=[[0]*9,[0]*9]
    rows[j][7]=value
    return dict(robots=rows,steps=2)


def test_roll_stop_uses_current_pose_and_first_command_only():
    p=scene()
    p.update(forearm_progress=_progress())
    p['forearm_progress']['right']['outward_limit']=True # Reversed R0 mapping in fixture
    assert at.roll_stops(p)==[0]
    p['actual']['wrist_yaw_pitch_roll_deg']=np.array([[0,0,-64.9],[0,0,-65]])
    assert at.roll_stops(p)==[1]
    a=dict(segments=[_roll(1,-.01)])
    assert 'R1' in review.check(p,a)
    assert not review.check(p,dict(a,close_run=True))
    assert not review.check(p,dict(segments=[_roll(1,.1),_roll(1,-.01)]))
    assert not review.check(p,dict(segments=[_roll(0,-.01)]))
    p['actual']['wrist_yaw_pitch_roll_deg'][0,2]=-65
    assert 'R0' in review.check(p,dict(r0_feed_W_mm_roll_deg=[0,0,0,-2]))


def test_contact_direction_change_compares_measured_intervals():
    h=[_row(20,'arms',jaw_goal_W_mm=[5,0,0,0,0,0,2,1]),
       _row(26,jaw_goal_W_mm=[0,0,0,0,6,0,3,1]),_row(31)]
    m=[dict(from_step=20,at=26,measured=[[4,0,0],[0,0,0]]),
       dict(from_step=26,at=31,measured=[[0,0,0],[0,5,0]])]
    p=dict(_packet(h),prior_observations=m,forearm_progress=_progress())
    tr=watch.context(p,h)
    p['strategy_review']['transfer']=tr
    r=stall_audit.build(p,h,None)
    assert [t['dominant_W'] for t in r['contact_review']['tests']]==['R0.X+','R1.Y+']
    assert watch.inspect(_row(33),dict(transfer=tr))
    assert not watch.inspect(_row(33,physical_test='release span',check='left ledge follows',
        changed_premise='left crest is now folded over the loose return'),dict(transfer=tr))
    assert not watch.inspect(dict(close_run=True),dict(transfer=tr))
    assert not watch.compare_contact(p,[h[0],dict(h[1],jaw_goal_W_mm=[]),h[2]])
    assert not watch.compare_contact(dict(p,transfer_attempt=None),h)
    for key in [dict(blocked=True),dict(measured=[[0,0,0],[0,-6,0]]),dict(at=32)]:
        assert not watch.compare_contact(dict(p,prior_observations=[m[0],dict(m[1],**key)]),h)
    p['forearm_progress']['left']['change']='advance_candidate'
    assert not watch.compare_contact(p,h)
    p['bilateral_check']=dict(forearm_preview=dict(status='confirmed'))
    assert not stall_audit.build(p,h,None)


def test_incomplete_independent_review_never_becomes_advice(tmp_path,monkeypatch):
    c=review.c
    actor=SimpleNamespace(folder=tmp_path,history=[],wrist_mode='adaptive')
    p=dict(step=21,strategy_review={},can_branch=True,forearm_progress=_progress())
    schema=c.fields(example=c.TEXT)
    req=dict(prior_test=dict(at=8),observed=dict(at=13),at=21)
    monkeypatch.setattr(stall_audit,'build',lambda *_:req)
    for i in (0,8,13,21):(tmp_path/f'now-{i}.png').write_bytes(b'fixture')
    def mock(root,effort,prompt,schema,shots,kind):
        assert 'forearm_progress' in prompt and shots[0].stem=='now-0'
        root.mkdir(parents=True)
        c.write(root/'accepted.json',dict(sha='bad'))
        return dict(recommend='preserve',observation='right seam shifted',distinguish='broken',protect=' BROKEN. ')
    monkeypatch.setattr(c,'ask',mock)
    assert review.consider(actor,p,schema,[])==schema
    assert 'independent_stall_review' not in p and not hasattr(actor,'last_stall_review')
    assert c.lines(tmp_path/'stall-incomplete.jsonl')[0]['fields']==['distinguish','protect']
    assert not (tmp_path/'stall-audit.jsonl').exists()
    p['independent_stall_review']=dict(advice=dict(recommend='preserve'))
    assert review.check(p,dict(audit_response='broken'))


def test_archive_a029_deep_rim_and_roll():
    root=os.getenv('PHYRC_AB_ARCHIVE')
    if not root:pytest.skip('Optional A029 public observation replay')
    job=Path(root)/'runs/000029'
    if not job.exists():pytest.skip('A029 missing')
    ds=list(map(json.loads,(job/'decisions.jsonl').open()))
    folder=job/'operator'/next(r['folder'] for r in ds if r['at']==430)
    path=folder/json.loads((folder/'accepted.json').read_text())['attempt']/'prompt.txt'
    p=json.loads(path.read_text().split('ULTRA_OPERATOR_INPUT\n')[-1])
    out=at.context(p,[r for r in ds if r['at']<430],'A')
    assert out['right']['far_rim']['upper'][0][0]==143
    assert out['right']['far_rim']['lower'][0][0]==218
    assert out['no_negative_roll']==['R1']
    assert review.check(p,dict(segments=[_roll(1,-.1)]))


def test_archive_b035_ineffective_rotation():
    root=os.getenv('PHYRC_AB_ARCHIVE')
    if not root:pytest.skip('Optional B035 public observation replay')
    job=Path(root)/'parallel/runs/000035'
    if not job.exists():pytest.skip('B035 missing')
    ds=list(map(json.loads,(job/'decisions.jsonl').open()))
    decision=next(r for r in ds if r['at']==713)
    folder=job/'operator'/decision['folder']
    path=folder/json.loads((folder/'accepted.json').read_text())['attempt']/'prompt.txt'
    p=json.loads(path.read_text().split('ULTRA_OPERATOR_INPUT\n')[-1])
    assert 'R1 already at negative roll stop' in review.check(p,decision)
