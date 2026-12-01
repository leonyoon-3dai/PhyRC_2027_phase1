"""Publish closed Atlas attempts and their verified five-camera media as they become available."""
import argparse
import fcntl
from http.client import HTTPException
import json
from pathlib import Path
import subprocess
import sys
import time

if __package__:
    from . import atlas_gallery as gallery, publish_atlas_gallery as publisher
else:
    import atlas_gallery as gallery
    import publish_atlas_gallery as publisher


ROOT = Path(__file__).resolve().parents[2]
ERRORS = (OSError, ValueError, KeyError, HTTPException, subprocess.SubprocessError, publisher.PublishError)


def completed(state, media):
    snapshot = json.loads(state.read_bytes())
    if snapshot.get('dataset') != 'PhyRC Dressing Atlas' or not isinstance(snapshot.get('completed'), list):
        raise ValueError('Expected a Dressing Atlas state snapshot')
    rows = []
    for row in snapshot['completed']:
        if row.get('status') != 'closed':
            continue
        source = None
        rid = row.get('run_id')
        if row.get('qc') is True and isinstance(rid, str) and gallery.RUN_ID.fullmatch(rid):
            try:
                stat = (media / f'{rid}.mp4').stat()
                source = (stat.st_size, stat.st_mtime_ns)
            except FileNotFoundError:
                pass
        if not gallery.technical_only(row):
            try:
                row = {**row, 'terminal_slot': gallery.terminal.archive_record(state.parent.parent, row)}
            except (OSError, ValueError, KeyError) as error:
                print(f'Gallery terminal slot {rid}: {error}', file=sys.stderr, flush=True)
                row = {**row, 'terminal_slot': None}
        rows.append((row, source))
    return rows


def prepared_video(entry, source, source_stamp, directory):
    """Persist completed encodes across failed uploads, CAS conflicts and restarts."""
    rid = entry['id']
    receipt = directory / (rid + '.json')
    key = [*source_stamp, entry['first'], entry['last']]
    if receipt.is_file():
        saved = json.loads(receipt.read_bytes())
        if key == saved['source']:
            intact = True
            for name, expected in saved['assets'].items():
                if not publisher.ASSET.fullmatch(name) or not name.startswith(rid + '-'):
                    raise ValueError(f'{rid}: invalid staging receipt')
                path = directory / 'media' / name
                if not path.is_file():
                    intact = False
                elif gallery.digest(path) != expected:
                    path.unlink()
                    intact = False
            if intact:
                return saved['fields'], saved['assets']
    assets = {}
    fields = gallery.video_fields(entry, source, directory / 'media', assets)
    gallery.atomic_json(receipt, dict(source=key, fields=fields, assets=assets))
    return fields, assets


def merge_closeout(previous, entry, row):
    if not previous:
        return entry
    result = {**entry, **previous}
    if entry['first'] is not None:
        if previous.get('gif') and (entry['first'], entry['last']) != (previous['first'], previous['last']):
            raise ValueError(f"{entry['id']}: archived transition range differs from closeout")
        result.update(first=entry['first'], last=entry['last'])
    if entry.get('observation'):
        result['observation'] = entry['observation']
    if entry['scoreValid']:
        result.update(scoreValid=True, score=entry['score'])
        if isinstance(entry['success'], bool):
            result['success'] = entry['success']
    if entry['elapsedSeconds'] is not None:
        result['elapsedSeconds'] = entry['elapsedSeconds']
    if row.get('reason'):
        result['end'] = entry['end']
    if row.get('reset_verified') and row.get('actual_seed') is not None and row.get('method') is not None:
        result['start'] = entry['start']
    if entry.get('group_id'):
        for key in gallery.GROUP_FIELDS:
            if key in entry:
                result[key] = entry[key]
        if entry.get('start_mode') == 'checkpoint':
            result.update(start=entry['start'], scoreValid=False, score=None, success=None)
    result.pop('branch_source', None)
    gallery.terminal.merge_fields(result, entry)
    return result


