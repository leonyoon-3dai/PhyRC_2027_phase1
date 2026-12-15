"""Synthetic public observations and per-camera clouds, no recorded trajectory."""
import json

import numpy as np
import pytest

from participant.score_first import cuff_window as cuff


@pytest.fixture
def scene(monkeypatch):
    # Arms point along +Y. Wearer right is -X. Simulate two independent
    # calibrated returns per side and exercise the real multiview filters.
    limbs = np.array([[[x, y, 0.] for y in (0., .08, .32)] for x in (-.20, .20)])
    monkeypatch.setattr(cuff.hands, "estimate_limbs", lambda ref: limbs)
    monkeypatch.setattr(cuff.policy, "colors", lambda obs, cam: ("blue", "yellow", None))
    monkeypatch.setattr(cuff.policy, "cloud", lambda obs, cam, color, stride=1: obs[cam][color])
    base = np.zeros((2, 7))
    base[:, 3] = 1
    grasp = base.copy()
    grasp[:, :3] = limbs[::-1, 2]
    obs = dict(base_pose_world=base, grasp_pose_base=grasp,
               gripper_close_command=np.ones((2, 1), bool),
               rgb=np.zeros((5, 256, 256, 3), np.uint8), depth=np.zeros((5, 256, 256, 1)),
               depth_valid=np.zeros((5, 256, 256, 1), bool))

    def arm(side, hem=300, blue=270, fist_views=2):
        i = cuff.SIDES.index(side)
        x = grasp[i, 0]
        for j, cam in enumerate((1+i, 3+i)):
            patch = np.column_stack((x+np.linspace(-.012, .012, 16), np.zeros((16, 2))))
            shell = patch+[0, blue*.001, 0]
            if j < fist_views:
                shell = np.vstack([shell, patch+[(1-2*i)*.02, 0, 0]])
            obs[cam] = dict(blue=shell, yellow=patch+[0, hem*.001, 0])

    for name in cuff.SIDES:
        arm(name, hem=240, blue=190)
    return cuff.CuffWindow(obs), obs, arm


def feed(window, obs, steps):
    for step in steps:
        window.observe(obs, step)
    return json.loads(json.dumps(window.report(), allow_nan=False))


@pytest.mark.parametrize("lead,other", [("left", "right"), ("right", "left")])
def test_either_arm_can_lead_after_opposite_hem_stalls(scene, lead, other):
    window, obs, arm = scene
    for k in range(45):
        arm(lead, hem=280+k)
        report = feed(window, obs, [k+123])
        assert report["samples"] == k//4+1
        assert report["side"] == (lead if k == 44 else None)
    assert report[other]["plateau"] and not report[lead]["plateau"]
    assert report[lead]["hem_change_mm"] == 36
    assert report[lead]["fist_blue_x_mm"] == (-20 if lead == "left" else 20)


@pytest.mark.parametrize("changes", [dict(hem=274), dict(blue=234), dict(fist_views=1)])
def test_same_side_needs_three_complete_multiview_samples(scene, changes):
    window, obs, arm = scene
    arm("left", **changes)
    assert feed(window, obs, range(45))["side"] is None
    arm("left")
    assert feed(window, obs, range(45, 56))["side"] is None
    assert feed(window, obs, [56])["side"] == "left"
    arm("left", fist_views=0)
    assert feed(window, obs, range(57, 61))["side"] is None


