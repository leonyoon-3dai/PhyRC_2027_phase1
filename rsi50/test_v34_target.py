"""B seated close: live backed trim is a review prerequisite, not proof of load."""
import os
from pathlib import Path

import numpy as np
import pytest

from . import common as c, rear_geometry as rg, upper_hem as u
from .test_upper_hem import _path
from .test_v31_local import packet, pose


def landing():
    p=packet('B')
    p.update(closed=[[1],[0]])
    p['lessons'][0].update(working_support=True,center_shift=True,seated_close=True)
    return p


def test_narrow_subset_is_explicit_and_observed(monkeypatch):
    y=_path()
    b=y+[0,2,4]
    views={1:(y,b),3:(y+1,b+1)}
    monkeypatch.setattr(u,'_views',lambda *args:views)
    p=landing()
    spot,=u.Observer().observe(p,{},None)['right_candidates']
    for points,key in [(y,'right_W_mm'),(y+1,'peer_W_mm')]:
        assert any((points==spot[key]).all(axis=1))
        assert abs(spot[key][0]-19)<5
    for key in ('seated_close','working_support','center_shift','direct_center'):
        for value in (False,None,1):
            variant=dict(p,lessons=[dict(p['lessons'][0],**{key:value})])
            assert not u.seat_mode(variant) and not u.center_shift(variant)
    for other in (dict(p,lane='A'),dict(p,wrist_mode='independent'),
                  dict(p,wrist_mode='active_test'),dict(p,lessons=[])):
        assert not u.seat_mode(other)
    assert u.center_shift(dict(p,lane='A'))
    for views in ({1:(y,b)}, {1:(y,b),3:(y,b+90)}, {1:(y,b),3:(y[y[:,0]>30],b)}):
        assert not u.Observer().observe(p,{},None)['right_candidates']


def test_seat_geometry_and_closed_tracking_are_distinct():
    p=landing()
    spot=dict(cameras=[1,3],right_W_mm=[19,-80,20],peer_W_mm=[20,-80,19],samples=7)
    pair=dict(cameras=[1,2],right_W_mm=[36,-80,20],left_W_mm=[-80,-80,20])
    h=p['upper_hem']=dict(at=4,right_candidates=[spot],linked_pair=pair)
    a,b=pose(-130,-80,20),pose(19,-80,47)
    def check(q=p,one=a,two=b):
        return rg.center_target(q,one,two)
    goal=check()
    assert goal['near_target'] and goal['straddled'] and goal['seated_ready']
    assert goal['max_offset_mm']==28 and goal['max_depth_mm']==28
    assert goal['shift_target'] and goal['shift_aligned']
    assert goal['target_W_mm']==spot['right_W_mm']
    for jaw in (pose(19,-80,81),pose(19,-80,50),pose(19,-98,47),pose(19,-80,5),
                pose(31,-80,27),pose(12,-80,28),dict(b,arm_clearance_mm=43)):
        goal=check(two=jaw)
        assert not goal['near_target'] and not goal['seated_ready']
    off=pose(19,-80,25)
    off['point_W_mm'][2][0]=20
    assert not check(two=off)['straddled'] and not check(two=off)['seated_ready']
    assert not check(one=pose(-74,-80,20))['seated_ready']
    for q in (dict(p,step=5),dict(p,closed=[]),dict(p,closed=[[0],[0]]),dict(p,closed=None)):
        assert not check(q)['near_target'] and not check(q)['seated_ready']
    # The same visible patch can be tracked through a closed, isolated lift
    # outside the landing radius. A closed command alone cannot prove contact.
    closed=dict(p,closed=[[1],[1]])
    lifted=check(closed,two=pose(19,-80,68))
    assert lifted['near_target'] and not lifted['seated_ready']
    assert not check(closed,two=pose(19,-80,90))['near_target']
    for bad in ([],[dict(spot,cameras=[2,2])],[dict(spot,right_W_mm=[31,-80,20])],
                [dict(spot,peer_W_mm=[31,-80,19])],[dict(spot,peer_W_mm=[21,-80,34])]):
        h['right_candidates']=bad
        goal=check()
        assert not goal['shift_target'] and not goal['near_target'] and not goal['seated_ready']
    h['linked_pair']=None
    assert not check(closed)['near_target']


def test_closed_b056_public_rgbd():
    root=os.environ.get('PHYRC_AB_ARCHIVE')
    if not root:pytest.skip('Optional archive')
    home=Path(root)/'parallel'
    job=home/'runs'/'000056'
    if not (job/'end.json').exists():pytest.skip('Ended trial only')
    import h5py
    from participant.score_first import hands,operator_sensors,wrist_slot
    from participant.score_first.v9_host import _observation
    from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS
    launch=c.read(job/'launch.json')
    saved={s['at']:s for s in c.read(job/'checkpoints.json')}
    def frame(f,t):
        return _observation({k:f[k][t] for k in RGBD_FIELDS})
    with h5py.File(launch['source']['root_trace'],'r') as f:
        original=frame(f,0)
    limbs=hands.estimate_limbs(original)
    pair=hands.estimate_hands(original)
    with h5py.File(home/'B'/'output/rsi50'/launch['run']/'result/rgbd.hdf5','r') as f:
        assert f.attrs.get('complete')
        for t in (212,241,272,328,355,367,377,390):
            obs=frame(f,t)
            assert wrist_slot.obs_hash(obs)==saved[t]['frame']
            p=dict(landing(),step=t,actual=operator_sensors.telemetry(obs,original),
                   closed=obs['gripper_close_command'].astype(int).tolist())
            tools=[rg.measure(obs,limbs,j,pair) for j in range(2)]
            def evaluate(q):
                q['upper_hem']=u.Observer().observe(q,obs,limbs)
                return rg.center_target(q,*tools)
            goal=evaluate(p)
            assert not goal['seated_ready']
            if t>=367:
                old=evaluate(dict(p,lessons=[dict(direct_center=True,working_support=True)]))
                if t>367:
                    assert old['near_target']==goal['near_target']==(t==377)
                    continue
                assert old['near_target'] and old['straddled'] and old['offset_mm']>60
                assert goal['straddled'] and goal['max_depth_mm']>55
                assert goal['max_offset_mm']>60
            assert goal['clear_candidate'] and goal['shift_target'] and not goal['near_target']
            if t in (355,367):
                assert all(16<x<21 for x in (goal['target_W_mm'][0],goal['peer_W_mm'][0]))
                assert -210<goal['target_W_mm'][1]<-200
