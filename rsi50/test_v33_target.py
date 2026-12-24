"""Optional A-only R1 target. Evidence must be current and visible from both sides."""
import os
from pathlib import Path

import numpy as np
import pytest

from . import common as c, rear_geometry as rg, upper_hem as u
from .test_upper_hem import _path
from .test_v31_local import packet, pose


def shifted():
    p=packet('A')
    p['lessons'][0]['center_shift']=True
    return p


def test_selects_real_samples_inside_long_component(monkeypatch):
    y=_path()
    y=y[y[:,0]>=30]
    b=y+[0,2,5]
    views={1:(y,b),3:(y+1,b+1)}
    monkeypatch.setattr(u,'_views',lambda *args:views)
    p=shifted()
    spot,=u.Observer().observe(p,{},None)['right_candidates']
    assert spot['cameras']==[1,3] and spot['samples']>1
    for points,key in [(y,'right_W_mm'),(y+1,'peer_W_mm')]:
        assert any((points==spot[key]).all(axis=1))
        assert abs(spot[key][0]-35)<5
    for other in (packet('A'),dict(p,lane='B'),dict(p,lessons=[dict(direct_center=True,center_shift=1)])):
        old,=u.Observer().observe(other,{},None)['right_candidates']
        assert old['right_W_mm'][0]>47
    for other in ('independent','active_test',None):
        assert not u.center_shift(dict(p,wrist_mode=other))
    for views in ({1:(y,b)},{1:(y,b),2:(y,b+90)},
                  {1:(y,b),2:(y[y[:,0]>47],b)}):
        assert not u.Observer().observe(p,{},None)['right_candidates']


def test_shift_requires_fresh_paired_lateral_alignment_and_all_original_gates():
    p=shifted()
    row=dict(cameras=[1,3],right_W_mm=[35,-80,20],peer_W_mm=[39,-81,20],samples=3)
    pair=dict(cameras=[1,3],right_W_mm=[85,-80,20],left_W_mm=[-90,-80,20])
    h=p['upper_hem']=dict(at=4,right_candidates=[row],linked_pair=pair)
    a,b=pose(-130,-80,20),pose(36,-80,20)
    target=rg.center_target(p,a,b)
    assert all(target[k] for k in ('shift_target','shift_aligned','near_target','clear_candidate','straddled'))
    assert target['target_W_mm']==row['right_W_mm'] and target['target_source']=='right_local'
    for x in (12,26,48,67,85):
        goal=rg.center_target(p,a,pose(x,-80,20))
        assert goal['shift_target'] and not goal['shift_aligned'] and not goal['near_target']
    assert not rg.center_target(p,a,pose(36,-80,102))['near_target']
    assert not rg.center_target(p,dict(a,arm_clearance_mm=40),b)['clear_candidate']
    assert not rg.center_target(p,pose(-55,-80,20),b)['clear_candidate']
    assert not rg.center_target(dict(p,step=5),a,b)['shift_target']
    for bad in ([],[dict(row,cameras=[3,3])],[dict(row,right_W_mm=[48,-80,20])],
                [dict(row,peer_W_mm=[48,-80,20],right_W_mm=[40,-80,20])],
                [dict(row,peer_W_mm=[39,-80,40])],[dict(row,right_W_mm=[12,-80,20])]):
        h['right_candidates']=bad
        goal=rg.center_target(p,a,b)
        assert not goal['shift_target'] and not goal['shift_aligned']
        assert not goal['clear_candidate'] and goal['target_W_mm'] is None
    goal=rg.center_target(dict(p,lane='B'),a,pose(85,-80,20))
    assert 'shift_target' not in goal and goal['target_W_mm']==pair['right_W_mm']


def test_closed_a042_public_rgbd():
    root=os.environ.get('PHYRC_AB_ARCHIVE')
    if not root:pytest.skip('Optional archive')
    home=Path(root)
    job=home/'runs'/'000042'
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
    with h5py.File(home/'A'/'output/rsi50'/launch['run']/'result/rgbd.hdf5','r') as f:
        assert f.attrs.get('complete')
        for t in (97,163,189,204,218,231,247):
            obs=frame(f,t)
            assert wrist_slot.obs_hash(obs)==saved[t]['frame']
            p=dict(shifted(),step=t,actual=operator_sensors.telemetry(obs,original))
            p['upper_hem']=u.Observer().observe(p,obs,limbs)
            goal=rg.center_target(p,*(rg.measure(obs,limbs,j,pair) for j in range(2)))
            assert not goal['near_target'] and not goal['shift_aligned']
            if t==97:
                assert not goal['shift_target'] and goal['target_W_mm'] is None
                continue
            assert goal['clear_candidate'] and goal['shift_target']
            xs=[goal[k][0] for k in ('target_W_mm','peer_W_mm')]
            assert all(32<x<41 for x in xs)
            if t==163:assert np.allclose(xs,[35.2,37.7])
            if t in (204,218,231):assert goal['offset_mm']<=63 and goal['straddled']