def sync(client, rows, media, directory):
    baseline = publisher.published(client)
    remote, indexed, _ = baseline
    records = indexed.copy()
    assets = dict(remote['assets']) if remote else {}
    verified_assets = set()
    technical_launches = set()
    failed = False
    for row, source_stamp in rows:
        try:
            entry = gallery.validated_summary(row)
            rid = entry['id']
            previous = records.get(rid, {})
            if gallery.technical_only(row):
                if previous and not gallery.retractable_start(previous):
                    raise ValueError(f'{rid}: private startup incident conflicts with published physical evidence')
                if previous:
                    technical_launches.add(rid)
                    del records[rid]
                continue
            # Publish the closeout even when its capture is pending or fails verification.
            records[rid] = merge_closeout(previous, entry, row)
            if not previous.get('gif') and source_stamp is not None:
                fields, new_assets = prepared_video(entry, media / (rid + '.mp4'), source_stamp, directory)
                full_entry = {**records[rid], **fields}
                # Enforce the individual media limits before adding the attempt to
                # the shared transaction, so one invalid capture cannot block peers.
                candidate = gallery.ordered_catalog([full_entry], new_assets)
                publisher.parse_catalog(json.dumps(candidate).encode())
                for name, meta in new_assets.items():
                    if not publisher.media_exists(client, name, meta):
                        publisher.upload_media(client, directory, name, meta)
                    verified_assets.add(name)
                records[rid] = full_entry
                assets.update(new_assets)
        except ERRORS as error:
            failed = True
            print(f"Gallery attempt {row.get('run_id')}: {error}", file=sys.stderr, flush=True)
    catalog = gallery.ordered_catalog(records.values(), assets)
    if catalog != remote and (remote is not None or records):
        body = json.dumps(catalog, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
        publisher.publish_document(client, directory, body, baseline, delta=True,
                                   verified_assets=verified_assets, technical_launches=technical_launches)
    # Only discard local encodes after a confirmed remote commit or matching baseline.
    for file in (directory / 'media').iterdir():
        match = publisher.ASSET.fullmatch(file.name)
        if match and records.get(match[1], {}).get('gif'):
            file.unlink()
    for receipt in directory.glob('atlas-demo*-a*.json'):
        if records.get(receipt.stem, {}).get('gif') and gallery.RUN_ID.fullmatch(receipt.stem):
            receipt.unlink()
    return not failed


def watch(args, client):
    directory = args.output
    (directory / 'media').mkdir(parents=True, exist_ok=True)
    with (directory / '.worker.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        previous = None
        retry_at = 0
        failures = 0
        while True:
            try:
                rows = completed(args.state, args.media_dir)
                if rows != previous or (retry_at and time.monotonic() >= retry_at):
                    previous = rows
                    ok = sync(client, rows, args.media_dir, directory)
                    failures = 0 if ok else failures + 1
                    retry_at = 0 if ok else time.monotonic() + 60
            except ERRORS as error:
                failures += 1
                retry_at = time.monotonic() + min(120, args.interval * 2 ** min(failures, 5))
                print(f'Gallery retry: {error}', file=sys.stderr, flush=True)
            if args.once:
                return 1 if failures else 0
            time.sleep(args.interval)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', type=Path, default=ROOT / 'output/atlas/campaign.json')
    parser.add_argument('--media-dir', type=Path, default=ROOT / 'output/atlas-live/runs')
    parser.add_argument('--output', type=Path, default=ROOT / 'output/atlas-ops/gallery-auto')
    parser.add_argument('--token-file', type=Path, help='File containing the private Site token')
    parser.add_argument('--interval', type=int, default=5)
    parser.add_argument('--once', action='store_true', help='Reconcile once, including existing closed attempts')
    args = parser.parse_args()
    if args.interval < 1:
        parser.error('--interval must be positive')
    try:
        token = args.token_file.read_text().strip() if args.token_file else publisher.credentials(False)
        if not token or not token.isascii() or not all(33 <= ord(c) <= 126 for c in token):
            raise ValueError('Invalid Site credential')
        return watch(args, publisher.Observatory(token))
    except ERRORS as error:
        parser.exit(1, f'Gallery: {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
