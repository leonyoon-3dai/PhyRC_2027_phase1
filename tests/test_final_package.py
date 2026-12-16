"""Test practice-only packaging without any competition or simulator calls."""
import subprocess
import sys
from zipfile import ZipFile

import pytest

from participant.score_first import advance_package as pack, advance_sim, recovery_package
from participant.score_first.check_zip import digest
from test_measured_trial import model_input


@pytest.mark.parametrize("variant", pack.FINAL_VARIANTS)
def test_final_practice_package(variant, tmp_path, monkeypatch):
    model = model_input(tmp_path, "mlp")
    monkeypatch.setattr(recovery_package, "WEIGHTS_SHA256", digest(model))
    with pytest.raises(ValueError):
        pack.build(tmp_path / "full.zip", model, variant, practice=False)
    with pytest.raises(ValueError):
        advance_sim.check_profile(dict(variant=variant, source="r99"))
    path = tmp_path / "practice.zip"
    assert pack.build(path, model, variant, practice=True) == digest(path)
    with ZipFile(path) as f:
        assert ("wrist_control/regrasp_entry.py" in f.namelist()) == (variant in pack.REGRASP_VARIANTS)
        f.extractall(tmp_path)
    subprocess.run([sys.executable, "-B", "-c",
                    "import policy; a=policy.load_policy(None,None,None); "
                    f"assert a.variant == {variant!r}; a.reset()"],
                   check=True, cwd=tmp_path)
