"""Blind GPT-6.3 Astra Ultra review of a completed fresh-start development pilot."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import re

from PIL import Image

from participant.collection import codex_actor
from participant.initial_experiment import score
from participant.score_first import pilot
from participant.score_first.check_zip import digest, read


def review(run):
    run = Path(run).resolve(strict=True)
    fd = os.open(run, os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return _review(run)
    finally:
        os.close(fd)


def _review(run):
    launch = read(run / "launch.json")
    if (launch["run"] != run.name or launch["purpose"] != "development" or launch["cp3"] != pilot.CP3
            or launch["seed"] not in pilot.DEV_SEEDS or launch["steps"] != 1200):
        raise ValueError("Expected a fresh 1200-action CP3 development pilot")
    q = pilot.analyze(run)
    if not q["valid"] or read(run / "quantitative.json") != q:
        raise ValueError("Missing or stale pilot measurements")
    log = (run / "sim.log").read_text(errors="replace")
    stage = 5 if re.search(r"\bTransfer step=\d+ phase=guide\b", log) else 2
    evidence = dict(run=run.name, seed=launch["seed"], stage=stage, result_sha256=q["result_sha256"],
                    launch_sha256=digest(run / "launch.json"), log_sha256=digest(run / "sim.log"))
    frames = [dict(t=i / 20, path=f"result/frames/{i:04d}.jpg") for i in range(0, 1201, 100)]
    row = dict(protocol="chain", stage=stage, model="geometry", condition="dev", seed=launch["seed"],
               start_id=score.review_digest(evidence), elapsed_s=60, frames=frames)
    dest, out = run / "independent-review", run / "independent.json"
    if not dest.exists() and not out.exists():
        score.blind([row], run / "launch.json", dest)

    # Check the exact source pixels and mapping before reusing a pending or finished packet.
    member, = read(dest / "private-key.json")
    case, = (dest / "packets").iterdir()
    if (member["id"] != case.name or member["start_id"] != row["start_id"]
            or score.trial_key(member) != score.trial_key(row)):
        raise ValueError("Review packet belongs to another run")
    spec = read(case / "case.json")
    if spec["stage"] != stage or len(spec["frames"]) != len(frames):
        raise ValueError("Unexpected review stage or frame count")
    for i, (src, packet) in enumerate(zip(frames, spec["frames"])):
        if packet["t"] != src["t"] or packet["file"] != f"frame-{i:02d}.png":
            raise ValueError("Unexpected review timestamp or filename")
        with Image.open(run / src["path"]) as a, Image.open(case / packet["file"]) as b:
            if a.size != b.size or a.convert("RGB").tobytes() != b.convert("RGB").tobytes():
                raise ValueError("Review image differs from the public camera frame")
    if out.exists() and not (case / "review.json").is_file():
        raise ValueError("Existing receipt is missing its review")
    score.judge(dest)
    decisions = score.load_reviews(dest, [row])
    if score.trial_key(row) not in decisions:
        raise ValueError("Incomplete independent review")
    receipt = read(case / "review.json")
    profile = receipt["model"], receipt["effort"], receipt["cli_version"]
    legacy = out.exists() and profile == ("gpt-6.2-sol", "ultra", "codex-cli 0.166.0")
    if not legacy and (
            profile != (codex_actor.DEFAULT_MODEL, codex_actor.DEFAULT_EFFORT, codex_actor.SUPPORTED_CLI)
            or receipt.get("cli_usage_model") != codex_actor.DEFAULT_MODEL
            or receipt["response_model"] not in (None, codex_actor.DEFAULT_MODEL)):
        raise ValueError("Unexpected review model or CLI")
    record = {**evidence, **{k: receipt[k] for k in (
        "model", "effort", "cli_version", "prompt_sha256", "case_sha256", "wall_s", "usage")},
        "decision": decisions[score.trial_key(row)]}
    if not legacy:
        record.update(cli_usage_model=receipt["cli_usage_model"], response_model=receipt["response_model"])
    if out.exists():
        if read(out) != record:
            raise ValueError("Existing independent receipt differs from the verified review")
    else:
        score.write(out, record)
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    print(json.dumps(review(parser.parse_args().run), ensure_ascii=False, indent=2))
