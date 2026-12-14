"""V9.14 side roll followed by asymmetric height and horizontal relaxation."""
from types import SimpleNamespace
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import approach, diagonal, guide, package, policy, transfer
from test_score_guide import FakeGeo
from test_score_lift import scene


@pytest.mark.parametrize("flip", [True, False])
@pytest.mark.parametrize("yaw", [-.7, .2])
@pytest.mark.parametrize("limit", [.35,.406])
def test_geometry_and_reversal(flip, yaw, limit):
    front = np.array([np.cos(yaw), np.sin(yaw), 0.])
    right = np.cross(front, guide.UP)
    center = np.array([.06, -.20, 1.13])
    hands = center+np.outer([.19, -.19], right)
    limbs = np.stack([hands+.03*front+.02*guide.UP, hands-.03*front, hands-.2*front], axis=1)
    for k, (side, roll0, roll1) in enumerate(diagonal.CYCLES):
        sign = 1 if flip else -1
        prev = None
        for j in range(3):
            pair, roll, twist, _ = diagonal.target(k*3+j+1, limbs, front, flip, limit)
            diff = (pair[1]-pair[0])*sign
            assert np.linalg.norm(diff) <= limit+1e-8
            assert diff@right > 0
            assert pair[:, 2].max() <= 1.28
            assert min(pair@front)-max(limbs[:,0]@front) >= .15-1e-8
            np.testing.assert_allclose(np.rad2deg([sign*roll+twist, -sign*roll+twist]),
                                       [roll0, roll1], atol=1e-6)
            if j == 0:
                assert diff[2] == 0
            elif j == 1:
                assert diff[2] == pytest.approx(.2*(2*side-1))
                prev = np.linalg.norm(diff)
            else:
                assert diff[2] == pytest.approx(.2*(2*side-1))
                assert diff @ right == pytest.approx(.26)
                assert np.linalg.norm(diff) < prev
                eased = diagonal.ease(pair,front)
                np.testing.assert_allclose(eased.mean(0), pair.mean(0))
                assert np.linalg.norm(eased[1]-eased[0]) == pytest.approx(np.linalg.norm(diff))
                assert abs(eased[1,2]-eased[0,2]) == pytest.approx(.075)


@pytest.mark.parametrize("direction", [1,-1])
def test_sheared_gap_only_triggers_level_and_fresh_checks(direction):
    g, ctl = scene()
    g.diagonal = diagonal
    front = ctl.front
    right = np.cross(front, guide.UP)
    jaws = np.outer([-.5,.5], .26*right+direction*.20*guide.UP)
    ctl.goal = jaws.copy()
    x = np.arange(-.129, .13, .002)
    line = np.outer(x, right+direction*.20/.26*guide.UP)
    opening = np.outer((abs(x)<.094)*.043, (-front+guide.UP)/np.sqrt(2))
    p = np.vstack([line+s*opening for s in (-1,1)])
    obs = {i:p for i in range(1,5)}
    real = guide.lift_slot(obs,FakeGeo,jaws,front)
    cue = guide.slot(obs,FakeGeo,jaws,front,prefer_viable=True,remove_slope=True)
    assert not guide.viable(real)
    assert cue["level_cue"] and 'tilted' not in cue and 'angle' not in cue
    ctl.geo = FakeGeo
    assert not g.try_easing(ctl,obs,1000,jaws)
    assert not g.try_easing(ctl,obs,1008,jaws)
    assert g.try_easing(ctl,obs,1012,jaws)
    assert ctl.label == 'ease_diagonal' and g.mode == 'scan'
    assert not g.tries and not g.ready


@pytest.mark.parametrize("obstacle", ["none", "tip", "jaw", "nan"])
def test_check_finger_sweep(obstacle):
    g,ctl = scene()
    base = np.tile([0.,0.,0.,1.,0.,0.,0.],(2,1))
    jaws = g.hands+.17*ctl.front+.10*guide.UP
    if obstacle == "jaw":
        jaws[0, 2] -= .10
    tips = np.repeat(jaws[:,None],2,axis=1)
    if obstacle == "tip":
        tips[1,0,2] -= .10
    if obstacle == "nan":
        tips[1,0,2] = np.nan
    o = dict(fingertip_position_base=tips, base_pose_world=base)
    assert diagonal.room(o, policy, jaws, jaws-.5*ctl.front, g.limbs) == (obstacle == "none")


def test_oblique_width_is_reviewed_without_changing_old_metric(monkeypatch):
    g,ctl = scene()
    jaw, *_ = diagonal.target(3, g.limbs, ctl.front, True, .4)
    base = np.tile([0.,0.,0.,1.,0.,0.,0.],(2,1))
    grip = base.copy()
    grip[:,:3] = jaw
    obs = dict(grasp_pose_base=grip, base_pose_world=base)
    monkeypatch.setattr(approach.facing,"sections",lambda *_: [])
    monkeypatch.setattr(approach.facing,"select",lambda *_: None)
    monkeypatch.setattr(guide,"slot",lambda *args, **kwargs: None)
    row = approach.measure(obs, policy, ctl.front, g.limbs[:,0], 1111, True, True)
    assert row["oblique"] and not row["aligned"] and row["resolved_sections"] == 0
    assert row["jaw_span_mm"] == pytest.approx(np.hypot(260,200))


def test_early_postures_fit_before_end(tmp_path,monkeypatch):
    out = tmp_path/'trial.zip'
    package.package(out,entry="v9-diagonal")
    with ZipFile(out) as z:
        assert 'diagonal.py' in z.namelist() and 'v9_port.py' not in z.namelist()
    agent = transfer.Transfer(policy, None, entry='v9-diagonal')
    assert agent.guide is not None
    assert not agent.pickup.inner_grip and not agent.pickup.outer_grip and agent.pickup.upper is None
    g,ctl = scene()
    g.diagonal = diagonal
    g.roll,g.twist = 1.2,.1
    obs = dict(controller_target=np.zeros((2,9)))
    obs["controller_target"][:,4] = [1.30,-1.10]
    monkeypatch.setattr(guide,"slot",lambda *args, **kwargs: None)
    phases = {}
    for tick in range(1018,1801):
        g.update(ctl,obs,tick,ctl.goal)
        if ctl.finished:
            continue
        phases.setdefault(ctl.label,tick)
        change = (ctl.end-ctl.goal)/ctl.remaining
        assert np.linalg.norm(change,axis=1).max() <= .004001
        ctl.goal += change
        roll = obs["controller_target"][:,4]
        roll += np.clip([g.roll+g.twist,-g.roll+g.twist]-roll, -.065*.275, .065*.275)
        ctl.remaining -= 1
        ctl.finished = not ctl.remaining
    assert phases['diagonal_3'] < phases['diagonal_6'] < phases['diagonal_9'] < 1650
    assert not g.tries


def test_presentation_prepares_roll_before_lowering():
    from participant.score_first import hem
    from test_score_pickup import blank
    g,ctl = scene()
    g.diagonal = diagonal
    pickup = SimpleNamespace(axes=np.eye(3), origin=np.zeros((2,3)), neck_up=True)
    actor = hem.Opening(policy, pickup, g.hands, g)
    seq = list(actor.path)
    actor.path = iter(seq[-1:])
    obs = blank()
    obs['controller_target'][:,4] = [1.30,-1.10]
    actor(obs,900,ctl.goal)
    assert g.stage == 1 and not g.started
    assert actor.label == 'present_hem'
    assert g.roll == g.twist == 0.
    assert actor.end[0, 2] == actor.end[1, 2]
    assert np.linalg.norm(actor.end[1]-actor.end[0]) == pytest.approx(.36)
