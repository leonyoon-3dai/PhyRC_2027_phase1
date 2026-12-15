"""Offline local worker and client. Only public observations go into the predictor."""
import os
from pathlib import Path
import subprocess
import sys

import numpy as np


KINDS = ("act", "smol")
SHAPE = (3, 224, 224, 3)
COUNT = 10


def serve(folder, kind, device):
    # Keep framework logs separate from the fixed-length response stream.
    stream = os.fdopen(os.dup(sys.stdout.fileno()), "wb")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    sys.path.insert(0, str(folder))
    if kind == "act":
        from wrist_control.chunk_act import Predictor
    elif kind == "smol":
        from wrist_control.chunk_smol import Predictor
    else:
        raise ValueError("Unknown wrist predictor")
    model = Predictor(folder / "weights", device)
    inp = sys.stdin.buffer
    stream.write(b"L")
    stream.flush()
    while msg := inp.read(1):
        if msg == b"R":
            model.reset()
            stream.write(b"R")
        elif msg == b"P":
            views = np.frombuffer(inp.read(int(np.prod(SHAPE))), np.uint8).reshape(SHAPE)
            vector = np.frombuffer(inp.read(32*4), "<f4").reshape(32)
            actions = np.asarray(model.predict(views.copy(), vector.copy()), "<f4")
            if (actions.shape != (COUNT, 18) or not np.isfinite(actions).all()
                    or np.max(abs(actions)) > 1):
                raise ValueError("Invalid prediction")
            stream.write(actions.tobytes())
        else:
            raise ValueError("Unexpected model request")
        stream.flush()


class Local:
    """Runs in the same CP3 container with the pinned Torch interpreter."""

    def __init__(self, folder, kind, python="/opt/phyrc-smol/env/bin/python", device="cuda"):
        if kind not in KINDS:
            raise ValueError("Unexpected policy kind")
        self.kind = kind
        env = {k: v for k, v in os.environ.items() if k not in
               ("PYTHONPATH", "PYTHONHOME", "LD_PRELOAD", "VIRTUAL_ENV")}
        env.update(LD_LIBRARY_PATH="/usr/local/nvidia/lib64:/usr/local/nvidia/lib",
                   HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", OMP_NUM_THREADS="2",
                   OPENBLAS_NUM_THREADS="1", TOKENIZERS_PARALLELISM="false",
                   HF_HOME="/tmp/phyrc-wrist-hf")
        self.child = subprocess.Popen(
            [str(python), "-I", "-B", str(Path(folder)/"wrist_control/chunk_runtime.py"),
             kind, device], cwd=folder, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        if self._read(1) != b"L":
            raise RuntimeError("Model initialization failed")

    def _read(self, size):
        data = self.child.stdout.read(size)
        if len(data) != size:
            raise RuntimeError("Incomplete wrist inference response")
        return data

    def reset(self):
        self.child.stdin.write(b"R")
        self.child.stdin.flush()
        if self._read(1) != b"R":
            raise RuntimeError("Model reset failed")

    def predict(self, images, state):
        if (images.shape != SHAPE or images.dtype != np.uint8
                or state.shape != (32,) or not np.isfinite(state).all()):
            raise ValueError("Expected three RGB views and a finite wrist vector")
        self.child.stdin.write(b"P"+images.tobytes()+state.astype("<f4", copy=False).tobytes())
        self.child.stdin.flush()
        return np.frombuffer(self._read(COUNT*18*4), "<f4").reshape(COUNT, 18)

    def close(self):
        self.child.stdin.close()
        self.child.wait(timeout=20)
        self.child.stdout.close()


if __name__ == "__main__":
    serve(Path(__file__).resolve().parents[1], *sys.argv[1:])
