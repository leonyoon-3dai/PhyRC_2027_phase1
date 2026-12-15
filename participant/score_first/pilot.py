"""Fresh-start development diagnostic, independent from the A/B trial ledger."""
import argparse
from contextlib import ExitStack
from datetime import datetime
import fcntl
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import time
from uuid import uuid4
from zoneinfo import ZoneInfo

import numpy as np

from participant.initial_experiment.clean_host import CP3, SECONDARY
from participant.score_first.check_zip import BASE, OVERRIDES, V9_STEPS, capture, check_source, digest, read
from participant.table_pickup_pilot.eval_records import durations


DEV_SEEDS = (42, 18207, 26385)


def runner_args(seed, steps):
    """Only the simulator receives the development reset seed."""
    if seed not in DEV_SEEDS:
        raise ValueError('Expected a development seed')
    name = f'dev{seed}_{uuid4().hex[:12]}'
    inside = Path('/project/participant') / name
    command = ['./run.sh', 'python', str(inside/'pilot.py'), '--bundle', str(inside/'bundle'),
               '--output', f'/output/score-first/{name}/result', '--seed', str(seed), '--steps', str(steps)]
    return name, command


def analyze(run):
    launch = read(run / 'launch.json')
    result = run / 'result'
    n, timing = launch['steps'], None
    if (launch.get('version') == 'offline' or 'review_wrists' in launch
            or '--review-wrists' in launch.get('command', [])):
        from participant.score_first.offline_trial import checked_timing
        n, timing = checked_timing(run, launch, required=False)
    file, = result.glob('episodes/*/result.json')
    episode = read(file)
    with np.load(result / 'actions.npz', allow_pickle=False) as trace:
        actions, inference = trace['actions'], trace['inference_s']
    samples = [json.loads(line) for line in file.with_name('samples.jsonl').read_bytes().splitlines()]
    meta = episode['metadata']
    if (episode['valid'] is not True or meta['source_commit'] != CP3 or meta['seed'] != launch['seed']
            or meta['policy_sha256'] != launch['files']['policy.py'] or meta['prefix_steps']
            or meta['stage_instruction'] or actions.shape != (n, 2, 9)
            or actions.dtype != np.float32 or not np.isfinite(actions).all() or abs(actions).max() > 1
            or inference.shape != (n,) or not np.isfinite(inference).all() or inference.min() < 0
            or (timing is not None and not np.isclose(inference.sum(), timing['inference_s'], rtol=1e-9, atol=1e-8))
            or len(samples) != n+1 or not np.allclose([r['time_s'] for r in samples],
                                                     np.arange(n+1)/20, atol=1e-7, rtol=0)
            or {f.name for f in (result/'frames').glob('*.jpg') if f.is_file()}
            != {f'{step:04d}.jpg' for step in range(0, n+1, 4)}):
        raise ValueError('Incomplete or inconsistent CP3 run')
    if '--record-rgbd' in launch.get('command', []):
        from participant.table_pickup_pilot.eval_isaac import verify_rgbd
        verify_rgbd(result / 'rgbd.hdf5', actions)
    return dict(valid=True, result_sha256=digest(file), **episode['result'],
                inference_total_s=float(sum(inference)), inference_p95_s=float(np.quantile(inference, .95)),
                simultaneous_hold=durations(samples, lambda r: all(r['gripper_holding'])),
                simultaneous_lift=durations(samples, lambda r: all(r['gripper_holding']) and all(r['gripper_lifted'])),
                attached=[durations(samples, lambda r: r['pickup_diagnostics'][i]['attached']) for i in range(2)],
                independent_review='missing')


