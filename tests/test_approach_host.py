"""CPU-only launch checks with an opaque slot, sparse public trace and stubbed Docker."""
from contextlib import contextmanager, nullcontext
import fcntl
import json
import os
import re
import stat
import subprocess
from unittest.mock import Mock
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import approach_host as host, approach_publish, presentation_package, wrist_slot
from participant.score_first.check_zip import digest, read
from participant.table_pickup_pilot import eval_isaac as pilot
from test_offline_trial import setup
from test_score_wrist_sim import FakeEnv


@pytest.fixture
def case(tmp_path, setup, monkeypatch):
    primary, root, _ = setup
    archive = tmp_path/"r12.zip"
    presentation_package.build(archive)
    parent, _ = host.offline_trial.reserve(primary, root, archive, 18207, review_wrists=True)
    for key, channels in (("rgb", 3), ("depth", 1), ("depth_valid", 1)):
        monkeypatch.setitem(pilot.RGBD_FIELDS, key, (pilot.RGBD_FIELDS[key][0], (5, 4, 4, channels)))
    source = FakeEnv()
    frames = [source.reset(seed=18207)[0]]
    for _ in range(90):
        frames.append(source.step(np.zeros((2, 9), np.float32))[0])
    trace = {key: [frame[key] for frame in frames] for key in pilot.RGBD_FIELDS}
    pilot.save_approach(wrist_slot, source, parent, frames[-1], 90, "trajectory_present", set(), trace)
    # No completed parent trial, timing file, score or readable live HDF5 is available.
    (parent/"result").mkdir()
    (parent/"result/rgbd.hdf5").write_bytes(b"still in progress")
    return root, parent, "before-entry", "lower", archive, "a"*40


