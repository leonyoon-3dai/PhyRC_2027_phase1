"""CPU-only 90/150 s runner checks, including the terminal public observation."""
import json
import sys
from types import SimpleNamespace

import h5py
import numpy as np
from PIL import Image
import pytest

from participant.table_pickup_pilot import eval_isaac as pilot


def window():
    return [[True, False, False, "unknown", "unknown", "none", "none"] for _ in range(100)]


def test_recent_strict_support_requires_ten_intervals_with_closed_grips():
    rows = window()
    for row in rows[70:81]:
        row[2], row[4] = True, "wrist"
    decision = pilot.wrist_review(rows, True)
    assert decision["step"] == 1800 and decision["extend"] is True
    assert decision["rule"] == "strict_wrist" and decision["sides"] == ["right"]
    assert decision["diagnostics"]["evidence"]["right"]["strict_last"] == 1780
    assert not pilot.wrist_review(rows, False)["extend"]
    rows[-1][0] = False
    assert not pilot.wrist_review(rows, True)["extend"]
    rows[-1][0] = True
    rows[75][0] = False
    assert not pilot.wrist_review(rows, True)["extend"]
    rows[75][0] = True
    rows[80][2] = False
    assert not pilot.wrist_review(rows, True)["extend"]  # Ten frames.
    rows[69][2] = True
    assert not pilot.wrist_review(rows, True)["extend"]  # Eleven, but too old.
    rows[80][2] = True
    for row in rows[-3:]:
        row[4] = "outside"
    assert not pilot.wrist_review(rows, True)["extend"]


def test_progress_requires_a_same_side_transition_and_disallows_flicker():
    rows = window()
    for i, row in enumerate(rows[-11:]):
        row[3] = ("rising", "tip", "wrist")[i % 3]
    assert not pilot.wrist_review(rows, True)["extend"]
    for row in rows[:3]:
        row[4] = "outside"
    assert not pilot.wrist_review(rows, True)["extend"]  # Other hand.
    for row in rows[:2]:
        row[3] = "outside"
    assert not pilot.wrist_review(rows, True)["extend"]
    rows[2][3] = "outside"
    review = pilot.wrist_review(rows, True)
    assert review["rule"] == "entry_progress" and review["sides"] == ["left"]
    assert review["diagnostics"]["evidence"]["left"]["progress_last"] == 1799
    rows[50][0] = False
    assert not pilot.wrist_review(rows, True)["extend"]
    rows[50][0] = True
    rows[-5][3] = "unknown"
    assert not pilot.wrist_review(rows, True)["extend"]
    for i, row in enumerate(rows):
        row[3], row[1] = ("tip" if i % 2 else "outside"), bool(i % 2)
    assert not pilot.wrist_review(rows, True)["extend"]


def test_upper_requires_bilateral_authorization_and_fresh_two_view_coverage():
    support = SimpleNamespace(started=1650, tests={"left": {}, "right": {}},
                              current={"left": False, "right": False})
    arm = dict(grip=True, band=True, rim=.15, blue=.18)
    entry = SimpleNamespace(upper=True, tested=[True, True], arm=[arm, dict(arm, band=False)],
                            since_view=0, state=["unknown", "unknown"], wrist=[.09, .10],
                            exit_frames=[0, 0], advanced=[0, 0])
    policy = SimpleNamespace(entry=entry, support=support)
    rows = window()
    for i in range(85, 100):
        entry.since_view = (i-85) % 3
        rows[i] = pilot._wrist_sample(policy, True)
    decision = pilot.wrist_review(rows, True)
    assert decision["rule"] == "upper_support" and decision["sides"] == ["left"]
    assert decision["diagnostics"]["evidence"]["left"]["upper_fresh"] == [1785, 1788, 1791, 1794, 1797]
    for bad in ("none", "cache"):
        rows[91][5] = bad
        assert not pilot.wrist_review(rows, True)["extend"]
    entry.since_view = 0
    for field, value in (("band", False), ("grip", False), ("blue", None), ("rim", .08)):
        entry.arm[0] = dict(arm, **{field: value})
        assert pilot._wrist_sample(policy, True)[5] == "none"
    entry.arm[0] = arm
    entry.state[0] = "outside"
    assert pilot._wrist_sample(policy, True)[5] == "none"
    entry.state[0] = "unknown"
    del support.tests["right"]
    assert pilot._wrist_sample(policy, True)[5] == "none"
    policy.entry = None
    assert pilot._wrist_sample(policy, True) == window()[0]


