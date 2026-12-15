"""Synthetic 20 Hz comparisons, with no Docker, simulator, GPU or trained data."""
from collections import deque
from contextlib import nullcontext
import json
from pathlib import Path
import subprocess
import sys
import tarfile
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import approach_host, approach_sim, chunk_package, measured_package
from participant.score_first import measured_trial as trial, offline_publish, offline_trial, wrist_mlp, wrist_slot
from participant.score_first.check_zip import digest, read
from participant.table_pickup_pilot import eval_isaac as pilot
from test_approach_host import case
from test_offline_trial import setup
from test_score_wrist_sim import FakeEnv


def model_input(tmp_path, model):
    if model == "geometry":
        return None
    if model == "mlp":
        path = tmp_path/"mlp.npz"
        wrist_mlp.WristMLP(np.zeros((wrist_mlp.INPUTS, wrist_mlp.HIDDEN)), np.zeros(wrist_mlp.HIDDEN),
                           np.zeros((wrist_mlp.HIDDEN, 4)), np.zeros(4)).save(path)
        return path
    folder = tmp_path/model
    paths = ["model.pt"] if model == "act" else [
        "config.json", "bundle.json", "norm.json", "model.safetensors",
        *("processor/"+name for name in chunk_package.PROCESSOR)]
    for name in paths:
        (folder/name).parent.mkdir(parents=True, exist_ok=True)
        (folder/name).write_bytes(b"synthetic")
    return folder


@pytest.mark.parametrize("ordinal,model", list(enumerate(measured_package.MODELS, 14)))
def test_same_candidate_on_both_lanes(case, tmp_path, monkeypatch, ordinal, model):
    root, parent, kind, _, _, code = case
    primary = parent.parents[2]
    checkpoint = model_input(tmp_path, model)
    plan = trial.Comparison(ordinal, model, "measured", code, checkpoint)
    candidate = tmp_path/"comparison.zip"
    sha = measured_package.build(candidate, model, checkpoint)
    with ZipFile(candidate) as z:
        assert not any("slot" in name or "approach_start" in name for name in z.namelist())
    full, _ = offline_trial.reserve(primary, root, candidate, 18207, comparison=plan, steps=1800)
    launch = read(full/"launch.json")
    assert launch["image"] == plan.image and launch["steps"] == 1800
    assert launch["command"][-3:] == ["--steps", "1800", "--record-rgbd"]
    source = tmp_path/"source.tar"
    with tarfile.open(source, "w", format=tarfile.PAX_FORMAT, pax_headers={"comment": code}) as tar:
        for path in (*measured_package.sources(model), Path(trial.__file__),
                     Path(offline_trial.__file__), offline_trial.RUNNER):
            tar.add(path, arcname=str(path.relative_to(Path(trial.__file__).parents[2])))
    offline_publish.verify_source(launch, code, source, candidate, checkpoint)
    with pytest.raises(FileExistsError):
        offline_trial.reserve(root, primary, candidate, 18207, comparison=plan, steps=1800)
    with pytest.raises(ValueError, match="parent"):
        approach_host.reserve(root, parent, kind, plan.variant, candidate, code, comparison=plan)
    monkeypatch.setitem(trial.PARENTS, "r12", dict(parent=parent.name, parent_step=90,
        parent_launch_sha256=digest(parent/"launch.json"), receipt_sha256=digest(parent/kind/"receipt.json"),
        reference_sha256=digest(parent/(kind+".npz"))))
    branch = approach_host.reserve(root, parent, kind, plan.variant, candidate, code, comparison=plan)
    restored = read(branch/"launch.json")
    approach_host._verify_inputs(root, branch, restored)
    assert restored["steps"] == 1200 and restored["image"] == plan.image
    assert restored["zip_sha256"] == sha == launch["zip_sha256"]
    assert all(restored["files"]["bundle/"+k] == v for k, v in launch["files"].items())
    with pytest.raises(FileExistsError):
        approach_host.reserve(root, parent, kind, plan.variant, candidate, code, comparison=plan)
    # Run the installed adapter in a fresh interpreter. Only the GPU worker is stubbed.
    subprocess.run([sys.executable, "-c", """
import policy, sys
from types import SimpleNamespace
kind = sys.argv[1]
if kind in ('act', 'smol'):
    from wrist_control import chunk_runtime
    chunk_runtime.Local = lambda folder, name: SimpleNamespace(kind=name, reset=lambda: None)
agent = policy.load_policy(None, None, None)
agent.reset()
assert agent.variant == 'measured'
assert (agent.model is not None) == (kind == 'mlp')
assert getattr(agent.predictor, 'kind', None) == (kind if kind in ('act','smol') else None)
""", model], cwd=root/"participant"/branch.name/"bundle", check=True)


