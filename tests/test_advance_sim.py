"""A tiny synthetic camera rig exercises the exact new-episode runner on CPU."""
import json
from types import SimpleNamespace

import h5py
import numpy as np
import pytest

from participant.score_first import advance_sim as sim, wrist_slot
from participant.table_pickup_pilot import eval_isaac as pilot
from test_score_wrist_sim import FakeEnv


class Session:
    active = False

    def __init__(self, env):
        self.env = env
        self.events = []

    def start(self, context):
        assert not self.active and self.env._step_id == 0 and not self.env.actions
        self.active = True
        self.events.append(context)

    def finish(self, **reason):
        assert self.active
        self.active = False
        self.events.append(reason)
        return dict(valid=bool(self.env.actions))


@pytest.fixture
def rig(tmp_path, monkeypatch):
    for key, channels in (("rgb", 3), ("depth", 1), ("depth_valid", 1)):
        monkeypatch.setitem(pilot.RGBD_FIELDS, key, (pilot.RGBD_FIELDS[key][0], (5, 4, 4, channels)))
    monkeypatch.setattr(sim, "STEPS", 8)
    run = tmp_path / "approach-aaaaaaaaaaaa"
    run.mkdir()
    meta = dict(run=run.name, local_sleeve_diagnostic=True, ordinal=87, source="r82", source_run="approach-123456abcdef",
                variant="advance-00", parent="dev18207_987654000000", parent_step=800, kind="wrists",
                parent_launch_sha256="a"*64, manifest_sha256="f"*64)
    env = FakeEnv()
    session = Session(env)

    class Agent:
        variant = meta["variant"]
        accepted = True
        action = np.full((2, 9), .1, np.float32)

        def check(self, obs):
            assert session.active and env._step_id == 0
            assert obs.keys() == pilot.RGBD_FIELDS.keys()
            return dict(accepted=self.accepted, reasons=[] if self.accepted else ["pose drift"])

        def __call__(self, obs):
            assert session.active and self.accepted and set(obs) == set(pilot.RGBD_FIELDS)
            assert env._step_id < 8
            return self.action

        def milestones(self):
            return {}

        def summary(self):
            return dict(variant=self.variant, steps=len(env.actions))

    return SimpleNamespace(env=env, result=run / "result", agent=Agent(), slot=wrist_slot, pilot=pilot,
                           session=session, meta=meta)


@pytest.mark.parametrize("accept", [False, True])
def test_one_new_clock_through_terminal_frame(rig, accept):
    rig.agent.accepted = accept
    sim.run_trial(**vars(rig))
    n = 8 if accept else 0
    assert len(rig.env.actions) == n and not rig.session.active
    start, finish = rig.session.events
    assert start["purpose"] == "approach_sleeve_diagnostic" and start["leaderboard_eligible"] is False
    assert all(start[k] == rig.meta[k] for k in sim.CONTEXT)
    status = "complete" if accept else "rejected"
    assert finish == {"reason": "development_approach_" + status}
    end = json.loads((rig.result / "completion.json").read_bytes())
    assert end["steps"] == n and end["sim_s"] == n/20 and end["status"] == status
    assert sorted(p.name for p in (rig.result / "frames").iterdir()) == [f"{i:04d}.jpg" for i in range(0, n+1, 4)]
    with h5py.File(rig.result / "rgbd.hdf5", "r") as f, np.load(rig.result / "actions.npz") as data:
        assert f.attrs["complete"] and f.attrs["n_obs"] == n+1
        assert f["actions"].shape == (n, 2, 9)
        assert np.array_equal(f["previous_action"][1:], data["actions"])
        assert data["inference_s"].shape == (n,)
        assert wrist_slot.obs_hash({k: f[k][n] for k in pilot.RGBD_FIELDS}) == end["observation_sha256"]


@pytest.mark.parametrize("issue", ["nan", "float64", "range", "marker"])
def test_failed_trial_closes_scorer_without_dispatching(rig, issue):
    if issue == "nan":
        rig.agent.action.fill(np.nan)
    if issue == "float64":
        rig.agent.action = rig.agent.action.astype(float)
    if issue == "range":
        rig.agent.action.fill(1.1)
    if issue == "marker":
        rig.agent.milestones = lambda: {"elbows": {"step": 0}}
    with pytest.raises(ValueError):
        sim.run_trial(**vars(rig))
    assert not rig.session.active and not rig.env.actions
    assert rig.session.events[-1] == dict(reason="development_approach_aborted", valid=False, take_final=False)
    assert not (rig.result / "completion.json").exists()


def test_no_unscored_start(rig):
    rig.meta["local_sleeve_diagnostic"] = False
    with pytest.raises(ValueError):
        sim.run_trial(**vars(rig))
    assert not rig.result.exists() and not rig.session.events
