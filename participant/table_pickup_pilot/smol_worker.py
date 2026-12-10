"""Length-delimited local in-container policy worker, fully offline."""

import argparse
import json
import os
import sys
from pathlib import Path


def serve(device):
    # Third-party model initialization prints diagnostics to stdout. Reserve a duplicate
    # descriptor for the binary protocol and send all upstream diagnostics to stderr.
    output = os.fdopen(os.dup(sys.stdout.fileno()), "wb", buffering=0)
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    root = Path(__file__).resolve().parent
    sys.path.insert(0, str(root))
    import numpy as np
    import torch
    from smol_model import TaskInputs, load_network, noise

    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("Packaged SmolVLA worker requires CUDA")
    model = load_network(
        root / "config.json", root / "processor", root / "model.safetensors", device
    ).eval()
    prompt = json.loads((root / "bundle.json").read_bytes())["prompt"]
    stage_instruction = os.environ.get("PHYRC_STAGE_INSTRUCTION", "").strip()
    if stage_instruction:
        prompt += " " + stage_instruction
    inputs = TaskInputs(model, json.loads((root / "norm.json").read_bytes()), device, prompt)
    rng = torch.Generator().manual_seed(0)
    output.write(b"L")
    stream = sys.stdin.buffer
    while marker := stream.read(1):
        if marker == b"R":
            rng.manual_seed(0)
            output.write(b"R")
        elif marker == b"I":
            info = {"device": device, "torch": torch.__version__}
            if device == "cuda":
                info.update(
                    gpu=torch.cuda.get_device_name(),
                    peak_allocated_mib=torch.cuda.max_memory_allocated() / 2**20,
                    peak_reserved_mib=torch.cuda.max_memory_reserved() / 2**20,
                )
            encoded = json.dumps(info).encode()
            output.write(len(encoded).to_bytes(4, "little") + encoded)
        elif marker == b"P":
            pixels = stream.read(3 * 224 * 224 * 3)
            robot = stream.read(32 * 4)
            if len(pixels) != 3 * 224 * 224 * 3 or len(robot) != 32 * 4:
                raise EOFError("Truncated CP3 observation")
            rgb = (
                np.frombuffer(pixels, dtype=np.uint8).copy().reshape(1, 3, 224, 224, 3)
            )
            state = np.frombuffer(robot, dtype="<f4").copy().reshape(1, 32)
            actions = inputs.predict(model, inputs.batch(rgb, state), noise(1, rng))[0]
            if actions.shape != (2, 18) or not np.isfinite(actions).all():
                raise ValueError("Invalid output chunk")
            output.write(actions.astype("<f4", copy=False).tobytes())
        else:
            raise ValueError("Unknown CP3 observation marker")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--device", choices=["cpu", "cuda"], default="cuda")
    serve(p.parse_args().device)
