"""Reproducibility and isolated public-policy loading for the S02 ZIP."""
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import pytest

from participant.score_first import recovery_package as pack, submission_package
from participant.score_first.check_zip import digest
from test_measured_trial import model_input


def test_requires_the_frozen_v3_weights(tmp_path):
    other = model_input(tmp_path, "mlp")
    with pytest.raises(ValueError, match="MLP v3"):
        pack.build(tmp_path / "rejected.zip", other)
    assert not (tmp_path / "rejected.zip").exists()


def test_s02_changes_only_adapter_and_adds_recovery_policy(tmp_path, monkeypatch):
    weights = model_input(tmp_path, "mlp")
    monkeypatch.setattr(pack, "WEIGHTS_SHA256", digest(weights))
    old, new = tmp_path / "base.zip", tmp_path / "s02.zip"
    baseline = submission_package.build(old, weights)
    actual = pack.build(new, weights)
    assert actual != baseline and actual == digest(new) == pack.build(tmp_path / "copy.zip", weights)
    with pytest.raises(FileExistsError):
        pack.build(new, weights)
    assert all(path.is_file() for path in pack.sources())
    assert set(submission_package.sources()) < set(pack.sources())
    assert Path(pack.__file__) in pack.sources()
    with ZipFile(new) as archive, ZipFile(old) as original:
        names = archive.namelist()
        assert len(names) == len(set(names))
        assert set(names) == {*original.namelist(), "wrist_control/recovery_entry.py"}
        assert "wrist_control/entry_carry.py" not in names
        assert all(k.endswith(".py") for k in names)
        assert all(original.read(k) == archive.read(k) for k in original.namelist() if k != "policy.py")
        archive.extractall(tmp_path / "candidate")
    subprocess.run([sys.executable, "-I", "-B", "-c", """
import importlib.util
s = importlib.util.spec_from_file_location("phyrc_candidate", "policy.py")
m = importlib.util.module_from_spec(s)
s.loader.exec_module(m)
agent = m.load_policy(None, None, None)
agent.reset()
assert type(agent).__name__ == "RecoveryPolicy"
assert agent.tick == 0 and agent.variant == "bridge-twin1" and agent.model is not None
assert agent.support.step == -1 and agent.entry is agent.turn is None
"""], cwd=tmp_path / "candidate", check=True)
