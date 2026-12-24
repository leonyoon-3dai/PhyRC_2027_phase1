"""Public archive replay and synthetic diagnostic checks, no actuator or model calls."""
import json
import os
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
from . import elbow_transfer as e


def event(jaws=((0,0,-8,4,-7),(0,0,-9,5,-8)),lower=0,upper=0):
    def row(j):
        return dict(jaw=j,requested=None,arm_change=[None]*4)
    return dict(at=14,center={k:dict(delta=[v,0] if v is not None else None) for k,v in
                             [('lower',lower),('upper',upper)]},left=row(jaws[0]),right=row(jaws[1]))


def test_no_credit_for_vertical_projection_and_different_mechanisms():
    state={}
    assert e._phase('A',event(),state,True)=='follow_slope'
    assert state=={'eased':True}
    assert e._phase('B',event(),{},True)=='diagonal'
    d=event()
    d['right']['requested']=[0,20,-8,22,0]
    assert e._phase('B',d,{},True)=='correct_motion'
    assert d['motion_shortfall']==['right']
    assert e._phase('B',event(lower=-9),{},True)=='relieve'


def test_lower_alignment_recoil_and_genuine_asymmetry():
    jaws=[[0,15,-13,18,-4],[0,20,-16,24,-4]]
    assert e._phase('B',event(jaws,lower=1,upper=19),{},True)=='relieve'
    assert e._phase('B',event(jaws,lower=None,upper=19),{},True)=='inspect'
    row=event(jaws)
    row['left']['arm_change']=[0,9,10,10]
    row['right']['arm_change']=[0,-9,-10,None]
    assert e._phase('B',row,{},True)=='relieve'
    assert row['advance_candidate']==['left'] and row['possible_peeling']==['right']
    state={}
    assert e._phase('B',event(jaws,lower=17),state,False)=='settle'
    row=event()
    assert e._phase('B',row,state,True)=='diagonal'
    assert row['recheck_at']==14


def test_no_camera_replacement_or_noise_promotion():
    x={(1,25):[100,30]}
    row=e._center_row({(2,25):[110,50]},x,x)
    assert row['delta'] is None and row['since'] is None
    row=e._center_row({(1,25):[105,30],(2,25):[94,30]},
                      {(1,25):[100,30],(2,25):[100,30]},x)
    assert row['conflict'] and e._layer(row) is None
    assert e._center({1:(np.ones((4,3)),None)})=={'upper':{},'lower':{}}


def test_scope_and_missing_observation():
    for mode in ('independent','active_test','adaptive'):
        p=dict(stage='check',step=0,bilateral_check=dict(arm_retest=True))
        assert e.prepare(SimpleNamespace(wrist_mode=mode),p,None) is None
        assert 'elbow_transfer' not in p


def _archive(lane,num):
    root=os.environ.get('PHYRC_AB_ARCHIVE')
    if not root:pytest.skip('Optional public RGB-D archive')
    home=Path(root)/('parallel' if lane=='B' else '')
    job=home/'runs'/f'{num:06d}'
    receipt=job/'verified.json'
    if not receipt.exists() or not json.loads(receipt.read_text()).get('closed_valid'):
        pytest.skip('Completed simulation and validated terminal trace required')
    return home,job


@pytest.mark.parametrize('lane,num,start,end,upper,lower,norm',[
    ('A',37,50,72,37.3,2.0,[17.6,15.0]),('B',50,18,36,44.6,-.6,[20.5,20.6]),
    ('B',51,43,58,21.8,-1.9,[11.2,3.7])])
def test_saved_motion_and_fresh_origin(lane,num,start,end,upper,lower,norm):
    home,job=_archive(lane,num)
    import h5py
    from participant.score_first import hands
    from participant.score_first.v9_host import _observation
    from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS
    def obs(f,t):
        return _observation({k:np.asarray(f[k][t]) for k in RGBD_FIELDS})
    m=json.loads((job/'launch.json').read_text())
    with h5py.File(m['source']['root_trace'],'r') as f:
        a=SimpleNamespace(limbs=hands.estimate_limbs(obs(f,0)),wrist_mode='adaptive')
    with h5py.File(home/lane/'output/rsi50'/m['run']/'result/rgbd.hdf5','r') as f:
        for d in map(json.loads,(job/'decisions.jsonl').read_text().splitlines()):
            if d['at'] not in (start,end):continue
            folder=job/'operator'/d['folder']
            text=(folder/json.loads((folder/'accepted.json').read_text())['attempt']/'prompt.txt').read_text()
            p=json.loads(text.split('ULTRA_OPERATOR_INPUT\n')[-1])
            o=obs(f,d['at'])
            r=e.prepare(a,p,o)
            assert r==p['elbow_transfer'] and r==e.prepare(a,p,o)
            json.dumps(r,allow_nan=False)
    assert r['center']['upper']['delta'][0]==upper
    assert r['center']['lower']['delta'][0]==lower
    assert r['center']['lower']['matched']==[1]
    assert [r[s]['gap_change'][0] for s in e.SIDES]==norm
    assert [r[s]['drop_per_30_body'] for s in e.SIDES]==[16.1,17.1]
    if num==50:
        assert r['left']['requested'][1]==44 and r['left']['jaw'][1]==44.5
        assert r['right']['jaw'][3]==37.7 and r['right']['base'][3]==42
        assert r['center']['lower']['width_range']==[-1.1,-.4]
    if num==37:
        assert r['right']['requested'][1]==42 and r['left']['requested'][1]==60
    if num==51:return
    p.update(step=0,stage='check',job=222,wrap_context=dict(pair=False),history=[],last_translation=None,
             restore_from=dict(parent_id=num,parent_step=end),memory=dict(restore_checked=False))
    r=e.prepare(a,p,o)
    assert r['active'] and r['phase']==('ease_height' if lane=='A' else 'diagonal')
    assert not r['previous_at'] and r['left']['requested'] is None and r['right']['jaw'] is None
    assert r['center']['lower']['delta'] is None
    assert all(r[s]['independent_at'] is None for s in e.SIDES)
    p.update(step=1,history=[dict(effect='slipped')])
    r=e.prepare(a,p,o)
    assert not r['active'] and r['phase']=='protect' and r['previous_at'] is None


def test_staggered_easing_preserves_the_side_already_lowered():
    state={}
    row=event([[0,1,-9,5,-7],[0,0,0,0,0]])
    assert e._phase('A',row,state,True)=='correct_motion'
    assert row['already_eased']==['left']
    row=event([[0,0,0,0,0],[0,1,-7,4,-5]])
    row['left']['jaw_since']=[0,1,-9,5,-7]
    assert e._phase('A',row,state,True)=='follow_slope'
