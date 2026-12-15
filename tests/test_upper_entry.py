"""Public camera projections and synthetic kinematics, without cloth physics."""
import numpy as np

from participant.score_first import policy, upper_entry as upper
from test_offline_entry import Bench, side


def pilot():
    b = Bench()
    limbs = b.entry.limbs
    b.entry = upper.UpperEntry(limbs[:, 0], limbs, b.entry.front, policy)
    return b


def engage(b):
    b.until("align")
    b.until("lower", left=True)
    b.until("align", left=True)
    b.until("verify", left=True, right=True)
    assert not b.entry.upper and b.support.started is None
    for _ in range(11):
        assert b.step(left=True, right=True) == "verify"
    assert b.step(left=True, right=True, sustained=True) == "elbow"
    assert not b.entry.upper


def readings(rim=.14):
    return [dict(rim=rim, blue=rim-.015, grip=True, flank=.015, band=True) for _ in range(2)]


def test_wrist_behavior_unchanged_until_first_authorized_pull():
    b, original = pilot(), Bench()
    for _ in range(500):
        phase = original.entry.phase
        left = phase in ("align", "test", "lower", "cross", "verify")
        right = left and original.entry.active == 1
        obs = dict(left=left, right=right, sustained=left and right)
        assert b.step(**obs) == original.step(**obs)
        for key in ("base_pose_world", "controller_target", "grasp_pose_base"):
            np.testing.assert_array_equal(b.obs[key], original.obs[key])
        assert not b.entry.upper
        if b.entry.phase == "elbow":
            break
    assert b.support.started == b.support.step
    assert b.support.tests == original.support.tests


def test_alternating_draws_use_measured_arm_axis_and_relieve_stall(monkeypatch):
    b = pilot()
    engage(b)
    e = b.entry
    monkeypatch.setattr(e, "_measure_arms", lambda *args: readings())
    b.until("forearm_draw")
    first = e.motion[0]
    assert e.upper
    np.testing.assert_allclose(e.goal[first]-e.pos[first], .018*e.along[first])
    for _ in range(25):
        if b.step() == "forearm_draw" and e.motion[0] != first:
            break
    assert e.motion[0] == 1-first
    np.testing.assert_allclose(e.goal[1-first]-e.pos[1-first], .018*e.along[1-first])
    for _ in range(25):
        if b.step(move=False) == "ease_arm":
            break
    assert e.phase == "ease_arm"
    assert (e.goal[1-first]-e.pos[1-first]) @ e.along[1-first] < 0


def test_occlusion_inspects_and_fresh_exposure_restarts_wrist_tests():
    b = pilot()
    engage(b)
    assert b.step() == "arm_view"
    assert b.entry.upper
    np.testing.assert_allclose(b.entry.goal, b.entry.pos)
    assert abs(b.entry.yaw-b.entry.heading).max() > .08
    for _ in range(3):
        b.step(exposed=True)
    assert not b.entry.upper and b.support.started is None
    assert not b.support.tests and not any(b.entry.tested)


def test_external_hand_evidence_requires_wrist_and_blue_band_in_addition_to_skin():
    reading = readings(.32)[0]
    profile = side(upper=200, exposed=True)
    assert not upper._exterior(profile, reading, .30)
    for camera in profile["views"].values():
        camera["shell"] = 9
    assert upper._exterior(profile, reading, .30)
    slipped = side(exposed=True)
    slipped["views"] = profile["views"]
    assert not upper._exterior(slipped, reading, .30)
    for changes in (dict(rim=.1), dict(band=False), dict(grip=False), dict(blue=None)):
        assert not upper._exterior(profile, dict(reading, **changes), .30)


def test_repeated_arm_evidence_guides_other_shoulder_without_faking_a_slip(monkeypatch):
    b = pilot()
    engage(b)
    e = b.entry
    e.surface = [np.array([-.16, -.46, -.19]), np.array([.16, -.46, -.19])]
    monkeypatch.setattr(e, "_measure_arms", lambda *args: readings(.31))
    b.until("sleeve_search")
    assert max(np.linalg.norm(e.goal-e.pos, axis=1)) <= .02001
    exposed = side(upper=200, exposed=True)
    for camera in exposed["views"].values():
        camera["shell"] = 9

    def measured(obs, k):
        b.support.depth.sides = [None, exposed]
        return b.current

    b.support.depth.update = measured
    b.until("shoulder_reach")
    assert e.motion[0] == 1 and e.exit_frames[0] >= 3
    assert e.goal[1, 1] < e.pos[1, 1]
    np.testing.assert_allclose(e.goal[0], e.pos[0])
    assert len(b.support.tests) == 2
    b.obs["gripper_close_command"][0, 0] = False
    assert b.step() == "present"
    assert not e.upper and e.exit_frames == [0, 0] and not b.support.tests


def test_single_view_and_detached_yellow_are_insufficient():
    blue = np.column_stack((np.linspace(-.04, .04, 64), np.full(64, .29), np.full(64, .04)))
    yellow = blue+[0, .03, 0]
    jaw = np.array([.04, .32, .04])

    def read(views):
        return upper._bands(views, np.zeros(3), np.eye(3), jaw, .33, .07)

    single = read([(blue, yellow)])
    assert single["rim"] is None and single["blue"] is None and not single["band"]
    double = read([(blue, yellow)]*2)
    assert double["band"] and np.isclose(double["rim"], .32) and double["grip"]
    loose = read([(blue, yellow+[0, .25, 0])]*2)
    assert loose["rim"] is None


def test_striped_shoulder_estimate_needs_contrast_and_camera_agreement():
    elbow = np.array([.18, -.25, -.13])
    points = np.repeat([[.03, -.47, -.31], [.18, -.47, -.20]], 50, axis=0)
    gray = np.tile([40, 210], 50)
    p = upper._shoulder(points, gray, elbow)
    np.testing.assert_allclose(p, [.18, -.47, -.20])
    assert upper._shoulder(points, gray*0, elbow) is None
    assert upper._agree([p]) is None
    assert upper._agree([p, p+.10]) is None
    np.testing.assert_allclose(upper._agree([p, p+.01]), p+.005)
