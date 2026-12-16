"""CPU-only R70 provenance and fresh 60-second development evidence."""
from types import SimpleNamespace
import shutil

import numpy as np
import pytest

from participant.score_first import advance_package, recovery_package
from participant.score_first import advance_sim as sim, advance_trial as trial, approach_sim, wrist_slot
from participant.table_pickup_pilot import eval_isaac as pilot
from test_advance_trial import CODE, closed, fake_source, reserve
from test_measured_trial import model_input
from test_score_sleeve_score import write
from test_score_wrist_sim import FakeEnv


def fake_left(peer, reference, monkeypatch):
    """Construct a synthetic left-only milestone without an episode or a simulator."""
    parent = peer / trial.RUNS / approach_sim.R70
    folder = parent / "milestones/left"
    alias = approach_sim.milestone_parent(parent.name, "left")
    env = FakeEnv()
    env.reset(seed=18207)
    env._step_id = 419
    obs = env.step(np.zeros((2, 9), np.float32))[0]
    wrist_slot.save_slot(env, folder, step=420, parent=alias, observation_sha256=wrist_slot.obs_hash(obs))
    np.savez_compressed(folder / "boundary.npz", **obs)
    shutil.copyfile(reference, folder / "reference.npz")
    launch = dict(run=parent.name, ordinal=70, purpose="development-approach", cp3=trial.check_zip.CP3,
                  image=trial.check_zip.BASE, image_id=trial.IMAGE_ID, kind="before-entry",
                  parent="dev18207_000000000000", parent_step=884, reference_sha256=sim.REFERENCE_SHA256,
                  receipt_sha256="c"*64, variant="bridge-twin1", steps=1200)
    digest = write(parent / "launch.json", launch)
    monkeypatch.setattr(sim, "LEFT_LAUNCH_SHA256", digest)
    completed = dict(complete=True, steps=1200, status="complete", launch_sha256=digest)
    monkeypatch.setitem(trial.TRIAL_PINS, "r70", write(parent / "trial.json", completed))
    proof = dict(step=420, hold_intervals=10, tests={"left":dict(start=337, end=344, jaw="R1", inward_mm=5.21)})
    manifest = approach_sim._manifest(parent, folder, "left", launch["variant"], proof, wrist_slot, pilot)
    monkeypatch.setattr(approach_sim, "R70_LEFT", write(folder / "manifest.json", manifest))
    return parent


@pytest.fixture
def continuous(tmp_path, monkeypatch):
    root, peer = tmp_path / "secondary", tmp_path / "primary"
    (root / "output").mkdir(parents=True)
    monkeypatch.setattr(trial, "_image", lambda _: trial.IMAGE_ID)
    weights = model_input(tmp_path, "mlp")
    for module in (advance_package, recovery_package):
        monkeypatch.setattr(module, "WEIGHTS_SHA256", trial.digest(weights))
    before = fake_source(peer, "r82", monkeypatch)
    parent = fake_left(peer, before / "milestones/wrists/reference.npz", monkeypatch)
    archive = tmp_path / "left.zip"
    advance_package.build(archive, weights, "advance-26", practice=True)
    return SimpleNamespace(root=root, peer=peer, parent=parent, archive=archive, weights=weights)


