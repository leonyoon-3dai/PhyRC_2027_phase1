"""Recompute a closed branch from synthetic public evidence and corrupt each link."""
from contextlib import contextmanager
import json

import h5py
import numpy as np
import pytest

from participant.score_first import wrist_stream, wrist_verify
from test_score_wrist_sim import harness  # noqa: F401 -- reuse CPU-only port and mock actor


@pytest.fixture
def branch(harness, monkeypatch, tmp_path):
    # Keep exactly the trusted public input objects that the mock host used.
    params = {}
    serve = wrist_stream.serve

    def observe(port, private, stop, run, inputs, meta):
        params.update(inputs=inputs, meta=meta)
        return serve(port, private, stop, run, inputs, meta)

    monkeypatch.setattr(wrist_stream, "serve", observe)

    def create(**options):
        harness(**options)
        if params["meta"]["mode"] == "advance":
            params["meta"].update(capture="synthetic_capture", receipt_sha256="f"*64)
        return params

    return create


@contextmanager
def edit(path, **changes):
    original = path.read_bytes()
    path.write_text(json.dumps(dict(json.loads(original), **changes)))
    try:
        yield
    finally:
        path.write_bytes(original)


def test_closed_capture_rechecks_private_receipt_and_public_proof(branch, tmp_path):
    args = branch(capture=True)
    result = wrist_verify.verify_branch(tmp_path, **args)
    assert result["verified"] is True and result["status"] == "save"
    assert result["steps"] == 15 and result["actors"] == 3 and result["advance_at"] is None
    assert result["actor_seconds"] >= 0 and json.loads(json.dumps(result)) == result
    for k, changes in [
        (0, dict(commanded_sha256="0"*64)), (0, dict(sample_sha256="1"*64)),
        (3, dict(sample_sha256="f"*64)), (3, dict(absolute_step=4)), (3, dict(step=1)),
        (3, dict(phase="advance")), (3, dict(index=2)), (3, dict(model="unverified")),
        (4, dict(executed=2)), (4, dict(actor_seconds=-.1)), (4, dict(usage={})),
        (5, dict(support_20hz={})), (15, dict(stop="miss")), (15, dict(observation_sha256="a"*64)),
    ]:
        with edit(tmp_path/"events"/f"{k:04d}.json", **changes), pytest.raises(ValueError):
            wrist_verify.verify_branch(tmp_path, **args)
    receipt = tmp_path/"slot/receipt.json"
    with edit(receipt, step=14), pytest.raises(ValueError):
        wrist_verify.verify_branch(tmp_path, **args)
    (tmp_path/"slot/slot_wrist.npz").write_bytes(b"corruption")
    with pytest.raises(ValueError):
        wrist_verify.verify_branch(tmp_path, **args)


def test_missing_extra_and_changed_prefix(branch, tmp_path):
    args = branch(capture=True)
    events = tmp_path/"events"
    extra = events/"0014.json"
    extra.write_bytes((events/"0005.json").read_bytes())
    with pytest.raises(ValueError):
        wrist_verify.verify_branch(tmp_path, **args)
    extra.unlink()
    args["inputs"]["prefix"][1, 0, 3] = .2
    with pytest.raises(ValueError, match="prefix"):
        wrist_verify.verify_branch(tmp_path, **args)
    args["inputs"]["prefix"][1, 0, 3] = 0
    (events/"0004.json").unlink()
    with pytest.raises(ValueError, match="Missing decision"):
        wrist_verify.verify_branch(tmp_path, **args)


def test_trace_integrity_even_with_consistent_previous_action(branch, tmp_path):
    args = branch(capture=True)
    path = tmp_path/"result/rgbd.hdf5"
    for k in (0, 3):
        with h5py.File(path, "r+") as f:
            # Signed zero compares numerically equal but changes command bytes.
            for key, i in (("actions", k), ("previous_action", k+1)):
                f[key][i, 0, 5] = np.float32(-0.)
        with pytest.raises(ValueError, match="Executed command"):
            wrist_verify.verify_branch(tmp_path, **args)
        with h5py.File(path, "r+") as f:
            f["actions"][k, 0, 5] = 0.
            f["previous_action"][k+1, 0, 5] = 0.
    for key, index, value in [
        ("rgb", (1, 0, 0, 0, 0), 11), ("depth", (13, 2, 1, 0, 0), np.nan),
        ("previous_action", (3, 0, 0), -.1), ("actions", (2, 1, 1), np.inf),
        ("simulation_time_s", 6, .6),
    ]:
        with h5py.File(path, "r+") as f:
            old = f[key][index]
            f[key][index] = value
        with pytest.raises(ValueError):
            wrist_verify.verify_branch(tmp_path, **args)
        with h5py.File(path, "r+") as f:
            f[key][index] = old
    with h5py.File(path, "r+") as f:
        f.attrs.update(complete=False)
    with pytest.raises(ValueError, match="Incomplete"):
        wrist_verify.verify_branch(tmp_path, **args)


