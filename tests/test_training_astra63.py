"""CPU-only Astra collection and correction lineage, using two synthetic transitions."""
import json
from types import SimpleNamespace
from unittest.mock import patch

import h5py
import numpy as np
import pytest

from participant.initial_experiment import astra, training_capture as tc
from participant.table_pickup_pilot import eval_isaac
from test_capture_validation import make_capture

MODEL = "gpt-6.3-astra"
LEGACY = "gpt-6.2-astra"
CONFIG = dict(model=MODEL, effort="ultra", cli_version="codex-cli 0.177.4")


@pytest.fixture
def args(tmp_path):
    examples = tmp_path / "examples.json"
    examples.write_text('["observe"]')
    diagnosis = tmp_path / "diagnosis.json"
    diagnosis.write_text("{}")
    return SimpleNamespace(seed=61001, stage=1, condition="B", model="astra", examples=examples,
                           diagnosis=diagnosis, collect_family="astra-training-seed-61001",
                           training_prefix_review=None, prefix=None)


def test_collection_and_runner_reject_other_origins(args, tmp_path, monkeypatch, capsys):
    origin = dict(tc.collection_plan(args), source="fixture")
    assert (origin["model_id"], origin["effort"], origin["cli_version"]) == (
        MODEL, "ultra", CONFIG["cli_version"])
    metadata = tmp_path / "origin.json"
    output = tmp_path / "initial-collection/fixture/result"
    for seed in [61001, *tc.RESERVED_SEEDS]:
        args.seed = seed
        args.collect_family = f"astra-training-seed-{seed}"
        if seed in tc.RESERVED_SEEDS:
            with pytest.raises(ValueError):
                tc.collection_plan(args)
        monkeypatch.setattr("sys.argv", ["runner", "--bundle", "unused", "--output", str(output),
                            "--training-origin", str(metadata), "--stage", "1", "--seed", str(seed)])
        for bad in ([{}] if seed in tc.RESERVED_SEEDS else [dict(model_id=LEGACY), dict(effort="high")]):
            metadata.write_text(json.dumps(dict(origin, root_seed=seed, source_group=args.collect_family, **bad)))
            with pytest.raises(SystemExit):
                eval_isaac.main()
            assert "matching Astra provenance" in capsys.readouterr().err


@pytest.mark.parametrize("change", [dict(model=LEGACY), dict(effort="high"), dict(response_model=LEGACY),
                                    dict(cli_usage_model=None), dict(cli_version="codex-cli 0.166.0")])
def test_mismatch_never_dispatched(args, tmp_path, change):
    np.savez(tmp_path / "0000.npz", rgb=np.zeros((3, 16, 16, 3), np.uint8))
    with patch.object(astra, "Actor") as actor:
        actor.return_value.__enter__.return_value.invoke.return_value = {
            **CONFIG, "cli_usage_model": MODEL, **change}
        with pytest.raises(ValueError, match="evidence"):
            astra.serve(tmp_path, tmp_path / "private", args.examples, 1, 1)
    actor.assert_called_once_with(tmp_path / "private/actor", model=MODEL, effort="ultra", timeout_s=360)
    assert not (tmp_path / "0000.json").exists()


@pytest.fixture
def capture(args, tmp_path):
    origin = dict(tc.collection_plan(args), source="fixture")
    cap = tmp_path / "capture"
    make_capture(cap)
    (cap / "capture.json").unlink()
    with h5py.File(cap / "audit.hdf5", "r+") as audit:
        audit["demo_0"].attrs["metadata_json"] = json.dumps(dict(origin, replayed_before_capture=0))
    private = tmp_path / "private"
    private.mkdir()
    config = dict(CONFIG, examples_sha256=origin["examples_sha256"], harness_sha256="test", steps=2)
    (private / "config.json").write_text(json.dumps(config))
    with h5py.File(cap / "policy.hdf5") as policy:
        for i, row in enumerate(policy["data/demo_0/actions"]):
            decision = dict(action=row.reshape(2, 9).tolist(), steps=1)
            result = dict(CONFIG, cli_usage_model=MODEL, decision=decision)
            (private / f"decision-{i:04d}.json").write_text(json.dumps(result))
    return cap, origin


