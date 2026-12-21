"""Trusted CP3 process. Rebuild by public actions from reset, never from a slot.

Only copied into the clean lane by neckline.worker. No control code runs here.
"""
import json
import os
from pathlib import Path
import sys


def main():
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here), str(here / 'bundle'), '/project/src/PhyRC_Sim', '/scripts']
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    from policy_cli import install_failure_handler
    install_failure_handler()
    import pilot
    import v9_port
    import wrist_sim
    import wrist_slot
    from Policy.environment import DressingEnv
    from Env_Config.Randomization import spawn_randomization_enabled

    if (not spawn_randomization_enabled() or os.environ['PHYRC_SOURCE_DIRTY'] != '0'
            or os.environ['PHYRC_SOURCE_COMMIT'] != wrist_slot.CP3):
        raise ValueError('Requires the clean CP3 development configuration')
    meta = json.loads((here / 'setup.json').read_bytes())
    result = Path('/output/wrist-branches') / here.name / 'result'

    class Port:
        # Keep the simulator on this exact observation during a Max decision.
        # v9_port.exchange times out at 475 s. The worker cancels at 400 s
        # and sets "failed", with no synthetic actions while a call is pending.
        @staticmethod
        def request(obs, step):
            port = v9_port.directory()
            if (port / 'failed').exists():
                raise RuntimeError('Host cancelled the current lane')
            return v9_port.exchange(port, obs, step)

        @staticmethod
        def sample(obs, step):
            # Non-requested boundaries occur only during the approach replay.
            # wrist_sim already records each of them in the private 20 Hz trace.
            pass

    env = DressingEnv(profile='actor_rgbd', max_episode_steps=meta['limit'] + 1)
    try:
        from Policy.evaluation_live import EvaluationSession
        session = EvaluationSession.for_policy(env, result / 'episodes')
        wrist_sim.run_trial(env, meta, result, Port, wrist_slot, pilot, session=session)
    finally:
        env.close()


if __name__ == '__main__':
    main()
