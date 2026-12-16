"""Synthetic S01 admissions, frozen bundle identity and CP3 score verification. CPU only."""
from contextlib import nullcontext
import json
from pathlib import Path
import tarfile
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import offline_trial, s01_trial as s01, submission_package
from participant.score_first.check_zip import digest, read
from participant.table_pickup_pilot.eval_isaac import rgbd_file
from test_measured_trial import model_input
from test_offline_trial import setup


CODE = "a" * 40


@pytest.fixture
def release(setup, tmp_path):
    root, peer, _ = setup
    weights = model_input(tmp_path, "mlp")
    archive = tmp_path / "s01.zip"
    submission_package.build(archive, weights)
    return root, peer, archive, weights


def reserve(release, seed=42, code=CODE):
    root, peer, archive, weights = release
    return offline_trial.reserve(root, peer, archive, seed, steps=s01.STEPS[seed], s01=(weights, code))[0]


def test_bind_all_development_seeds_to_one_zip_across_lanes(release):
    root, peer, archive, weights = release
    swapped = (peer, root, archive, weights)
    for seed, steps, lane in ((42, 600, release), (26385, 600, swapped), (18207, 3000, release)):
        run = reserve(lane, seed)
        launch = read(run / "launch.json")
        assert launch["seed"] == seed and launch["steps"] == steps
        assert launch["release"] == "S01" and launch["code"] == CODE
        assert launch["zip_sha256"] == digest(archive)
        assert launch["command"][-5:] == ["--seed", str(seed), "--steps", str(steps), "--record-rgbd"]
        assert not {"ordinal", "parent", "prefix", "review_wrists", "chunk"} & launch.keys()
        offline_trial.validate_launch(run, launch)
        s01.check_bundle(lane[0] / "participant" / run.name, launch)
    with pytest.raises(FileExistsError):
        reserve(swapped)


def test_strict_s01_release_and_horizon(release):
    root, peer, archive, weights = release
    run = reserve(release)
    launch = read(run / "launch.json")
    for changes in ({"steps": 3000}, {"steps": 600.0}, {"seed": 80131}, {"ordinal": 70},
                    {"parent": "r12"}, {"release": "R70"}, {"model": "act"}, {"code": "bad"},
                    {"launcher_sha256": "b"*64}, {"command": launch["command"] + ["--prefix", "steps.npy"]}):
        with pytest.raises(ValueError):
            offline_trial.validate_launch(run, dict(launch, **changes))
    with pytest.raises(FileExistsError):
        reserve(release, 18207, "b"*40)
    for seed, steps in ((80131, 600), (18207, 600), (42, 1800)):
        with pytest.raises(ValueError):
            offline_trial.reserve(root, peer, archive, seed, steps=steps, s01=(weights, CODE))
    with pytest.raises(ValueError):
        offline_trial.reserve(root, peer, archive, 18207, steps=3000)
    with pytest.raises(ValueError):
        offline_trial.reserve(root, root, archive, 42, steps=600, s01=(weights, CODE))
    with ZipFile(archive, "a") as z:
        z.comment = b"repack"
    with pytest.raises(ValueError, match="ZIP differs"):
        reserve(release, 18207)


def test_archive_binds_installed_sources_and_real_bundle(release, tmp_path):
    root, _, archive, weights = release
    run = reserve(release)
    launch = read(run / "launch.json")
    source = tmp_path / "release.tar.gz"
    with tarfile.open(source, "w:gz", format=tarfile.PAX_FORMAT, pax_headers={"comment": CODE}) as tar:
        for path in (*submission_package.sources(), Path(s01.__file__), Path(offline_trial.__file__),
                     offline_trial.RUNNER):
            tar.add(path, arcname=str(path.relative_to(Path(s01.__file__).parents[2])))
    s01.verify_source(launch, CODE, source, archive, weights)
    with pytest.raises(ValueError):
        s01.verify_source(launch, "b"*40, source, archive, weights)
    with pytest.raises(ValueError):
        s01.verify_source(dict(launch, files={**launch["files"], "policy.py": "b"*64}),
                          CODE, source, archive, weights)
    entry = root / "participant" / run.name
    (entry / "bundle/policy.py").write_text("# Changed")
    with pytest.raises(ValueError, match="Changed S01"):
        offline_trial.execute(root, run, launch["command"])
    assert read(run / "trial.json")["complete"] is False


def synthetic_result(root, run, command, image):
    launch = read(run / "launch.json")
    n, seed = launch["steps"], launch["seed"]
    result = run / "result"
    episode = result / "episodes/synthetic"
    episode.mkdir(parents=True)
    metadata = dict(source_commit=launch["cp3"], seed=seed, prefix_steps=0, stage_instruction=None,
                    policy_sha256=launch["files"]["policy.py"])
    offline_trial.write(episode / "result.json", dict(valid=True, reason=f"fixed_{n}_action_horizon",
        metadata=metadata, result=dict(raw_points=5.0, success=False, score_items={"first_sleeve": {"points": 0}})))
    with (episode / "samples.jsonl").open("w") as stream:
        for i in range(n+1):
            print(json.dumps(dict(time_s=i/20, gripper_holding=[False]*2, gripper_lifted=[False]*2,
                                  pickup_diagnostics=[dict(attached=False)]*2)), file=stream)
    np.savez(result / "actions.npz", actions=np.zeros((n, 2, 9), np.float32), inference_s=np.zeros(n))
    with rgbd_file(result / "rgbd.hdf5", n) as trace:
        trace.attrs.update(complete=True, n_obs=n+1, n_actions=n)
        trace["simulation_time_s"][:] = np.arange(n+1) / 20
    frames = result / "frames"
    frames.mkdir()
    for i in range(0, n+1, 4):
        (frames / f"{i:04d}.jpg").touch()
    (run / "sim.log").write_text("synthetic\n")
    offline_trial.write(result / "timing.json", dict(seed=seed, actions=n, prefix_steps=0, stage_instruction=None,
                                                     inference_s=0., policy_load_s=.05, loop_wall_s=90.))
    offline_trial.write(run / "resources.json", dict(wall_s=100., gpu_peak_mib=10001,
                                                       finished_kst="2026-12-16T13:20:00+09:00"))
    offline_trial.write(run / "quantitative.json", offline_trial.pilot.analyze(run))


def test_cli_rechecks_copied_cp3_result_and_never_relaunches(release, monkeypatch, tmp_path):
    root, peer, archive, weights = release
    monkeypatch.setattr(offline_trial.pilot, "simulate", synthetic_result)
    monkeypatch.setattr(offline_trial.sampler, "monitor", lambda *args: nullcontext())
    monkeypatch.setattr(offline_trial.performance, "analyze", lambda *args: {})
    args = ["--zip", str(archive), "--weights", str(weights), "--code", CODE]
    s01.main(["--official", str(root), "--peer-official", str(peer), "--seed", "42", *args])
    original, = (root / "output/score-first").iterdir()
    run = original.rename(tmp_path / original.name)
    s01.main(["--verify", str(run), *args])
    assert s01.verify(run, archive, weights, CODE)["raw_points"] == 5.0
    with pytest.raises(ValueError):
        s01.verify(run, archive, weights, "b"*40)
    (run / "sim.log").write_text("changed\n")
    with pytest.raises(ValueError, match="Changed S01"):
        s01.verify(run, archive, weights, CODE)
