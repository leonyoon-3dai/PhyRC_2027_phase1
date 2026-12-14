"""Small paired development follow-up after the v3-v5 sleeve comparison.

The decision here controls only the next fresh run. No evaluation information
is exported to a policy. Holdouts, training, submission checks and uploads
are outside this runner.
"""
import argparse
import fcntl
import json
from pathlib import Path

from participant.score_first import series
from participant.score_first.check_zip import read


PRIMARY = 18207  # Both late and early shifts reached the last target with time left.
MODES = {6: 'center-r1', 7: 'retry-r1'}
CONTINUATION = {8: 'follow-r0'}


def choose(previous, fresh, modes=MODES):
    """One trial per variant. Repeat a scoring gain on the other starts."""
    seeds = series.pilot.DEV_SEEDS
    if any(r['sleeve'] or r['points'] > 5 for r in previous.values()):
        return None
    # Avoid testing the end of a route that was never reached.
    if not series.eligible(previous[PRIMARY, 6 if 8 in modes else 4], 'side'):
        return None
    for version in modes:
        if (PRIMARY, version) not in fresh:
            return PRIMARY, version
        first = fresh[PRIMARY, version]
        if not series.eligible(first, 'right_pull' if version == 8 else 'lead'):
            return None
        if first['sleeve'] or first['points'] > 5:
            for seed in seeds:
                if ((seed, version) not in fresh
                        and (version == 8 or series.eligible(previous[seed, 4], 'lead'))):
                    return seed, version
            return None
    return None


def preserve(path, row):
    if not path.exists():
        with path.open('x') as out:
            json.dump(row, out, indent=2, allow_nan=False)
    if read(path) != row:
        raise ValueError(f'Conflicting record: {path.name}')


def prior_rows(folder, *, continuation=False):
    pins = read(folder/'bundles.json')
    rows = {}
    for seed in ((PRIMARY,) if continuation else series.pilot.DEV_SEEDS):
        for v in ((6, 7) if continuation else (3, 4, 5)):
            saved = read(folder/f'direct-v{v}-s{seed}.json')
            run = series.pilot.SECONDARY/'output/score-first'/saved['run']
            if series.measure(run, seed, pins[str(v)]) != saved:
                raise ValueError(f'Changed evidence for {run.name}')
            rows[seed, v] = saved
    return rows


def compare(previous, record, candidates, lock, *, continuation=False):
    record.mkdir(mode=0o700, parents=True, exist_ok=True)
    modes = CONTINUATION if continuation else MODES
    dirs = {v: candidates/f'direct-v{v}' for v in modes}
    with lock.open('a') as fd:
        # Wait on the same exclusive lock as the first series, including reviews.
        fcntl.flock(fd, fcntl.LOCK_EX)
        if any((d/'STOP').exists() for d in (previous, record)):
            return
        before = prior_rows(previous, continuation=continuation)
        pins = {str(v): series.fingerprint(d) for v, d in dirs.items()}
        for version, d in dirs.items():
            if ((d/'entry.txt').read_text().strip() != modes[version]
                    or set(pins[str(version)]['files']) !=
                    {'policy.py', 'entry.txt', 'hands.py', 'pickup.py'}):
                raise ValueError(f'Incorrect development bundle: {d.name}')
        preserve(record/'bundles.json', pins)
        fresh = {}
        while (job := choose(before, fresh, modes)) is not None:
            if any((d/'STOP').exists() for d in (previous, record)):
                return
            seed, version = job
            candidate, pin = dirs[version], pins[str(version)]
            if series.fingerprint(candidate) != pin:
                raise ValueError('Development bundle changed')
            saved = record/f'{candidate.name}-s{seed}.json'
            if saved.exists() and not saved.with_suffix('.log').is_file():
                raise ValueError(f'Missing launch history for {saved.name}')
            run = series.run_one(record, candidate, seed)
            row = series.measure(run, seed, pin)
            preserve(saved, row)
            fresh[job] = row
            print(version, json.dumps(row), flush=True)
            if not series.verify_review(run, record):
                print('Review pending', run.name, flush=True)
            else:
                receipt = read(run/'independent.json')
                if (receipt['result_sha256'] != row['result_sha256']
                        or receipt['run'] != run.name):
                    raise ValueError('Inconsistent independent review')
        print('Additional development runs', len(fresh), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('previous', 'record', 'candidates', 'lock'):
        parser.add_argument('--'+name, required=True, type=Path)
    parser.add_argument('--continuation', action='store_true',
                        help='Try v8 using the v6/v7 results as the previous series.')
    args = parser.parse_args()
    compare(args.previous.resolve(), args.record.resolve(), args.candidates.resolve(), args.lock.resolve(),
            continuation=args.continuation)
