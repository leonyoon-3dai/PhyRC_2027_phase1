"""Synthetic public RGB-D. R0 and R1 may exchange sides during rotation."""
import h5py
import numpy as np
import pytest

from participant.score_first import policy, wrist


LIMBS = np.array([[[x, y, 0.] for y in (0., .06, .3)] for x in (-.16, .16)])


def project(obs, cam, targets, color):
    # Invert the published camera calibration to render a small synthetic
    # patch. Each camera measures its own optical depth and pixel position.
    robot = (cam-1) % 2
    base = obs["base_pose_world"][robot]
    points = (targets-base[:3]) @ policy.rot(base)
    tf = policy.HEAD
    if cam < 3:
        grasp = obs["grasp_pose_base"][robot]
        points = (points-grasp[:3]) @ policy.rot(grasp)
        tf = policy.WRIST
    xyz = (points-tf[:, 3]) @ tf[:, :3]
    u, v = np.rint(xyz[:, :2]/xyz[:, 2, None]*policy.FOCAL+127.5).astype(int).T
    obs["rgb"][cam, v, u] = color
    obs["depth"][cam, v, u, 0] = xyz[:, 2]
    obs["depth_valid"][cam, v, u, 0] = True


def frame(right=-.015, left=-.015, probe=(0, 0), levels=(-.04, .04), flipped=False):
    obs = {
        "base_pose_world": np.zeros((2, 7)),
        "grasp_pose_base": np.zeros((2, 7)),
        "rgb": np.zeros((5, 256, 256, 3), dtype=np.uint8),
        "depth": np.zeros((5, 256, 256, 1), dtype=np.float32),
        "depth_valid": np.zeros((5, 256, 256, 1), dtype=bool),
    }
    for i, progress in enumerate((right, left)):
        robot = 1-i if flipped else i
        x = (2*i-1)*(.19-probe[i])
        obs["base_pose_world"][robot] = [x, -.90, -1.05, 2**-.5, 0., 0., 2**-.5]
        obs["grasp_pose_base"][robot] = [.90+progress, 0., 1.05+np.mean(levels), 1., 0., 0., 0.]
    for i, progress in enumerate((right, left)):
        robot = 1-i if flipped else i
        x = LIMBS[i, 0, 0]
        stripe = np.linspace(x-.035, x+.035, 100)
        for cam in (robot+1, 4-robot):
            for z in levels:
                project(obs, cam, np.array([[a, progress, z] for a in stripe]), [240, 220, 32])
            for z in (-.01, 0., .01):
                project(obs, cam, np.array([[a, .02, z] for a in stripe]), [230, 220, 216])
    return obs


@pytest.mark.parametrize("levels", [(-.096, -.044), (.044, .096)])
def test_both_lips_pass_same_side_is_miss(levels):
    tracker = wrist.WristTracker(LIMBS, policy)
    row = tracker.observe(0, frame(.09, .09, levels=levels))
    assert row["right"] == row["left"] == "miss"
    assert not row["confirmed"]


@pytest.mark.parametrize("damage", ["invalid", "nan", "covered", "disagreement", "fold", "narrow"])
def test_missing_or_conflicting_corroboration(damage):
    tracker = wrist.WristTracker(LIMBS, policy)
    assert tracker.observe(0, frame())["right"] == "outside"
    obs = frame(.02)
    if damage == "invalid":
        obs["depth_valid"][4] = False
    elif damage == "nan":
        obs["depth"][1] = np.nan
    elif damage == "covered":
        obs["rgb"][4, obs["rgb"][4, ..., 2] == 216] = 0
    elif damage == "disagreement":
        obs["depth"][4, obs["rgb"][4, ..., 2] == 32] += .030
    elif damage == "fold":
        obs = frame(.02, levels=(-.048, -.020, .042))
    elif damage == "narrow":
        obs = frame(.02, levels=(-.024, .024))
    assert tracker.observe(1, obs)["right"] == "unknown"
    assert tracker.observe(2, frame(.05))["right"] == "unknown"
    assert tracker.observe(3, frame(.08))["right"] == "unknown"


