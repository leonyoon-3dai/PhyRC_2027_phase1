"""No Isaac import, GPU launch, recorded observation or real checkpoint."""
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from participant.score_first import wrist_slot as slot
from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS


PARENT = "dev18207_012345abcdef"
STEP = 1600
CONTENTS = b"opaque production saver output"


@pytest.fixture
def scene(monkeypatch):
    monkeypatch.delenv("PHYRC_SOURCE_COMMIT", raising=False)
    monkeypatch.delenv("PHYRC_SOURCE_DIRTY", raising=False)
    obs = {k: np.zeros(shape, dtype=dtype) for k, (dtype, shape) in RGBD_FIELDS.items()}
    obs["rgb"][4, 1, 1, 2] = 124
    obs["simulation_time_s"][...] = 2.25 + STEP / 20
    # Independently use the public trace hashing order.
    digest = hashlib.sha256(b"".join(obs[k].tobytes() for k in sorted(RGBD_FIELDS))).hexdigest()
    assert slot.obs_hash(obs) == digest
    env = SimpleNamespace(
        _last_observation=obs, _step_id=STEP, _done=False, _closed=False, _start_time=2.25,
        _source_commit=slot.CP3, _source_dirty=False, _hashes=dict(slot._SOURCE),
        profile="actor_rgbd", world=SimpleNamespace(current_time=82.25),
        cloths=object(), rigs=object(), calls=0,
    )

    def production_save(key, cloths, rigs):
        assert cloths is env.cloths and rigs is env.rigs
        env.calls += 1
        # Match CP3's directory creation and slot naming. Leave parsing to CP3.
        os.makedirs(env.M.STATE_DIR, exist_ok=True)
        (Path(env.M.STATE_DIR) / f"slot_{key}.npz").write_bytes(CONTENTS)
        return True

    env.M = SimpleNamespace(STATE_DIR="/unrelated", _STATE_GEOMETRY_REVISION=slot.GEOMETRY_REVISION,
                            save_state_slot=production_save)
    return env, dict(step=STEP, parent=PARENT, observation_sha256=digest)


def test_private_receipt_portable_across_mounts(scene, tmp_path, monkeypatch):
    env, args = scene
    monkeypatch.setenv("PHYRC_SOURCE_COMMIT", slot.CP3)
    monkeypatch.setenv("PHYRC_SOURCE_DIRTY", "0")
    monkeypatch.setattr(np, "load", lambda *a, **kw: pytest.fail("Untrusted slot parsing"))
    path = slot.save_slot(env, tmp_path / "private" / "capture", **args)
    assert path.name == "slot_wrist.npz" and env.M.STATE_DIR == "/unrelated"
    assert path.stat().st_mode & 0o027 == 0
    assert env.calls == 1
    folder = path.parent.rename(tmp_path / "other-mount")
    path = folder / path.name
    receipt = slot.verify_slot(path, parent=PARENT)
    assert receipt == json.loads((folder / "receipt.json").read_text())
    assert receipt.items() >= args.items()
    assert receipt["simulation_time_s"] == 82.25
    assert receipt["cp3"] == slot.CP3
    assert receipt["geometry_revision"] == slot.GEOMETRY_REVISION
    assert receipt["slot_sha256"] == hashlib.sha256(CONTENTS).hexdigest()
    assert receipt["slot_bytes"] == len(CONTENTS)
    assert receipt["exact_physics_checkpoint"] is receipt["restore_validated"] is False
    assert "FEM" in receipt["reset"]
    with pytest.raises(FileExistsError):
        slot.save_slot(env, folder, **args)
    assert env.calls == 1 and slot.verify_slot(path, parent=PARENT) == receipt


@pytest.mark.parametrize("bad", [
    {"step": True}, {"step": 0}, {"step": STEP - 1}, {"observation_sha256": "0" * 64},
    {"observation_sha256": "xyz"}, {"parent": "../invalid"}, {"parent": "dev26385_012345abcdef"},
])
def test_bad_capture_request_is_refused_before_save(scene, tmp_path, bad):
    env, args = scene
    with pytest.raises(ValueError):
        slot.save_slot(env, tmp_path / "new", **(args | bad))
    assert env.calls == 0 and not (tmp_path / "new").exists()


@pytest.mark.parametrize("bad", [
    {"_done": True}, {"_closed": True}, {"_source_commit": "other"}, {"_source_dirty": None},
    {"_source_dirty": True}, {"_hashes": {}}, {"profile": "measured_state"}, {"_start_time": 0.},
])
def test_reject_inactive_or_mismatched_scene(scene, tmp_path, bad):
    env, args = scene
    vars(env).update(bad)
    with pytest.raises(ValueError):
        slot.save_slot(env, tmp_path / "new", **args)
    assert not env.calls


