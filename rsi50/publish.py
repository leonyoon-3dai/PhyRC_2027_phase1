"""Publish progress clips through camera events and reviewed full movies."""
from .preview import Previews, SERIES, ultra_ab, scoped, check_launch, verified_ultra, operator_ready
import fcntl, re, math, subprocess
from huggingface_hub import HfApi
from .common import *
STATES='boot run think consult retry review learn export stopped fault storage closed'.split()
ROUTES={'A':'compact','B':'reference'}
def num(x):
    if type(x) not in (int,float) or not math.isfinite(x) or x<0:raise ValueError('Bad numeric field')
    return x
def key(s,allowed):
    if s not in allowed: raise ValueError('Unknown label')
    return s
def status(r,now):
    timing=min(now,r.get('end',now))
    wait=r['wait']+(timing-r['thinking'] if r.get('thinking') else 0)
    out=dict(id=num(r['id']),parent=num(r['parent']) if r['parent'] else None,at=num(r['at']) if r['parent'] else None,
             step=num(r['step']),start=num(r['start']),wall=round(num(max(timing-r['start'],0))),
             wait=round(num(wait)),stage=key(r['stage'],STAGES+['check']),state=key(r['state'],STATES))
    for field,allowed in [('support',('left','right','both','arms','lost','check')),('path',('late','early'))]:
        if r.get(field) in allowed:out[field]=r[field]
    out['flag']=key(r['flag'],ISSUES+['blocked','slot']) if r.get('flag') else None
    return out


def recent(path):
    """Read complete records only. A writer may still be appending the last one."""
    if not path.is_file():
        return []
    with path.open('rb') as f:
        length = f.seek(0, os.SEEK_END)
        f.seek(max(0, length - 65536))
        if length > 65536:
            f.readline()
        return [json.loads(line) for line in f if line.endswith(b'\n')]

def controller_task(phase):
    if not phase.get('active'):return
    name=phase.get('phase')
    if name in ('turn','turn_roll','carry_arc'):return 'rotate_carry'
    if name in ('face_in','presentation','low_presentation','trajectory_present',
                'parallel_spread','paired_lower'):return 'present'
    if name in ('recovery_view','recheck','measured_pause'):return 'recheck'
    if name=='test' and phase.get('stage') in ('enter','wrists'):return 'retain'
    if (phase.get('tests') or {}).get('left'):
        if name=='trajectory_spread':return 'spread'
        if name in ('trajectory_pivot','trajectory_cross','trajectory_lower'):return 'feed'

def activity(folder, row):
    """Emit one categorical attempt from sent commands, never model or camera data."""
    try:
        decisions = recent(folder/'decisions.jsonl')
        decision = next((d for d in reversed(decisions) if d['at'] <= row['step']
                         and not d.get('close_run')), {})
        at = decision.get('at', 0)
        held = False
        for record in reversed(recent(folder/'commands.jsonl')):
            if record['step'] > row['step'] or record['action'] is None:
                continue
            if record['step'] < at or record['stage'] != row['stage']:
                break
            if record.get('flag') == 'blocked':
                return 'protect'
            a = np.asarray(record['action'], dtype=float)
            if a.shape != (2,9) or not np.isfinite(a).all() or np.max(np.abs(a)) > 1:
                return None
            if not a.any():
                held = True
                continue
            grip = a[:,8]
            if (grip < 0).any() and (grip > 0).any():
                return 'switch'
            if (grip < 0).any():
                return 'open'
            if (grip > 0).any() and not a[:,:8].any():
                return 'grip'
            if ultra_ab() and decision.get('use_pickup_transport'):
                phase=next((p for p in reversed(recent(folder/'controller.jsonl'))
                            if p['at']<=record['step']),{})
                task=controller_task(phase)
                if task:return task
            if row['stage']=='enter' and decision.get('use_pickup_transport'):
                # The next planned rise can already be logged while the last
                # sent action still tracks the low sweep. Tiny servo corrections
                # are not a lift. Show the existing fingertip-entry goal.
                phase=next((p for p in reversed(recent(folder/'controller.jsonl'))
                            if p['at']<=record['step']),{})
                if phase.get('active') and phase.get('phase') in ('trajectory_under','trajectory_pocket'):
                    return None
            lift, roll = a[:,3], a[:,7]
            if (roll[0]*roll[1] < 0):
                if np.all(lift < 0): return 'roll_down'
                if np.all(lift > 0): return 'roll_up'
                return 'counter'
            if lift[0]*lift[1] < 0: return 'tilt'
            if np.all(lift > 0): return 'up'
            if np.all(lift < 0): return 'down'
            if np.any(a[:,5:8]): return 'angle'
            if np.any(lift): return 'height'
            if np.any(a[:,4]): return 'reach'
            if np.any(a[:,2]): return 'turn'
            if np.any(a[:,:2]): return 'base'
        return 'hold' if held else None
    except (OSError, ValueError, TypeError, IndexError, KeyError, OverflowError):
        return None

