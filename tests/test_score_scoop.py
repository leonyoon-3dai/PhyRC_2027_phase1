"""V9.15 swing the high corner through level and select a trackable opening."""
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import diagonal, guide, package, policy, transfer
from test_score_lift import scene
from test_score_guide import FakeGeo


def test_scoop_entry_keeps_original_transport(tmp_path):
    archive = tmp_path/"scoop.zip"
    package.package(archive, entry="v9-scoop")
    with ZipFile(archive) as source:
        assert source.read("entry.txt") == b"v9-scoop"
        assert "diagonal.py" in source.namelist() and "v9_port.py" not in source.namelist()
    actor = transfer.Transfer(policy, None, entry="v9-scoop")
    assert not actor.pickup.inner_grip and not actor.pickup.outer_grip
    assert actor.pickup.upper is None and actor.port is None
    hands = np.array([[0., -.18, 1.10], [0., .18, 1.10]])
    start = hands+[1., 0., -.35]
    for mode in ("v9-scoop", "v9-astra"):
        route = transfer.plan(start, np.eye(3), hands, mode)
        assert len(route) == 3
        assert np.diff(route[2][1][:, 1])[0] == pytest.approx(.468)


@pytest.mark.parametrize("flip", [True, False])
@pytest.mark.parametrize("yaw", [-.7, .36])
def test_reverse_height_then_release_depth(flip, yaw):
    front = np.array([np.cos(yaw), np.sin(yaw), 0.])
    right = np.cross(front, guide.UP)
    tips = np.array([-.18, .43, 1.12])+np.outer([.19, -.19], right)
    limbs = np.stack([tips, tips-.03*front, tips-.2*front], axis=1)
    poses = []
    for k in range(1, len(diagonal.SCOOP)+1):
        jaws, r, t, n = diagonal.scoop_target(k, limbs, front, flip)
        assert np.min(jaws@front)-np.max(tips@front) >= .095-1e-8
        assert np.linalg.norm(jaws[1]-jaws[0]) <= .46
        assert jaws[:, 2].max() <= 1.28 and n >= 16
        d = (jaws[1]-jaws[0])*(1 if flip else -1)
        poses.append(d @ np.column_stack([right, front, guide.UP]))
    np.testing.assert_allclose(poses[3:6], [[.447,-.008,-.095],[.405,-.080,.110],
                                          [.355,0.,.100]], atol=1e-7)


def test_held_mouth_uses_raw_depth_and_opposite_jaw(monkeypatch):
    g, ctl = scene()
    jaws = ctl.goal
    right = np.cross(ctl.front, guide.UP)
    tips = g.limbs[:, 0]
    # Detect the opening near the wearer's right. The highest-scoring
    # window sits too far from the supported right corner.
    jaws = jaws+.14*right
    origin = jaws.mean(0)

    def item(x):
        return dict(center=origin+x*right, tilted=.08, gap=.03, support=1.,
                    span=.10, angle=np.deg2rad(60))
    far, middle, next_best = item(-.075), item(-.01), item(.04)

    def options(*args, **kwargs):
        kwargs["options"].extend([(far,1.), (middle,.1), (next_best,.15)])
        return far
    monkeypatch.setattr(guide,"slot",options)
    monkeypatch.setattr(guide,"clear_probe",lambda *args: True)
    pick = guide.scoop_slot
    assert pick({},None,jaws,ctl.front,tips) is middle
    monkeypatch.setattr(guide,"clear_probe",lambda obs,geo,w,front: w is not middle)
    assert pick({},None,jaws,ctl.front,tips) is next_best
    assert pick({},None,jaws,ctl.front,tips,-.01*right,0) is None
    monkeypatch.setattr(guide,"clear_probe",lambda *args: False)
    assert pick({},None,jaws,ctl.front,tips) is None


def test_multiple_real_windows_and_tracking(monkeypatch):
    g, ctl = scene()
    front = ctl.front
    right = np.cross(front, guide.UP)
    origin = g.limbs[0,0]+.18*front
    jaws = origin+np.outer([-.17,.17],right)
    x = np.arange(-.169, .17, .002)
    p = np.outer(x,right)
    f = np.outer(abs(x)<.119, -.04*front+.035*guide.UP)
    probes = np.vstack([origin+p+sign*f for sign in (-1,1)])
    obs = {i:probes for i in range(1,5)}
    monkeypatch.setattr(guide,"clear_probe",lambda *args: True)
    result = guide.scoop_slot(obs, FakeGeo, jaws, front, g.limbs[:,0])
    assert guide.viable(result)
    assert np.linalg.norm(result["center"]-origin)<.011
    again = guide.scoop_slot(obs, FakeGeo, jaws, front, g.limbs[:,0], .041*right, 0)
    assert np.linalg.norm(again["center"]-origin-.041*right)<.012


@pytest.mark.parametrize("tilt,change", [(30,0),(50,10),(65,14)])
def test_rotate_only_while_ahead(tilt,change):
    g,ctl = scene()
    g.scoop = diagonal
    g.roll, g.twist = np.deg2rad([5., -50.])
    start = g.roll
    opening = dict(center=g.limbs[0,0]+.15*ctl.front, angle=np.deg2rad(tilt))
    g.line_up(ctl,1234,ctl.goal,opening)
    assert g.lead == 0 and ctl.label == "align_first"
    assert np.rad2deg(start-g.roll) == pytest.approx(change)
    assert min((ctl.end-g.tip)@ctl.front) >= .095-1e-8


def test_new_opening_search_timing(monkeypatch):
    g, ctl = scene()
    g.scoop = diagonal
    g.span_limit = None
    obs = dict(controller_target=np.zeros((2,9)))
    obs["controller_target"][:,4] = [1.30,-1.10]
    monkeypatch.setattr(guide, "slot", lambda *args,**kwargs: None)
    starts = {}
    for tick in range(998,1801):
        g.update(ctl,obs,tick,ctl.goal)
        if ctl.finished:
            continue
        starts.setdefault(ctl.label,tick)
        step = (ctl.end-ctl.goal)/ctl.remaining
        assert np.linalg.norm(step,axis=1).max() <= .004001
        ctl.goal += step
        roll = obs["controller_target"][:,4]
        roll += np.clip([g.roll+g.twist,-g.roll+g.twist]-roll,-.065*.275,.065*.275)
        ctl.remaining -= 1
        ctl.finished = not ctl.remaining
    assert starts["scoop_6"] < 1440
    assert starts["scoop_7"] < 1510
    assert starts["scoop_9"] < 1650
    assert not g.tries
