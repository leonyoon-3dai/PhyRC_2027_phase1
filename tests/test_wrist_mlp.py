"""Synthetic observations, reviews and training groups only."""
import hashlib
import json

import h5py
import numpy as np
import pytest

from participant.initial_experiment.training_capture import CAPTURE_IDENTITY
from participant.score_first import hands, policy, wrist_mlp as mlp
from test_score_rim_observation import scene


def sensors():
    obs, jaws, limbs, front = scene()
    limbs[:, 0] += np.outer([-.09, .09], np.cross(front, [0., 0., 1.]))
    for g, b, jaw in zip(obs["grasp_pose_base"], obs["base_pose_world"], jaws):
        g[:3] = policy.rot(b).T @ (jaw-b[:3])
    obs.update(simulation_time_s=0., controller_target=np.zeros((2, 9)),
               fingertip_origin_distance=np.full((2, 1), .06),
               gripper_close_command=np.ones((2, 1), bool))
    return obs, limbs, front


def test_public_visibility_motion_and_gap():
    obs, limbs, front = sensors()
    history = mlp.History(limbs, front)
    x0 = history.update(obs)
    assert x0.dtype == np.float32 and x0.shape == (mlp.INPUTS,)
    assert x0[6] == x0[7] == 1 and x0[-1] == 0
    for k in range(1, 5):
        obs["simulation_time_s"] = k*.05
        obs["controller_target"][0, 4] += .1
        x = history.update(obs)
    assert x[-1] == 1 and x[mlp.WIDTH+4] == pytest.approx(.4/np.pi)
    obs["depth_valid"][:] = False
    obs["simulation_time_s"] += .1
    y = history.update(obs)
    assert np.isfinite(y).all() and not y[6:15].any() and not y[mlp.WIDTH:].any()
    other = mlp.History(limbs, front)
    np.testing.assert_equal(y, other.update(dict(obs, seed=123, score=-50, phase="recover")))
    obs["controller_target"][0, 4] = np.nan
    with pytest.raises(ValueError):
        history.update(obs)


def test_high_confidence_cannot_override_controller_or_rename_the_decision(tmp_path):
    body = (np.zeros((mlp.INPUTS, mlp.HIDDEN)), np.zeros(mlp.HIDDEN),
            np.zeros((mlp.HIDDEN, len(mlp.INTENTS))))
    model = mlp.WristMLP(*body, [0, 10000, 0, 0])
    x = np.zeros(mlp.INPUTS)
    assert model.suggest(x, allowed={"align", "elbow"}) is None
    assert model.suggest(x, allowed={"lift"}) == "lift"
    assert mlp.WristMLP(*body, np.zeros(4)).suggest(x, allowed=mlp.INTENTS) is None
    model.save(tmp_path/"model.npz")
    assert mlp.WristMLP.load(tmp_path/"model.npz").suggest(x, allowed=mlp.INTENTS) == "lift"
    with pytest.raises(FileExistsError):
        model.save(tmp_path/"model.npz")
    with pytest.raises(ValueError):
        mlp.WristMLP(*body, [0, np.inf, 0, 0])


def episode(tmp_path, name, seed, **changes):
    run = tmp_path/name
    (run/"capture").mkdir(parents=True)
    manifest = dict(CAPTURE_IDENTITY, cli_usage_model=CAPTURE_IDENTITY["model_id"],
                    source=name, root_seed=seed, source_group=f"astra-training-seed-{seed}",
                    purpose="training_collection", operator_source="gpt", split="train",
                    steps=3000, first_new_action=0, replayed_before_capture=0, complete=True,
                    rgbd_sha256=hashlib.sha256(name.encode()).hexdigest())
    manifest.update(changes)
    raw = json.dumps(manifest).encode()
    (run/"capture/capture.json").write_bytes(raw)
    choices = [dict(step=k, decision=dict(stage=s))
               for k, s in ((1, "grasp"), (4, "align"), (9, "thread"), (10, "elbow"))]
    (run/"guide-decisions.json").write_text(json.dumps(dict(choices=choices)))
    path = run/"review.json"
    path.write_text(json.dumps(dict(review="accepted", capture_manifest_sha256=hashlib.sha256(raw).hexdigest(),
                                    labels=[dict(step=4, intent="align"), dict(step=9, intent="lift")])))
    return run, path