def apply_dispute(job,launch,row):
    # Keep the recorded command, score and media. Never re-publish disputed support.
    from .experience import dispute_step
    since=dispute_step(job,launch)
    if since is not None and row['step']>=since:
        row.update(support='check',flag='unclear')
        if 'unclear' not in row['issues']:row['issues'].append('unclear')

def display_parent(job, launch, row):
    # Expose only the lane of a verified shared origin, never the source payload.
    src=launch.get('source') or {}
    if src.get('parent_lane') in ('A','B') and src['parent_lane']!=launch.get('lane'):
        from . import cross_origin
        if (row.get('parent')==src.get('id') and row.get('at')==src.get('at')
                and cross_origin.parent(job,launch)):
            row['parent_lane']=src['parent_lane']

def completed(job,api,lane=None):
    r=read(job/'end.json')
    c=read(job/'closed.json')
    if int(job.name)!=r['id']:raise ValueError('ID')
    row=status(r,r['end'])
    if ultra_ab():
        launch=check_launch(job,dict(row,lane=lane))
        source=launch.get('source') or {}
        if (r['run']!=launch['run'] or row['parent']!=source.get('id')
                or row['at']!=source.get('at')):
            raise ValueError('Mismatched completed episode')
        display_parent(job,launch,row)
        row['path']=key(launch.get('route',ROUTES[lane]),ROUTES.values())
    row.update(state='closed',end=num(r['end']),review=round(num(c['finished']-r['end'])),saved=len(read(job/'checkpoints.json')),
          issues=[key(i,ISSUES+['fault','slot']) for i in c['issues']],change=key(c['change'],CHANGE) if c['change'] else None,
          chapters=[[num(i),key(s,STAGES+['check'])] for i,s in read(job/'chapters.json')],
          points=None,success=False,media=None)
    if ultra_ab():
        apply_dispute(job,launch,row)
        interrupted=read(job/'interrupted.json',{})
        if (interrupted.get('type')=='user_stop' and interrupted.get('run')==r['run']
                and interrupted.get('at')==row['step']):
            row.update(state='stopped')
    row['task']=activity(job,row)
    if not c.get('release'):return row
    # Fail closed if provenance, review or the file changed after verification.
    v=read(job/'verified.json')
    if ultra_ab():
        if ((job/'quarantine.json').exists() or not v.get('closed_valid')
                or v.get('sample_count')!=r['step']+1 or
                any(v.get(name)!=sha(job/file) for name,file in (
                    ('launch','launch.json'),('decisions','decisions.jsonl'),('commands','commands.jsonl')))):
            raise ValueError('Unverified A/B run')
        accepted=verified_ultra(job/'ultra')
    else:
        accepted=read(job/'ultra'/'accepted.json')
    dst=job/'ultra'/accepted['attempt']
    video=job/'episode.mp4'
    if (v['run']!=r['run'] or v['steps']!=r['step'] or not v['valid'] or
        v['trace']!=c['trace'] or c['video']!=sha(video) or video.is_symlink() or
        c['review']!=accepted['sha'] or sha(dst/'response.json')!=accepted['sha'] or
        read(dst/'receipt.json')['status']!='verified' or accepted['effort']!='ultra' or
        not read(dst/'response.json')['reviewable']):
        raise ValueError('Unverified closed run')
    path='media/'+c['video']+'.mp4'
    sent=WEB/scoped(c['video']+'.json')
    if not sent.exists():
        sent.parent.mkdir(parents=True,exist_ok=True)
        api.batch_bucket_files(DEST,add=[(video,scoped(path))])
        write(sent,dict(done=True))
    row.update(media=path,points=None if row['parent'] else num(v['raw_points']),
               success=bool(not row['parent'] and v['success']))
    return row

