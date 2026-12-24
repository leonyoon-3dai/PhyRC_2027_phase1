"""Trusted CP3 bridge. The only data sent to the actor are public observations."""
from pathlib import Path
import json
import os
import re
import sys
import time


def record(path, pilot):
    import h5py
    file = h5py.File(path, 'x')
    file.attrs.update(complete=False, n_obs=0, n_actions=0, policy_hz=20)
    for key, (dtype, shape) in dict(pilot.RGBD_FIELDS, actions=('float32',(2,9))).items():
        opt = dict(chunks=(1,*shape), compression='lzf', shuffle=key=='depth') if len(shape)>2 else dict(chunks=(128,*shape))
        file.create_dataset(key, shape=(0,*shape), maxshape=(None,*shape), dtype=dtype, fletcher32=True, **opt)
    return file


def reply(port, obs, step, v9_port):
    frame = port/f'{step}.npz'
    v9_port.store(frame, obs)
    answer = frame.with_suffix('.json')
    while not answer.is_file():
        if (port/'failed').exists() or time.time()-(port/'heartbeat').stat().st_mtime>300:
            raise RuntimeError('Lost host')
        time.sleep(.005)
    msg = json.loads(answer.read_bytes())
    answer.unlink()
    if set(msg) != {'step','save','action'} or msg['step'] != step or type(msg['save']) is not bool:
        raise ValueError('Bad boundary')
    return msg


def main():
    os.umask(0o027)
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here), str(here/'bundle'), '/project/src/PhyRC_Sim', '/scripts']
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    from policy_cli import install_failure_handler
    install_failure_handler()
    import numpy as np
    import pilot, v9_port, wrist_slot as slot
    from Policy.environment import DressingEnv
    from Env_Config.Randomization import spawn_randomization_enabled
    from Policy.evaluation_live import EvaluationSession
    if (not spawn_randomization_enabled() or os.environ['PHYRC_SOURCE_DIRTY'] != '0'
            or os.environ['PHYRC_SOURCE_COMMIT'] != slot.CP3 or
            any(os.environ['STRETCH4_'+k+'_CONTACT_FRICTION'] != '0.5' for k in ('GRIPPER','HUMAN','TABLE'))):
        raise ValueError('Unexpected CP3 configuration')
    port = v9_port.directory()
    meta = json.loads((here/'setup.json').read_bytes())
    output = Path('/output/rsi50')/here.name
    result = output/'result'
    result.mkdir()
    src = meta['source']
    path = None
    if src:
        if not re.fullmatch('dev18207_[0-9a-f]{12}',src['run']) or type(src['at']) is not int or src['at'] < 1:
            raise ValueError('Parent identity')
        path = output.parent/src['run']/'slots'/str(src['at'])/'slot_wrist.npz'
        receipt = slot.verify_slot(path,parent=src['run'])
        if (receipt['step']!=src['at'] or receipt['observation_sha256']!=src['frame']
                or pilot.sha256(path.parent/'receipt.json')!=src['digest']):
            raise ValueError('Parent receipt mismatch')
    env = DressingEnv(profile='actor_rgbd', initial_slot=path, max_episode_steps=sys.maxsize)
    session = None
    try:
        obs,_ = env.reset(seed=18207)
        session = EvaluationSession.for_policy(env,result/'episodes')
        session.start(dict(run=here.name,source_commit=slot.CP3,mode='practice' if path else 'reset',
                           purpose='rsi50_development',leaderboard_eligible=False))
        step, before = 0, None
        with record(result/'rgbd.hdf5',pilot) as trace:
            while True:
                if step>=len(trace['actions']):
                    for key in trace:
                        trace[key].resize(step+128+int(key!='actions'),axis=0)
                pilot.record_boundary(trace,step,obs,before)
                msg = reply(port,obs,step,v9_port)
                if step and msg['save']:
                    try:
                        slotfile = slot.save_slot(env, output/'slots'/str(step), step=step,
                                     parent=here.name, observation_sha256=slot.obs_hash(obs))
                        slot.verify_slot(slotfile,parent=here.name)
                        print('Sealed',step,flush=True)
                    except Exception:
                        import traceback
                        traceback.print_exc()
                if msg['action'] is None:
                    break
                before = np.asarray(msg['action'],np.float32)
                if before.shape!=(2,9) or not np.isfinite(before).all() or np.max(abs(before))>1:
                    raise ValueError('Action out of bounds')
                obs,_,done,cut,_ = env.step(before)
                step += 1
                if done or cut or not session.active:
                    raise RuntimeError('Unexpected physics termination')
            report = session.finish(reason='rsi50_closed')
            for key in trace:
                trace[key].resize(step+int(key!='actions'),axis=0)
            trace.attrs.update(complete=True,branch=bool(src))
        with (result/'completion.json').open('x') as out:
            json.dump(dict(steps=step,run=here.name,final=slot.obs_hash(obs),valid=report['valid']),out)
    finally:
        try:
            if session and session.active:
                session.finish(reason='incomplete',valid=False,take_final=False)
        finally:
            env.close()


if __name__ == '__main__':
    main()
