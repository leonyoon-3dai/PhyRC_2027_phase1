"""No simulator. Generate complete synthetic CP3 pilots and replay the 150 s score."""
from contextlib import nullcontext
import json
from pathlib import Path
import tarfile
from zipfile import ZipFile

import h5py
import pytest

from participant.score_first import advance_package, candidate_trial as trial, recovery_package
from participant.score_first.check_zip import digest, read
from test_measured_trial import model_input
from test_offline_trial import setup
from test_recovery_trial import CODE, IMAGE, synthetic_result
from test_score_sleeve_score import write


@pytest.fixture
def bundle(setup, monkeypatch, tmp_path):
    root, peer, _ = setup
    weights = model_input(tmp_path, "mlp")
    monkeypatch.setattr(recovery_package, "WEIGHTS_SHA256", digest(weights))
    monkeypatch.setattr(trial.check_zip, "capture", lambda *args: IMAGE)
    monkeypatch.setattr(trial, "PRIMARY", root)
    monkeypatch.setattr(trial, "SECONDARY", peer)
    archive = tmp_path / "candidate-full.zip"
    advance_package.build(archive, weights, "advance-07", practice=False)
    return root, peer, archive, weights


def reserve(bundle, release="S03", variant="advance-07", seed=18207):
    root, peer, archive, weights = bundle
    return trial.reserve(root, peer, archive, seed, weights, CODE, release, variant)


def test_select_only_new_full_motions_across_lanes(bundle, tmp_path):
    root, peer, archive, weights = bundle
    practice = tmp_path / "practice.zip"
    advance_package.build(practice, weights, "advance-07")
    prior = peer / "output/approach-practice/approach-123456789abc/launch.json"
    write(prior, dict(variant="advance-07", zip_sha256=digest(practice)))
    with pytest.raises(ValueError, match="ZIP differs"):
        reserve((root, peer, practice, weights))
    write(root / "output/score-first/dev18207_123456789abc/launch.json", dict(release="S02", variant="s02"))
    run, command = reserve(bundle)
    launch = read(run / "launch.json")
    assert launch["version"] == "s03" and launch["release"] == "S03" and launch["variant"] == "advance-07"
    assert launch["steps"] == 3000 and launch["seed"] == 18207
    assert command[-5:] == ["--seed", "18207", "--steps", "3000", "--record-rgbd"]
    assert launch["files"]["policy.py"] == digest(root / "participant" / run.name / "bundle/policy.py")
    assert not {"ordinal", "parent", "prefix", "review_wrists", "checkpoint", "slot"} & launch.keys()
    other = tmp_path / "second.zip"
    advance_package.build(other, weights, "advance-00", practice=False)
    for a, b in ((root, peer), (peer, root)):
        with pytest.raises(FileExistsError):
            reserve((a, b, archive, weights), "S04")
        with pytest.raises(FileExistsError):
            reserve((a, b, other, weights), "S03", "advance-00")
    second, _ = reserve((root, peer, other, weights), "S04", "advance-00")
    assert second != run


def test_reject_ambiguous_labels_heldout_seeds_and_repacked_zip(bundle):
    root, _, archive, weights = bundle
    for release, variant in (("S01", "advance-07"), ("S02", "advance-07"), ("S17", "advance-03"),
                             ("s03", "advance-07"), ("S03", "advance-10"), ("S03", "advance-14")):
        with pytest.raises(ValueError):
            reserve(bundle, release, variant)
    for seed in (42, 26385, 80131, 92821, 18207., True):
        with pytest.raises(ValueError):
            reserve(bundle, seed=seed)
    with pytest.raises(ValueError):
        reserve((root, root, archive, weights))
    with ZipFile(archive, "a") as f:
        f.comment = b"repacked"
    with pytest.raises(ValueError, match="ZIP differs"):
        reserve(bundle)
    assert not list((root / "output/score-first").glob("*/launch.json"))


