"""Use tiny public-only Studio captures to check the CPU review without Hub access."""

import json
import sys

import h5py
import numpy as np
import pytest

from participant.first_submission import profile


@pytest.fixture()
def staged(tmp_path, monkeypatch):
    root = tmp_path / 'staged'
    plan = json.loads(profile.PLAN.read_bytes())
    for i, pin in enumerate(plan['episodes']):
        pin['transitions'] = 7 + i
    local_plan = tmp_path / 'studio.json'
    local_plan.write_text(json.dumps(plan))
    monkeypatch.setattr(profile, 'PLAN', local_plan)
    plan['schema'] = 'phyrc-studio-index-v1'
    for row in plan['episodes']:
        name, n = row['id'], row['transitions']
        path = root / name / 'raw/policy.hdf5'
        path.parent.mkdir(parents=True)
        with h5py.File(path, 'w') as file:
            file.attrs.update(schema='phyrc-policy-dataset-v1', complete=True)
            demo = file.create_group('data/demo_0')
            demo.attrs.update(complete=True, num_samples=n)
            demo['dones'] = (np.arange(n) == n - 1).astype(np.uint8)
            a = np.zeros((n, 18), np.float32)
            a[2:4, 0] = 0.5
            a[4, [8, 17]] = 1, -1
            a[5, [8, 17]] = 0.5, -0.5
            demo['actions'] = a
            for offset, group in enumerate(('obs', 'next_obs')):
                states = demo.create_group(group)
                states['simulation_time_s'] = (np.arange(n)[:, None] + offset) / 20
                states['joint_velocity'] = np.zeros((n, 26), np.float32)
                states['base_twist_world'] = np.zeros((n, 12), np.float32)
            demo['next_obs/joint_velocity'][0, 1] = -.2
            demo['obs/base_twist_world'][1, 8] = .1
            demo['obs/base_twist_world'][2, 0] = .3
        row.update(path=f'{name}/raw/policy.hdf5', policy_sha256=profile.sha256(path), source_group=name)
    (root / 'index.json').write_text(json.dumps(plan))
    return root, plan['episodes']


def test_offline_review_and_non_overwrite(staged, tmp_path, monkeypatch):
    root, rows = staged
    out = tmp_path / 'review'
    monkeypatch.setattr(sys, 'argv', ['profile', '--root', str(root), '--out', str(out)])
    profile.main()
    result = json.loads((out / 'profile.json').read_bytes())
    assert result['index_sha256'] == profile.sha256(root / 'index.json')
    assert len(result['episodes']) == 6
    e = result['episodes'][0]
    assert (e['r0_active'], e['r1_active'], e['both_active'], e['all_neutral']) == (4, 2, 2, 3)
    assert e['neutral_with_measured_motion'] == 2
    assert e['gripper']['r0'] == {'close': 1, 'open': 0, 'hold': 6}
    assert e['gripper']['r1'] == {'close': 0, 'open': 1, 'hold': 6}
    assert e['longest_neutral_seconds'] == .1
    assert e['longest_neutral_window'] == {'episode_index': 0, 'start': 0, 'stop_exclusive': 2}
    assert result['control_modes']['chat']['transitions'] == 7
    assert result['control_modes']['buttons']['transitions'] == 50
    assert e['mode'] == {'action': [0.] * 18, 'count': 3, 'tied_modes': 1}
    assert e['share_all'] == pytest.approx(7 / 57)
    assert e['share_split'] == pytest.approx(7 / 46)
    assert result['splits']['val']['transitions'] == 11
    total = result['total']
    assert total['simulation_seconds'] == 57 / 20
    assert total['longest_neutral_steps'] == 6
    assert total['longest_neutral_window'] == {'episode_index': 5, 'start': 6, 'stop_exclusive': 12}
    assert total['repeated_steps'] == sum(e['repeated_steps'] for e in result['episodes']) == 27
    assert total['adjacent_pairs'] == 57 - 6
    assert set(result['qc_only'].values()) == {None}
    md = (out / 'profile.md').read_text()
    assert all(row['id'][8:16] in md for row in rows)
    assert '채팅' in md and '버튼' in md and '6–11' in md
    assert '별도 검증 기록' in md and '정착 중일 수' in md
    with pytest.raises(SystemExit):
        profile.main()
    assert (out / 'profile.md').read_text() == md


def test_no_boundary_bridge_and_no_neutral_rows():
    a = np.ones((1, 18), np.float32)
    v = np.ones(1, dtype=bool)
    summary = profile.summarize([(a, v), (a, v)])
    assert summary['repeated_steps'] == summary['longest_neutral_steps'] == 0
    assert summary['neutral_with_measured_motion'] == 0
    zero = np.zeros((3, 18), np.float32)
    assert profile.summarize([(zero, np.zeros(3, bool))])['longest_neutral_steps'] == 3


def test_qc_cannot_supply_action_features_or_invalid_scores(staged):
    root, rows = staged
    row = rows[0]
    original = profile.profile(root)
    qc = dict(schema='phyrc-capture-validation-v1', quality_passed=True,
              sha256={'policy.hdf5': row['policy_sha256']}, validated_transitions=row['transitions'],
              episodes=[dict(evaluation=dict(valid=False, raw_points=50, success_known=True,
                                             dressing_success=True))])
    path = root / row['id'] / 'qc.json'
    path.write_text(json.dumps(qc))
    result = profile.profile(root)
    assert result['episodes'] == original['episodes']
    assert result['qc_only'][row['id']] == dict(quality_passed=True, evaluation_valid=False,
                                                raw_points=None, dressing_success=None)
    qc['episodes'][0]['evaluation'].update(valid=True, raw_points=0, dressing_success=False)
    path.write_text(json.dumps(qc))
    assert '| 예 | 예 | 0 | 아니요 |' in profile.markdown(profile.profile(root))
    qc['sha256']['policy.hdf5'] = '0' * 64
    path.write_text(json.dumps(qc))
    with pytest.raises(ValueError, match='QC report'):
        profile.profile(root)


@pytest.mark.parametrize('issue,match', [('hash', 'checksum'), ('shape', 'shape'),
                                         ('clock', 'clock'), ('split', 'pinned'), ('missing', 'complete')])
def test_reject_invalid_sources(staged, issue, match):
    root, rows = staged
    path = root / rows[0]['path']
    if issue == 'hash':
        rows[0]['policy_sha256'] = '0' * 64
    elif issue == 'split':
        rows[0]['split'] = 'val'
    elif issue == 'missing':
        rows.pop()
    else:
        with h5py.File(path, 'r+') as file:
            demo = file['data/demo_0']
            if issue == 'shape':
                del demo['actions']
                demo['actions'] = np.zeros((7, 17), np.float32)
            else:
                demo['obs/simulation_time_s'][1, 0] = .2
        rows[0]['policy_sha256'] = profile.sha256(path)
    index = json.loads((root / 'index.json').read_bytes())
    index['episodes'] = rows
    (root / 'index.json').write_text(json.dumps(index))
    with pytest.raises(ValueError, match=match):
        profile.profile(root)
