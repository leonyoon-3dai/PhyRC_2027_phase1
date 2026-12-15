"""Exercise the offline-08 adapter in a separate CPU interpreter."""
import subprocess
import sys
from zipfile import ZipFile

import pytest

from participant.score_first import check_zip, offline_package, feed_package


def test_isolated_repeatable_feed_package(tmp_path):
    target = tmp_path / "feed.zip"
    first = feed_package.build(target)
    assert first == check_zip.digest(target) == feed_package.build(tmp_path / "again.zip")
    assert first != offline_package.build(tmp_path / "baseline.zip")
    with pytest.raises(FileExistsError):
        feed_package.build(target)
    with ZipFile(target) as archive:
        expected = {"policy.py", "wrist_control/__init__.py"}
        expected.update(f"wrist_control/{name}.py"
                        for name in (*offline_package.MODULES, "upper_entry", "feed_entry"))
        assert archive.namelist() == sorted(expected)
    folder = tmp_path / "unpacked"
    check_zip.extract(target, folder)
    script = """
from pathlib import Path
import importlib.util
import sys
import numpy as np
spec = importlib.util.spec_from_file_location("adapter", Path("policy.py").resolve())
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)
p = adapter.load_policy(None, None, None)
from wrist_control.feed_entry import FeedEntry
from wrist_control.upper_entry import UpperEntry
for _ in range(2):
    p.reset()
    assert p.entry is None and p.entry_factory is FeedEntry
    tips = np.array([[.17, 0., 1.15], [-.17, 0., 1.15]])
    limbs = tips[:, None]+np.array([[0., 0., 0.], [0., -.06, -.04], [0., -.25, -.16]])
    e = p.entry_factory(tips, limbs, np.array([0., 1., 0.]), p.approach.geo)
    assert isinstance(e, UpperEntry) and e.phase == "present" and not e.spent
assert not any(k.startswith("participant.") for k in sys.modules)
assert not {"torch", "transformers", "h5py"} & sys.modules.keys()
"""
    subprocess.run([sys.executable, "-I", "-B", "-c", script], cwd=folder, check=True)
