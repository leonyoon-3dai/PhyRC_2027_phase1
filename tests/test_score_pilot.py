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


@pytest.mark.parametrize("n", [8, 3000])
def test_non_scoring_pilot_and_frame_gap(tmp_path, n):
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


@pytest.mark.parametrize("steps", [1800, 2400])
def test_extended_pilot_still_checks_duplicate_bundles(tmp_path, monkeypatch, steps):
    from participant.score_first import package, publish
    from zipfile import ZipFile

    candidate = tmp_path / 'direct-v9-17'
    archive = candidate.with_suffix('.zip')
    package.package(archive, entry='v9-hem')
    with ZipFile(archive) as bundle:
        bundle.extractall(candidate)
    for directory in ('output', 'participant'):
        (tmp_path/directory).mkdir()
    monkeypatch.setattr(sys, 'argv', ['pilot', '--candidate', str(candidate),
                                     '--official', str(tmp_path), '--steps', str(steps), '--seed', '18207'])
    monkeypatch.setattr(pilot, 'check_source', lambda root: None)
    monkeypatch.setattr(pilot, 'capture', lambda *args: 'test')
    monkeypatch.setattr(pilot, 'simulate', Mock())
    monkeypatch.setattr(publish, 'publish', Mock(side_effect=AssertionError('No real publication')))
    monkeypatch.setattr(publish, 'ROOT', tmp_path)
    gallery = tmp_path / publish.GALLERY
    gallery.mkdir(parents=True)
    (gallery / 'latest.json').write_text('{"runs":[]}')
    pilot.main()
    run, = (tmp_path / 'output/score-first').iterdir()
    launch = json.loads((run / 'launch.json').read_text())
    assert launch['steps'] == steps and launch['command'][-3:] == ['--steps', str(steps), '--record-rgbd']
    with pytest.raises(FileExistsError, match='Already launched'):
        pilot.v9_launch(candidate, run.parent, 18207, 1200, '밑단 개방')
    with pytest.raises(ValueError, match='require a V9'):
        pilot.v9_launch(tmp_path / 'direct-v8', run.parent, 18207, steps, '밑단 개방')
    with pytest.raises(ValueError, match='require v9-operator'):
        pilot.v9_launch(candidate, run.parent, 18207, 3000, '밑단 개방')
    with pytest.raises(ValueError, match='steps'):
        pilot.v9_launch(candidate, run.parent, 18207, 600, '밑단 개방')
