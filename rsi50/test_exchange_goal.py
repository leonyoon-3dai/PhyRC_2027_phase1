"""Offline selection, unchanged load authority and two archived branch observations."""
from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from . import upper_strategy as u


def sample(tool):
    lane='A' if tool=='R1' else 'B'
    lesson=dict(operator_update='exchange',rear_entry=True,exchange_goal=tool)
    return dict(step=20,stage='wrists',lane=lane,job=36 if lane=='A' else 48,
                restore_from=dict(parent_id=35,parent_step=375) if lane=='A' else dict(parent_id=46,parent_step=29),
                memory=dict(restore_checked=True),closed=[[1],[1]],lessons=[lesson],
                upper_hem=dict(at=20,R0=dict(normal_mm=-45,inward_mm=90),R1=dict(normal_mm=60,inward_mm=-30)),
                bilateral_check=dict(independent_pair=True))


def choose(p,expected):
    e=u.prepare(p,'adaptive')
    assert e['focus']==expected
    return p['upper_test']['next_check']


def opening(tool):
    return dict(segments=[dict(steps=2,robots=[[0]*8+[-1 if t==tool else 0] for t in u.TOOLS])])


def inside(p,tool):
    jaw=dict(normal_mm=40,inward_mm=35)
    p['upper_hem'][tool]=dict(jaw,yellow=dict(jaw,cameras=[1,3]))
    view=p['bilateral_check'].setdefault('forearm_preview',dict(at=20,status='confirmed'))
    view[tool+'_upper_linked']=True
    return view


@pytest.mark.parametrize('tool',['R0','R1'])
def test_closed_restore_diagnostics_and_reciprocal_motion(tool):
    p=sample(tool)
    other=u._other(tool)
    b=p['bilateral_check']
    b['independent_pair']=False
    p['memory'].clear()
    hint=choose(p,'restore')
    assert tool+' first' in hint and other+' fixed' in hint and 'No opening' in hint
    p['memory']['restore_checked']=True
    assert tool+' alone' in choose(p,'present')
    # R0 alone tests the opposite right loop, R1 the left.
    side='right' if tool=='R0' else 'left'
    b['current']={side:dict(status='verified_now')}
    assert other+' alone' in choose(p,'present')
    b.update(independent_pair=True,current={})
    hint=choose(p,'unload')
    assert tool+' first' in hint and other+' fixed' in hint
    if tool=='R0':
        assert 'own left forearm' in hint and 'unchanged height' in hint and 'clearance shrinks' in hint
    b['forearm_preview']=dict(at=20,status='confirmed',lower_free=tool,event='unload',tool=tool,
                               exchange_site='lower',**{tool+'_upper_linked':False})
    assert 'isolated opening' in choose(p,'exchange')
    assert u.exchange_order(opening(other),p)
    assert not u.exchange_order(opening(tool),p)
    b['forearm_preview']['exchange_site']='outer_upper'
    choose(p,'unload')
    b['forearm_preview'][tool+'_upper_linked']=True
    choose(p,'exchange')
    b['forearm_preview']['at']=19
    choose(p,'unload')


@pytest.mark.parametrize('tool',['R0','R1'])
def test_preserve_covered_goal_without_repinch_deadlock(tool):
    p=sample(tool)
    other=u._other(tool)
    p['lessons'].insert(0,dict(retain='previous review'))
    p['lessons'][1]['exchange_lineage']=dict(origin='prior')
    b=p['bilateral_check']
    choose(p,'unload')
    assert u.exchange_order(opening(other),p)
    view=inside(p,tool)
    view.update(lower_free=other,event='unload',tool=other,exchange_site='lower',**{other+'_upper_linked':False})
    assert other in choose(p,'exchange')
    assert not u.exchange_order(opening(other),p)
    for key,val in [('at',19),('status','unverified'),(tool+'_upper_linked',False)]:
        prev=view[key]
        view[key]=val
        assert u.exchange_order(opening(other),p)
        view[key]=prev
    p['upper_hem']['at']=19
    assert u.exchange_order(opening(other),p)
    p['upper_hem']['at']=20
    b['independent_pair']=False
    assert u.exchange_order(opening(other),p)
    b['independent_pair']=True
    p['upper_hem'][tool]['yellow']['inward_mm']=-10
    assert u.exchange_order(opening(other),p)
    inside(p,tool)
    inside(p,other)
    view.update(lower_free='unknown',exchange_site='unknown')
    assert 'Skip exchange' in choose(p,'check_lift')
    p['upper_hem'].update(rise_both=True,blue_rise_both=True)
    assert 'stripes' in choose(p,'check_feed')
    b['upper_complete']=True
    assert u.prepare(p,'adaptive') is None


