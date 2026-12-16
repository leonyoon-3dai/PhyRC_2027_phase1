"""Pose-specific practice identity and public-only deployment audit."""
from zipfile import ZipFile
import subprocess
import sys

import pytest

from participant.score_first import approach_sim, measured_trial as trial, measured_package as pack
from participant.score_first.bridge_profiles import CARRY
from test_measured_trial import model_input


@pytest.mark.parametrize('variant', CARRY)
def test_pose_is_bound_to_treatment(variant):
    index = CARRY.index(variant)
    local = index % 2 == 1
    mode = "r70" if local else "r12"
    assert trial.carry_parent(variant) == mode
    assert trial.practice_root(mode, variant, False) is local
    assert approach_sim.horizon(variant) == 1200
    for other in ("r12", "r13", "r70", "full"):
        if other != mode:
            with pytest.raises(ValueError):
                trial.practice_root(other, variant, False)
    with pytest.raises(ValueError):
        trial.practice_root(mode, variant, True)
    plan = trial.Comparison(75+index, "mlp", variant, "6"*40)
    bad = dict(plan.metadata(), image=plan.image, image_id="image", **trial.PARENTS["r12" if local else "r70"])
    with pytest.raises(ValueError, match="elbow practice"):
        trial.validate(bad, practice=True)
    with pytest.raises(ValueError, match="elbow practice"):
        trial.validate(dict(bad, **trial.PARENTS[mode]), practice=False)


def test_r70_cannot_be_substituted_for_legacy():
    for variant in ("measured", "bridge-soft", "bridge-twin1"):
        with pytest.raises(ValueError):
            trial.practice_root("r70", variant, False)


@pytest.mark.parametrize("variant", CARRY[:2])
def test_packaged_controller_can_be_loaded_without_slot(tmp_path, variant):
    archive = tmp_path/"carry.zip"
    pack.build(archive, "mlp", model_input(tmp_path, "mlp"), variant)
    with ZipFile(archive) as z:
        assert "wrist_control/entry_carry.py" in z.namelist()
        assert all(n.endswith(".py") and "slot" not in n for n in z.namelist())
    subprocess.run([sys.executable, "-B", "-c", """
import sys, numpy as np
sys.path.insert(0, sys.argv[1])
import policy
from wrist_control import policy as geo
agent = policy.load_policy(None, None, None)
agent.reset()
hands = np.array([[.17, 0., 1.15], [-.17, 0., 1.15]])
limbs = hands[:,None]+np.array([[0., 0., 0.], [0., -.06, -.04], [0., -.25, -.16]])
e = agent.entry_factory(hands, limbs, np.array([0., 1., 0.]), geo)
assert e.bridge_variant == agent.variant == sys.argv[2]
""", str(archive), variant], cwd=tmp_path, check=True)


@pytest.mark.parametrize("flag", [False, 0, 1, None, "yes"])
def test_sleeve_diagnostic_requires_explicit_opt_in(flag):
    comparison = trial.Comparison(77, "mlp", CARRY[2], "a"*40)
    launch = dict(comparison.metadata(), local_sleeve_diagnostic=flag)
    with pytest.raises(ValueError, match="Local diagnostic"):
        trial.validate(launch, practice=True)


def test_sleeve_diagnostic_excludes_full_and_unrelated_trials():
    for variant, practice in ((CARRY[3], False), ("measured", True)):
        comparison = trial.Comparison(78, "mlp", variant, "a"*40)
        with pytest.raises(ValueError, match="Local diagnostic"):
            trial.validate(dict(comparison.metadata(), local_sleeve_diagnostic=True), practice=practice)
