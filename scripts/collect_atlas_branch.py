"""Replay the authorized original prefix in the live scene before opening its new operator episode."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0,'/project')
sys.path.insert(0,'/project/src/PhyRC_Sim')


def replay(env, obs, actions, folder):
    from participant.collection.segment_frames import write_boundary
    dest=folder/'prefix-frames'
    dest.mkdir(exist_ok=True)
    def announce(step,obs):
        write_boundary(dest,obs,step)
        tmp=folder/'prefix-progress.tmp'
        tmp.write_text(json.dumps(dict(step=step,target=len(actions),simulation_time_s=float(obs['simulation_time_s']),
            frame=f'prefix-frames/{step:06d}.jpg')))
        tmp.replace(folder/'prefix-progress.json')
    announce(0,obs)
    for step,action in enumerate(actions,1):
        if (folder/'stop-prefix').exists():
            raise RuntimeError('campaign drain requested during original action replay')
        obs,_,terminated,truncated,_=env.step(action)
        if terminated or truncated:
            raise RuntimeError('Source prefix ended before its branch boundary')
        if not np.array_equal(np.asarray(obs['previous_action']).reshape(2,9),action):
            raise ValueError('Source prefix physics acknowledged a different action')
        if step%5==0 or step in (232,237,len(actions)):
            announce(step,obs)
    return obs


def main():
    parser=argparse.ArgumentParser(add_help=False)
    parser.add_argument('--branch-prefix-source',required=True,type=Path)
    parser.add_argument('--branch-prefix-folder',required=True,type=Path)
    args,rest=parser.parse_known_args()
    sys.argv[:]=[sys.argv[0],*rest]
    from Policy import environment
    import collect_operator
    source=json.loads(args.branch_prefix_source.read_bytes())
    actions=np.load(args.branch_prefix_folder/'prefix-actions.npy',allow_pickle=False)
    if (actions.dtype!=np.float32 or actions.shape!=(source['prefix_steps'],2,9)
            or hashlib.sha256(actions.tobytes()).hexdigest()!=source['prefix_action_sha256']
            or '--evaluate' in rest or '--initial-slot' in rest):
        raise ValueError('Invalid fresh source action prefix')
    class PrefixEnvironment(environment.DressingEnv):
        def reset(self,*,seed=None,options=None):
            if seed!=source['reset_seed']:
                raise ValueError('Source seed changed')
            initial,info=super().reset(seed=seed,options=options)
            return replay(self,initial,actions,args.branch_prefix_folder),info
    environment.DressingEnv=PrefixEnvironment
    collect_operator.main()


if __name__=='__main__':
    main()