@pytest.mark.parametrize("motion", [lambda k: k, lambda k: -k, lambda k: 20*(k//4 % 2)])
def test_advancing_retreating_or_oscillating_hems_are_not_a_plateau(scene, motion):
    window, obs, arm = scene
    for k in range(45):
        arm("right", hem=320+motion(k))
        arm("left", hem=260+motion(k), blue=180)
        window.observe(obs, k)
    report = window.report()
    assert report["side"] is None and report["reason"] == "no hem plateau"


def test_keep_lead_while_supported_and_abstain_on_initial_tie(scene):
    window, obs, arm = scene
    arm("right")
    arm("left")
    assert feed(window, obs, range(45))["side"] is None
    arm("left", blue=250)
    assert feed(window, obs, range(45, 57))["side"] == "right"
    arm("left", blue=310, hem=330)
    assert feed(window, obs, range(57, 69))["side"] == "right"
    arm("right", blue=190)
    assert feed(window, obs, range(69, 73))["side"] == "left"


@pytest.mark.parametrize("loss", ["gap", "open", "pose", "image", "single_view", "command"])
def test_reset_on_discontinuity_or_missing_evidence(scene, loss):
    window, obs, arm = scene
    arm("right")
    assert feed(window, obs, range(45))["side"] == "right"
    if loss == "open":
        obs["gripper_close_command"][0] = False  # Between 5 Hz readings.
    elif loss == "pose":
        obs["base_pose_world"][1, 0] = np.nan
    elif loss == "image":
        del obs["depth"]
    elif loss == "command":
        del obs["gripper_close_command"]
    elif loss == "single_view":
        obs[3]["yellow"] = np.empty((0, 3))
    report = feed(window, obs, range(46 if loss == "gap" else 45, 49))
    assert report["side"] is None and report["samples"] <= 1


def test_missing_reference_never_selects_a_side():
    window = cuff.CuffWindow(None)
    assert feed(window, {}, range(60))["side"] is None


@pytest.mark.parametrize("side,jaw,blue", [("left", 9, 3), ("right", 11, 4), ("right", 9, 8)])
def test_decision_response_tracks_real_fist_and_transient_opposite_loss(scene, side, jaw, blue):
    from participant.score_first.cuff_search import ResponseDressing
    from test_score_operator_progress import choice, report, views

    _, obs, arm = scene
    arm(side)
    d = ResponseDressing(obs)
    i = cuff.SIDES.index(side)
    other = cuff.SIDES[1-i]
    for k in range(45):
        assert d.observe(obs, k)
    start = d.packet(views())
    assert start["cuff_search"]["target"] == side and "sleeve" in start["allowed"]
    initial = choice("sleeve", report(right_elbow="short", left_elbow="short"))
    d.command(initial, obs, 44, views())
    # Deliberately supply motion absent from the commanded zero rows. The
    # opposite hem retreats at a 5 Hz sample then recovers before dispatch.
    arm(other, hem=186, blue=190)
    for k in range(45, 49):
        assert d.observe(obs, k)
    arm(other, hem=238, blue=190)
    sign = 1 if side == "right" else -1
    obs["grasp_pose_base"][i, 0] += sign*jaw*.001
    for cam in (1+i, 3+i):
        obs[cam]["blue"][-16:, 0] += sign*blue*.001
    assert d.observe(obs, 49)
    packet = d.packet(views())
    assert packet == d.packet(views()) == json.loads(json.dumps(packet, allow_nan=False))
    data = packet["cuff_search"]["response"]
    assert data["fist_blue_x_mm"][side] == sign*(20-blue)
    probe = data["last_probe"]
    assert probe == dict(side=side, start=44, end=49, jaw_mm=jaw, jaw_dx_mm=-sign*jaw,
                         other_jaw_mm=0, blue_dx_mm=-sign*blue, centering_mm=blue,
                         hem_mm=0, other_hem_mm=-2, low_mm=0, other_low_mm=-54, weak_blue=blue < 5)
    assert not packet["release_options"] and "shoulder" not in packet["allowed"]
    # A review cannot overwrite the last attempted probe or masquerade as a new one.
    d.command(choice("review", report(right_elbow="short", left_elbow="short")), obs, 49, views())
    arm(side, fist_views=1)
    for k in range(50, 53):
        assert d.observe(obs, k)
    after = d.packet(views())
    assert "sleeve" not in after["allowed"] and not after["release_options"]
    data = after["cuff_search"]["response"]
    assert data["last_probe"] == probe
    assert data["since_decision"][side]["weak_blue"] is None
    assert data["since_decision"][side]["blue_dx_mm"] is None
    assert data["since_decision"][side]["other_low_mm"] == 0
    assert after == json.loads(json.dumps(after, allow_nan=False))
