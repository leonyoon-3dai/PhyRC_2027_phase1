"""Matched practice uses one verified R12 parent, separate trees, and two MLPs."""
import subprocess
import sys
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import approach_host, approach_sim, measured_package, measured_trial
from participant.score_first import wrist_mlp
from participant.score_first.bridge_profiles import TWIN
from participant.score_first.check_zip import digest, read
from test_approach_host import case
from test_offline_trial import setup


def weights(path, offset):
    wrist_mlp.WristMLP(np.zeros((wrist_mlp.INPUTS, wrist_mlp.HIDDEN)),
                       np.zeros(wrist_mlp.HIDDEN), np.zeros((wrist_mlp.HIDDEN, 4)),
                       np.full(4, offset)).save(path)
    return path


def test_matched_parent_on_either_lane():
    for profile in TWIN:
        for local in (True, False):
            assert measured_trial.practice_root("r12", profile, local) == local
            assert approach_sim.horizon(profile) == 1200
            for invalid in ("r13", "full"):
                with pytest.raises(ValueError, match="R12"):
                    measured_trial.practice_root(invalid, profile, local)
    assert not measured_trial.practice_root("r12", "bridge", False)
    assert measured_trial.practice_root("r13", "bridge", False)
    with pytest.raises(ValueError, match="explicit"):
        measured_trial.practice_root("r12", "bridge", True)


def test_same_source_and_pose_different_weights(case, tmp_path, monkeypatch):
    other, parent, kind, _, _, code = case
    primary = parent.parents[2]
    record = dict(parent=parent.name, parent_step=90, parent_launch_sha256=digest(parent/"launch.json"),
                  receipt_sha256=digest(parent/kind/"receipt.json"), reference_sha256=digest(parent/(kind+".npz")))
    monkeypatch.setitem(measured_trial.PARENTS, "r12", record)
    candidates = []
    for i in range(2):
        cp = weights(tmp_path/f"{i}.npz", i * .003)
        candidate = tmp_path/f"{i}.zip"
        profile = TWIN[0]
        measured_package.build(candidate, "mlp", cp, profile)
        with ZipFile(candidate) as z:
            candidates.append({name:z.read(name) for name in z.namelist()})
            assert not any("slot" in name or "approach_start" in name for name in z.namelist())
        plan = measured_trial.Comparison(67+i, "mlp", profile, code, cp)
        tree, peer = (primary, other) if i else (other, None)
        run = approach_host.reserve(tree, parent, kind, profile, candidate, code,
                                    comparison=plan, reservation_peer=peer)
        launch = read(run/"launch.json")
        measured_trial.validate(launch, practice=True)
        assert launch["steps"] == 1200 and all(launch[k] == val for k, val in record.items())
        with pytest.raises(ValueError, match="R12"):
            measured_trial.validate(dict(launch, **measured_trial.PARENTS["r13"]), practice=True)
        with pytest.raises(FileExistsError):
            approach_host.reserve(tree, parent, kind, profile, candidate, code, comparison=plan,
                                  reservation_peer=peer)
    assert set(candidates[0]) == set(candidates[1])
    assert {k for k in candidates[0] if candidates[0][k] != candidates[1][k]} == {"wrist_control/advisor_weights.py"}


def test_standalone_matched_entry(tmp_path):
    cp = weights(tmp_path/"mlp.npz", .01)
    seen = set()
    for variant in TWIN:
        path = tmp_path/f"{variant}.zip"
        seen.add(measured_package.build(path, "mlp", cp, variant))
        with ZipFile(path) as z:
            z.extractall(tmp_path/variant)
        subprocess.run([sys.executable, "-B", "-c", """
import policy,sys
agent = policy.load_policy(None, None, None)
agent.reset()
assert agent.variant == sys.argv[1]
""", variant], cwd=tmp_path/variant, check=True)
    assert len(seen) == len(TWIN)
