"""Exercise trusted launch, evidence sealing and lane separation without CP3."""
from pathlib import Path
import json
from types import SimpleNamespace

import numpy as np
import pytest

from participant.score_first import wrist_branch as host, wrist_stream
from test_score_wrist_sim import harness  # noqa: F401


@pytest.fixture
def lanes(tmp_path):
    roots = [tmp_path/k for k in ("a", "b")]
    for root in roots:
        (root/"output").mkdir(parents=True)
        (root/"participant").mkdir()
    return roots


@pytest.fixture
def capture(harness, monkeypatch, tmp_path, lanes):
    params = {}
    serve = wrist_stream.serve

    def collect(port, private, stop, run, inputs, meta):
        params.update(inputs=inputs, meta=meta)
        return serve(port, private, stop, run, inputs, meta)

    monkeypatch.setattr(wrist_stream, "serve", collect)
    harness(capture=True)
    params["meta"]["variant"] = "rebuild"
    run, entry, launch = host.reserve(lanes, params["meta"], {}, "unit", "test")
    for name in ("events", "slot", "result"):
        (tmp_path/name).rename(run/name)
    return run, entry, launch, params["inputs"]


def test_immutable_capture_and_restore_inputs(capture, lanes):
    run, entry, launch, inputs = capture
    assert set(host.read(entry/"setup.json")) == {"mode", "limit", "parent"}
    assert (entry/"bundle/v9_port.py").is_file()
    assert set(p.name for p in entry.iterdir()) == {"bundle", "setup.json", "wrist_sim.py", "wrist_slot.py", "pilot.py"}
    with pytest.raises(FileNotFoundError):
        host.restored_inputs(run, "alternate")
    qc = host.verify(run, entry, launch, inputs)
    assert qc["verified"] and qc["steps"] == 15 and qc["status"] == "save"
    meta, frames, proof = host.restored_inputs(run, "alternate")
    assert set(frames) == {"initial", "before", "refs"}
    assert np.array_equal(frames["initial"]["previous_action"], np.zeros((2, 9)))
    assert meta["limit"] == 2200 and meta["receipt_sha256"] == qc["receipt_sha256"]
    assert meta["parent"] == launch["meta"]["parent"]
    with pytest.raises(FileExistsError, match="Duplicate"):
        host.reserve(lanes[::-1], launch["meta"], {}, "other", "other")
    host.reserve(lanes, meta, proof, "unit", "test")
    with pytest.raises(FileExistsError, match="Duplicate"):
        host.reserve(lanes[::-1], meta, proof, "unit", "test")
    host.reserve(lanes, dict(meta, variant="unload"), proof, "unit", "test")
    with pytest.raises(ValueError):
        host._load(SimpleNamespace(source=None, capture=run, variant="alternate"), lanes[::-1])


@pytest.mark.parametrize("path", ["launch.json", "events/0015.json", "slot/receipt.json", "result/rgbd.hdf5"])
def test_cannot_restore_a_changed_capture(capture, path):
    run, entry, launch, inputs = capture
    host.verify(run, entry, launch, inputs)
    with (run/path).open("ab") as f:
        f.write(b" ")
    with pytest.raises(ValueError):
        host.restored_inputs(run, "alternate")


def test_reject_modified_loader(capture):
    run, entry, launch, inputs = capture
    (entry/"wrist_sim.py").write_bytes(b"")
    with pytest.raises(ValueError, match="Launch or source"):
        host.verify(run, entry, launch, inputs)
    assert not (run/"verified.json").exists()


@pytest.mark.parametrize("source,variant", [(None, "other"), ("foo", None)])
def test_refuse_unrelated_paths(lanes, tmp_path, source, variant):
    with pytest.raises(ValueError):
        host._load(SimpleNamespace(source=tmp_path if source else None, capture=None if source else tmp_path,
                                   variant=variant), lanes)


def test_reject_incomplete_18207(tmp_path):
    path = tmp_path/"dev18207_123456789abc"
    path.mkdir()
    (path/"launch.json").write_text(json.dumps(dict(run=path.name, seed=18207, purpose="development",
        cp3=host.wrist_slot.CP3, guide_model=host.astra63.MODEL, guide_effort=host.astra63.EFFORT, steps=3000)))
    with pytest.raises(ValueError, match="completed"):
        host.source_inputs(path)
