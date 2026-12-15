"""Offline checks for the launch, public port and end of a direct episode."""
import hashlib
from io import BytesIO
import json
from zipfile import ZipFile

import h5py
import numpy as np
import pytest

from participant.initial_experiment.training_capture import ACTOR_CONFIG
from participant.score_first import operator_identity, v9_port, v9_service as service


def launch(run, steps):
    manifest = service.operator_manifest(steps)
    archive, files = operator_identity.bundle(manifest["files"], steps)
    with ZipFile(BytesIO(archive)) as bundle:
        bundle.extractall(run/"entry/bundle")
    return dict(steps=steps, operator=manifest, files=files, zip_sha256=hashlib.sha256(archive).hexdigest())


def test_legacy_manifest_and_launch_without_steps(tmp_path):
    record = launch(tmp_path, 1800)
    del record["steps"]
    (tmp_path/"launch.json").write_text(json.dumps(record))
    assert record["operator"] == service.operator_manifest()
    assert set(record["operator"]) == {"signal", "window", "files"}
    assert service.operator_manifest(2400) == dict(record["operator"], steps=2400)
    service.check_operator_launch(tmp_path, tmp_path/"entry", record["operator"])


@pytest.mark.parametrize("change", ["missing", "float", "short", "manifest", "manifest_float", "bundle"])
def test_120s_mismatch_fails_before_port_creation(tmp_path, change):
    record = launch(tmp_path, 1800 if change == "bundle" else 2400)
    if change == "bundle":
        record.update(steps=2400, operator=service.operator_manifest(2400))
    elif change == "missing":
        del record["steps"]
    elif change == "manifest":
        del record["operator"]["steps"]
    elif change == "manifest_float":
        record["operator"]["steps"] = 2400.0
    else:
        record["steps"] = 2400.0 if change == "float" else 1800
    (tmp_path/"launch.json").write_text(json.dumps(record))
    with pytest.raises(ValueError, match="[Oo]perator"):
        with service.actor_service(tmp_path, tmp_path/"entry", tmp_path, operator=True):
            pytest.fail("Inconsistent launch reached dispatch")
    assert not (tmp_path/"entry/port.txt").exists()


def test_horizon_change_at_shutdown_invalidates_episode(tmp_path, monkeypatch):
    record = launch(tmp_path, 2400)
    path = tmp_path/"launch.json"
    path.write_text(json.dumps(record))
    monkeypatch.setattr(service, "mkdtemp", lambda **kw: tmp_path)
    with pytest.raises(ValueError, match="changed during dispatch"):
        with service.actor_service(tmp_path, tmp_path/"entry", tmp_path, operator=True):
            path.write_text(json.dumps(dict(record, steps=1800)))
    evidence = json.loads((tmp_path/"guide-decisions.json").read_bytes())
    assert evidence["operator"] == record["operator"]
    assert evidence["verified"] is False


def dispatch(step, ticks):
    choice = dict(stage="align", lead="right", first_hand="tip", second_hand="outside",
                  observation="Low.", intent="Raise.", check="Clearance.",
                  segments=[dict(steps=2, action=[[0]*9]*2)])
    return dict(**ACTOR_CONFIG, cli_usage_model=ACTOR_CONFIG["model"], step=step, decision=choice,
                window=0, index=0, ticks=ticks, horizon_cut=2-ticks,
                commanded_sha256=hashlib.sha256(np.zeros((ticks, 2, 9), np.float32).tobytes()).hexdigest(),
                binary_sha256=next(iter(service.astra63.CLI)), prompt_sha256="0"*64, events_sha256="1"*64,
                usage=dict(input_tokens=8, output_tokens=2))


@pytest.mark.parametrize("steps, previous", [(2400, 1800), (3000, 2400)])
def test_dispatch_cuts_only_at_the_new_boundary(steps, previous):
    for step, ticks in [(previous-1, 2), (steps-1, 1)]:
        actions, _ = service.validate_dispatch(dispatch(step, ticks), 0, step, {}, horizon=steps)
        assert len(actions) == ticks
        with pytest.raises(ValueError):
            service.validate_dispatch(dispatch(step, 3-ticks), 0, step, {}, horizon=steps)
    with pytest.raises(ValueError):
        service.validate_dispatch(dispatch(steps, 1), 0, steps, {}, horizon=steps)


def test_120s_service_rejects_a_90s_result(tmp_path, monkeypatch, capsys):
    record = launch(tmp_path, 2400)
    (tmp_path/"launch.json").write_text(json.dumps(record))
    entry, result = tmp_path/"entry", tmp_path/"result"
    result.mkdir()
    actions = np.zeros((1800, 2, 9), np.float32)
    np.savez(result/"actions.npz", actions=actions)
    with h5py.File(result/"rgbd.hdf5", "x") as trace:
        trace["actions"] = actions

    def decide(self, obs, step):
        assert self.horizon == 2400
        return dispatch(step, 2)

    monkeypatch.setattr(service, "mkdtemp", lambda **kw: tmp_path)
    monkeypatch.setattr(service.operator_host.OperatorDecisions, "decide", decide)
    obs = {k: np.zeros(shape, dtype) for k, (dtype, shape) in service.RGBD_FIELDS.items()}
    with pytest.raises(ValueError, match="Unexpected V9 actions"):
        with service.actor_service(tmp_path, entry, tmp_path, operator=True):
            port = tmp_path/("v9port-"+(entry/"port.txt").read_text())
            v9_port.store(port/"initial.npz", obs)
            assert v9_port.exchange(port, obs, 0) == dispatch(0, 2)["decision"]
    assert "Request at 0/2400" in capsys.readouterr().out
    evidence = json.loads((tmp_path/"guide-decisions.json").read_bytes())
    assert evidence["outcome"] == "unverified" and evidence["operator"]["steps"] == 2400


@pytest.mark.parametrize("steps", [2400, 3000])
def test_guided_actor_stays_at_90s(tmp_path, steps):
    with pytest.raises(ValueError, match="v9-astra"):
        service.Replay([], horizon=steps)
    with pytest.raises(ValueError, match="v9-astra"):
        service.verify([], tmp_path, horizon=steps)
