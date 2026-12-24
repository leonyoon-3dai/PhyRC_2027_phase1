"""Pure CPU tests. Optional replays use only stored public operator inputs."""
import json
import os
from pathlib import Path
from copy import deepcopy

import pytest

from . import live_strategy, stall_audit


def _history():
    row=dict(at=14,stage='wrists',left_state='enveloped',right_state='approaching',
             goal_delta='retained',effect='uncertain',local_opportunity=True,
             strategy_basis='Preserve the fold while changing the view.',
             check='A separate right upper lip becomes visible.',physical_test='Unload R1.',
             goal_evidence='Both grippers moved but the upper edge remained hidden.')
    return [row,dict(row,at=31,physical_test='Roll R1 outward under slack.',
                     check='Right underside separates from the front sheet.')]


def _live():
    p=dict(step=61,job=4,lane='B',stage='wrists',
           single_support=dict(confirmed={}),
           progress_watch=dict(right=dict(passage='unresolved'),focus='right'),
           executed_motion=dict(actual=dict(jaws_W_mm=[[0,0,0],[12,8,2]])))
    p['strategy_review']=live_strategy.build(p,_history(),{})
    return p


def test_current_effect_is_pending_and_repeat_wording_is_not_a_new_state():
    p,h=_live(),_history()
    src=deepcopy((p,h))
    req=stall_audit.build(p,h,None)
    assert req['prior_test']['expected']==h[0]['check']
    assert req['observed']['result']==h[1]['goal_evidence']
    assert req['pending']['prediction']==h[1]['check']
    assert req['protect']==['left'] and not req['state']['confirmed']
    assert src==(p,h)
    prior={'request':json.loads(json.dumps(req,allow_nan=False)),'answer':{'keep':True}}
    h.append(dict(h[-1],at=61,physical_test='Change the lift instead.',strategy_basis='Different command.'))
    for step in (62,200000000):
        assert stall_audit.build(dict(p,step=step),h,prior) is None
    assert stall_audit.build(dict(p,step=70,branch_review={'restore_mismatch':True}),h,prior)
    assert stall_audit.build(dict(p,step=70,job=5),h,prior)


@pytest.mark.parametrize('case',[
    'first','no_result','no_new_claim','advanced','settling','recovered','crossing',
    'gain','fresh_test','revocation','nonentry','wrap','pair','not_requested','settle_wait'])
def test_protect_recovery_and_fresh_evidence(case):
    p,h=_live(),_history()
    if case=='first':p['step']=0
    if case=='no_result':h=h[:1]
    if case=='no_new_claim':h[-1]['local_opportunity']=False
    if case in ('advanced','settling'):h[-1]['goal_delta']=case
    if case=='settle_wait':h[-1]['effect']='waiting'
    if case=='recovered':p['progress_watch']['right']['local_recovery']=True
    if case=='crossing':p['progress_watch']['right'].update(passage='past tip',furthest={'at':61})
    if case=='gain':p['progress_watch']['right']['lower_travel_mm']=.001
    if case=='fresh_test':p['retention']=dict(measured=dict(left=dict(since=20,opposite_mm=.1)))
    if case=='revocation':
        for d in h:d['left_state']='held'
    if case=='nonentry':p['stage']='carry'
    if case=='wrap':h[-1]['left_state']='held'
    if case=='pair':
        edge=[dict(central=True,near=True,overlap=[[1,3]])]
        p['wrist_transition']=dict(right=dict(upper=edge,lower=edge,delta_mm=dict(upper=2,lower=1)))
    if case=='not_requested':p['strategy_review']={'required':False}
    assert stall_audit.build(p,h,None) is None


def test_intervening_gain_and_real_relapse_allow_fresh_review():
    p,h=_live(),_history()
    prior={'request':stall_audit.build(p,h,None)}
    h += [dict(h[-1],at=61,goal_delta='advanced'),dict(h[-1],at=72,goal_delta='regressed'),
          dict(h[-1],at=80)]
    assert stall_audit.build(dict(p,step=85),h,prior)


@pytest.mark.parametrize('lane,job,ask,quiet',[
    ('A',15,960,[935,947,973]),('B',18,23,[25,30,36,43]),
    ('A',14,41,[54,62,95]),('B',17,44,[230,281]),('B',20,1435,[1517,1518,1521])])
def test_archived_questions(lane,job,ask,quiet):
    base=os.getenv('PHYRC_AB_ARCHIVE')
    if not base:pytest.skip('Use PHYRC_AB_ARCHIVE for archived public prompt replay')
    root=Path(base)/('parallel' if lane=='B' else '')/'runs'/f'{job:06d}'
    prior=None
    history=[]
    actual=[]
    for row in map(json.loads,(root/'decisions.jsonl').read_text().splitlines()):
        if row['at']>max([ask]+quiet):break
        folder=root/'operator'/row['folder']
        relative=json.loads((folder/'accepted.json').read_text())['attempt']
        text=(folder/relative/'prompt.txt').read_text()
        packet=json.loads(text.split('ULTRA_OPERATOR_INPUT\n')[-1])
        packet['strategy_review']=live_strategy.build(packet,history,{})
        q=stall_audit.build(packet,history,prior)
        if q:
            actual.append(row['at'])
            prior=dict(request=q,answer={})
        history.append(row)
    assert ask in actual
    assert set(quiet).issubset({d['at'] for d in history})
    assert not set(quiet).intersection(actual)
