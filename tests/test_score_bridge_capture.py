"""Opaque bridge snapshots between public observations and execution. CPU only."""
from collections import deque
import json

import h5py
import numpy as np
import pytest

from participant.score_first import approach_sim as sim, wrist_slot
from participant.table_pickup_pilot import eval_isaac as pilot
from test_approach_sim import practice
from test_score_wrist_sim import FakeEnv


def wrists(step=20, start=1):
    return dict(step=step, hold_intervals=10, tests=dict(
        left=dict(start=start, end=start+3, inward_mm=5.01, jaw="R1"),
        right=dict(start=start+3, end=start+7, inward_mm=6.21, jaw="R0")))


def elbows(step=56):
    # A later reacquisition has its own tests, distinct from the first wrist slot.
    return dict(wrists(step, start=21), elbow_started=40, observations=4,
                hem_mm=[-90., -74.2], blue_mm=[-130., -15.])


class PublicPractice:
    kind = "before-entry"

    def __init__(self, variant, requests):
        self.variant, self.requests = variant, requests
        self.window = deque(maxlen=100)
        self.tick = 0

    def check(self, obs):
        assert obs.keys() == pilot.RGBD_FIELDS.keys()
        return dict(accepted=True, reasons=[])

    def __call__(self, obs):
        assert self.tick < sim.FIXED
        assert obs.keys() == pilot.RGBD_FIELDS.keys()
        self.window.append([True, True, False, "unknown", "unknown", "none", "none"])
        self.tick += 1
        return np.full((2, 9), self.tick/2000, np.float32)

    def milestones(self):
        return self.requests.get(self.tick-1, {})

    def summary(self):
        return dict(steps=self.tick, reviews=[])


@pytest.fixture
def exercise(practice, capsys):
    _, run, _, meta, prepare = practice

    def launch(variant="bridge", requests=None, env=None):
        meta["variant"] = variant
        prepare()
        config = dict(meta, cp3=wrist_slot.CP3, purpose="development-approach", steps=sim.FIXED)
        (run/"launch.json").write_text(json.dumps(config))
        agent = PublicPractice(variant, requests if requests is not None else {
            20: dict(wrists=wrists()), 56: dict(elbows=elbows())})
        sim.run_trial(env or FakeEnv(), run/"result", agent, wrist_slot, pilot)
        (run/"sim.log").write_text(capsys.readouterr().out)
        return run

    return launch


@pytest.mark.parametrize("variant", ["bridge", "bridge-soft"])
def test_capture_once_before_stepping_and_reproduce_public_boundary(exercise, variant):
    env = FakeEnv()
    saved = []

    def save(*args):
        saved.append((len(env.actions), env.world.current_time))
        return env.save(*args)

    env.M.save_state_slot = save
    run = exercise(variant, env=env)
    assert saved == [(20, 2.5), (56, 4.3)]
    assert len(env.actions) == sim.FIXED == 1200
    assert len({sim.milestone_parent(run.name, n) for n in sim.MILESTONES}) == 2
    assert sim.milestone_parent(run.name, "wrists") != sim.milestone_parent("approach-abcdef012345", "wrists")
    verified = sim.verify_milestones(run, wrist_slot, pilot)
    assert list(verified) == ["wrists", "elbows"]
    for name, step in (("wrists", 20), ("elbows", 56)):
        folder = run/"milestones"/name
        record = json.loads((folder/"manifest.json").read_bytes())
        assert record["slot_parent"] == sim.milestone_parent(run.name, name)
        receipt = wrist_slot.verify_slot(folder/"slot_wrist.npz", parent=record["slot_parent"])
        assert receipt["step"] == record["step"] == step
        assert record["source_parent"] != record["slot_parent"]
        assert verified[name] == pilot.sha256(folder/"manifest.json")
        assert record["launch_sha256"] == pilot.sha256(run/"launch.json")
        assert record["source_receipt_sha256"] == pilot.sha256(run/"slot/receipt.json")
        assert record["reference_sha256"] == pilot.sha256(run/"reference.npz")
        assert not (run/"reference.npz").samefile(folder/"reference.npz")
        with np.load(folder/"boundary.npz", allow_pickle=False) as data:
            assert set(data.files) == pilot.RGBD_FIELDS.keys()
            assert data["simulation_time_s"] == env._start_time+step/20
            np.testing.assert_array_equal(data["previous_action"], env.actions[step-1])
            assert wrist_slot.obs_hash(dict(data)) == receipt["observation_sha256"]
    report = json.loads((run/"result/completion.json").read_bytes())
    assert report["status"] == "complete" and report["steps"] == 1200
    assert set(report["summary"]) == {"reviews", "steps"}
    with h5py.File(run/"result/rgbd.hdf5", "r") as trace:
        sim.verify_reviews(pilot, json.loads((run/"launch.json").read_bytes()), report, trace["gripper_close_command"])
    with np.load(run/"result/actions.npz", allow_pickle=False) as data:
        assert sorted(data.files) == ["actions", "inference_s"]
        np.testing.assert_array_equal(data["actions"], np.stack(env.actions))


