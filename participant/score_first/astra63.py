"""Isolated GPT-6.3 Astra T3 research actor. The default probe never sends actions."""

import argparse
import hashlib
import json
import signal
from time import monotonic, sleep
from pathlib import Path

import numpy as np
from PIL import Image

from participant.collection import codex_actor
from participant.initial_experiment import astra

MODEL = "gpt-6.3-astra"
EFFORT = "ultra"
CLI = {
    "3a06dba71debee8e224a2456767df20081b94478eae5341af05a8ba5f132885f": "codex-cli 0.177.4",
}
EXAMPLES_SHA256 = "b9ddf44c502c1b6938c2b9768aa3cb87e3e58fe81782abf2ed060b5c4a76153b"
PREFIX_SHA256 = "a12b671d5de2f2fea84a22b1cb19ef4ab17c856dff8e5ad2906b9bee885bb329"
HARNESS_SHA256 = "c370ba4f5c437e56476e6feb014cf8b464a0aa1e0a6ffee3a8e5584061a87309"
DEV_PREFIXES = {
    18207: PREFIX_SHA256,
    26385: "5c61b804a6f029ada0ea6e98e0f37d0087733032c44d4c24fedee5b0d7cd6255",
}
BASE = Path(astra.__file__).parent
INSTRUCTION = json.loads((BASE / "stage_instructions.json").read_bytes())["3"]
FIELDS = {
    "joint_position": ((2, 13), np.float32),
    "fingertip_origin_distance": ((2, 1), np.float32),
    "gripper_close_command": ((2, 1), np.bool_),
    "previous_action": ((2, 9), np.float32),
}


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def adapter(binary_sha256):
    if (CLI[binary_sha256] != codex_actor.SUPPORTED_CLI
            or codex_actor.SUPPORTED_MODEL_EFFORTS != {(MODEL, EFFORT)}):
        raise ValueError("Unexpected CLI or actor profile")
    return codex_actor


def public_inputs(frame, directory):
    with np.load(frame, allow_pickle=False) as obs:
        if set(obs.files) != {"rgb", *FIELDS} or len(obs.files) != len(FIELDS) + 1:
            raise ValueError("Unexpected mailbox fields")
        rgb = obs["rgb"]
        if rgb.shape != (3, 256, 256, 3) or rgb.dtype != np.uint8:
            raise ValueError("Expected overview and R0/R1 wrist RGB")
        state = {}
        for key, (shape, dtype) in FIELDS.items():
            value = obs[key]
            if value.dtype != dtype or value.shape != shape or not np.isfinite(value).all():
                raise ValueError("Malformed public robot state")
            if key == "previous_action":
                key, value = "previous_gripper_action", value[:, 8]
            if value.dtype == np.float32:
                value = np.round(value, 4)
            state[key] = value.tolist()
    pictures = []
    for i, pixels in enumerate(rgb):
        path = directory / f"camera-{i}.png"
        Image.fromarray(pixels).save(path)
        pictures.append(path)
    return pictures, state


def check_choice(choice):
    if not isinstance(choice, dict) or set(choice) != {"action", "steps", "observation"}:
        raise ValueError("Invalid decision fields")
    ticks = choice["steps"]
    if type(ticks) is not int or not 1 <= ticks <= 20 or not isinstance(choice["observation"], str):
        raise ValueError("Invalid step count or observation")
    rows = choice["action"]
    if (not isinstance(rows, list) or len(rows) != 2
            or any(not isinstance(r, list) or len(r) != 9 for r in rows)
            or any(type(a) not in (int, float) or not -1 <= a <= 1 for r in rows for a in r)):
        raise ValueError("Invalid R0/R1 action")
    action = np.asarray(rows, dtype=np.float32)
    if action.shape != (2, 9) or not np.isfinite(action).all():
        raise ValueError("Invalid action encoding")


response_model = codex_actor.response_model
usage_models = codex_actor.usage_models


def decide(actor, frame, private, examples):
    step = int(frame.stem)
    pictures, state = public_inputs(frame, private)
    prompt = ((astra.PROMPT + "\nYour assigned objective for this trial: " + INSTRUCTION
               + "\nPrior training examples: " + json.dumps(examples)) if step == 0
              else "Choose the next action from the current observations.")
    result = actor.invoke(prompt + f"\nStage tick {step}/1200. Public state " + json.dumps(state),
                          pictures, astra.SCHEMA)
    if (result["model"], result["effort"], result["cli_version"]) != (MODEL, EFFORT, actor.cli_version):
        raise ValueError("Actor configuration changed")
    check_choice(result["decision"])
    result["requested_model"] = result.pop("model")
    (private / f"decision-{step:04d}.json").write_text(json.dumps(result, allow_nan=False))
    return result


