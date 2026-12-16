"""Synthetic public-timestamp CP3 diagnostics. No live environment or policy."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import shutil

import pytest

from participant.score_first import sleeve_score as audit


def write(path, value):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(value, allow_nan=False))
    return sha256(path.read_bytes()).hexdigest()


def sample(i):
    def pair(value):
        return dict(left=value, right=value)

    return dict(time_s=i*12*(1/240), physics_tick=i*12, physics_dt_s=1/240,
                first_contact_time_s=0., first_contact_tick=0, rate_rule="pickup-excluded-last-award-v9",
                gripper_holding=[False, False], gripper_lifted=[False, False], garment_lifted_clear=False,
                wrist_in_sleeve=pair(False), hand_out_of_sleeve=pair(False),
                upper_arm_sleeve_covered=pair(False), garment_beyond_shoulder=pair(False),
                arm_coverage=pair(0), upper_arm_coverage=pair(0),
                neck_out=False, neck_passed=False, front_facing=False, dressing_complete=False)


def trial(root, *, events=None, duration=1200, rejected=False, pickup=False, variant="exit-right"):
    """An official pure scorer generates the live result including the contact clock field."""
    events = events or {}
    replay, at = (0 if duration == 0 else 80), (None if rejected else 100)
    n = (0 if duration == 0 else replay+400) if rejected else at+duration
    run = root/"output/wrist-branches/wrist-advance-088888888888"
    meta = dict(parent="dev18207_aaaaaaaaaaaa", capture="wrist-capture-0123456789ab",
                resume="wrist-advance-fedcba987654", prefix_steps=90, variant=variant)
    launch = dict(cp3=audit.CP3, run=run.name, purpose="development-wrist-reset",
                  meta=dict(meta, mode="advance", limit=90+400+max(1200, duration)))
    launch_sha = write(run/"launch.json", launch)
    status = "rejected" if rejected else "complete"
    write(run/"verified.json", dict(verified=True, steps=n, replay_steps=replay, advance_at=at,
                                   launch_sha256=launch_sha, status=status))
    write(run/"result/completion.json", dict(steps=n, sim_s=n/20, status=status))
    folder = run/"result/episodes/20261216T063015_123456Z_abcdef"
    folder.mkdir(parents=True)
    official = runpy.run_path(str(Path(__file__).resolve().parents[1]/audit.SCORER))
    scorer = official["Phase1Scorer"]()
    with (folder/"samples.jsonl").open("w") as stream:
        for i in range(n+1):
            row = sample(i)
            if pickup:
                row["gripper_holding"][0] = row["gripper_lifted"][0] = True
            for event in events.get(i, []):
                if event == "neck":
                    row.update(neck_out=True, neck_passed=True, front_facing=True)
                else:
                    side, measurement = event.split(".")
                    if measurement in ("wrist", "through", "upper"):
                        row["wrist_in_sleeve"][side] = True
                    if measurement == "through":
                        row["hand_out_of_sleeve"][side] = True
                    if measurement == "shoulder":
                        row["garment_beyond_shoulder"][side] = True
                    if measurement == "upper":
                        row["upper_arm_sleeve_covered"][side] = True
            if not i:
                started = any(row["wrist_in_sleeve"].values())
            stream.write(json.dumps(row)+"\n")
            scorer.update(row)
    result, reason = None, "development_sleeve_"+status
    try:
        result = dict(scorer.result(), first_contact_tick=0)
    except ValueError as exc:
        assert n == 0 and rejected
        reason += "; "+str(exc)
    metadata = dict(meta, source_commit=audit.CP3, run=run.name, measurement_version=official["RATE_RULE"],
                    purpose="restored_sleeve_diagnostic", leaderboard_eligible=False,
                    started_in_contact=True, started_with_arm_inserted=started)
    write(folder/"result.json", dict(metadata=metadata, schema_version="phase1-live-v4",
                                     valid=bool(n), reason=reason, result=result))
    return run, folder


@pytest.mark.parametrize("variant", ["exit-right", "pair-left", "pair-right", "grip-left", "grip-right"])
def test_separate_initial_replay_recheck_and_earned_continuation_awards(tmp_path, variant):
    events = {0: ["left.upper"], 80: ["left.through"], 100: ["right.shoulder"],
              101: ["right.through"], 110: ["left.through", "right.through"], 500: ["right.upper"]}
    events.update({i: ["neck"] for i in range(300, 311)})
    run, folder = trial(tmp_path, events=events, pickup=True, variant=variant)
    report = audit.audit(run)
    assert json.loads(json.dumps(report, allow_nan=False)) == report
    assert report["diagnostic"] and report["valid"] and not report["leaderboard_eligible"]
    assert report["started_in_contact"] and report["started_with_arm_inserted"]
    assert report["raw_points"] == 50 and report["continuation_raw_points"] == 30
    assert report["phase_points"] == dict(initial=5, replay=10, recheck=5, continuation=30)
    assert report["first_arm"] == "left" and report["target"] == variant.split("-")[1]
    assert report["first_sleeve_points"] == report["second_sleeve_points"] == 5
    assert report["sleeve_points"] == 10
    assert report["continuation_sleeve_points"] == 5
    assert report["target_sleeve_points"] == (5 if variant.endswith("right") else 0)
    assert report["continuation_breakdown"]["first_sleeve"] == 0
    awards = {a["item"]: a for a in report["awards"]}
    assert len(awards) == len(report["awards"]) == 8
    assert awards["first_sleeve"]["phase"] == "replay"
    assert awards["opposite_shoulder"]["arm"] == "right"
    assert awards["opposite_shoulder"]["continuation_s"] is None
    assert awards["second_sleeve"] == dict(item="second_sleeve", arm="right", step=101,
                                           time_s=5.05, points=5, phase="continuation", continuation_s=.05)
    assert awards["neck"]["step"] == 300 and awards["front_orientation"]["step"] == 310
    assert report["samples_sha256"] == sha256((folder/"samples.jsonl").read_bytes()).hexdigest()
    copied = tmp_path/"archive"/run.name
    shutil.copytree(run, copied)
    assert audit.audit(copied) == report


@pytest.mark.parametrize("duration", [1200, 1800, 2400])
def test_both_sleeves_same_instant_follow_cp3_tie_and_latch(tmp_path, duration):
    run, _ = trial(tmp_path, duration=duration, events={101: ["right.through", "left.through"]})
    result = audit.audit(run)
    assert result["first_arm"] == "left" and result["continuation_sleeve_points"] == 10
    assert result["duration_s"] == duration/20
    assert [(a["arm"], a["step"]) for a in result["awards"]] == [("left", 101), ("right", 101)]


def test_entry_wrist_only_is_not_an_award_and_repeated_exit_does_not_rescore(tmp_path):
    run, _ = trial(tmp_path, events={100: ["right.through"], 101: ["left.wrist"], 201: ["right.through"]})
    result = audit.audit(run)
    assert result["raw_points"] == 5 and result["first_arm"] == "right"
    assert result["awards"][0]["phase"] == "recheck"
    assert result["target_sleeve_points"] == result["continuation_sleeve_points"] == 0


@pytest.mark.parametrize("duration", [0, 1200])
def test_rejected_start_never_gets_continuation_credit(tmp_path, duration):
    run, _ = trial(tmp_path, rejected=True, duration=duration, events={15: ["right.through"]})
    report = audit.audit(run)
    assert report["valid"] == bool(duration)
    assert report["raw_points"] == (5 if duration else None)
    assert report["duration_s"] is None and report["target_sleeve_points"] is None
    assert report["continuation_raw_points"] is None and report["advance_at"] is None


@pytest.mark.parametrize("issue", ["score", "metadata", "eligible", "reason", "official", "gap", "incomplete",
                                    "wrong_clock", "duplicate", "launch", "status", "duration", "invalid"])
def test_refuse_inconsistent_or_non_training_evidence(tmp_path, issue):
    run, folder = trial(tmp_path, rejected=True)
    path = folder/"result.json"
    obj = json.loads(path.read_bytes())
    if issue == "score":
        obj["result"]["score_items"]["first_sleeve"]["points"] = 5
    elif issue == "metadata":
        obj["metadata"]["resume"] = run.name
    elif issue == "eligible":
        obj["metadata"]["leaderboard_eligible"] = True
    elif issue == "reason":
        obj["reason"] = "policy_horizon"
    elif issue == "invalid":
        obj["valid"] = False
    elif issue == "official":
        write(tmp_path/audit.SCORER, {})
    elif issue in ("incomplete", "gap", "wrong_clock"):
        samples = folder/"samples.jsonl"
        lines = samples.read_bytes().splitlines()
        if issue == "wrong_clock":
            row = json.loads(lines[14])
            lines[14] = json.dumps(dict(row, physics_tick=173)).encode()
        else:
            del lines[-1 if issue == "incomplete" else 12]
        samples.write_bytes(b"\n".join(lines)+b"\n")
    elif issue == "duplicate":
        (folder.parent/"other").mkdir()
    elif issue == "launch":
        with (run/"launch.json").open("a") as f:
            f.write("\n")
    elif issue == "status":
        write(run/"result/completion.json", dict(status="complete", steps=480, sim_s=24.))
    elif issue == "duration":
        qc = run/"verified.json"
        write(qc, dict(json.loads(qc.read_bytes()), advance_at=21))
    write(path, obj)
    with pytest.raises(ValueError):
        audit.audit(run)
