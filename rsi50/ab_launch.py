"""Start or inspect the isolated A/B services on this server."""
from pathlib import Path
import fcntl,json,os,subprocess,sys,hashlib
from .layout import HOME,AB,directories,SERIES
SERVICES={'A':('runner','A'),'B':('runner','B'),'web':('publish','A'),'learning':('ab_learning','A')}
PACKAGE=Path(__file__).resolve().parents[1]
PACKAGES=(HOME/'code',HOME/'code-a10',HOME/'code-web10',HOME/'code-ab11',HOME/'code-v13',HOME/'code-v14',HOME/'code-v15',HOME/'code-v16',HOME/'code-v17',HOME/'code-v18',HOME/'code-v19',HOME/'code-v20',HOME/'code-v21',HOME/'code-v22',HOME/'code-v23',HOME/'code-v23b',HOME/'code-v24',HOME/'code-v25',HOME/'code-v26',HOME/'code-v27',HOME/'code-v28',HOME/'code-v29',HOME/'code-v30',HOME/'code-v31',HOME/'code-v32',HOME/'code-v33',HOME/'code-v34',HOME/'code-v35',HOME/'code-v36',HOME/'code-v37')
def check():
    if not AB or PACKAGE not in PACKAGES:raise RuntimeError('Use the sealed A/B package with PHYRC_ULTRA_AB=1')
    ready=json.loads((PACKAGE/'READY').read_text())
    assert ready['series']==SERIES
    for name,h in ready['sha'].items():
        if hashlib.sha256((PACKAGE/name).read_bytes()).hexdigest()!=h:raise ValueError('Package changed: '+name)

def dirs(name):
    return directories()[name] if name in directories() else HOME/name

def running(n):
    pid=dirs(n)/'pid'
    if not pid.is_file():return False
    process=Path('/proc')/pid.read_text().strip()
    try:
        return (process/'cwd').resolve() in PACKAGES and ('rsi50.'+SERVICES[n][0]).encode() in (process/'cmdline').read_bytes().split(b'\0')
    except OSError:return False

def operate(action,names):
    check()
    if not names or not set(names)<=SERVICES.keys():raise ValueError(names)
    if PACKAGE==HOME/'code-v36' and action!='status':
        if list(names)!=['B']:raise ValueError('B-only deployment')
    elif PACKAGE in (HOME/'code-v35',HOME/'code-v37') and action!='status':
        if list(names) not in (['A'],['B']):raise ValueError('One experiment lane at a time')
    elif PACKAGE==HOME/'code-v34' and action!='status':
        if list(names)!=['B']:raise ValueError('B-only deployment')
    elif PACKAGE==HOME/'code-v33' and action!='status':
        if list(names)!=['A']:raise ValueError('A-only deployment')
    elif PACKAGE==HOME/'code-v32' and action!='status':
        if list(names)!=['B']:raise ValueError('B-only deployment')
    elif action!='status' and PACKAGE not in (HOME/'code',HOME/'code-ab11',HOME/'code-v13',HOME/'code-v14',HOME/'code-v15',HOME/'code-v16',HOME/'code-v17',HOME/'code-v18',HOME/'code-v19',HOME/'code-v20',HOME/'code-v21',HOME/'code-v22',HOME/'code-v23',HOME/'code-v23b',HOME/'code-v24',HOME/'code-v25',HOME/'code-v26',HOME/'code-v27',HOME/'code-v28',HOME/'code-v29',HOME/'code-v30',HOME/'code-v31'):
        target='A' if PACKAGE==HOME/'code-a10' else 'web'
        if set(names)!={target}:raise ValueError('Incorrect deployment target')
    with (HOME/'services.lock').open('a')as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        for n in names:
            mod,lane=SERVICES[n];base=dirs(n)
            if action=='status':
                print(n,running(n),(base/'now.json').read_text() if (base/'now.json').exists() else '')
                continue
            if action=='stop':
                (base/'STOP').touch()
                continue
            if action!='start':raise ValueError(action)
            if (base/'STOP').exists():raise RuntimeError(f'{n} explicitly stopped')
            if running(n):
                print(n,'already running')
                continue
            code=PACKAGE
            env={k:os.environ[k] for k in ('HOME','PATH','CODEX_HOME','HF_HOME')if k in os.environ}
            env.update(PHYRC_ULTRA_AB='1',PHYRC_WRIST_PLAN='08',PHYRC_STRATEGY='09',PHYRC_LANE=lane,
                       PYTHONPATH=str(code),OPENBLAS_NUM_THREADS='1',PYTHONDONTWRITEBYTECODE='1',
                       HF_HUB_DISABLE_PROGRESS_BARS='1')
            with (base/(mod+'.log')).open('ab')as out:
                proc=subprocess.Popen([sys.executable,'-u','-m','rsi50.'+mod],cwd=code,env=env,
                    stdin=subprocess.DEVNULL,stdout=out,stderr=subprocess.STDOUT,start_new_session=True,
                    close_fds=True,umask=0o077)
            print(n,proc.pid,flush=True)

if __name__=='__main__':operate(sys.argv[1],sys.argv[2:] or list(SERVICES))
