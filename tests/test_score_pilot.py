import json
import sys
from unittest.mock import Mock

import numpy as np
import pytest

from participant.score_first import pilot
from participant.score_first.pilot import analyze, CP3


@pytest.mark.parametrize('seed', [42, 18207, 26385])
def test_development_reset_and_launch(tmp_path, monkeypatch, seed):
    candidate = tmp_path / 'candidate'
    candidate.mkdir()
    (candidate / 'policy.py').write_text('pass')
    for directory in ('output', 'participant'):
        (tmp_path / directory).mkdir()
    argv = ['pilot', '--official', str(tmp_path), '--candidate', str(candidate)]
    if seed != 42:
        argv.extend(['--seed', str(seed)])
    monkeypatch.setattr(sys, 'argv', argv)
    monkeypatch.setattr(pilot, 'check_source', lambda root: None)
    monkeypatch.setattr(pilot, 'capture', lambda *args: 'test')
    monkeypatch.setattr(pilot, 'analyze', lambda run: {})
    monkeypatch.setattr(pilot, 'subprocess', Mock())
    pilot.main()
    run, = (tmp_path / 'output/score-first').iterdir()
    launch = json.loads((run / 'launch.json').read_text())
    assert launch['seed'] == seed and launch['run'] == run.name
    assert run.name.startswith(f'dev{seed}_')
    assert launch['command'] == pilot.subprocess.run.call_args.args[0] == [
        './run.sh', 'python', f'/project/participant/{run.name}/pilot.py',
        '--bundle', f'/project/participant/{run.name}/bundle',
        '--output', f'/output/score-first/{run.name}/result', '--seed', str(seed), '--steps', '600']
    assert set(launch['files']) == {'policy.py'}


@pytest.mark.parametrize('seed', [80131, 92821, 61001])
def test_non_development_seeds_are_rejected(seed, monkeypatch):
    with pytest.raises(ValueError):
        pilot.runner_args(seed, 1200)
    monkeypatch.setattr(sys, 'argv', ['pilot', '--candidate', '.', '--seed', str(seed)])
    with pytest.raises(SystemExit) as error:
        pilot.main()
    assert error.value.code == 2


def test_non_scoring_pilot_and_frame_gap(tmp_path):
    n = 8
    launch = dict(steps=n, seed=42, files={"policy.py": "demo"})
    (tmp_path/"launch.json").write_text(json.dumps(launch))
    folder = tmp_path/"result"
    episode = folder/"episodes"/"sample"
    episode.mkdir(parents=True)
    meta = dict(source_commit=CP3, seed=42, prefix_steps=0, stage_instruction=None, policy_sha256="demo")
    record = dict(valid=True, metadata=meta, result=dict(success=False, raw_points=0.))
    (episode/"result.json").write_text(json.dumps(record))
    (episode/"samples.jsonl").write_text("\n".join(
        json.dumps(dict(time_s=i/20, gripper_holding=[False]*2, gripper_lifted=[False]*2,
                        pickup_diagnostics=[dict(attached=False)]*2)) for i in range(n+1)))
    np.savez(folder/"actions.npz", actions=np.zeros((n, 2, 9), np.float32), inference_s=np.zeros(n))
    (folder/"frames").mkdir()
    for i in range(0, n+1, 4):
        (folder/f"frames/{i:04d}.jpg").touch()
    result = analyze(tmp_path)
    assert result["valid"] and result["raw_points"] == 0
    assert result["simultaneous_lift"]["longest_s"] == 0
    (folder/"frames/0004.jpg").unlink()
    with pytest.raises(ValueError):
        analyze(tmp_path)
