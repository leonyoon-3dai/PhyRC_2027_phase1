"""Public geometry and standalone policy checks for first-hand presentation."""
import subprocess
import sys
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import approach_sim, measured_package, measured_trial
from participant.score_first.bridge_profiles import ALIGN, ANCHOR
from participant.score_first.entry_align import confirmed, coordinated
from test_measured_trial import model_input


def test_ready_needs_stable_band_and_span():
    a = np.array([84., 274., -51.])
    assert confirmed(a, a+2, .381)
    assert not confirmed(None, a, .381)
    assert not confirmed(a, None, .381)
    assert not confirmed(a, a, .340)
    assert not confirmed(a, a-[0, 40, 0], .381)
    assert not confirmed(a, a-[45, 0, 0], .381)
    assert not confirmed(a, np.full(3, np.nan), .381)


@pytest.mark.parametrize("speed", [.077, .102])
def test_diagonal_does_not_collapse_the_gap(speed):
    start = np.array([[-.007, .142, .079], [.379, .150, -.015]])
    goal = np.array([[-.115, .167, -.106], [.255, .189, -.019]])
    for _ in range(96):
        vel = coordinated(start, goal, speed)
        assert np.linalg.norm(vel, axis=1).max() <= speed+1e-9
        start += vel/20
        assert np.linalg.norm(start[1]-start[0]) > .36
    assert np.max(abs(goal-start)) < .002


def test_reproducible_model_and_independent_runner(tmp_path):
    weights = model_input(tmp_path, "mlp")
    digests = set()
    for i, variant in enumerate(ANCHOR+ALIGN, 53):
        assert variant in approach_sim.BRIDGES and approach_sim.horizon(variant) == 1200
        plan = measured_trial.Comparison(i, "mlp", variant, "a"*40, weights)
        dest = tmp_path/f"{i}.zip"
        sha = measured_package.build(dest, "mlp", weights, variant)
        assert sha == plan.rebuild(tmp_path/f"again-{i}.zip", dest)
        digests.add(sha)
    assert len(digests) == 14
    with ZipFile(dest) as z:
        z.extractall(tmp_path/"policy")
    subprocess.run([sys.executable, "-B", "-c", """
import policy, numpy as np
from wrist_control import policy as geometry
from wrist_control.bridge_profiles import ALIGN, ANCHOR
from wrist_control.entry_align import PairedPolicy
model = policy.load_policy(None, None, None).model
for profile in ANCHOR+ALIGN:
    agent = PairedPolicy(variant=profile, model=model)
    agent.reset()
    tips = np.array([[.17, 0., 1.15], [-.17, 0., 1.15]])
    limbs = tips[:, None]+np.array([[0., 0., 0.], [0., -.06, -.04], [0., -.25, -.16]])
    entry = agent.entry_factory(tips, limbs, np.array([0., 1., 0.]), geometry)
    assert entry.profile == 'bridge' and entry.bridge_variant == profile
    assert entry.evidence is agent.evidence and not entry.checkpoints
"""], cwd=tmp_path/"policy", check=True)