def test_frozen_tree_and_immutable_policy(bundle, tmp_path):
    root, _, archive, weights = bundle
    run, command = reserve(bundle)
    launch = read(run / "launch.json")
    for change in ({"variant": "advance-08"}, {"release": "S04"}, {"version": "offline"}, {"model": "act"},
                   {"command": command+["--prefix", "saved.npy"]}, {"seed": 42}, {"steps": 1200},
                   {"candidate_sha256": "0"*64}, {"weights_sha256": "0"*64}, {"prefix_steps": 12}):
        with pytest.raises(ValueError):
            trial.validate(dict(launch, **change))
    source = tmp_path / "source.tar"
    with tarfile.open(source, "w", format=tarfile.PAX_FORMAT, pax_headers={"comment": CODE}) as tar:
        for path in trial.sources():
            tar.add(path, arcname=path.relative_to(Path(trial.__file__).parents[2]).as_posix())
    trial.verify_source(launch, CODE, source, archive, weights)
    with pytest.raises(ValueError, match="revision"):
        trial.verify_source(launch, "b"*40, source, archive, weights)
    with tarfile.open(source, "a") as tar:
        tar.add(Path(trial.__file__), arcname="participant/score_first/candidate_trial.py")
    with pytest.raises(ValueError, match="source"):
        trial.verify_source(launch, CODE, source, archive, weights)
    entry = root / "participant" / run.name
    (entry / "bundle/wrist_control/advance_entry.py").write_bytes(b"changed")
    with pytest.raises(ValueError, match="bundle"):
        trial.execute(root, run, command)
    assert read(run / "trial.json")["complete"] is False
    with pytest.raises(FileExistsError):
        trial.execute(root, run, command)


def test_cli_replay_all_3001_samples_without_a_second_simulation(bundle, tmp_path, monkeypatch):
    root, peer, archive, weights = bundle
    calls = []

    def simulate(*args):
        calls.append(args[1])
        synthetic_result(*args)
        # CP3 may advance the physical world clock before the first public frame.
        with h5py.File(args[1] / "result/rgbd.hdf5", "r+") as trace:
            trace["simulation_time_s"][:] = trace["simulation_time_s"][:]+1.5

    monkeypatch.setattr(trial.pilot, "simulate", simulate)
    monkeypatch.setattr(trial.sampler, "monitor", lambda *args: nullcontext())
    monkeypatch.setattr(trial.performance, "analyze", lambda *args: {})
    common = ["--zip", str(archive), "--weights", str(weights), "--code", CODE]
    args = [*common, "--release", "S03", "--variant", "advance-07"]
    with pytest.raises(ValueError, match="main CP3 tree"):
        trial.main(["--official", str(peer), "--peer-official", str(root), "--seed", "18207", *args])
    trial.main(["--official", str(root), "--peer-official", str(peer), "--seed", "18207", *args])
    original, = calls
    run = original.rename(tmp_path / original.name)
    trial.main(["--verify", str(run), *args])
    report = trial.verify(run, archive, weights, CODE)
    assert len(calls) == 1 and report["sample_count"] == 3001 and report["raw_points"] == 10
    assert report["score_items"]["first_sleeve"]["achieved_at_episode_s"] == pytest.approx(134.)
    for changes in (dict(release="S04"), dict(variant="advance-12")):
        with pytest.raises(ValueError, match="differs"):
            trial.verify(run, archive, weights, CODE, **changes)
    samples, = (run / "result/episodes").glob("*/samples.jsonl")
    original_samples = samples.rename(tmp_path / "external.jsonl")
    samples.symlink_to(original_samples)
    with pytest.raises(ValueError, match="Linked candidate"):
        trial.verify(run, archive, weights, CODE)
    samples.unlink()
    original_samples.rename(samples)
    rows = samples.read_text().splitlines()
    tail = json.loads(rows[2680])
    tail["hand_out_of_sleeve"]["left"] = False
    rows[2680] = json.dumps(tail)
    samples.write_text("\n".join(rows)+"\n")
    with pytest.raises(ValueError, match="Changed candidate"):
        trial.verify(run, archive, weights, CODE)
    write(run / "trial.json", dict(read(run / "trial.json"), **trial.evidence(run)))
    with pytest.raises(ValueError, match="disagree"):
        trial.verify(run, archive, weights, CODE)
