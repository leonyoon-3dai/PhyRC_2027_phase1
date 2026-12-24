"""Use an isolated runner lock to verify rollover after the old reviewer writes next.json."""
from . import transition as h
from pathlib import Path
import os,threading,time,fcntl
import pytest

@pytest.mark.parametrize('manual',[True,False])
def test_transition_waits_for_closed_plan(tmp_path,manual):
    base=tmp_path/'instance'
    job=base/'runs/000006'
    (job/'ultra').mkdir(parents=True)
    archive=tmp_path/'handoff'
    archive.mkdir()
    pid=os.getpid()
    (base/'pid').write_text(str(pid))
    h.write(job/'launch.json',dict(lane=h.LANE,run='x',start=1))
    h.write(job/'verified.json',dict(run='x',closed_valid=True,launch=h.sha(job/'launch.json')))
    h.write(job/'end.json',dict(run='x'))
    h.write(job/'ultra/accepted.json',dict(effort='ultra'))
    for s in ('boot','think','run','consult','retry','review','learn','closed','stopped'):
        assert not h.eligible(base,dict(state=s,id=6,start=1),job)
    h.write(base/'now.json',dict(state='export',id=6,start=1))
    h.write(base/'next.json',dict(path='old'))
    launched=[]
    def start(name,lane):
        assert not (base/'STOP').exists()
        assert h.read(job/'closed.json')['release']
        assert h.read(base/'next.json')['path']=='next'
        launched.append((name,lane))
        return 2
    result=[]
    def run():
        result.append(h.replace_after_export(base,h.LANE,pid,Path.cwd().resolve(),archive,start))
    with (base/'control.lock').open('a')as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        thread=threading.Thread(target=run,daemon=True)
        thread.start()
        for _ in range(200):
            if (base/'transition-08.json').exists():break
            time.sleep(.01)
        assert (base/'STOP').exists() and not launched
        if manual:
            os.utime(base/'STOP',ns=(10000,10000))
        h.write(base/'next.json',dict(path='next'))
        h.write(job/'closed.json',dict(release=True))
        h.write(base/'now.json',dict(state='stopped',id=6))
    thread.join(5)
    assert result==[True]
    assert (base/'STOP').exists()==manual
    assert launched==([] if manual else [('runner',h.LANE)])
    if not manual:assert h.read(archive/'next.json')=={'path':'next'}
