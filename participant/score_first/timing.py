"""Read a closed V9 pilot without starting a simulator or an actor.

python -m participant.score_first.timing RUN
"""

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from participant.initial_experiment.training_capture import check_decision_identity
from participant.score_first import direct, v9_host
from participant.score_first.check_zip import read


def _seconds(value):
    if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
        raise ValueError("Expected a finite nonnegative duration")
    return float(value)


def _summary(calls):
    tokens = Counter()
    for call in calls:
        tokens.update(call["tokens"])
    result = {"count": len(calls), "tokens": dict(tokens)}
    for field, suffix in (("actor_s", "s"), ("ticks", "ticks")):
        values = [call[field] for call in calls]
        total = math.fsum(values) if field == "actor_s" else sum(values)
        p50, p95 = (
            map(float, np.quantile(values, [0.5, 0.95])) if values else (None, None)
        )
        result[field] = total
        result[f"mean_{suffix}"] = total / len(values) if values else None
        result[f"p50_{suffix}"] = p50
        result[f"p95_{suffix}"] = p95
        result[f"max_{suffix}"] = max(values, default=None)
    return result


def _calls(launch, guide, inference, actions):
    """Read verified intervals. Only a new CLI window resets cumulative usage."""
    operator = launch.get("operator")
    choices = guide.get("choices")
    if (
        guide.get("verified") is not True
        or guide.get("outcome") != "verified"
        or guide.get("operator") != operator
        or not isinstance(choices, list)
        or not choices
    ):
        raise ValueError("Missing or unverified GPT decisions")
    size = operator["window"] if operator is not None else len(choices)
    if type(size) is not int or size <= 0:
        raise ValueError("Invalid operator window")
    if operator is not None and ("steps" in operator or launch["steps"] > direct.HORIZON):
        if direct.horizon(operator.get("steps")) != launch["steps"]:
            raise ValueError("Operator horizon and launch disagree")
    calls, previous = [], {}
    for n, item in enumerate(choices):
        check_decision_identity(item)
        if (item["model"], item["effort"]) != (
            launch["guide_model"],
            launch["guide_effort"],
        ):
            raise ValueError("Actor and launch disagree")
        start, end = item["step"], item["next_boundary"]
        if (
            type(start) is not int
            or type(end) is not int
            or not 0 <= start < end <= len(inference)
            or (n and start != calls[-1]["next_boundary"])
            or (n == len(choices) - 1 and end != len(inference))
        ):
            raise ValueError("Invalid GPT decision boundaries")
        digest = hashlib.sha256(actions[start:end].tobytes()).hexdigest()
        if item["interval_actions_sha256"] != digest:
            raise ValueError("GPT decision and action trace disagree")
        window, index = divmod(n, size)
        if operator is not None:
            stage = item["decision"]["stage"]
            if (
                (not n and start)
                or (item["window"], item["index"]) != (window, index)
                or item["ticks"] != end - start
                or item["commanded_sha256"] != digest
                or stage not in direct.STAGES
            ):
                raise ValueError("Invalid operator window, stage or tick span")
        else:
            stage = item["decision"]["method"]
            if stage not in v9_host.METHODS:
                raise ValueError("Unknown guided method")
        actor = _seconds(item["actor_seconds"])
        if not 0 < actor <= inference[start]:
            raise ValueError("GPT time must fit within the requesting policy tick")
        if not index:
            previous = {}
        usage = v9_host._usage(item["usage"], previous)
        delta = {key: value - previous.get(key, 0) for key, value in usage.items()}
        previous = usage
        calls.append(
            {
                "stage": stage,
                "step": start,
                "next_boundary": end,
                "ticks": end - start,
                "window": window,
                "index": index,
                "actor_s": actor,
                "dispatch_s": float(inference[start]),
                "tokens": delta,
            }
        )
    return calls


