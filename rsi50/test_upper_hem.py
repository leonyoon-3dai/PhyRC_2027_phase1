"""Public-observation fixtures and optional read-only RGB-D replays."""
import json
import os
from pathlib import Path

import numpy as np
import pytest

from . import upper_hem as u


def scene(t=0,rise=0):
    w=dict(source='reset',wrists_right_left_W=[[180,0,0],[-180,0,0]],
           elbows_right_left_W=[[180,-200,0],[-180,-200,0]],
           jaw_W=[[-100,-120,-60+rise],[190,-100,40+rise]])
    return dict(step=t,stage='wrists',actual=dict(wearer=w),closed=[[0],[1]])


def test_signed_geometry_motion_and_reinitialization():
    o=u.Observer()
    p=scene()
    a=o.observe(p,{},None)
    assert a['R0']['inward_mm']==80 and a['R1']['inward_mm']==-10
    assert a['R0']['normal_mm']==-60 and a['R1']['normal_mm']==40
    assert a['R0']['along_mm']==120 and a['R1']['along_mm']==100
    assert a['R0']['yellow'] is None and a['linked_pair'] is None
    assert a['previous_at'] is None and a['rise_both'] is None
    assert o.observe(scene(0,55),{},None) is a
    p=scene(15,7)
    p['forearm_progress']=dict(at=15,previous_at=0,left=dict(delta_mm={'blue_front_mm':-10}))
    b=o.observe(p,None,None)
    assert b['rise_both'] and b['R0']['rise_mm']==7
    assert b['R0']['blue_change_mm']==-10 and b['R1']['blue_change_mm'] is None
    assert b['blue_rise_both'] is None
    p['step']=20
    p['actual']['wearer']['jaw_W'].reverse()
    assert o.observe(p,None,None)['R0']['blue_change_mm'] is None
    assert o.observe(scene(0),{},None)['rise_both'] is None
    assert not o.observe(dict(stage='pickup'),None,None)
    bad=o.observe(dict(stage='arms',step=17),None,None)
    assert bad['R0']=={} and bad['R1']=={} and bad['unresolved']
    assert o.observe(scene(25),None,None)['rise_both'] is None


def _path():
    return np.array([[x,-80,z] for x in range(-90,91,2) for z in range(22,31,2)],float)


def test_two_points_need_both_cameras_blue_and_continuity():
    frame=u._frame(scene()['actual']['wearer'])
    y=_path()
    b=y+[0,2,5]
    pair,span=u._linked({2:(y,b),4:(y+1,b+1)},frame)
    assert pair['cameras']==[2,4] and not span
    assert pair['left_W_mm'][0]<0<pair['right_W_mm'][0]
    assert u._linked({2:(y,b)},frame)==(None,None)
    # A one-camera hole cannot be filled from the other camera.
    assert u._linked({2:(y,b),4:(y[np.abs(y[:,0])>13],b)},frame)==(None,None)
    assert u._linked({2:(y,b),4:(y+[0,0,24],b)},frame)==(None,None)
    assert u._linked({2:(-y,-b),4:(-y,-b)},frame)==(None,None)
    pair,span=u._linked({2:(y,b),4:(y,b[b[:,0]<0])},frame)
    assert not pair and span['cameras']==[2,4]
    # A second complete fold is ambiguous.
    y2=np.vstack((y,y+[0,0,38]))
    b2=np.vstack((b,b+[0,0,38]))
    assert u._linked({2:(y2,b2),4:(y2,b2)},frame)==(None,None)


def test_body_rise_needs_shared_local_cells_and_view_agreement():
    m={(1,0,0):3.,(4,0,0):2.}
    assert u._blue_rise(m,{(1,0,0):5.,(4,0,1):8.}) is None
    assert u._blue_rise(m,{(1,0,0):5.,(4,0,0):1.}) is None
    assert u._blue_rise(m,{(1,0,0):5.,(4,0,0):6.})==3.


@pytest.mark.parametrize('lane,job,ticks,normal,inward',[
    ('B',37,(67,80),(-78.5,73.1),(118.0,21.7)),
    ('B',38,(47,65),(-49.6,-8.3),(70.2,-49.2)),
    ('A',29,(240,430),(-71.3,63.4),(107.5,2.8)),
])
def test_rgbd_archive(lane,job,ticks,normal,inward):
    import h5py
    from participant.score_first import hands
    from participant.score_first.v9_host import _observation
    from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS
    root=os.getenv('PHYRC_AB_ARCHIVE')
    if not root:pytest.skip('Optional public RGB-D archive')
    home=Path(root)/('parallel' if lane=='B' else '')
    d=home/'runs'/f'{job:06d}'
    if not (d/'closed.json').exists():pytest.skip('Requires closed episode')
    m=json.loads((d/'launch.json').read_text())
    def frame(trace,t):
        return _observation({k:np.asarray(trace[k][t]) for k in RGBD_FIELDS})
    with h5py.File(m['source']['root_trace'],'r') as trace:
        limbs=hands.estimate_limbs(frame(trace,0))
    o=u.Observer()
    with h5py.File(home/lane/'output/rsi50'/m['run']/'result/rgbd.hdf5','r') as trace:
        for a in map(json.loads,(d/'decisions.jsonl').open()):
            t=a['at']
            if t not in ticks:continue
            folder=d/'operator'/a['folder']
            prompt=folder/json.loads((folder/'accepted.json').read_text())['attempt']/'prompt.txt'
            p=json.loads(prompt.read_text().split('ULTRA_OPERATOR_INPUT\n')[-1])
            r=o.observe(p,frame(trace,t),limbs)
    assert (r['previous_at'],r['at'])==ticks
    assert (r['R0']['normal_mm'],r['R1']['normal_mm'])==normal
    assert (r['R0']['inward_mm'],r['R1']['inward_mm'])==inward
    assert r['R0']['yellow']['normal_mm']<0 and r['R1']['yellow']
    assert r['linked_pair'] is None
    if job==38:
        assert r['upper_span'] is None  # no continuous two-view span on this frame
    else:
        assert r['upper_span']['width_mm']>0
    assert not any(k in r for k in ('held','load_test','grasped','same_layer'))
    json.dumps(r,allow_nan=False)
    if job==37:
        assert r['R0']['rise_mm']==-.1 and r['R1']['rise_mm']==5.7 and not r['rise_both']
