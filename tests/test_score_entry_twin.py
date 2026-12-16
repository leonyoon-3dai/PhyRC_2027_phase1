"""Synthetic public wrist tests, visibility changes and packaged inference."""
import subprocess
import sys
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import measured_package, policy
from participant.score_first.entry_stages import StagedEntry
from participant.score_first.entry_twin import TWIN, TwinEntry, TwinPolicy, lips
from test_measured_trial import model_input
from test_offline_entry import Bench
from test_score_entry_bridge import advance


def entry(variant=TWIN[0], *, point=14, split=True):
    limbs = Bench().entry.limbs
    args = limbs[:, 0], limbs, np.array([0., 1., 0.]), policy
    e = TwinEntry(*args, variant=variant) if variant else StagedEntry(*args, variant="bridge-soft")
    e.order, e.heading, e.angles = [0, 1], np.deg2rad([10., -163.]), np.deg2rad([1., -23.])
    e.pos = e.tip+[[.122, -.114, -.188], [.075, .044, -.111]]
    e.seat = np.array([-.075, -.220, -.177])
    e.tested[0] = e.protected = e.left_held = True
    e.state = ["wrist", "outside"]
    e._begin("RIGHT")
    e.point = point
    if point == 16:
        e.pos = e.tip+[[.121, -.114, -.180], [.067, .037, -.026]]
    if split:
        e.rim = np.array([0., 11., -62., 123., -107.])
        e.previous_rim = e.rim.copy()
    e._target()
    return e


def stroke():
    e = entry(point=16)
    e.rim = np.array([-6., -13., 24., 126., -35.])
    e.previous_rim = e.rim.copy()
    e.pos = e.tip+[[.123, -.114, -.171], [.065, .017, .013]]
    advance(e)
    assert e.phase == "trajectory_draw" and e.strokes == 1
    return e


def test_two_real_patches_required():
    upper = dict(x=[-25, 10], yz=[-12, 25], overlap=[[1, 2]])
    lower = dict(x=[-25, 22], yz=[120, -34], overlap=[[2, 4]])
    np.testing.assert_array_equal(lips(dict(patches=[lower, upper])), [-7.5, -12, 25, 120, -34])
    for pair in ([], [lower], [upper, dict(lower, overlap=[])], [upper, dict(lower, yz=[110, -9])],
                 [dict(upper, x=[7, 25]), lower], [upper, dict(lower, x=[-25, -3])]):
        assert lips(dict(patches=pair)) is None


def test_distinct_measured_rises_and_unchanged_unobserved_target():
    base = entry(None)
    changed = set()
    for variant in TWIN:
        e = entry(variant)
        assert e.tracking and e.phase == "trajectory_rise" and e.profile == "bridge-soft"
        assert e.bridge_variant == variant and e.tested == [True, False]
        assert e.goal[0, 1] <= e.pos[0, 1] and e.speed < base.speed
        assert np.linalg.norm(e.goal[1]-e.goal[0]) <= .390001
        changed.add(tuple(e.goal[1]))
        missing = entry(variant, split=False)
        assert not missing.tracking
        np.testing.assert_allclose(missing.goal, base.goal)
        np.testing.assert_allclose(missing.roll, base.roll)
    assert len(changed) == 4


def test_hidden_support_brakes_then_pivots_before_reacquiring():
    e = entry()
    advance(e, False)
    assert e.phase == "measured_pause" and e.tested[0] and not e.left_held
    a = e._act(Bench().obs)
    assert not a[:, :8].any() and a[:, 8].all()
    advance(e, False, 4)
    assert e.phase == "bridge_view"
    assert not e._act(Bench().obs)[1, :8].any()
    for _ in range(2):
        advance(e)
        assert e.phase == "bridge_view"
    advance(e, age=5)
    assert e.phase == "trajectory_rise" and not e.paused
    e.rim = None
    advance(e)
    assert e.phase == "measured_pause" and e.tested == [True, False]


def test_short_stroke_requires_response_and_real_opposite_probe():
    e = stroke()
    assert not e._act(Bench().obs)[0, :8].any()
    assert e.goal[1, 2] > e.pos[1, 2]
    e.pos = e.goal.copy()
    e.rim[2] += 10
    advance(e, age=10)
    assert e.strokes == 2 and e.tested == [True, False]
    e.seen[1] = 2
    advance(e)
    assert e.phase == "test" and not e.tested[1] and not e.tracking
    np.testing.assert_allclose(e.goal-e.pos, [[.0075, 0, 0], [0, 0, 0]])


def test_stall_alternates_roll_once_and_stops():
    e = stroke()
    e.pos = e.goal.copy()
    advance(e, age=13)
    assert e.paused and e.stalls == 1 and e.strokes == 1
    for _ in range(3):
        advance(e)
    assert e.strokes == 2 and e.roll[1] != e.angles[1]
    advance(e, age=13)
    assert not e.tracking and e.phase == "recheck" and e.tested == [True, False]


def test_real_left_exposure_invalidates_even_mid_stroke():
    b = Bench()
    b.entry = e = stroke()
    b.support.lead = "left"
    b.support.tests["left"] = dict(start=0, end=1, jaw="R1", inward_mm=6.)
    for _ in range(3):
        b.step(exposed=True, move=False)
    assert not any(e.tested) and not b.support.tests and e.active == 0
    assert not e.tracking and e.stroke is None


def test_zip_isolated_soft_profile_and_mlp(tmp_path):
    archive = tmp_path/"twin.zip"
    measured_package.build(archive, "mlp", model_input(tmp_path, "mlp"), TWIN[0])
    with ZipFile(archive) as z:
        assert "wrist_control/entry_twin.py" in z.namelist()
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
assert e.bridge_variant == agent.variant == "bridge-twin0"
assert e.profile == "bridge-soft" and e.evidence is agent.evidence
assert e.model is agent.model and e.history is not None and not e.checkpoints
""", str(archive)], cwd=tmp_path, check=True)
    with pytest.raises(ValueError):
        TwinPolicy(variant="bridge-twin4", model=None)
