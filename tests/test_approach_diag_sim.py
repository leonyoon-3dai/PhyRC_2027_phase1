"""CPU-only CP3 EvaluationSession with synthetic physics, slots and RGB-D."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from participant.score_first import approach_sim as sim, wrist_slot
from participant.table_pickup_pilot import eval_isaac as pilot
from src.PhyRC_Sim.Policy import evaluation_live as live
from test_approach_sim import practice
from test_score_sleeve_score import sample
from test_score_wrist_sim import FakeEnv


class ClockEnv(FakeEnv):
    def __init__(self):
        super().__init__()
        self.backend = SimpleNamespace(world=self.world)
        self.world.get_physics_dt = lambda: 1/240
        self.world._physics_context = SimpleNamespace(_physics_sim_interface=self)
        self.callback = None

    def subscribe_physics_on_step_events(self, *, pre_step, order, on_update):
        assert not pre_step and order == 200
        self.callback = on_update
        return on_update

    def step(self, row):
        result = super().step(row)
        if self.callback:
            for _ in range(12):
                self.callback(1/240)
        return result


@pytest.fixture
def diagnostic(practice, monkeypatch):
    here, run, data, meta, prepare = practice
    env = ClockEnv()
    state = SimpleNamespace(failure=None, accepted=True)

    def measure(physical):
        assert env._step_id == len(env.actions)  # reset precedes sampling
        if state.failure == "measurement" and env.actions:
            raise RuntimeError("lost sensor")
        record = sample(len(env.actions))
        record["wrist_in_sleeve"]["left"] = True
        return record

    measurements = SimpleNamespace(metadata={}, contact=lambda _: True, measure=measure,
                                   physical_sample=lambda: (None, [False]*2, False, [False]*2))
    monkeypatch.setattr(live, "IsaacMeasurements", lambda *args: measurements)
    monkeypatch.setattr(sim, "LIMIT", 4)
    monkeypatch.setattr(sim, "REVIEWS", (2,))

    class Practice:
        def __init__(self, reference, variant, kind):
            assert reference.keys() == data.keys()
            self.variant, self.kind = variant, kind

        def check(self, obs):
            assert obs.keys() == pilot.RGBD_FIELDS.keys()
            return dict(accepted=state.accepted, reasons=[] if state.accepted else ["grip"])

        def __call__(self, obs):
            assert obs.keys() == pilot.RGBD_FIELDS.keys()
            if state.failure == "policy" and env.actions:
                raise RuntimeError("policy error")
            return np.full((2, 9), .25, np.float32)

        def extend(self):
            return state.failure != "early"

        def summary(self):
            return dict(steps=len(env.actions))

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
    monkeypatch.setitem(sys.modules, "Policy.environment", SimpleNamespace(DressingEnv=lambda **kw: env))
    monkeypatch.setitem(sys.modules, "Policy.evaluation_live", live)
    monkeypatch.setitem(sys.modules, "Env_Config.Randomization",
                        SimpleNamespace(spawn_randomization_enabled=lambda: True))
    meta["local_sleeve_diagnostic"] = True
    return run / "result", env, meta, state, prepare


@pytest.mark.parametrize("n", [0, 2, 4])
def test_diagnostic_boundaries(diagnostic, n):
    result, env, meta, state, prepare = diagnostic
    state.accepted = n > 0
    state.failure = "early" if n == 2 else None
    prepare()
    sim.main()
    assert len(env.actions) == n and env._closed
    completion = json.loads((result / "completion.json").read_bytes())
    assert completion["steps"] == n and completion["summary"] == dict(steps=n)
    assert "score" not in completion and "diagnostic" not in completion
    episode, = (result / "episodes").iterdir()
    records = [json.loads(row) for row in (episode / "samples.jsonl").read_text().splitlines()]
    assert [r["physics_tick"] for r in records] == [12*i for i in range(n+1)]
    assert records[0]["time_s"] == 0 and records[0]["wrist_in_sleeve"]["left"]
    report = json.loads((episode / "result.json").read_bytes())
    assert report["valid"] is bool(n)
    expected = dict(mode="policy", run=result.parent.name, source_commit=wrist_slot.CP3,
                    purpose="approach_sleeve_diagnostic", leaderboard_eligible=False,
                    parent=meta["parent"], parent_step=meta["parent_step"],
                    variant=meta["variant"], local_sleeve_diagnostic=True, started_with_arm_inserted=True)
    assert expected.items() <= report["metadata"].items()
    if n:
        assert report["reason"] == "development_approach_complete"
        assert report["result"]["elapsed_episode_time_s"] == pytest.approx(n/20)
    else:
        assert report["reason"].startswith("development_approach_rejected; ")
        assert report["result"] is None


@pytest.mark.parametrize("failure,error,reason", [
    ("measurement", "measurement failed", "measurement_error: lost sensor"),
    ("policy", "policy error", "development_approach_aborted"),
])
def test_diagnostic_failure(diagnostic, failure, error, reason):
    result, env, _, state, prepare = diagnostic
    state.failure = failure
    prepare()
    with pytest.raises(RuntimeError, match=error):
        sim.main()
    assert env._closed and not (result / "completion.json").exists()
    episode, = (result / "episodes").iterdir()
    report = json.loads((episode / "result.json").read_bytes())
    assert not report["valid"] and report["result"] is None
    assert report["reason"].startswith(reason)


@pytest.mark.parametrize("flag", [False, None])
def test_diagnostic_opt_in(diagnostic, monkeypatch, flag):
    result, env, meta, _, prepare = diagnostic
    if flag is None:
        del meta["local_sleeve_diagnostic"]
    else:
        meta["local_sleeve_diagnostic"] = flag
    monkeypatch.setitem(sys.modules, "Policy.evaluation_live", None)
    prepare()
    sim.main()
    assert env._closed and len(env.actions) == 4 and not (result / "episodes").exists()


@pytest.mark.parametrize("flag", [1, "true", None])
def test_no_implicit_opt_in(diagnostic, flag):
    result, _, meta, _, prepare = diagnostic
    meta["local_sleeve_diagnostic"] = flag
    prepare()
    with pytest.raises(ValueError, match="explicit boolean"):
        sim.main()
    assert not result.exists()
