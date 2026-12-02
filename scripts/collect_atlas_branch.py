"""Replay the authorized original prefix in the live scene before opening its new operator episode."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import traceback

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


def terminal_operator(base,folder):
    """Capture the live final boundary before the recorder closes, including a held or zero-action episode."""
    from participant.collection.checkpoint import save_checkpoint

    class TerminalOperator(base):
        def stop(self):
            # Paired branch controllers only request act or finish. On emergency close the stock collector
            # calls stop(); park the current scene so it can close without an extra unacknowledged action.
            return self.hold(self._hold_id or 'branch-terminal-close','paired branch shutdown')

        def finish_episode(self,reason='operator_finished'):
            if self._active:
                try:
                    env=self._env.env
                    if float(env.world.current_time)!=float(self._obs['simulation_time_s']):
                        raise RuntimeError('World advanced beyond the final observation')
                    key=f'terminal-{self._tick//12:06d}'
                    self.hold(self._hold_id or key,'capture final branch boundary')
                    save_checkpoint(env,self,folder/'rollout/checkpoints',key,
                                    run_id=folder.name,source_group=self._meta['source_group'])
                except Exception:
                    # Recorder closure and its original outcome must survive a snapshot/storage failure.
                    traceback.print_exc(file=sys.stderr)
            return super().finish_episode(reason)
    return TerminalOperator


def uncapped_environment(base):
    class UncappedEnvironment(base):
        def step(self,action):
            # Keep the stock environment's truncation boundary ahead of the next action.
            self.max_episode_steps=max(self.max_episode_steps,self._step_id+2)
            return super().step(action)
    return UncappedEnvironment


def main():
    parser=argparse.ArgumentParser(add_help=False)
    parser.add_argument('--branch-prefix-source',type=Path)
    parser.add_argument('--branch-prefix-folder',type=Path)
    parser.add_argument('--branch-terminal-folder',type=Path)
    parser.add_argument('--branch-uncapped',action='store_true')
    args,rest=parser.parse_known_args()
    sys.argv[:]=[sys.argv[0],*rest]
    from Policy import environment
    import collect_operator
    if args.branch_uncapped and not args.branch_terminal_folder:
        raise ValueError('Uncapped monitoring requires a branch terminal recorder')
    if args.branch_terminal_folder:
        from participant.collection import boundary
        folder=args.branch_terminal_folder
        if (folder.parent!=Path('/output/atlas-continuations') or not re.fullmatch(r'atlas-demo[0-9]{4}-a[0-9]{2}',folder.name)
                or Path(rest[rest.index('--output')+1])!=folder/'rollout' or '--evaluate' in rest):
            raise ValueError('Invalid branch terminal capture location')
        boundary.Operator=terminal_operator(boundary.Operator,folder)
    if args.branch_prefix_source:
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
    if args.branch_uncapped:
        environment.DressingEnv=uncapped_environment(environment.DressingEnv)
    collect_operator.main()


if __name__=='__main__':
    main()
