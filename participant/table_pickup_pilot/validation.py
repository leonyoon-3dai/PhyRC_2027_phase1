"""Compare frozen A and B on the same held-out observations and training-set weights."""

import argparse
import json
from pathlib import Path

import h5py
import numpy as np
import torch

from participant.first_submission.cache import sha256
from participant.first_submission.policy import BCModel, EXECUTE_STEPS, decode_actions
from participant.first_submission.train import action_metrics, activity_weights
from .cnn import read_arrays, read_clips


@torch.inference_mode()
def evaluate(episodes, checkpoint, weights):
    model = BCModel().eval()
    model.load_state_dict(torch.load(checkpoint, map_location="cpu", weights_only=True))
    predictions = []
    targets = []
    for clip in episodes:
        rgb, state, actions = read_arrays(clip, None, None)
        ids = np.arange(0, len(actions), EXECUTE_STEPS)
        for start in range(0, len(ids), 64):
            rows = ids[start:start+64]
            pred = model(torch.from_numpy(rgb[rows]), torch.from_numpy(state[rows]))
            pairs = rows[:, None] + np.arange(EXECUTE_STEPS)
            ok = pairs < len(actions)
            predictions.append(decode_actions(pred[:, :EXECUTE_STEPS])[ok])
            targets.append(torch.from_numpy(actions[pairs[ok]]))
    prediction, target = torch.cat(predictions), torch.cat(targets)
    grip = target[:, 8::9]
    grip.copy_(torch.where(grip.abs() > 0.5, grip.sign(), 0.0))
    return prediction.numpy(), target.numpy(), action_metrics(prediction, target, weights)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--a", type=Path, required=True)
    p.add_argument("--b", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    splits, digest = read_clips(args.root)
    train = []
    for ep in splits["train"]:
        with h5py.File(ep.path) as data:
            train.append(torch.from_numpy(data["actions"][:]))
    commands = torch.cat(train)
    grip = commands[:, 8::9]
    grip.copy_(torch.where(grip.abs() > 0.5, grip.sign(), 0.0))
    weights = activity_weights(commands)
    result = {"manifest_sha256": digest, "units": "recorded validation transitions"}
    for label, path in (("A", args.a), ("B", args.b)):
        predictions, targets, metrics = evaluate(splits["val"], path, weights)
        result[label] = {"checkpoint_sha256": sha256(path), **metrics}
        np.savez_compressed(args.out / f"{label}.npz", prediction=predictions, target=targets)
    (args.out / "common-validation.json").write_text(json.dumps(result, indent=2, allow_nan=False)+"\n")


if __name__ == "__main__":
    main()