def test_late_switch_blocks_receipt(capture, tmp_path):
    cap, origin = capture
    path = tmp_path / "private/decision-0001.json"
    result = json.loads(path.read_bytes())
    path.write_text(json.dumps(dict(result, cli_usage_model=LEGACY)))
    with pytest.raises(ValueError, match="evidence"):
        tc.finish_capture(tmp_path, origin, 2, 0)
    assert not (cap / "capture.json").exists()


def test_reviewed_historical_replay_keeps_its_identity(capture, args, tmp_path):
    cap, origin = capture
    parent = dict(origin, model_id=LEGACY, replayed_before_capture=0)
    del parent["cli_version"]
    with h5py.File(cap / "audit.hdf5", "r+") as audit:
        audit["demo_0"].attrs["metadata_json"] = json.dumps(parent)
    with h5py.File(cap / "policy.hdf5") as policy:
        args.prefix = tmp_path / "prefix.npy"
        np.save(args.prefix, policy["data/demo_0/actions"][:1].reshape(1, 2, 9))
    receipt = cap / "capture.json"
    files = {name: tc.digest(cap / name) for name in ("audit.hdf5", "policy.hdf5")}
    receipt.write_text(json.dumps(dict(parent, complete=True, files=files, raw_archive=False)))
    args.training_prefix_review = tmp_path / "review.json"
    args.stage = 2
    review = dict(review="accepted", stage=2, visual_evidence="fixture", parent_action_stop=1,
                  capture_dir="capture", capture_manifest_sha256=tc.digest(receipt), prefix_sha256=tc.digest(args.prefix))
    args.training_prefix_review.write_text(json.dumps(review))
    new = tc.collection_plan(args)
    assert new["model_id"] == MODEL and new["parent"]["model_id"] == LEGACY
    assert tc.digest(receipt) == review["capture_manifest_sha256"]


def test_approved_correction_cache_and_relabel_rejection(capture, args, tmp_path):
    cap, origin = capture
    qc = tc.finish_capture(tmp_path, origin, 2, 0)
    assert qc["quality_passed"] and qc["actor"]["cli_usage_model"] == MODEL
    pytest.importorskip("torch")
    from participant.initial_experiment import prepare_data as data
    window = dict(source="fixture", family=args.collect_family, split="train", seed=args.seed, stage=1,
                  tasks=[1], capture_dir="capture", review="accepted", friction=0.5, first_new_action=0,
                  interval=[0, 2], model=MODEL, effort="ultra", policy_sha256=qc["sha256"]["policy.hdf5"],
                  audit_sha256=qc["sha256"]["audit.hdf5"], capture_manifest_sha256=tc.digest(cap / "capture.json"))
    args.base_cache = tmp_path
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(dict(round="A", instruction=data.PROMPT, schema=data.SCHEMA, episodes=[])))
    args.augmentation = tmp_path / "augment.json"
    args.augmentation.write_text(json.dumps(dict(windows=[window], base_manifest_sha256=tc.digest(manifest),
                                                diagnosis_sha256=tc.digest(args.diagnosis))))
    rows, _ = data.augmented(args, tmp_path)
    assert (rows[0]["model_id"], rows[0]["effort"], rows[0]["cli_usage_model"]) == (MODEL, "ultra", MODEL)
    for changes in (dict(model=LEGACY), dict(effort="low"), dict(seed=80131)):
        with pytest.raises(ValueError):
            data.verify_recorded_origin(cap, dict(window, **changes), tc.digest(args.diagnosis))
    with h5py.File(cap / "audit.hdf5", "r+") as audit:
        audit["demo_0"].attrs["metadata_json"] = json.dumps(dict(origin, model_id=LEGACY))
    with pytest.raises(ValueError, match="differ"):
        data.verify_recorded_origin(cap, window, tc.digest(args.diagnosis))
