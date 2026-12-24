"""Offline checks. No simulator, network, live actor or public uploads."""
import json,hashlib
from pathlib import Path
import numpy as np
import pytest
import h5py
from participant.table_pickup_pilot import eval_isaac as pilot
from participant.score_first.wrist_slot import obs_hash
from .actor import guard,frames
from .sim import record
from .common import write,sha,read
from . import review,publish

def test_measurement_storage(tmp_path):
    frame={k:np.zeros(shape,dtype) for k,(dtype,shape) in pilot.RGBD_FIELDS.items()}
    with record(tmp_path/'test.h5',pilot) as f:
        for k in f:f[k].resize(8,axis=0)
        pilot.record_boundary(f,0,frame,None)
        assert obs_hash(frame)==obs_hash(frames(f,0))
        frame['simulation_time_s']=np.asarray(.05)
        pilot.record_boundary(f,1,frame,frame['previous_action'])
        assert obs_hash(frame)==obs_hash(frames(f,1))
        assert not f.attrs['complete']
        with pytest.raises(ValueError):pilot.record_boundary(f,2,frame,frame['previous_action'])

def test_reject_release_when_support_unknown():
    obs={'base_pose_world':np.array([[0,0,0,1,0,0,0],[1,0,0,1,0,0,0.]]),
         'grasp_pose_base':np.array([[.2,0,1,1,0,0,0],[.2,0,1,1,0,0,0]]),
         'gripper_close_command':np.ones((2,1),bool)}
    a=np.zeros((2,9));a[0,8]=-1.
    assert guard(obs,a,None,True,True,False)
    assert not guard(obs,a,None,True,True,True)
    a[0,1]=np.nan
    assert guard(obs,a,None,True,True,True)

def test_movie_stream(tmp_path):
    path=tmp_path/'movie.mp4'
    digest=review.movie(path,np.zeros((5,5,256,256,3),np.uint8))
    assert digest==sha(path)

def start():
    return dict(id=1,step=2,start=100.,end=140.,wait=2.,parent=None,at=None,stage='pickup',
                state='run',run='redacted',flag=None,secret='sensitive',images=['private'])

def test_times_and_public_filter():
    obj=start()
    result=publish.status(obj,200)
    assert result['wall']==40 and result['wait']==2
    assert 'secret' not in result and 'images' not in result and 'run' not in result
    with pytest.raises(ValueError):publish.status(dict(obj,flag='raw trajectory'),200)
    with pytest.raises(ValueError):publish.status(dict(obj,stage='<private>'),200)

def test_public_gate(tmp_path,monkeypatch):
    folder=tmp_path/'000001'
    folder.mkdir()
    write(folder/'end.json',start())
    write(folder/'checkpoints.json',[])
    write(folder/'chapters.json',[[0,'pickup']])
    c=dict(release=False,issues=['unclear'],change='grip',finished=162.)
    write(folder/'closed.json',c)
    assert publish.completed(folder,None)['media'] is None
    write(folder/'closed.json',dict(c,release=True))
    with pytest.raises(FileNotFoundError):publish.completed(folder,None)
    monkeypatch.setattr(publish,'WEB',tmp_path)
    dst=folder/'ultra'/'one'
    dst.mkdir(parents=True)
    write(dst/'receipt.json',dict(status='verified'))
    write(dst/'response.json',dict(reviewable=True))
    digest=sha(dst/'response.json')
    write(dst.parent/'accepted.json',dict(attempt='one',sha=digest,effort='ultra'))
    write(folder/'verified.json',dict(run='redacted',steps=2,valid=True,trace='abc',raw_points=5,success=False))
    movie=folder/'episode.mp4'
    movie.write_bytes(b'test')
    write(folder/'closed.json',dict(c,release=True,trace='abc',review=digest,video=sha(movie)))
    calls=[]
    class Mock:
        def batch_bucket_files(self,dest,add):
            calls.append(add)
    api=Mock()
    row=publish.completed(folder,api)
    assert row['media']=='media/'+sha(movie)+'.mp4'
    assert len(calls)==1 and row['points']==5
    write(folder/'end.json',dict(start(),parent=1,at=1))
    assert publish.completed(folder,api)['points'] is None
    movie.write_bytes(b'tampered')
    with pytest.raises(ValueError):publish.completed(folder,api)
    assert len(calls)==1

def test_public_activity(tmp_path):
    status={'stage':'align','step':25}
    cmd=tmp_path/'commands.jsonl'
    history=tmp_path/'decisions.jsonl'
    def send(i,roll=0,up=0,stage='align',flag=None):
        a=np.zeros((2,9))
        a[:,3]=up
        a[:,7]=[roll,-roll]
        with cmd.open('a') as f:
            print(json.dumps(dict(step=i,action=a.tolist(),stage=stage,flag=flag,frame='secret')),file=f)
    assert publish.activity(tmp_path,status) is None
    history.write_text('{"at":15,"intent":"private"}\n')
    send(15,roll=.05,up=-.1)
    send(23)
    send(26,up=.1)
    assert publish.activity(tmp_path,status)=='roll_down'
    assert publish.activity(tmp_path,dict(status,step=26))=='up'
    assert publish.activity(tmp_path,dict(status,stage='enter')) is None
    history.write_text('{"at":23}\n')
    assert publish.activity(tmp_path,status)=='hold'
    send(27,flag='blocked')
    with cmd.open('a') as f:f.write('{"partial"')
    assert publish.activity(tmp_path,dict(status,step=27))=='protect'
    cmd.write_text('{"step":23,"stage":"align","action":"secret"}\n')
    assert publish.activity(tmp_path,status) is None