def test_repinch_diagnostic_is_not_a_release():
    p=sample('R1')
    p['lessons'][0]['recheck_repinch']='R0'
    b=p['bilateral_check']
    b['recheck_repinch']='R0'
    b['independent_pair']=False
    assert 'R1 alone' in choose(p,'present')
    b['independent_pair']=True
    assert 'save both returns' in choose(p,'present')
    row=dict(at=12,restored=True,before_mm=None)
    b['exchange']=dict(repinch={'R0':row})
    assert 'R0 alone' in choose(p,'test_capture')
    view=inside(p,'R0')
    view.update(lower_free='R1',tool='R1',event='unload',exchange_site='lower',R1_upper_linked=False)
    row.update(tested=None,diagnostic=True)
    snapshot=deepcopy(b)
    hint=choose(p,'unload')
    assert 'R0 fixed' in hint and 'R1 alone' in hint and 'no held' in hint
    assert b==snapshot and u.exchange_order(opening('R0'),p)
    row['tested']=20
    assert 'R1' in choose(p,'exchange')
    p['closed'][1][0]=0
    assert 'R1' in choose(p,'reacquire')
    p['memory'].clear()
    assert 'open restoration' in choose(p,'restore')


def test_untested_goal_never_yields_the_anchor_and_frozen_cases_unchanged():
    p=sample('R0')
    inside(p,'R0')
    p['bilateral_check']['exchange']=dict(repinch={'R0':dict(at=14,diagnostic=True,tested=None)})
    for mode in ('active_test','independent'):
        assert u.prepare(p,mode) is None
        assert not u.exchange_order(opening('R1'),p)
    choose(p,'unload')
    assert u.exchange_order(opening('R1'),p)
    assert not u.exchange_order(dict(segments=[dict(robots=[[0]*9,[0]*9])]),p)
    for update in (dict(exchange_goal='R2'),dict(rear_entry=False),dict(operator_update='  ')):
        bad=sample('R0')
        bad['lessons'][0].update(update)
        assert u._goal(bad) is None


@pytest.mark.parametrize('job,step,tool',[('runs/000035',375,'R1'),('parallel/runs/000046',29,'R0')])
def test_prior_observation_only(job,step,tool):
    root=os.getenv('PHYRC_AB_ARCHIVE')
    if not root:pytest.skip('Set PHYRC_AB_ARCHIVE to use the recorded observations')
    folder=Path(root)/job/'operator'
    path=next(folder.glob(f'{step:07d}-*/*/prompt.txt'),None)
    if not path:pytest.skip('Recorded observation not available')
    p=json.loads(path.read_text().split('\nULTRA_OPERATOR_INPUT\n')[-1])
    p['lessons']=sample(tool)['lessons']
    b=p['bilateral_check']
    if tool=='R1':
        # This is the old unresolved case. Keep it blocked without new evidence.
        assert 'R0 alone' in choose(p,'test_capture')
        row=b['exchange']['repinch']['R0']
        assert not row.get('tested')
        row['diagnostic']=True  # synthetic positive contact only, never an archive claim
        assert 'R1 alone' in choose(p,'unload')
    else:
        assert b['independent_pair']
        assert 'own left forearm' in choose(p,'unload')
