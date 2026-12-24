"""Rear approach geometry, including optional read-only public RGB-D replay."""
import json
import os
from pathlib import Path

import numpy as np
import pytest

from . import rear_geometry as rg


def scene(x=-.30,y=-.36,z=0.):
    pair=np.array([[.17,0.,0.],[-.17,0.,0.]])
    arms=np.array([[[side,.04,.03],[side,-.04,-.03],[side,-.24,-.15]]
                   for side in pair[:,0]])
    base=np.array([[0.,0.,0.,1.,0.,0.,0.]]*2)
    grip=base.copy()
    grip[0,:3]=[x,y,z]
    finger=grip[:,None,:3]+np.array([[0.,-.05,0.],[0.,.05,0.]])
    o=dict(base_pose_world=base,grasp_pose_base=grip,fingertip_position_base=finger,
           fingertip_origin_distance=np.full((2,1),.1))
    return o,arms,pair


def measured(*xyz):
    o,arms,pair=scene(*xyz)
    return rg.measure(o,arms,0,pair)


def test_rear_high_and_local_descent_are_distinct():
    rear=measured(-.3,-.36,-.1)
    assert rear['rear_candidate'] and not rear['high_candidate']
    assert rear['rear_margin_mm']==70 and rear['outer_margin_mm']==130
    assert not measured(-.3,-.26,0.)['rear_candidate']  # front finger has not cleared
    assert not measured(-.14,-.36,0.)['rear_candidate']  # still between elbows
    lifted=measured(-.3,-.36,.14)
    assert lifted['high_candidate'] and lifted['rear_candidate'] and not lifted['over_arm']
    reach=measured(-.1,-.12,.011)
    assert reach['over_arm'] and reach['above_corridor'] and not reach['high_candidate']
    assert not measured(-.1,-.12,-.12)['above_corridor']
    assert not measured(-.1,-.12,-.12)['rear_candidate']
    json.dumps(reach,allow_nan=False)


def test_fingers_shaft_and_camera_can_veto_height():
    o,arms,pair=scene(-.1,-.12,.08)
    o['fingertip_position_base'][0]=[[-.10,-.12,.01],[-.10,-.12,.11]]
    finger=rg.measure(o,arms,0,pair)
    assert not finger['high_candidate'] and finger['high_margin_mm']==-20.
    o,arms,pair=scene(-.1,-.12,.08)
    # Point tool axis upward, leaving the proximal end below the arms.
    o['grasp_pose_base'][0,3:]=[np.cos(.6),0,-np.sin(.6),0]
    shaft=rg.measure(o,arms,0,pair)
    assert not shaft['high_candidate'] and not shaft['above_corridor']
    o['grasp_pose_base'][0,3:]=[0.,1.,0.,0.]
    cam=rg.measure(o,arms,0,pair)
    assert not cam['high_candidate'] and cam['high_margin_mm']==-7.
    assert cam['point_W_mm'][4][2]==23.


def test_crossing_and_parallel_segment_distances():
    a=np.array([[[-1.,0.,0.],[1.,0.,0.]]])
    b=np.array([[[0.,-1.,.03],[0.,1.,.03]]])
    assert rg._minimum(a,b)==pytest.approx(.03)
    assert rg._minimum(a,a+[1.5,0.,.1])==pytest.approx(.1)
    assert rg._minimum(a,a+[3.,0.,0.])==pytest.approx(1.)
    assert rg._minimum(a,np.zeros_like(a))==pytest.approx(0.)


@pytest.mark.parametrize('defect',['pair','stale','pose','nan','missing','gap','reverse','collapsed','side'])
def test_missing_or_ambiguous_cannot_promote(defect):
    o,arms,pair=scene(-.30,-.36,.20)
    if defect=='pair':pair[:]=0.
    if defect=='stale':pair[:,1]+=.25
    if defect=='pose':o['grasp_pose_base'][0,3]=2.
    if defect=='nan':o['fingertip_position_base'][0,1,1]=np.nan
    if defect=='missing':del o['fingertip_position_base']
    if defect=='gap':o['fingertip_origin_distance'][0]=.3
    if defect=='reverse':arms=arms[::-1]
    if defect=='collapsed':arms[0,0]=arms[0,1]
    r=rg.measure(o,arms,2 if defect=='side' else 0,pair)
    assert not any(r[k] for k in ('valid','rear_candidate','high_candidate','above_corridor'))
    json.dumps(r,allow_nan=False)


def test_estimated_frame_label_and_rigid_transform():
    o,arms,pair=scene()
    assert rg.measure(o,arms,0)['frame']=='tip_wrist_estimate'
    old=rg.measure(o,arms,0,pair)
    o['base_pose_world'][0]=[.4,.5,1.,np.cos(.3),0,0,np.sin(.3)]
    move=lambda v:rg.policy.world(v,o['base_pose_world'][0])
    new=rg.measure(o,move(arms),0,move(pair))
    for k in ('jaw_W_mm','point_W_mm','arm_clearance_mm','corridor_margin_mm'):
        assert new[k]==old[k]


@pytest.mark.parametrize('lane,n,t,j,expected,clearance',[
    ('A',34,117,0,[-80.6,-153.2,-128.4],61.1),
    ('B',35,393,1,[243.5,-133.6,-89.3],43.4)])
def test_public_replay(lane,n,t,j,expected,clearance):
    home=os.getenv('PHYRC_AB_ARCHIVE')
    if not home:pytest.skip('No observation archive')
    import h5py
    from . import actor
    root=Path(home) if lane=='A' else Path(home)/'parallel'
    path=root/'runs'/f'{n:06d}'/'launch.json'
    if not path.exists():pytest.skip('No matching replay')
    launch=json.loads(path.read_text())
    def frame(run,step):
        trace=root/lane/'output'/'rsi50'/run/'result'/'rgbd.hdf5'
        if not trace.is_file():pytest.skip('No matching trace')
        with h5py.File(trace,'r') as f:return actor.frames(f,step)
    initial=frame(launch['source']['root'],0)
    obs=frame(launch['run'],t)
    limbs=actor.hands.estimate_limbs(initial)
    pair=actor.hands.estimate_hands(initial)
    row=rg.measure(obs,limbs,j,pair)
    assert row['jaw_W_mm']==expected
    assert row['arm_clearance_mm']==pytest.approx(clearance,abs=.1)
    assert not any(row[k] for k in ('rear_candidate','high_candidate','above_corridor'))
    assert row['over_arm']
    assert np.allclose(rg.measure(obs,limbs,j)['jaw_W_mm'],expected,atol=2.)
    # Rigid translations only to check scale and signs on these public poses.
    # No assumption of executable joint motion or passage through the garment.
    right=pair[0]-pair[1]
    right[2]=0.
    right/=np.linalg.norm(right)
    front=np.cross([0.,0.,1.],right)
    def shifted(dx,dy,dz):
        base=obs['base_pose_world'].copy()
        base[j,:3]+=(dx*right+dy*front+[0.,0.,dz])/1000
        return rg.measure(dict(obs,base_pose_world=base),limbs,j,pair)
    offset=(-205,-180) if lane=='A' else (155,-170)
    back=shifted(*offset,-180 if lane=='A' else 0)
    assert back['rear_candidate'] and not back['high_candidate']
    high=shifted(*offset,350 if lane=='A' else 180)
    assert high['rear_candidate'] and high['high_candidate'] and high['above_corridor']