def test_bad_review_data_is_rejected():
    rows = window()
    for samples, closed in ((rows[:-1], True), (rows, 1), (rows+[rows[0]], True)):
        with pytest.raises(ValueError):
            pilot.wrist_review(samples, closed)
    for column, value in enumerate((1, 0, None, "mixed", 0, True, "old")):
        bad = window()
        bad[0][column] = value
        with pytest.raises(ValueError):
            pilot.wrist_review(bad, True)
    rows[0].pop()
    with pytest.raises(ValueError):
        pilot.wrist_review(rows, True)


@pytest.mark.parametrize("options", [
    ["--steps", "1800", "--record-rgbd"], ["--steps", "3000"],
    *[["--steps", "3000", "--record-rgbd", flag, value] for flag, value in (
        ("--training-origin", "no.json"), ("--prefix", "held.npy"),
        ("--instruction", ""), ("--stage", "5"), ("--checkpoint", "other"))],
])
def test_adaptive_cli_requires_unconditioned_development(monkeypatch, options):
    monkeypatch.setattr(sys, "argv", ["pilot", "--bundle", "b", "--output", "out", "--review-wrists", *options])
    with pytest.raises(SystemExit) as exc:
        pilot.main()
    assert exc.value.code == 2


def test_short_trace_keeps_real_camera_chunks_and_rejects_incomplete_clock(tmp_path):
    with pilot.rgbd_file(tmp_path/"short.hdf5", 3000) as trace:
        with pytest.raises(ValueError):
            pilot._finish_short_trace(trace)
        trace.attrs.update(n_obs=1801, n_actions=1800)
        trace["rgb"][1800, 0, 2, 3, 0] = 67
        trace["depth"][1800, 4, 1, 5, 0] = .75
        trace["actions"][1799, 0, 1] = -.125
        pilot._finish_short_trace(trace)
        assert trace.attrs["complete"] and trace["actions"].shape == (1800, 2, 9)
        assert all(len(trace[key]) == 1801 for key in pilot.RGBD_FIELDS)
        assert trace["rgb"][1800, 0, 2, 3, 0] == 67 and trace["rgb"].compression == "lzf"
        assert trace["depth"][1800, 4, 1, 5, 0] == .75 and trace["actions"][1799, 0, 1] == -.125


