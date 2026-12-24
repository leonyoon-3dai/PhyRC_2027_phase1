"""Offline tests of three independent paths and supervision order."""
import json
import pytest
from . import actor, layout, entry05, experience, supervisor, preview, publish, runner
from .common import write,read
from .test_experience import fixture as archive, SCOPE

def test_layout_and_peers(tmp_path,monkeypatch):
    dirs=layout.directories(tmp_path)
    assert list(dirs)==list(layout.LANES)
    assert len({x/k for k,x in dirs.items()})==3
    with pytest.raises(ValueError):layout.instance('../C',tmp_path)
    for lane,b in dirs.items():
        archive(tmp_path,lane,n=1 if lane=='C' else 2)
        write(b/'now.json',dict(id=1 if lane=='C' else 2,state='run',stage='enter'))
    monkeypatch.setattr(supervisor,'HOME',tmp_path)
    for lane in dirs:
        monkeypatch.setattr(supervisor,'LANE',lane)
        peers=supervisor.peer_state()
        assert {s['lane'] for s in peers}==set(dirs)-{lane}
        assert all(s['unmatched'] for s in peers)
    state=experience.snapshot(tmp_path,SCOPE)
    assert len(state['book']['cases'])==3
    assert 'C000001' in str(experience.retrieve(state,'wrists','left'))

def test_c_route_and_isolation(tmp_path,monkeypatch):
    monkeypatch.setenv('PHYRC_WRIST_PLAN','07')
    monkeypatch.setattr(entry05,'LANE','C')
    assert entry05.pick(None,'early')=='S02'
    assert entry05.pick(dict(id=5,at=89),'late') is None
    assert 'Independent reproduction' in entry05.guidance('C')
    job=archive(tmp_path,'C',n=1)
    monkeypatch.setattr(runner,'LANE','A')
    monkeypatch.setattr(runner,'job_id',lambda n:job)
    with pytest.raises(ValueError,match='Cross-lane'):
        runner.validated(dict(id=1,run='C1'))
    with pytest.raises(ValueError,match='Launch mismatch'):
        preview.event(job,dict(lane='B',id=1,start=0))
    monkeypatch.setattr(entry05,'LANE','A')
    assert entry05.pick(dict(id=5,at=89),'late')=='paired'
    monkeypatch.setattr(entry05,'LANE','B')
    assert entry05.pick(None,'early')=='S02'

@pytest.mark.parametrize('prior,stage,want',[('ineffective','enter',True),('blocked','enter',True),
    ('slipped','enter',True),('progress','enter',False),('waiting','enter',False),
    ('recovered','enter',False),('ineffective','arms',False)])
def test_preconsult(prior,stage,want):
    assert supervisor.preconsult([dict(effect=prior,stage='enter')],stage)==want
    assert not supervisor.preconsult([],stage)

def test_zero_based_video_and_counter(tmp_path):
    clips=[dict(lane=lane,id=1,start=15)for lane in layout.LANES]
    out=publish.gallery_data(30,clips,[dict(lane='B',id=1,start=15,end=28)],[])
    assert [x['lane'] for x in out['active']]==['A','C']
