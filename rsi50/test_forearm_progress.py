"""Exercise full-axis and same-view comparisons without accessing simulator state."""
from pathlib import Path
import os
import numpy as np
import pytest
from . import forearm_progress as f


def test_remote_yellow_and_ambiguous_fold():
    patch=dict(depth_mm=218,cameras=[1,3],central=True,near=False,overlap=[[1,3]])
    assert f._edge(dict(lower=[patch]),'lower')==218
    assert f._edge(dict(lower=[patch,dict(patch,depth_mm=96)]),'lower') is None
    assert f._edge(dict(lower=[dict(patch,overlap=[])]),'lower') is None
    assert f._edge(dict(lower=[dict(patch,central=False)]),'lower') is None


def test_isolated_blue_and_neutral_regions():
    pts=np.array([[0,5+t*10,30] for t in range(22) for _ in range(5)])
    band=pts[:,1]
    labels=(band<60)|((band>=110)&(band<150))
    plain=np.full(len(pts),220)
    out=f._profile(pts,labels,plain,250)
    assert out==dict(blue_front_mm=60,stripe_start_mm=None)
    plain[(band>=170)&(band<190)]=90
    out=f._profile(pts,labels,plain,250)
    assert out['stripe_start_mm']==150
    assert f._profile(pts,labels&False,plain,250)['blue_front_mm'] is None


def test_progress_is_not_support():
    a=dict(upper_mm=141,lower_mm=210,views={'3':dict(blue_front_mm=80,stripe_start_mm=110)})
    b=dict(upper_mm=117,lower_mm=174,views={'4':dict(blue_front_mm=40,stripe_start_mm=50)})
    assert f._change(f._difference(a,b))=='unclear'
    b['views']['3']=b['views']['4']
    assert f._change(f._difference(a,b))=='advance_candidate'
    assert f._change(f._difference(b,a))=='retreat_candidate'
    assert f._change(f._difference(a,a))=='stable'
    assert f._change(f._difference(dict(a,upper_mm=65),b))=='mixed'


def test_real_a029_replay():
    import h5py,json
    from . import common as c, actor
    archive=os.getenv('PHYRC_AB_ARCHIVE')
    if not archive:pytest.skip('Archived A029 not supplied')
    home=Path(archive)
    job=home/'runs/000029'
    m=c.read(job/'launch.json')
    assert m['run']=='dev18207_36cd6c84cd2b'
    with h5py.File(m['source']['root_trace'],'r') as trace:
        limbs=actor.hands.estimate_limbs(actor.frames(trace,0))
    o=f.Observer()
    rows={}
    with h5py.File(home/'A/output/rsi50'/m['run']/'result/rgbd.hdf5','r') as trace:
        for file in sorted(job.glob('operator/*/*/prompt.txt'),key=lambda x:x.stat().st_mtime):
            p=json.loads(file.read_text().split('\nULTRA_OPERATOR_INPUT\n')[-1])
            t=p['step']
            if t in (149,240,430):
                rows[t]=o.observe(p,actor.frames(trace,t),limbs)
    assert set(rows)=={149,240,430}
    for side in ('left','right'):
        assert rows[240][side]['change']=='advance_candidate'
        assert not {'held','load_test','arms_bearing'} & set(rows[240][side])
    r=rows[430]['right']
    assert (r['upper_mm'],r['lower_mm'])==(143,218)
    assert r['outward_limit'] and r['blue_front_mm']>rows[149]['right']['blue_front_mm']
    assert r['change']!='advance_candidate' and r['cumulative_change']=='advance_candidate'
    assert len(f.review(list(rows.values()))['observations'])==3
