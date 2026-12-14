"""Offline operator telemetry tests with synthetic public RGB-D frames."""
import json

import numpy as np
import pytest

from participant.score_first import operator_sensors as sensors, policy
from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS
from test_hands import scene
from test_score_pickup import render_table


def frame():
    obs = {k: np.zeros(shape, dtype) for k, (dtype, shape) in RGBD_FIELDS.items()}
    obs["base_pose_world"][:, 3] = 1
    obs["grasp_pose_base"][:, 3] = 1
    return obs


def test_rotated_frames_proprioception_and_no_depth():
    first, now = frame(), frame()
    first["base_pose_world"][0, [3, 6]] = np.sqrt(.5)
    first["base_pose_world"][:, :2] = [[.1, .2], [.3, .4]]
    now["base_pose_world"][:, :2] = [[1, 2], [3, 4]]
    now["base_pose_world"][0, [3, 6]] = [0, 1]
    now["grasp_pose_base"][:, :3] = [[.5, -.1, .6], [.4, 0, .8]]
    now["joint_position"][1, 3:11] = [.7, .01, .02, .03, .04, 0., np.pi/6, -np.pi/4]
    now["fingertip_origin_distance"][:, 0] = [.081, .143]
    result = sensors.telemetry(now, first)
    assert result["table"] is None and result["wearer"] is None
    assert result["reset_base_midpoint_T"] == [300, -200, 0]
    assert result["base_yaw_T_deg"] == [90, -90]
    assert result["base_T"] == [[2000, -1000, 0], [4000, -3000, 0]]
    assert result["jaw_B"][0] == [500, -100, 600]
    assert result["jaw_T"] == [[2100, -500, 600], [4000, -3400, 800]]
    assert result["jaw_separation_3d"] == pytest.approx(np.linalg.norm([1900, 2900, 200]), abs=.1)
    assert result["lift"] == [0, 700] and result["arm_extension"] == [0, 100]
    assert result["wrist_yaw_pitch_roll_deg"][1] == [0, 30, -45]
    assert result["finger_origin_spacing"] == [81, 143]
    assert all(w["corner_minus_jaw_B"] is None for w in result["wrist_view"])
    now["controller_target"][:] = 1
    now["previous_action"][:] = -.5
    assert sensors.telemetry(now, first) == json.loads(json.dumps(result, allow_nan=False))


def table_scene():
    initial = frame()
    render_table(initial)
    # Make only R1's head see the sheet, with a real edge ahead of it.
    for key in ("rgb", "depth", "depth_valid"):
        initial[key][4] = initial[key][3]
        initial[key][3] = 0
    v, u = np.indices((256, 256))
    depth = initial["depth"][4, ..., 0]
    x = depth*(policy.HEAD[0, 1]*(v-127.5)/policy.FOCAL+policy.HEAD[0, 2])+policy.HEAD[0, 3]
    across = abs(depth*(u-127.5)/policy.FOCAL)
    initial["depth_valid"][4, ..., 0] &= x > 1.1
    collar = (across < .11) & (abs(x-1.68-across) < .016)
    initial["rgb"][4, collar] = [245, 221, 60]
    return initial


def test_table_and_live_wrist_proximity_remain_independent():
    initial, now = table_scene(), frame()
    now["grasp_pose_base"][:, :3] = [[1.24, -.25, .55], [1.24, .25, .55]]
    now["fingertip_position_base"][:, :, 2] = [[.545, .553], [.56, .58]]
    now["rgb"][1:3, 128:141, 110:146] = [25, 40, 220]
    now["rgb"][1:3, 117:128, 110:146] = [245, 221, 60]
    now["depth"][1:3] = .24
    now["depth_valid"][1:3] = True
    before = {k: v.copy() for k, v in initial.items()}
    detail = sensors.telemetry(now, initial)
    table = detail["table"]
    assert table["source"] == "reset_R1_head"
    assert table["top_z_T"] == 550
    assert table["front_edge_x_T"] == pytest.approx(1100, abs=20)
    assert table["collar_V_up"] is True
    assert table["finger_origin_z_minus_top"] == [[-5, 3], [10, 30]]
    assert table["jaw_z_minus_top"] == [0, 0]
    ends = np.array(table["hem_ends_low_high_y_T"])
    np.testing.assert_allclose(ends[:, 1], [-260, 260], atol=8)
    np.testing.assert_allclose(ends-np.array(detail["jaw_T"]), table["hem_end_minus_jaw_B"], atol=.1)
    assert detail["live_table_band"]["two_lips"] is None
    a, b = detail["wrist_view"]
    assert a["corner_minus_jaw_B"][1] < 0 < b["corner_minus_jaw_B"][1]
    assert 0 < a["cloth_25th_nearest"] < 20 and a["cloth_px_within63mm"] > 100
    for key in before:
        np.testing.assert_array_equal(initial[key], before[key])
    now["depth_valid"][1] = False
    now["depth_valid"][1, 121, 127] = True
    a = sensors.telemetry(now, initial)["wrist_view"][0]
    assert a["cloth_px_within63mm"] == 1 and a["cloth_25th_nearest"] is None
    assert a["corner_minus_jaw_B"] is None
    assert sensors.telemetry(initial, frame())["table"]["source"] == "live_R1_head"


