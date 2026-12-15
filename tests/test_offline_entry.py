"""CPU checks with synthetic observations. These do not reproduce cloth physics."""
import numpy as np
import pytest

from participant.score_first import offline_entry, policy, retention, tip_sections
from test_score_rim_observation import scene


def test_centered_and_displaced_camera_splits():
    obs, jaws, limbs, front = scene()
    limbs[:, 0] += np.outer([-.09, .09], np.cross(front, offline_entry.UP))
    rows = tip_sections.observe(obs, jaws, limbs, front)
    # The top lip is already above the tip. It is not a low opening.
    assert not offline_entry._pocket(rows["left"])[0]
    limbs[:, 0, 2] += .025
    rows = tip_sections.observe(obs, jaws, limbs, front)
    ready, delta = offline_entry._pocket(rows["left"])
    assert ready
    np.testing.assert_allclose(delta, 0, atol=.003)
    rows = dict(nearby20=[[40, -82, -40, 53, -75, 1]], at_tip20=None, nearest_40_80=None)
    ready, delta = offline_entry._pocket(rows)
    assert not ready and delta[0] == -.04
    rows["nearby20"] = []
    assert offline_entry._pocket(rows) == (False, None)


def side(upper=29, exposed=False):
    return dict(wrist=71, views={c: dict(warm=8 if exposed else 0, shell=0,
                                           contrast=[130, 195]) for c in (1, 3)},
                patches=[dict(yz=[y, z], x=[-12, 12], overlap=[[1, 3]])
                         for y, z in ((upper, 35), (145, -42))])


class Bench:
    """Integrate the public velocity calibration without lag or external load."""

    def __init__(self, reverse=False):
        tips = np.array([[.17, 0, 1.15], [-.17, 0, 1.15]])
        limbs = tips[:, None]+np.array([[0., 0., 0.], [0., -.06, -.04], [0., -.25, -.16]])
        self.entry = offline_entry.Entry(tips, limbs, np.array([0., 1., 0.]), policy)
        self.support = retention.Retention()
        self.support.axis = np.array([1., 0., 0.])
        self.support.depth.update = lambda obs, k: self.current
        self.obs = dict(base_pose_world=np.zeros((2, 7)), grasp_pose_base=np.zeros((2, 7)),
                        controller_target=np.zeros((2, 9)), gripper_close_command=np.ones((2, 1), bool),
                        rgb=np.zeros((5, 256, 256, 3), np.uint8),
                        depth=np.zeros((5, 256, 256, 1), np.float32),
                        depth_valid=np.zeros((5, 256, 256, 1), bool))
        for i in (0, 1):
            robot = 1-i if reverse else i
            yaw = .18-i*np.pi
            base = self.obs["base_pose_world"][robot]
            base[3:] = [np.cos(yaw/2), 0., 0., np.sin(yaw/2)]
            grasp = self.obs["grasp_pose_base"][robot]
            grasp[:] = [.48, -.08742, 1.19, 1., 0., 0., 0.]
            base[:3] = np.array([.18*(2*i-1), .18, 1.19])-policy.rot(base) @ grasp[:3]
            self.obs["controller_target"][robot, :5] = [
                1.19-.1782205+.295358*np.sin(.22), .48-.1709-.295358*np.cos(.22),
                0., .22, 1.3-2.4*i]

    def step(self, left=False, right=False, exposed=False, probe=False, sustained=False, move=True):
        self.current = dict(left=left, right=right, sustained=sustained,
                            left_probe_mm=[29, 145, 71] if probe else None)
        self.support.depth.sides = [None, side(exposed=exposed) if exposed or probe else None]
        self.support.observe(self.obs, self.support.step+1)
        bases = self.obs["base_pose_world"]
        grasps = self.obs["grasp_pose_base"]
        jaws = np.stack([policy.world(g[:3], b) for g, b in zip(grasps, bases)])
        a = self.entry.step(self.obs, jaws, self.support)
        assert a.shape == (2, 9) and a.dtype == np.float32
        assert np.all(abs(a) <= 1)
        if move:
            for b, g, target, act in zip(bases, grasps, self.obs["controller_target"], a):
                b[:3] += policy.rot(b)[:, :2] @ act[:2]*.616/20
                angle = np.arctan2(b[6], b[3])+2.86*act[2]/40
                b[3:] = [np.cos(angle), 0., 0., np.sin(angle)]
                target[:5] += act[3:8]*[.077, .0605, .275, .275, .275]
                g[2] += act[3]*.077
        return self.entry.phase

    def until(self, phase, **kw):
        for _ in range(350):
            if self.step(**kw) == phase:
                return
        pytest.fail(f"Expected {phase}, reached {self.entry.phase}")


