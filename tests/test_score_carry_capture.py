"""Public-only R70 continuation, independent candidate and formal wrist gates."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from participant.score_first import approach_start, entry_stages
from test_score_bridge_capture import FakeEnv, PublicPractice, exercise, pilot, practice, sim, wrists, wrist_slot


def candidate(cue="visible"):
    return dict(wrists(10), hold_intervals=2 if cue == "visible" else 0, cue=cue, observations=3)


def test_two_clocks_recheck_public_boundary(practice, monkeypatch):
    here, run, data, meta, prepare = practice
    data["steps"] = np.array([0, *range(804, 885, 10)])
    data["simulation_time_s"] = 1.5+data["steps"]/20
    (run/"slot").rename(run/"old")
    env = FakeEnv()
    env.reset(seed=18207)
    for _ in range(420):
        obs = env.step(np.zeros((2, 9), np.float32))[0]
    folder = run/"slot"
    parent = sim.milestone_parent(sim.R70, "left")
    wrist_slot.save_slot(env, folder, parent=parent, step=420, observation_sha256=wrist_slot.obs_hash(obs))
    meta.update(variant=sim.CARRY[1], parent_step=420, parent=parent,
                receipt_sha256=pilot.sha256(folder/"receipt.json"))
    prepare()
    np.savez(folder/"boundary.npz", **obs)
    marker = dict(step=420, slot_parent=parent, run=sim.R70, name="left", source_step=884,
                  reference_sha256=meta["reference_sha256"], receipt_sha256=meta["receipt_sha256"],
                  boundary_sha256=pilot.sha256(folder/"boundary.npz"))
    (folder/"manifest.json").write_text(json.dumps(marker))
    monkeypatch.setattr(sim, "R70_LEFT", pilot.sha256(folder/"manifest.json"))
    _, reference, variant, kind = sim.inputs(here, run, wrist_slot, pilot)
    assert reference["steps"][-1] == 884
    agent = approach_start.Practice(reference, variant, kind, entry_factory=object())
    assert not agent.support.tests and agent.support.step == -1 and not agent.first_test
    assert float(agent.before["simulation_time_s"]) == 22.5
    assert float(agent.frames[-1]["simulation_time_s"]) == 45.7
    with pytest.raises(ValueError, match="Wrong reset"):
        approach_start.Practice(reference, sim.CARRY[0], kind, entry_factory=object())
    (folder/"boundary.npz").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Unverified R70"):
        sim.inputs(here, run, wrist_slot, pilot)


@pytest.mark.parametrize("fault", ["gap", "open", "changed_test", "drift", "occluded", "visible", "forearm"])
def test_candidate_is_separate_and_cannot_trigger_elbow(monkeypatch, fault):
    q = entry_stages.StageEvidence()
    e = SimpleNamespace(bridge_variant=sim.CARRY[0], tested=[True, False])
    s = SimpleNamespace(closed=True, tests=wrists()["tests"], started=None,
                        current={"left": True, "right": fault == "visible"})
    monkeypatch.setattr(entry_stages, "forearm_candidate", lambda entry, obs: obs)
    for k in range(8, 11):
        s.step = k
        mm = np.full((2, 2), 10.)
        if k == 9:
            if fault == "gap":
                continue
            if fault == "open":
                s.closed = False
            if fault == "changed_test":
                s.tests["left"]["inward_mm"] += .1
            if fault == "drift":
                mm += 36
            if fault == "occluded":
                mm = None
        q.observe(e, s, mm)
        s.closed = True
    assert q.wrists is None and not q.ready
    if fault in ("visible", "forearm"):
        assert q.pending == {"candidate": candidate(fault)}
    else:
        assert not q.pending


@pytest.mark.parametrize("change", [dict(cue="wrist"), dict(observations=1), dict(hold_intervals=10),
                                    dict(step=9), dict(cue="forearm")])
def test_candidate_cannot_replace_formal_wrist_gate(change):
    assert "candidate" not in sim.MILESTONES
    with pytest.raises(ValueError):
        sim._proof("candidate", 10, dict(candidate(), **change), None)
    with pytest.raises(ValueError):
        sim._proof("wrists", 10, candidate(), None)


def test_candidate_and_later_wrists_both_survive(exercise, monkeypatch):
    from participant.score_first import approach_host
    original = PublicPractice.__call__

    def act(agent, obs):
        if agent.tick == 10:
            print("WristStage", json.dumps(dict(stage="candidate", **candidate())))
        return original(agent, obs)

    monkeypatch.setattr(PublicPractice, "__call__", act)
    checked = []
    monkeypatch.setattr(approach_host, "verify_candidate", lambda run, launch, trace, p: checked.append(p))
    env = FakeEnv()
    run = exercise(sim.CARRY[0], {10: {"candidate": candidate()}, 20: {"wrists": wrists()}}, env)
    assert len(env.actions) == sim.FIXED
    marks = sim.verify_milestones(run, wrist_slot, pilot)
    assert checked == [candidate()] and set(marks) == {"wrists", "candidate"}
    log = run/"sim.log"
    log.write_text(log.read_text().replace("visible", "forearm"))
    with pytest.raises(ValueError, match="late training"):
        sim.verify_milestones(run, wrist_slot, pilot)