def test_two_lip_gap_requires_both_robots_to_see_both_surfaces():
    initial, now = table_scene(), frame()
    now["grasp_pose_base"][:, :3] = [[1.24, -.25, .55], [1.24, .25, .55]]
    v, u = np.indices((256, 256))
    y = (v-127.5)/policy.FOCAL
    for height, start in ((.557, 1.185), (.600, 1.240)):
        z = (height-policy.HEAD[2, 3])/(policy.HEAD[2, 1]*y+policy.HEAD[2, 2])
        x = z*(policy.HEAD[0, 1]*y+policy.HEAD[0, 2])+policy.HEAD[0, 3]
        band = (x > start) & (x < start+.042) & (abs(z*(u-127.5)/policy.FOCAL) < .12)
        for cam in (3, 4):
            now["depth"][cam, band, 0] = z[band]
            now["rgb"][cam, band] = [245, 221, 60]
            now["depth_valid"][cam, band, 0] = True
    lips = sensors.telemetry(now, initial)["live_table_band"]["two_lips"]
    assert lips["vertical_gap"] == 43
    assert lips["lower_T"][2] == 557 and lips["upper_T"][2] == 600
    now["depth_valid"][4] = False
    assert sensors.telemetry(now, initial)["live_table_band"]["two_lips"] is None


def test_wearer_signs_missing_live_overview_and_slot_deltas(monkeypatch):
    initial, now = frame(), frame()
    overview, targets = scene()
    for key in ("rgb", "depth", "depth_valid"):
        initial[key][0] = overview["overview_"+key]
    initial["base_pose_world"][:] = overview["base_pose_world"]
    origin = targets.mean(0)
    now["base_pose_world"][:, :3] = origin+[[.2, -.18, .03], [-.2, -.18, -.02]]
    reading = dict(center=origin+[-.25, -.12, .04], span=.09, gap=.02, tilted=.045,
                   angle=np.pi/4, support=.75)
    monkeypatch.setattr(sensors.guide, "slot", lambda *a, **kw: reading)
    result = sensors.telemetry(now, initial)
    wearer = result["wearer"]
    assert wearer["source"] == "reset"
    # W right is negative world X here. Both bases initially point along world X.
    np.testing.assert_allclose(np.abs(wearer["base_yaw_W_deg"]), [180, 180], atol=1)
    now["base_pose_world"][:, 3:] = [[.5, 0, 0, np.sqrt(.75)], [.5, 0, 0, -np.sqrt(.75)]]
    np.testing.assert_allclose(sensors.telemetry(now, initial)["wearer"]["base_yaw_W_deg"],
                               [-60, 60], atol=1)
    # The reset robot points along negative world Y, left is positive world X.
    np.testing.assert_allclose(wearer["midpoint_T"], 1000*np.array([-origin[1], origin[0], origin[2]]), atol=9)
    assert wearer["tips_right_left_W"][0][0] > 0 > wearer["tips_right_left_W"][1][0]
    assert wearer["jaw_R1_minus_R0_W"] == [400, 0, -50]
    assert wearer["min_tool_axis_or_camera_to_arm_axis"] > 0
    slot = wearer["yellow_slot"]
    assert slot["nearest_tip"] == "right" and slot["two_robot_fraction"] == .75
    assert slot["inclined_gap"] == 45 and slot["signed_gap_30deg"] == 20
    assert slot["depth_probe_clear"] is False
    for key in ("tip", "wrist"):
        delta = np.array(slot["center_W"])-wearer[key+"s_right_left_W"][0]
        np.testing.assert_allclose(delta, slot["center_minus_"+key+"_W"], atol=.11)
    assert wearer["wearer_facing_slot"] is None
    assert wearer["rim"] == {"windows": []}
    assert set(wearer["hand_surfaces"]) == {"right", "left"}
    assert wearer["hand_surfaces"]["right"]["center"] == dict(above=None, below=None, bridge=None)
    assert wearer["tip_sections"]["left"]["at_tip20"] is None
    assert json.loads(json.dumps(result, allow_nan=False)) == result
    assert "yellow_slot" not in sensors.telemetry(initial, initial)["wearer"]
