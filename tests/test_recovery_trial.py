"""CPU-only S02 admissions and independent full 150 s CP3 score replay."""
from contextlib import nullcontext
from datetime import datetime, timedelta
import json
from pathlib import Path
import tarfile
from zipfile import ZipFile

import pytest

from participant.score_first import offline_trial, recovery_trial as s02, recovery_package, sleeve_score
from participant.score_first.check_zip import digest, read
from test_measured_trial import model_input
from test_offline_trial import setup
from test_s01_trial import synthetic_result as blank_result
from test_score_sleeve_score import sample, write


CODE = "a"*40
IMAGE = "sha256:" + "2"*64


@pytest.fixture
def release(setup, tmp_path, monkeypatch):
    root, peer, _ = setup
    weights = model_input(tmp_path, "mlp")
    monkeypatch.setattr(recovery_package, "WEIGHTS_SHA256", digest(weights))
    monkeypatch.setattr(s02.check_zip, "capture", lambda *args: IMAGE)
    archive = tmp_path / "s02.zip"
    recovery_package.build(archive, weights)
    return root, peer, archive, weights


def reserve(release, seed=18207, code=CODE):
    root, peer, archive, weights = release
    return s02.reserve(root, peer, archive, seed, weights, code)[0]


def synthetic_result(root, run, command, image):
    blank_result(root, run, command, image)
    launch = read(run / "launch.json")
    result = run / "result"
    folder, = (result / "episodes").iterdir()
    cp3 = sleeve_score._official(run)
    scorer = cp3["Phase1Scorer"](cp3["ScoringConfig"](max_sample_gap_s=.05))
    with (folder / "samples.jsonl").open("w") as stream:
        for step in range(launch["steps"]+1):
            row = sample(step)
            row["pickup_diagnostics"] = [dict(attached=False)]*2
            if step >= 100:
                row["gripper_holding"][0] = row["gripper_lifted"][0] = True
            if step == 2680:
                row["wrist_in_sleeve"]["left"] = row["hand_out_of_sleeve"]["left"] = True
            print(json.dumps(row), file=stream)
            scorer.update(row)
    record = read(folder / "result.json")
    record.update(schema_version="phase1-live-v4", result=dict(scorer.result(), first_contact_tick=0))
    record["metadata"].update(mode="policy", profile="actor_rgbd", zero_policy=False, started_in_contact=True,
                              started_with_arm_inserted=False, measurement_version=cp3["RATE_RULE"])
    write(folder / "result.json", record)
    end = datetime.fromisoformat(launch["started_kst"]) + timedelta(seconds=100)
    write(run / "resources.json", dict(wall_s=100., gpu_peak_mib=10001, finished_kst=end.isoformat()))
    write(run / "quantitative.json", s02.pilot.analyze(run))


@pytest.mark.parametrize("swap", (True, False))
def test_both_ledgers_prevent_duplicate_from_either_tree(release, swap):
    root, peer, archive, weights = release
    other = (peer, root, archive, weights)
    run = reserve(other if swap else release)
    launch = read(run / "launch.json")
    assert launch["seed"] == 18207 and launch["steps"] == 3000
    assert launch["version"] == launch["variant"] == "s02"
    assert launch["image_id"] == IMAGE and launch["release"] == "S02"
    assert launch["command"][-5:] == ["--seed", "18207", "--steps", "3000", "--record-rgbd"]
    assert not {"ordinal", "parent", "prefix", "review_wrists", "chunk"} & launch.keys()
    for lane in (release, other):
        with pytest.raises(FileExistsError):
            reserve(lane)


def test_no_holdouts_repacking_or_ambiguous_reset(release):
    root, peer, archive, weights = release
    for seed in (42, 26385, 80131, 92821, 18207.0):
        with pytest.raises(ValueError):
            reserve(release, seed)
    with pytest.raises(ValueError):
        reserve((root, root, archive, weights))
    launch = read(reserve(release) / "launch.json")
    for change in ({"seed": 42}, {"steps": 1800}, {"image_id": "bad"}, {"version": "offline"},
                   {"release": "S01"}, {"parent": "approach"}, {"model": "act"},
                   {"command": launch["command"] + ["--review-wrists"]}, {"code": "bad"}):
        with pytest.raises(ValueError):
            s02.validate(dict(launch, **change))
    with ZipFile(archive, "a") as stream:
        stream.comment = b"changed"
    with pytest.raises(ValueError, match="ZIP differs"):
        reserve(release)


def test_frozen_sources_and_image_before_dispatch(release, monkeypatch, tmp_path):
    root, _, archive, weights = release
    run = reserve(release)
    launch = read(run / "launch.json")
    source = tmp_path / "release.tar"
    with tarfile.open(source, "w", format=tarfile.PAX_FORMAT, pax_headers={"comment": CODE}) as tar:
        for path in s02.sources():
            tar.add(path, arcname=str(path.relative_to(Path(s02.__file__).parents[2])))
    s02.verify_source(launch, CODE, source, archive, weights)
    with pytest.raises(ValueError):
        s02.verify_source(launch, "b"*40, source, archive, weights)
    with pytest.raises(ValueError):
        s02.verify_source(dict(launch, files={**launch["files"], "policy.py": "b"*64}),
                          CODE, source, archive, weights)
    monkeypatch.setattr(s02.check_zip, "capture", lambda *args: "sha256:"+"3"*64)
    with pytest.raises(ValueError, match="image changed"):
        s02.execute(root, run, launch["command"])
    assert read(run / "trial.json")["complete"] is False


def test_tampered_code_never_dispatches(release):
    root = release[0]
    run = reserve(release)
    (root / "participant" / run.name / "bundle/wrist_control/recovery_entry.py").write_text("changed")
    with pytest.raises(ValueError, match="bundle"):
        s02.execute(root, run, read(run / "launch.json")["command"])


def test_full_cp3_replay_including_late_award_and_rejection_of_tail_edits(release, monkeypatch, tmp_path):
    root, peer, archive, weights = release
    monkeypatch.setattr(s02.pilot, "simulate", synthetic_result)
    monkeypatch.setattr(s02.sampler, "monitor", lambda *args: nullcontext())
    monkeypatch.setattr(s02.performance, "analyze", lambda *args: {})
    args = ["--zip", str(archive), "--weights", str(weights), "--code", CODE]
    s02.main(["--official", str(root), "--peer-official", str(peer), "--seed", "18207", *args])
    original, = (root / "output/score-first").iterdir()
    run = original.rename(tmp_path / original.name)
    s02.main(["--verify", str(run), *args])
    report = s02.verify(run, archive, weights, CODE)
    assert report["raw_points"] == 10 and report["sample_count"] == 3001
    assert report["score_items"]["first_sleeve"]["points"] == 5
    assert report["score_items"]["first_sleeve"]["achieved_at_episode_s"] == pytest.approx(134)
    path, = (run / "result/episodes").glob("*/samples.jsonl")
    lines = path.read_text().splitlines()
    broken = json.loads(lines[2680])
    broken["hand_out_of_sleeve"]["left"] = False
    lines[2680] = json.dumps(broken)
    path.write_text("\n".join(lines)+"\n")
    with pytest.raises(ValueError, match="Changed S02"):
        s02.verify(run, archive, weights, CODE)
    # Even updating file hashes cannot attest to a score that no longer replays.
    write(run / "trial.json", dict(read(run / "trial.json"), **s02.evidence(run)))
    with pytest.raises(ValueError, match="disagree"):
        s02.verify(run, archive, weights, CODE)
