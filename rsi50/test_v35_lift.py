"""Paired diagnostic on closed post-wrap restores. No inherited verdict."""
from pathlib import Path
from types import SimpleNamespace
import json
import os

import pytest

from . import paired_lift as lift


def packet(lane='A',at=0,z=(-30,-88),blue=(None,None),prior=0):
    upper=dict(at=at,previous_at=prior)
    for j,tool in enumerate(lift.TOOLS):
        upper[tool]=dict(side=lift.SIDES[j],inward_mm=70,normal_mm=35,
            yellow=dict(distance_mm=16,cameras=[j+1]),blue_rise_mm=blue[j])
    actual=dict(wearer=dict(source='reset',jaw_W=[[-141,-165,z[0]],[27,-245,z[1]]],
                tips_right_left_W=[[188,28,13],[-187,33,21]]),
                wrist_view=[dict(cloth_px_within63mm=275),dict(cloth_px_within63mm=314)],
                finger_origin_spacing=[56,40])
    return dict(lane=lane,job=44,step=at,wrist_mode='adaptive',stage='check' if not at else 'wrists',
        restore_from=dict(stage='wrists',parent_id=43,parent_step=195),
        lessons=[dict(paired_lift=True,post_wrap_only=True,retain_wrap=True)],
        restore_test=dict(first_view=not at),closed=[[1],[1]],upper_hem=upper,actual=actual,
        wrap_context=dict(pair=bool(at),exposed=[]),memory=dict(near_cloth=[True,True],restore_checked=bool(at)),
        history=[dict(at=prior,wrap_test='lift')] if at else [],
        executed_motion=dict(simultaneous=True,last_sent=['R0.lift+','R1.lift+'] if at else []),
        left_transfer=dict(mode='center_exchange',advice='R1 alone'),overhead_strategy=dict(priority='old'),
        bilateral_check=dict(exchange=dict(repinch=dict(R1=dict(at=2,before_mm=188))),
            center_exchange=dict(stage='test_capture'),forearm_preview=dict(status='unverified')))


def trial(**patch):
    d=dict(stage='wrists',wrap_test='lift',left_state='enveloped',right_state='enveloped',
           left_wrap='covered',right_wrap='covered',restore_action='untried',
           jaw_goal_W_mm=[0,0,14,0,0,19,7,5],segments=[])
    return dict(d,**patch)


def manual():
    return [dict(steps=7,robots=[[0,0,0,.025,0,0,0,0,0],[0,0,0,.035,0,0,0,0,0]]),
            dict(steps=5,robots=[[0]*9,[0]*9])]


@pytest.mark.parametrize('lane',['A','B'])
def test_one_closed_probe_before_load_or_restoration_credit(lane):
    p=packet(lane)
    assert lift.prepare(p)==p['paired_lift']
    assert 'R1 slightly more' in p['overhead_strategy']['priority']
    assert 'R1 alone' not in p['left_transfer']['advice']
    assert 'tested' not in p['bilateral_check']['exchange']['repinch']['R1']
    assert not p['paired_lift']['load_credit']
    assert p['paired_lift']['phase']=='probe'
    for d in (trial(),trial(segments=manual()),trial(segments=manual(),jaw_goal_W_mm=[])):
        assert lift.permits(d,p) and not lift.check(d,p)
    bad=manual()
    bad[0]['robots'][0][8]=-1
    for d in (trial(segments=bad),trial(segments=manual()[:1],jaw_goal_W_mm=[]),
              trial(arms_bearing=True),trial(left_state='held'),trial(restore_action='worked'),
              trial(right_wrap='outside'),trial(effect='slipped'),trial(bilateral_now=True),
              trial(stage='arms'),trial(lift_probe=True),trial(use_pickup_transport=True),
              trial(wrap_test='feed'),trial(jaw_goal_W_mm=[0,0,0,0,0,19,7,5]),
              trial(jaw_goal_W_mm=[0,0,14,0,0,19,7,0]),trial(jaw_goal_W_mm=[0,5,14,0,0,19,7,5])):
        assert not lift.permits(d,p) and lift.check(d,p)
    for d in (trial(close_run=True),trial(jaw_goal_W_mm=[],segments=manual()[1:])):
        assert not lift.check(d,p) and not lift.permits(d,p)


def test_continue_and_feed_keep_separate_authority():
    arm=SimpleNamespace()
    lift.prepare(packet(),arm)
    p=packet(at=12,z=(-14,-67),blue=(13,17))
    out=lift.prepare(p,arm)
    assert out['phase']=='lift' and out['co_rise_at']==12 and out['jaw_up_mm']==[16,21]
    assert lift.prepare(p,arm)==out
    p=packet(at=70,z=(29,23),blue=(41,81),prior=12)
    out=lift.prepare(p,arm)
    assert out['phase']=='left_feed' and out['co_rise_at']==70
    p=packet(at=124,z=(29,23),prior=70)
    p.update(history=[dict(at=70,wrap_test='settle')],executed_motion=dict(last_sent=[]))
    assert lift.prepare(p,arm)['co_rise_at']==70
    d=trial(wrap_test='feed',jaw_goal_W_mm=[-6,-25,-11,2,-14,0,10,9])
    assert lift.permits(d,p) and not lift.check(d,p)
    for stage in ('grasp','sleeves','head','finish'):
        p['stage']=stage
        assert lift.prepare(p,arm) is None and not lift.check(d,p) and not lift.permits(d,p)


