"""Review staged Studio actions and public motion measurements on CPU, offline."""

import argparse
import hashlib
import json
from pathlib import Path

import h5py
import numpy as np

from participant.collection.validate_capture import sha256


PLAN = Path(__file__).resolve().parents[2] / 'docs/first-submission/studio.json'
HZ = 20
SPEED = 0.01  # m/s for linear components, rad/s for angular components


def read_episode(path, row):
    """Only read commands, episode boundaries, the public clock and measured velocities."""
    n = row['transitions']
    if sha256(path) != row['policy_sha256']:
        raise ValueError(f"{row['id']}: policy.hdf5 checksum mismatch")
    with h5py.File(path, 'r') as file:
        if (file.attrs.get('schema') != 'phyrc-policy-dataset-v1' or not file.attrs.get('complete')
                or list(file['data']) != ['demo_0']):
            raise ValueError('Expected one complete policy capture')
        demo = file['data/demo_0']
        if (not demo.attrs.get('complete') or demo.attrs.get('num_samples') != n
                or not np.array_equal(demo['dones'][:], np.arange(n) == n - 1)):
            raise ValueError('Unexpected episode boundary or length')

        def field(key, width, dtype=np.float32):
            data = demo[key]
            if data.shape != (n, width) or data.dtype != dtype:
                raise ValueError(f'Invalid shape or dtype for {key}')
            values = data[:]
            if not np.isfinite(values).all():
                raise ValueError(f'Non-finite {key}')
            return values

        actions = field('actions', 18)
        if np.any(np.abs(actions) > 1):
            raise ValueError('Action outside [-1, 1]')
        before = field('obs/simulation_time_s', 1, np.float64)
        after = field('next_obs/simulation_time_s', 1, np.float64)
        if (not np.allclose(after - before, 1 / HZ, atol=1e-7, rtol=0)
                or not np.array_equal(before[1:], after[:-1])):
            raise ValueError('Discontinuous or non-20 Hz simulation clock')
        moving = np.zeros(n, dtype=bool)
        for key, width in [('joint_velocity', 26), ('base_twist_world', 12)]:
            for group in ('obs', 'next_obs'):
                moving |= (np.abs(field(f'{group}/{key}', width)) > SPEED).any(axis=1)
    return actions, moving


def summarize(parts):
    """Combine counts across episodes without bridging two resets."""
    actions = np.concatenate([a for a, _ in parts])
    n = len(actions)
    active = (actions.reshape(n, 2, 9) != 0).any(axis=2)
    neutral = ~active.any(axis=1)
    moving = np.concatenate([v for _, v in parts])
    repeated = longest = 0
    window = None
    for i, (a, _) in enumerate(parts):
        repeated += int(np.all(a[1:] == a[:-1], axis=1).sum())
        boundaries = np.flatnonzero(np.r_[True, (a != 0).any(axis=1), True])
        gaps = np.diff(boundaries) - 1
        j = gaps.argmax()
        if gaps[j] > longest:
            longest = int(gaps[j])
            window = dict(episode_index=i, start=int(boundaries[j]), stop_exclusive=int(boundaries[j + 1] - 1))
    modes, counts = np.unique(actions, axis=0, return_counts=True)
    best = counts.argmax()
    grips = {}
    for i in range(2):
        grip = actions[:, 9 * i + 8]
        grips[f'r{i}'] = dict(close=int((grip > .5).sum()), open=int((grip < -.5).sum()),
                              hold=int((np.abs(grip) <= .5).sum()))
    return dict(episodes=len(parts), transitions=n, simulation_seconds=n / HZ,
                r0_active=int(active[:, 0].sum()), r1_active=int(active[:, 1].sum()),
                both_active=int(active.all(axis=1).sum()), all_neutral=int(neutral.sum()),
                neutral_with_measured_motion=int((neutral & moving).sum()),
                longest_neutral_steps=longest, longest_neutral_seconds=longest / HZ, longest_neutral_window=window,
                repeated_steps=repeated, adjacent_pairs=n - len(parts),
                mode=dict(action=modes[best].tolist(), count=int(counts[best]),
                          tied_modes=int((counts == counts[best]).sum())),
                gripper=grips)