@pytest.fixture
def receipts(monkeypatch):
    # Real acquisition QC is deliberately outside this synthetic fixture.
    monkeypatch.setattr(mlp, "_verify", lambda run: json.loads((run/"capture/capture.json").read_bytes()))


@pytest.mark.parametrize("seed", [42, 18207, 26385, 80131, 92821])
def test_reserved_root_rejected_before_observation_read(tmp_path, receipts, seed):
    with pytest.raises(ValueError, match="ancestry"):
        mlp._review(*episode(tmp_path, "synthetic", seed))


@pytest.mark.parametrize("change", [dict(parent={"root_seed": 42}), dict(complete=False),
                                    dict(replayed_before_capture=1), dict(split="dev"),
                                    dict(source_group="astra-training-seed-80131")])
def test_review_cannot_reclassify_ineligible_origin(tmp_path, receipts, change):
    with pytest.raises(ValueError, match="ancestry"):
        mlp._review(*episode(tmp_path, "synthetic", 61001, **change))


@pytest.mark.parametrize("change", [dict(review="unreviewed"), dict(capture_manifest_sha256="wrong"),
                                    dict(labels=[]), dict(labels=[dict(step=10, intent="lift")]),
                                    dict(labels=[dict(step=4, intent="elbow")]),
                                    dict(labels=[dict(step=7, intent="align")])])
def test_reject_unreviewed_or_unrelated_decisions(tmp_path, receipts, change):
    run, path = episode(tmp_path, "synthetic", 61001)
    path.write_text(json.dumps(dict(json.loads(path.read_bytes()), **change)))
    with pytest.raises(ValueError):
        mlp._review(run, path)


def test_group_split_before_reading_any_examples(tmp_path, receipts):
    train = episode(tmp_path, "train", 61001)
    with pytest.raises(ValueError, match="Repeated"):
        mlp.fit([train], [episode(tmp_path, "branch", 61001)])
    with pytest.raises(ValueError, match="Repeated"):
        mlp.fit([train], [episode(tmp_path, "copy", 61002,
                                  rgbd_sha256=hashlib.sha256(b"train").hexdigest())])


def test_synthetic_fit_keeps_validation_labels_out_of_weights(tmp_path, receipts, monkeypatch):
    train, valid = episode(tmp_path, "train", 61001), episode(tmp_path, "valid", 61002)
    obs, limbs, front = sensors()
    monkeypatch.setattr(hands, "estimate_limbs", lambda _: limbs)
    monkeypatch.setattr(hands, "estimate_hands", lambda _: limbs[:, 0])
    for run, _ in (train, valid):
        (run/"result").mkdir()
        with h5py.File(run/"result/rgbd.hdf5", "w") as trace:
            for key in mlp.PUBLIC:
                trace[key] = np.stack([obs[key]]*10)
            trace["simulation_time_s"][:] = np.arange(10)*.05
            trace["controller_target"][:5, 0, 4] = -2
            trace["controller_target"][5:, 0, 4] = 2
    model, metrics = mlp.fit([train], [valid])
    assert metrics["validation_top1"] == 1.
    review = json.loads(valid[1].read_bytes())
    for row in review["labels"]:
        row["intent"] = "recover"
    valid[1].write_text(json.dumps(review))
    other, stats = mlp.fit([train], [valid])
    assert stats["validation_top1"] == 0.
    for a, b in zip(model.params, other.params):
        np.testing.assert_equal(a, b)
