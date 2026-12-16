"""CPU-only launch, camera, scorer and chained slot checks on synthetic records."""
from datetime import datetime
import json
from pathlib import Path
import shutil
import tarfile
from types import SimpleNamespace

import numpy as np
from PIL import Image
import pytest

from participant.score_first import advance_trial as trial, advance_package, recovery_package
from participant.score_first import advance_sim as sim, approach_sim, wrist_slot
from participant.score_first.check_zip import digest
from participant.table_pickup_pilot import eval_isaac as pilot
from test_approach_score import practice
from test_measured_trial import model_input
from test_score_sleeve_score import write
from test_score_wrist_sim import FakeEnv


CODE = "f" * 40


def proof(step, *, elbows=False):
    row = dict(step=step, tests=dict(left=dict(start=1, end=8, inward_mm=6., jaw="R1"),
                                    right=dict(start=20, end=32, inward_mm=6., jaw="R0")),
               hold_intervals=10)
    if elbows:
        row.update(elbow_started=80, observations=4, hem_mm=[-10, -15], blue_mm=[-30, -10])
    return row


def fake_source(peer, key, monkeypatch):
    name, step, _ = sim.WRISTS[key]
    parent = peer / trial.RUNS / name
    folder = parent / "milestones/wrists"
    alias = approach_sim.milestone_parent(name, "wrists")
    env = FakeEnv()
    env.reset(seed=18207)
    env._step_id = step-1
    boundary = env.step(np.zeros((2, 9), np.float32))[0]
    wrist_slot.save_slot(env, folder, step=step, parent=alias, observation_sha256=wrist_slot.obs_hash(boundary))
    np.savez_compressed(folder / "boundary.npz", **boundary)
    steps = np.array([0, *range(804, 885, 10)], np.int64)
    frames = {k: np.zeros((len(steps), *shape), d) for k, (d, shape) in pilot.RGBD_FIELDS.items()}
    frames["simulation_time_s"][:] = 1.5 + steps/20
    np.savez_compressed(folder / "reference.npz", steps=steps, **frames)
    monkeypatch.setattr(sim, "REFERENCE_SHA256", digest(folder / "reference.npz"))
    variant = "bridge-carry3"
    launch = dict(run=name, ordinal=int(key[1:]), purpose="development-approach",
                  cp3=trial.check_zip.CP3, image=trial.check_zip.BASE, image_id=trial.IMAGE_ID,
                  kind="before-entry", parent="dev18207_000000000000", parent_step=884,
                  reference_sha256=sim.REFERENCE_SHA256, receipt_sha256="a"*64, variant=variant, steps=1200)
    launch_sha = write(parent / "launch.json", launch)
    record = dict(complete=True, steps=1200, status="complete", launch_sha256=launch_sha)
    monkeypatch.setitem(trial.TRIAL_PINS, key, write(parent / "trial.json", record))
    manifest = approach_sim._manifest(parent, folder, "wrists", variant, proof(step), wrist_slot, pilot)
    monkeypatch.setitem(sim.WRISTS, key, (name, step, write(folder / "manifest.json", manifest)))
    return parent


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root, peer = tmp_path / "secondary", tmp_path / "primary"
    (root / "output").mkdir(parents=True)
    monkeypatch.setattr(trial, "_image", lambda _: trial.IMAGE_ID)
    weights = model_input(tmp_path, "mlp")
    for module in (advance_package, recovery_package):
        monkeypatch.setattr(module, "WEIGHTS_SHA256", digest(weights))
    archive = tmp_path / "a.zip"
    advance_package.build(archive, weights, "advance-00", practice=True)
    parent = fake_source(peer, "r82", monkeypatch)
    return SimpleNamespace(root=root, peer=peer, parent=parent, archive=archive, weights=weights)


def reserve(s, key="r82", ordinal=87, variant="advance-00"):
    return trial.reserve(s.root, s.peer, key, ordinal, variant, s.archive, s.weights, CODE)


def test_validated_practice_with_distinct_poses(setup, tmp_path, monkeypatch):
    s = setup
    run = reserve(s)
    launch = trial._read(run / "launch.json")
    trial._dispatch(s.root, run, launch)
    assert launch["parent_step"] == 800 and launch["source"] == "r82" and launch["kind"] == "wrists"
    assert launch["local_sleeve_diagnostic"] and launch["steps"] == 1200
    source = tmp_path / "source.tar"
    with tarfile.open(source, "w", pax_headers={"comment": CODE}) as out:
        for path in trial.sources():
            out.add(path, arcname=path.relative_to(trial.HERE.parents[1]))
    trial.verify_source(launch, CODE, source, s.archive, s.weights)
    with pytest.raises(ValueError):
        trial.verify_source(launch, "a"*40, source, s.archive, s.weights)
    with pytest.raises(FileExistsError):
        reserve(s, ordinal=88)
    fake_source(s.peer, "r80", monkeypatch)
    with pytest.raises(FileExistsError):
        reserve(s, "r80", 87)
    other = reserve(s, "r80", 88)
    assert trial._read(other / "launch.json")["parent_step"] == 951
    (run / "slot/slot_wrist.npz").chmod(0o600)
    with pytest.raises(ValueError):
        trial._dispatch(s.root, run, launch)