def v9_launch(candidate, runs, seed, steps, title, *peer_runs):
    """Reject duplicate V9 candidates before allocating a new simulator run."""
    entry = candidate/'entry.txt'
    version = candidate.name.removeprefix('direct-')
    v9 = entry.is_file() and entry.read_text().strip().startswith('v9-')
    if not v9 and not version.startswith('v9-'):
        if steps not in (600, 1200):
            raise ValueError('Extended development pilots require a V9 candidate')
        return {}
    if (not v9 or not re.fullmatch(r'direct-v9-[0-9]{2,}', candidate.name)
            or type(steps) is not int or steps not in V9_STEPS
            or not 1 <= len(title.strip()) <= 14 or not title.isprintable()):
        raise ValueError('Expected direct-v9-NN, a V9 entry, 1200/1800/2400/3000 steps and a short stage title')
    from participant.score_first.publish import GALLERY, ROOT
    from participant.score_first.series import fingerprint
    mode = entry.read_text().strip()
    if mode == "v9-astra" and steps != 1800:
        raise ValueError("Expected a 90 second V9 development actor test")
    if steps == 3000 and mode != "v9-operator":
        raise ValueError("150 second pilots require v9-operator")
    bundle = fingerprint(candidate)
    for directory in (runs, *peer_runs):
        for path in directory.glob(f'dev{seed}_*/launch.json'):
            previous = read(path)
            if (previous.get('version') == version or previous.get('files') == bundle['files']
                    or previous.get('zip_sha256') == bundle['zip_sha256']):
                raise FileExistsError(f'Already launched {path.parent}. Retry publication only.')
    gallery = ROOT/GALLERY
    for index in (gallery/'latest.json', gallery/'records.json'):
        if index.name == 'records.json' and not index.exists() and not peer_runs:
            continue
        for row in read(index)['runs']:
            if row['seed'] == seed and (row['id'] == f'{version}-{seed}'
                                        or row.get('zip_sha256') == bundle['zip_sha256']):
                raise FileExistsError(f"Already published {row['run']}")
    launch = dict(version=version, stage_title=title.strip(), zip_sha256=bundle['zip_sha256'])
    if mode == "v9-operator":
        from participant.score_first import operator_identity, v9_service
        launch["operator"] = v9_service.identify_operator(bundle, steps)
        operator_identity.check_bundle(launch["operator"]["files"], bundle, steps,
                                       launch["operator"].get("plan", "pocket"))
    return launch


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', required=True, type=Path, help='Policy-only bundle directory')
    parser.add_argument('--official', type=Path, default=SECONDARY)
    parser.add_argument('--peer-official', type=Path, help='Other CP3 checkout in a parallel pair')
    parser.add_argument('--prepare-only', action='store_true', help='Stage verified gallery files without Git')
    parser.add_argument('--image', default=BASE)
    parser.add_argument('--seed', type=int, choices=DEV_SEEDS, default=42)
    parser.add_argument('--steps', type=int, choices=(600, *V9_STEPS), default=600)
    parser.add_argument('--stage-title', default='밑단 개방', help='Short V9 gallery caption')
    args = parser.parse_args(argv)
    root = args.official.resolve()
    roots = [root]
    if args.peer_official:
        if not args.prepare_only:
            parser.error('--peer-official requires --prepare-only')
        peer = args.peer_official.resolve(strict=True)
        if (root/'output').samefile(peer/'output'):
            parser.error('Parallel pilots require separate output directories')
        roots.append(peer)
    check_source(root)
    if any(key.startswith(OVERRIDES) for key in os.environ):
        raise ValueError('Use clean CP3 environment')
    with (root / 'output/score-first.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        code = capture(Path(__file__).parent, 'git', 'rev-parse', 'HEAD')
        image_id = capture(root, 'docker', 'image', 'inspect', '--format', '{{.Id}}', args.image)
        # Serialize only duplicate checks and launch records, in a fixed order on both lanes.
        with ExitStack() as stack:
            for tree in sorted(roots):
                guard = stack.enter_context((tree/'output/score-first-reserve.lock').open('a'))
                fcntl.flock(guard, fcntl.LOCK_EX)
            run, entry, cmd, mode = reserve(args, code, image_id, *roots)
        execute(args, root, run, entry, cmd, mode)


def reserve(args, code, image_id, root, *peers):
    v9 = v9_launch(args.candidate, root/'output/score-first', args.seed, args.steps, args.stage_title,
                   *(tree/'output/score-first' for tree in peers))
    if args.prepare_only and not v9:
        raise ValueError('Gallery preparation requires a V9 candidate')
    name, cmd = runner_args(args.seed, args.steps)
    if v9:
        cmd.append('--record-rgbd')
    entry = root / 'participant' / name
    run = root / 'output' / 'score-first' / name
    run.mkdir(parents=True)
    run.chmod(0o770)
    entry.mkdir()
    shutil.copyfile(Path(__file__).parents[1]/'table_pickup_pilot/eval_isaac.py', entry/'pilot.py')
    bundle = entry / 'bundle'
    shutil.copytree(args.candidate, bundle, ignore=shutil.ignore_patterns('__pycache__'))
    subprocess.run(['chmod', '-R', 'g+rX', entry], check=True)
    launch = dict(**v9, cp3=CP3, seed=args.seed, steps=args.steps, command=cmd, run=name, purpose='development',
                  started_kst=datetime.now(ZoneInfo('Asia/Seoul')).isoformat(),
                  code=code, runner_sha256=digest(entry/'pilot.py'), image_id=image_id,
                  files={str(p.relative_to(bundle)):digest(p) for p in bundle.rglob('*') if p.is_file()})
    mode = (bundle/'entry.txt').read_text().strip() if v9 else None
    if "operator" in v9 and mode != "v9-operator":
        raise ValueError("Operator entry changed during launch")
    if mode in ('v9-astra', 'v9-operator'):
        from participant.score_first import astra63
        launch.update(guide_model=astra63.MODEL, guide_effort=astra63.EFFORT)
    pending = run/'launch.json.tmp'
    pending.write_text(json.dumps(launch, indent=2))
    pending.replace(run/'launch.json')
    return run, entry, cmd, mode


def execute(args, root, run, entry, cmd, mode):
    print(run, flush=True)
    try:
        if mode == 'v9-operator':
            from participant.score_first import sampler, performance, v9_service
            with v9_service.actor_service(run, entry, root/'output', operator=True):
                with sampler.monitor(run, entry, root/'output'):
                    simulate(root, run, cmd, args.image)
            performance.save(run)
        elif mode == 'v9-astra':
            from participant.score_first import v9_service
            with v9_service.actor_service(run, entry, root/'output'):
                simulate(root, run, cmd, args.image)
        else:
            simulate(root, run, cmd, args.image)
    finally:
        if mode and (run/'resources.json').exists():
            from participant.score_first.publish import publish
            try:
                row = publish(run, prepare_only=True) if args.prepare_only else publish(run)
                print(json.dumps(row, ensure_ascii=False), flush=True)
            except Exception:
                flag = ' --prepare-only' if args.prepare_only else ''
                print(f'Publication pending. Retry only python -m participant.score_first.publish {run}{flag}',
                      flush=True)
                raise


def simulate(root, run, cmd, image):
    start = time.monotonic()
    with (run/'sim.log').open('x') as log, (run/'gpu.csv').open('x') as gpu:
        proc = subprocess.Popen(['stdbuf', '-oL', 'nvidia-smi', '--query-gpu=timestamp,memory.used',
                                 '--format=csv,noheader,nounits', '-l', '1'], stdout=gpu)
        try:
            subprocess.run(cmd, cwd=root, env=dict(os.environ, PHYRC_IMAGE=image),
                           check=True, stdout=log, stderr=subprocess.STDOUT)
        finally:
            proc.terminate()
            proc.wait()
            wall = time.monotonic()-start
            peak = max((int(line.split(',')[-1]) for line in (run/'gpu.csv').read_text().splitlines()
                        if line.split(',')[-1].strip().isdigit()), default=None)
            resources = dict(wall_s=wall, gpu_peak_mib=peak)
            if '--record-rgbd' in cmd:
                resources['finished_kst'] = datetime.now(ZoneInfo('Asia/Seoul')).isoformat()
            (run/'resources.json').write_text(json.dumps(resources))
    report = analyze(run)
    (run/'quantitative.json').write_text(json.dumps(report, indent=2, allow_nan=False))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
