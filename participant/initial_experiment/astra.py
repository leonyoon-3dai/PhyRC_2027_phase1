"""Serve bounded robot commands from approved observations on a local CP3 mailbox."""

import argparse
import hashlib
import json
from pathlib import Path
import signal
from time import monotonic, sleep

import numpy as np
from PIL import Image

from participant.collection.codex_actor import Actor
from participant.initial_experiment.training_capture import ACTOR_CONFIG, check_decision_identity

PROMPT = """Operate R0 and R1 cooperatively on this task: find the shirt on the table and move to it,
grasp opposite sides with both robots, support on one side and turn it upside down so the V points down,
then put different sleeves on both wrists and draw them to both elbows. Work from the stage actually visible.
Three current images in order: overview, R0 wrist, R1 wrist. Estimate from these views and the public robot
state. Confirm motion in the next observation. Approach while keeping the garment in view, test a grasp by
lifting briefly and watching cloth follow, hold one supported edge during a flip, and reobserve at contact.
Each row R0 then R1: base forward, base left, base CCW yaw, lift up, arm extension, wrist yaw, wrist pitch,
wrist roll, gripper. The first eight are normalized velocities in [-1,1]. Gripper >0.5 closes, <-0.5 opens,
zero holds current intent. Return a pair of actions and how many 20 Hz ticks to apply them (1 to 20).
Use short steps at uncertain contact and longer steps during clear travel. State visible evidence briefly."""
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["action", "steps", "observation"],
    "properties": {
        "action": {"type": "array", "minItems": 2, "maxItems": 2, "items": {
            "type": "array", "minItems": 9, "maxItems": 9,
            "items": {"type": "number", "minimum": -1, "maximum": 1}}},
        "steps": {"type": "integer", "minimum": 1, "maximum": 20}, "observation": {"type": "string"}}}


def serve(mailbox, private, examples, steps, stage):
    private.mkdir(parents=True, exist_ok=False, mode=0o700)
    example_bytes = examples.read_bytes()
    refs = json.loads(example_bytes)
    if not 1 <= len(refs) <= 2 or not all(isinstance(s, str) and len(s) <= 600 for s in refs):
        raise ValueError("Expected up to two short training examples")
    config = {**ACTOR_CONFIG, "steps": steps,
              "examples_sha256": hashlib.sha256(example_bytes).hexdigest(),
              "harness_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    (private / "config.json").write_text(json.dumps(config))
    instruction = json.loads(Path(__file__).with_name("stage_instructions.json").read_bytes())[str(stage)]
    step = 0
    with Actor(private / "actor", model=config["model"], effort=config["effort"], timeout_s=360) as actor:
        while step < steps:
            stem = mailbox / f"{step:04d}"
            deadline = monotonic() + 900
            while not stem.with_suffix(".npz").exists():
                if monotonic() >= deadline:
                    raise TimeoutError("No public observation from simulator")
                sleep(0.1)
            with np.load(stem.with_suffix(".npz"), allow_pickle=False) as obs:
                pictures = []
                for index, pixels in enumerate(obs["rgb"]):
                    path = private / f"camera-{index}.png"
                    Image.fromarray(pixels).save(path)
                    pictures.append(path)
                state = {}
                for name in obs:
                    if name != "rgb":
                        value = obs[name]
                        if name == "previous_action":
                            name = "previous_gripper_action"
                            value = value[:, 8]
                        if np.issubdtype(value.dtype, np.floating):
                            value = np.round(value, 4)
                        state[name] = value.tolist()
            prompt = ((PROMPT + "\nYour assigned objective for this trial: " + instruction + "\nPrior training examples: " + json.dumps(refs)) if step == 0
                      else "Choose the next action from the current observations.")
            result = actor.invoke(prompt + f"\nStage tick {step}/{steps}. Public state " + json.dumps(state), pictures, SCHEMA)
            check_decision_identity(result)
            choice = result["decision"]
            action = np.asarray(choice["action"], dtype=np.float32)
            ticks = choice["steps"]
            if (action.shape != (2, 9) or not np.isfinite(action).all() or np.abs(action).max() > 1
                    or type(ticks) is not int or not 1 <= ticks <= 20):
                raise ValueError("Actor returned an invalid action")
            (private / f"decision-{step:04d}.json").write_text(json.dumps(result))
            stem.with_suffix(".tmp").write_text(json.dumps(choice))
            stem.with_suffix(".tmp").replace(stem.with_suffix(".json"))
            step += min(ticks, steps - step)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("mailbox", "private", "examples"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--steps", type=int, default=1200)
    parser.add_argument("--stage", type=int, choices=[1, 2, 3, 5, 6], required=True)
    args = parser.parse_args()

    def on_termination(signum, frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, on_termination)
    try:
        serve(**vars(args))
    except Exception as exc:
        # Wake the simulator immediately so its evaluator can mark this run invalid.
        error = args.mailbox / "actor-error.tmp"
        error.write_text(json.dumps({"error": type(exc).__name__}))
        error.replace(error.with_suffix(".json"))
        raise