def test_no_milestone_when_evidence_never_qualifies(exercise):
    run = exercise(requests={})
    assert not (run/"milestones").exists()
    assert sim.verify_milestones(run, wrist_slot, pilot) == {}


def test_verify_binds_slot_launch_log_reference_boundary_and_trace(exercise):
    run = exercise()
    folder = run/"milestones/wrists"
    for path in [run/"launch.json", run/"sim.log", *folder.iterdir()]:
        raw = path.read_bytes()
        path.write_bytes(b"" if path.name == "sim.log" else raw+b" ")
        with pytest.raises(ValueError):
            sim.verify_milestones(run, wrist_slot, pilot)
        path.write_bytes(raw)
    assert sim.verify_milestones(run, wrist_slot, pilot)
    with h5py.File(run/"result/rgbd.hdf5", "r+") as trace:
        trace["rgb"][20, 0, 0, 0, 0] = 7
    with pytest.raises(ValueError, match="public trace"):
        sim.verify_milestones(run, wrist_slot, pilot)


def test_no_slot_overwrite_on_repeat(exercise, practice):
    env = FakeEnv()
    with pytest.raises(ValueError, match="Repeated"):
        exercise(requests={20: dict(wrists=wrists()), 21: dict(wrists=wrists(21))}, env=env)
    assert len(env.actions) == 21
    folder = practice[1]/"milestones/wrists"
    assert json.loads((folder/"manifest.json").read_bytes())["step"] == 20


@pytest.mark.parametrize("issue", ["overlap", "same_jaw", "short_hold", "displacement", "wrong_step",
                                    "untrusted_key", "late_test", "elbows_first", "few", "early", "off_grid", "overstated", "hem", "nan"])
def test_invalid_requests_cannot_capture(issue):
    wrist = wrists()
    elbow = elbows()
    if issue == "overlap":
        wrist["tests"]["right"]["start"] = 3
    elif issue == "same_jaw":
        wrist["tests"]["right"]["jaw"] = "R1"
    elif issue == "short_hold":
        wrist["hold_intervals"] = 9
    elif issue == "displacement":
        wrist["tests"]["left"]["inward_mm"] = 4.99
    elif issue == "wrong_step":
        wrist["step"] += 1
    elif issue == "untrusted_key":
        wrist["state"] = "other"
    elif issue == "late_test":
        elbow["tests"]["right"]["end"] = 31
    elif issue == "few":
        elbow["observations"] = 3
    elif issue == "early":
        elbow["elbow_started"] = 44
    elif issue == "off_grid":
        elbow["elbow_started"] = 39
    elif issue == "overstated":
        wrist["hold_intervals"] = 13
    elif issue == "hem":
        elbow["hem_mm"][1] = -91.
    elif issue == "nan":
        elbow["blue_mm"][1] = float("nan")
    with pytest.raises(ValueError):
        sim._proof("wrists", 20, wrist, None)
        sim._proof("elbows", 56, elbow, None if issue == "elbows_first" else 20)
