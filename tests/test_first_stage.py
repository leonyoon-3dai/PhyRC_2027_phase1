"""Local Studio upload → private-Hub fixture → QC → atomic split index."""

import copy
import hashlib
import io
import json
from pathlib import Path
import tarfile
from types import SimpleNamespace

import h5py
import numpy as np
import pytest

from participant.collection.boundary import CONTRACT
from participant.episode_studio import upload
from participant.first_submission import stage
from src.PhyRC_Sim.Policy.training_dataset import DatasetWriter


def test_studio_pins_match_closeouts():
    plan = stage.load_plan()
    rows = plan['episodes']
    assert len(rows) == 6
    assert [row['transitions'] for row in rows] == [272, 757, 3664, 14454, 3494, 4992]
    assert [row['control_mode'] for row in rows] == ['chat'] + ['buttons'] * 5
    assert [row['wrist_diagram'] for row in rows] == [False] * 2 + [True] * 4
    assert [row['transitions'] for row in rows if row['split'] == 'val'] == [3494]
    for row in rows:
        day = row['date_kst'].replace('-', '')
        closeout = stage.PLAN.parents[1] / 'archive' / f'episode-studio-{day}-closeout.ko.md'
        url = f"{plan['repo']}/tree/{row['revision']}/episodes/{row['id']}"
        assert url in closeout.read_text()


def record(folder, row, profile, *, corrupt=False):
    raw = folder / 'raw'
    contract = copy.deepcopy(CONTRACT)
    dims = contract['default_dimensions']
    dims.update(height=16, width=16)
    writer = DatasetWriter(raw, contract, {})
    writer.start_episode(dict(operator_source='human', source_group=folder.name))
    before = {key: np.zeros(tuple(dims.get(d, d) for d in spec['shape']), spec['dtype'])
              for key, spec in contract['observations'].items()}
    action = np.full((2, 9), .1 if row['split'] == 'train' else .2, np.float32)
    after = dict(before, simulation_time_s=np.array(.05), previous_action=action)
    writer.append(before, action, after, start_tick=0, end_tick=12, audit={})
    writer.finish_episode('operator_finished')
    writer.close()
    if corrupt:
        # Self-consistent hashes must never substitute for full transition validation.
        with h5py.File(raw / 'policy.hdf5', 'r+') as policy:
            policy['data/demo_0/actions'][0, 0] = .9
    checksums = {name: upload.fingerprint(raw / name)[1] for name in ('policy.hdf5', 'audit.hdf5')}
    (raw / 'capture.json').write_text(json.dumps(dict(
        steps=1, complete=True, termination_reason='operator_finished', raw_archive=False, files=checksums)))
    (raw / 'run_metadata.json').write_text('{}')
    files = {name: dict(zip(('bytes', 'sha256'), upload.fingerprint(folder / name))) for name in upload.RAW_MEMBERS}
    profile = dict(profile, verified_bindings={
        name: dict(coefficient=.5, combine=mode, bindings=1)
        for name, mode in [('shirt_manikin', 'min'), ('gripper_cloth', 'max'), ('table_cloth', 'max')]})
    encoded = json.dumps(dict(schema=upload.IDENTITY, episode_id=folder.name, operator_source='human',
                              transitions=1, profile=profile, files=files)).encode()
    (folder / 'episode.json').write_bytes(encoded)
    archive = folder.with_suffix('.tar')
    upload.write_archive(folder, encoded, archive)
    return {'episode.json': encoded, 'raw.tar': archive.read_bytes()}


class FakeHub:
    def __init__(self, tmp_path, plan, **options):
        self.private = True
        self.downloads = []
        self.objects = {}
        self.sha = None
        for row in plan['episodes']:
            data = record(tmp_path / row['id'], row, plan['profile'], **options)
            for name, content in data.items():
                self.objects[row['revision'], f"episodes/{row['id']}/{name}"] = content

    def repo_info(self, repo, *, repo_type, revision):
        assert (repo, repo_type) == (upload.REPO, 'dataset')
        return SimpleNamespace(private=self.private, sha=revision)

    def get_paths_info(self, repo, path, *, repo_type, revision):
        data = self.objects[revision, path]
        digest = self.sha or hashlib.sha256(data).hexdigest()
        return [SimpleNamespace(path=path, size=len(data), lfs=SimpleNamespace(sha256=digest))]

    def hf_hub_download(self, repo, path, *, revision, local_dir, repo_type, force_download):
        assert (repo, repo_type, force_download) == (upload.REPO, 'dataset', True)
        self.downloads.append(Path(path).name)
        target = local_dir / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.objects[revision, path])
        return str(target)


@pytest.fixture
def plan(tmp_path, monkeypatch):
    doc = stage.load_plan()
    doc['episodes'] = [dict(row, transitions=1) for row in doc['episodes'] if row['date_kst'] == '2026-12-09']
    path = tmp_path / 'plan.json'
    path.write_text(json.dumps(doc))
    monkeypatch.setattr(stage, 'PLAN', path)
    return doc


def test_recheck_without_redownloading_tar_and_refuse_tampered_local_data(tmp_path, plan):
    hub = FakeHub(tmp_path, plan)
    root = tmp_path / 'staged'
    result = stage.stage(root, api=hub)
    index = root / 'index.json'
    assert result == json.loads(index.read_text()) == stage.stage(root, api=hub)
    assert hub.downloads.count('raw.tar') == 2
    assert not list(root.rglob('*.tar'))
    for row in result['episodes']:
        assert row['source_group'] == row['id']
        assert upload.fingerprint(root / row['path'])[1] == row['policy_sha256']
        report = json.loads((root / row['id'] / 'qc.json').read_text())
        assert report['quality_passed'] and report['validated_transitions'] == 1
    hub.sha = 'b' * 64
    with pytest.raises(stage.StageError, match='receipt'):
        stage.stage(root, api=hub)
    assert not index.exists()
    hub.sha = None
    file = root / row['id'] / 'raw/run_metadata.json'
    file.write_text('[]')
    with pytest.raises(stage.StageError, match='SHA-256'):
        stage.stage(root, api=hub)
    assert file.read_text() == '[]' and not index.exists()


@pytest.mark.parametrize('failure', ['public', 'digest', 'profile', 'qc'])
def test_refuse_unverified_or_corrupt_capture(tmp_path, plan, failure):
    if failure == 'profile':
        plan['profile']['shirt_manikin_friction'] = .35
    hub = FakeHub(tmp_path, plan, corrupt=failure == 'qc')
    if failure == 'public':
        hub.private = False
    if failure == 'digest':
        hub.sha = 'a' * 64
    root = tmp_path / 'staged'
    with pytest.raises(stage.StageError):
        stage.stage(root, api=hub)
    assert not list(root.iterdir())


@pytest.mark.parametrize('kind', ['duplicate', 'escape', 'link', 'missing', 'size'])
def test_only_exact_regular_members(tmp_path, kind):
    path = tmp_path / 'unsafe.tar'
    with tarfile.open(path, 'w') as archive:
        if kind != 'missing':
            item = upload.tar_member('../escape' if kind == 'escape' else 'episode.json', 2 if kind == 'size' else 1)
            if kind == 'link':
                item.type = tarfile.SYMTYPE
                item.linkname = '../escape'
            archive.addfile(item, io.BytesIO(b'ab'))
            if kind == 'duplicate':
                archive.addfile(item, io.BytesIO(b'a'))
    with pytest.raises(stage.StageError):
        stage.extract(path, tmp_path / 'staged', b'a', {})
    assert not (tmp_path / 'escape').exists()
