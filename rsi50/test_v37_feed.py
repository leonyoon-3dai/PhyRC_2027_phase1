"""Exercise post-capture priority with public data and no inherited support."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from . import paired_lift as lift
from .test_v35_lift import packet, trial


def ready(p,live=False):
    p['lessons']=[dict(left_regrip=True,post_wrap_only=True,retain_wrap=True,direct_center=True)]
    p['restore_from']=dict(parent_id=42 if p['lane']=='A' else 56,
                            parent_step=163 if p['lane']=='A' else 307,stage='wrists')
    p['job']=45 if p['lane']=='A' else 59
    bc=p['bilateral_check']
    bc['center_exchange']=dict(stage='linked')
    bc['exchange']=dict(repinch=dict(R1=dict(at=2,tested=5)))
    if live:p['seated_capture']=dict(phase='linked',at=p['step'],close_at=2)
    return p


def _tested():
    return SimpleNamespace(seated_capture=dict(done=True,at=2))


@pytest.mark.parametrize('lane',['A','B'])
def test_only_after_current_seated_link(lane):
    p=ready(packet(lane,5))
    assert not lift.prepare(p)
    p['seated_capture']=dict(at=5,close_at=2,phase='probe')
    assert not lift.prepare(p,_tested())
    p['seated_capture']['phase']='linked'
    arm=_tested()
    out=lift.prepare(p,arm)
    assert out['phase']=='probe' and out['capture_tested_at']==5 and not out['load_credit']
    assert lift.permits(trial(),p)
    assert not lift.permits(trial(arms_bearing=True),p)
    q=ready(packet(lane,20,(-15,-65),(13,18),5))
    assert lift.prepare(q,arm)['phase']=='lift'
    q['bilateral_check']['exchange']['repinch']['R1']['tested']=None
    assert not lift.prepare(q,arm)
    assert not lift.prepare(dict(p,closed=[[1],[0]]),arm)
    assert not lift.prepare(dict(p,stage='grasp'),arm)


def test_left_half_is_not_a_robot_swap_or_inherited_permission():
    p=ready(packet(at=5),True)
    p['upper_hem']['R1']['side']='left'
    p['actual']['wearer']['jaw_W'][1][0]=-15
    assert lift.prepare(p,_tested())['phase']=='probe'
    assert lift.permits(trial(),p)
    p['bilateral_check']['exchange']['repinch']['R1'].pop('tested')
    assert not lift.permits(trial(),p)
    p['lessons']=packet()['lessons']
    assert lift.prepare(p)['phase']=='protect'


def feed(lane,t,prior,lower=1,got=25):
    p=ready(packet(lane,t,(31,28),prior=prior))
    p.update(history=[dict(at=prior,wrap_test='feed')],elbow_transfer=dict(at=t,previous_at=prior,
        baseline_phase='inspect',left=dict(requested=[0,25],jaw=[0,got],base=[0,25],
            arm_change=[20,None,0,None]),right=dict(requested=[0,10],jaw=[0,10]),
        center=dict(upper=dict(delta=[18,0]),lower=dict(delta=[lower,0]))))
    return p


@pytest.mark.parametrize('lane,phase',[('A','ease_height'),('B','ease_span')])
def test_delivered_motion_changes_priority_without_latching(lane,phase):
    arm=_tested()
    lift.prepare(ready(packet(lane,5),True),arm)
    lift.prepare(ready(packet(lane,25,(30,26),(56,111),5)),arm)
    p=feed(lane,50,25,lower=10)
    p['elbow_transfer']['left']['arm_change'][2]=10
    assert lift.prepare(p,arm)['feeding']
    q=feed(lane,76,50)
    out=lift.prepare(q,arm)
    assert out['phase']==phase and out['feed_evidence']['lower_lag'] and not out['feeding']
    assert out['next']==q['overhead_strategy']['priority']==q['elbow_transfer']['advice']
    p=feed(lane,100,76,got=-3)
    out=lift.prepare(p,arm)
    assert out['phase']=='correct_motion' and out['feed_evidence']['base_jaw_mismatch']==['left']
    p=feed(lane,120,100)
    p['elbow_transfer']['center']['lower']['conflict']=True
    p['elbow_transfer']['left']['arm_change']=None
    out=lift.prepare(p,arm)
    assert out['phase']=='resolve' and out['feed_evidence']['lower_body_mm'] is None


@pytest.mark.parametrize('lane,job,t',[('A',44,131),('B',58,114),('B',58,128)])
def test_prior_command_failure(lane,job,t):
    root=os.environ.get('PHYRC_AB_ARCHIVE')
    if not root:pytest.skip('Optional archive')
    folder=Path(root)/('parallel' if lane=='B' else '')/'runs'/f'{job:06d}'
    if not (folder/'decisions.jsonl').exists():pytest.skip('Optional archive')
    rows=list(map(json.loads,(folder/'decisions.jsonl').read_text().splitlines()))
    def actual(row):
        f=folder/'operator'/row['folder']
        path=f/json.loads((f/'accepted.json').read_text())['attempt']/'prompt.txt'
        return json.loads(path.read_text().split('ULTRA_OPERATOR_INPUT\n')[-1])
    index=next((i for i,d in enumerate(rows) if d['at']==t),None)
    if not index:pytest.skip('No adjacent accepted decisions')
    before,p=map(actual,rows[index-1:index+1])
    assert p['paired_lift']['phase']=='left_feed'
    # Exercise only the new selector against historical measurements.
    # No archived command or legacy trial is relabelled as a seated test.
    arm=_tested()
    lift.prepare(ready(before),arm)
    out=lift.prepare(ready(p),arm)
    assert out['phase']=='correct_motion' and not out['feeding']
    ev=out['feed_evidence']
    assert 'left' in ev['missed'] and ev['request_body_mm'][0]>ev['jaw_body_mm'][0]
    if t==128:assert ev['jaw_body_mm'][0]==-8.7 and ev['baseline_phase']=='correct_motion'