@pytest.mark.parametrize("case,limit,n", [("short", 3000, 1800), ("extend", 3000, 3000), ("fixed", 8, 8)])
def test_standalone_runner_closes_once_at_actual_horizon(tmp_path, monkeypatch, capsys, case, limit, n):
    """Exercise the real CLI, HDF5, JPEG and NPZ writers with a CPU stand-in."""
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.delitem(sys.modules, "jax", raising=False)
    for name, value in dict(PHYRC_SOURCE_DIRTY="0", PHYRC_SOURCE_COMMIT="2d949c3addc9c224342bf4b9cafbf164d4dcc4cb",
                            HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", XLA_PYTHON_CLIENT_PREALLOCATE="false").items():
        monkeypatch.setenv(name, value)

    # Reduce only the test trace's camera arrays. The real JPEG path receives
    # all 5 x 256 x 256 views. Full-resolution HDF5 trimming is checked above.
    for key, channels in (("rgb", 3), ("depth", 1), ("depth_valid", 1)):
        monkeypatch.setitem(pilot.RGBD_FIELDS, key, (pilot.RGBD_FIELDS[key][0], (5, 2, 2, channels)))
    record = pilot.record_boundary

    def small(trace, step, obs, previous):
        record(trace, step, dict(obs, rgb=obs["rgb"][:, :2, :2]), previous)

    monkeypatch.setattr(pilot, "record_boundary", small)
    obs = {k: np.zeros(shape, dtype) for k, (dtype, shape) in pilot.RGBD_FIELDS.items()}
    obs["rgb"] = np.zeros((5, 256, 256, 3), np.uint8)
    events = []

    class Env:
        observation_space = action_space = None

        def __init__(self, *, profile, max_episode_steps):
            assert profile == "actor_rgbd" and max_episode_steps == limit
            events.append("init")

        def reset(self, seed):
            self.step_number = 0
            events.append("reset")
            return obs, dict(source_commit="public", source_sha256={}, human_spawn={}, garment_spawn={})

        def step(self, action):
            self.step_number += 1
            k = self.step_number
            obs["simulation_time_s"][...] = k/20
            obs["previous_action"][:] = action
            obs["gripper_close_command"][:] = True
            if case == "short" and k == 1800:
                obs["gripper_close_command"][0] = False
            if k % 4 == 0:
                obs["rgb"].fill(k % 241)
            return obs, None, False, k == limit, None

        def close(self):
            events.append("closed")

    class Session:
        @classmethod
        def for_policy(cls, env, folder):
            session = cls()
            session.env = env
            return session

        def start(self, metadata):
            self.active = True
            events.append("start")

        def finish(self, reason):
            assert self.active and self.env.step_number == n
            self.active = False
            events.append(reason)
            return {"valid": True}

    class Policy:
        def reset(self):
            self.calls = 0
            events.append("agent reset")

        def __call__(self, sensor):
            assert self.calls < n and float(sensor["simulation_time_s"]) == self.calls/20
            if case != "fixed":
                self.entry = SimpleNamespace(state=["unknown", "wrist"])
                self.support = SimpleNamespace(current={"right": True, "left": False})
            self.calls += 1
            return np.full((2, 9), self.calls % 8 / 8, np.float32)

    agent = Policy()
    for name, target in {
        "policy_cli": SimpleNamespace(install_failure_handler=lambda: None),
        "Policy.environment": SimpleNamespace(DressingEnv=Env),
        "Policy.evaluation_live": SimpleNamespace(EvaluationSession=Session),
        "Env_Config.Randomization": SimpleNamespace(spawn_randomization_enabled=lambda: True),
        "adaptive_test": SimpleNamespace(agent=agent),
    }.items():
        monkeypatch.setitem(sys.modules, name, target)
    bundle, result = tmp_path/"bundle", tmp_path/"result"
    bundle.mkdir()
    (bundle/"policy.py").write_text("from adaptive_test import agent\ndef load_policy(**kwargs): return agent\n")
    command = ["pilot", "--steps", str(limit), "--record-rgbd", "--bundle", str(bundle), "--output", str(result)]
    if case != "fixed":
        command.append("--review-wrists")
    monkeypatch.setattr(sys, "argv", command)
    pilot.main()
    assert agent.calls == n
    assert events == ["init", "reset", "agent reset", "start", f"fixed_{n}_action_horizon", "closed"]
    timing = json.loads((result/"timing.json").read_bytes())
    assert timing["actions"] == n
    if case == "fixed":
        assert "wrist_review" not in timing
    else:
        decision = timing["wrist_review"]
        assert decision["extend"] is (case == "extend") and decision["step"] == 1800
        diag = decision["diagnostics"]
        assert diag["boundary_closed"] is (case == "extend")
        assert decision == pilot.wrist_review(diag["samples"], diag["boundary_closed"])
    with np.load(result/"actions.npz", allow_pickle=False) as data:
        assert data["actions"].shape == (n, 2, 9) and data["inference_s"].shape == (n,)
        assert data["gripper_close_command"].shape == (n+1, 2, 1)
        pilot.verify_rgbd(result/"rgbd.hdf5", data["actions"])
    assert sorted(int(p.stem) for p in (result/"frames").iterdir()) == list(range(0, n+1, 4))
    with Image.open(result/"frames"/f"{n:04d}.jpg") as last:
        assert last.size == (1280, 256) and last.getpixel((0, 0))[0] == n % 241
    lines = capsys.readouterr().out.splitlines()
    assert [s for s in lines if s.startswith("Completed")] == [
        f"Completed {k}/{limit} actions" for k in range(200, n+1, 200)]