def test_public_low_sweep_ignores_pending_rise(tmp_path):
    status=dict(step=140,stage='enter')
    (tmp_path/'decisions.jsonl').write_text('{"at":88,"use_pickup_transport":true}\n')
    (tmp_path/'controller.jsonl').write_text(
        '{"at":122,"active":true,"phase":"trajectory_pocket"}\n'
        '{"at":140,"active":true,"phase":"trajectory_rise"}\n')
    a=np.zeros((2,9))
    a[:,1]=-.09
    a[:,3]=.0001
    a[:,7]=[1e-9,-1e-9]
    def command(step):
        with (tmp_path/'commands.jsonl').open('a') as f:
            print(json.dumps(dict(step=step,stage='enter',action=a.tolist())),file=f)
    command(139)
    assert publish.activity(tmp_path,status) is None
    a[:,3]=.04
    a[:,7]=0
    # Direct control may replace the trajectory, even before a planned rise.
    (tmp_path/'decisions.jsonl').write_text('{"at":122,"use_pickup_transport":false}\n')
    command(139)
    assert publish.activity(tmp_path,dict(status,step=139))=='up'
    (tmp_path/'decisions.jsonl').write_text('{"at":88,"use_pickup_transport":true}\n')
    command(140)
    assert publish.activity(tmp_path,status)=='up'

def test_preview_events(tmp_path):
    from . import preview
    folder=tmp_path/'000001'
    folder.mkdir()
    row=dict(start(),lane='A')
    run='dev18207_abcdef012345'
    write(folder/'launch.json',dict(id=1,start=100.,run=run))
    for n in (1,2,3):
        (folder/f'now-{n}.png').touch()
    assert preview.event(folder,row) is None
    (folder/'max/0000001-ac0001').mkdir(parents=True)
    (folder/'max/0000003-ac0003').mkdir()
    assert preview.event(folder,row)==(run,1,'observe')
    write(folder/'max/0000001-ac0001/accepted.json',{'ok':True})
    assert preview.event(folder,row)==(run,1,'decision')
    write(folder/'checkpoints.json',[dict(at=2,id=1,run='foreign',digest='x')])
    assert preview.event(folder,row)==(run,1,'decision')
    write(folder/'checkpoints.json',[dict(at=2,id=1,run=run,digest='x')])
    assert preview.event(folder,row)==(run,2,'saved')
    with pytest.raises(ValueError):preview.event(folder,dict(row,start=105.))
    with pytest.raises(ValueError):preview.event(folder,dict(row,lane='X'))
    (folder/'now-2.png').unlink()
    (folder/'now-2.png').symlink_to('now-3.png')
    assert preview.event(folder,row)==(run,1,'decision')

def test_public_rgb_prefix(tmp_path,monkeypatch):
    from . import preview
    from .common import canvas
    from PIL import Image
    out=tmp_path/'enc'
    job=tmp_path/'000001'
    job.mkdir()
    source=tmp_path/'test.h5'
    frame={k:np.zeros(shape,dtype) for k,(dtype,shape) in pilot.RGBD_FIELDS.items()}
    records=[]
    with record(source,pilot) as f:
        for k in f:f[k].resize(12,axis=0)
        for i in range(8):
            frame['simulation_time_s']=np.asarray(i/20)
            frame['rgb'][:]=i*26
            pilot.record_boundary(f,i,frame,None if not i else frame['previous_action'])
            Image.fromarray(canvas(frame['rgb'])).save(job/f'now-{i}.png')
            records.append(dict(step=i,frame=obs_hash(frame),action=1))
        (job/'commands.jsonl').write_text(''.join(json.dumps(c)+'\n' for c in records[:7]))
        p=preview.extend(job,source,3,None,out)
        preview.verify(p,4)
        old=dict(at=3,sha=sha(p))
        p=preview.extend(job,source,7,old,out)
        preview.verify(p,8)
        # Event mismatch and invalid host data must not replace a good file.
        keep=sha(p)
        (job/'now-6.png').write_bytes((job/'now-1.png').read_bytes())
        with pytest.raises(ValueError,match='event frame'):preview.extend(job,source,6,None,out)
        records[2]['frame']='wrong'
        (job/'commands.jsonl').write_text(''.join(json.dumps(c)+'\n' for c in records[:7]))
        with pytest.raises(ValueError,match='observation mismatch'):preview.extend(job,source,7,None,out)
        assert sha(p)==keep

