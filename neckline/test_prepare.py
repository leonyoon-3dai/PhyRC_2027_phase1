"""Synthetic command streams only. No credentials, server, or simulator required."""
import hashlib
import json

import h5py
import numpy as np
import pytest

from neckline import prepare as p
from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS


def test_minimal_selection(tmp_path, monkeypatch):
    monkeypatch.setattr(p, "gallery_proofs", lambda: {p.CAPTURE: "a"*64, p.ADVANCE: "b"*64})
    keys = ["verified.json", "launch.json", "result/rgbd.hdf5", "events/2895.json"]
    rows = [{"path": "lane/run/"+key, "sha256": p.gallery_proofs()[p.CAPTURE]}
            for key in keys+["slot/slot_wrist.npz", "events/2749.json", "result/frames/0104.jpg"]]
    assert set(p.select({"files": rows}, p.CAPTURE)) == set(keys)
    assert p.select({"files": rows}, p.ADVANCE) == {}
    with pytest.raises(ValueError, match="Ambiguous"):
        p.select({"files": rows+[dict(rows[0], path="other/verified.json")]}, p.CAPTURE)


def test_object_boundaries_and_tampering(tmp_path):
    blob = tmp_path/"object"
    blob.write_bytes(b"paddingOKextra")
    output = tmp_path/"safe"
    row = dict(offset=7, size=2, sha256=hashlib.sha256(b"OK").hexdigest())
    p.unpack(blob, [(output, row)])
    assert output.read_bytes() == b"OK"
    with pytest.raises(FileExistsError):
        p.unpack(blob, [(output, row)])
    with pytest.raises(ValueError, match="Bad HF member"):
        p.unpack(blob, [(tmp_path/"bad", dict(row, offset=8))])
    assert not (tmp_path/"bad").exists()


def _put(path, value):
    path.write_text(json.dumps(value))
    return p.cp.digest(path)


def _source(records, name, advance):
    root = records/name
    (root/"result").mkdir(parents=True)
    (root/"events").mkdir()
    n = 1824 if advance else p.SPLIT
    meta = dict(mode="advance" if advance else "capture", limit=n+100, parent=p.PARENT)
    launch = dict(cp3=p.cp.CP3, run=name, meta=meta)
    qc = dict(verified=True, steps=n, status="complete" if advance else "save")
    trace = root/"result/rgbd.hdf5"
    with h5py.File(trace, "w") as f:
        f.attrs.update(complete=True, branch=True, policy_hz=20, capacity=n+100, n_actions=n, n_obs=n+1)
        a = np.zeros((n, 2, 9), np.float32)
        a[:, 0, 0] = .125 if advance else -.125
        f.create_dataset("actions", data=a)
        for k, (dtype, shape) in RGBD_FIELDS.items():
            f.create_dataset(k, (n+1, *shape), dtype=dtype, chunks=(1, *shape) if len(shape)>2 else None)
        f["previous_action"][1:] = a
        f["simulation_time_s"][:] = np.arange(n+1)/20
        f["gripper_close_command"][:] = True
        f["base_pose_world"][:, 0, 0] = np.arange(n+1)
        if advance:
            meta["capture"] = p.CAPTURE
            launch["proof"] = dict(capture_verification_sha256=p.gallery_proofs()[p.CAPTURE])
            qc["advance_at"] = 24
            for step in (0, 24):
                _put(root/f"events/{step:04d}.json",
                     dict(absolute_step=step, decision=dict(stage="elbow" if step else "retain"),
                          executed=24, observation_sha256=p.obs_hash({k: f[k][step] for k in RGBD_FIELDS})))
        else:
            tests = {hand: dict(jaw="R"+str(i), start=10, end=13, inward_mm=6)
                     for i, hand in enumerate(("left", "right"))}
            state = dict(status="tracking", left=True, right=True, tests=tests, reference_steps=[0,10,20],
                         sustained=True, elbow_allowed=True, both_since=n-10, intervals=10)
            qc["boundary_sha256"] = _put(root/"events/2895.json",
                                          dict(stop="save", absolute_step=n, support_20hz=state))
    qc["trace_sha256"] = p.cp.digest(trace)
    qc["launch_sha256"] = _put(root/"launch.json", launch)
    p.gallery_proofs()[name] = _put(root/"verified.json", qc)


def test_end_to_end_local_replay(tmp_path, monkeypatch):
    synthetic = {}
    monkeypatch.setattr(p, "gallery_proofs", lambda: synthetic)
    def fake_restore(records):
        _source(records, p.CAPTURE, False)
        _source(records, p.ADVANCE, True)
        return {"revision": "synthetic"}

    monkeypatch.setattr(p, "restore", fake_restore)
    args = ["--base", str(tmp_path), "--records-only"]
    p.main(args)
    p.main(args)
    assert not (tmp_path/"ready.json").exists()
    with np.load(tmp_path/"replay.npz", allow_pickle=False) as data:
        assert data["actions"].shape == (3662,2,9)
        assert data["actions"][2894,0,0] < 0 < data["actions"][2895,0,0]
        assert data["base_pose_world"][[2895,2896,3662],0,0].tolist() == [2895,1,767]
        assert data["reference_steps"].tolist() == [0,10,20]
    with (tmp_path/"replay.npz").open("ab") as f:
        f.write(b"corrupt")
    with pytest.raises(ValueError, match="Replay mismatch"):
        p.main(args)