def preparation(folder,live):
    # Static public labels only. Do not expose provenance, plans, hardware or free text.
    if ultra_ab():
        launch=check_launch(folder,live)
        display_parent(folder,launch,live)
        live['path']=key(launch.get('route',ROUTES[live['lane']]),ROUTES.values())
    else:
        launch=read(folder/'launch.json',{})
    live['task']=activity(folder,live)
    if (ultra_ab() or launch.get('plan') in ('07','08')) and launch.get('lane')==live.get('lane'):
        live['experience']=bool(launch.get('experience_sha'))
    # Only boolean evidence is allowed through from the startup log.
    path=folder/'sim.log'
    text=path.read_bytes()[:2000000] if path.exists() else b''
    live['physics']=all(x in text for x in (b'[Cloth/human friction] static=dynamic=0.5',
        b'[Gripper/cloth friction] coefficient=0.5',b'[Table/cloth friction] coefficient=0.5'))
    live['camera']=(folder/'now-0.png').exists()
    live['model']=(operator_ready(folder,live['step']) if ultra_ab() else
                   any((folder/'max').glob('0000000-*/accepted.json')))
    slots=read(folder/'checkpoints.json',[])
    live['saved']=len(slots)
    if live['state']=='boot' and live['physics']:live['state']='settle'
    if live['state']=='run' and live['lag']>120:live['state']='delayed'
    if live['state'] in ['review','export','learn']:
        live['post']=int(max(0,time.time()-read(folder/'end.json',{'end':time.time()})['end']))


def cover(movie,at):
    """Tiny overview from the approved video. Never read a raw observation here."""
    return subprocess.check_output([
        'ffmpeg','-nostdin','-loglevel','error','-threads','1','-ss',str(at/20),'-i',str(movie),
        '-map','0:v:0','-frames:v','1','-vf','crop=512:384:0:54,scale=240:180',
        '-map_metadata','-1','-c:v','mjpeg','-q:v','4','-f','image2pipe','-'],timeout=25)


def add_cover(job,row,api):
    # Only called after completed() has checked the run, review and media hash.
    if not row['media']:return
    digest=Path(row['media']).stem
    marker=WEB/scoped(digest+'.cover.json')
    asset='media/'+digest+'.jpg'
    if not marker.exists():
        try:
            jpeg=cover(job/'episode.mp4',int(.8*row['step']))
            if not jpeg.startswith(b'\xff\xd8'):return
            api.batch_bucket_files(DEST,add=[(jpeg,scoped(asset))])
            write(marker,dict(done=True))
        except Exception:
            traceback.print_exc()
            return
    row['cover']=asset


def past_rows(archive):
    """Read only explicitly listed, separately checked historical recordings.

    A stop or a preview alone never releases a clip. The local index stores
    references to previously published assets, not paths to private files.
    """
    result=[]
    seen=set()
    for item in archive:
        v=item.get('listed')
        if not v:continue
        lane=key(item['lane'],LANES)
        ident=(lane,num(item['id']),num(item['start']))
        if ident in seen:continue
        seen.add(ident)
        digest=v['video']
        if not re.fullmatch('[a-f0-9]{64}',digest):raise ValueError('Bad listed media')
        if v['frames']!=v['step']+1 or v['step']<=0:raise ValueError('Incomplete recording')
        chapters=[[num(i),key(s,STAGES+['check'])] for i,s in v['chapters']]
        if not chapters or any(k>v['step'] for k,_ in chapters):raise ValueError('Bad chapters')
        result.append(dict(lane=lane,id=item['id'],start=item['start'],parent=None,at=None,
                     state='stopped',stage=chapters[-1][1],step=num(v['step']),
                     end=num(v['end']),wall=num(v['wall']),wait=num(v['wait']),saved=num(v['saved']),
                     route=key(v['route'],('parallel','spread')),chapters=chapters,
                     points=num(v['points']),success=False,issues=[],change=None,
                     media='media/'+digest+'.mp4',cover='media/'+digest+'.jpg'))
    return result


