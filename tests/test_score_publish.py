import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock
from zipfile import ZipFile

from PIL import Image, ImageFont
import pytest

from participant.score_first import pilot, publish
from participant.score_first.check_zip import read


def git(root, *args):
    return subprocess.check_output(['git', '-C', root, *args], text=True).strip()


@pytest.fixture
def gallery(tmp_path, monkeypatch):
    root = tmp_path/'repo'
    dest = root/publish.GALLERY
    dest.mkdir(parents=True)
    for name in ('latest', 'records'):
        (dest/f'{name}.json').write_text('{"runs":[]}')
    git(root, 'init', '-b', 'main')
    git(root, 'config', 'user.email', 'test@example.com')
    git(root, 'config', 'user.name', 'Test')
    git(root, 'add', '.')
    git(root, 'commit', '-m', 'Empty gallery')
    server = tmp_path/'remote.git'
    git(root, 'clone', '--bare', str(root), str(server))
    git(root, 'remote', 'add', 'origin', str(server))
    monkeypatch.setattr(publish, 'ORIGIN', str(server))
    monkeypatch.setattr(publish, 'ROOT', root)
    monkeypatch.setattr(publish, 'FONT', Path(ImageFont.truetype('DejaVuSans.ttf', 16).path))
    return root, server


def partial_run(tmp_path):
    run = tmp_path/'dev18207_111111111111'
    frames = run/'result/frames'
    frames.mkdir(parents=True)
    launch = dict(run=run.name, seed=18207, purpose='development', steps=1200, version='v9-01',
                  zip_sha256='a'*64, code='b'*40, stage_title='밑단 개방', cp3=pilot.CP3,
                  command=['--record-rgbd'])
    (run/'launch.json').write_text(json.dumps(launch))
    (run/'resources.json').write_text('{"finished_kst":"2026-12-14T10:16:18+09:00"}')
    strip = Image.new('RGB', (1280, 256))
    for view in range(5):
        strip.paste((view*55, 0, 0), (256*view, 0, 256*(view+1), 256))
    for step in [0, 4, 8]:
        strip.save(frames/f'{step:04d}.jpg')
    return run


def test_failed_pilot_network_retry_is_atomic_and_idempotent(tmp_path, gallery):
    root, server = gallery
    run = partial_run(tmp_path)
    old = git(root, 'rev-parse', 'HEAD')
    hook = server/'hooks/pre-receive'
    hook.write_text('#!/bin/sh\nexit 1\n')
    hook.chmod(0o755)
    with pytest.raises(subprocess.CalledProcessError):
        publish.publish(run, root=root)
    assert git(root, 'rev-parse', 'HEAD') == git(server, 'rev-parse', 'main') == old
    assert git(root, 'status', '--porcelain') == ''
    assert read(root/publish.GALLERY/'latest.json')['runs'] == []
    hook.unlink()
    row = publish.publish(run, root=root)
    assert row['sim_s'] == .4 and row['raw_points'] is None and not row['valid']
    assert row['title'].startswith('V9.01') and row['id'] == 'v9-01-18207'
    with Image.open(root/publish.GALLERY/'media/v9-01-18207-poster.jpg') as img:
        for i, x, y, _ in publish.VIEWS:
            assert img.getpixel((x+80, y+80))[0] == pytest.approx(i*55, abs=5)
    assert publish.publish(run, root=root) == row
    assert git(root, 'rev-parse', 'HEAD') == git(server, 'rev-parse', 'main')
    assert git(server, 'rev-list', '--count', 'main') == '2'
    assert len(git(server, 'diff', '--name-only', old, 'main').splitlines()) == 3
    assert read(root/publish.GALLERY/'latest.json')['runs'] == [row]
    (run/'publication'/row['video']).write_bytes(b'corrupt')
    with pytest.raises(subprocess.CalledProcessError):
        publish.publish(run, root=root)


def test_local_fallback_and_conflicts(tmp_path, gallery):
    root, server = gallery
    run = partial_run(tmp_path)
    (run/'quantitative.json').write_text('{"valid":true,"success":false,"raw_points":0}')
    with pytest.raises(ValueError, match='incomplete'):
        publish.publish(run, local=True, root=root)
    (run/'quantitative.json').unlink()
    launched = read(run/'launch.json')
    (root/'pending').touch()
    with pytest.raises(RuntimeError, match='worktree'):
        publish.publish(run, local=True, root=root)
    (root/'pending').unlink()
    assert publish.publish(run, local=True, root=root)['run'] == run.name
    assert git(server, 'rev-list', '--count', 'main') == '1'
    other = run.rename(tmp_path/'dev18207_999999999999')
    (other/'publication/row.json').unlink()
    (other/'launch.json').write_text(json.dumps(dict(launched, run=other.name)))
    with pytest.raises(ValueError, match='Conflicting'):
        publish.publish(other, local=True, root=root)


def test_v9_launch_publishes_once_even_on_error(tmp_path, gallery, monkeypatch):
    candidate = tmp_path/'direct-v9-01'
    with ZipFile(candidate.with_suffix('.zip'), 'w') as z:
        z.writestr('entry.txt', 'v9-hem')
        z.writestr('policy.py', 'pass')
        z.extractall(candidate)
    for directory in ('output', 'participant'):
        (tmp_path/directory).mkdir()
    monkeypatch.setattr(sys, 'argv', ['pilot', '--candidate', str(candidate),
                                     '--official', str(tmp_path), '--steps', '1200', '--seed', '18207'])
    monkeypatch.setattr(pilot, 'check_source', lambda root: None)
    monkeypatch.setattr(pilot, 'capture', lambda *args: 'test')
    def fail(root, run, cmd, image):
        assert '--record-rgbd' in cmd
        (run/'resources.json').write_text('{}')
        raise RuntimeError('simulator interrupted')
    monkeypatch.setattr(pilot, 'simulate', fail)
    sent = Mock(return_value={})
    monkeypatch.setattr(publish, 'publish', sent)
    with pytest.raises(RuntimeError, match='interrupted'):
        pilot.main()
    run, = (tmp_path/'output/score-first').iterdir()
    sent.assert_called_once_with(run)
    assert read(run/'launch.json')['version'] == 'v9-01'
    with pytest.raises(FileExistsError, match='Already launched'):
        pilot.main()


def test_complete_zero_point_run_has_measured_score_and_terminal_frame(tmp_path, gallery):
    root, _ = gallery
    run = partial_run(tmp_path)
    frames = run/'result/frames'
    for i in range(12, 1201, 4):
        (frames/f'{i:04d}.jpg').hardlink_to(frames/'0000.jpg')
    report = dict(valid=True, success=False, raw_points=0.0, result_sha256='c'*64,
                  score_items=dict(first_sleeve=dict(points=0.0)), private='excluded')
    (run/'quantitative.json').write_text(json.dumps(report))
    row = publish.publish(run, local=True, root=root)
    assert row['valid'] and row['success'] is False
    assert row['raw_points'] == row['first_sleeve_points'] == 0.
    assert row['sim_s'] == 60. and 'private' not in row
    assert read(root/publish.GALLERY/'latest.json')['runs'] == [row]
