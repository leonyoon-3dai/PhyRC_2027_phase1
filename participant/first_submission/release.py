"""Build a two-file ZIP, exercise its actual contents, and verify a local Isaac run.

There is no Codabench upload in this module. All evaluation inputs are unpacked
from the candidate bytes. The evidence directory and official clone stay separate.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import uuid
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from .stage import INDEX_SCHEMA, load_plan


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
POLICY = HERE / 'policy.py'
CONTRACT = ROOT / 'config/policy_interface.json'
NAMES = ('policy.py', 'checkpoint.pt')


def check(ok, message):
    if not ok:
        raise ValueError(message)


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def write_json(path, value):
    with path.open('x') as f:
        f.write(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n')


def git(directory, *args):
    return subprocess.check_output(['git', *args], cwd=directory, text=True).strip()


def verify_training(root, out):
    """Tie a completed training run to the approved six captures and code."""
    index_bytes = (root / 'index.json').read_bytes()
    index = json.loads(index_bytes)
    plan = load_plan()
    check(index['schema'] == INDEX_SCHEMA and index['repo'] == plan['repo']
          and index['profile'] == plan['profile'], 'Unexpected staging profile')
    rows = index['episodes']
    check(len(rows) == len(plan['episodes']), 'Incomplete studio index')
    for row, pin in zip(rows, plan['episodes']):
        check(all(row.get(k) == v for k, v in pin.items()), 'Episode pin or split changed')
        check(row['path'] == f"{row['id']}/raw/policy.hdf5" and row['source_group'] == row['id'],
              'Unexpected policy source')
        for key in ('archive_sha256', 'manifest_sha256', 'policy_sha256'):
            check(len(row[key]) == 64 and len(bytes.fromhex(row[key])) == 32, 'Missing stage digest')
    check(len({row['policy_sha256'] for row in rows}) == len(rows), 'Duplicate source')
    metrics_bytes = (out / 'metrics.json').read_bytes()
    metrics = json.loads(metrics_bytes)
    check(metrics['index_sha256'] == sha(index_bytes), 'Training index changed')
    for name, field in [('train.py', 'trainer_sha256'), ('cache.py', 'cache_sha256')]:
        check(metrics[field] == sha((HERE / name).read_bytes()), 'Training code changed since fitting')
    for split in ('train', 'val'):
        lengths = [r['transitions'] for r in rows if r['split'] == split]
        check(metrics[split + '_transitions'] == sum(lengths)
              and metrics[split + '_episodes'] == len(lengths), 'Wrong training split')
    check(0 < metrics['best_epoch'] <= metrics['epochs'] == len(metrics['history'])
          and metrics['best_val'] == metrics['history'][metrics['best_epoch'] - 1]['val']
          and math.isfinite(metrics['best_val']['weighted_mse']), 'Training did not finish')
    blobs = (POLICY.read_bytes(), (out / 'model.pt').read_bytes())
    check([sha(b) for b in blobs] == [metrics['policy_sha256'], metrics['model_sha256']],
          'Policy or checkpoint differs from training')
    expected = f"{sha(blobs[1])}  model.pt\n{sha(metrics_bytes)}  metrics.json\n"
    check((out / 'SHA256SUMS').read_text() == expected, 'Training receipt mismatch')
    return metrics, blobs


def extract_verified(candidate, folder, digests):
    # Strict allowlist. Do not import arbitrary files from a submitted archive.
    with ZipFile(candidate) as z:
        check(z.namelist() == list(NAMES), 'Unexpected ZIP layout')
        for name, digest in zip(NAMES, digests):
            data = z.read(name)
            check(sha(data) == digest, f'{name} checksum mismatch')
            with (folder / name).open('xb') as f:
                f.write(data)
            (folder / name).chmod(0o640)  # Isaac runs as UID 1234 and our GID.


def pack(root, out):
    metrics, blobs = verify_training(root, out)
    dest = out / 'candidate'
    check(not dest.exists(), 'Candidate exists. Use a new training output directory.')
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        folder = Path(tmp)
        candidate = folder / 'candidate.zip'
        with ZipFile(candidate, 'x', compression=ZIP_STORED) as archive:
            for name, blob in zip(NAMES, blobs):
                info = ZipInfo(name)
                info.external_attr = 0o100644 << 16
                archive.writestr(info, blob)
        with tempfile.TemporaryDirectory() as scratch:
            extract_verified(candidate, Path(scratch), map(sha, blobs))
            env = dict(os.environ, OMP_NUM_THREADS='1')
            env.pop('PYTHONPATH', None)
            line = subprocess.check_output([sys.executable, '-P', str(HERE / 'probe.py'), str(CONTRACT)],
                                           cwd=scratch, env=env, text=True)
            probe = json.loads(line)
        val = metrics['best_val']
        receipt = dict(zip_sha256=sha(candidate.read_bytes()), policy_sha256=sha(blobs[0]),
                       checkpoint_sha256=sha(blobs[1]), index_sha256=metrics['index_sha256'],
                       metrics_sha256=sha((out / 'metrics.json').read_bytes()),
                       git_commit=git(ROOT, 'rev-parse', 'HEAD'), probe=probe,
                       beats_hold_on_validation=val['weighted_mse'] < val['zero_weighted_mse'])
        write_json(folder / 'receipt.json', receipt)
        folder.rename(dest)
    return receipt


def summarize(scores, receipt, seeds):
    """The runner prints points/s. Ranking first uses mean_raw_points."""
    check(scores['schema_version'] == 'phase1-scores-v9' and len(scores['submissions']) == 1,
          'Scorer version or submission count changed')
    meta = scores['run_metadata']
    check(meta['mode'] == 'policy' and meta['profile'] == 'actor_rgbd'
          and meta['zero_policy'] is False and all(meta[k] == receipt[k] for k in
                                                  ('policy_sha256', 'checkpoint_sha256')),
          'Scored another policy or checkpoint')
    sub = scores['submissions'][0]
    episodes = sub['episodes']
    check([e['seed'] for e in episodes] == seeds, 'Expected all local seeds in order')
    for e in episodes:
        check(0 <= e['raw_points'] <= 50 and math.isfinite(e['ranking_score'])
              and e['success_evaluated'] is True and type(e['success']) is bool,
              'Invalid or incomplete evaluation')
    for key, field in [('mean_raw_points', 'raw_points'), ('final_score', 'ranking_score')]:
        check(math.isclose(sub[key], statistics.fmean(e[field] for e in episodes)),
              f'Inconsistent {key}')
    fields = ('seed', 'raw_points', 'ranking_score', 'score_status', 'success', 'breakdown')
    return dict(mean_raw_points=sub['mean_raw_points'], points_per_s=sub['final_score'],
                success_count=sum(e['success'] for e in episodes),
                episodes=[{k: e[k] for k in fields} for e in episodes])


def review_markdown(report, receipt, metrics):
    val, probe = metrics['best_val'], receipt['probe']
    scores = ('pickup', 'first_sleeve', 'opposite_shoulder', 'second_sleeve',
              'left_upper_arm', 'right_upper_arm', 'neck', 'front_orientation')
    lines = [
        '# 첫 BC 정책 · 로컬 실행 검토', '',
        f"**평균 {report['mean_raw_points']:.2f}/50** · 성공 {report['success_count']}/{len(report['episodes'])} · "
        f"동점 기준 {report['points_per_s']:.5f}점/초 · 실행 예산 {report['seconds']}초",
        '', '공식 평가 코드를 연습 배치에서 실행한 결과입니다. Codabench 결과는 별도로 기록합니다.', '',
        '| 시드 | 획득 | 첫 소매 | 반대 어깨 | 둘째 소매 | 왼 위팔 | 오른 위팔 | 목 | 앞면 | 합계 | 성공 | 속도 상태 |',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|',
    ]
    for episode in report['episodes']:
        parts = ' | '.join(f"{episode['breakdown'][k]:g}" for k in scores)
        lines.append(f"| {episode['seed']} | {parts} | {episode['raw_points']:g} | "
                     f"{'예' if episode['success'] else '아니요'} | {episode['score_status']} |")
    lines.extend([
        '', '## 검증 시연과 실행비용', '',
        f"- 학습 {metrics['train_transitions']:,}전이, 검증 {metrics['val_transitions']:,}전이, 선택 epoch {metrics['best_epoch']}.",
        f"- 기록된 관측에서 가중 MSE {val['weighted_mse']:.6f}, 중립 정책 {val['zero_weighted_mse']:.6f}.",
        f"- 활성 축 MAE {val['active_motion_mae']}, 중립 축 MAE {val['idle_motion_mae']}.",
        f"- 그리퍼 이벤트 {val['gripper_events']}개, 재현율 {val['gripper_event_recall']}, 오발 {val['false_gripper_commands']}개.",
        f"- 합성 입력 {probe['calls']}회, {probe['device']}에서 평균 {probe['mean_ms']:.2f} ms, p95 {probe['p95_ms']:.2f} ms. 시뮬레이터 밖의 측정값입니다.",
        f"- ZIP SHA-256 `{report['zip_sha256']}`", '',
        '[시드별 원본](scores.json) · [실행 명령과 해시](review.json)', '',
    ])
    if report['seconds'] == 900:
        lines.append('제출 전 동일 ZIP의 해시와 결과를 검토하세요. 업로드 후 접수 ID, 승인 상태, 평가 회차와 점수는 별도로 기록하세요.')
    else:
        lines.append('짧은 실행입니다. 제출용 파일은 900초 예산으로 평가한 뒤 생성됩니다.')
    return '\n'.join(lines) + '\n'


def clean_environment():
    blocked = ('STRETCH4_', 'HUMAN_', 'BOX_', 'ROBOT_', 'ROBOT1_', 'ROBOT2_', 'GARMENT_X_OFFSETS', 'PHYRC_')
    return {k: v for k, v in os.environ.items() if not k.startswith(blocked)}


def evaluate(out, official, seeds, seconds):
    check(len(set(seeds)) == len(seeds) and seeds and min(seeds) >= 0, 'Need distinct nonnegative seeds')
    revision = load_plan()['profile']['official_upstream_commit']
    check(git(official, 'rev-parse', 'HEAD') == revision
          and not git(official, 'status', '--porcelain', '--untracked-files=no'),
          'Use a fresh, pinned official checkout')
    candidate = out / 'candidate/candidate.zip'
    receipt = json.loads((out / 'candidate/receipt.json').read_bytes())
    check(sha(candidate.read_bytes()) == receipt['zip_sha256']
          and sha(POLICY.read_bytes()) == receipt['policy_sha256']
          and sha((out / 'metrics.json').read_bytes()) == receipt['metrics_sha256'],
          'ZIP, policy source or metrics changed since packing')
    run_id = f'bc_{seconds}s_{uuid.uuid4().hex[:10]}'
    artifact = official / 'participant' / run_id
    artifact.mkdir(parents=True, exist_ok=False)
    for folder in (artifact.parent, artifact):
        folder.chmod(folder.stat().st_mode | 0o050)
    extract_verified(candidate, artifact, (receipt['policy_sha256'], receipt['checkpoint_sha256']))
    result = official / 'output/evaluation' / run_id
    check(not result.exists(), 'Evaluation output already exists')
    paths = f'/project/participant/{run_id}'
    command = ['./run.sh', 'python', '/scripts/evaluate_policy.py',
               '--policy', paths + '/policy.py', '--checkpoint', paths + '/checkpoint.pt',
               '--seeds', *map(str, seeds), '--seconds', str(seconds),
               '--output', '/output/evaluation/' + run_id]
    log = out / (run_id + '.log')
    print('Running', *command, '\nLog:', log, flush=True)
    with log.open('xb') as stream:
        subprocess.run(command, cwd=official, env=clean_environment(), check=True,
                       stdout=stream, stderr=subprocess.STDOUT)
    files = list(result.glob('summary_*/scores.json'))
    check(len(files) == 1, 'Expected one new scores.json')
    score_bytes = files[0].read_bytes()
    report = summarize(json.loads(score_bytes), receipt, seeds)
    report.update(source='local official evaluation', seconds=seconds, upstream=revision,
                  command=command, scores_sha256=sha(score_bytes), zip_sha256=receipt['zip_sha256'])
    review = out / run_id
    review.mkdir()
    (review / 'scores.json').write_bytes(score_bytes)
    write_json(review / 'review.json', report)
    (review / 'review.md').write_text(review_markdown(report, receipt, json.loads((out / 'metrics.json').read_bytes())),
                                     encoding='utf-8')
    print('Local review:', review / 'review.md')
    if seconds == 900:
        data = candidate.read_bytes()
        check(sha(data) == receipt['zip_sha256'], 'Candidate changed during evaluation')
        with (review / 'submission.zip').open('xb') as f:
            f.write(data)
        print('Local 900 s evaluation complete. Review before upload:', review / 'submission.zip')
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='operation', required=True)
    build = sub.add_parser('pack')
    build.add_argument('--root', required=True, type=Path)
    build.add_argument('--out', required=True, type=Path)
    run = sub.add_parser('evaluate')
    run.add_argument('--out', required=True, type=Path)
    run.add_argument('--official', type=Path, required=True)
    run.add_argument('--seeds', nargs='+', type=int, default=[42])
    run.add_argument('--seconds', type=int, choices=[1, 60, 900], required=True)
    args = p.parse_args(argv)
    if args.operation == 'pack':
        result = pack(args.root, args.out)
    else:
        result = evaluate(args.out, args.official.resolve(), args.seeds, args.seconds)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
