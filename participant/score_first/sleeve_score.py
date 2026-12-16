"""Private post-run CP3 diagnostics for restored sleeve practice.

The initial observation and the state at advance_at precede any new action
in the timed continuation. Awards are latched over the entire episode, so a
second scoring session at the boundary could count an old achievement twice.
This module has no policy or dispatch entry point and writes no files.
"""
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import runpy

from .check_zip import CP3
from .free_clock import valid_duration

SCHEMA = "cp3-sleeve-diagnostic-v1"
SCORER = Path("src/PhyRC_Sim/Policy/evaluation.py")
SCORER_SHA256 = "595387526e56189a0e575b7e22dd78244b1a4175df0f6db9e2ba1fcbe5137a06"
EPISODE = r"[0-9]{8}T[0-9]{6}_[0-9]{6}Z_[0-9a-f]{6}"
ADVANCE = r"wrist-advance-[0-9a-f]{12}"
SLEEVES = ("first_sleeve", "second_sleeve")
PHASES = ("initial", "replay", "recheck", "continuation")


def _check(ok, reason):
    if not ok:
        raise ValueError(reason)


def _unique(pairs):
    obj = dict(pairs)
    _check(len(obj) == len(pairs), "Duplicate audit field")
    return obj


def _json(raw):
    obj = json.loads(raw, object_pairs_hook=_unique)
    _check(isinstance(obj, dict), "Expected JSON object")
    json.dumps(obj, allow_nan=False)
    return obj


def _file(path):
    _check(path.is_file() and path.resolve() == path, "Missing or linked audit file")
    return path


def _read(path):
    raw = _file(path).read_bytes()
    return _json(raw), sha256(raw).hexdigest()


def _official(run):
    # A verified archive copy may have no official checkout alongside it.
    # Both paths must yield precisely the same audited CP3 scoring code.
    path = run.parents[2]/SCORER if len(run.parents) >= 3 else None
    if path is None or not path.exists():
        path = Path(__file__).resolve().parents[2]/SCORER
    _check(sha256(_file(path).read_bytes()).hexdigest() == SCORER_SHA256, "Changed CP3 scorer")
    return runpy.run_path(str(path))


def _scope(run):
    from .wrist_stream import FOCUS
    launch, launch_sha = _read(run/"launch.json")
    verified, verified_sha = _read(run/"verified.json")
    end, end_sha = _read(run/"result/completion.json")
    meta = launch["meta"]
    _check(launch["run"] == run.name and re.fullmatch(ADVANCE, run.name)
           and launch["purpose"] == "development-wrist-reset" and launch["cp3"] == CP3
           and verified["verified"] is True and verified["launch_sha256"] == launch_sha
           and meta["mode"] == "advance" and meta["variant"] in FOCUS
           and re.fullmatch(r"dev18207_[0-9a-f]{12}", meta["parent"])
           and re.fullmatch(r"wrist-capture-[0-9a-f]{12}", meta["capture"])
           and re.fullmatch(ADVANCE, meta["resume"]) and meta["resume"] != run.name,
           "Expected a verified local sleeve exercise")
    n, at, replay = verified["steps"], verified["advance_at"], verified["replay_steps"]
    status = verified["status"]
    _check(all(type(x) is int for x in (n, replay, meta["prefix_steps"], meta["limit"], end["steps"]))
           and 0 <= replay <= min(meta["prefix_steps"], n) and meta["prefix_steps"] > 0
           and n == end["steps"] <= meta["limit"] and end["sim_s"] == n/20 and end["status"] == status
           and ((status == "complete" and type(at) is int and replay <= at <= replay+400
                 and valid_duration(meta["variant"], n-at))
                or (status == "rejected" and at is None and n in (0, replay+400))),
           "Unverified practice duration or continuation boundary")
    return meta, dict(schema=SCHEMA, run=run.name, diagnostic=True, leaderboard_eligible=False,
                      target=meta["variant"].split("-")[1], status=status, steps=n, replay_steps=replay,
                      advance_at=at, duration_s=None if at is None else (n-at)/20,
                      launch_sha256=launch_sha, verified_sha256=verified_sha, completion_sha256=end_sha,
                      scorer_sha256=SCORER_SHA256)


def _episode(run, meta, out):
    episodes = run/"result/episodes"
    folders = list(episodes.iterdir())
    _check(len(folders) == 1 and re.fullmatch(EPISODE, folders[0].name) and folders[0].is_dir()
           and {f.name for f in folders[0].iterdir()} == {"result.json", "samples.jsonl"},
           "Expected exactly one closed CP3 EvaluationSession")
    folder = folders[0]
    report, out["result_sha256"] = _read(folder/"result.json")
    fields = ("variant", "capture", "parent", "resume", "prefix_steps")
    expected = dict(run=run.name, purpose="restored_sleeve_diagnostic", leaderboard_eligible=False,
                    source_commit=CP3, **{k: meta[k] for k in fields})
    md = report["metadata"]
    _check(report["schema_version"] == "phase1-live-v4" and all(
        type(md[k]) is type(v) and md[k] == v for k, v in expected.items()),
        "Episode does not belong to this restored development run")
    reason = "development_sleeve_"+out["status"]
    if out["steps"] == 0:
        reason += "; Final scoring requires a positive duration and at least two samples"
        _check(report["valid"] is False and report["result"] is None, "Cannot score a zero-step rejection")
    else:
        _check(report["valid"] is True and isinstance(report["result"], dict), "Invalid CP3 episode")
    _check(report["reason"] == reason, "Unexpected CP3 termination reason")
    return report, _file(folder/"samples.jsonl")


