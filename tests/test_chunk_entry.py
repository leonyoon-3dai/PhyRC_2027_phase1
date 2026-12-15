"""CPU checks for the shared ACT/SmolVLA handoff and worker protocol."""
import json
from pathlib import Path
import sys
import zipfile

import numpy as np
import pytest

from participant.score_first import chunk_data, chunk_entry as control, chunk_package as package
from participant.score_first import chunk_runtime as runtime, policy


class Stub:
    def __init__(self, kind="act"):
        self.kind = kind
        self.calls = self.resets = 0

    def predict(self, images, state):
        self.calls += 1
        return np.full((10, 18), .25, np.float32)

    def reset(self):
        self.resets += 1


def entry(monkeypatch, kind="act"):
    model = Stub(kind)
    p = control.ChunkPolicy(model)
    limbs = np.zeros((2, 3, 3))
    limbs[:, :, 0] = np.array([[.20], [-.20]])
    limbs[:, 1:, 1] = [.10, .30]
    e = p.entry_factory(limbs[:, 0], limbs, np.array([0, 1., 0]), policy)
    e.state = ["unknown", "outside"]
    e.order = [1, 0]
    e.heading = e.angles = np.zeros(2)
    e.pos = np.zeros((2, 3))
    e._move("align", e.pos+.020)
    e.tick = 950
    monkeypatch.setattr(control.UpperEntry, "_act", lambda self, obs: np.zeros((2, 9), np.float32))
    monkeypatch.setattr(chunk_data, "observation", lambda *args: (None, None))
    return p, e, model


@pytest.mark.parametrize("kind", ["act", "smol"])
def test_fresh_actions_bounded_and_replanned(monkeypatch, capsys, kind):
    p, e, model = entry(monkeypatch, kind)
    for t in range(5):
        e.age = t
        e.tick = 950+t
        act = e._act({})
        assert act.dtype == np.float32 and np.all(act[:, 8] == 1)
        assert 0 < act[:, :8].min() <= act[:, :8].max() <= .125
    assert model.calls == 2 and len(e.queue) == 1
    calls = [json.loads(line.removeprefix("WristChunk ")) for line in capsys.readouterr().out.splitlines()]
    assert [r["step"] for r in calls] == [950, 953]
    assert all(r["used"] and r["kind"] == kind for r in calls)
    p.reset()
    assert model.resets == 2 and p.entry is None


@pytest.mark.parametrize("phase", ["test", "diagnose", "verify", "elbow", "shoulder", "hold"])
def test_no_pending_advice_during_probes_or_passage(monkeypatch, phase):
    _, e, model = entry(monkeypatch)
    e._act({})
    e.phase = phase
    assert not e._act({}).any()
    assert model.calls == 1 and not e.queue


def test_protected_jaw_and_settle(monkeypatch):
    _, e, model = entry(monkeypatch)
    e.active, e.tested = 1, [True, False]
    action = e._act({})
    assert not action[1, :8].any() and action[0, :8].any()
    e.state[1] = "wrist"
    assert not e._act({}).any() and not e.queue
    e.state[1] = "outside"
    e.age = e.timeout
    assert not e._act({}).any() and model.calls == 1


def test_invalid_prediction_fails_closed(monkeypatch):
    _, e, model = entry(monkeypatch)
    monkeypatch.setattr(model, "predict", lambda *args: np.full((10, 18), np.nan))
    with pytest.raises(ValueError):
        e._act({})


@pytest.mark.parametrize("kind", ["act", "smol"])
def test_archives_omit_training_files_and_are_reproducible(tmp_path, kind):
    folder = tmp_path/"model"
    (folder/"processor").mkdir(parents=True)
    for name in package.PROCESSOR:
        (folder/"processor"/name).write_bytes(b"demo")
    for name in ("model.pt", "config.json", "bundle.json", "norm.json", "model.safetensors", "metrics.json"):
        (folder/name).write_bytes(b"demo")
    a, b = tmp_path/"a.zip", tmp_path/"b.zip"
    assert package.build(a, kind, folder) == package.build(b, kind, folder)
    with zipfile.ZipFile(a) as z:
        assert "policy.py" in z.namelist()
        assert "Dockerfile" in z.namelist()
        assert "weights/metrics.json" not in z.namelist()
        assert ("weights/model.pt" in z.namelist()) == (kind == "act")
        assert ("weights/model.safetensors" in z.namelist()) == (kind == "smol")
        for path in z.namelist():
            if path.endswith(".py"):
                data = z.read(path)
                compile(data, path, "exec")
                assert b"from participant." not in data
                assert b"TRAINING_ONLY" not in data


def test_worker_uses_only_public_inputs_and_resets(tmp_path):
    pc = tmp_path/"wrist_control"
    pc.mkdir()
    (pc/"__init__.py").touch()
    (pc/"chunk_runtime.py").write_bytes(Path(runtime.__file__).read_bytes())
    (pc/"chunk_act.py").write_text("""
import numpy as np
class Predictor:
    def __init__(self, folder, device):
        assert device == 'cpu'
        self.reset()
        print('model startup')
    def reset(self):
        self.count = 0
    def predict(self, views, state):
        self.count += 1
        assert views.shape == (3,224,224,3) and state.shape == (32,)
        return np.full((10,18), self.count*.25)
""")
    model = runtime.Local(tmp_path, "act", sys.executable, "cpu")
    x = np.zeros(runtime.SHAPE, np.uint8), np.ones(32)
    try:
        assert np.all(model.predict(*x) == .25)
        assert np.all(model.predict(*x) == .50)
        model.reset()
        assert np.all(model.predict(*x) == .25)
        with pytest.raises(ValueError):
            model.predict(x[0], np.ones(3))
    finally:
        model.close()


def test_later_retry_translates_open_split_together(monkeypatch):
    _, e, _ = entry(monkeypatch)
    e.tries[0] = 2
    e.pos[0] = e.tip[0]+[-.145, 0., -.120]
    e.pos[1] = e.pos[0]+[.355, 0., .03]
    visible = dict(at_tip20=None, nearby20=[[20, -30, -55, 30, -55, 1],
                                          [40, -50, -55, 50, -55, 1]], nearest_40_80=None)
    e._align(visible)
    assert e.phase == "align"
    np.testing.assert_allclose(e.goal-e.pos, [[-.032, 0, 0], [-.032, 0, 0]], atol=1e-8)
    assert not any(e.tested)
    # A visible pocket in front of the hand takes priority over a wider side split.
    visible["at_tip20"] = dict(lips_minus_tip_W=[[0, -45, -40], [0, 45, -40]],
                               two_robot_fraction=1., signed_gap_30deg=22.)
    e._align(visible)
    assert e.phase == "lift"
