"""CPU-only launcher checks. No CLI calls, Docker or simulation."""

import json
import subprocess
from unittest.mock import Mock

import numpy as np
import pytest

from participant.score_first import trial63 as trial


def test_wrong_seed_or_prefix_rejected(tmp_path):
    prefix = tmp_path / "short.npy"
    np.save(prefix, np.zeros((155, 2, 9), np.float32))
    for seed in (18207, 26385, 80131):
        with pytest.raises(ValueError):
            trial.prefix_for(seed, prefix)


@pytest.fixture
def launch_case(monkeypatch, tmp_path):
    official = tmp_path / "cp3"
    (official / "participant").mkdir(parents=True)
    (official / "output").mkdir()
    probe = tmp_path / "probe"
    probe.mkdir()
    trial.write(probe / "probe.json", {})
    binary = tmp_path / "codex"
    binary.write_bytes(b"synthetic")
    monkeypatch.setitem(trial.astra63.CLI, trial.digest(binary), "test")
    monkeypatch.setattr(trial, "check_source", lambda root: None)
    monkeypatch.setattr(trial, "capture", lambda *args: "test-image")
    monkeypatch.setattr(trial.astra63, "verify_probe", Mock())
    prefix = tmp_path / "prefix.npy"
    np.save(prefix, np.zeros((155, 2, 9), np.float32))
    monkeypatch.setitem(trial.astra63.DEV_PREFIXES, 18207, trial.digest(prefix))
    starts = tmp_path / "starts.json"
    trial.write(starts, {"atlas_cp3_probes": [dict(task=3, seed=18207, cp3=trial.CP3,
                eligible_development_start=True, interval=[0, 155], prefix_sha256=trial.digest(prefix))]})
    monkeypatch.setattr(trial, "STARTS", starts)
    baseline = tmp_path / "baseline.json"
    trial.write(baseline, dict(
        image_id="test-image", instruction=trial.astra63.INSTRUCTION, prefix_sha256=trial.digest(prefix),
        examples_sha256=trial.digest(trial.EXAMPLES), runner_sha256=trial.digest(trial.PILOT / "eval_isaac.py"),
        start_gate_sha256={"probe_starts.py": trial.digest(trial.astra63.BASE / "probe_starts.py"),
                           "eval_visibility.py": trial.digest(trial.PILOT / "eval_visibility.py")},
        bundle_files={"policy.py": trial.digest(trial.astra63.BASE / "bridge_policy.py")}))
    monkeypatch.setattr(trial, "BASELINE", baseline)
    return official, 18207, probe, binary, prefix


def test_separate_development_lane_and_driver(launch_case):
    official, seed, probe, binary, prefix = launch_case
    path, launch = trial.stage(*launch_case)
    trial.astra63.verify_probe.assert_called_once_with(probe, trial.digest(binary))
    assert path.parent == official / "output/score-first-runs"
    assert not (official / "output/initial-runs").exists()
    assert trial.read(path / "launch.json") == launch
    assert (launch["model"], launch["stage"], launch["steps"], launch["seed"]) == ("astra63", 3, 1200, seed)
    assert launch["purpose"] == "evaluation" and launch["prefix_steps"] == 155
    assert launch["instruction"] == trial.astra63.INSTRUCTION
    assert launch["prefix_sha256"] == trial.digest(prefix)
    assert "--training-origin" not in launch["command"]
    entry = official / "participant" / launch["run"]
    assert trial.digest(entry / "prefix.npy") == trial.digest(prefix)
    assert trial.read(entry / "bundle/bridge.json") == {"mailbox": f"/output/score-first-runs/{path.name}/mailbox"}
    assert (path / "mailbox").stat().st_mode & 0o070 == 0o070


def test_probe_required_before_staging(launch_case):
    trial.astra63.verify_probe.side_effect = ValueError("Wrong probe")
    with pytest.raises(ValueError, match="Wrong probe"):
        trial.stage(*launch_case)
    assert not list((launch_case[0] / "output").iterdir())


def test_gate_checked_before_actor_starts(launch_case, tmp_path, monkeypatch):
    official, seed, probe, binary, prefix = launch_case
    path, launch = trial.stage(*launch_case)
    (path / "mailbox/0000.npz").touch()
    (path / "result").mkdir()
    gate = dict(stage=3, seed=seed, prefix_sha256=trial.digest(prefix), boundary=155,
                checked_before_first_policy_action=True, eligible=True)
    gate_file = path / "result/start-check.json"
    trial.write(gate_file, gate)
    trial.confirm_gate(path, launch)
    gate["boundary"] = 106
    gate_file.write_text(json.dumps(gate))
    sim = Mock()
    sim.poll.return_value = 1
    start = Mock(return_value=sim)
    monkeypatch.setattr(trial.subprocess, "Popen", start)
    with pytest.raises(ValueError, match="entry"):
        trial.simulate(official, path, launch, probe, binary, tmp_path / "private")
    assert start.call_count == 1  # Only the stub simulator.


def test_actor_timeout_still_removes_its_auth_copy(tmp_path):
    private = tmp_path / "private"
    auth = private / "actor/codex_home/auth.json"
    auth.parent.mkdir(parents=True)
    auth.write_text("{}")
    original = tmp_path / "auth.json"
    original.write_text("{}")
    actor = Mock()
    actor.poll.return_value = None
    actor.wait.side_effect = [subprocess.TimeoutExpired("actor", 105), -9]
    trial.stop_actor(actor, private)
    actor.terminate.assert_called_once()
    actor.kill.assert_called_once()
    assert not auth.exists() and original.is_file()


def test_passed_gate_uses_live_cli_and_readable_mailbox(launch_case, tmp_path, monkeypatch):
    official, seed, probe, binary, prefix = launch_case
    path, launch = trial.stage(*launch_case)
    (path / "mailbox/0000.npz").touch()
    (path / "result").mkdir()
    trial.write(path / "result/start-check.json", dict(
        stage=3, seed=seed, prefix_sha256=trial.digest(prefix), boundary=155,
        checked_before_first_policy_action=True, eligible=True))
    sim = Mock(returncode=0)
    sim.poll.return_value = 0
    actor = Mock()
    actor.wait.return_value = 0
    actor.poll.return_value = 0
    start = Mock(side_effect=[sim, actor])
    monkeypatch.setattr(trial.subprocess, "Popen", start)
    trial.simulate(official, path, launch, probe, binary, tmp_path / "private")
    live_call = start.call_args_list[1]
    assert "participant.score_first.astra63" in live_call.args[0]
    assert live_call.args[0][-2:] == ["--serve-after-probe", str(probe)]
    assert live_call.kwargs["umask"] == 0o027


def test_archived_runner_requires_exact_reviewed_successor(launch_case):
    baseline = trial.read(trial.BASELINE)
    baseline["runner_sha256"] = "2fbdb0114be4afd74ac67254e97da5fbc758af0642547a704cf64fe26c899a76"
    trial.BASELINE.write_text(json.dumps(baseline))
    _, launch = trial.stage(*launch_case)
    assert launch["runner_sha256"] == trial.digest(trial.PILOT / "eval_isaac.py")
    baseline["runner_sha256"] = "0" * 64
    trial.BASELINE.write_text(json.dumps(baseline))
    with pytest.raises(ValueError, match="Changed CP3 runner"):
        trial.stage(*launch_case)
