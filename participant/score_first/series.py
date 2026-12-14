"""Continue the CP3 sleeve comparison from two measured development runs.

No training, holdout evaluation or submission. Choose an experiment only after
the preceding run has closed. Each policy is a standalone, fixed local bundle.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import fcntl
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile
from zoneinfo import ZoneInfo

import numpy as np

from participant.score_first import pilot
from participant.score_first.check_zip import digest, read
from participant.score_first.policy import world


def eligible(row, phase):
    return (row['pickup'] and row['lift_s'] >= 3 and row['max_tilt_deg'] < 45
            and phase in row['phases'])


def choose(rows):
    """At most one execution per development seed / variant. Never tune on holdouts."""
    base, *other = pilot.DEV_SEEDS
    v3 = rows[base, 3]
    if not v3['sleeve'] and eligible(v3, 'draw'):
        if (base, 4) not in rows:
            return base, 4
        v4 = rows[base, 4]
        if not v4['sleeve'] and eligible(v4, 'lead') and (base, 5) not in rows:
            return base, 5

    # Test the best scoring approach first. Prefer the simpler path on
    # ties if it reached the hands without toppling. Keep v2 as fallback.
    versions = [v for v in (3, 4, 5) if (base, v) in rows and
                (eligible(rows[base, v], 'draw') or rows[base, v]['sleeve'])]
    if not versions:
        versions = [2]
    versions.sort(key=lambda v: -rows[base, v]['points'])
    primary = versions[0]
    for seed in other:
        if (seed, primary) not in rows:
            return seed, primary
    # Only compare paths on another start if the common prefix actually
    # reached the point of divergence. Do not replay an upstream failure.
    for seed in other:
        observed = [row for (s, _), row in rows.items() if s == seed]
        if any(row['sleeve'] for row in observed):
            continue
        for version in versions[1:]:
            if (seed, version) in rows:
                continue
            phase = 'guide' if 5 in (primary, version) else 'draw'
            if eligible(rows[seed, primary], phase):
                return seed, version
    return None


def fingerprint(directory):
    archive = directory.with_suffix('.zip')
    with ZipFile(archive) as z:
        expected = {n: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()}
    actual = {str(p.relative_to(directory)): digest(p) for p in directory.rglob('*')
              if p.is_file() and '__pycache__' not in p.parts}
    if not actual or actual != expected:
        raise ValueError(f'Changed pilot bundle {directory.name}')
    return dict(zip_sha256=digest(archive), files=actual)


def measure(run, seed, bundle):
    launch = read(run/'launch.json')
    data = pilot.analyze(run)
    allowed = pilot.V9_STEPS if re.fullmatch(r'v9-[0-9]{2,}', launch.get('version', '')) else (1200,)
    if (not data['valid'] or read(run/'quantitative.json') != data or
            launch['run'] != run.name or launch['purpose'] != 'development' or
            launch['seed'] != seed or launch['steps'] not in allowed or
            launch['files'] != bundle['files']):
        raise ValueError(f'Inconsistent result {run.name}')
    phases = {label: int(step) for step, label in re.findall(
        r'Transfer step=(\d+) phase=(\w+)', (run/'sim.log').read_text(errors='replace'))}
    with np.load(run/'result/actions.npz', allow_pickle=False) as trace:
        b = trace['base_pose_world'].astype(float)
        g = trace['grasp_pose_base'].astype(float)
    if b.shape != (launch['steps']+1, 2, 7) or g.shape != b.shape or not np.isfinite([b, g]).all():
        raise ValueError('Incomplete robot pose trace')
    tilt = np.degrees(np.arccos(np.clip(1-2*np.sum(b[:, :, 4:6]**2, axis=2), -1., 1.)))
    widths = []
    if 'present' in phases:
        for t in range(phases['present']-1, phases.get('guide', len(b))):
            jaws = [world(jaw[:3], base) for jaw, base in zip(g[t], b[t])]
            widths.append(float(np.linalg.norm((jaws[1]-jaws[0])[:2])))
    items = data['score_items']
    return dict(run=run.name, seed=seed, started_kst=launch['started_kst'],
                result_sha256=data['result_sha256'], zip_sha256=bundle['zip_sha256'],
                points=data['raw_points'], success=data['success'], status=data['score_status'],
                pickup=items['pickup']['achieved'], sleeve=items['first_sleeve']['achieved'],
                hold_s=data['simultaneous_hold']['longest_s'], lift_s=data['simultaneous_lift']['longest_s'],
                phases=phases, min_turn_width_m=min(widths, default=None), max_tilt_deg=float(tilt.max()),
                inference_s=data['inference_total_s'], **read(run/'resources.json'))


def verify_review(run, folder):
    with (folder/(run.name+'.review.log')).open('a') as log:
        status = subprocess.run([sys.executable, '-m', 'participant.score_first.review', str(run)],
                                stdout=log, stderr=subprocess.STDOUT)
    if status.returncode:
        print('Review pending', run.name, log.name, flush=True)
        return False
    print('Reviewed', run.name, read(run/'independent.json')['decision']['verdict'], flush=True)
    return True


def run_one(folder, directory, seed):
    log = folder/f'{directory.name}-s{seed}.log'
    if not log.exists():
        if any(line.startswith('phyrc-') for line in subprocess.check_output(
                ['docker', 'ps', '--format', '{{.Image}}'], text=True).splitlines()):
            raise RuntimeError('Another simulation is running')
        command = [sys.executable, '-m', 'participant.score_first.pilot',
                   '--candidate', str(directory), '--seed', str(seed), '--steps', '1200']
        print(datetime.now(ZoneInfo('Asia/Seoul')).isoformat(), *command, flush=True)
        with log.open('x') as stream:
            subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, check=True)
    # On restart, read the existing result instead of starting a duplicate.
    paths = [Path(x) for x in log.read_text().splitlines() if x.startswith('/')]
    run, = [p for p in paths if p.parent == pilot.SECONDARY/'output/score-first'
            and re.fullmatch(f'dev{seed}_[0-9a-f]{{12}}', p.name)]
    return run


def series(args):
    folder = args.record.resolve()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    dirs = {v: args.candidates.resolve()/f'direct-v{v}' for v in range(2, 6)}
    pins = {str(v): fingerprint(d) for v, d in dirs.items()}
    manifest = folder/'bundles.json'
    if not manifest.exists():
        with manifest.open('x') as f:
            json.dump(pins, f, indent=2)
    if pins != read(manifest):
        raise ValueError('Bundles changed since the beginning of this comparison')

    def result(run, seed, version):
        entry = measure(run, seed, pins[str(version)])
        path = folder/f'direct-v{version}-s{seed}.json'
        if not path.exists():
            with path.open('x') as f:
                json.dump(entry, f, indent=2, allow_nan=False)
        if read(path) != entry:
            raise ValueError('Recorded evidence changed')
        print(version, json.dumps(entry), flush=True)
        return entry

    with args.lock.open('a') as lock, ThreadPoolExecutor(max_workers=1) as pool:
        # The current pilot retains its own GPU lock until completely finished.
        fcntl.flock(lock, fcntl.LOCK_EX)
        rows = {(42, 2): result(args.v2_run, 42, 2), (42, 3): result(args.v3_run, 42, 3)}
        # v2 already has an independent review. Keep that original evidence.
        reviews = [pool.submit(verify_review, args.v3_run, folder)]
        while (job := choose(rows)) is not None:
            if (folder/'STOP').exists():
                print('Paused between pilots', job, flush=True)
                break
            seed, v = job
            if fingerprint(dirs[v]) != pins[str(v)]:
                raise ValueError('Bundle changed before launch')
            run = run_one(folder, dirs[v], seed)
            rows[job] = result(run, seed, v)
            reviews.append(pool.submit(verify_review, run, folder))
        pending = sum(not task.result() for task in reviews)
        print('Development pilots', len(rows), 'pending reviews', pending, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('record', 'lock', 'v2-run', 'v3-run', 'candidates'):
        parser.add_argument('--'+flag, type=Path, required=True)
    series(parser.parse_args())
