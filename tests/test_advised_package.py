"""Smoke test the extracted Python-only package with no project on sys.path."""
import ast
import hashlib
import subprocess
import sys
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import advised_package, wrist_mlp


def test_isolated_advised_package(tmp_path):
    rng = np.random.default_rng(23)
    width, hidden = wrist_mlp.INPUTS, wrist_mlp.HIDDEN
    model = wrist_mlp.WristMLP(rng.normal(size=(width, hidden)), rng.normal(size=hidden),
                               rng.normal(size=(hidden, 4)), [0., 100., 0., 0.])
    checkpoint = tmp_path / "model.npz"
    model.save(checkpoint)
    target = tmp_path / "first.zip"
    digest = advised_package.build(target, checkpoint)
    assert digest == hashlib.sha256(target.read_bytes()).hexdigest()
    assert digest == advised_package.build(tmp_path/"second.zip", checkpoint)
    with pytest.raises(FileExistsError):
        advised_package.build(target, checkpoint)
    folder = tmp_path / "unpacked"
    with ZipFile(target) as archive:
        assert all(name.endswith(".py") for name in archive.namelist())
        weights, = ast.parse(archive.read("wrist_control/advisor_weights.py")).body
        assert isinstance(weights, ast.Assign) and weights.targets[0].id == "PARAMS"
        assert ast.literal_eval(weights.value) == tuple(a.tolist() for a in model.params)
        source = archive.read("wrist_control/wrist_mlp.py")
        assert not any(key in source for key in (b"train_wrist", b"_verify", b"pathlib", b"np.load"))
        archive.extractall(folder)
    expected = hashlib.sha256(b"".join(a.tobytes() for a in model.params)).hexdigest()
    script = """
import hashlib, importlib.util, sys
from pathlib import Path
import numpy as np
spec = importlib.util.spec_from_file_location("adapter", Path("policy.py").resolve())
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)
p = adapter.load_policy(None, None, None)
from wrist_control.advised_entry import AdvisedEntry
from wrist_control.wrist_mlp import INPUTS
for _ in range(2):
    p.reset()
    assert p.entry is None
    entry = p.entry_factory(np.zeros((2,3)), None, np.array([0.,1.,0.]), p.approach.geo)
    assert isinstance(entry, AdvisedEntry)
    params = entry.model.params
    assert hashlib.sha256(b"".join(a.tobytes() for a in params)).hexdigest() == sys.argv[1]
    assert entry.model.suggest(np.zeros(INPUTS), allowed={"lift"}) == "lift"
    assert entry.model.suggest(np.zeros(INPUTS), allowed={"preserve"}) is None
assert not any(k.startswith("participant.") for k in sys.modules)
"""
    subprocess.run([sys.executable, "-I", "-B", "-c", script, expected], cwd=folder, check=True)


def test_malformed_weights_prevent_zip_creation(tmp_path):
    checkpoint = tmp_path / "bad.npz"
    np.savez(checkpoint, intents=wrist_mlp.INTENTS, w=[np.nan], b=[0], v=[0], c=[0])
    output = tmp_path / "bad.zip"
    with pytest.raises(ValueError, match="parameters"):
        advised_package.build(output, checkpoint)
    assert not output.exists()