def _phase(step, out):
    if step == 0:
        return "initial"
    if step <= out["replay_steps"]:
        return "replay"
    if out["advance_at"] is None or step <= out["advance_at"]:
        return "recheck"
    return "continuation"


def _arm(item, first):
    if item == "first_sleeve":
        return first
    if item in ("opposite_shoulder", "second_sleeve"):
        return "right" if first == "left" else "left"
    if item.endswith("_upper_arm"):
        return item.split("_")[0]
    return None


def _replay(path, report, out, official):
    scorer = official["Phase1Scorer"](official["ScoringConfig"](max_sample_gap_s=.05))
    digest, awards, earned = sha256(), [], set()
    md = report["metadata"]
    _check(md["measurement_version"] == official["RATE_RULE"], "Wrong measurement version")
    with path.open("rb") as stream:
        for step, raw in enumerate(stream):
            digest.update(raw)
            sample = _json(raw)
            _check(step <= out["steps"] and sample["rate_rule"] == official["RATE_RULE"]
                   and sample["physics_tick"] == 12*step
                   and math.isclose(sample["physics_dt_s"], 1/240, rel_tol=0, abs_tol=1e-12)
                   and math.isclose(sample["time_s"], step/20, rel_tol=0, abs_tol=1e-7),
                   "Expected an unbroken 20 Hz CP3 diagnostic from reset")
            points = scorer.update(sample)
            if step == 0:
                contact = sample["first_contact_tick"] == 0
                inserted = any(sample["wrist_in_sleeve"].values())
                _check(md["started_in_contact"] is contact and md["started_with_arm_inserted"] is inserted,
                       "Initial contact or arm status changed")
                out.update(started_in_contact=contact, started_with_arm_inserted=inserted)
            for item, value in points["breakdown"].items():
                if not value or item in earned:
                    continue
                earned.add(item)
                phase = _phase(step, out)
                elapsed = (step-out["advance_at"])/20 if phase == "continuation" else None
                awards.append(dict(item=item, arm=_arm(item, points["first_arm"]), step=step,
                                   time_s=step/20, points=value, phase=phase, continuation_s=elapsed))
    _check(scorer.sample_count == out["steps"]+1, "Incomplete CP3 sample trace")
    out.update(samples_sha256=digest.hexdigest(), sample_count=scorer.sample_count,
               first_contact_time_s=scorer.last["first_contact_time_s"])
    if out["steps"] == 0:
        return []
    # EvaluationSession.clock_result adds the first contact tick and applies
    # the v9 rate result. The latter is already included by scorer.result().
    result = dict(scorer.result(), first_contact_tick=scorer.last["first_contact_tick"])
    _check(json.dumps(result, sort_keys=True) == json.dumps(report["result"], sort_keys=True)
           and sum(a["points"] for a in awards) == result["raw_points"],
           "Live CP3 results disagree with replayed measurements")
    return awards


def _summarize(out, result, awards):
    breakdown = result["breakdown"] if result is not None else None
    phases = {phase: sum(a["points"] for a in awards if a["phase"] == phase) for phase in PHASES}
    continuation = {a["item"]: a["points"] for a in awards if a["phase"] == "continuation"}
    credit = {k: continuation.get(k, 0) for k in breakdown} if out["advance_at"] is not None else None
    target = sum(a["points"] for a in awards if a["phase"] == "continuation"
                 and a["item"] in SLEEVES and a["arm"] == out["target"])
    out.update(valid=result is not None, awards=awards, breakdown=breakdown,
               raw_points=result["raw_points"] if result else None,
               first_arm=result["first_arm"] if result else None,
               first_sleeve_points=breakdown["first_sleeve"] if breakdown else None,
               second_sleeve_points=breakdown["second_sleeve"] if breakdown else None,
               sleeve_points=sum(breakdown[k] for k in SLEEVES) if breakdown else None,
               phase_points=phases if result else None, continuation_breakdown=credit,
               continuation_raw_points=sum(credit.values()) if credit else None,
               continuation_sleeve_points=sum(credit[k] for k in SLEEVES) if credit else None,
               target_sleeve_points=target if credit else None)
    return out


def audit(run):
    """Return a JSON-ready diagnostic. Only awards after advance_at receive continuation credit."""
    run = Path(run).absolute()
    try:
        meta, out = _scope(run)
        report, samples = _episode(run, meta, out)
        awards = _replay(samples, report, out, _official(run))
        return _summarize(out, report["result"], awards)
    except (KeyError, TypeError, OSError) as exc:
        raise ValueError("Malformed or incomplete sleeve evaluation") from exc
