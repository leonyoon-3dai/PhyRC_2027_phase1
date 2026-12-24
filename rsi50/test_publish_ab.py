"""Offline Ultra A/B gallery tests. Only temporary clips and fake bucket calls."""
import json
import numpy as np
import pytest
from participant.table_pickup_pilot import eval_isaac as pilot
from participant.score_first.wrist_slot import obs_hash
from . import publish, preview, review
from .common import add, astra, photo, read, sha, write
from .sim import record


class Bucket:
    def __init__(self):
        self.paths=[]
        self.gallery=None

    def batch_bucket_files(self,dest,add):
        for src,name in add:
            assert name.startswith('ab-20261222/')
            self.paths.append(name)
            if name.endswith('gallery.json'):
                self.gallery=json.loads(src)


@pytest.fixture
def dual(tmp_path,monkeypatch):
    monkeypatch.setenv('PHYRC_ULTRA_AB','1')
    (tmp_path/'web').mkdir()
    monkeypatch.setattr(publish,'WEB',tmp_path/'web')
    monkeypatch.setattr(publish,'BASE',tmp_path)
    bucket=Bucket()
    monkeypatch.setattr(publish,'HfApi',lambda:bucket)
    return tmp_path,bucket


def launch(root,lane='A',parent=None):
    job=root/'runs'/'000001'
    job.mkdir(parents=True)
    r=dict(id=1,start=100.,end=105.,wait=2,step=3,stage='carry',state='stopped',
           run='dev18207_abcdef012345',path='early',changed=105.,
           parent=parent,at=None if parent is None else 260)
    source=dict(id=parent,at=260) if parent is not None else None
    write(job/'launch.json',dict(id=1,start=r['start'],lane=lane,run=r['run'],
          operator='ultra',series='ab-20261222',path='early',source=source))
    write(job/'checkpoints.json',[])
    write(job/'end.json',r)
    write(root/'now.json',r)
    return job,dict(publish.status(r,r['end']),lane=lane,lag=0)


def accepted(folder):
    attempt=folder/('1'*32)
    attempt.mkdir(parents=True)
    write(attempt/'response.json',dict(reviewable=True,private='omit-me'))
    digest=sha(attempt/'response.json')
    write(folder/'accepted.json',dict(effort='ultra',sha=digest,attempt=attempt.name))
    write(attempt/'receipt.json',dict(status='verified',model=astra.MODEL,effort='ultra'))
    return digest


def test_ab_operator_and_activity(dual):
    root,_=dual
    job,row=launch(root)
    for n in [0,2,3]:(job/f'now-{n}.png').touch()
    accepted(job/'max'/'0000003-a01011')
    accepted(job/'ultra')
    publish.preparation(job,row)
    assert not row['model'] and row['camera'] and preview.event(job,row) is None
    folder=job/'operator'/'0000002-abcdef'
    folder.mkdir(parents=True)
    assert preview.event(job,row)[1:]==(2,'observe')
    accepted(folder)
    a=np.zeros((2,9))
    a[:,2]=0.1
    add(job/'decisions.jsonl',dict(at=2,use_pickup_transport=True))
    add(job/'controller.jsonl',dict(at=2,phase='carry_arc',active=True))
    add(job/'commands.jsonl',dict(step=2,action=a.tolist(),stage='carry'))
    publish.preparation(job,row)
    assert row['model'] and row['task']=='rotate_carry'
    assert row['path']=='compact' and 'omit-me' not in str(row)
    assert preview.event(job,row)[1:]==(2,'decision')
    write(folder/('1'*32)/'receipt.json',dict(status='verified',model=astra.MODEL,effort='max'))
    publish.preparation(job,row)
    assert not row['model']
    with pytest.raises(ValueError):preview.event(job,row)
    write(job/'checkpoints.json',[dict(at=3,id=1,digest='x',run=read(job/'launch.json')['run'])])
    assert preview.event(job,row)[1:]==(3,'saved')
    write(job/'launch.json',dict(read(job/'launch.json'),route='reference'))
    publish.preparation(job,row)
    assert row['path']=='reference'
    write(job/'launch.json',dict(read(job/'launch.json'),series='other'))
    with pytest.raises(ValueError):preview.event(job,row)
    with pytest.raises(ValueError):publish.preparation(job,row)


def test_ab_fresh_and_stopped(dual,monkeypatch):
    home,bucket=dual
    assert publish.gallery_data(0,[],[],[dict(lane='A')])==dict(updated=0,live=None,
        active=[],rows=[],waiting=True,series='ab-20261222')
    dirs={'A':home,'B':home/'parallel','C':home/'validation'}
    monkeypatch.setattr(publish,'directories',lambda base:dirs)
    for lane,base in dirs.items():
        launch(base,lane)
        (base/'STOP').touch()
    # An old index, even if accidentally copied, must never enter the new feed.
    write(home/'web/archived.json',[dict(listed='invalid')])
    publish.run()
    assert bucket.paths==['ab-20261222/gallery.json']
    assert bucket.gallery==read(home/'web/public.json')
    assert bucket.gallery['series']=='ab-20261222'
    assert [(r['lane'],r['path'])for r in bucket.gallery['active']]==[('A','compact'),('B','reference')]
    assert not bucket.gallery['rows'] and 'dev18207_' not in str(bucket.gallery)