@pytest.mark.parametrize("bad", ["unapproved", "slot", "weights", "other-mode", "trial", "image"])
def test_malformed_launch_leaves_no_trial(setup, tmp_path, monkeypatch, bad):
    s = setup
    if bad == "slot":
        p = s.parent / "milestones/wrists/slot_wrist.npz"
        p.chmod(0o600)
        p.write_bytes(b"wrong")
    if bad == "weights":
        s.weights.write_bytes(b"wrong")
    if bad == "other-mode":
        s.archive = tmp_path / "b.zip"
        advance_package.build(s.archive, s.weights, "advance-00", practice=False)
    if bad == "trial":
        write(s.parent / "trial.json", {})
    if bad == "image":
        monkeypatch.setattr(trial, "_image", lambda _: "changed")
    with pytest.raises((ValueError, KeyError)):
        reserve(s, key="r81" if bad == "unapproved" else "r82")
    assert not list((s.root / trial.RUNS).glob("*/launch.json"))


def closed(run, tmp_path, monkeypatch, *, accepted, elbows):
    """Produce sparse, full-size evidence and real CP3 arithmetic on synthetic samples."""
    launch = trial._read(run / "launch.json")
    result = run / "result"
    frames = result / "frames"
    frames.mkdir(parents=True)
    n = 1200 if accepted else 0
    summary = dict(steps=n, variant=launch["variant"], first_tests={}, first_elbow=80 if elbows else None,
                   first_elbows=100 if elbows else None, max_visible_intervals=[10]*3,
                   max_tested_intervals=[10]*3, dual_s=.5, elbows_stable=elbows)
    check = dict(accepted=accepted, reasons=[] if accepted else ["grip"], jaw_delta_mm=[0., 0.],
                 base_angle_deg=[0., 0.], cloth_views=[[], []], rim_delta_mm=None)
    monkeypatch.setattr(trial.advance_entry, "_compare", lambda before, obs: check)
    lines = []
    with pilot.rgbd_file(result / "rgbd.hdf5", 1200) as trace:
        trace["simulation_time_s"][:n+1] = 1.5 + np.arange(n+1)/20
        trace["gripper_close_command"][:n+1] = True
        if elbows:
            env = FakeEnv()
            env.reset(seed=18207)
            seen = {}
            for key, step in (("wrists", 50), ("elbows", 100)):
                row = proof(step, elbows=key == "elbows")
                agent = SimpleNamespace(milestones=lambda: {key: row}, summary=lambda: summary)
                env._step_id = step-1
                obs = env.step(np.zeros((2, 9), np.float32))[0]
                for field in obs:
                    trace[field][step] = obs[field]
                lines.append(("WristStage", dict(stage=key, **row)))
                sim._capture(env, run, agent, wrist_slot, pilot, trace, step, obs, seen)
            lines.append(("BridgeMilestone", dict(name="elbows", step=100,
                         manifest_sha256=digest(run / "milestones/elbows/manifest.json"))))
        trace.attrs.update(n_obs=n+1, n_actions=n)
        approach_sim.finish(trace, n, 1200)
        final = wrist_slot.obs_hash({k: trace[k][n] for k in pilot.RGBD_FIELDS})
    np.savez(result / "actions.npz", actions=np.zeros((n, 2, 9), np.float32), inference_s=np.zeros(n))
    Image.new("RGB", (1280, 256)).save(frames / "0000.jpg", quality=92)
    for i in range(4, n+1, 4):
        shutil.copyfile(frames / "0000.jpg", frames / f"{i:04d}.jpg")
    if n:
        lines.extend(("AdvanceEvidence", dict(summary, steps=i)) for i in range(100, n+1, 100))
        lines.append(("WristEvidence", dict(summary, event="boundary")))
    (run / "sim.log").write_text("".join(f"{label} {json.dumps(row)}\n" for label, row in lines))
    end = dict(status="complete" if accepted else "rejected", steps=n, sim_s=n/20, elapsed_s=0.,
               check=check, summary=summary, observation_sha256=final)
    completion = write(result / "completion.json", end)
    write(run / "trial.json", dict(**end, complete=True, **trial.measured_trial.evidence(run),
                                  trace_sha256=digest(result / "rgbd.hdf5"), completion_sha256=completion,
                                  wall_s=1., finished_kst=datetime.now(trial.KST).isoformat()))
    _, folder = practice(tmp_path / "scorer", rejected=not accepted, exits={0: ["right"], 100: ["left"]})
    report = trial._read(folder / "result.json")
    report["metadata"].update(run=run.name, **{k: launch[k] for k in sim.CONTEXT})
    write(folder / "result.json", report)
    shutil.copytree(folder.parent, result / "episodes")
    write(run / "sleeve-score.json", trial.advance_score.audit(run))