def gallery_data(now,active,closed,listed):
    # Keep the two public archives when the live publisher starts again.
    if ultra_ab():
        active=[r for r in active if r['lane'] in ROUTES]
        closed=[r for r in closed if r['lane'] in ROUTES]
        listed=[]
    rows=sorted([*closed,*listed],key=lambda r:(-r['end'],r['lane']))
    recorded={(r['lane'],r['id'],r['start']) for r in rows}
    running=[r for r in active if (r['lane'],r['id'],r['start']) not in recorded]
    out=dict(updated=int(now),live=running[0] if running else None,active=running,rows=rows)
    if ultra_ab():out['series']=SERIES
    if not running and (rows or ultra_ab()):out['waiting']=True
    return out


def is_archived(archive,lane,record):
    # A run number may be reused by a fresh series. Match the start as well.
    return (lane,record['id'],record['start']) in archive


def run():
    handle=(WEB/'lock').open('a')
    fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
    (WEB/'pid').write_text(str(os.getpid()))
    api=HfApi()
    archive_records=[] if ultra_ab() else read(WEB/'archived.json',[])
    archive={(x['lane'],x['id'],x['start']) for x in archive_records}
    listed=past_rows(archive_records)
    rows={}
    previews=Previews()
    while not (WEB/'STOP').exists():
        try:
            active=[]
            now=time.time()
            for lane,base in directories(BASE).items():
                if ultra_ab() and lane not in ROUTES:continue
                for item in sorted((base/'runs').glob('*/closed.json')):
                    j=item.parent
                    uid=(lane,j.name)
                    if uid in rows and ultra_ab() and (j/'dispute.json').exists():
                        apply_dispute(j,read(j/'launch.json'),rows[uid])
                    if uid not in rows:
                        try:
                            if archive and is_archived(archive,lane,read(j/'end.json')):continue
                            itemrow=dict(completed(j,api,lane),lane=lane)
                            add_cover(j,itemrow,api)
                            rows[uid]=itemrow
                        except Exception:traceback.print_exc()
                raw=read(base/'now.json',{})
                if not raw or is_archived(archive,lane,raw):continue
                live=dict(status(raw,now),lane=lane)
                if live['state']!='stopped':
                    try:os.kill(int((base/'pid').read_text()),0)
                    except (ProcessLookupError,FileNotFoundError):live['state']='fault'
                    if (live['state'] in ['boot','run','think','consult'] and
                        now-(base/'heartbeat').stat().st_mtime>100):live['state']='fault'
                live['lag']=int(max(0,now-raw['changed']))
                current=base/'runs'/f"{live['id']:06d}"
                try:preparation(current,live)
                except (KeyError,OSError,ValueError,TypeError):
                    traceback.print_exc()
                    continue
                if ((lane,current.name) not in rows and live['state'] not in ('boot','settle','fault','stopped')
                        and not (current/'quarantine.json').exists() and not (current/'closed.json').exists()):
                    previews.attach(current,live,api)
                active.append(live)
            data=gallery_data(now,active,rows.values(),listed)
            if archive and not active:data['waiting']=True
            api.batch_bucket_files(DEST,add=[(compact(data).encode(),scoped('gallery.json'))])
            write(WEB/'public.json',data)
            print(time.ctime(),[(r['lane'],r['id'],r['step'],r['state']) for r in active],len(rows),flush=True)
            if ultra_ab():
                if (all((p/'STOP').exists() for p in directories(BASE).values()) and
                        all(r['state']=='stopped' for r in data['active'])):break
            else:
                if active and all(r['state']=='stopped' for r in active):break
                if data.get('waiting') and all((p/'STOP').exists() for p in directories(BASE).values() if (p/'now.json').exists()):break
        except Exception:traceback.print_exc()
        time.sleep(30)
if __name__=='__main__':run()