def test_ab_rgb_preview(dual):
    root,bucket=dual
    job,row=launch(root,'B')
    run=read(job/'launch.json')['run']
    source=root/'B/output/rsi50'/run/'result/rgbd.hdf5'
    source.parent.mkdir(parents=True)
    frame={k:np.zeros(shape,dtype) for k,(dtype,shape) in pilot.RGBD_FIELDS.items()}
    with record(source,pilot) as file:
        for k in file:file[k].resize(8,axis=0)
        for i in range(4):
            frame['simulation_time_s']=np.asarray(i/20)
            frame['rgb'][:]=i*17
            pilot.record_boundary(file,i,frame,None if not i else frame['previous_action'])
            photo(job/f'now-{i}.png',frame['rgb'])
            add(job/'commands.jsonl',dict(step=i,frame=obs_hash(frame),action=1))
    old=root/'web/preview/B-000001'
    old.mkdir(parents=True)
    write(old/'published.json',dict(run=run,at=3,slot=1,kind='saved',sha='0'*64))
    for i in [1,3]:
        accepted(job/'operator'/f'{i:07d}-123456')
        preview.update(job,row,preview.event(job,row),root/'web',bucket)
    assert bucket.paths==[f'ab-20261222/preview/B-000001-{i}.mp4' for i in (0,1)]
    cached=root/'web/ab-20261222/preview/B-000001/prefix.mp4'
    preview.verify(cached,4)
    worker=preview.Previews(root/'web')
    worker.attach(job,row,None)
    assert row['preview']==dict(at=3,slot=1,kind='decision',sha=sha(cached))
    assert read(old/'published.json')['sha']=='0'*64


@pytest.mark.parametrize('parent',[None,2])
def test_ab_verified_release(dual,parent):
    root,bucket=dual
    job,row=launch(root,'B',parent)
    write(job/'launch.json',dict(read(job/'launch.json'),route='compact'))
    write(job/'chapters.json',[[0,'init'],[2,'carry']])
    for file in ['commands','decisions']:(job/(file+'.jsonl')).touch()
    digest=accepted(job/'ultra')
    video=review.movie(job/'episode.mp4',np.zeros((4,5,256,256,3),np.uint8))
    valid=dict(run=read(job/'launch.json')['run'],steps=3,valid=True,closed_valid=True,
        trace='1'*64,launch=sha(job/'launch.json'),sample_count=4,commands=sha(job/'commands.jsonl'),
        decisions=sha(job/'decisions.jsonl'),raw_points=5,success=False)
    write(job/'verified.json',valid)
    closed=dict(release=False,issues=['steady'],change='hem',finished=109.,trace=valid['trace'],
                review=digest,video=video)
    write(job/'closed.json',closed)
    assert publish.completed(job,bucket,'B')['media'] is None and not bucket.paths
    write(job/'closed.json',dict(closed,release=True))
    with pytest.raises(ValueError):publish.completed(job,bucket,'A')
    write(job/'verified.json',dict(valid,closed_valid=False))
    with pytest.raises(ValueError):publish.completed(job,bucket,'B')
    assert not bucket.paths
    write(job/'verified.json',valid)
    write(root/'web'/(video+'.json'),dict(done=True))
    result=publish.completed(job,bucket,'B')
    publish.add_cover(job,result,bucket)
    assert result['media']==f'media/{video}.mp4' and result['cover']==f'media/{video}.jpg'
    assert result['path']=='compact' and result['points']==(None if parent else 5)
    assert bucket.paths==['ab-20261222/'+result[k]for k in ('media','cover')]
    add(job/'commands.jsonl',dict(step=4))
    with pytest.raises(ValueError):publish.completed(job,bucket,'B')

def test_disputed_support_omitted_without_losing_video(tmp_path):
    from .layout import SERIES
    original=dict(step=1444,media='unchanged',issues=[],points=5,support='left')
    job=tmp_path
    manifest=dict(run='x',series=SERIES)
    row=dict(original,issues=[])
    publish.apply_dispute(job,manifest,row)
    assert row==original
    write(job/'dispute.json',dict(run='x',reason='unverified wrist',from_step=1364))
    for _ in range(2):publish.apply_dispute(job,manifest,row)
    assert row==dict(original,issues=['unclear'],support='check',flag='unclear')
    early=dict(original,step=709)
    publish.apply_dispute(job,manifest,early)
    assert early==dict(original,step=709)
