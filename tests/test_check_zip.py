"""CPU-only tests for the pre-submission checker. No Docker or GPU required."""

import json
from pathlib import Path
import runpy
from zipfile import ZipFile

import pytest

from participant.score_first import check_zip as check


def write(path, value):
    path.write_text(json.dumps(value, allow_nan=False))


def sample(index, pickup):
    sides = dict(left=False, right=False)
    cover = dict(left=0, right=0)
    return dict(time_s=index / 20, physics_tick=index * 12, physics_dt_s=1 / 240,
                first_contact_time_s=None, first_contact_tick=None,
                rate_rule="pickup-excluded-last-award-v9", gripper_holding=[pickup, False],
                gripper_lifted=[pickup, False], garment_lifted_clear=False,
                wrist_in_sleeve=sides, hand_out_of_sleeve=sides, upper_arm_sleeve_covered=sides,
                garment_beyond_shoulder=sides, arm_coverage=cover, upper_arm_coverage=cover,
                neck_out=False, front_facing=False, neck_passed=False, dressing_complete=False)


@pytest.fixture
def evidence(tmp_path):
    scorer = Path(__file__).resolve().parents[1] / "src/PhyRC_Sim/Policy/evaluation.py"
    (tmp_path / "src").symlink_to(scorer.parents[2], target_is_directory=True)
    folder = tmp_path / "output/evaluation/validation"
    summary = folder / "summary_test"
    summary.mkdir(parents=True)
    traces = [dict(seed=seed, samples=[sample(i, n == 0) for i in range(65)])
              for n, seed in enumerate([80131, 92821])]
    data = dict(schema_version="phase1-measurements-v7",
                submissions=[dict(submission_id="policy", episodes=traces)])
    scores = runpy.run_path(str(scorer))["evaluate_submissions"](data)
    meta = dict(mode="policy", zero_policy=False, profile="actor_rgbd",
                policy_sha256="abc", checkpoint_sha256=None)
    scores["run_metadata"] = meta
    write(summary / "measurements.json", data)
    write(summary / "scores.json", scores)
    for row in scores["submissions"][0]["episodes"]:
        seed = row["seed"]
        report = dict(valid=True, reason="policy_horizon", result=row,
                      metadata=dict(meta, source_commit=check.CP3, seed=seed))
        episode = folder / "episodes" / str(seed)
        episode.mkdir(parents=True)
        write(episode / "result.json", report)
    return tmp_path, "validation", dict(files={"policy.py": "abc"}, checkpoint=None)


def test_pickup_and_zero_score_both_count(evidence):
    report = check.summarize(*evidence)
    assert report["mean_raw_points"] == 2.5
    assert report["mean_points_per_s"] == 0
    assert [row["raw_points"] for row in report["episodes"]] == [5, 0]
    assert all(row["score_status"] == "no_contact" and row["final_score"] is None
               and row["success"] is False for row in report["episodes"])


@pytest.mark.parametrize("change", ["missing", "invalid", "live", "score", "seeds", "policy"])
def test_mismatched_evidence_fails(evidence, change):
    folder = evidence[0] / "output/evaluation/validation"
    live = folder / "episodes/92821/result.json"
    data = check.read(live)
    if change == "missing":
        live.unlink()
    elif change == "invalid":
        write(live, dict(data, valid=False))
    elif change == "live":
        data["result"]["raw_points"] = 5
        write(live, data)
    elif change == "score":
        path = folder / "summary_test/scores.json"
        write(path, dict(check.read(path), final_score=0.1))
    elif change == "seeds":
        data["metadata"]["seed"] = 80131
        write(live, data)
    else:
        evidence[2]["files"]["policy.py"] = "other"
    with pytest.raises(ValueError):
        check.summarize(*evidence)


def test_zip_checkpoint_and_unsafe_path(tmp_path, monkeypatch):
    source = tmp_path / "candidate.zip"
    participant = tmp_path / "participant"
    with ZipFile(source, "w") as z:
        z.writestr("policy.py", "pass")
        z.writestr("checkpoint.bin", b"weights")
    check.extract(source, participant)
    monkeypatch.setattr(check, "capture", lambda *args: "image-id")
    assert check.candidate(tmp_path, "base")["checkpoint"] == "checkpoint.bin"
    (participant / "checkpoint.extra").touch()
    with pytest.raises(ValueError, match="More than one"):
        check.candidate(tmp_path, "base")
    with ZipFile(source, "a") as z:
        z.writestr("../override", b"")
    with pytest.raises(ValueError, match="Unsafe"):
        check.extract(source, tmp_path / "bad")


def test_stage_gates_and_frozen_candidate(tmp_path, monkeypatch):
    destination = tmp_path / "new"
    archive = tmp_path / "candidate.zip"
    archive.write_bytes(b"example")
    stages = []
    monkeypatch.setattr(check, "prepare", lambda *args: "base")
    monkeypatch.setattr(check, "check_source", lambda root: None)
    monkeypatch.setattr(check, "candidate", lambda *args: dict(image="base", image_id="a"))
    monkeypatch.setattr(check, "evaluate", lambda root, stage, *args: stages.append(stage))
    monkeypatch.setattr(check, "summarize", lambda *args: {})
    monkeypatch.setenv("STRETCH4_RANDOMIZE", "0")
    with pytest.raises(ValueError, match="overrides"):
        check.run_stage("smoke", destination, archive)
    monkeypatch.delenv("STRETCH4_RANDOMIZE")
    check.run_stage("smoke", destination, archive)
    with pytest.raises(FileExistsError):
        check.run_stage("smoke", destination, archive)
    with pytest.raises(FileNotFoundError):
        check.run_stage("validation", destination, None)
    check.run_stage("dev", destination, None)
    archive.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        check.run_stage("validation", destination, None)
    assert stages == ["smoke", "dev"]
    assert check.read(destination / "validation.json")["valid"] is False


def test_validation_uses_one_official_invocation(tmp_path, monkeypatch):
    calls = []

    class FakeMonitor:
        def __init__(self, command, stdout):
            stdout.write("stamp,L40, 321\nstamp,L40, 123\n")
            stdout.flush()

        def terminate(self):
            pass

        def wait(self):
            return 0

    monkeypatch.setattr(check.subprocess, "Popen", FakeMonitor)
    monkeypatch.setattr(check.subprocess, "run", lambda command, **opts: calls.append((command, opts)))
    report = {}
    check.evaluate(tmp_path / "cp3", "validation", dict(image="base", checkpoint="checkpoint.pt"),
                   None, report)
    (command, opts), = calls
    assert opts["check"] and opts["env"]["PHYRC_IMAGE"] == "base"
    assert command == ["./run.sh", "python", "/scripts/evaluate_policy.py",
                       "--policy", "/project/participant/policy.py",
                       "--checkpoint", "/project/participant/checkpoint.pt",
                       "--seeds", "80131", "92821", "--seconds", "900",
                       "--output", "/output/evaluation/validation"]
    assert report["gpu_peak_mib"] == 321