def test_frozen_practice_with_live_parent_and_duplicate_guard(case):
    root, parent, kind, variant, archive, code = case
    primary = parent.parents[2]
    with (primary/"output/score-first.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        mask = os.umask(0o077)
        try:
            run = host.reserve(*case)
        finally:
            os.umask(mask)
    entry = root/"participant"/run.name
    assert run.parent == root/"output/approach-practice" and re.fullmatch("approach-[0-9a-f]{12}", run.name)
    launch, meta = read(run/"launch.json"), read(entry/"setup.json")
    assert meta.items() <= launch.items()
    assert set(meta) == {"run", "parent", "kind", "variant", "code", "receipt_sha256",
                         "reference_sha256", "parent_step", "zip_sha256", "started_kst"}
    assert meta["parent"] == parent.name and meta["parent_step"] == 90 and meta["variant"] == variant
    assert meta["code"] == code and meta["zip_sha256"] == digest(archive)
    assert meta["kind"] == kind and meta["started_kst"].endswith("+09:00")
    assert meta["receipt_sha256"] == digest(parent/kind/"receipt.json")
    assert meta["reference_sha256"] == digest(parent/(kind+".npz"))
    assert str(root.parent) not in json.dumps(launch)
    assert (run/"slot/slot_wrist.npz").read_bytes() == b"opaque synthetic slot"
    assert not (run/"slot/slot_wrist.npz").samefile(parent/kind/"slot_wrist.npz")
    assert not (entry/"bundle/policy.py").exists()
    assert digest(entry/"hold_entry.py") == digest(host.HERE/"hold_entry.py")
    for path, sha in read(parent/"launch.json")["files"].items():
        if path.startswith("wrist_control/"):
            assert digest(entry/"bundle"/path) == sha
    for path in (entry/"setup.json", run/"reference.npz", run/"slot/receipt.json", run/"slot/slot_wrist.npz"):
        assert stat.S_IMODE(path.stat().st_mode) == 0o440
    for directory in (entry.parent, entry, entry/"bundle", entry/"bundle/wrist_control", run.parent, run/"slot"):
        assert directory.stat().st_mode & 0o050 == 0o050
    assert stat.S_IMODE(run.stat().st_mode) == 0o770
    with pytest.raises(FileExistsError):
        host.reserve(*case)
    (primary/host.RUNS).mkdir()
    run.rename(primary/host.RUNS/run.name)
    with pytest.raises(FileExistsError):
        host.reserve(*case[:-1], "b"*40)
    other = host.reserve(root, parent, kind, "nominal", archive, code)
    assert other.name != run.name


@pytest.mark.parametrize("fault", ["receipt", "zip", "reference", "seed", "variant", "same_tree"])
def test_bad_inputs_leave_no_reservation(case, fault):
    root, parent, kind, variant, archive, code = case
    if fault == "receipt":
        (parent/kind/"slot_wrist.npz").write_bytes(b"changed")
    elif fault == "zip":
        with ZipFile(archive, "a") as z:
            z.comment = b"same modules but different archive"
    elif fault == "reference":
        path = parent/(kind+".npz")
        path.chmod(0o640)
        with np.load(path, allow_pickle=False) as data:
            changed = dict(data)
        changed["rgb"][-1] += 1
        np.savez(path, **changed)
    elif fault == "seed":
        path = parent/"launch.json"
        path.write_text(json.dumps(dict(read(path), seed=42)))
    elif fault == "variant":
        variant = "unauthorized"
    else:
        root = parent.parents[2]
    with pytest.raises(ValueError):
        host.reserve(root, parent, kind, variant, archive, code)
    assert not list((root/host.RUNS).glob("*"))
    assert not list((root/"participant").glob("approach-*"))


def evidence(run, steps):
    result = run/"result"
    (result/"frames").mkdir(parents=True)
    for i in range(0, steps+1, 4):
        (result/"frames"/f"{i:04d}.jpg").write_bytes(b"synthetic")
    actions = np.full((steps, 2, 9), .2, dtype=np.float32)
    np.savez(result/"actions.npz", actions=actions)
    with pilot.rgbd_file(result/"rgbd.hdf5", host.approach_sim.LIMIT) as trace:
        trace["simulation_time_s"][:steps+1] = np.arange(steps+1)/20
        trace.attrs.update(n_actions=steps, n_obs=steps+1)
        trace["actions"][:steps] = actions
        trace["previous_action"][1:steps+1] = actions
        final = wrist_slot.obs_hash({key: trace[key][steps] for key in pilot.RGBD_FIELDS})
        host.approach_sim.finish(trace, steps)
    host.offline_trial.write(result/"completion.json", dict(
        status="complete" if steps else "rejected", steps=steps, sim_s=steps/20, elapsed_s=.001,
        observation_sha256=final, summary={}, check=dict(accepted=bool(steps), reasons=[] if steps else ["grip"])))


@pytest.mark.parametrize("variant,steps", [
    ("lower", 0), ("lower", 600), ("lower", 900), ("lower", 1800),
    ("retain", 0), ("retain-low", 1200),
])
def test_blocking_execution_and_telemetry(case, monkeypatch, variant, steps):
    root, parent, kind, _, archive, code = case
    run = host.reserve(root, parent, kind, variant, archive, code)
    events = []

    @contextmanager
    def monitor(current, entry, output):
        mailbox = output/("v9port-"+(entry/"port.txt").read_text())
        assert current == run and host.sampler._progress(run, mailbox)["req"] == -1
        events.append("started")
        yield
        (run/"performance-samples.jsonl").touch()
        (run/"performance-gpu.csv").touch()
        events.append("stopped")

    def simulate(command, *, cwd, check, env, stdout, stderr):
        assert command == ["./run.sh", "python", f"/project/participant/{run.name}/approach_sim.py"]
        assert cwd == root and check and env["PHYRC_IMAGE"] == host.check_zip.BASE
        assert stderr == subprocess.STDOUT
        print("sim", file=stdout)
        events.append("ran")
        evidence(run, steps)
        if steps == 1200:
            with pytest.raises(ValueError, match="Missing practice review"):
                host._completion(run)
            path = run/"result/completion.json"
            samples = [[False, False, False, "unknown", "unknown", "none", "none"] for _ in range(100)]
            review = host.approach_sim._review(pilot, steps, samples, False)
            summary = dict(steps=steps, reviews=[review])
            path.write_text(json.dumps(dict(read(path), summary=summary)))

    monkeypatch.setattr(host.sampler, "monitor", monitor)
    monkeypatch.setattr(host.performance, "summarize", lambda samples, gpu, n: dict(steps=n))
    monkeypatch.setattr(host.subprocess, "run", simulate)
    report = host.execute(root, run)
    assert report == read(run/"result/completion.json")
    assert events == ["started", "ran", "stopped"]
    assert report["status"] == ("complete" if steps else "rejected")
    assert read(run/"trial.json")["steps"] == read(run/"performance.json")["steps"] == steps
    assert read(run/"trial.json")["trace_sha256"] == digest(run/"result/rgbd.hdf5")
    if steps in (600, 1200):
        row = approach_publish._row(run)
        assert row["verified"] and row["scored"] is False and row["sim_s"] == steps/20
        assert "samples" not in json.dumps(row)
    assert (run/"sim.log").read_text() == "sim\n"
    with pytest.raises(FileExistsError):
        host.execute(root, run)
    assert events == ["started", "ran", "stopped"]


@pytest.mark.parametrize("fault", ["entry", "image", "command", "runtime", "horizon", "status", "actions"])
def test_detect_failures_and_preserve_log(case, monkeypatch, fault):
    root = case[0]
    run = host.reserve(*case)
    if fault == "entry":
        path = root/"participant"/run.name/"approach_sim.py"
        path.chmod(0o640)
        path.write_text("changed")
    elif fault == "image":
        host.check_zip.capture.return_value = "changed"
    elif fault == "command":
        path = run/"launch.json"
        path.chmod(0o640)
        path.write_text(json.dumps(dict(read(path), command=["other"])))

    def simulate(*args, **kwargs):
        if fault == "runtime":
            raise subprocess.CalledProcessError(1, args[0])
        evidence(run, 601 if fault == "horizon" else 600)
        if fault == "status":
            path = run/"result/completion.json"
            path.write_text(json.dumps(dict(read(path), status="rejected")))
        elif fault == "actions":
            np.savez(run/"result/actions.npz", actions=np.zeros((600, 2, 9), np.float32))

    monkeypatch.setattr(host.sampler, "monitor", lambda *args: nullcontext())
    call = Mock(side_effect=simulate)
    monkeypatch.setattr(host.subprocess, "run", call)
    with pytest.raises((ValueError, subprocess.CalledProcessError)):
        host.execute(root, run)
    assert call.call_count == (0 if fault in ("entry", "image", "command") else 1)
    status = read(run/"trial.json")
    assert not status["complete"] and status["status"] == "failed"
    assert status["error"] == ("CalledProcessError" if fault == "runtime" else "ValueError")
