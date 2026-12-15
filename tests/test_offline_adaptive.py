"""Synthetic 20 Hz offline pilots, without CP3, a GPU or any gallery updates."""
from contextlib import nullcontext
import json
from pathlib import Path
import tarfile
from zipfile import ZipFile

import h5py
import numpy as np
import pytest

from participant.score_first import feed_package, offline_package, roll_package, settled_package, tracked_package
from participant.score_first import offline_publish as publication, offline_trial as trial
from participant.score_first import trajectory_package
from participant.score_first.check_zip import CP3, digest, read
from participant.table_pickup_pilot.eval_isaac import rgbd_file, wrist_review
from test_chunk_trial import candidate, release as chunk_release
from test_offline_publish import make_release, put
from test_offline_trial import args, setup


def review(extend):
    rows = [[True, extend, False, "wrist" if extend else "outside", "outside", "none", "none"]
            for _ in range(100)]
    return wrist_review(rows, True)


def evidence(run, n, decision):
    launch = read(run/"launch.json")
    result = run/"result"
    episode = result/"episodes/synthetic"
    episode.mkdir(parents=True)
    metadata = dict(source_commit=CP3, seed=18207, prefix_steps=0, stage_instruction=None,
                    policy_sha256=launch["files"]["policy.py"])
    put(episode/"result.json", valid=True, metadata=metadata, result=dict(
        raw_points=0., success=False, score_items={"first_sleeve": {"points": 0.}}))
    sample = dict(gripper_holding=[False]*2, gripper_lifted=[False]*2, pickup_diagnostics=[dict(attached=False)]*2)
    with (episode/"samples.jsonl").open("w") as stream:
        for i in range(n+1):
            print(json.dumps(dict(sample, time_s=i/20)), file=stream)
    actions = np.zeros((n, 2, 9), np.float32)
    actions[:, 0, 0] = .25
    with rgbd_file(result/"rgbd.hdf5", n) as trace:
        trace.attrs.update(complete=True, n_actions=n, n_obs=n+1)
        trace["simulation_time_s"][:] = np.arange(n+1)/20
        trace["actions"][:] = actions
        trace["previous_action"][1:] = actions
        trace["gripper_close_command"][1700:] = True
    np.savez(result/"actions.npz", actions=actions, inference_s=np.full(n, .01))
    frames = result/"frames"
    frames.mkdir()
    for i in range(0, n+1, 4):
        (frames/f"{i:04d}.jpg").touch()
    timing = dict(seed=18207, actions=n, prefix_steps=0, stage_instruction=None, prefix_sha256=None,
                  policy_load_s=.01, loop_wall_s=45., inference_s=n*.01)
    if decision is not None:
        timing["wrist_review"] = decision
    put(result/"timing.json", **timing)
    put(run/"resources.json", finished_kst="2026-12-15T22:01:00+09:00", wall_s=60.)
    put(run/"quantitative.json", **trial.pilot.analyze(run))
    (run/"performance-samples.jsonl").touch()
    (run/"performance-gpu.csv").touch()


@pytest.fixture
def case(tmp_path, setup, monkeypatch):
    root, peer, _ = setup

    def make(maximum=3000, extend=False, package=roll_package):
        archive, source, revision = tmp_path/"pilot.zip", tmp_path/"release.tar", "d"*40
        package.build(archive)
        files = [Path(package.__file__), Path(offline_package.__file__), Path(trial.__file__), trial.RUNNER,
                 *(offline_package.SOURCE/(name+".py") for name in (*offline_package.MODULES, *package.EXTRA))]
        with tarfile.open(source, "w", format=tarfile.PAX_FORMAT, pax_headers={"comment": revision}) as tar:
            for path in files:
                tar.add(path, arcname=path.relative_to(offline_package.SOURCE.parents[1]))
        adaptive = extend is not None
        n = 1800 if extend is False else maximum
        decision = review(extend) if adaptive else None

        def simulate(tree, run, command, image):
            assert tree == root and image == trial.check_zip.BASE
            tail = ["--steps", str(maximum), "--record-rgbd"] + (["--review-wrists"] if adaptive else [])
            assert command[-len(tail):] == tail
            evidence(run, n, decision)

        def render(frames, movie, poster, row, count, *, duration_s):
            assert count == n//4 + 1 == len(list(frames.iterdir()))
            assert duration_s == n/20
            movie.write_bytes(b"movie")
            poster.write_bytes(b"poster")

        monkeypatch.setattr(trial.pilot, "simulate", simulate)
        monkeypatch.setattr(trial.sampler, "monitor", lambda *args: nullcontext())
        monkeypatch.setattr(trial.performance, "analyze", lambda run: dict(end=read(run/"launch.json")["steps"]))
        monkeypatch.setattr(trial.performance, "gpu_rows", lambda f: [])
        monkeypatch.setattr(trial.performance, "summarize", lambda samples, gpu, steps: dict(end=steps))
        monkeypatch.setattr(publication.publish, "render", render)
        monkeypatch.setattr(publication.publish, "verify", lambda m, p, count: dict(
            video_sha256=digest(m), poster_sha256=digest(p)))
        argv = args(root, archive, peer=peer) + ["--steps", str(maximum)]
        trial.main(argv + (["--review-wrists"] if adaptive else []))
        run, = (root/"output/score-first").iterdir()
        return dict(run=run, revision=revision, candidate=archive, source_archive=source,
                    version={roll_package: "offline-07", feed_package: "offline-08",
                             tracked_package: "offline-09", settled_package: "offline-10",
                             trajectory_package: "offline-11"}[package])

    return make


