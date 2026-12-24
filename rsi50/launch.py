"""Detach the requested service from the browser's terminal session."""
import sys,os,subprocess
from pathlib import Path
from .layout import instance,HOME
def launch(name,lane='A'):
    if name not in ('runner','publish'):raise ValueError(name)
    base=instance(lane)
    if name=='publish' and lane!='A':raise ValueError('One publisher only')
    code=base/'code'
    if name=='runner' and (base/'code-02/rsi50/supervisor.py').is_file():code=base/'code-02'
    plan03=name=='runner' and lane=='B' and (base/'code-03/rsi50/scoop.py').is_file()
    if plan03:code=base/'code-03'
    plan04=name=='runner' and lane=='A' and (base/'code-04/rsi50/direction.py').is_file()
    if plan04:code=base/'code-04'
    plan05=name=='runner' and (base/'code-05/rsi50/entry05.py').is_file() and (base/'code-05/s02-manifest.json').is_file()
    if plan05:code=base/'code-05'
    plan06=(name=='runner' and lane=='A' and (base/'code-06/rsi50/parallel05.py').is_file()
            and (base/'code-06/s02-manifest.json').is_file())
    if plan06:code=base/'code-06'
    if name=='publish' and (base/'web/code/rsi50/publish.py').is_file():code=base/'web/code'
    plan07=name=='runner' and (base/'code-07/READY').is_file()
    plan08=name=='runner' and (base/'code-08/READY').is_file()
    strategy09=plan08 and (base/'code-09/READY').is_file()
    if strategy09:code=base/'code-09'
    elif plan08 and (base/'code-08.1/READY').is_file():code=base/'code-08.1'
    elif plan08:code=base/'code-08'
    elif plan07:code=base/'code-07'
    elif lane=='C':raise ValueError('No validated C deployment')
    if name=='publish' and (HOME/'web/code-07/READY').is_file():code=HOME/'web/code-07'
    if name=='publish' and (HOME/'web/code-08/READY').is_file():code=HOME/'web/code-08'
    env={k:os.environ[k] for k in ('HOME','PATH','CODEX_HOME','HF_HOME') if k in os.environ}
    if strategy09:env['PHYRC_STRATEGY']='09'
    if plan08:env['PHYRC_WRIST_PLAN']='08'
    elif plan07:env['PHYRC_WRIST_PLAN']='07'
    elif plan06:env['PHYRC_WRIST_PLAN']='06'
    elif plan05:env['PHYRC_WRIST_PLAN']='05'
    elif plan03:env['PHYRC_B_PLAN']='03'
    elif plan04:env['PHYRC_A_PLAN']='04'
    env.update(PHYRC_LANE=lane,PYTHONPATH=str(code),OPENBLAS_NUM_THREADS='1',PYTHONDONTWRITEBYTECODE='1',HF_HUB_DISABLE_PROGRESS_BARS='1')
    with (base/(name+'.log')).open('ab') as f:
        p=subprocess.Popen([sys.executable,'-u','-m','rsi50.'+name],cwd=code,env=env,
                  stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,
                  start_new_session=True,close_fds=True,umask=0o077)
    print(p.pid,flush=True)
    return p.pid
if __name__=='__main__':launch(*sys.argv[1:])
