"""B-local R0 exchange hints. No model, simulation, or support authorizations."""
import json
import os
from pathlib import Path

import pytest

from . import upper_strategy as u


def packet(job=46,parent=45,at=81,support='check'):
    return dict(lane='B',job=job,step=10,stage='wrists',closed=[[1],[1]],
        lessons=[dict(operator_update='preserve right',left_first=[job,parent,at],rear_entry=True)],
        restore_from=dict(parent_id=parent,parent_step=at,support=support),
        upper_hem=dict(at=10,R0=dict(normal_mm=-47,inward_mm=87),
                       R1=dict(normal_mm=-5,inward_mm=-54)),
        memory=dict(restore_checked=True),bilateral_check=dict(current={}))


def assist(p,focus):
    event=u.prepare(p,'adaptive')
    assert event['focus']==focus
    return p['upper_test']['next_check']


@pytest.mark.parametrize('job,parent,at',[(46,45,74),(46,45,94),(51,47,120)])
def test_direct_local_assignment_only(job,parent,at):
    p=packet(job,parent,at)
    assert u._left_first(p)
    for update in (dict(job=job+1),dict(lane='A'),dict(restore_from=None),
            dict(restore_from=dict(parent_id=parent-1,parent_step=at)),
            dict(restore_from=dict(parent_id=parent,parent_step=at+1)),
            dict(restore_from=dict(parent_id=parent,parent_step=at,parent_lane='A')),
            dict(lessons=[{},*p['lessons']]),
            dict(lessons=[dict(left_first=[job,parent,at])]),
            dict(lessons=[dict(operator_update=True,left_first=[job,parent,float(at)])])):
        assert not u._left_first(dict(p,**update))
    for mode in ('independent','active_test'):
        assert u.prepare(p,mode) is None
    assert 'upper_test' not in p


@pytest.mark.parametrize('support',['check','right','both','arms'])
def test_no_hold_inherited_and_left_occlusion_switches_probe_only(support):
    p=packet(support=support)
    p['memory'].clear()
    restore=assist(p,'restore')
    assert 'R0 first' in restore and 'R1 fixed' in restore
    p['memory']['restore_checked']=True
    assert 'R1 fixed' in assist(p,'present')
    p['memory']['held_at_last_decision']='right'
    check=assist(p,'present')
    assert 'R0 fixed' in check and 'R1 alone' in check
    p['bilateral_check'].update(arm_retest=True,current={'left':dict(status='unverified')})
    assert 'R0 fixed' in assist(p,'present')
    p['bilateral_check'].update(independent_pair=True,current={})
    check=assist(p,'unload')
    assert 'R0 alone' in check and 'R1 fixed' in check and 'both grips closed' in check
    assert 'forearm_preview' not in p['bilateral_check']


def test_exchange_target_must_be_current_and_match():
    p=packet()
    p['lessons'].append(dict(operator_update='old',right_first=[46,45,81]))
    b=p['bilateral_check']
    v=dict(at=10,status='confirmed',tool='R0',event='unload',lower_free='R0',
           exchange_site='lower',R0_upper_linked=False)
    b.update(arm_retest=True,continued_pair=True)
    for patch in (dict(at=9),dict(lower_free='R1'),dict(tool='R1'),dict(event='release'),
                  dict(exchange_site='unknown'),dict(status='unverified'),dict(status='unchanged')):
        b['forearm_preview']=dict(v,**patch)
        assert 'R0 first' in assist(p,'unload')
    b['forearm_preview']=v
    result=assist(p,'exchange')
    assert 'R0 first' in result and 'R1 fixed' in result and 'rear_route' in result
    p['closed'][0][0]=0
    assert 'R0' in assist(p,'reacquire')
    p['closed'][0][0]=1
    b['exchange']=dict(repinch={'R0':dict(at=9)})
    assert 'R0' in assist(p,'test_capture')
    b['exchange']['repinch']['R0']['tested']=10
    v.update(lower_free='unknown',R0_upper_linked=True)
    assert 'R1 first' in assist(p,'unload')


def test_reset_of_observation_after_motion():
    p=packet()
    p['memory']['tip_bands']=dict(left='hidden')
    p['retention']=dict(measured=dict(left=dict(since=10,opposite_mm=0)))
    p['executed_motion']=dict(actual=dict(jaws_W_mm=[[0,.2,0],[-.3,3.2,2.5]]))
    assert 'restarted' in assist(p,'present')
    p['executed_motion']['actual']['jaws_W_mm'][1]=[0,0,0]
    assert 'restarted' not in assist(p,'present')


def test_archived_b045_would_change_guidance_only():
    home=os.getenv('PHYRC_AB_ARCHIVE')
    if not home:pytest.skip('No local public observation replay')
    folder=Path(home)/'parallel/runs/000045/operator'
    path=next(folder.glob('0000094-*/*/prompt.txt'),None)
    if path is None:pytest.skip('No B045 observation')
    x=json.loads(path.read_text().split('\nULTRA_OPERATOR_INPUT\n')[-1])
    original=json.dumps(x['retention'],sort_keys=True)
    p=packet(at=94)
    for key in ('lessons','job','restore_from'):
        x[key]=p[key]
    hint=assist(x,'present')
    assert 'restarted' in hint and 'R0 fixed' in hint
    assert json.dumps(x['retention'],sort_keys=True)==original
    assert not x['bilateral_check']['independent_pair']