def qc_summary(path, row):
    """Optional display-only record, kept outside the action summaries."""
    if not path.exists():
        return None
    report = json.loads(path.read_bytes())
    if (report.get('schema') != 'phyrc-capture-validation-v1'
            or report['sha256']['policy.hdf5'] != row['policy_sha256']
            or report['validated_transitions'] != row['transitions'] or len(report['episodes']) != 1):
        raise ValueError('QC report does not match staged policy')
    evaluation = report['episodes'][0].get('evaluation') or {}
    valid = evaluation.get('valid') is True
    return dict(quality_passed=report['quality_passed'], evaluation_valid=evaluation.get('valid'),
                raw_points=evaluation.get('raw_points') if valid else None,
                dressing_success=evaluation.get('dressing_success')
                if valid and evaluation.get('success_known') else None)


def profile(root):
    root = root.resolve()
    raw = (root / 'index.json').read_bytes()
    index = json.loads(raw)
    plan = json.loads(PLAN.read_bytes())
    rows = index['episodes']
    if (index['schema'] != 'phyrc-studio-index-v1' or index['profile'] != plan['profile']
            or index['repo'] != plan['repo'] or len(rows) != len(plan['episodes'])
            or len({row['policy_sha256'] for row in rows}) != len(rows)):
        raise ValueError('Expected the complete staged Studio index')
    parts, episodes, qc = [], [], {}
    for row, pin in zip(rows, plan['episodes']):
        name = pin['id']
        path = root / name / 'raw/policy.hdf5'
        if (any(row.get(k) != v for k, v in pin.items()) or row['source_group'] != name
                or row['path'] != f'{name}/raw/policy.hdf5' or path.resolve() != path):
            raise ValueError('Episode differs from the pinned split or expected path')
        print(f'Checking {name} ({pin["transitions"]} transitions)', flush=True)
        part = read_episode(path, row)
        parts.append(part)
        episodes.append(dict(pin, policy_sha256=row['policy_sha256'], **summarize([part])))
        qc[name] = qc_summary(root / name / 'qc.json', row)
    total = summarize(parts)

    def grouped(key):
        groups = {}
        for row, part in zip(rows, parts):
            groups.setdefault(row[key], []).append(part)
        return {name: summarize(group) for name, group in groups.items()}

    splits = grouped('split')
    for episode in episodes:
        episode['share_all'] = episode['transitions'] / total['transitions']
        episode['share_split'] = episode['transitions'] / splits[episode['split']]['transitions']
    return dict(schema='phyrc-studio-profile-v1', index_sha256=hashlib.sha256(raw).hexdigest(),
                physics=index['profile'], policy_hz=HZ, speed_threshold_m_s_or_rad_s=SPEED,
                episodes=episodes, total=total, splits=splits, control_modes=grouped('control_mode'), qc_only=qc)


