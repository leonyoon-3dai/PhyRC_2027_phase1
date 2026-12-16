"""CPU-only fixtures of the closed CP3 practice boundary. No policy or simulator."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import shutil

import pytest

from participant.score_first import approach_score as score
from participant.score_first.sleeve_score import SCORER
from test_score_sleeve_score import sample, write


def practice(root, *, exits=None, pickup=False, rejected=False, contact=True, wrist=None):
    run = root / "output/approach-practice/approach-0123456789ab"
    identity = dict(run=run.name, parent="dev18207_0123456789ab", parent_step=884,
                    variant="bridge-carry0", local_sleeve_diagnostic=True)
    launch = dict(identity, kind="before-entry", steps=1200, cp3=score.CP3, purpose="development-approach")
    launch_sha = write(run / "launch.json", launch)
    n, status = (0, "rejected") if rejected else (1200, "complete")
    end = dict(steps=n, status=status, sim_s=n/20, check=dict(accepted=not rejected, reasons=[]), summary={})
    end_sha = write(run / "result/completion.json", end)
    write(run / "trial.json", dict(end, complete=True, launch_sha256=launch_sha, completion_sha256=end_sha))
    folder = run / "result/episodes/20261216T041213_012345Z_abcdef"
    folder.mkdir(parents=True)
    cp3 = runpy.run_path(str(Path(__file__).resolve().parents[1] / SCORER))
    scorer = cp3["Phase1Scorer"](cp3["ScoringConfig"](max_sample_gap_s=.05))
    with (folder / "samples.jsonl").open("w") as stream:
        for step in range(n+1):
            row = sample(step)
            if not contact:
                row.update(first_contact_tick=None, first_contact_time_s=None)
            if pickup:
                row["gripper_holding"][0] = row["gripper_lifted"][0] = True
            if wrist:
                row["wrist_in_sleeve"][wrist] = True
            for side in (exits or {}).get(step, []):
                row["wrist_in_sleeve"][side] = row["hand_out_of_sleeve"][side] = True
            if step == 0:
                inserted = any(row["wrist_in_sleeve"].values())
            stream.write(json.dumps(row) + "\n")
            scorer.update(row)
    reason = "development_approach_" + status
    try:
        result = dict(scorer.result(), first_contact_tick=0 if contact else None)
    except ValueError as exc:
        assert rejected
        result = None
        reason += "; " + str(exc)
    meta = dict(identity, source_commit=score.CP3, mode="policy", purpose="approach_sleeve_diagnostic",
                leaderboard_eligible=False, started_in_contact=contact, started_with_arm_inserted=inserted,
                measurement_version=cp3["RATE_RULE"])
    write(folder / "result.json", dict(metadata=meta, schema_version="phase1-live-v4",
                                       reason=reason, result=result, valid=not rejected))
    return run, folder


def test_restored_sleeve_not_counted_twice_and_official_rate_keeps_its_denominator(tmp_path):
    run, folder = practice(tmp_path, exits={0: ["right"], 7: ["right"], 100: ["left"]}, pickup=True)
    actual = score.audit(run)
    assert actual["diagnostic"] and actual["valid"] and not actual["leaderboard_eligible"]
    assert actual["first_arm"] == "right" and actual["started_with_arm_inserted"]
    assert actual["initial_raw_points"] == actual["initial_sleeve_points"] == 5
    assert actual["raw_points"] == 15 and actual["sleeve_points"] == 10
    assert actual["continuation_raw_points"] == 10 and actual["continuation_sleeve_points"] == 5
    assert actual["continuation_breakdown"]["first_sleeve"] == 0
    assert actual["continuation_breakdown"]["second_sleeve"] == 5
    assert actual["score_status"] == "scored" and actual["score_unit"] == "points/s"
    assert actual["rate_points"] == 10 and actual["excluded_pickup_points"] == 5
    assert actual["task_time_s"] == 5 and actual["final_score"] == 2
    assert actual["duration_s"] == 60 and actual["success"] is False
    assert [(a["arm"], a["step"], a["phase"]) for a in actual["awards"] if a["item"] in score.SLEEVES] == [
        ("right", 0, "initial"), ("left", 100, "continuation")]
    assert actual["samples_sha256"] == sha256((folder / "samples.jsonl").read_bytes()).hexdigest()
    assert actual["sample_count"] == 1201 and "wrist_in_sleeve" not in json.dumps(actual, allow_nan=False)
    copied = tmp_path / "isolated" / run.name
    shutil.copytree(run, copied)
    assert score.audit(copied) == actual


def test_identical_first_frame_has_no_new_award_or_invented_rate(tmp_path):
    run, _ = practice(tmp_path, exits={0: ["right", "left"], 1: ["right", "left"]})
    report = score.audit(run)
    assert report["first_arm"] == "left" and report["initial_sleeve_points"] == 10
    assert report["continuation_sleeve_points"] == report["continuation_raw_points"] == 0
    assert report["score_status"] == "awaiting_elapsed_time" and report["final_score"] is None


@pytest.mark.parametrize("contact", [False, True])
def test_contact_or_inserted_wrist_does_not_mean_exit(tmp_path, contact):
    run, _ = practice(tmp_path, contact=contact, wrist="left" if contact else None)
    report = score.audit(run)
    assert report["valid"] and report["started_in_contact"] is contact
    assert report["started_with_arm_inserted"] is contact
    assert report["sleeve_points"] == report["continuation_sleeve_points"] == 0
    assert report["score_status"] == ("no_dressing_points" if contact else "no_contact")
    assert report["final_score"] == (0 if contact else None)


def test_rejected_reset_is_unscored_even_with_visible_exit(tmp_path):
    run, _ = practice(tmp_path, rejected=True, exits={0: ["left"]})
    report = score.audit(run)
    assert report["status"] == "rejected" and report["valid"] is False and report["sample_count"] == 1
    assert report["awards"] == [] and all(report[k] is None for k in (
        "raw_points", "initial_raw_points", "continuation_raw_points", "continuation_sleeve_points", "final_score"))


@pytest.mark.parametrize("issue", ["unbound", "disabled", "metadata", "leaderboard", "reason", "incomplete",
                                    "official", "gap", "clock", "extra", "duplicate", "score", "rate", "valid"])
def test_reject_malformed_or_unbound_diagnostics(tmp_path, issue):
    run, folder = practice(tmp_path, rejected=issue not in {"gap", "score", "rate", "valid"})
    path = folder / "result.json"
    result = json.loads(path.read_bytes())
    if issue in {"unbound", "disabled"}:
        launch = run / "launch.json"
        launch_sha = write(launch, dict(json.loads(launch.read_bytes()), code="1"*40,
                                        local_sleeve_diagnostic=issue != "disabled"))
        if issue == "disabled":
            trial = run / "trial.json"
            write(trial, dict(json.loads(trial.read_bytes()), launch_sha256=launch_sha))
    elif issue == "metadata":
        result["metadata"]["parent_step"] += 1
    elif issue == "leaderboard":
        result["metadata"]["leaderboard_eligible"] = True
    elif issue == "reason":
        result["reason"] = "development_approach_aborted"
    elif issue == "incomplete":
        with (run / "result/completion.json").open("a") as stream:
            stream.write("\n")
    elif issue == "official":
        write(tmp_path / SCORER, {})
    elif issue in {"gap", "clock", "duplicate"}:
        samples = folder / "samples.jsonl"
        rows = samples.read_bytes().splitlines()
        if issue == "gap":
            del rows[-1]
        elif issue == "clock":
            rows[0] = json.dumps(dict(sample(0), physics_tick=1)).encode()
        else:
            rows[0] = b'{"physics_tick":0,' + rows[0][1:]
        samples.write_bytes(b"\n".join(rows)+b"\n")
    elif issue == "extra":
        (folder.parent / "another").mkdir()
    elif issue == "score":
        result["result"]["score_items"]["first_sleeve"]["points"] = 5
    elif issue == "rate":
        result["result"]["final_score"] = 5
    elif issue == "valid":
        result["valid"] = False
    write(path, result)
    with pytest.raises(ValueError):
        score.audit(run)