@pytest.mark.parametrize("maximum, extend, package", [
    (1800, None, roll_package), (3000, None, feed_package),
    (3000, False, roll_package), (3000, True, feed_package),
    (3000, False, tracked_package), (3000, True, tracked_package),
    (3000, False, settled_package), (3000, True, settled_package),
    (3000, False, trajectory_package), (3000, True, trajectory_package),
])
def test_effective_horizon_reaches_evidence_video_and_telemetry(case, maximum, extend, package):
    release = case(maximum, extend, package)
    run = release["run"]
    launch, status = read(run/"launch.json"), read(run/"trial.json")
    row, _, _ = publication.prepare(**release)
    n = 1800 if extend is False else maximum
    assert launch["steps"] == maximum and status["steps"] == status["inference_s"]["n"] == n
    assert row["sim_s"] == status["sim_s"] == n/20 and row["id"] == release["version"]+"-18207"
    if package is trajectory_package:
        assert row["title"] == "오프라인 11 · 성공 시연의 손끝 기준 자세와 RGB-D 보정"
    assert status["sim_plus_inference_s"] == pytest.approx(n/20+n/100)
    assert read(run/"performance.json")["end"] == n
    if extend is None:
        assert "review_wrists" not in launch and "wrist_review" not in row and "wrist_review" not in status
    else:
        assert launch["review_wrists"] is True
        assert status["timing_sha256"] == digest(run/"result/timing.json")
        assert row["wrist_review"] == status["wrist_review"] == review(extend)
    assert publication.prepare(**release)[0] == row


def test_trajectory_reference_identity_at_launch_and_publication(case, tmp_path, monkeypatch):
    release = case(package=trajectory_package)
    run = release["run"]
    launch = read(run/"launch.json")
    with pytest.raises(ValueError, match="trajectory entry policy"):
        publication.prepare(**dict(release, version="offline-01"))
    ref = publication.TRAJECTORY_REFS
    expected = launch["files"].pop(ref)
    put(run/"launch.json", **launch)
    with pytest.raises(ValueError, match="packaged together"):
        publication.prepare(**release)
    launch["files"][ref] = "0"*64
    with pytest.raises(ValueError, match="model-free"):
        trial._wrist_policy(launch["files"], installed=True)
    put(run/"launch.json", **launch)
    with pytest.raises(ValueError, match="file hashes"):
        publication.prepare(**release)
    launch["files"][ref] = expected
    put(run/"launch.json", **launch)
    monkeypatch.setattr(offline_package, "SOURCE", tmp_path/"not-the-release")
    changed = tmp_path/"changed.py"
    changed.write_text("raise AssertionError('never import archived references')\n")
    with tarfile.open(release["source_archive"], "a") as archive:
        archive.add(changed, arcname="participant/score_first/trajectory_refs.py")
    with pytest.raises(ValueError, match="Candidate ZIP"):
        publication.prepare(**release)
    assert not (run/"publication").exists()


def test_flags_do_not_allow_repeating_a_candidate(case, setup):
    root, peer, _ = setup
    release = case()
    archive = release["candidate"]
    with pytest.raises(FileExistsError):
        trial.reserve(root, peer, archive, 18207, steps=1800)
    with ZipFile(archive, "a") as z:
        z.comment = b"repack"
    for adaptive in (True, False):
        with pytest.raises(FileExistsError):
            trial.reserve(peer, root, archive, 18207, review_wrists=adaptive)


def test_reject_wrong_horizon_or_policy_before_launch(setup, tmp_path):
    root, _, other = setup
    for extra in (["--steps", "2400"], ["--steps", "1800", "--review-wrists"],
                  ["--chunk", "act", "--checkpoint", str(tmp_path), "--review-wrists"]):
        with pytest.raises(SystemExit):
            trial.main(args(root, other)+extra)
    (tmp_path/"advised").mkdir()
    advised = make_release(tmp_path/"advised", "offline-02")
    for candidate in (other, advised["candidate"]):
        with pytest.raises(ValueError, match="model-free"):
            trial.main(args(root, candidate)+["--review-wrists"])
    assert not (root/"output/score-first").exists()


