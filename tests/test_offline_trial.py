"""CPU-only checks of the offline CP3 launch boundary. No simulator or Docker."""
from contextlib import contextmanager
import fcntl
from unittest.mock import Mock
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import offline_trial as trial
from participant.score_first.check_zip import digest, read


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root, peer = tmp_path / "cp3", tmp_path / "other"
    for tree in (root, peer):
        (tree / "output").mkdir(parents=True)
    archive = tmp_path / "candidate.zip"
    with ZipFile(archive, "w") as z:
        z.writestr("policy.py", "from participant.score_first.controller import load_policy\n")
        z.writestr("participant/score_first/controller.py", "def load_policy(*args): pass\n")
    monkeypatch.setattr(trial.check_zip, "check_source", Mock())
    monkeypatch.setattr(trial.check_zip, "capture", Mock(return_value="image-id"))
    monkeypatch.setattr(trial.pilot, "simulate", Mock(side_effect=AssertionError("Unexpected simulation")))
    monkeypatch.setattr(trial.sampler, "monitor", Mock(side_effect=AssertionError("Unexpected monitor")))
    return root, peer, archive


def args(root, archive, seed=18207, peer=None):
    command = ["--official", str(root), "--zip", str(archive), "--seed", str(seed)]
    if peer:
        command += ["--peer-official", str(peer)]
    return command


def test_development_trial_from_zero_with_timing_and_no_actor(setup, monkeypatch):
    root, peer, archive = setup
    events = []

    @contextmanager
    def monitor(run, entry, output):
        assert trial.sampler._progress(run, output / ("v9port-" + (entry / "port.txt").read_text())) == {
            "k": -1, "req": -1, "replies": 0}
        events.append("monitor")
        yield
        events.append("stop")

    def simulate(tree, run, command, image):
        events.append("simulate")
        assert tree == root and image == trial.check_zip.BASE
        entry = root / "participant" / run.name
        assert sorted(p.name for p in entry.iterdir()) == ["bundle", "pilot.py"]
        launch = read(run / "launch.json")
        inside = f"/project/participant/{run.name}"
        assert launch["command"] == command == [
            "./run.sh", "python", f"{inside}/pilot.py", "--bundle", f"{inside}/bundle",
            "--output", f"/output/score-first/{run.name}/result", "--seed", "18207",
            "--steps", "3000", "--record-rgbd"]
        assert launch["steps"] == 3000 and launch["purpose"] == "development"
        assert launch["zip_sha256"] == digest(archive)
        assert launch["runner_sha256"] == digest(trial.RUNNER)
        assert set(launch["files"]) == {"policy.py", "participant/score_first/controller.py"}
        assert all(digest(entry / "bundle" / key) == sha for key, sha in launch["files"].items())
        assert launch["cp3"] == trial.check_zip.CP3 and launch["image_id"] == "image-id"
        (run / "result").mkdir()
        np.savez(run / "result/actions.npz", inference_s=np.full(3000, .01))
        trial.write(run / "result/timing.json", dict(actions=3000, prefix_steps=0, stage_instruction=None,
                                                    inference_s=30., policy_load_s=.05, loop_wall_s=90.))
        trial.write(run / "resources.json", dict(wall_s=100., gpu_peak_mib=10001))

    monkeypatch.setattr(trial.sampler, "monitor", monitor)
    monkeypatch.setattr(trial.pilot, "simulate", simulate)
    monkeypatch.setattr(trial.performance, "analyze", lambda run: {"host_samples": 99})
    trial.main(args(root, archive, peer=peer))
    assert events == ["monitor", "simulate", "stop"]
    trial.check_zip.check_source.assert_called_once_with(root)
    run, = (root / "output/score-first").iterdir()
    report = read(run / "trial.json")
    assert report["complete"] and report["sim_s"] == 150
    assert report["inference_s"]["n"] == 3000 and report["inference_s"]["p95"] == .01
    assert report["sim_plus_inference_s"] == pytest.approx(180.)
    assert report["gpu_peak_mib"] == 10001 and report["wall_s"] == 100.
    assert read(run / "performance.json") == {"host_samples": 99}
    assert not list(run.glob("tmp*"))


def test_repeated_or_repacked_candidate_blocked_per_seed_and_across_trees(setup, monkeypatch):
    root, peer, archive = setup
    monkeypatch.setattr(trial, "execute", Mock())
    trial.main(args(root, archive))
    with pytest.raises(FileExistsError, match="Already launched"):
        trial.main(args(root, archive))
    first = digest(archive)
    with ZipFile(archive, "a") as z:
        z.comment = b"repacked"
    assert digest(archive) != first
    with pytest.raises(FileExistsError, match="Already launched"):
        trial.main(args(peer, archive, peer=root))
    for seed in (42, 26385):
        trial.main(args(peer, archive, seed, root))
    assert trial.execute.call_count == 3


@pytest.mark.parametrize("name", ["checkpoint.pt", "Dockerfile", "../override.py"])
def test_unexpected_archive_rejected_before_any_launch(setup, name):
    root, _, archive = setup
    with ZipFile(archive, "a") as z:
        z.writestr(name, "FROM " + trial.check_zip.BASE)
    with pytest.raises(ValueError, match="Python-only|Unsafe"):
        trial.main(args(root, archive))
    assert not (root / "output/score-first").exists()
    assert not list((root / "participant").iterdir())


def test_reject_heldout_overrides_dirty_or_busy_tree(setup, monkeypatch):
    root, _, archive = setup
    for seed in (80131, 92821, 43):
        with pytest.raises(SystemExit):
            trial.main(args(root, archive, seed))
    with pytest.raises(SystemExit):
        trial.main(args(root, archive, peer=root))
    with monkeypatch.context() as env:
        env.setenv("STRETCH4_RANDOMIZE", "0")
        with pytest.raises(ValueError, match="overrides"):
            trial.main(args(root, archive))
    with (root / "output/score-first.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            trial.main(args(root, archive))
    trial.check_zip.check_source.side_effect = ValueError("dirty")
    with pytest.raises(ValueError, match="dirty"):
        trial.main(args(root, archive))
    assert not (root / "output/score-first").exists()


def test_failed_trial_keeps_launch_and_cannot_be_repeated(setup, monkeypatch):
    from contextlib import nullcontext

    root, _, archive = setup
    monkeypatch.setattr(trial.sampler, "monitor", lambda *args: nullcontext())
    trial.pilot.simulate.side_effect = RuntimeError("pilot failed")
    with pytest.raises(RuntimeError, match="pilot failed"):
        trial.main(args(root, archive))
    run, = (root / "output/score-first").iterdir()
    assert read(run / "launch.json")["zip_sha256"] == digest(archive)
    assert read(run / "trial.json") == dict(complete=False, error="RuntimeError", telemetry_error="FileNotFoundError")
    with pytest.raises(FileExistsError):
        trial.main(args(root, archive))
    trial.pilot.simulate.assert_called_once()
