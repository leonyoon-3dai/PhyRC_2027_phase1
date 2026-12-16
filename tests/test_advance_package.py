"""Exercise the practice and full-start policy loaders outside the source tree."""
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import pytest

from participant.score_first import advance_package as pack, recovery_package
from participant.score_first.check_zip import digest
from test_measured_trial import model_input


@pytest.fixture
def weights(tmp_path, monkeypatch):
    model = model_input(tmp_path, "mlp")
    monkeypatch.setattr(recovery_package, "WEIGHTS_SHA256", digest(model))
    return model


def test_exact_mlp_and_profile(tmp_path):
    model = model_input(tmp_path, "mlp")
    assert pack.WEIGHTS_SHA256 == recovery_package.WEIGHTS_SHA256
    for mode in (True, False):
        target = tmp_path / "bad.zip"
        with pytest.raises(ValueError, match="MLP v3"):
            pack.build(target, model, "advance-00", practice=mode)
        assert not target.exists()
    for variant, mode in (("advance-14", True), ("bridge-twin1", False), ("advance-0", True),
                          ("advance-00", "false"), ("advance-00", 1), ("advance-00", None)):
        with pytest.raises(ValueError, match="supported"):
            pack.build(target, model, variant, practice=mode)
    assert not target.exists()


def test_both_loaders_pin_the_same_modules_and_model(tmp_path, weights):
    from participant.score_first import advance_entry

    assert pack.VARIANTS == advance_entry.VARIANTS == tuple(f"advance-{i:02d}" for i in range(14))
    assert all(path.is_file() for path in pack.sources())
    assert set(recovery_package.sources()) < set(pack.sources())
    assert {Path(pack.__file__), Path(advance_entry.__file__)} <= set(pack.sources())
    baseline = tmp_path / "s02.zip"
    recovery_package.build(baseline, weights)
    hashes = set()
    for practice, name in ((True, "AdvancePractice"), (False, "AdvancePolicy")):
        target = tmp_path / f"{name}.zip"
        variant = "advance-12"
        sha = pack.build(target, weights, variant, practice=practice)
        assert digest(target) == sha and sha not in hashes
        hashes.add(sha)
        with pytest.raises(FileExistsError):
            pack.build(target, weights, variant, practice=practice)
        folder = tmp_path / name
        with ZipFile(target) as built, ZipFile(baseline) as frozen:
            assert len(built.namelist()) == len(set(built.namelist()))
            assert set(built.namelist()) == {*frozen.namelist(), "wrist_control/entry_carry.py",
                                            "wrist_control/advance_entry.py"}
            assert all(k.endswith(".py") for k in built.namelist())
            assert all(frozen.read(k) == built.read(k) for k in frozen.namelist() if k != "policy.py")
            loader = built.read("policy.py").decode()
            assert name in loader and variant in loader
            built.extractall(folder)
        # Each process has an isolated module cache as in a new CP3 container.
        subprocess.run([sys.executable, "-I", "-B", "-c", """
import importlib.util
import sys
spec = importlib.util.spec_from_file_location("candidate", "policy.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
policy = module.load_policy(None, None, None)
policy.reset()
assert type(policy).__name__ == sys.argv[1]
assert callable(policy) and policy.summary()['variant'] == 'advance-12'
if sys.argv[1] == "AdvancePractice":
    assert callable(policy.restore) and callable(policy.check)
else:
    assert not hasattr(policy, "restore")
assert not any(k.startswith("participant.") for k in sys.modules)
""", name], cwd=folder, check=True)


@pytest.mark.parametrize("full", [False, True])
def test_deterministic_cli_and_distinct_variant_digests(tmp_path, weights, full, capsys):
    target = tmp_path / "cli.zip"
    pack.main([str(target), "--variant", "advance-00", "--weights", str(weights)] + (["--full"] if full else []))
    assert capsys.readouterr().out.strip() == digest(target)
    hashes = [pack.build(tmp_path / (v+".zip"), weights, v, practice=not full) for v in pack.VARIANTS]
    assert len(set(hashes)) == len(pack.VARIANTS) and hashes[0] == digest(target)
    if not full:
        assert pack.build(tmp_path / "default.zip", weights, "advance-00") == hashes[0]
