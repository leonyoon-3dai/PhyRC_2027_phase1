"""Check the R11 ZIP in a fresh interpreter with no development tree on its path."""
import subprocess
import sys
from zipfile import ZipFile

import pytest

from participant.score_first import check_zip, offline_package, trajectory_package


def test_isolated_repeatable_trajectory_package(tmp_path):
    target = tmp_path / "trajectory.zip"
    cli = subprocess.run([sys.executable, "-B", "-m", trajectory_package.__name__, str(target)],
                         cwd=offline_package.SOURCE.parents[1], text=True, capture_output=True, check=True)
    assert cli.stdout.strip() == check_zip.digest(target) == trajectory_package.build(tmp_path / "again.zip")
    with pytest.raises(FileExistsError):
        trajectory_package.build(target)
    with ZipFile(target) as archive:
        expected = {"policy.py", "wrist_control/__init__.py"}
        expected.update(f"wrist_control/{name}.py" for name in (
            *offline_package.MODULES, "upper_entry", "trajectory_refs", "trajectory_entry"))
        assert archive.namelist() == sorted(expected)
    folder = tmp_path / "unpacked"
    check_zip.extract(target, folder)
    script = """
import importlib.util
from pathlib import Path
import sys
import numpy as np
spec = importlib.util.spec_from_file_location("adapter", Path("policy.py").resolve())
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)
p = adapter.load_policy(None, None, None)
from wrist_control.offline_policy import WristPolicy
from wrist_control.trajectory_entry import TrajectoryEntry
assert type(p) is WristPolicy
for _ in range(2):
    p.reset()
    assert p.tick == 0 and p.entry is None and p.entry_factory is TrajectoryEntry
    tips = np.array([[.17, 0., 1.15], [-.17, 0., 1.15]])
    limbs = tips[:, None]+np.array([[0., 0., 0.], [0., -.06, -.04], [0., -.25, -.16]])
    entry = p.entry_factory(tips, limbs, np.array([0., 1., 0.]), p.approach.geo)
    assert isinstance(entry, TrajectoryEntry)
assert not any(k.startswith("participant.") for k in sys.modules)
assert not {"torch", "transformers", "h5py"} & sys.modules.keys()
"""
    subprocess.run([sys.executable, "-I", "-B", "-c", script], cwd=folder, check=True)
