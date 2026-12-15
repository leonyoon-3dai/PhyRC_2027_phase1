"""CPU-only practice from an opaque test slot, with real HDF5 boundaries."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import h5py
import numpy as np
import pytest

from participant.score_first import approach_sim as sim, wrist_slot
from participant.table_pickup_pilot import eval_isaac as pilot
from test_score_wrist_sim import FakeEnv, PARENT


@pytest.fixture
def practice(tmp_path, monkeypatch):
    for key, channels in (("rgb", 3), ("depth", 1), ("depth_valid", 1)):
        monkeypatch.setitem(pilot.RGBD_FIELDS, key, (pilot.RGBD_FIELDS[key][0], (5, 4, 4, channels)))
    name = "approach-123456789abc"
    here = tmp_path / "participant" / name
    run = tmp_path / "approach-practice" / name
    here.mkdir(parents=True)
    source = FakeEnv()
    frames = [source.reset(seed=18207)[0]]
    for _ in range(90):
        obs = source.step(np.zeros((2, 9), np.float32))[0]
        if source._step_id % 10 == 0:
            frames.append(obs)
    path = wrist_slot.save_slot(source, run / "slot", parent=PARENT, step=90,
                                observation_sha256=wrist_slot.obs_hash(obs))
    data = {key: np.stack([frame[key] for frame in frames]) for key in pilot.RGBD_FIELDS}
    data["steps"] = np.arange(0, 91, 10)
    meta = dict(run=name, parent=PARENT, kind="before-entry", variant="lower", parent_step=90,
                receipt_sha256=pilot.sha256(path.with_name("receipt.json")))

    def prepare():
        archive = run / "reference.npz"
        np.savez(archive, **data)
        archive.chmod(0o440)
        meta.setdefault("reference_sha256", pilot.sha256(archive))
        setup = here / "setup.json"
        setup.write_text(json.dumps(meta))
        setup.chmod(0o440)

    return here, run, data, meta, prepare


@pytest.mark.parametrize("n", [0, 600, 1800])
def test_practice_main(practice, monkeypatch, n):
    here, run, data, meta, prepare = practice
    prepare()
    env = FakeEnv()
    reviews = []

    def constructor(**options):
        assert options == dict(profile="actor_rgbd", initial_slot=run / "slot/slot_wrist.npz",
                               max_episode_steps=1801)
        return env

    class Practice:
        def __init__(self, reference, variant, kind):
            assert (variant, kind) == ("lower", "before-entry")
            assert reference.keys() == data.keys()

        def check(self, obs):
            assert not env.actions and obs.keys() == pilot.RGBD_FIELDS.keys()
            return dict(accepted=bool(n), reasons=[] if n else ["grip"])

        def __call__(self, obs):
            assert obs.keys() == pilot.RGBD_FIELDS.keys() and len(env.actions) < n
            return np.full((2, 9), .25, np.float32)

        def extend(self):
            reviews.append(len(env.actions))
            return len(env.actions) < n

        def summary(self):
            return dict(reviews=reviews)

    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setattr(sim, "__file__", str(here / "approach_sim.py"))
    monkeypatch.setattr(sim, "Path", lambda p: run.parent if p == "/output/approach-practice" else Path(p))
    for key, value in dict(PHYRC_SOURCE_COMMIT=wrist_slot.CP3, PHYRC_SOURCE_DIRTY="0",
                           HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1").items():
        monkeypatch.setenv(key, value)
    monkeypatch.setitem(sys.modules, "pilot", pilot)
    monkeypatch.setitem(sys.modules, "wrist_slot", wrist_slot)
    monkeypatch.setitem(sys.modules, "approach_start", SimpleNamespace(Practice=Practice))
    monkeypatch.setitem(sys.modules, "policy_cli", SimpleNamespace(install_failure_handler=lambda: None))
    monkeypatch.setitem(sys.modules, "Policy.environment", SimpleNamespace(DressingEnv=constructor))
    monkeypatch.setitem(sys.modules, "Env_Config.Randomization",
                        SimpleNamespace(spawn_randomization_enabled=lambda: True))
    sim.main()
    result = run / "result"
    report = json.loads((result / "completion.json").read_bytes())
    assert report["steps"] == len(env.actions) == n and env._closed
    assert report["sim_s"] == n/20 and report["check"]["accepted"] == bool(n)
    assert report["status"] == ("complete" if n else "rejected")
    assert report["summary"]["reviews"] == [s for s in (600, 900, 1200, 1500) if s <= n]
    assert report["observation_sha256"] == wrist_slot.obs_hash(env._last_observation)
    assert len(list((result / "frames").glob("*.jpg"))) == n//4+1
    with np.load(result / "actions.npz", allow_pickle=False) as recorded:
        assert recorded["actions"].dtype == np.float32
        np.testing.assert_array_equal(recorded["actions"], np.array(env.actions).reshape(-1, 2, 9))
        pilot.verify_rgbd(result / "rgbd.hdf5", recorded["actions"])
    with h5py.File(result / "rgbd.hdf5") as trace:
        assert trace.attrs["branch"] and trace.attrs["capacity"] == 1800


@pytest.mark.parametrize("fault", ["receipt_sha256", "reference_sha256", "parent_step", "clock", "frame", "seed"])
def test_refuse_mismatched_inputs(practice, fault):
    here, run, data, meta, prepare = practice
    if fault == "clock":
        data["simulation_time_s"][1] += .01
    elif fault == "frame":
        data["rgb"][-1] += 1
    elif fault == "seed":
        data["seed"] = np.array(18207)
    else:
        meta[fault] = 91 if fault == "parent_step" else "0"*64
    prepare()
    with pytest.raises(ValueError):
        sim.inputs(here, run, wrist_slot, pilot)


def test_invalid_action_never_dispatched(tmp_path):
    class Invalid:
        def check(self, obs):
            return dict(accepted=True, reasons=[])

        def __call__(self, obs):
            return np.full((2, 9), np.nan, np.float32)

    env = FakeEnv()
    with pytest.raises(ValueError, match="action"):
        sim.run_trial(env, tmp_path / "result", Invalid(), wrist_slot, pilot)
    assert not env.actions and not (tmp_path / "result/completion.json").exists()


@pytest.mark.parametrize("fault", ["clock", "private"])
def test_bad_boundary_stops_before_next_call(tmp_path, fault):
    class Faulty(FakeEnv):
        def step(self, action):
            obs, *other = super().step(action)
            if fault == "clock":
                obs["simulation_time_s"] += .001
            else:
                obs["private"] = object()
            return obs, *other

    class Practice:
        def check(self, obs):
            return dict(accepted=True, reasons=[])

        def __call__(self, obs):
            assert obs.keys() == pilot.RGBD_FIELDS.keys() and not env.actions
            return np.zeros((2, 9), np.float32)

    env = Faulty()
    with pytest.raises(ValueError, match="time/action|observation fields"):
        sim.run_trial(env, tmp_path / "result", Practice(), wrist_slot, pilot)
    assert len(env.actions) == 1 and not (tmp_path / "result/completion.json").exists()
