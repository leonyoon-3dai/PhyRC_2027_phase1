"""Trusted CP3 reset experiment. Run via wrist_branch, outside the evaluation lane.

The simulator owns slots. Only public observations leave it through the port.
An actor can supply bounded action rows, never slot bytes or paths.
"""
import json
import os
from pathlib import Path
import sys
import time

import numpy as np


def validate(reply, step, limit, mode, minimum=1800):
    if type(reply) is not dict or type(reply.get('step')) is not int or reply['step'] != step:
        raise ValueError("Wrong step")
    if set(reply) == {'step','stop'}:
        allowed = ('save','miss') if mode == 'capture' else ('rejected','complete')
        if reply['stop'] not in allowed:
            raise ValueError("Unexpected end state")
        if reply['stop']=='save' and not step or reply['stop']=='complete' and step<minimum:
            raise ValueError("Premature stop")
        return None
    if set(reply) != {'step','rows'}:
        raise ValueError("Unexpected dispatch")
    rows=reply['rows']
    if (type(rows) is not list or not 1<=len(rows)<=80 or
            any(type(pair) is not list or len(pair)!=2 or
                any(type(row) is not list or len(row)!=9 or any(
                    type(x) not in (int,float) or not -1<=x<=1 for x in row)
                    for row in pair) for pair in rows)):
        raise ValueError("Expected bounded numeric action rows")
    a=np.array(rows, np.float32)
    if (a.ndim != 3 or a.shape[1:]!=(2,9) or not 1<=len(a)<=80 or step+len(a)>limit
            or not np.isfinite(a).all() or np.max(abs(a))>1):
        raise ValueError("Unexpected action block")
    return a


def run_trial(env, meta, result, port, slot, recorder, *, session=None):
    from PIL import Image
    path=result/'rgbd.hdf5'
    limit=meta['limit']
    photos=result/'frames'
    photos.mkdir(parents=True, exist_ok=False)
    trace=recorder.rgbd_file(path,limit)
    started=time.monotonic()
    before=None
    step=0
    try:
        obs,_=env.reset(seed=18207)
        if session is not None:
            # Keep the official measurements inside the simulator. The port
            # transmits the same public observations as in an unscored run.
            context = {k: meta[k] for k in ("variant", "capture", "parent", "resume", "prefix_steps")}
            session.start(dict(context, run=result.parent.name, source_commit=slot.CP3,
                               purpose="restored_sleeve_diagnostic", leaderboard_eligible=False))
        while True:
            recorder.record_boundary(trace,step,obs,before)
            if step%4==0:
                Image.fromarray(np.concatenate(obs['rgb'],axis=1)).save(photos/f'{step:04}.jpg',quality=92)
            if step==0 or i==len(block)-1:
                reply=port.request(obs,step)
                minimum = 1800
                if meta.get('focus_steps') == 1200:
                    minimum = 600 if meta.get('variant') in ('band-left', 'band-right', 'lift-left', 'lift-right') else 1200
                block=validate(reply,step,limit,meta['mode'],minimum)
                if block is None:
                    if reply['stop']=='save':
                        slot.save_slot(env,result.parent/'slot',step=step,parent=meta['parent'],
                                       observation_sha256=slot.obs_hash(obs))
                    break
                i=0
            else:
                port.sample(obs,step)
                i+=1
            before=block[i]
            obs,_,done,truncated,_=env.step(before)
            step+=1
            if session is not None and not session.active:
                raise RuntimeError("Sleeve measurement failed")
            if done or truncated:
                raise RuntimeError("Unexpected branch termination")
            if step%100==0:
                print('Wrist progress',step,'elapsed',round(time.monotonic()-started,1),flush=True)
        if trace.attrs['n_actions'] != step or trace.attrs['n_obs'] != step+1:
            raise ValueError("Incomplete branch")
        for key in list(trace):
            size=step if key=='actions' else step+1
            if trace[key].chunks:
                trace[key].resize(size,axis=0)
            else:
                data=trace[key][:size]
                del trace[key]
                trace.create_dataset(key,data=data)
        if session is not None:
            report = session.finish(reason="development_sleeve_"+reply["stop"])
            if not report["valid"] and not (step == 0 and reply["stop"] == "rejected"):
                raise ValueError("Incomplete diagnostic")
        trace.attrs.update(complete=True,capacity=limit,branch=True)
        report=dict(status=reply['stop'],steps=step,sim_s=step/20,elapsed_s=time.monotonic()-started,
                    observation_sha256=slot.obs_hash(obs))
    finally:
        try:
            if session is not None and session.active:
                session.finish(reason="development_sleeve_aborted", valid=False, take_final=False)
        finally:
            trace.close()
    with (result/'completion.json').open('x') as f:
        json.dump(report,f,allow_nan=False)


def main():
    here=Path(__file__).resolve().parent
    sys.path[:0]=[str(here),str(here/'bundle'),'/project/src/PhyRC_Sim','/scripts']
    os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1")
    from policy_cli import install_failure_handler
    install_failure_handler()
    import wrist_slot as slot
    import v9_port, pilot
    from Policy.environment import DressingEnv
    from Env_Config.Randomization import spawn_randomization_enabled
    if (not spawn_randomization_enabled() or os.environ['PHYRC_SOURCE_DIRTY']!='0'
            or os.environ['PHYRC_SOURCE_COMMIT']!=slot.CP3):
        raise ValueError("Requires clean official CP3")
    run=Path('/output/wrist-branches')/here.name
    meta=json.loads((here/'setup.json').read_bytes())
    path=None
    if meta['mode']=='advance':
        if (not isinstance(meta['capture'],str) or not meta['capture']
                or Path(meta['capture']).name != meta['capture'] or meta['capture']=='..'):
            raise ValueError("Unexpected slot path")
        path=run.parent/meta['capture']/'slot'/'slot_wrist.npz'
        slot.verify_slot(path,parent=meta['parent'])
        if pilot.sha256(path.parent/'receipt.json')!=meta['receipt_sha256']:
            raise ValueError("Capture identity mismatch")
    elif meta['mode']!='capture':
        raise ValueError("Unexpected branch mode")
    class Port:
        sample=staticmethod(v9_port.sample)

        @staticmethod
        def request(obs,step):
            return v9_port.exchange(v9_port.directory(),obs,step)
    env=DressingEnv(profile='actor_rgbd',initial_slot=path,max_episode_steps=meta['limit']+1)
    try:
        session = None
        if meta.get("focus_steps") == 1200:
            from Policy.evaluation_live import EvaluationSession
            session = EvaluationSession.for_policy(env, run/"result"/"episodes")
        run_trial(env,meta,run/'result',Port,slot,pilot,session=session)
    finally:
        env.close()


if __name__=='__main__':
    main()