def test_live_clip_without_raw_paths(tmp_path):
    from . import preview
    root=tmp_path/'runs/000001'
    root.mkdir(parents=True)
    (root/'max/0000002-ac0002').mkdir(parents=True)
    (root/'now-2.png').touch()
    run='dev18207_abcdef012345'
    write(root/'launch.json',dict(id=1,start=100.,run=run))
    worker=preview.Previews(tmp_path)
    for lane in 'ABC':
        row=dict(start(),lane=lane)
        loc=tmp_path/'preview'/(lane+'-000001')
        loc.mkdir(parents=True)
        write(loc/'published.json',dict(run=run,at=2,kind='decision',sha='b'*64,slot=0,private='no'))
        worker.attach(root,row,None)
        assert row['preview']==dict(at=2,kind='observe',sha='b'*64,slot=0)
    assert not worker.pending

def test_gallery_release_is_explicit_and_durable():
    hidden=dict(lane='A',id=1,start=1,private='hidden')
    assert publish.past_rows([hidden])==[]
    listed=dict(video='3'*64,route='parallel',step=3,frames=4,end=6,wall=5,wait=1,
                saved=1,points=5,chapters=[[0,'init'],[2,'carry']],private='hidden')
    archive=dict(hidden,listed=listed)
    rows=publish.past_rows([archive,archive])
    assert len(rows)==1 and 'hidden' not in json.dumps(rows)
    assert rows[0]['state']=='stopped' and not rows[0]['success']
    assert publish.gallery_data(7,[],[],rows)['waiting']
    for invalid in (dict(video='../private'),dict(frames=3),dict(chapters=[[4,'carry']])):
        with pytest.raises(ValueError):
            publish.past_rows([dict(hidden,listed=dict(listed,**invalid))])
    a=dict(lane='A',id=2,start=8,end=10)
    b=dict(lane='B',id=2,start=9)
    g=publish.gallery_data(12,[a,b],[a],rows)
    assert g['active']==[b] and g['live']==b and g['rows']==[a,*rows]
    assert not g.get('waiting')

def test_entry_evidence_and_loss(tmp_path):
    from .supervisor import Evidence,support_result,tip_state
    assert tip_state(None)=='hidden'
    assert tip_state({'at_tip20':dict(lips_minus_tip_W=[[0,2,9],[0,1,2]])})=='above'
    assert tip_state({'at_tip20':dict(lips_minus_tip_W=[[0,2,9],[0,1,-4]])})=='straddle'
    d=dict(left_state='held',right_state='held',bilateral_now=True,arms_bearing=False,effect='progress')
    assert support_result(d,0)=='check'
    assert support_result(d,30)=='both'
    assert support_result(dict(d,left_state='lost',effect='slipped',bilateral_now=False),31)=='right'
    assert support_result(dict(d,right_state='unknown',left_state='unknown',bilateral_now=False),32)=='check'
    assert support_result(dict(d,arms_bearing=True),33)=='arms'
    e=Evidence(tmp_path)
    d.update(stage='wrists',observed='view',change='jaw',protect='left',restore_action='untried',
             close_run=False,segments=[dict(robots=[[1]+[0]*8,[0]*9])],intent='probe',check='effect')
    e.record(0,d,'check',True,False)
    assert not e.rechecked
    d.update(restore_action='worked',restore_check='grip followed',segments=[])
    e.record(1,d,'check',True,False)
    assert not e.rechecked
    e.record(4,d,'left',True,True)
    assert e.rechecked and read(tmp_path/'probe.json')['at']==0
    assert e.last_good['left']['at']==4

def test_archive_exclusion_matches_exact_run(tmp_path):
    from . import runner
    job=tmp_path/'000001'
    job.mkdir()
    write(job/'end.json',dict(id=1,start=2))
    assert runner.needs_review(job,[])
    assert runner.needs_review(job,[dict(id=1,start=1,lane=runner.LANE)])
    assert not runner.needs_review(job,[dict(id=1,start=2,lane=runner.LANE)])

def test_public_live_support():
    state=publish.status(dict(start(),state='consult',path='late',support='left',raw='private'),200)
    assert state['state']=='consult' and state['support']=='left' and state['path']=='late' and 'raw' not in state
    assert 'support' not in publish.status(dict(start(),support='unverified free text'),200)

def test_prepare_preserves_requested_route(tmp_path,monkeypatch):
    from . import runner
    for name in ('participant','output','job'):(tmp_path/name).mkdir()
    for key,value in dict(BASE=tmp_path,ROOT=tmp_path,OUT=tmp_path/'output/rsi50').items():
        monkeypatch.setattr(runner,key,value)
    monkeypatch.setattr(runner.subprocess,'check_output',lambda args,**kw:runner.wrist_slot.CP3 if args[1]=='rev-parse' else '')
    job=tmp_path/'job'
    m,port,out=runner.prepare(job,2,None,[],'late')
    assert read(job/'launch.json')['path']==read(tmp_path/'now.json')['path']=='late'
    assert m['source'] is None and m['id']==2 and port.is_dir()