def test_capture_miss_with_no_measured_probe(branch, tmp_path):
    args = branch(capture=True, frozen=True)
    result = wrist_verify.verify_branch(tmp_path, **args)
    assert result["status"] == "miss" and result["steps"] == 40
    assert result["advance_at"] is None and not (tmp_path/"slot").exists()
    with edit(tmp_path/"result/completion.json", status="save"), pytest.raises(ValueError):
        wrist_verify.verify_branch(tmp_path, **args)


def test_restore_rejected_before_any_actor(branch, tmp_path):
    args = branch(accepted=False)
    result = wrist_verify.verify_branch(tmp_path, **args)
    assert result == dict(verified=True, status="rejected", steps=0, actors=0, advance_at=None, actor_seconds=0.)
    with edit(tmp_path/"restore-check.json", accepted=True), pytest.raises(ValueError):
        wrist_verify.verify_branch(tmp_path, **args)
    (tmp_path/"events/0000.json").write_text("{}")
    with pytest.raises(ValueError):
        wrist_verify.verify_branch(tmp_path, **args)


def test_accepted_restore_without_fresh_tests_cannot_advance(branch, tmp_path):
    args = branch(frozen=True)
    result = wrist_verify.verify_branch(tmp_path, **args)
    assert result["actors"] > 0 and result["advance_at"] is None
    assert result["status"] == "rejected" and result["steps"] == 400
    with edit(tmp_path/"events/0000.json", phase="advance"), pytest.raises(ValueError):
        wrist_verify.verify_branch(tmp_path, **args)


def test_advancement_is_a_full_1800_new_steps_after_proof(branch, tmp_path):
    args = branch()
    result = wrist_verify.verify_branch(tmp_path, **args)
    assert result["status"] == "complete" and result["actors"] == 3+23
    assert result["advance_at"] == 12 and result["steps"] == 1812
    for changes in (dict(step=12), dict(index=3), dict(phase="recheck"), dict(support_20hz={})):
        with edit(tmp_path/"events/0012.json", **changes), pytest.raises(ValueError):
            wrist_verify.verify_branch(tmp_path, **args)
    with edit(tmp_path/"events/1772.json", executed=39), pytest.raises(ValueError):
        wrist_verify.verify_branch(tmp_path, **args)


@pytest.mark.parametrize("variant", wrist_stream.CUFF_VARIANTS)
def test_cuff_variant_recomputes_search_and_rejects_different_plan(branch, tmp_path, variant):
    args = branch(variant=variant)
    mismatch = "Incomplete branch trace" if variant == "cuff-balance" else "support evidence"
    result = wrist_verify.verify_branch(tmp_path, **args)
    assert result["verified"] and result["advance_at"] == 12 and result["steps"] == 1812
    first = json.loads((tmp_path/"events/0012.json").read_bytes())
    assert "dressing" not in first["support_20hz"]
    later = tmp_path/"events/0092.json"
    state = json.loads(later.read_bytes())["support_20hz"]
    search = state["dressing"]["cuff_search"]
    assert search["target"] is None
    if variant in wrist_stream.RESPONSE_VARIANTS:
        assert search["response"]["strategy"] == variant
        changed = dict(args["meta"], limit=2200, variant="cuff-align" if variant != "cuff-align" else "cuff-release")
        with pytest.raises(ValueError, match=mismatch):
            wrist_verify.verify_branch(tmp_path, changed, args["inputs"])
    else:
        assert "response" not in search
    search["target"] = "right"
    with edit(later, support_20hz=state), pytest.raises(ValueError, match="support evidence"):
        wrist_verify.verify_branch(tmp_path, **args)
    args["meta"].update(variant="alternate", limit=2200)
    with pytest.raises(ValueError, match=mismatch):
        wrist_verify.verify_branch(tmp_path, **args)


@pytest.mark.parametrize("end", [2400, 3000])
def test_extended_branch_preserves_continuous_command_history(branch, tmp_path, monkeypatch, end):
    class Clock:
        until = 1800

        def observe(self, step, state):
            if self.until < end and step >= self.until - 80:
                self.until += 600
                return dict(extended=True, after_s=self.until//20)

    monkeypatch.setattr(wrist_stream, "AdvanceTime", Clock)
    args = branch(variant="cuff-balance")
    result = wrist_verify.verify_branch(tmp_path, **args)
    assert result["verified"] and result["steps"] == 12+end
    first_review = tmp_path/"events/1772.json"
    state = json.loads(first_review.read_bytes())["support_20hz"]
    assert state.pop("time_review") == dict(extended=True, after_s=120)
    with edit(first_review, support_20hz=state), pytest.raises(ValueError, match="support evidence"):
        wrist_verify.verify_branch(tmp_path, **args)
