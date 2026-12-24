"""Private local index of verified reviews. No writes to the experiment directory."""
from collections import Counter
import argparse, fcntl, os, time
from pathlib import Path
from . import experience as exp
from .common import HOME, read
from .runner import IMAGE, wrist_slot

def signature(home):
    # Check local metadata only between closures. A modified or quarantined source
    # invalidates the entire index. Do not consult a running job's partial files.
    files=[exp.CARDS]
    for root in exp.directories(home).values():
        for closed in sorted((root/'runs').glob('*/closed.json')):
            j=closed.parent
            files.extend(j/name for name in ('closed.json','verified.json','launch.json','end.json',
                'commands.jsonl','decisions.jsonl','probe.json','restored.json','quarantine.json',
                'error.json','ultra/accepted.json'))
            for kind in ('prompt.txt','response.json','receipt.json'):
                files.extend(sorted((j/'ultra').glob('*/'+kind)))
    result=[]
    for p in files:
        try:
            st=p.stat()
            result.append((str(p),st.st_size,st.st_mtime_ns,st.st_ino))
        except FileNotFoundError:pass
    return result

def refresh(home,dest,scope):
    if dest.resolve().is_relative_to(home.resolve()):
        raise ValueError('index must be outside experiment')
    snap=exp.snapshot(home,scope)
    current=dest/'current.json'
    cases=snap['book']['cases']
    evidence=exp.discoveries(snap)
    summary=dict(transitions=len(evidence['transitions']),version=snap['sha'],records=len(cases),independent_roots=len(set(x['family'] for x in cases)),
        restore_only=[x['id'] for x in cases if x['kind']=='restore_only'],excluded=snap['excluded'],
        observations=dict(Counter(ev['outcome'] for x in cases for ev in x['events'])),
        candidates=[x['id'] for x in cases if x['kind']=='candidate'],controller_scope='per-run pinned snapshots', writer='read-only observer')
    if read(dest/'discoveries.json',{})!=evidence:exp.store(dest/'discoveries.json',evidence)
    if read(current,{})!=snap:exp.store(current,snap)
    if read(dest/'summary.json',{})!=summary:exp.store(dest/'summary.json',summary)
    return summary

def main(dest,watch):
    if dest.resolve().is_relative_to(HOME.resolve()):raise ValueError('unsafe destination')
    dest.mkdir(parents=True,exist_ok=True)
    lock=(dest/'catalog.lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    scope=[wrist_slot.CP3,IMAGE,.5,18207]
    prev=None
    while True:
        try:
            sig=signature(HOME)
            if sig!=prev:
                result=refresh(HOME,dest,scope)
                print(time.strftime('%FT%TZ',time.gmtime()),result,flush=True)
                prev=sig
        except OSError as err:
            if not watch:raise
            print(type(err).__name__,flush=True)
        if not watch or (dest/'STOP').is_file():break
        time.sleep(15)  # metadata polling only; no control clock, calls or simulation
if __name__=='__main__':
    os.umask(0o077)
    cli=argparse.ArgumentParser()
    cli.add_argument('directory',type=Path)
    cli.add_argument('--watch',action='store_true')
    args=cli.parse_args()
    main(args.directory,args.watch)
