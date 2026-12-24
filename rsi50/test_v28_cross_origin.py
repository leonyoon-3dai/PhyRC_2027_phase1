"""A036's interrupted terminal observation is approved only for B050."""
import os
from pathlib import Path

import pytest

from . import cross_origin as x, nemesis, origin_history, publish


def assigned(**extra):
    return dict(extra, lane='A', parent_lane='A', id=36, at=83, root=x.ROOT,
                run=x.A036, origin_label=x.A036_LABEL)


def test_identity():
    s = assigned()
    assert x.imported_source(s,'B') and not x.imported_source(s,'A')
    assert nemesis.origin(s) == 'A036@83'
    assert nemesis.origin(dict(id=36,at=83)) == '36@83'
    for key, value in [('id',36.),('at',83.),('at',69),('lane','B'),('parent_lane','B'),
                       ('root','other'),('origin_label','A029@430'),('run',x.A029)]:
        with pytest.raises(ValueError):
            x.imported_source(dict(s,**{key:value}),'B')
    with pytest.raises(ValueError):
        nemesis.origin(dict(s,run='unknown'))
    history = origin_history._summarize([], 'B', {}, dict(id=50, source=s), imported=True)
    assert history['start']=='A036@83' and history['root']=='B020' and not history['same_slot']


@pytest.fixture
def archive():
    folder = os.getenv('PHYRC_AB_ARCHIVE')
    if not folder or not (Path(folder)/'runs/000036/closed.json').is_file():
        pytest.skip('Set PHYRC_AB_ARCHIVE to verify the sealed observations')
    return Path(folder)


def test_real_terminal(archive,monkeypatch):
    from . import runner as r
    import h5py
    job = archive/'runs/000036'
    slot = x.read(job/'checkpoints.json')[-1]
    src = assigned(**slot)
    assert x.a036_source(archive,src) == (job,slot)
    # A user stop can preserve a physical checkpoint without promoting research.
    with pytest.raises(ValueError):
        nemesis.protect(job)
    case = r.experience.case(job,'A')
    assert case['kind']=='candidate' and case['eligible_after']==26
    assert slot['support']=='right'
    old = archive/'A/output/rsi50'/x.A036
    with h5py.File(old/'result/rgbd.hdf5','r') as h:
        obs = {k:h[k][83] for k in r.wrist_slot._PUBLIC}
        assert r.wrist_slot.obs_hash(obs)==slot['frame']
        assert obs['gripper_close_command'].all()
    for key,value in [('support','both'),('digest','other'),('frame','other'),
                      ('trace',str(old/'result/rgbd.hdf5')),('root_trace','other'),
                      ('calibration',20),('refs',[])]:
        with pytest.raises(ValueError):
            x.a036_source(archive,dict(src,**{key:value}))
    sha = x.sha
    for path in (job/'interrupted.json',job/'probe.json',archive/'runs/000035/checkpoints.json',
                 archive/'parallel/runs/000020/verified.json'):
        monkeypatch.setattr(x,'sha',lambda p: 'other' if p==path else sha(p))
        with pytest.raises(ValueError):
            x.a036_source(archive,src)


def test_only_b050(archive,monkeypatch):
    a,b = archive/'runs/000036',archive/'parallel/runs/000050'
    ready = archive/'code-v28/READY'
    parent = x.read(a/'launch.json')
    src = assigned(**x.read(a/'checkpoints.json')[-1])
    launch = dict(series=x.SERIES,lane='B',id=50,run='synthetic',package='mock-v28',
                  revision='rear-v24',source=src,
                  **{k:parent[k] for k in ('cp3','image','seed','friction','route')})
    # Simulate the package receipt and B launch in memory, never write to the archive.
    read, sha, is_file = x.read, x.sha, Path.is_file
    monkeypatch.setattr(Path,'is_file',lambda p: p==ready or is_file(p))
    monkeypatch.setattr(x,'read',lambda p:launch if p==b/'launch.json' else read(p))
    monkeypatch.setattr(x,'sha',lambda p:'mock-v28' if p==ready else sha(p))
    assert x.parent(b,launch)==a
    row = dict(parent=36,at=83)
    publish.display_parent(b,launch,row)
    assert row == dict(parent=36,at=83,parent_lane='A')
    for key,value in [('id',49),('revision','forearm-v22'),('route','compact'),
                      ('seed',1),('package','wrong'),('friction',.4)]:
        with monkeypatch.context() as mp:
            mp.setitem(launch,key,value)
            with pytest.raises(ValueError):
                x.parent(b,launch)
    with pytest.raises(ValueError):
        x.parent(b.parent/'000051',launch)


def test_runner_stops_before_launch(archive,monkeypatch):
    from . import runner as r
    b = archive/'parallel/runs/000050'
    src = assigned(**x.read(archive/'runs/000036/checkpoints.json')[-1])
    monkeypatch.setenv('PHYRC_ULTRA_AB','1')
    monkeypatch.setenv('PHYRC_STRATEGY','09')
    monkeypatch.setenv('PHYRC_AB_ROUTE','reference')
    for key,value in dict(AB=True,LANE='B',HOME=archive,job_id=lambda n:b.parent/f'{n:06d}',
                          HERE=archive/'code-v28/rsi50').items():
        monkeypatch.setattr(r,key,value)
    # Validation is the boundary before any job creation or simulation.
    class Boundary(Exception):pass
    def stop(_):raise Boundary()
    monkeypatch.setattr(r,'validated',stop)
    with pytest.raises(Boundary):
        r.simulate(b,50,src,[])
    with pytest.raises(ValueError,match='B050'):
        r.simulate(b,51,src,[])
    monkeypatch.setattr(r,'HERE',archive/'code-v27/rsi50')
    with pytest.raises(ValueError,match='B050'):
        r.simulate(b,50,src,[])


def test_receipt_and_recipient_paths(archive,monkeypatch):
    from . import runner as r
    out = archive/'parallel/B/output/rsi50'
    old = archive/'A/output/rsi50'
    src = assigned(**x.read(archive/'runs/000036/checkpoints.json')[-1])
    monkeypatch.setenv('PHYRC_ULTRA_AB','1')
    for key,value in dict(AB=True,LANE='B',HOME=archive,OUT=out).items():
        monkeypatch.setattr(r,key,value)
    # Before deployment only, point the read calls at the original byte-identical
    # files. A present B copy must pass its own real hash and physical validation.
    if not (out/x.A036).exists():
        sha, verify = r.sha,r.wrist_slot.verify_slot
        def original(p):
            return old/p.relative_to(out) if p.is_relative_to(out/x.A036) else p
        monkeypatch.setattr(r,'sha',lambda p:sha(original(p)))
        monkeypatch.setattr(r.wrist_slot,'verify_slot',lambda p,**kw:verify(original(p),**kw))
    result = r.validated(src)
    assert result['support']=='right'
    assert result['trace']==str(out/x.A036/'result/rgbd.hdf5')
    assert result['root_trace']==str(out/x.ROOT/'result/rgbd.hdf5')
    assert x.a036_source(archive,result)[0]==archive/'runs/000036'
    current = r.sha
    for target in (result['trace'],result['root_trace'],str(out/x.A036/'slots/83/receipt.json')):
        monkeypatch.setattr(r,'sha',lambda p:'other' if str(p)==target else current(p))
        with pytest.raises(ValueError):
            r.validated(src)
    monkeypatch.setattr(r,'OUT',old)
    with pytest.raises(ValueError,match='B copy'):
        r.validated(src)