@pytest.mark.parametrize("reverse", [False, True])
def test_real_travel_and_continuous_support_gate_elbow(reverse):
    bench = Bench(reverse)
    bench.until("align")
    bench.until("test", left=True)
    for _ in range(7):
        bench.step(left=True, move=False)
    assert not bench.support.tests
    bench.until("lower", left=True)
    test = bench.support.tests["left"]
    assert test["jaw"] == ("R0" if reverse else "R1")
    assert 5 <= test["inward_mm"] <= 10
    bench.until("cross", left=True)
    assert bench.entry.pos[1, 2] < bench.entry.tip[1, 2]-.118
    bench.until("align", left=True)
    bench.until("test", left=True, right=True)
    bench.until("verify", left=True, right=True)
    assert bench.support.tests["right"]["jaw"] != test["jaw"]
    for _ in range(9):
        assert bench.step(left=True, right=True, sustained=True) == "verify"
    assert bench.step(left=True, right=True) == "verify"
    assert bench.step(left=True, right=True, sustained=True) == "elbow"
    assert bench.support.started == bench.support.step
    np.testing.assert_allclose(np.linalg.norm(bench.entry.goal-bench.entry.pos, axis=1),
                               [.004, .016], atol=1e-6)
    assert bench.step(left=False, right=True) == "verify"
    bench.until("hold", left=True, right=True, sustained=True)


def test_unresolved_observations_change_view_without_passing_wrist():
    bench = Bench()
    bench.until("align")
    old = bench.entry.goal.copy()
    bench.until("lift")
    assert np.linalg.norm(bench.entry.goal-old) > .01
    bench.until("open")
    assert bench.entry.tries[0] == 1
    assert not bench.support.tests and bench.support.started is None


def test_diagnostic_requires_fresh_formal_travel():
    bench = Bench()
    bench.until("align")
    bench.until("diagnose", probe=True)
    bench.until("follow", probe=True)
    assert not bench.support.pending and not bench.support.tests
    bench.until("test", left=True)
    bench.step(left=True, move=False)
    assert not bench.support.tests
    bench.until("lower", left=True)


def test_slip_during_right_entry_replaces_left_and_retests_both():
    bench = Bench()
    bench.until("align")
    bench.until("lower", left=True)
    bench.until("align", left=True)
    for _ in range(3):
        bench.step(exposed=True)
    assert bench.entry.recovering and not bench.support.tests
    assert bench.entry.active == 1
    bench.until("lower", right=True)
    assert bench.entry.active == 0
    bench.until("align", right=True)
    bench.until("verify", left=True, right=True)
    assert bench.support.tests["right"]["start"] >= bench.support.tests["left"]["end"]
    assert bench.support.started is None


def test_visible_fold_shifts_both_jaws_without_a_blind_lift(monkeypatch):
    bench = Bench()
    row = dict(nearby20=[[40, -82, -40, 53, -75, 1]], at_tip20=None, nearest_40_80=None)
    monkeypatch.setattr(tip_sections, "observe", lambda *a: {"left": row})
    bench.until("align")
    e = bench.entry
    for _ in range(120):
        bench.step()
        if e.adjusted:
            break
    assert e.adjusted == 1
    np.testing.assert_allclose((e.goal-e.pos)[:, 0], [-.024, -.024], atol=.001)
    for _ in range(160):
        phase = bench.step()
        assert phase != "lift"
        if phase == "open":
            break
    assert phase == "open"


def test_stalled_underpass_unloads_instead_of_advancing():
    bench = Bench()
    bench.until("align")
    for _ in range(150):
        if bench.step(move=False) == "unload":
            break
    e = bench.entry
    assert e.phase == "unload" and e.goal[0, 1] > e.pos[0, 1]
    assert not bench.support.pending


def test_occlusion_alone_does_not_invalidate_a_measured_probe():
    bench = Bench()
    bench.until("align")
    bench.until("lower", left=True)
    for _ in range(12):
        bench.step()
    assert "left" in bench.support.tests and not bench.entry.recovering
    bench.obs["gripper_close_command"][0] = False
    assert bench.step() == "present"
    assert not bench.support.tests and not any(bench.entry.tested)


def test_early_nearby_lip_cannot_authorize_a_formal_test():
    assert offline_entry._arm(side(upper=-23), False) == "rising"
    assert offline_entry._arm(side(upper=65), False) == "tip"
    assert offline_entry._arm(side(upper=77), False) == "wrist"
    assert offline_entry._arm(side(upper=77, exposed=True), False) == "outside"
    assert offline_entry._arm(None, False) == "unknown"
