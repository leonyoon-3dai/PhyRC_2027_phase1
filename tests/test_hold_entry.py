"""Public target limits, unchanged probes and standalone release interfaces."""
import numpy as np
import pytest

from participant.score_first.approach_start import PracticeEntry
from participant.score_first import hold_package, offline_trial, policy
from test_offline_entry import Bench


def seated(variant="retain"):
    b = Bench()
    limb = b.entry.limbs
    e = PracticeEntry(limb[:, 0], limb, b.entry.front, policy)
    e.variant = variant
    e.pos = e.tip + [[-.072, -.222, -.185], [-.149, -.163, -.017]]
    e.heading = e.angles = np.zeros(2)
    e.tested[0] = e.protected = True
    e.order = [0, 1]
    e.state = ["wrist", "outside"]
    e._transfer(1)
    return e


@pytest.mark.parametrize("variant", ["retain", "retain-low"])
def test_retention_limits_apply_only_during_opposite_entry(variant):
    e = seated(variant)
    assert e.route == "RIGHT"
    for i in [8, 10, 12]:
        e.point = i
        e._target()
        assert e.goal[0, 1]-e.tip[0, 1] <= -.117 + 1e-8
        assert e.goal[1, 0]-e.tip[1, 0] <= .068 + 1e-8
        assert np.linalg.norm(e.goal[1]-e.goal[0]) <= .390 + 1e-8
    e._probe(True)
    assert e.phase == "test"
    np.testing.assert_allclose(e.goal-e.pos, [[.0075, 0, 0], [0, 0, 0]], atol=1e-8)
    e._lost(0)
    assert e.seat is None and not any(e.tested)


def test_lower_only_on_first_approach_and_distinct_opposite_depth():
    a, b = seated(), seated("retain-low")
    for e in (a, b):
        e.point = 10
        e._target()
    assert b.goal[1, 2] == pytest.approx(a.goal[1, 2]-.012)
    a.active = 0
    a.protected = False
    end = a.pos.copy()
    a._move("trajectory_under", end)
    np.testing.assert_allclose(a.goal[:, 2], end[:, 2]-.015)
    a._move("trajectory_rise", end)
    np.testing.assert_allclose(a.goal, end)


def test_hold_zip_is_reproducible_and_content_verified(tmp_path):
    import hashlib
    from zipfile import ZipFile
    p = tmp_path/"a.zip"
    assert hold_package.build(p) == hold_package.build(tmp_path/"b.zip")
    with ZipFile(p) as z:
        files = {k: hashlib.sha256(z.read(k)).hexdigest() for k in z.namelist()}
    offline_trial._wrist_policy(files, installed=True)
    files["wrist_control/hold_entry.py"] = "0"*64
    with pytest.raises(ValueError):
        offline_trial._wrist_policy(files, installed=True)
