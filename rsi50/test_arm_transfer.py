import copy
import json
import os
from pathlib import Path

import pytest

from .arm_transfer import context


def packet():
    w = dict(source='reset', jaw_W=[[10,0,0],[-6,0,0]],
             wrists_right_left_W=[[8,0,0],[-8,0,0]],
             elbows_right_left_W=[[8,-30,-40],[-8,-30,0]],
             hand_surfaces=dict(right=dict(wrist_at=61,blue_wrist=[0,50,27,[3]])))
    patch = dict(near=True, central=True,depth_mm=16)
    transition = dict(right=dict(upper=[patch,patch],lower=[dict(patch,near=False)]))
    actual = dict(jaws_W_mm=[[1,-3,-4],[0,8,1]],arm_extension=[-5,1])
    return dict(stage='wrists', step=5, closed=[[1],[1]], actual=dict(wearer=w),
                wrist_transition=transition,executed_motion=dict(actual=actual))


def test_signed_manual_reversed_tools_separate_samples():
    p = packet()
    h = [dict(at=4,segments=[dict(steps=1,robots=[[0]*4+[.2]+[0]*4,[0]*9])])]
    before = copy.deepcopy((p,h))
    a = context(p,h,'A')
    assert before == (p,h)
    assert a['right']['jaw'] == 'R0'
    assert a['right']['elbow'] == [None,5,None]
    assert a['left']['elbow'] == [None,-8,None]
    assert a['right']['extension'] == [12.1,-5,17.1]
    assert a['right']['blue'] == [-11,27]
    assert a['right']['yellow'] == [[None,2,2],[None,0,1]]
    assert len(json.dumps(a,allow_nan=False)) < 2100
    assert a['plan'] != context(p,h,'B')['plan']


def test_last_waypoint_never_compares_to_full_interval_or_stale_target():
    p = packet()
    h = [dict(at=1)]
    p['last_translation'] = dict(at=5,from_step=3,event='observed',
                                 target_W_mm=[[7,0,0],[0,0,0]],
                                 actual_W_mm=[[-2,0,0],[0,0,0]])
    r = context(p,h,'B')['right']
    assert r['X'] == [7,-2,9] and 'extension' not in r
    assert context(dict(p,step=6),h,'B')['right']['X'] == [None,1,None]


def test_open_is_only_a_command_and_missing_telemetry():
    p = packet()
    h = [dict(stage='grasp',at=4,segments=[dict(robots=[[0]*8+[-1],[0]*9])])]
    assert 'after open request' in context(p,h,'A')['plan']
    assert 'verify actual separation' in context(dict(p,closed=[[0],[1]]),h,'B')['plan']
    assert not context(dict(p,stage='pickup'),h,'A')
    assert not context(dict(p,actual={}),h,'A')
    p['actual']['wearer'].pop('elbows_right_left_W')
    assert context(p,[], 'A')['right']['elbow'] == [None,None,None]
    p['actual']['wearer']['tip_sections'] = {'left':{'jaw':'R0'}}
    assert 'jaw' not in context(p,[], 'A')['right']


@pytest.mark.parametrize('lane,job,tick,x,elbow,ext',[
    ('A',23,104,[10,-1.3,11.3],13.3,-5),('B',24,98,[14,.4,13.6],10.7,-5.9)])
def test_archived_drift(lane,job,tick,x,elbow,ext):
    root = os.getenv('PHYRC_AB_ARCHIVE')
    if not root:
        pytest.skip('Set PHYRC_AB_ARCHIVE for local public observation replay')
    folder = Path(root)/('parallel' if lane=='B' else '')/'runs'/f'{job:06d}'
    rows = map(json.loads,(folder/'decisions.jsonl').read_text().splitlines())
    decision = next(d for d in rows if d['at']==tick)
    d = folder/'operator'/decision['folder']
    prompt = d/json.loads((d/'accepted.json').read_text())['attempt']/'prompt.txt'
    p = json.loads(prompt.read_text().split('ULTRA_OPERATOR_INPUT\n')[-1])
    a = context(p,p['history'],lane)
    assert a['left']['X'] == x and a['left']['elbow'][1] == elbow
    assert a['left']['extension'][1] == ext
    assert a['right']['yellow'][1][0] is None
    assert len(json.dumps(a,allow_nan=False)) < 2100
