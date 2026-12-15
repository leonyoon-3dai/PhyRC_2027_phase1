import subprocess
import sys
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import hands, policy, offline_policy, offline_package
from test_offline_pickup import table


def test_isolated_package(tmp_path):
    path = tmp_path/"test.zip"
    assert offline_package.build(path) == offline_package.build(tmp_path/"other.zip")
    with ZipFile(path) as z:
        assert all(n.endswith(".py") for n in z.namelist())
        assert b'h5py' not in z.read("wrist_control/forearm_review.py")
        assert b'def _read(' not in z.read("wrist_control/forearm_review.py")
        z.extractall(tmp_path/"independent")
    subprocess.run([sys.executable, "-I", "-c", """
import importlib.util
s=importlib.util.spec_from_file_location('test_policy', 'policy.py')
m=importlib.util.module_from_spec(s)
s.loader.exec_module(m)
p=m.load_policy(None, None, None)
assert p.tick == 0
p.reset()
"""], cwd=tmp_path/"independent", check=True)


@pytest.mark.parametrize("flip", [True, False])
def test_fresh_through_presentation(monkeypatch, flip):
    obs = table(flip)
    centers = np.array([[-.07,-.32,1.13],[.06,.05,1.14]])
    limbs = centers[:,None] + np.array([[0.,0.,0.],[-.065,0.,-.03],[-.18,0.,-.1]])
    monkeypatch.setattr(hands, "estimate_hands", lambda o: centers)
    monkeypatch.setattr(hands, "estimate_limbs", lambda o: limbs)
    monkeypatch.setattr(policy, "wrist_corner", lambda obs, i, axes, goal: goal[:2].copy())
    monkeypatch.setattr(policy, "follows", lambda obs, i: True)
    obs["gripper_close_command"] = np.zeros((2,1),bool)
    p = offline_policy.WristPolicy()
    headings = np.zeros(2)
    visited = set()
    for k in range(1250):
        target = obs["controller_target"]
        lift, arm, _, pitch, roll = target[:,:5].T
        pose = obs["grasp_pose_base"]
        pose[:,0] = .1709+arm+.295358*np.cos(pitch)
        pose[:,1] = -.08742
        pose[:,2] = .1782205+lift-.295358*np.sin(pitch)
        obs["joint_position"][:,9] = pitch
        obs["simulation_time_s"] = k/20
        action = p(obs)
        assert np.isfinite(action).all() and action.dtype == np.float32
        assert action.shape == (2,9) and abs(action).max() <= 1
        visited.add(p.previous)
        if p.entry:
            break
        obs["gripper_close_command"][:,0] |= action[:,8] > 0
        target[:,:5] += action[:,3:8]*[.077, .0605, .275, .275, .275]
        for i,b in enumerate(obs["base_pose_world"]):
            b[:2] += policy.rot(b)[:2,:2] @ action[i,:2]*.0308
            headings[i] += action[i,2]*.143
            b[3], b[6] = np.cos(headings[i]/2), np.sin(headings[i]/2)
    assert p.entry is not None
    assert {"transport", "face_in", "present_hem", "open"} <= visited
    assert ("turn_roll" in visited) == flip
    assert p.support.depth.cameras == (((2,4),(1,3)) if flip else ((1,3),(2,4)))
    assert p.support.step == k
    p.reset()
    assert p.turn is p.entry is None and p.tick == 0
    assert p.support.step == -1 and not p.support.tests
