"""Re-score one closed development continuation, keeping initial awards separate."""
import json
from pathlib import Path
import re

from . import advance_sim, approach_score, sleeve_score
from .check_zip import CP3
from .sleeve_score import SCORER, SCORER_SHA256, _check, _read


SCHEMA = approach_score.SCHEMA


def _scope(run):
    launch, launch_sha = _read(run / "launch.json")
    trial, trial_sha = _read(run / "trial.json")
    end, end_sha = _read(run / "result/completion.json")
    advance_sim.check_profile(launch)
    _check(launch["run"] == run.name and re.fullmatch(r"approach-[0-9a-f]{12}", run.name)
           and launch["purpose"] == "development-approach" and launch["cp3"] == CP3
           and launch["kind"] in ("left", "wrists", "elbows") and launch["local_sleeve_diagnostic"] is True
           and launch["steps"] == advance_sim.STEPS and launch["source_run"] != run.name
           and launch["variant"] in advance_sim.VARIANTS
           and re.fullmatch(r"dev18207_[0-9a-f]{12}", launch["parent"])
           and type(launch["parent_step"]) is int and 0 < launch["parent_step"] < advance_sim.STEPS,
           "Expected a restored 18207 policy continuation")
    _check(trial["complete"] is True and trial["launch_sha256"] == launch_sha
           and trial["completion_sha256"] == end_sha
           and json.dumps({k: trial[k] for k in end}, sort_keys=True) == json.dumps(end, sort_keys=True),
           "Changed launch or completion")
    n, status = end["steps"], end["status"]
    _check(type(n) is int and end["sim_s"] == n/20 and end["check"]["accepted"] is (status == "complete")
           and ((status == "complete" and n == advance_sim.STEPS) or (status == "rejected" and n == 0)),
           "Incomplete continuation")
    context = {k: launch[k] for k in advance_sim.CONTEXT}
    return dict(schema=SCHEMA, run=run.name, diagnostic=True, leaderboard_eligible=False, **context,
                status=status, steps=n, duration_s=n/20, launch_sha256=launch_sha,
                trial_sha256=trial_sha, completion_sha256=end_sha, scorer_sha256=SCORER_SHA256)


def audit(run):
    """Read exactly one episode. Zero-step rejected restores receive no points."""
    run = Path(run).absolute()
    try:
        out = _scope(run)
        report, samples = approach_score._episode(run, out)
        meta = report["metadata"]
        _check(all(type(meta[k]) is type(out[k]) and meta[k] == out[k] for k in advance_sim.CONTEXT),
               "Diagnostic references another continuation")
        clock = dict(steps=out["steps"], replay_steps=0, advance_at=0)
        awards = sleeve_score._replay(samples, report, clock, sleeve_score._official(run))
        for key in ("started_in_contact", "started_with_arm_inserted", "samples_sha256",
                    "sample_count", "first_contact_time_s"):
            out[key] = clock[key]
        return approach_score._summarize(out, report["result"], awards)
    except (OSError, KeyError, IndexError, TypeError) as exc:
        raise ValueError("Malformed CP3 continuation evidence") from exc