def test_historical_chunk_launcher_is_bound_to_archive_not_installed_file(setup, candidate, tmp_path):
    root, _, _ = setup
    _, archive, folder = candidate("act")
    run, _ = trial.reserve(root, None, archive, 18207, chunk="act", checkpoint=folder)
    info = chunk_release(tmp_path, archive, folder, "act", run)
    launcher = tmp_path/"prior_launcher.py"
    launcher.write_text("raise AssertionError('never execute archived launchers')\n")
    with tarfile.open(info["source_archive"], "a") as tar:
        tar.add(launcher, arcname="participant/score_first/offline_trial.py")
    launch = read(run/"launch.json")
    with pytest.raises(ValueError, match="Launcher or runner"):
        publication.verify_source(launch, info["revision"], info["source_archive"], archive, folder)
    launch["launcher_sha256"] = digest(launcher)
    publication.verify_source(launch, info["revision"], info["source_archive"], archive, folder)


def test_reject_review_in_fixed_run(case):
    release = case(1800, None)
    run = release["run"]
    path = run/"result/timing.json"
    put(path, **dict(read(path), wrist_review=review(False)))
    with pytest.raises(ValueError, match="wrist review"):
        trial.pilot.analyze(run)


def test_review_schema_and_timing_are_recomputed(case):
    run = case()["run"]
    path = run/"result/timing.json"
    timing = read(path)
    decision = timing["wrist_review"]
    for bad in (None, {}, dict(decision, step=1800.), dict(decision, reason=" "),
                dict(decision, extend=0), dict(decision, extend=True), dict(decision, sides=["left"]),
                dict(decision, diagnostics={}), dict(decision, extra="hidden"), review(True)):
        put(path, **dict(timing, wrist_review=bad))
        with pytest.raises(ValueError):
            trial.pilot.analyze(run)
    for change in (dict(actions=3000), dict(actions=1800.), dict(prefix_steps=1), dict(seed=42),
                   dict(stage_instruction="replay"), dict(loop_wall_s=float("nan")), dict(inference_s=1.)):
        put(path, **dict(timing, **change))
        with pytest.raises(ValueError):
            trial.pilot.analyze(run)
    path.write_text('{"actions":1800,'+json.dumps(timing)[1:])
    with pytest.raises(ValueError, match="Duplicate"):
        trial.pilot.analyze(run)
    path.unlink()
    with pytest.raises(ValueError, match="Missing offline timing"):
        trial.pilot.analyze(run)


def test_reject_edited_timing_trial_or_launch(case):
    release = case()
    run = release["run"]
    launch, status = read(run/"launch.json"), read(run/"trial.json")
    for changed in (dict(review_wrists=1), dict(steps=1800), dict(command=launch["command"][:-1]),
                    dict(command=launch["command"]+["--review-wrists"])):
        put(run/"launch.json", **dict(launch, **changed))
        with pytest.raises(ValueError):
            publication.prepare(**release)
    put(run/"launch.json", **launch)
    for changed in (dict(steps=3000), dict(sim_s=150.), dict(inference_s=dict(n=3000)),
                    dict(wrist_review=dict(status["wrist_review"], extend=0)), dict(timing_sha256="c"*64)):
        put(run/"trial.json", **dict(status, **changed))
        with pytest.raises(ValueError):
            publication.prepare(**release)
    put(run/"trial.json", **status)
    path = run/"result/timing.json"
    path.write_bytes(path.read_bytes()+b"\n")
    with pytest.raises(ValueError, match="timing record"):
        publication.prepare(**release)
    assert not (run/"publication").exists()


def test_observation_window_actions_counts_and_frames_must_match(case):
    run = case()["run"]
    result = run/"result"
    for field, key in [("gripper_close_command", (1700, 0, 0)), ("gripper_close_command", (1800, 1, 0)),
                       ("previous_action", (1800, 0, 0)), ("actions", (1799, 0, 0)),
                       ("simulation_time_s", 1800)]:
        with h5py.File(result/"rgbd.hdf5", "r+") as trace:
            before = trace[field][key]
            trace[field][key] = 0
        with pytest.raises(ValueError):
            trial.pilot.analyze(run)
        with h5py.File(result/"rgbd.hdf5", "r+") as trace:
            trace[field][key] = before
    extra = result/"frames/1804.jpg"
    extra.touch()
    with pytest.raises(ValueError):
        trial.pilot.analyze(run)
    extra.unlink()
    (result/"frames/1800.jpg").unlink()
    with pytest.raises(ValueError):
        trial.pilot.analyze(run)