def test_reject_wrong_geometry_or_private_observation(scene, tmp_path):
    env, args = scene
    env.M._STATE_GEOMETRY_REVISION = "other"
    with pytest.raises(ValueError, match="scene"):
        slot.save_slot(env, tmp_path / "new", **args)
    env.M._STATE_GEOMETRY_REVISION = slot.GEOMETRY_REVISION
    env._last_observation["unexpected"] = object()
    with pytest.raises(ValueError, match="public"):
        slot.save_slot(env, tmp_path / "new", **args)
    assert not env.calls


def test_public_frame_can_precede_render_by_cp3_tolerance(scene, tmp_path):
    env, args = scene
    env.world.current_time += 5e-10
    path = slot.save_slot(env, tmp_path / "new", **args)
    assert slot.verify_slot(path, parent=PARENT)["step"] == STEP
    env.world.current_time += 2e-9
    with pytest.raises(ValueError, match="clock"):
        slot.save_slot(env, tmp_path / "later", **args)
    assert env.calls == 1


def test_cannot_overwrite_a_non_slot_directory(scene, tmp_path):
    env, args = scene
    folder = tmp_path / "old"
    folder.mkdir()
    old = folder / "slot_wrist.npz"
    old.write_bytes(b"older bytes")
    with pytest.raises(FileExistsError):
        slot.save_slot(env, folder, **args)
    assert old.read_bytes() == b"older bytes" and env.calls == 0


@pytest.mark.parametrize("failure", ["return", "raise", "clock", "frame", "step", "missing"])
def test_partial_save_cannot_be_restored(scene, tmp_path, failure):
    env, args = scene
    folder = tmp_path / "new"
    original = env.M.save_state_slot

    def fail(*values):
        if failure == "missing":
            return True
        original(*values)
        if failure == "return":
            return False
        if failure == "raise":
            raise RuntimeError("private writer failed")
        if failure == "clock":
            env.world.current_time += 0.05
        if failure == "frame":
            env._last_observation["rgb"][0, 0, 0, 0] += 1
        if failure == "step":
            env._step_id += 1
        return True

    env.M.save_state_slot = fail
    with pytest.raises((RuntimeError, ValueError, FileNotFoundError)):
        slot.save_slot(env, folder, **args)
    assert env.M.STATE_DIR == "/unrelated" and not (folder / "receipt.json").exists()
    with pytest.raises(FileNotFoundError):
        slot.verify_slot(folder / "slot_wrist.npz", parent=PARENT)


@pytest.mark.parametrize("damage", ["parent", "slot", "name", "cp3", "geometry_revision", "step",
                                    "receipt_sha256", "observation_sha256", "exact_physics_checkpoint",
                                    "extra", "dirty", "revision"])
def test_reject_receipt_or_slot_substitution(scene, tmp_path, damage, monkeypatch):
    env, args = scene
    path = slot.save_slot(env, tmp_path / "new", **args)
    parent = PARENT
    if damage == "parent":
        parent = "dev18207_aaaaaaaaaaaa"
    elif damage == "slot":
        path.write_bytes(CONTENTS[::-1])  # same length
    elif damage == "name":
        path = path.rename(path.with_name("slot_other.npz"))
    elif damage == "dirty":
        monkeypatch.setenv("PHYRC_SOURCE_DIRTY", "1")
    elif damage == "revision":
        monkeypatch.setenv("PHYRC_SOURCE_COMMIT", "another")
    else:
        metadata = path.with_name("receipt.json")
        record = json.loads(metadata.read_text())
        record[damage] = {"step": STEP + 1, "exact_physics_checkpoint": True}.get(damage, "f" * 64)
        metadata.write_bytes(slot._encode(record))
    with pytest.raises(ValueError):
        slot.verify_slot(path, parent=parent)


@pytest.mark.parametrize("name", ["slot_wrist.npz", "receipt.json"])
@pytest.mark.parametrize("kind", ["symlink", "hardlink", "fifo", "world-readable"])
def test_refuse_unsafe_files(scene, tmp_path, name, kind):
    env, args = scene
    path = slot.save_slot(env, tmp_path / "new", **args)
    target = path.with_name(name)
    if kind == "world-readable":
        target.chmod(0o644)
    else:
        old = target.rename(tmp_path / "old")
        if kind == "symlink":
            target.symlink_to(old)
        elif kind == "hardlink":
            os.link(old, target)
        else:
            os.mkfifo(target, 0o600)
    with pytest.raises((ValueError, OSError)):
        slot.verify_slot(path, parent=PARENT)


def test_reject_symlink_ancestors_and_traversal(scene, tmp_path):
    env, args = scene
    link = tmp_path / "link"
    link.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(OSError):
        slot.save_slot(env, link / "slot", **args)
    with pytest.raises(ValueError):
        slot.save_slot(env, tmp_path / "other" / ".." / "slot", **args)
    assert not env.calls
    path = slot.save_slot(env, tmp_path / "slot", **args)
    with pytest.raises(OSError):
        slot.verify_slot(link / "slot" / path.name, parent=PARENT)
