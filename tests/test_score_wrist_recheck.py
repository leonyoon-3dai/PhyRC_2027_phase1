"""Restored wrist preflight on synthetic public data and one closed V9.25 recording."""
from copy import deepcopy
import json
from pathlib import Path

import h5py
import numpy as np
import pytest

from participant.score_first import wrist_recheck as wr
from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS


def _public():
    frame = {k: np.zeros(shape, dtype=dtype) for k, (dtype, shape) in RGBD_FIELDS.items()}
    frame["gripper_close_command"][:] = True
    frame["base_pose_world"][:, 3] = 1
    frame["grasp_pose_base"][:, 3] = 1
    frame["grasp_pose_base"][:, 0] = [-.2, .2]
    frame["depth"].fill(.3)
    frame["depth_valid"].fill(True)
    frame["rgb"][..., 2] = 220
    return frame


@pytest.fixture
def frames(monkeypatch):
    frame = _public()
    ref = [(k, dict(frame, simulation_time_s=np.asarray(k/20))) for k in (100, 110, 120)]
    pair = np.array([[.2, 0., 1.], [-.2, 0., 1.]])
    limbs = np.stack([pair, pair+[0., .070, 0.], pair+[0., .310, 0.]], axis=1)
    monkeypatch.setattr(wr.hands, "estimate_limbs", lambda _: limbs)
    monkeypatch.setattr(wr.hands, "estimate_hands", lambda _: pair)
    monkeypatch.setattr(wr.live, "_reference_points", lambda *_: [np.zeros((8, 3))]*2)
    monkeypatch.setattr(wr.review, "_profile", lambda points: points)

    def views(obs):
        for cam in range(1, 5):
            valid = np.zeros((256, 256), bool)
            valid[0, :12] = obs["depth_valid"][cam, 0, :12, 0]
            if valid.any():
                world = np.repeat(frame["grasp_pose_base"][:, :3], 6, axis=0)
                yield cam, (None, None, world[valid[0, :12]], valid)

    def side(views, *_):
        return dict(wrist=70,
                    patches=[dict(yz=[y, z], x=[-11, 11], cameras=views, overlap=[[1, 2]])
                             for y, z in ((85, 31), (180, -38))],
                    views={i: dict(warm=0, shell=0, contrast=[120, 180]) for i in views})

    monkeypatch.setattr(wr.review, "_views", views)
    monkeypatch.setattr(wr.review, "_side", side)
    return frame, ref, deepcopy(frame), deepcopy(frame)


def check(frames):
    agent, diagnostic = wr.restored_progress(*frames)
    assert json.loads(json.dumps(diagnostic, allow_nan=False)) == diagnostic
    assert diagnostic["accepted"] == (not diagnostic["reasons"])
    return agent, diagnostic


def test_fresh_calibration_without_parent_clock_or_test_credit(frames):
    initial, _, _, restored = frames
    p, d = check(frames)
    assert d["accepted"] and d["reference_steps"] == [100, 110, 120]
    assert d["jaw_delta_mm"] == d["base_angle_deg"] == [0., 0.]
    assert d["restored"]["jaw_order_left_to_right"] == ["R0", "R1"]
    assert p.step == -1 and p.lead is p.started is p.dressing is None
    assert p.depth._step is p.depth._since is p.depth._clock is None
    assert not p.pending and not p.tests and not p.depth._samples
    np.testing.assert_array_equal(p.reference["rgb"], initial["rgb"])
    initial["rgb"].fill(0)
    assert np.any(p.reference["rgb"]) and not wr.supported_start(p)
    p.observe(restored, 0)
    assert p.report()["both_since"] == 0 and not p.report()["elbow_allowed"]
    for k in range(1, 13):
        p.observe(dict(restored, simulation_time_s=np.asarray(k/20)), k)
    assert p.report()["sustained"] and not wr.supported_start(p)


@pytest.mark.parametrize("old", [False, True])
@pytest.mark.parametrize("jaw", [0, 1])
def test_grip_open_is_rejected_before_or_after(frames, old, jaw):
    frames[2 if old else 3]["gripper_close_command"][jaw] = False
    _, d = check(frames)
    assert f"R{jaw} grip command open" in d["reasons"]


def test_origin_shift_and_sign_invariant_rotation(frames):
    after = frames[-1]
    after["base_pose_world"][0, 3:] *= -1
    after["base_pose_world"][1, 1] += .0199
    _, d = check(frames)
    assert d["accepted"] and d["jaw_delta_mm"][1] == pytest.approx(19.9)
    after["base_pose_world"][1, 1] += .0002
    _, d = check(frames)
    assert "R1 jaw moved over 20 mm" in d["reasons"]
    after["base_pose_world"][1, 1] = 0
    half = np.deg2rad(5.1/2)
    after["base_pose_world"][0, 3:] = [np.cos(half), np.sin(half), 0., 0.]
    _, d = check(frames)
    assert d["base_angle_deg"][0] == pytest.approx(5.1)
    assert d["reasons"] == ["R0 base rotated over 5 degrees"]


def test_jaw_order_reversal_rejected(frames):
    frames[-1]["grasp_pose_base"][:, 0] *= -1
    _, d = check(frames)
    assert "Jaw order changed or ambiguous" in d["reasons"]