@pytest.mark.parametrize("profile,model,version", [("measured", "geometry", 14), ("bridge-left0", "mlp", 33)])
def test_fixed_practice_verifies_without_parent_or_slot(case, tmp_path, monkeypatch, profile, model, version):
    root, parent, kind, _, _, code = case
    candidate = tmp_path/"fresh.zip"
    checkpoint = model_input(tmp_path, model)
    measured_package.build(candidate, model, checkpoint, profile)
    monkeypatch.setitem(trial.PARENTS, "r12", dict(parent=parent.name, parent_step=90,
        parent_launch_sha256=digest(parent/"launch.json"), receipt_sha256=digest(parent/kind/"receipt.json"),
        reference_sha256=digest(parent/(kind+".npz"))))
    env = FakeEnv()

    class Practice:
        variant, kind = profile, "before-entry"
        window = deque(maxlen=100)

        def check(self, obs):
            return dict(accepted=True, reasons=[])

        def __call__(self, obs):
            self.window.append([True, True, False, "unknown", "unknown", "none", "none"])
            return np.full((2, 9), .05, np.float32)

        def summary(self):
            return dict(steps=len(env.actions), reviews=[])

        def milestones(self):
            return {}

    system_run = subprocess.run

    def simulate(command, **kwargs):
        if command[0] == "chmod":
            return system_run(command, **kwargs)
        assert kwargs["cwd"] == root
        run = root/approach_host.RUNS/Path(command[2]).parent.name
        approach_sim.run_trial(env, run/"result", Practice(), wrist_slot, pilot)
        print('WristEvidence {"steps":1200,"event":"boundary"}', file=kwargs["stdout"], flush=True)

    argv = ["--zip", str(candidate), "--model", model, "--code", code, "--version", str(version),
            "--variant", profile]
    if checkpoint:
        argv.extend(["--checkpoint", str(checkpoint)])
    monkeypatch.setattr(approach_host.sampler, "monitor", lambda *args: nullcontext())
    monkeypatch.setattr(approach_host.subprocess, "run", simulate)
    trial.main(["r12", "--official", str(parent.parents[2]), "--peer-official", str(root), *argv])
    run, = (root/approach_host.RUNS).iterdir()
    assert len(env.actions) == 1200
    assert read(run/"trial.json")["summary"]["reviews"][0]["extend"] is True
    # Only the closed run, candidate and installed sources remain visible.
    parent.rename(tmp_path/"old")
    (run/"slot").rename(tmp_path/"private")
    (run/"reference.npz").unlink()
    trial.main(["verify", "--run", str(run), *argv])
    path = run/"launch.json"
    path.chmod(0o640)
    path.write_text(json.dumps(dict(read(path), parent_step=91)))
    with pytest.raises(ValueError, match="parent"):
        trial.main(["verify", "--run", str(run), *argv])


def test_version_and_calibration_are_bound(setup, tmp_path):
    primary, peer, _ = setup
    with pytest.raises(ValueError):
        trial.Comparison(14, "mlp", "measured", "a"*40)
    with pytest.raises(ValueError):
        trial.Comparison(14, "geometry", "measured-low", "a"*40)
    plan = trial.Comparison(18, "geometry", "measured-low", "a"*40)
    archive = tmp_path/"measured.zip"
    measured_package.build(archive, "geometry", variant="measured-wide")
    with pytest.raises(ValueError, match="ZIP"):
        offline_trial.reserve(primary, peer, archive, 18207, comparison=plan, steps=1800)
    assert not (primary/"output/score-first").exists()