@pytest.mark.parametrize("flipped", [False, True])
@pytest.mark.parametrize("interrupt", ["withdrawn", "unknown"])
def test_sequence_requires_motion_relief_and_ten_complete_intervals(flipped, interrupt):
    tracker = wrist.WristTracker(LIMBS, policy)

    def see(step, *args):
        return tracker.observe(step, frame(*args, flipped=flipped))

    start = see(0)
    assert start["views"]["right"]["robot"] == int(flipped)
    assert see(1, .02)["right"] == "partial"
    see(2, .05)
    for i in range(3, 17):
        assert see(i, .08)["right"] == "entered"  # a stationary hold is insufficient
    for i in range(17, 20):
        row = see(i, .08, -.015, (0, .007))
    assert row["right"] == "seated" and row["first"] == "right"
    assert see(20, .08, .02)["left"] == "partial"
    see(21, .08, .05)
    assert see(22, .08, .08)["left"] == "entered"
    for i in range(23, 36):
        row = see(i, .08, .08, (.007, 0))
        assert row["confirmed"] == (i >= 35)
    assert row["hold_intervals"] == 10
    end = frame(.05, .08, flipped=flipped)
    if interrupt == "unknown":
        end["depth_valid"][2 if flipped else 1] = False
    dropped = tracker.observe(36, end)
    assert dropped["right"] == interrupt and dropped["left"] == "seated"
    assert dropped["hold_intervals"] == 0 and not dropped["confirmed"]
    with pytest.raises(ValueError):
        see(36)
    assert see(38, .08, .08)["left"] == "unknown"


def test_simultaneous_crossing_does_not_confirm_sequential_entry():
    tracker = wrist.WristTracker(LIMBS, policy)
    for i, x in enumerate([-.015, .02, .05, .08]):
        tracker.observe(i, frame(x, x))
    for i in range(4, 20):
        row = tracker.observe(i, frame(.08, .08, (.007, .007)))
    assert row["right"] == row["left"] == "seated"
    assert row["first"] is None and not row["confirmed"]


def test_swap_resets_before_new_crossing():
    tracker = wrist.WristTracker(LIMBS, policy)
    tracker.observe(0, frame())
    assert tracker.observe(1, frame(.02))["right"] == "partial"
    assert tracker.observe(2, frame(.05, flipped=True))["right"] == "unknown"
    ambiguous = frame()
    ambiguous["base_pose_world"][:, 0] = 0
    assert tracker.observe(3, ambiguous)["views"] == {}


def test_offline_requires_complete_aligned_trace(tmp_path):
    from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS, record_boundary, rgbd_file
    path = tmp_path / "rgbd.hdf5"
    obs = {k: np.zeros(shape, dtype) for k, (dtype, shape) in RGBD_FIELDS.items()}
    with rgbd_file(path, 2) as file:
        for step in range(3):
            obs["simulation_time_s"] = 1+step/20
            record_boundary(file, step, obs, obs["previous_action"])
    report = wrist.analyze(path)
    assert report["limbs"] is None and report["max_hold_s"] == 0
    assert [r["step"] for r in report["frames"]] == [0, 1, 2]
    with h5py.File(path, "r+") as f:
        f["simulation_time_s"][2] = 1.15
    with pytest.raises(ValueError):
        wrist.analyze(path)


def test_an_isolated_wrist_image_cannot_establish_entry():
    tracker = wrist.WristTracker(LIMBS, policy)
    assert tracker.observe(0, frame(.08))["right"] == "unknown"
    tracker.observe(1, frame())
    # No intermediate observation of the fingertips crossing.
    assert tracker.observe(2, frame(.08))["right"] == "unknown"


def test_motion_without_tension_relief_or_settling_does_not_seat():
    tracker = wrist.WristTracker(LIMBS, policy)
    for i, x in enumerate([-.015, .02, .05, .08]):
        tracker.observe(i, frame(x))
    for i in range(4, 9):
        # Equal translation gives no evidence of relief in the jaw span.
        row = tracker.observe(i, frame(.08, probe=(-.006, .006)))
        assert row["right"] == "entered"
    for i, motion in enumerate([.006, .014, .018, .018], 9):
        row = tracker.observe(i, frame(.08, probe=(0, motion)))
        assert row["right"] == "entered"


def test_detached_yellow_edges_are_not_the_gripped_hem():
    tracker = wrist.WristTracker(LIMBS, policy)
    row = tracker.observe(0, frame(probe=(.135, 0)))
    assert row["right"] == "unknown" and row["left"] == "outside"
    assert row["views"]["right"]["wrist"] == "no_supported_band"
