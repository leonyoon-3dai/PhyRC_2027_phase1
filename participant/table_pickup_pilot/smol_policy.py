"""Local CP3 policy adapter. The child owns the pinned Torch runtime in the same container."""

import os
import subprocess
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image


def observation(obs):
    if "rgb" in obs:
        views = np.asarray(obs["rgb"])[:3]
    else:
        views = np.stack(
            [obs[k + "_rgb"] for k in ("overview", "robot_0_wrist", "robot_1_wrist")]
        )
    if views.shape != (3, 256, 256, 3) or views.dtype != np.uint8:
        raise ValueError("Expected three 256x256 RGB views")
    images = np.stack(
        [
            np.asarray(
                Image.fromarray(view).resize((224, 224), Image.Resampling.BILINEAR)
            )
            for view in views
        ]
    )
    state = np.concatenate(
        [
            *(
                np.asarray(obs[k], np.float32).reshape(-1)
                for k in (
                    "joint_position",
                    "fingertip_origin_distance",
                    "gripper_close_command",
                )
            ),
            np.asarray(obs["previous_action"], np.float32).reshape(2, 9)[:, 8],
        ]
    )
    if state.shape != (32,) or not np.isfinite(state).all():
        raise ValueError("Expected finite public state32")
    return images, state


class SmolPolicy:
    def __init__(self, root, python=None, device="cuda"):
        env = {
            k: v
            for k, v in os.environ.items()
            if k
            not in (
                "PYTHONPATH",
                "PYTHONHOME",
                "LD_LIBRARY_PATH",
                "LD_PRELOAD",
                "VIRTUAL_ENV",
            )
        }
        env.update(
            LD_LIBRARY_PATH="/usr/local/nvidia/lib64:/usr/local/nvidia/lib",
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
            HF_HOME="/tmp/phyrc-smol-hf",
            OMP_NUM_THREADS="2",
            TOKENIZERS_PARALLELISM="false",
            PYTHONDONTWRITEBYTECODE="1",
        )
        self.child = subprocess.Popen(
            [
                str(python or "/opt/phyrc-smol/env/bin/python"),
                "-I",
                "-B",
                str(root / "smol_worker.py"),
                "--device",
                device,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=env,
            cwd=root,
            bufsize=1024 * 1024,
        )
        self.reply(1, b"L")
        self.pending = deque()

    def reply(self, size, expected=None):
        out = self.child.stdout.read(size)
        if len(out) != size or (expected is not None and out != expected):
            raise RuntimeError(
                f"SmolVLA worker protocol failed (status={self.child.poll()})"
            )
        return out

    def reset(self):
        self.pending.clear()
        self.child.stdin.write(b"R")
        self.child.stdin.flush()
        self.reply(1, b"R")

    def __call__(self, obs):
        if not self.pending:
            images, state = observation(obs)
            self.child.stdin.write(
                b"P" + images.tobytes() + state.astype("<f4", copy=False).tobytes()
            )
            self.child.stdin.flush()
            arr = (
                np.frombuffer(self.reply(2 * 18 * 4), dtype="<f4")
                .copy()
                .reshape(2, 2, 9)
            )
            if not np.isfinite(arr).all() or np.abs(arr).max() > 1:
                raise ValueError("Invalid SmolVLA action")
            self.pending.extend(arr)
        return self.pending.popleft()

    def close(self):
        if self.child.poll() is None:
            self.child.stdin.close()
            self.child.wait(timeout=30)
        self.child.stdout.close()


def load_policy(checkpoint=None, observation_space=None, action_space=None):
    return SmolPolicy(Path(__file__).resolve().parent)