def test_full_cli_fixed_trace_and_local_verification(setup, tmp_path, monkeypatch):
    root, peer, _ = setup
    archive = tmp_path/"geometry.zip"
    measured_package.build(archive, "geometry")

    def simulate(tree, run, command, image):
        assert tree == root and command[-3:] == ["--steps", "1800", "--record-rgbd"]
        launch = read(run/"launch.json")
        assert launch["seed"] == 18207 and launch["steps"] == 1800
        n = 1800
        result = run/"result"
        episode = result/"episodes/test"
        episode.mkdir(parents=True)
        offline_trial.write(episode/"result.json", dict(valid=True, metadata=dict(
            source_commit=wrist_slot.CP3, seed=18207, prefix_steps=0, stage_instruction=None,
            policy_sha256=launch["files"]["policy.py"]), result=dict(
                raw_points=0, success=False, score_items=dict(first_sleeve=dict(points=0)))))
        with (episode/"samples.jsonl").open("w") as stream:
            for k in range(n+1):
                print(json.dumps(dict(time_s=k/20, gripper_holding=[False]*2, gripper_lifted=[False]*2,
                                      pickup_diagnostics=[dict(attached=False)]*2)), file=stream)
        (result/"frames").mkdir()
        for k in range(0, n+1, 4):
            (result/"frames"/f"{k:04d}.jpg").touch()
        np.savez(result/"actions.npz", actions=np.zeros((n, 2, 9), np.float32), inference_s=np.zeros(n))
        with pilot.rgbd_file(result/"rgbd.hdf5", n) as trace:
            trace.attrs.update(complete=True, n_obs=n+1, n_actions=n)
            trace["simulation_time_s"][:] = np.arange(n+1)/20
        offline_trial.write(result/"timing.json", dict(actions=n, prefix_steps=0, stage_instruction=None,
                            inference_s=0., policy_load_s=.1, loop_wall_s=300.))
        offline_trial.write(run/"resources.json", dict(wall_s=300., finished_kst="2026-12-15T21:00:00+09:00"))
        (run/"sim.log").write_text('WristEvidence {"steps":1200,"event":"boundary"}\n'
                                   'WristEvidence {"steps":1800,"event":"boundary"}\n')
        offline_trial.write(run/"quantitative.json", offline_trial.pilot.analyze(run))

    monkeypatch.setattr(offline_trial.sampler, "monitor", lambda *a: nullcontext())
    monkeypatch.setattr(offline_trial.pilot, "simulate", simulate)
    monkeypatch.setattr(offline_trial.performance, "analyze", lambda *a: {})
    argv = ["--zip", str(archive), "--model", "geometry", "--code", "b"*40, "--version", "14"]
    trial.main(["full", "--official", str(root), "--peer-official", str(peer), *argv])
    run, = (root/"output/score-first").iterdir()
    trial.main(["verify", "--run", str(run), *argv])
    (run/"sim.log").write_text("")
    with pytest.raises(ValueError, match="log"):
        trial.main(["verify", "--run", str(run), *argv])


def test_queued_model_use_not_counted_as_another_inference(tmp_path):
    log = tmp_path/"sim.log"
    with log.open("w") as stream:
        for k in range(3):
            print("WristCorrection", json.dumps(dict(step=k, kind="act", phase="trajectory_draw",
                  called=k == 0, applied=True, used=k > 0, change=.01 if k else 0.)), file=stream)
        print('WristEvidence {"steps":1200,"event":"boundary"}', file=stream)
    assert trial.activity(log, "act", 1200)["corrections"] == {
        "trajectory_draw": dict(called=1, applied=3, used=2)}
    with pytest.raises(ValueError):
        trial.activity(log, "geometry", 1200)
