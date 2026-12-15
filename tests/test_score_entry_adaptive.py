"""Exercise every frozen profile without a simulator or trained weights."""
import subprocess
import sys
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import approach_sim, measured_package, measured_trial, policy
from participant.score_first.bridge_profiles import ADAPTIVE
from participant.score_first.entry_adaptive import AdaptiveEntry
from participant.score_first.entry_stages import StagedEntry
from test_measured_trial import model_input
from test_offline_entry import Bench


def sample(family, variant=None, *, enabled=True):
    limbs = Bench().entry.limbs
    args = limbs[:, 0], limbs, np.array([0., 1., 0.]), policy
    e = StagedEntry(*args) if variant is None else AdaptiveEntry(*args, variant=variant)
    e.order, e.heading, e.angles = [0, 1], np.zeros(2), np.zeros(2)
    e.pos = e.tip+np.array([[.12, -.105, -.18], [.065, .042, -.159]])
    e.route, e.active, e.protected = "RIGHT", 1, True
    e.seat = np.array([-.08, -.21, -.16])
    e.tested[0] = True
    e.left_held, e.state = enabled, ["wrist", "outside"]
    if family == "left":
        e.route, e.active, e.protected = "LEFT", 0, not enabled
        e.tested[0], e.state[0] = False, "outside"
        e.pos = e.tip+[[-.113, .105, -.113], [-.124, .133, -.018]]
        e.point = 2
        e._target()
    elif family == "right":
        e.point = 11
        e._target()
    elif family == "slip":
        e.point = 16
        e.pos[1, 2] = e.tip[1, 2]-.018
        e._target()
    else:
        e.upper, e.tested[1] = enabled, True
        e.length = np.linalg.norm(limbs[::-1, 2]-limbs[::-1, 0], axis=1)
        e.stages.wrists = {}
        e.arm = [dict(grip=True, blue=.24, rim=.22, flank=.020)]*2
        end = e.pos.copy()
        end[0] += .014*e.along[0]
        end[1] += .003*e.along[1]
        e._stroke(0, end, "forearm_draw")
    return e


def target(e):
    return np.r_[e.goal.ravel(), e.roll, e.yaw, e.speed]


@pytest.mark.parametrize("family,count", [("left", 8), ("right", 4), ("slip", 4), ("elbow", 4)])
def test_bounded_targets_and_ordinary_tests(family, count):
    baseline = sample(family)
    inactive = sample(family, enabled=False)
    targets = set()
    for index in range(count):
        name = f"bridge-{family}{index}"
        e = sample(family, name)
        assert e.bridge_variant == name and e.profile == "bridge" and e.variant == "retain"
        assert e.phase == baseline.phase and e.tested == baseline.tested
        assert not np.array_equal(target(e), target(baseline))
        np.testing.assert_array_equal(target(sample(family, name, enabled=False)), target(inactive))
        assert np.linalg.norm(e.goal-baseline.goal, axis=1).max() <= .015
        assert abs(np.rad2deg(e.yaw-baseline.yaw)).max() <= 3.00001
        assert abs(np.rad2deg(e.roll-baseline.roll)).max() <= 8.00001
        assert e.speed <= baseline.speed
        targets.add(tuple(target(e)))
        for side in (0, 1):
            e.active = side
            e._probe(True)
            delta = np.zeros((2, 3))
            delta[1-side, 0] = (2*side-1)*.0075
            assert e.phase == "test" and e.speed == .019
            np.testing.assert_allclose(e.goal-e.pos, delta, atol=1e-12)
    assert len(targets) == count


def test_right_profiles_change_first_low_spread_before_braking():
    targets = set()
    for variant in (None, *(name for name in ADAPTIVE if name.startswith("bridge-right"))):
        e = sample("right", variant)
        # End of the final cross, before spread 8 and the point-11 brake.
        e.pos = e.tip+[[.091, -.119, -.179], [.060, .014, -.158]]
        e.heading = np.deg2rad([15., -155.])
        e.angles = np.deg2rad([29., -64.])
        e.point = 8
        e._target()
        assert e.phase == "trajectory_spread" and e.brakes == 0
        targets.add(tuple(e.goal[1]))
    assert len(targets) == 5


def test_hidden_first_wrist_only_pivots_and_measured_draw_still_stalls():
    e = sample("slip", "bridge-slip0")
    e.left_held, e.state = False, ["unknown", "tip"]
    e._pause("draw")
    e.age = 7
    e._wait()
    assert e.phase == "bridge_view" and e.views == 1
    np.testing.assert_array_equal(e.goal, e.pos)
    np.testing.assert_allclose(np.rad2deg(e._turn()), [-3., 0.])
    r = sample("right", "bridge-right1")
    r.pos[1] = r.tip[1]+[.070, -.030, .010]
    r.state[1], r.lip = "tip", 19
    r._pause("draw")
    r._wait()
    assert r.phase == "bridge_draw"
    np.testing.assert_array_equal(r.goal[0], r.pos[0])
    assert np.linalg.norm(r.goal[1]-r.pos[1]) <= .014
    r.pos = r.goal.copy()
    r._move("measured_pause", r.pos)
    r._wait()
    assert r.phase == "measured_pause" and r.draws == 1


def test_rebuild_all_profiles_and_load_isolated_adapter(tmp_path):
    checkpoint = model_input(tmp_path, "mlp")
    hashes = set()
    assert len(ADAPTIVE) == 20
    for n, variant in enumerate(ADAPTIVE, 33):
        assert variant in approach_sim.BRIDGES and variant in measured_package.BRIDGE
        assert approach_sim.review_steps(variant, "before-entry") == ()
        assert approach_sim.horizon(variant) == 1200
        plan = measured_trial.Comparison(n, "mlp", variant, "a"*40, checkpoint)
        archive = tmp_path/f"{variant}.zip"
        sha = measured_package.build(archive, "mlp", checkpoint, variant)
        assert plan.rebuild(tmp_path/f"check-{n}.zip", archive) == sha
        hashes.add(sha)
    assert len(hashes) == len(ADAPTIVE)
    with ZipFile(archive) as z:
        assert {"wrist_control/entry_adaptive.py", "wrist_control/bridge_profiles.py"} <= set(z.namelist())
        assert not any("slot" in name or "approach_" in name for name in z.namelist())
        z.extractall(tmp_path/"runtime")
    subprocess.run([sys.executable, "-B", "-c", """
import sys, numpy as np, policy
from wrist_control import policy as geometry
agent = policy.load_policy(None, None, None)
agent.reset()
assert agent.variant == sys.argv[1]
tips = np.array([[.17, 0., 1.15], [-.17, 0., 1.15]])
limbs = tips[:, None]+np.array([[0., 0., 0.], [0., -.06, -.04], [0., -.25, -.16]])
e = agent.entry_factory(tips, limbs, np.array([0., 1., 0.]), geometry)
assert e.bridge_variant == agent.variant and e.evidence is agent.evidence
assert e.model is agent.model and e.predictor is None and not e.checkpoints
""", variant], cwd=tmp_path/"runtime", check=True)
    with pytest.raises(ValueError):
        measured_package.build(tmp_path/"invalid.zip", "mlp", checkpoint, "bridge-left8")
    with pytest.raises(ValueError):
        measured_package.build(tmp_path/"invalid.zip", "geometry", None, "bridge-left0")
