"""Concurrent CPU-only pilot checks on two synthetic CP3 trees."""
from concurrent.futures import ThreadPoolExecutor
import fcntl
import json
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock
from zipfile import ZipFile

from PIL import Image, ImageFont
import pytest

from participant.score_first import pilot, publish, series
from participant.score_first.check_zip import read


def candidate(root, version, policy):
    folder = root/f'direct-v9-{version}'
    folder.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(folder.with_suffix('.zip'), 'w') as archive:
        archive.writestr('entry.txt', 'v9-hem')
        archive.writestr('policy.py', policy)
        archive.extractall(folder)
    return folder


@pytest.fixture
def lanes(tmp_path, monkeypatch):
    roots = [tmp_path/'a', tmp_path/'b']
    for root in roots:
        (root/'participant').mkdir(parents=True)
        (root/'output').mkdir()
    monkeypatch.setattr(publish, 'ROOT', tmp_path)
    gallery = tmp_path/publish.GALLERY
    gallery.mkdir(parents=True)
    for name in ('latest', 'records'):
        (gallery/f'{name}.json').write_text('{"runs":[]}')
    monkeypatch.setattr(pilot, 'check_source', lambda root: None)
    monkeypatch.setattr(pilot, 'capture', lambda *args: 'test')
    monkeypatch.setattr(pilot, 'simulate', Mock())
    return roots


def command(roots, bundle, seed=18207):
    return ['--official', str(roots[0]), '--peer-official', str(roots[1]),
            '--candidate', str(bundle), '--steps', '1200', '--seed', str(seed), '--prepare-only']


@pytest.mark.parametrize('version,policy', [('22', 'different'), ('23', 'same')])
def test_simultaneous_duplicate_reserves_exactly_one_run(lanes, tmp_path, version, policy):
    first = candidate(tmp_path/'one', '22', 'same')
    second = candidate(tmp_path/'two', version, policy)
    start = Barrier(2, timeout=10)

    def launch(args):
        start.wait()
        try:
            pilot.main(args)
            return True
        except FileExistsError as exc:
            assert 'Already launched' in str(exc)
            return False

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(launch, [command(lanes, first), command(lanes[::-1], second)])) == 1
    pilot.simulate.assert_called_once()
    assert len(list(tmp_path.glob('*/output/score-first/dev*'))) == 1


def test_independent_pilots_overlap_but_retain_runtime_locks(lanes, tmp_path, monkeypatch):
    first = candidate(tmp_path, '22', 'one')
    second = candidate(tmp_path, '23', 'two')
    active = Barrier(2, timeout=10)

    def simulate(root, run, cmd, image):
        active.wait()
        with (root/'output/score-first.lock').open('a') as lock, pytest.raises(BlockingIOError):
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        (run/'resources.json').write_text('{}')

    monkeypatch.setattr(pilot, 'simulate', simulate)
    stage = Mock(return_value={})
    monkeypatch.setattr(publish, 'publish', stage)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(pilot.main, [command(lanes, first), command(lanes[::-1], second)]))
    assert stage.call_count == 2
    assert all(call.kwargs == {'prepare_only': True} for call in stage.call_args_list)


@pytest.mark.parametrize('index', ['latest', 'records'])
@pytest.mark.parametrize('same_version', [True, False])
def test_gallery_blocks_existing_version_or_bundle_only_for_same_seed(
        lanes, tmp_path, index, same_version):
    bundle = candidate(tmp_path, '22', 'one')
    row = dict(id='v9-22-18207' if same_version else 'v9-21-18207', seed=18207, run='old',
               zip_sha256='other' if same_version else series.fingerprint(bundle)['zip_sha256'])
    (tmp_path/publish.GALLERY/f'{index}.json').write_text(json.dumps(dict(runs=[row])))
    with pytest.raises(FileExistsError, match='Already published'):
        pilot.main(command(lanes, bundle))
    assert not (lanes[0]/'output/score-first').exists()
    pilot.main(command(lanes, bundle, 42))
    pilot.simulate.assert_called_once()


def test_pair_requires_separate_outputs_and_deferred_publication(lanes, tmp_path):
    bundle = candidate(tmp_path, '22', 'one')
    with pytest.raises(SystemExit):
        pilot.main(command(lanes, bundle)[:-1])
    with pytest.raises(SystemExit):
        pilot.main(command([lanes[0]]*2, bundle))
    pilot.simulate.assert_not_called()


def test_peer_history_ignores_other_candidates_and_seeds(lanes, tmp_path):
    bundle = candidate(tmp_path, '22', 'one')
    prior = lanes[1]/'output/score-first'
    for name, record in [('dev18207_legacy', {'version': 'v8', 'seed': 18207}),
                         ('dev42_other', dict(version='v9-22', seed=42, **series.fingerprint(bundle)))]:
        (prior/name).mkdir(parents=True)
        (prior/name/'launch.json').write_text(json.dumps(record))
    pilot.main(command(lanes, bundle))
    pilot.simulate.assert_called_once()


def test_prepare_only_verifies_private_output_without_git(lanes, tmp_path, monkeypatch):
    bundle = candidate(tmp_path, '22', 'one')
    pilot.main(command(lanes, bundle))
    run, = (lanes[0]/'output/score-first').iterdir()
    frames = run/'result/frames'
    frames.mkdir(parents=True)
    Image.new('RGB', (1280, 256)).save(frames/'0000.jpg')
    (run/'resources.json').write_text('{"finished_kst":"2026-12-15T10:00:00+09:00"}')
    monkeypatch.setattr(publish, 'FONT', Path(ImageFont.truetype('DejaVuSans.ttf', 16).path))
    out = run/'publication'
    row = publish.publish(run, prepare_only=True)
    assert not row['valid'] and read(out/'row.json') == row
    assert read(out/'latest.json')['runs'] == [row]
    assert publish.publish(run, prepare_only=True) == row
    assert read(tmp_path/publish.GALLERY/'latest.json')['runs'] == []
    assert not (tmp_path/publish.GALLERY/'media').exists()
    changed = dict(row, video_sha256='wrong')
    (out/'row.json').write_text(json.dumps(changed))
    with pytest.raises(ValueError, match='Changed publication'):
        publish.publish(run, prepare_only=True)
