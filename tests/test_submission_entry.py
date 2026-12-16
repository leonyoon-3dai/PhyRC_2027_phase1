"""S01 integration checks on synthetic public observations, without cloth physics."""
from types import SimpleNamespace
from zipfile import ZipFile
import subprocess
import sys

import numpy as np
import pytest

from participant.score_first import measured_package, submission_package
from participant.score_first.entry_twin import TwinEntry
from participant.score_first.presentation_entry import PresentationPolicy
from participant.score_first.submission_entry import SubmissionPolicy
from participant.score_first.wrist_mlp import WristMLP
from test_measured_trial import model_input
from test_presentation_entry import bench


class Turn:
    label = "present_hem"
    remaining = 1
    flip = True

    def __call__(self, obs, tick, jaws):
        return np.ones((2, 9), np.float32)


def setup(agent, reverse=False):
    b = bench(reverse)
    agent.turn = Turn()
    agent.turn.front = b.entry.front
    agent.limbs = b.entry.limbs
    agent.approach.hands = agent.limbs[:, 0]
    agent.support = b.support
    b.obs["fingertip_origin_distance"] = np.full((2, 1), .06)

    def step(obs, jaws, support):
        obs["simulation_time_s"] = support.step / 20
        result = agent._turn_or_enter(obs)
        b.entry.phase = agent.entry.phase if agent.entry else agent.turn.label
        b.action = result
        return result

    b.entry = SimpleNamespace(step=step)
    return b


@pytest.mark.parametrize("reverse", [False, True])
def test_same_r12_commands_then_fresh_r70_from_actual_jaws(tmp_path, reverse):
    p = SubmissionPolicy(model=WristMLP.load(model_input(tmp_path, "mlp")))
    b, ref = setup(p, reverse), setup(PresentationPolicy(), reverse)
    sweep = None
    for k in range(140):
        phase = b.step()
        assert phase == ref.step()
        np.testing.assert_array_equal(b.action, ref.action)
        if phase == "presentation":
            sweep = p.entry
        else:
            break
    assert phase == "trajectory_present" and 55 < k < 105
    assert sweep is not None and p.entry is not sweep
    assert type(p.entry) is TwinEntry and p.entry.bridge_variant == "bridge-twin1"
    assert len(p.entry.history.frames) == 1 and not p.entry.features[-1]
    assert p.entry.tick == k == p.support.step and p.entry.history.clock == k / 20
    assert p.entry.evidence is p.evidence and not p.entry.stages.wrists
    assert p.entry.model is p.model and not any(p.entry.tested) and not p.support.tests
    assert p.support.started is None
    previous = p.entry
    b.step()
    assert p.entry is previous
    p.reset()
    assert p.entry is p.turn is None and not p.support.tests and p.support.step == -1


def test_roll_deferred_only_for_end_swap_and_unneeded_sweep_skipped(tmp_path):
    p = SubmissionPolicy(model=WristMLP.load(model_input(tmp_path, "mlp")))
    b = setup(p)
    p.turn.label = "turn_roll"
    b.step()
    assert not b.action[:, 7].any() and b.action[:, :7].all() and p.entry is None
    p.turn.flip = False
    b.step()
    assert b.action.all() and p.entry is None
    p.turn.label = "present_hem"
    p.turn.remaining = 0
    b.step()
    assert type(p.entry) is TwinEntry and not p.entry.preparing
    assert not p.support.tests and not p.entry.upper


def test_stalled_presentation_rechecks_without_claiming_arrival(tmp_path):
    p = SubmissionPolicy(model=WristMLP.load(model_input(tmp_path, "mlp")))
    b = setup(p)
    for _ in range(100):
        if b.step(move=False) != "presentation":
            break
    assert p.entry.phase == "recheck" and not p.entry.attempted
    assert p.entry.bridge_variant == "bridge-twin1" and not p.entry.checkpoints
    assert not p.support.tests and p.support.started is None


def test_reproducible_isolated_submission(tmp_path):
    weights = model_input(tmp_path, "mlp")
    archive, baseline = tmp_path / "s01.zip", tmp_path / "base.zip"
    digest = submission_package.build(archive, weights)
    assert digest == submission_package.build(tmp_path / "other.zip", weights)
    with pytest.raises(FileExistsError):
        submission_package.build(archive, weights)
    sources = submission_package.sources()
    assert {item.name for item in sources} >= {
        "submission_package.py", "submission_entry.py", "entry_twin.py", "presentation_entry.py"}
    assert all(path.is_file() for path in sources)
    measured_package.build(baseline, "mlp", weights, "bridge-twin1")
    with ZipFile(archive) as z, ZipFile(baseline) as twin:
        assert set(z.namelist()) == {*twin.namelist(), "wrist_control/submission_entry.py"}
        assert all(z.read(key) == twin.read(key) for key in twin.namelist() if key != "policy.py")
        assert all(key.endswith(".py") for key in z.namelist())
        z.extractall(tmp_path / "candidate")
    subprocess.run([sys.executable, "-I", "-B", "-c", """
import importlib.util
s = importlib.util.spec_from_file_location("phyrc_candidate", "policy.py")
m = importlib.util.module_from_spec(s)
s.loader.exec_module(m)
agent = m.load_policy(None, None, None)
agent.reset()
assert agent.tick == 0 and agent.variant == "bridge-twin1" and agent.model is not None
assert agent.support.step == -1 and agent.entry is agent.turn is None
"""], cwd=tmp_path / "candidate", check=True)
