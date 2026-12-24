"""CPU-only recurrence and routing checks, no model calls."""
from copy import deepcopy
from pathlib import Path
import os
import json
import pytest

from . import arm_transfer, live_strategy, stall_audit, stall_review, transfer_watch
from .test_arm_transfer import packet as scene


def _row(at,stage='wrists',**kw):
    return dict(dict(at=at,stage=stage,left_state='enveloped',right_state='enveloped',
                physical_test='test left feed',check='left blue moves past its stripe',
                goal_evidence='both panels remained in place',effect='uncertain',
                goal_delta='retained',local_opportunity=True),**kw)


def _packet(history,result='unresolved'):
    p=scene()
    p.update(step=history[-1]['at']+2,lane='A',job=29,stage=history[-1]['stage'],
             single_support={'confirmed':{}},memory={'restore_checked':True},
             transfer_attempt=dict(issued=20,observed=26,phase='arms',result=result,
                                   actual_W_mm=[[0,-8,0],[0,-6,0]]))
    p['strategy_review']=live_strategy.build(p,history,{})
    return p


@pytest.mark.parametrize('lane,tick,action',[
    ('A',408,'BOTH bases'),('B',234,'ONE forearm')])
def test_human_transfer_assignment_scoped(lane,tick,action):
    p=scene()
    p['restore_from']=dict(parent_id=28,parent_step=tick)
    p['memory']={'restore_checked':True}
    msg=arm_transfer.context(p,[],lane)['plan']
    assert action in msg and 'fresh bilateral proof' in msg
    if lane=='B':assert 'in front' in msg and 'outside' in msg
    else:assert 'lagging blue' in msg and 'corner pinches' in msg
    assert action not in arm_transfer.context(p,[], 'A' if lane=='B' else 'B')['plan']
    p['closed']=[[0],[1]]
    assert action not in arm_transfer.context(p,[],lane)['plan']
    p['closed']=[[1],[1]]
    p['restore_from']['parent_id']=27
    assert action not in arm_transfer.context(p,[],lane)['plan']


def test_pending_is_not_result_and_wrist_fallback_carries_goal():
    a=_row(20,'arms',effect='recovered',bilateral_now=True,settled_both=True)
    b=_row(26)
    pending=_packet([a],'pending')
    assert pending['strategy_review']['transfer']['unfinished']['result']=='pending'
    assert not stall_audit.build(pending,[a],None)
    h=[a,b]
    p=_packet(h)
    result=stall_audit.build(p,h,None)
    assert result['state']['phase']=='arms' and result['prior_test']['at']==20
    assert not result['state']['loaded'] and not result['state']['confirmed']
    assert not stall_audit.build(p,h,dict(request=result,answer=dict(recommend='different_test')))
    assert transfer_watch.inspect(dict(b,physical_test='check picture'),p['strategy_review'])
    assert not transfer_watch.inspect(dict(b,goal_delta='settling'),p['strategy_review'])
    assert not transfer_watch.inspect(dict(b,changed_premise='new access to linked blue'),p['strategy_review'])
    assert not transfer_watch.inspect(dict(b,close_run=True),p['strategy_review'])
    for state in ['verified_load','lost']:
        assert not transfer_watch.post(_packet(h,state))
    for change in [dict(effect='waiting'),dict(effect='recovered'),dict(goal_delta='advanced')]:
        h=[a,dict(b,**change)]
        assert not stall_audit.build(_packet(h),h,None)


def test_applied_distinct_test_rearms_only_on_matching_completed_response():
    h=[_row(20,'arms'),_row(26)]
    request=stall_audit.build(_packet(h),h,None)
    prior=dict(request=request,answer=dict(recommend='different_test',distinguish='unload right'))
    issued=_row(28,physical_test='ease the right side',changed_premise='slack the blue',
                audit_response='Unload the tight shoulder')
    follow=_row(34,goal_evidence='underside stayed pinned')
    h.extend([issued,follow])
    p=_packet(h)
    measured=dict(at=34,from_step=28,measured=[[0,0,0],[4,0,0]],blocked=False)
    p['prior_observations']=[measured]
    before=deepcopy((p,h,prior))
    q=stall_audit.build(p,h,prior)
    assert q['reconsider']['at']==28 and q['observed']['at']==34
    assert (p,h,prior)==before
    for event in [dict(measured,blocked=True),dict(measured,from_step=26),
                  dict(measured,measured=[[0]*3,[0]*3])]:
        assert not stall_audit.build(dict(p,prior_observations=[event]),h,prior)
    passive=dict(issued,segments=[dict(steps=6,robots=[[0]*9,[0]*9])])
    assert not stall_audit.build(p,[*h[:-2],passive,follow],prior)
    p['prior_observations']=dict(columns=list(measured),rows=[list(measured.values())])
    assert stall_audit.build(p,h,prior)['reconsider']['at']==28
    assert not stall_audit.build(p,h,dict(request=q,answer=prior['answer']))
    p['independent_stall_review']=dict(advice=prior['answer'])
    assert stall_review.check(p,dict(effect='progress',goal_delta='retained'))
    assert not stall_review.check(p,dict(effect='progress',goal_delta='advanced'))


def test_replay_a028_failed_elbow_followup():
    home=os.getenv('PHYRC_AB_ARCHIVE')
    if not home:pytest.skip('Optional read-only A028 public observation replay')
    job=Path(home)/'runs/000028'
    if not job.exists():pytest.skip('No A028 archive')
    decisions=list(map(json.loads,(job/'decisions.jsonl').open()))
    prior=None
    for issued,observed,now in [(147,153,158),(234,235,247)]:
        h=[d for d in decisions if d['at']<now]
        folder=job/'operator'/next(d['folder'] for d in decisions if d['at']==now)
        raw=folder/json.loads((folder/'accepted.json').read_text())['attempt']/'prompt.txt'
        p=json.loads(raw.read_text().split('ULTRA_OPERATOR_INPUT\n')[-1])
        assert h[-2]['at']==issued and h[-2]['stage']=='arms'
        assert h[-1]['at']==observed and h[-1]['stage']=='wrists'
        p['transfer_attempt']=dict(issued=issued,observed=observed,phase='arms',result='unresolved')
        p['strategy_review']=live_strategy.build(p,h,{})
        q=stall_audit.build(p,h,prior)
        prior=dict(request=q,answer=dict(recommend="different_test"))
        assert q['state']['phase']=='arms' and q['prior_test']['at']==issued
        assert q['observed']['at']==observed
