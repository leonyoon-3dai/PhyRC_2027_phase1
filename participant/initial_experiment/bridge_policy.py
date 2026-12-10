"""CP3 policy adapter for the external Astra research controller."""

from pathlib import Path
import json
from time import monotonic, sleep

import numpy as np


class Policy:
    def __init__(self, mailbox):
        self.mailbox = mailbox
        self.step = 0
        self.remaining = 0

    def __call__(self, obs):
        if self.remaining == 0:
            stem = self.mailbox / f"{self.step:04d}"
            fields = ("joint_position", "fingertip_origin_distance", "gripper_close_command", "previous_action")
            with stem.with_suffix(".part").open("wb") as stream:
                np.savez(stream, rgb=obs["rgb"][:3], **{key: obs[key] for key in fields})
            stem.with_suffix(".part").replace(stem.with_suffix(".npz"))
            answer = stem.with_suffix(".json")
            deadline = monotonic() + 420
            while not answer.exists():
                failure = self.mailbox / "actor-error.json"
                if failure.is_file():
                    raise RuntimeError("Astra controller failed: " + json.loads(failure.read_bytes())["error"])
                if monotonic() >= deadline:
                    raise TimeoutError("Research actor did not return an action")
                sleep(0.1)
            response = json.loads(answer.read_bytes())
            self.action = np.asarray(response["action"], np.float32)
            self.remaining = response["steps"]
            if (self.action.shape != (2, 9) or not np.isfinite(self.action).all()
                    or np.abs(self.action).max() > 1 or type(self.remaining) is not int
                    or not 1 <= self.remaining <= 20):
                raise ValueError("Invalid research action")
        self.remaining -= 1
        self.step += 1
        return self.action.copy()


def load_policy(**unused):
    config = json.loads(Path(__file__).with_name("bridge.json").read_bytes())
    return Policy(Path(config["mailbox"]))
