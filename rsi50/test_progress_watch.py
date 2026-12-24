"""Synthetic motion and optional read-only replay of public A003 decisions."""
import json
import os
from pathlib import Path

import numpy as np
import pytest

from . import approach_a, hem_watch, progress_watch
from .test_hem_watch import _section


def _local(y=50, gap=25, dual=True):
    sec = _section(6,dual=dual)
    sec['at_tip20']['lips_minus_tip_W'] = [[0,20,15],[0,y,-20]]
    sec['nearest_40_80'] = dict(edge_minus_tip_x_W=0,two_robot_fraction=float(dual),
                                inclined_gap=gap)
    return sec


def _packet(i,section,y=0):
    return dict(step=i,stage='align',actual=dict(wearer=dict(
        source='reset',tips_right_left_W=[[200,0,0],[0,0,0]],
        wrists_right_left_W=[[200,-70,0],[0,-70,0]],
        jaw_W=[[0,y,0],[200,0,0]],tip_sections=dict(left=section))))


def test_near_reference_keeps_clearance_guard(tmp_path):
    a=approach_a.Approach(tmp_path)
    h=a.watch.hands['left']
    h.update(0,_section(),70)
    assert h.update(1,{},70)
    h.update(2,_local(dual=False),70)
    assert h.risk and h.last==0
    h.update(3,_local(),70)
    assert not h.risk and h.last==3 and h.near and h.free_reference['at']==0
    p=_packet(3,_local())
    schema=a.prepare(p,dict(properties={}))
    assert p['recheck_near_clearance']==['left'] and 'crossing_fold' in schema['required']
    d=dict(close_run=False,use_pickup_transport=False,segments=[{}],opening_response='inspect',
           aperture_evidence='occluded',crossing_fold=True,passage_visible=False)
    assert 'unverified' in a.check(3,d,p,[])
    assert h.update(4,{},70) and h.last==3
    assert not h.update(5,{},70)


def test_recover_then_retreat_is_different_from_local_gain():
    w=progress_watch.Watch()
    first=w.observe(_packet(1,_local()))
    assert first['best_at']==1 and not first['branch_review']
    lost=w.observe(_packet(2,_local(62),-10))
    assert lost['left']['jaw_travel_mm']==[10.,0.]
    assert lost['left']['lower_travel_mm']==-12 and lost['detailed_review']
    back=w.observe(_packet(10,_local(53)))
    assert back['left']['local_recovery'] and back['best_at']==1
    repeat=w.observe(_packet(12,_local(65)))
    assert repeat['branch_review'] and repeat['left']['vs_best_mm']==-15
    assert w.observe(_packet(12,_local(65)))==repeat
    renewed=w.observe(_packet(13,_local(40,35)))
    assert not renewed['branch_review'] and renewed['best_at']==13
    assert first['left']['furthest']['at']==1
    quiet=w.observe(_packet(3000,_local(40,35)))
    assert not quiet['branch_review']


def test_occluded_and_passed_are_never_support():
    w=progress_watch.Watch()
    w.observe(_packet(0,_local()))
    hidden=w.observe(_packet(2,_local(dual=False)))
    assert hidden['left']['passage']=='unresolved'
    assert 'lower_travel_mm' not in hidden['left']
    sec=_local(-20)
    sec['at_tip20']['lips_minus_tip_W'][0][1]=-10
    passed=w.observe(_packet(3,sec))
    assert passed['left']['passage'].startswith('past tip') and passed['detailed_review']
    assert 'lower_travel_mm' not in passed['left']
    assert w.observe(dict(_packet(4,sec),single_support=dict(confirmed={'left':3})))['focus'] is None


def test_sparse_patches_show_motion_without_a_passage_claim():
    w=progress_watch.Watch()
    for i in (0,1):
        p=_packet(i,{},y=-i)
        p['actual']['wearer']['hand_surfaces']=dict(left=dict(
            yellow_mid=[0,-15,2,[2,4]],blue_tip=[-1,-18,-20,[4]]))
        result=w.observe(p)
    assert result['left']['passage']=='unresolved'
    assert result['left']['jaw_travel_mm']==[1.,0.]
    assert result['detailed_review'] and not result['branch_review'] and result['best_at'] is None


def test_a003_decision_observations():
    root=os.environ.get('PHYRC_A003_JOB')
    if not root:
        pytest.skip('Set PHYRC_A003_JOB to a local A003 archive')
    job=Path(root)
    h=hem_watch._Opening()
    w=progress_watch.Watch()
    rows={}
    for line in (job/'decisions.jsonl').read_text().splitlines():
        d=json.loads(line)
        i=d['at']
        if i>262:
            break
        folder=job/'operator'/d['folder']
        attempt=json.loads((folder/'accepted.json').read_text())['attempt']
        text=(folder/attempt/'prompt.txt').read_text()
        p=json.loads(text.split('\nULTRA_OPERATOR_INPUT\n',1)[1])
        wearer=p['actual']['wearer']
        length=np.linalg.norm(np.subtract(wearer['wrists_right_left_W'][1],
                                          wearer['tips_right_left_W'][1]))
        h.update(i,wearer['tip_sections']['left'],length)
        p['unresolved_opening']=['left'] if h.risk else []
        rows[i]=w.observe(p)
        if i==217:
            assert h.near and not h.risk and h.last==217
    assert rows[217]['best_at']==217
    assert rows[226]['left']['furthest']['at']==226
    assert rows[237]['branch_review'] and rows[237]['best_at']==217
    assert rows[237]['left']['vs_best_mm']==-12.5
    json.dumps(rows,allow_nan=False)
