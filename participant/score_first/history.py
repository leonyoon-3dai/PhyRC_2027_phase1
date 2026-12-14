"""CPU reconstruction of the V9 controller's history from a closed public trace.

No simulator is started. Equal commands on the original observations say
nothing about the cloth state after loading a development slot.
"""
import argparse
from pathlib import Path

import h5py
import numpy as np

from participant.score_first import hands, policy, transfer
from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS, verify_rgbd


def reconstruct(result, stop, factory):
    """Return a fresh controller just BEFORE observation stop, or fail closed.

    Build a new instance to prevent leaking a partially reconstructed state
    into a live policy. No Python source is loaded from the supplied result.
    """
    trace = result / "rgbd.hdf5"
    with np.load(result / "actions.npz", allow_pickle=False) as archive:
        recorded = archive["actions"]
    if recorded.dtype != np.float32 or recorded.shape != (len(recorded), 2, 9):
        raise ValueError("Invalid recorded action contract")
    if type(stop) is not int or not 0 <= stop <= len(recorded):
        raise ValueError("Invalid reconstruction boundary")
    verify_rgbd(trace, recorded)
    agent = factory()
    agent.reset()
    with h5py.File(trace, "r") as data:
        for k in range(stop):
            # Some detectors check key membership before accessing the image.
            # Expose every public field, excluding future actions and metadata.
            obs = {key: data[key][k] for key in RGBD_FIELDS}
            action = np.asarray(agent(obs))
            if (action.dtype != np.float32 or action.shape != (2, 9)
                    or not np.isfinite(action).all() or (np.abs(action) > 1).any()
                    or not np.array_equal(action, recorded[k])):
                raise ValueError(f"Controller diverged at zero-based action {k}")
    return agent


def current():
    return transfer.Transfer(policy, hands.estimate_hands, entry="v9-wrist")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path, help="Closed private result/ directory")
    parser.add_argument("--stop", required=True, type=int, help="Number of actions to reconstruct")
    args = parser.parse_args()
    agent = reconstruct(args.result, args.stop, current)
    print(f"Matched {args.stop} actions on recorded observations. Next observation {agent.tick}.")