def test_single_camera_or_lost_color_not_proof(frames):
    after = frames[-1]
    after["depth_valid"][3] = False
    _, d = check(frames)
    assert d["restored"]["wrists"]["right"]["multi_view"]
    assert d["reasons"] == ["left wrist missing multi-view support"]
    after["depth_valid"][:] = True
    after["rgb"][2:] = 0
    _, d = check(frames)
    assert d["restored"]["cloth"]["R0"]["views"] == [1]
    assert "R0 missing multi-view cloth near grip" in d["reasons"]
    after["depth_valid"][:] = False
    _, d = check(frames)
    assert not d["accepted"] and d["restored"]["cloth"]["R1"]["nearest_mm"] is None


def test_bad_geometry_and_nonpublic_frame_rejected(frames):
    after = frames[-1]
    after["unexpected"] = 7
    assert not check(frames)[1]["accepted"]
    del after["unexpected"]
    after["base_pose_world"][0, 3] = .8
    assert not check(frames)[1]["accepted"]
    after["base_pose_world"][0, 3] = 1.
    after["depth"][1, 0, 0, 0] = np.nan
    assert not check(frames)[1]["accepted"]


def test_exact_reference_sequence_required(frames, monkeypatch):
    initial, refs, before, after = frames
    for invalid in (refs[:2], refs[::-1], refs+[refs[-1]], refs[:-1]+[(130, refs[-1][1])]):
        assert not check((initial, invalid, before, after))[1]["accepted"]
    monkeypatch.setattr(wr.live, "_reference_points", lambda *_: None)
    assert not check(frames)[1]["accepted"]


def test_no_stale_support_shortcut():
    state = dict(status="tracking", both_since=4, intervals=10, sustained=True, elbow_allowed=True,
                 right=True, left=True, elbow_started=None,
                 tests=dict(right=dict(start=0, end=2, jaw="R0", inward_mm=5.),
                            left=dict(start=2, end=4, jaw="R1", inward_mm=10.)))
    assert wr.supported_start(state)
    for bad in (dict(both_since=3), dict(intervals=9), dict(elbow_started=4), dict(dressing={}),
                dict(closed=False), dict(closed=[True, False]), dict(gripper_close_command=[[False], [True]]),
                dict(left=False), dict(right=False), dict(sustained=False),
                dict(elbow_allowed=False), dict(tests={}), dict(status="unresolved")):
        assert not wr.supported_start(state | bad)
    for bad in (dict(start=-2), dict(end=5), dict(inward_mm=4.99), dict(inward_mm=np.nan), dict(jaw="R0")):
        tests = state["tests"]
        assert not wr.supported_start(state | dict(tests=tests | dict(left=tests["left"] | bad)))


def test_closed_25_calibration_and_fresh_probes():
    path = Path("/data/phyrc-cp3/output/score-first/dev18207_c48139b8bb64/result/rgbd.hdf5")
    if not path.is_file():
        pytest.skip("Closed V9.25 development trace unavailable")
    with h5py.File(path, "r") as f:
        assert f.attrs["complete"] and f.attrs["n_obs"] == 2401 and f.attrs["policy_hz"] == 20

        def read(step):
            return {key: f[key][step] for key in RGBD_FIELDS}

        initial = read(0)
        refs = [(k, read(k)) for k in range(741, 802, 10)]
        before = read(2375)
    restored = dict(before, simulation_time_s=np.asarray(0.), previous_action=np.zeros((2, 9), np.float32))
    p, d = check((initial, refs, before, restored))
    assert d["accepted"] and d["reference_steps"] == list(range(741, 802, 10))
    for side in ("left", "right"):
        wrist = d["restored"]["wrists"][side]
        assert wrist["multi_view"] and wrist["upper"] and wrist["lower"]
    assert p.step == -1 and not wr.supported_start(p)
    # Sensor-only fixture. Add synthetic opposing jaw displacements to test
    # bookkeeping, then use unchanged original RGB-D and poses for a fresh hold.
    for k in range(14):
        obs = dict(restored, simulation_time_s=np.asarray(k/20),
                   grasp_pose_base=restored["grasp_pose_base"].copy())
        if k in (1, 2):
            obs["grasp_pose_base"][1, :3] -= .007*p.axis @ wr.policy.rot(obs["base_pose_world"][1])
        if k == 2:
            obs["grasp_pose_base"][0, :3] += .007*p.axis @ wr.policy.rot(obs["base_pose_world"][0])
        p.observe(obs, k)
        report = p.report()
        if k == 0:
            assert report["tests"] == {} and report["both_since"] == 0
            p.command(dict(stage="retain", lead="left", first_hand="testing", second_hand="retained"), report)
        elif k == 1:
            assert report["tests"]["left"]["jaw"] == "R1"
            p.command(dict(stage="retain", lead="left", first_hand="retained", second_hand="testing"), report)
        elif k == 2:
            assert report["tests"]["right"]["jaw"] == "R0"
        if k < 12:
            assert not wr.supported_start(report)
    assert wr.supported_start(p) and wr.supported_start(report)
    p.observe(dict(restored, simulation_time_s=np.asarray(.70), gripper_close_command=np.zeros((2, 1), bool)), 14)
    assert not p.tests and not wr.supported_start(p)
