"""Incrementally encode a lane's public camera observations through the latest event."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import traceback

import h5py
import numpy as np
from PIL import Image
from participant.score_first.wrist_slot import obs_hash
from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS
from .common import LANES, WEB, DEST, canvas, read, write, sha, astra
from .layout import SERIES

FF=['ffmpeg','-nostdin','-v','error','-xerror','-y']
MUX=['-an','-sn','-dn','-map_metadata','-1','-map_chapters','-1',
     '-video_track_timescale','20000','-movflags','+faststart']

def require(ok,why):
    if not ok: raise ValueError(why)

def ultra_ab():
    return os.environ.get('PHYRC_ULTRA_AB')=='1'

def scoped(path):
    # The front end uses relative asset references. Scope bucket writes and
    # local upload receipts, including rotating previews, to this series.
    return SERIES+'/'+path if ultra_ab() else path

def check_launch(job,row):
    lane=row['lane']
    require(lane in LANES and type(row['id']) is int and row['id']>0 and
            job.name==f"{row['id']:06d}" and not job.is_symlink(), 'Episode mismatch')
    launch=read(job/'launch.json')
    require(launch.get('lane',lane)==lane and launch['id']==row['id'] and launch['start']==row['start'] and
            re.fullmatch('dev18207_[0-9a-f]{12}',launch['run']), 'Launch mismatch')
    if ultra_ab():
        require(lane in ('A','B') and launch.get('lane')==lane and
                launch.get('series')==SERIES and launch.get('operator')=='ultra',
                'Unexpected A/B launch')
    return launch

def verified_ultra(folder):
    """Check a finalized response without exposing model output to the gallery."""
    accepted=read(folder/'accepted.json')
    require(not folder.is_symlink() and accepted.get('effort')=='ultra' and
            re.fullmatch('[a-f0-9]{32}',accepted['attempt']), 'Unexpected Ultra attempt')
    dst=folder/accepted['attempt']
    result=dst/'response.json'
    require(not dst.is_symlink() and not result.is_symlink() and
            sha(result)==accepted['sha'], 'Unexpected Ultra response')
    receipt=read(dst/'receipt.json')
    require(receipt.get('status')=='verified' and receipt.get('model')==astra.MODEL and
            receipt.get('effort')=='ultra', 'Unverified Ultra receipt')
    return accepted

def operator_ready(job,step):
    # A local controller may run before the first operator intervention.
    if (job/'operator').is_symlink():return False
    for path in (job/'operator').glob('*-*/accepted.json'):
        m=re.fullmatch(r'(\d{7,})-[0-9a-f]{6}',path.parent.name)
        if m and int(m[1])<=step:
            try:verified_ultra(path.parent)
            except (ValueError,OSError,TypeError,KeyError):continue
            return True
    return False

def event(job,row):
    launch=check_launch(job,row)
    marks={}
    operator=job/('operator' if ultra_ab() else 'max')
    require(not operator.is_symlink(),'Bad operator folder')
    for path in operator.glob('*-*'):
        m=re.fullmatch(r'(\d{7,})-[0-9a-f]{6}',path.name)
        if not m or not path.is_dir() or path.is_symlink(): continue
        k=int(m[1])
        if (path/'accepted.json').is_file():marks[k]=path
        else:marks.setdefault(k,'observe')
    for slot in read(job/'checkpoints.json',[]):
        if slot.get('id')==row['id'] and slot.get('run')==launch['run'] and slot.get('digest'):
            marks[slot['at']]='saved'
    for k in sorted(marks,reverse=True):
        if type(k) is int and 0<k<=row['step']:
            png=job/f'now-{k}.png'
            if png.is_file() and not png.is_symlink():
                kind=marks[k]
                if isinstance(kind,Path):
                    if ultra_ab():verified_ultra(kind)
                    kind='decision'
                return launch['run'], k, kind
    return None

def take_frames(job,source,first,last,tmp):
    # The simulator flushes every tick. Work on an independent copy, never open
    # the writer's HDF5 with a second HDF5 handle or touch its lock settings.
    require(not source.is_symlink() and source.is_file(),'Trace unavailable')
    require(shutil.disk_usage(tmp).free>source.stat().st_size+16*1024**3,'Snapshot space')
    snap=tmp/'trace.h5'
    subprocess.run(['cp','--reflink=auto','--',str(source),str(snap)],check=True)
    digests=[]
    with (job/'commands.jsonl').open('rb') as log:
        for line in log:
            if len(digests)>=last or not line.endswith(b'\n'):break
            msg=json.loads(line)
            require(len(digests)==msg['step'] and msg['action'] is not None,'Command gap')
            digests.append(msg['frame'])
    require(len(digests)==last,'Incomplete commands')
    # The last event can still be awaiting a command. Match that image to the
    # precise observation instead of publishing a subsequent, unrequested tick.
    photo=job/f'now-{last}.png'
    require(not photo.is_symlink(),'Bad event image')
    with Image.open(photo) as image:
        require(image.format=='PNG' and image.mode=='RGB' and image.size==(1024,512),'Event dimensions')
        boundary=image.tobytes()
    with h5py.File(snap,'r') as f:
        require(f.attrs['policy_hz']==20 and f.attrs['n_obs']>=last+1,'Trace behind event')
        handles={k:f[k] for k in RGBD_FIELDS}
        for k,(dtype,shape) in RGBD_FIELDS.items():
            h=handles[k]
            require(h.dtype==dtype and h.shape[1:]==shape and len(h)>last,'Bad trace geometry')
        at=handles['simulation_time_s'][max(0,first-1):last+1]
        require(np.allclose(np.diff(at),.05,atol=1e-7,rtol=0),'Clock gap')
        for k in range(first,last+1):
            obs={name:np.asarray(h[k]) for name,h in handles.items()}
            if k<last:require(obs_hash(obs)==digests[k],'Command observation mismatch')
            pixels=canvas(obs['rgb']).tobytes()
            if k==last:require(pixels==boundary,'Incorrect event frame')
            yield pixels

def encode(path,frames):
    command=FF+['-f','rawvideo','-pix_fmt','rgb24','-s','1024x512','-framerate','20',
                '-i','-','-map','0:v:0','-c:v','libx264','-threads','2','-preset','veryfast',
                '-crf','21','-bf','0','-g','20','-pix_fmt','yuv420p']+MUX+[str(path)]
    with subprocess.Popen(command,stdin=subprocess.PIPE) as proc:
        try:
            for pixels in frames:
                require(len(pixels)==1024*512*3,'Invalid camera mosaic')
                proc.stdin.write(pixels)
        finally:
            proc.stdin.close()
        require(proc.wait()==0,'Cannot encode preview')

def verify(path,count):
    streams=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(path)]))['streams']
    require(len(streams)==1,'Non-video data')
    s=streams[0]
    require(s['codec_name']=='h264' and s['pix_fmt']=='yuv420p' and
            (s['width'],s['height'])==(1024,512) and s['avg_frame_rate']=='20/1' and
            int(s['nb_frames'])==count and abs(float(s['duration'])-count/20)<.001,'Frame count or clock')
    # Decode the complete new segment before joining it to the checked prefix.
    subprocess.run(FF+['-threads','2','-i',str(path),'-f','null','-'],check=True)

def extend(job,trace,last,old,directory):
    directory.mkdir(parents=True,exist_ok=True)
    cached=directory/'prefix.mp4'
    first=0
    if old and old['at']<last and cached.is_file() and not cached.is_symlink() and sha(cached)==old['sha']:
        first=old['at']+1
    with tempfile.TemporaryDirectory(dir=directory) as temp:
        temp=Path(temp)
        part=temp/'part.mp4'
        encode(part,take_frames(job,trace,first,last,temp))
        verify(part,last-first+1)
        if first:
            os.link(cached,temp/'previous.mp4')
            (temp/'input.txt').write_text("file 'previous.mp4'\nfile 'part.mp4'\n")
            result=temp/'joined.mp4'
            subprocess.run(FF+['-f','concat','-safe','1','-i',str(temp/'input.txt'),'-map','0:v:0','-c:v','copy']+MUX+[str(result)],check=True)
            verify(result,last+1)
        else:
            result=part
        result.replace(cached)
    return cached

def update(job,row,mark,web,api):
    run,last,kind=mark
    lane=row['lane']
    name=f'{lane}-{job.name}'
    directory=web/scoped('preview')/name
    record=directory/'published.json'
    previous=read(record,{})
    if previous.get('run')!=run:previous={}
    if previous and previous['at']>=last:return
    trace=job.parents[1]/lane/'output/rsi50'/run/'result/rgbd.hdf5'
    media=extend(job,trace,last,previous,directory)
    digest=sha(media)
    slot=1-previous.get('slot',1)
    # Alternate targets so the serving copy remains available during the upload.
    api.batch_bucket_files(DEST,add=[(media,scoped(f'preview/{name}-{slot}.mp4'))])
    write(record,dict(run=run,at=last,kind=kind,sha=digest,slot=slot))
    print('RGB preview',name,last,media.stat().st_size,flush=True)

class Previews:
    """One low-concurrency encoder, independent of the status publisher."""
    def __init__(self,web=WEB):
        self.web=web
        self.pool=ThreadPoolExecutor(1,thread_name_prefix='preview')
        self.pending={}

    def attach(self,job,row,api):
        try:
            target=event(job,row)
            if not target:return
            run,at,kind=target
            name=f"{row['lane']}-{job.name}"
            pending=self.pending.get(name)
            if pending and pending.done():
                self.pending.pop(name)
                try:pending.result()
                except Exception:traceback.print_exc()
            prev=read(self.web/scoped('preview')/name/'published.json',{})
            if prev.get('run')!=run:prev={}
            if prev and prev['at']<=at:
                require(re.fullmatch('[0-9a-f]{64}',prev['sha']) and type(prev['at']) is int and
                        prev['slot'] in (0,1) and prev['kind'] in ('saved','decision','observe'),'Invalid preview')
                row['preview']=dict(at=prev['at'],kind=kind if prev['at']==at else prev['kind'],
                                    sha=prev['sha'],slot=prev['slot'])
            if name not in self.pending and (not prev or prev['at']<at):
                self.pending[name]=self.pool.submit(update,job,dict(row),target,self.web,api)
        except Exception:
            traceback.print_exc()