def verify_probe(private, binary_sha256):
    record = json.loads((private / "probe.json").read_bytes())
    home = private / "actor/codex_home"
    if ((home / "auth.json").exists() or record["dispatched"] != 0 or not record["same_session"]
            or not record["credentials_removed"] or len(record["turns"]) != 3
            or (record["requested_model"], record["effort"], record["binary_sha256"], record["cli_version"],
                record["examples_sha256"], record["prefix_sha256"]) != (
                MODEL, EFFORT, binary_sha256, CLI[binary_sha256], EXAMPLES_SHA256, PREFIX_SHA256)):
        raise ValueError("Incomplete or mismatched compatibility receipt")
    session = None
    usages = {}
    for i, turn in enumerate(record["turns"]):
        events = private / f"actor/actor_events/{i:06d}.jsonl"
        response = home / f"decision-{i:06d}.json"
        answer, session, usages[i + 1] = codex_actor._read_result(events, response, session)
        check_choice(answer)
        turn["response_model"] = response_model(events)
    models = usage_models(home, session, usages)
    for turn, model in zip(record["turns"], models):
        turn["cli_usage_model"] = model
    return record


def run(mailbox, private, binary, examples, serve_after_probe=None):
    launch = json.loads((mailbox.parent / "launch.json").read_bytes())
    live = serve_after_probe is not None
    if ((launch["model"], launch["stage"], launch["steps"], launch["instruction"], launch["examples_sha256"])
            != ("astra63" if live else "astra", 3, 1200, INSTRUCTION, EXAMPLES_SHA256)
            or launch["seed"] not in DEV_PREFIXES or launch["prefix_sha256"] != DEV_PREFIXES[launch["seed"]]
            or (not live and launch["seed"] != 18207)):
        raise ValueError("Expected an approved T3 launch")
    binary_sha256 = digest(binary)
    if binary_sha256 not in CLI or (digest(examples), digest(Path(astra.__file__))) != (
            EXAMPLES_SHA256, HARNESS_SHA256):
        raise ValueError("Unexpected CLI, examples, or baseline harness")
    if live:
        verify_probe(serve_after_probe, binary_sha256)
        if any(mailbox.glob("*.json")):
            raise ValueError("Existing mailbox decisions detected")
    private.mkdir(mode=0o700, parents=True, exist_ok=False)
    config = dict(requested_model=MODEL, effort=EFFORT, binary_sha256=binary_sha256,
                  cli_version=CLI[binary_sha256], harness_sha256=digest(Path(__file__)),
                  adapter_sha256=digest(Path(codex_actor.__file__)), examples_sha256=EXAMPLES_SHA256,
                  prefix_sha256=launch["prefix_sha256"], live=live)
    (private / "config.json").write_text(json.dumps(config))
    refs = json.loads(examples.read_bytes())
    if live:
        try:
            with adapter(binary_sha256).Actor(private / "actor", MODEL, EFFORT, 360, binary_path=binary) as actor:
                step = 0
                while step < 1200:
                    frame = mailbox / f"{step:04d}.npz"
                    deadline = monotonic() + 900
                    while not frame.exists():
                        if monotonic() >= deadline:
                            raise TimeoutError("Missing public observation")
                        sleep(0.1)
                    choice = decide(actor, frame, private, refs)["decision"]
                    tmp = frame.with_suffix(".tmp")
                    tmp.write_text(json.dumps(choice, allow_nan=False))
                    tmp.replace(frame.with_suffix(".json"))
                    step += choice["steps"]
        except Exception as exc:
            failure = mailbox / "actor-error.tmp"
            failure.write_text(json.dumps({"error": type(exc).__name__}))
            failure.replace(failure.with_suffix(".json"))
            raise
        return
    frames = sorted(mailbox.glob("[0-9][0-9][0-9][0-9].npz"))[:3]
    if len(frames) != 3 or frames[0].stem != "0000":
        raise ValueError("Expected three public observations starting at 0")
    turns = []
    with adapter(binary_sha256).Actor(private / "actor", MODEL, EFFORT, 360, binary_path=binary) as actor:
        for frame in frames:
            result = decide(actor, frame, private, refs)
            turns.append(dict(step=int(frame.stem), frame_sha256=digest(frame), wall_s=result["wall_s"],
                              response_model=result["response_model"], cli_usage_model=result["cli_usage_model"]))
    if (actor.codex_home / "auth.json").exists():
        raise RuntimeError("Incomplete credential cleanup")
    record = dict(requested_model=MODEL, effort=EFFORT, cli_version=actor.cli_version, binary_sha256=binary_sha256,
                  examples_sha256=EXAMPLES_SHA256, prefix_sha256=PREFIX_SHA256, same_session=True,
                  credentials_removed=True, turns=turns, dispatched=0)
    (private / "probe.json").write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps(verify_probe(private, binary_sha256)))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("mailbox", "private", "binary"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--examples", type=Path, default=BASE / "examples-A.json")
    p.add_argument("--serve-after-probe", type=Path, help="Opt in to live T3 using this completed probe directory")
    args = p.parse_args()

    def stop(signum, frame):
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, stop)
    run(**vars(args))
