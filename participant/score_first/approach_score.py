"""Private, read-only audit of CP3 EvaluationSession output after a restored policy practice.

An award already present at the restored observation belongs to the initial
state. Only a first award on a later boundary counts as new. The official rate
and raw result still describe the full session. No samples leave this module.
"""
import json
from pathlib import Path
import re

from . import approach_sim, sleeve_score
from .check_zip import CP3
from .sleeve_score import EPISODE, SCORER_SHA256, SLEEVES, _check, _file, _read


SCHEMA = "cp3-approach-diagnostic-v1"
RATE_FIELDS = ("rate_rule", "rate_points", "excluded_pickup_points", "task_time_s",
               "elapsed_episode_time_s", "contact_elapsed_time_s", "last_score_award_time_s",
               "score_status", "score_unit", "final_score")


def _scope(run):
    launch, launch_sha = _read(run / "launch.json")
    trial, trial_sha = _read(run / "trial.json")
    end, end_sha = _read(run / "result/completion.json")
    variant, kind = launch["variant"], launch["kind"]
    capacity = approach_sim.horizon(variant)
    _check(re.fullmatch(r"approach-[0-9a-f]{12}", run.name) and launch["run"] == run.name
           and launch["purpose"] == "development-approach" and launch["cp3"] == CP3
           and launch["local_sleeve_diagnostic"] is True and variant in approach_sim.CARRY
           and kind == "before-entry" and launch.get("seed", 18207) == 18207
           and re.fullmatch(r"dev18207_[0-9a-f]{12}", launch["parent"])
           and type(launch["parent_step"]) is int and 80 < launch["parent_step"] <= 3000
           and type(launch["steps"]) is int and launch["steps"] == capacity,
           "Expected an opted-in local CP3 practice from a development slot")
    _check(trial["complete"] is True and trial["launch_sha256"] == launch_sha
           and trial["completion_sha256"] == end_sha
           and json.dumps({k: trial[k] for k in end}, sort_keys=True) == json.dumps(end, sort_keys=True),
           "CP3 practice launch or completion differs from the closed trial")
    n, status = end["steps"], end["status"]
    _check(type(n) is int and type(end["sim_s"]) in (int, float) and end["sim_s"] == n / 20
           and end["check"]["accepted"] is (status == "complete")
           and ((status == "complete" and n == capacity) or (status == "rejected" and n == 0)),
           "Invalid practice horizon or restore decision")
    return dict(schema=SCHEMA, run=run.name, diagnostic=True, leaderboard_eligible=False,
                parent=launch["parent"], parent_step=launch["parent_step"], variant=variant,
                status=status, steps=n, duration_s=n / 20, launch_sha256=launch_sha,
                trial_sha256=trial_sha, completion_sha256=end_sha, scorer_sha256=SCORER_SHA256)


def _episode(run, out):
    folder, = (run / "result/episodes").iterdir()
    _check(folder.is_dir() and re.fullmatch(EPISODE, folder.name),
           "Expected one CP3 EvaluationSession")
    _check({p.name for p in folder.iterdir()} == {"result.json", "samples.jsonl"},
           "Unexpected CP3 episode files")
    report, out["result_sha256"] = _read(folder / "result.json")
    expected = dict(mode="policy", run=run.name, source_commit=CP3, purpose="approach_sleeve_diagnostic",
                    leaderboard_eligible=False, parent=out["parent"], parent_step=out["parent_step"],
                    variant=out["variant"], local_sleeve_diagnostic=True)
    meta = report["metadata"]
    _check(report["schema_version"] == "phase1-live-v4"
           and all(type(meta[k]) is type(v) and meta[k] == v for k, v in expected.items()),
           "EvaluationSession does not match this policy practice")
    reason = "development_approach_" + out["status"]
    if out["steps"]:
        _check(report["valid"] is True and isinstance(report["result"], dict), "Invalid CP3 practice result")
    else:
        reason += "; Final scoring requires a positive duration and at least two samples"
        _check(report["valid"] is False and report["result"] is None, "Rejected resets cannot receive credit")
    _check(report["reason"] == reason, "Unexpected CP3 practice termination")
    return report, _file(folder / "samples.jsonl")


def _summarize(out, result, awards):
    # No second scorer is started after reset. A repeated exit cannot earn the
    # same latched item again, even after the hand leaves the camera view.
    breakdown = result["breakdown"] if result else None
    phases = {}
    for phase in ("initial", "continuation"):
        earned = {a["item"]: a["points"] for a in awards if a["phase"] == phase}
        items = {item: earned.get(item, 0) for item in breakdown} if result else None
        out[phase + "_breakdown"] = items
        out[phase + "_raw_points"] = sum(items.values()) if result else None
        out[phase + "_sleeve_points"] = sum(items[k] for k in SLEEVES) if result else None
        phases[phase] = out[phase + "_raw_points"]
    out.update(valid=result is not None, awards=awards, breakdown=breakdown, phase_points=phases if result else None,
               first_sleeve_points=breakdown["first_sleeve"] if result else None,
               second_sleeve_points=breakdown["second_sleeve"] if result else None,
               sleeve_points=sum(breakdown[k] for k in SLEEVES) if result else None)
    for key in ("raw_points", "first_arm", "success", "success_evaluated", *RATE_FIELDS):
        out[key] = result[key] if result else None
    return out


def audit(run):
    """Replay a closed, opt-in local session. Never load policy code or write a file."""
    run = Path(run).absolute()
    try:
        out = _scope(run)
        report, samples = _episode(run, out)
        # Unlike the direct GPT branches, the restored policy has no replay
        # or preparation actions before its first closed-loop command.
        clock = dict(steps=out["steps"], replay_steps=0, advance_at=0)
        awards = sleeve_score._replay(samples, report, clock, sleeve_score._official(run))
        for key in ("started_in_contact", "started_with_arm_inserted", "samples_sha256",
                    "sample_count", "first_contact_time_s"):
            out[key] = clock[key]
        return _summarize(out, report["result"], awards)
    except (OSError, KeyError, IndexError, TypeError) as exc:
        raise ValueError("Malformed or incomplete CP3 practice evidence") from exc