@pytest.mark.parametrize("variant", sim.CONTINUOUS)
def test_r70_fresh_public_boundary_and_distinct_clocks(continuous, tmp_path, variant):
    s = continuous
    if variant != "advance-26":
        s.archive = tmp_path / (variant+".zip")
        advance_package.build(s.archive, s.weights, variant, practice=True)
    assert sim.CONTINUOUS == (*advance_package.CONTINUOUS_VARIANTS, "advance-32")
    info = trial.check_source(s.peer, "r70")
    assert info["source_run"] == approach_sim.R70 and info["source_variant"] == "bridge-twin1"
    assert info["kind"] == "left" and info["parent_step"] == 420 and info["parent"] == "dev18207_56ad4fbf4e27"
    run = reserve(s, "r70", 88, variant)
    launch = trial._read(run / "launch.json")
    trial._dispatch(s.root, run, launch)
    assert launch["steps"] == 1200 and launch["source"] == "r70" and launch["local_sleeve_diagnostic"]
    meta, ref, obs = sim.inputs(s.root / "participant" / run.name, run, wrist_slot, pilot)
    assert meta["parent_step"] == 420 and ref["steps"][-1] == 884
    assert obs["simulation_time_s"] != ref["simulation_time_s"][-1]
    assert set(obs) == set(pilot.RGBD_FIELDS) and set(ref) == {"steps", *pilot.RGBD_FIELDS}
    for key in ("carry82", "continuous_entry", "cuff_entry", "reseat_entry"):
        files = launch["files"].copy()
        del files[f"bundle/wrist_control/{key}.py"]
        with pytest.raises(ValueError):
            trial.validate(dict(launch, files=files))
    with pytest.raises(FileExistsError):
        reserve(s, "r70", 89, variant)
    with pytest.raises(ValueError):
        reserve(s, "r82", 89, variant)
    with pytest.raises(ValueError):
        reserve(s, "r70", 89, "advance-00")


@pytest.mark.parametrize("bad", ["launch", "trial", "proof", "reference", "receipt", "manifest", "slot"])
def test_r70_changed_parent_rejected_before_reserving(continuous, monkeypatch, bad):
    s = continuous
    folder = s.parent / "milestones/left"
    if bad == "launch":
        # Rehashing a replacement launch and trial cannot change the frozen launch.
        path = s.parent / "launch.json"
        changed = write(path, dict(trial._read(path), parent_step=880))
        path = s.parent / "trial.json"
        updated = write(path, dict(trial._read(path), launch_sha256=changed))
        monkeypatch.setitem(trial.TRIAL_PINS, "r70", updated)
    elif bad == "trial":
        path = s.parent / "trial.json"
        write(path, dict(trial._read(path), duration=5))
    elif bad in ("proof", "manifest"):
        path = folder / "manifest.json"
        doc = trial._read(path)
        doc["proof"]["tests"]["left"]["jaw"] = "R0"
        forged = write(path, doc)
        if bad == "proof":
            # Exercise the independent physical jaw proof after the manifest check.
            monkeypatch.setattr(approach_sim, "R70_LEFT", forged)
    elif bad == "receipt":
        path = folder / "receipt.json"
        write(path, dict(trial._read(path), step=419))
    else:
        path = folder / ("reference.npz" if bad == "reference" else "slot_wrist.npz")
        path.chmod(0o600)
        path.write_bytes(b"unbound")
    with pytest.raises(ValueError):
        reserve(s, "r70", 88, "advance-26")
    assert not list((s.root / trial.RUNS).glob("*/launch.json"))


@pytest.mark.parametrize("accepted", [False, True])
def test_left_checkpoint_does_not_inherit_credit(continuous, tmp_path, monkeypatch, accepted):
    s = continuous
    run = reserve(s, "r70", 88, "advance-26")
    closed(run, tmp_path, monkeypatch, accepted=accepted, elbows=accepted)
    proof = trial.verify(run, s.archive, s.weights, CODE)
    score = proof["diagnostic"]
    assert proof["practice"] and proof["source"] == "r70" and proof["ordinal"] == 88
    assert proof["steps"] == (1200 if accepted else 0)
    assert score["valid"] is accepted and not score["leaderboard_eligible"]
    assert score["kind"] == "left" and score["parent_step"] == 420
    assert score["initial_sleeve_points"] == score["continuation_sleeve_points"] == (5 if accepted else None)
    assert bool(proof["milestones"]) is accepted
    launch = trial._read(run / "launch.json")
    for patch in ({"source":"r80"}, {"kind":"wrists"}, {"source_variant":"bridge-carry7"}, {"parent_step":421}):
        with pytest.raises(ValueError):
            sim.check_profile(dict(launch, **patch))