@pytest.mark.parametrize("accepted, elbows", [(False, False), (True, False), (True, True)])
def test_advance_verification_and_fresh_elbows(setup, tmp_path, monkeypatch, accepted, elbows):
    s = setup
    run = reserve(s)
    closed(run, tmp_path, monkeypatch, accepted=accepted, elbows=elbows)
    result = trial.verify(run, s.archive, s.weights, CODE)
    diag = result["diagnostic"]
    assert result["verified"] and result["steps"] == (1200 if accepted else 0)
    assert diag["valid"] is accepted and not diag["leaderboard_eligible"]
    assert diag["initial_sleeve_points"] == (5 if accepted else None)
    assert diag["continuation_sleeve_points"] == (5 if accepted else None)
    assert bool(result["milestones"]) is elbows
    if elbows:
        s.archive = tmp_path / "sleeve.zip"
        advance_package.build(s.archive, s.weights, "advance-10", practice=True)
        child = reserve(s, "r87", 88, "advance-10")
        launch = trial._read(child / "launch.json")
        assert launch["kind"] == "elbows" and launch["parent_step"] == 100
        assert launch["source_run"] == run.name and launch["manifest_sha256"] == result["milestones"]["elbows"]
        (run / "milestones/elbows/manifest.json").write_text("{}")
        with pytest.raises(ValueError):
            trial.check_source(s.peer, "r87", secondary=s.root)
    else:
        with pytest.raises(ValueError):
            trial.check_source(s.peer, "r87", secondary=s.root)
        write(run / "sleeve-score.json", dict(diag, continuation_sleeve_points=10))
        with pytest.raises(ValueError):
            trial.verify(run, s.archive, s.weights, CODE)


def test_one_dispatch_and_invalid_score_cross_check(setup, tmp_path, monkeypatch):
    """Exercise the host command boundary without invoking Docker, Isaac or a telemetry process."""
    from contextlib import nullcontext
    s = setup
    run = reserve(s)
    closed(run, tmp_path, monkeypatch, accepted=False, elbows=False)
    result = (run / "result").rename(tmp_path / "canned")
    for key in ("trial.json", "sim.log", "sleeve-score.json"):
        (run / key).unlink()

    def simulate(command, *, cwd, env, stdout, check, stderr):
        assert command == trial.approach_host._command(run.name) and cwd == s.root
        assert check and env["PHYRC_IMAGE"] == trial.check_zip.BASE and stdout.name == str(run / "sim.log")
        result.rename(run / "result")

    monkeypatch.setattr(trial.sampler, "monitor", lambda *args: nullcontext())
    monkeypatch.setattr(trial.subprocess, "run", simulate)
    trial.execute(s.root, run)
    assert trial.verify(run, s.archive, s.weights, CODE)["status"] == "rejected"
    with pytest.raises(ValueError):
        trial.execute(s.root, run)
    report, = (run / "result/episodes").glob("*/result.json")
    data = trial._read(report)
    data["metadata"]["source"] = "r80"
    write(report, data)
    with pytest.raises(ValueError):
        trial.advance_score.audit(run)


def test_failed_dispatch_is_closed_and_not_repeated(setup, monkeypatch):
    from contextlib import nullcontext
    run = reserve(setup)

    def interrupted(*args, **kwargs):
        raise RuntimeError("synthetic interruption")

    monkeypatch.setattr(trial.sampler, "monitor", lambda *args: nullcontext())
    monkeypatch.setattr(trial.subprocess, "run", interrupted)
    with pytest.raises(RuntimeError):
        trial.execute(setup.root, run)
    failed = trial._read(run / "trial.json")
    assert failed["status"] == "failed" and not failed["complete"] and failed["error"] == "RuntimeError"
    assert not (run / "sleeve-score.json").exists()
    with pytest.raises(ValueError):
        trial.execute(setup.root, run)