def test_sequential_and_recoiling_motion_do_not_show_retention():
    arm=SimpleNamespace()
    lift.prepare(packet(),arm)
    p=packet(at=16,z=(-14,-64),blue=(16,20))
    p['executed_motion']['simultaneous']=False
    assert not lift.prepare(p,arm)['simultaneous_rise']
    p=packet(at=24,z=(0,-44),blue=(13,18),prior=16)
    assert lift.prepare(p,arm)['co_rise_at']==24
    p=packet(at=35,z=(0,-44),blue=(0,-13),prior=24)
    p.update(history=[dict(at=24,wrap_test='settle')],executed_motion=dict(last_sent=[]))
    out=lift.prepare(p,arm)
    assert out['phase']=='resolve' and out['check_recoil'] and 'co_rise_at' not in out


def test_guard_uncertainty_and_loss():
    for patch in (dict(lane='C'),dict(wrist_mode='independent'),dict(lessons=[]),
                  dict(restore_from=None),dict(closed=[[1],[0]]),dict(front_feed=dict(active=True)),
                  dict(seated_capture=dict(phase='probe')),dict(rear_route=dict(free_tool='R1'))):
        p=dict(packet(),**patch)
        assert lift.prepare(p) is None and not lift.permits(trial(),p)
    for patch in (dict(wrap_context=dict(exposed=['left'])),dict(memory=dict(near_cloth=[True,False])),
                  dict(history=[dict(effect='slipped')]),dict(actual={}),dict(upper_hem=dict(at=33))):
        p=dict(packet(),**patch)
        assert lift.prepare(p)['phase']=='protect'
        assert not lift.permits(trial(),p) and lift.check(trial(),p)
    arm=SimpleNamespace()
    lift.prepare(packet(),arm)
    p=packet(at=12,z=(-14,-69),blue=(0,19))
    assert lift.prepare(p,arm)['phase']=='resolve'
    assert not lift.permits(trial(wrap_test='feed'),p)
    p=packet(at=28,z=(0,-58),blue=(13,None),prior=12)
    out=lift.prepare(p,arm)
    assert out['blue_follows']==[True,None] and 'co_rise_at' not in out


@pytest.mark.parametrize('lane,n,t',[('A',43,195),('B',56,403)])
def test_archived_current_public_contacts(lane,n,t):
    root=os.environ.get('PHYRC_AB_ARCHIVE')
    if not root:pytest.skip('Optional archive')
    job=Path(root)/('parallel' if lane=='B' else '')/'runs'/f'{n:06d}'
    if not (job/'decisions.jsonl').exists():pytest.skip('Optional archive')
    line=next((d for d in map(json.loads,(job/'decisions.jsonl').read_text().splitlines()) if d['at']==t),None)
    if not line:pytest.skip('No accepted decision')
    src=job/'operator'/line['folder']
    prompt=src/json.loads((src/'accepted.json').read_text())['attempt']/'prompt.txt'
    p=json.loads(prompt.read_text().split('ULTRA_OPERATOR_INPUT\n')[-1])
    p['lessons']=packet()['lessons']
    # Use the archived public geometry. No inherited support or invented
    # simulation of subsequent movement.
    out=lift.prepare(p,SimpleNamespace())
    assert out and out['phase']=='probe' and not out['load_credit']
    if lane=='A':assert 'R1 slightly more' in out['next']
    else:assert 'balanced' in out['next']
    assert lift.permits(trial(),p)
    json.dumps(out,allow_nan=False)


def test_closed_restore_does_not_request_an_absent_load_schema():
    p=packet()
    assert lift.prepare(p)['phase']=='probe'
    assert 'load_policy' not in p['bilateral_check']
    p=packet()
    p['bilateral_check']['load_policy']='original'
    assert lift.prepare(p)['next']==p['bilateral_check']['load_policy']


def test_only_projected_guided_z_can_have_subvoxel_base_components():
    p=packet()
    lift.prepare(p)
    seg=manual()
    seg[0]['robots'][0][:2]=[.000389,-.0002245]
    assert lift.permits(trial(segments=seg),p)
    assert not lift.permits(trial(segments=seg,jaw_goal_W_mm=[]),p)
    seg[0]['robots'][0][0]=.1
    assert not lift.permits(trial(segments=seg),p)