def markdown(report):
    episodes, total = report['episodes'], report['total']
    largest = max((e for e in episodes if e['split'] == 'train'), key=lambda e: e['transitions'])
    lines = [
        '# Episode Studio 행동 분포', '',
        f"전체 {len(episodes)}개 에피소드에서 {total['transitions']:,}전이, 시뮬레이션 {total['simulation_seconds']:,.2f}초를 확인했습니다. "
        f"가장 긴 학습 에피소드 `{largest['id'][8:16]}`가 학습 전이의 {largest['share_split']:.1%}를 차지합니다.",
        '', '| ID | 조작 | 분할 | 전이 | 전체 비중 | 시뮬레이션(초) | 최장 중립 구간(첫~끝 전이) |',
        '|---|---|---|---:|---:|---:|---:|',
    ]
    modes = {'buttons': '버튼', 'chat': '채팅'}
    splits = {'train': '학습', 'val': '검증'}
    for e in episodes:
        window = e['longest_neutral_window']
        span = f"{window['start']}–{window['stop_exclusive'] - 1}" if window else '—'
        lines.append(f"| {e['id'][8:16]} | {modes[e['control_mode']]} | {splits[e['split']]} | "
                     f"{e['transitions']:,} | {e['share_all']:.1%} | {e['simulation_seconds']:.2f} | {span} |")
    lines += ['', '전이 번호는 각 에피소드에서 0부터 시작합니다. 모든 명령이 0이면 중립으로 집계합니다.',
              '', '## 로봇별 명령과 반복', '',
              '| ID · 구분 | 전이 | R0 활성 | R1 활성 | 동시 활성 | 중립 | 중립 중 움직임 | 최장 중립(초) | 직전과 동일 |',
              '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    labeled = [(e['id'][8:16], e) for e in episodes]
    labeled += [(modes[k], v) for k, v in report['control_modes'].items()]
    labeled += [(splits[k], v) for k, v in report['splits'].items()]
    labeled.append(('전체', total))
    for label, e in labeled:
        lines.append(f"| {label} | {e['transitions']:,} | {e['r0_active']} | {e['r1_active']} | {e['both_active']} | "
                     f"{e['all_neutral']} | {e['neutral_with_measured_motion']} | {e['longest_neutral_seconds']:.2f} | "
                     f"{e['repeated_steps']} |")
    lines += ['', '활성은 로봇의 9개 명령 중 하나라도 0이 아닌 전이입니다. 반복은 같은 에피소드 안에서 직전 18개 값과 모두 같은 전이입니다.',
              f'모두 0인 전이 중 시작 또는 끝에 관절이나 차체 속도 성분의 절댓값이 {SPEED} m/s 또는 rad/s를 넘으면 움직임으로 집계합니다. '
              '정착 중일 수 있으므로 이 수치만으로 대기 의도를 판단하거나 전이를 삭제하지 않습니다.',
              '', '## 그리퍼 명령', '', '| ID · 구분 | R0 닫기 | R0 열기 | R1 닫기 | R1 열기 |',
              '|---|---:|---:|---:|---:|']
    for label, e in labeled:
        a, b = e['gripper']['r0'], e['gripper']['r1']
        lines.append(f"| {label} | {a['close']} | {a['open']} | {b['close']} | {b['open']} |")
    lines += ['', '닫기는 +0.5 초과, 열기는 −0.5 미만인 전이 수입니다. 실제 파지 여부는 알 수 없습니다.',
              '', '## 별도 검증 기록', '', '저장된 QC 보고서에서만 읽었습니다. 캡처 검사 통과와 착의 성공은 별개입니다. '
              '대시는 기록이 없거나 판정할 수 없는 항목입니다.', '',
              '| ID | 캡처 검사 | 평가 유효 | 원점수 | 착의 성공 |', '|---|---|---|---:|---|']
    for name, record in report['qc_only'].items():
        qc = record or {}
        values = [qc.get(k) for k in ('quality_passed', 'evaluation_valid', 'raw_points', 'dressing_success')]
        cells = ['—' if v is None else ('예' if v else '아니요') if isinstance(v, bool) else str(v) for v in values]
        lines.append(f"| {name[8:16]} | " + ' | '.join(cells) + ' |')
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True, help='Directory containing the staged index.json')
    parser.add_argument('--out', type=Path, required=True, help='New private review directory')
    args = parser.parse_args()
    if args.out.exists() or args.out.is_symlink():
        parser.error('Choose a new --out directory to preserve prior reports')
    result = profile(args.root)
    encoded = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + '\n'
    review = markdown(result)
    args.out.mkdir(parents=True, mode=0o700)
    (args.out / 'profile.json').write_text(encoded, encoding='utf-8')
    (args.out / 'profile.md').write_text(review, encoding='utf-8')
    print(args.out / 'profile.md')


if __name__ == '__main__':
    main()