def analyze(run: Path) -> dict:
    """Decompose simulator process wall time using nested monotonic timers."""
    run = Path(run)
    launch, resources = read(run / "launch.json"), read(run / "resources.json")
    steps, wall = launch["steps"], _seconds(resources["wall_s"])
    if launch["run"] != run.name or type(steps) is not int or steps <= 0 or not wall:
        raise ValueError("Invalid pilot identity, step count or wall time")
    guide_path = run / "guide-decisions.json"
    guided = "guide_model" in launch
    if (
        guide_path.exists() != guided
        or ("guide_effort" in launch) != guided
        or ("operator" in launch and not guided)
    ):
        raise ValueError("Missing or unexpected GPT evidence")
    with np.load(run / "result/actions.npz", allow_pickle=False) as data:
        inference = data["inference_s"]
        if (
            inference.shape != (steps,)
            or inference.dtype.kind not in "fiu"
            or not np.isfinite(inference).all()
            or np.any(inference < 0)
        ):
            raise ValueError("Invalid policy timing trace")
        dispatch = math.fsum(inference)
        if dispatch > wall:
            raise ValueError("Policy calls exceed process wall time")
        calls, mode, cli_version = [], "none", None
        if guided:
            actions = data["actions"]
            if actions.shape != (steps, 2, 9) or actions.dtype != np.float32:
                raise ValueError("Invalid action trace")
            guide = read(guide_path)
            calls = _calls(launch, guide, inference, actions)
            mode = "operator" if launch.get("operator") is not None else "guided"
            cli_version = guide["choices"][0]["cli_version"]

    # The runner saves its own loop timer. Restored frame mtimes may be copy times.
    loop = outside = loop_other = None
    timing = run / "result/timing.json"
    if timing.exists():
        record = read(timing)
        loop = _seconds(record["loop_wall_s"])
        if (
            record["actions"] != steps
            or not dispatch <= loop <= wall
            or not math.isclose(_seconds(record["inference_s"]), dispatch, abs_tol=1e-8)
        ):
            raise ValueError("Runner timing and policy trace disagree")
        outside, loop_other = wall - loop, loop - dispatch

    by_stage = defaultdict(list)
    for call in calls:
        by_stage[call["stage"]].append(call)
    gpt = dict(
        mode=mode,
        model=launch.get("guide_model"),
        effort=launch.get("guide_effort"),
        cli_version=cli_version,
        windows=calls[-1]["window"] + 1 if calls else 0,
        **_summary(calls),
        by_stage={stage: _summary(rows) for stage, rows in by_stage.items()},
        calls=calls,
    )
    notes = [
        "wall_s covers the simulator process including startup and shutdown, excluding post-run review.",
        "dispatch_s sums policy calls. actor_s is included and covers GPT preparation, CLI and checks.",
        (
            "other_dispatch_s includes policy work and transport. non_dispatch_s includes physics, rendering,"
            " recording and process overhead. The timers do not isolate compute or GPU busy time."
        ),
        "Each call's dispatch_s covers the requesting tick. Spans are [step, next_boundary) at 20 Hz.",
        "Token counts are deltas within each CLI window. Cached and reasoning tokens are subsets.",
    ]
    if mode == "guided":
        notes.append(
            "Guided stages are methods. Spans can include subsequent local control."
        )
    return {
        "run": launch["run"],
        "version": launch["version"],
        "steps": steps,
        "sim_s": steps / 20,
        "wall_s": wall,
        "gpu_peak_mib": resources.get("gpu_peak_mib"),
        "dispatch_s": dispatch,
        "actor_s": gpt["actor_s"],
        "other_dispatch_s": dispatch - gpt["actor_s"],
        "non_dispatch_s": wall - dispatch,
        "loop_wall_s": loop,
        "outside_loop_s": outside,
        "loop_non_dispatch_s": loop_other,
        "gpt": gpt,
        "notes": notes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    print(json.dumps(analyze(args.run), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
