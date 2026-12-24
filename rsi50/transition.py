"""One-time reviewed episode handoff. Never interrupt a simulator or an Ultra consultation."""
from pathlib import Path
import fcntl,os,shutil,time,uuid
from . import launch
from .common import LANE,BASE,STOP,RUNS,read,write,sha

def target(old):
    if old.name in ('code-08','code-08.1') and (old.parent/'code-09/READY').is_file():return '09'
    return '08.1' if old.name=='code-08' else '08'

def eligible(base,current,job):
    """The old assessor publishes 'export' only after successful validation and review.
    That interval runs the encoder and writes the next plan; neither checks STOP.
    """
    if current.get('state')!='export' or current.get('id')!=int(job.name):return False
    if (base/'STOP').exists() or (job/'closed.json').exists():return False
    if (job/'quarantine.json').exists() or (job/'error.json').exists():return False
    if not all((job/x).is_file() for x in ['end.json','verified.json','ultra/accepted.json','launch.json']):return False
    v=read(job/'verified.json')
    m=read(job/'launch.json')
    a=read(job/'ultra/accepted.json')
    if m['run']!=v['run'] or read(job/'end.json')['run']!=m['run']:return False
    if v.get('closed_valid') is not True or v['launch']!=sha(job/'launch.json'):return False
    return a['effort']=='ultra' and m['lane']==LANE and m['start']==current['start']

def replace_after_export(base,lane,old_pid,old_code,archive,begin):
    """Use the existing runner's exclusive lock to wait for review and next.json."""
    stop=base/'STOP'
    note=base/('transition-'+target(old_code)+'.json')
    file=base/'now.json'
    marker=read(file)
    job=base/'runs'/f"{marker['id']:06d}"
    if not eligible(base,marker,job):return False
    if int((base/'pid').read_text())!=old_pid or Path(f'/proc/{old_pid}/cwd').resolve()!=old_code:return False
    if (base/'runs'/f"{marker['id']+1:06d}").exists():return False
    # Confirm export is still underway immediately before setting the latch.
    token=uuid.uuid4().hex
    tmp=archive/('export-'+token)
    tmp.write_text(token)
    marker2=read(file)
    if marker2!=marker or (job/'closed.json').exists() or (job/'episode.mp4').exists():return False
    try:os.link(tmp,stop)
    except FileExistsError:return False
    identity=stop.stat()
    write(note,dict(state='finishing_review',lane=lane,id=marker['id'],time=time.time()))
    with (base/'control.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        # Never clear a separate operator stop, even if it touched our marker.
        if not stop.exists() or not stop.samefile(tmp) or stop.stat().st_mtime_ns!=identity.st_mtime_ns:
            write(note,dict(state='operator_stop',lane=lane,time=time.time()))
            return True
        if int((base/'pid').read_text())!=old_pid:raise RuntimeError('runner identity changed')
        if read(file)['id']!=marker['id']:raise RuntimeError('unexpected job change')
        for src in [base/'next.json',file,job/'closed.json',job/'verified.json',job/'lesson.json',job/'end.json']:
            if src.is_file():shutil.copy2(src,archive/src.name)
        plan=sha(base/'next.json')
        # On a recoverable export failure the new runner retries the unfinished review.
        stop.unlink()
    if stop.exists():return True
    pid=begin('runner',lane)
    write(note,dict(state='launched',lane=lane,prior=marker['id'],next_sha=plan,pid=pid,time=time.time()))
    return True

def main():
    if LANE not in ('A','B','C'):raise ValueError('invalid lane')
    pid=int((BASE/'pid').read_text())
    old=Path(f'/proc/{pid}/cwd').resolve()
    version=target(old)
    root=BASE/('transition-'+version)
    root.mkdir(exist_ok=True)
    lock=(root/'lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    new=BASE/('code-'+version)
    if old not in [BASE/k for k in ('code-05','code-06','code-07','code-08','code-08.1')]:raise ValueError('unexpected source')
    if read(new/'READY')['plan']!='08':raise ValueError('unexpected target')
    status=BASE/('transition-'+version+'.json')
    if version in ('08.1','09') and read(new/'READY').get('revision')!=version:raise ValueError('revision mismatch')
    if not all(sha(new/k)==digest for k,digest in read(new/'READY')['files'].items()):
        raise ValueError('release mismatch')
    if Path(f'/proc/{pid}/cwd').resolve()!=old:raise ValueError('unexpected original runner')
    if STOP.exists():return
    write(status,dict(lane=LANE,state='queued',id=read(BASE/'now.json')['id'],
                      old_pid=pid,source=old.name,target=new.name,monitor=os.getpid(),time=time.time()))
    print('watching',LANE,pid,flush=True)
    while not (root/'cancel').exists():
        if STOP.exists() or int((BASE/'pid').read_text())!=pid or Path(f'/proc/{pid}/cwd').resolve()!=old:
            write(status,dict(lane=LANE,state='external_stop',time=time.time()))
            return
        state=read(BASE/'now.json')['state']
        if state=='export' and replace_after_export(BASE,LANE,pid,old,root,launch.launch):return
        time.sleep(.12 if state in ('review','learn','export') else 1.)
    write(status,dict(lane=LANE,state='cancelled',time=time.time()))
if __name__=='__main__':main()
