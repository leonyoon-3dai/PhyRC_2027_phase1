"""Development-only public camera request for an isolated gripper decision."""
import json
from pathlib import Path
import re
import time

import numpy as np

PUBLIC = ("base_pose_world", "base_twist_world", "joint_position", "joint_velocity",
          "grasp_pose_base", "fingertip_position_base", "fingertip_origin_distance",
          "controller_target", "gripper_close_command", "simulation_time_s",
          "rgb", "depth", "depth_valid", "previous_action")


def directory():
    token = Path(__file__).resolve().parents[1].joinpath("port.txt").read_text().strip()
    if not re.fullmatch("[0-9a-f]{32}", token):
        raise ValueError("Unexpected public observation port")
    return Path("/output") / ("v9port-" + token)


def reference(obs):
    # Cache the initial public view before the raised arms are occluded.
    store(directory()/"initial.npz", obs)


def sample(obs, step):
    """One public observation inside a model-selected command, no new action."""
    store(directory()/f"sample-{step:04d}.npz", obs)


def request(obs, step):
    return exchange(directory(), obs, step)


def store(frame, obs):
    tmp = frame.with_suffix(".part")
    with tmp.open("xb") as f:
        np.savez(f, **{key: obs[key] for key in PUBLIC})
    tmp.chmod(0o640)
    tmp.replace(frame)


def exchange(port, obs, step):
    frame = port/f"{step:04d}.npz"
    answer = frame.with_suffix(".json")
    if frame.exists() or answer.exists():
        raise FileExistsError("Duplicate decision boundary")
    store(frame, obs)
    deadline = time.monotonic()+475
    while not answer.is_file():
        if (port/"failed").exists() or time.monotonic() >= deadline:
            raise RuntimeError("No validated GPT gripper command")
        time.sleep(.1)
    msg = json.loads(answer.read_bytes())
    if set(msg) != {"step", "decision"} or msg["step"] != step:
        raise ValueError("Mismatched command")
    return msg["decision"]


def reshape(choice, hands, front):
    """Decode an absolute posture. Only valid when R1 holds the wearer's right side."""
    up = np.array([0., 0., 1.])
    across = np.cross(front, up)
    center = hands.mean(0) + .001*(choice["stand_off_mm"]*front
                                  + choice["mid_height_mm"]*up
                                  + choice["right_bias_mm"]*across)
    line = (choice["width_mm"]*across - choice["right_lead_mm"]*front
            + choice["right_high_mm"]*up)*.001
    goal = center + np.outer([-.5, .5], line)
    a, b = np.deg2rad([choice["r0_roll_deg"], choice["r1_roll_deg"]])
    return goal, (a-b)/2, (a+b)/2, choice["duration_ticks"]
