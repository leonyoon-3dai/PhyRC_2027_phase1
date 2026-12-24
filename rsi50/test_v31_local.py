"""Direct R1 regrasp. Geometry is not load, permission or cloth identity."""
import os
from pathlib import Path

import numpy as np
import pytest

from . import common as c, upper_hem as u, rear_geometry as rg
from .test_upper_hem import scene, _path


def pose(x,y,z):
    return dict(valid=True,frame='reset',point_W_mm=[
        [x,y,z],[x-20,y,z],[x+20,y,z],[x,y,z+50],[x,y,z+80]],arm_clearance_mm=70)


def packet(lane='B'):
    return dict(scene(4),lane=lane,wrist_mode='adaptive',lessons=[dict(direct_center=True)])


def test_local_only_uses_pictured_right_yellow_and_blue_in_both_views(monkeypatch):
    y=_path()
    y=y[(y[:,0]>24)&(y[:,0]<50)]
    b=y+[0,2,5]
    monkeypatch.setattr(u,'_views',lambda *a:{1:(y,b),2:(y+1,b+1)})
    for lane in 'AB':
        p=packet(lane)
        row=u.Observer().observe(p,{},None)
        assert row['linked_pair'] is None and row['upper_span'] is None
        spot,=row['right_candidates']
        assert spot['cameras']==[1,2] and spot['samples']>0
        assert any((np.array(spot['right_W_mm'])==y).all(axis=1))
        assert any((np.array(spot['peer_W_mm'])==y+1).all(axis=1))
    for other in [dict(wrist_mode='active_test'),dict(wrist_mode='independent'),dict(wrist_mode=None),
                  dict(lane='C'),dict(lessons=[dict(direct_center=1)]),dict(lessons=[])]:
        assert 'right_candidates' not in u.Observer().observe(dict(p,**other),{},None)
    for views in [{1:(y,b)},{1:(y,b),2:(y,b+90)},{1:(y,b),2:(y+14,b+14)},
                  {1:(-y,-b),2:(-y,-b)}]:
        monkeypatch.setattr(u,'_views',lambda *a:views)
        assert not u.Observer().observe(p,{},None)['right_candidates']


def test_independent_target_and_retained_gates():
    p=packet()
    point=dict(cameras=[1,2],right_W_mm=[30,-80,20],peer_W_mm=[29,-79,18],samples=5)
    r=dict(inward_mm=45,normal_mm=25)
    h=p['upper_hem']=dict(at=4,right_candidates=[point],R0=dict(r,yellow=r),R1=dict(r,yellow=r))
    a,b=pose(-110,-90,20),pose(120,-110,22)
    g=rg.center_target(p,a,b)
    assert g['clear_candidate'] and g['old_inner'] and not g['near_target']
    assert g['target_source']=='right_local' and g['cameras']==[1,2]
    close=pose(30,-80,20)
    g=rg.center_target(p,a,close)
    assert g['near_target'] and g['straddled'] and not g['old_inner']
    assert not rg.center_target(p,pose(-60,-90,20),close)['clear_candidate']
    assert not rg.center_target(p,dict(a,arm_clearance_mm=40),close)['clear_candidate']
    assert not rg.center_target(dict(p,wrist_mode='active_test'),a,b)['clear_candidate']
    assert not rg.center_target(dict(p,step=5),a,b)['clear_candidate']
    for patch in [dict(cameras=[2,2]),dict(peer_W_mm=[2,-80,25]),dict(right_W_mm=[95,-80,20]),
                  dict(samples=0),dict(peer_W_mm=None),dict(right_W_mm=[np.nan,-80,20])]:
        h['right_candidates']=[dict(point,**patch)]
        assert not rg.center_target(p,a,b)['target_W_mm']
    h['right_candidates']=[dict(point,right_W_mm=[30,-80,20],peer_W_mm=[35,-80,20])]
    assert not rg.center_target(p,a,pose(12,-80,20))['straddled']


@pytest.mark.parametrize('lane,n,valid,absent',[
    ('A',41,(),(12,27,43,58,75)),
    ('B',53,(15,61,76,89),(48,106))])
def test_closed_public_rgbd(lane,n,valid,absent):
    import h5py
    from participant.score_first import hands,operator_sensors,wrist_slot
    from participant.score_first.v9_host import _observation
    from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS
    root=os.environ.get('PHYRC_AB_ARCHIVE')
    if not root:pytest.skip('Optional private archive')
    home=Path(root)/('parallel' if lane=='B' else '')
    job=home/'runs'/f'{n:06d}'
    if not (job/'end.json').exists():pytest.skip('Ended trial only')
    launch=c.read(job/'launch.json')
    saved={s['at']:s for s in c.read(job/'checkpoints.json')}
    stored={v['at']:v for v in c.lines(job/'upper-hem.jsonl')}
    def frame(f,t):
        return _observation({k:f[k][t] for k in RGBD_FIELDS})
    with h5py.File(launch['source']['root_trace'],'r') as f:
        original=frame(f,0)
    limbs=hands.estimate_limbs(original)
    pair=hands.estimate_hands(original)
    with h5py.File(home/lane/'output/rsi50'/launch['run']/'result/rgbd.hdf5','r') as f:
        assert f.attrs.get('complete')
        for t in valid+absent:
            obs=frame(f,t)
            assert wrist_slot.obs_hash(obs)==saved[t]['frame']
            p=dict(packet(lane),step=t,actual=operator_sensors.telemetry(obs,original))
            row=p['upper_hem']=u.Observer().observe(p,obs,limbs)
            if t in stored:
                assert row['upper_span']==stored[t]['upper_span']
                assert row['linked_pair']==stored[t]['linked_pair']
            result=rg.center_target(p,*(rg.measure(obs,limbs,j,pair) for j in range(2)))
            if t in absent:
                assert not result['target_W_mm']
            else:
                assert result['clear_candidate'] and result['old_inner']
                assert not result['near_target'] and result['target_source']=='right_local'
                assert set(result['cameras'])=={1,2}
                assert not row['linked_pair']
