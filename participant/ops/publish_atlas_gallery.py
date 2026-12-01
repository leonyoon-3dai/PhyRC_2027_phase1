"""Publish or verify a prepared gallery in the private PhyRC Observatory.

Usage: python participant/ops/publish_atlas_gallery.py GALLERY_DIR [--fetch-catalog | --verify]
On a clean server, run --fetch-catalog first, append new runs with atlas_gallery.py,
then publish from the same directory. Only the catalog is downloaded when seeding.
Read ATLAS_SITE_TOKEN from the environment, a terminal prompt, or JSON via
--credentials-stdin. The directory contains catalog.json and media/*.gif|jpg.
Previously published media files may be omitted from the local directory.
"""
import argparse
import getpass
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, HTTPRedirectHandler, Request

if __package__:
    from .atlas_gallery import retractable_start, terminal
else:
    from atlas_gallery import retractable_start, terminal

ORIGIN = 'https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site'
CATALOG = '/gallery/catalog.json'
MEDIA = '/gallery/media/'
MAX_CATALOG = 2 * 1024**2
MAX_SIZE = {'gif': 96 * 1024**2, 'jpg': 8 * 1024**2}
RUN = re.compile(r'atlas-demo([0-9]{4,})-a([0-9]{2,})')
ASSET = re.compile(r'(atlas-demo[0-9]{4,}-a[0-9]{2,})-([0-9a-f]{16})\.(gif|jpg)')


class PublishError(Exception):
    pass


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Observatory:
    def __init__(self, token):
        self.token = token
        self.write_key = hmac.new(token.encode(), b'phyrc-atlas-gallery/publish/v1', hashlib.sha256).hexdigest()
        self.opener = build_opener(NoRedirects())

    def request(self, method, path, *, body=None, headers=None):
        if path != CATALOG and not (path.startswith(MEDIA) and ASSET.fullmatch(path[len(MEDIA):])):
            raise PublishError('Invalid gallery path')
        request_headers = dict(headers or {})
        request_headers['OAI-Sites-Authorization'] = 'Bearer ' + self.token
        if method == 'PUT':
            request_headers['X-Atlas-Gallery-Write-Key'] = self.write_key
            request_headers['X-Atlas-Gallery-Publish'] = '1'
        request = Request(ORIGIN + path, data=body, headers=request_headers, method=method)
        try:
            return self.opener.open(request, timeout=120)
        except HTTPError as error:
            return error


def parse_catalog(body):
    if len(body) > MAX_CATALOG:
        raise PublishError('Catalog exceeds 2 MiB')
    doc = json.loads(body)
    if not isinstance(doc, dict) or doc.get('schema') != 1 or not isinstance(doc.get('demos'), list):
        raise PublishError('Expected gallery schema 1 and a demos list')
    assets = doc.get('assets')
    if not isinstance(assets, dict):
        raise PublishError('Missing catalog assets object')
    for name, entry in assets.items():
        match = ASSET.fullmatch(name)
        if not match or not isinstance(entry, dict):
            raise PublishError('Invalid gallery asset entry')
        sha, size = entry.get('sha256'), entry.get('size')
        if not isinstance(sha, str) or not re.fullmatch('[0-9a-f]{64}', sha) or sha[:16] != match[2]:
            raise PublishError(f'Invalid asset checksum for {name}')
        if type(size) is not int or not 0 < size <= MAX_SIZE[match[3]]:
            raise PublishError(f'Invalid asset size for {name}')
    runs, numbers, refs = {}, set(), set()
    for demo in doc['demos']:
        if not isinstance(demo, dict):
            raise PublishError('Invalid demo')
        number, attempts = demo.get('number'), demo.get('attempts')
        if type(number) is not int or number < 1 or number in numbers or not isinstance(attempts, list) or not attempts:
            raise PublishError('Invalid or duplicate demo number, or missing attempts list')
        numbers.add(number)
        for attempt in attempts:
            rid = attempt.get('id') if isinstance(attempt, dict) else None
            match = RUN.fullmatch(rid) if isinstance(rid, str) else None
            if not match or int(match[1]) != number or int(match[2]) < 1 or rid in runs:
                raise PublishError(f'Invalid or duplicate attempt in demo {number}')
            if 'terminal_slot' in attempt:
                slot = attempt['terminal_slot']
                if not isinstance(slot, dict) or slot != terminal.compact(slot, attempt.get('last')):
                    raise PublishError(f'Invalid public terminal slot in {rid}')
            if 'end_source_promoted' in attempt and type(attempt['end_source_promoted']) is not bool:
                raise PublishError(f'Invalid source promotion in {rid}')
            runs[rid] = attempt
            for field, ext in [('gif', 'gif'), ('poster', 'jpg')]:
                path = attempt.get(field)
                if path is None or path == '':
                    continue
                if not isinstance(path, str) or not path.startswith('media/'):
                    raise PublishError(f'Invalid {field} in {rid}')
                name = path[6:]
                asset = ASSET.fullmatch(name)
                if not asset or asset[1] != rid or asset[3] != ext or name not in assets:
                    raise PublishError(f'Invalid {field} reference in {rid}')
                refs.add(name)
    if refs != assets.keys():
        raise PublishError('Catalog declares unreferenced media')
    return doc, runs


def require_status(response, expected, step):
    if response.status not in expected:
        raise PublishError(f'{step} returned HTTP {response.status}')


def published(client):
    with client.request('GET', CATALOG) as response:
        if response.status == 404:
            return None, {}, None
        require_status(response, {200}, 'Read catalog')
        etag = response.headers.get('ETag')
        if not etag or not re.fullmatch(r'"[^"\r\n]+"', etag):
            raise PublishError('Published catalog has no strong ETag')
        doc, runs = parse_catalog(response.read(MAX_CATALOG + 1))
        return doc, runs, etag


def media_exists(client, name, entry):
    with client.request('HEAD', MEDIA + name) as response:
        if response.status == 404:
            return False
        require_status(response, {200}, 'Check ' + name)
        if (response.headers.get('X-Atlas-SHA256') != entry['sha256']
                or response.headers.get('Content-Length') != str(entry['size'])):
            raise PublishError(f'Remote checksum or size mismatch for {name}')
        return True


def upload_media(client, directory, name, entry):
    file = directory / 'media' / name
    with file.open('rb') as data:
        if os.fstat(data.fileno()).st_size != entry['size'] or hashlib.file_digest(data, 'sha256').hexdigest() != entry['sha256']:
            raise PublishError(f'Local checksum or size mismatch for {name}')
        data.seek(0)
        headers = {'If-None-Match': '*', 'Content-Length': str(entry['size']),
                   'Content-Type': 'image/gif' if name.endswith('.gif') else 'image/jpeg',
                   'X-Atlas-SHA256': entry['sha256']}
        with client.request('PUT', MEDIA + name, body=data, headers=headers) as response:
            require_status(response, {201, 412}, 'Upload ' + name)
    if not media_exists(client, name, entry):
        raise PublishError(f'Uploaded object is missing: {name}')


def publish(client, directory, *, verify=False):
    with (directory / 'catalog.json').open('rb') as file:
        body = file.read(MAX_CATALOG + 1)
    publish_document(client, directory, body, published(client), verify=verify)


def publish_document(client, directory, body, baseline, *, verify=False, delta=False, verified_assets=(), technical_launches=()):
    local, runs = parse_catalog(body)
    remote, old_runs, etag = baseline
    if verify and local != remote:
        raise PublishError('Published catalog differs from the local catalog')
    for rid, old in old_runs.items():
        if rid not in runs and rid in technical_launches and retractable_start(old):
            continue
        if rid not in runs or any(old.get(k) and not runs[rid].get(k) for k in ('gif', 'poster')):
            raise PublishError(f'Catalog would remove a published attempt or its media: {rid}')
        if ((old.get('terminal_slot') or {}).get('saved') and old['terminal_slot'] != runs[rid].get('terminal_slot')
                or old.get('end_source_promoted') and not runs[rid].get('end_source_promoted')):
            raise PublishError(f'Catalog would replace a published terminal slot or source promotion: {rid}')
    for name, entry in local['assets'].items():
        # The immutable assets of the baseline were checked by the Site before its
        # CAS commit. The Site checks all references again on each new catalog PUT.
        if delta and not verify:
            if name in verified_assets or (remote and remote['assets'].get(name) == entry):
                continue
        if media_exists(client, name, entry):
            continue
        if verify:
            raise PublishError(f'Missing remote object: {name}')
        upload_media(client, directory, name, entry)
    if local != remote:
        headers = {'Content-Type': 'application/json', 'Content-Length': str(len(body))}
        if technical_launches:
            headers['X-Atlas-Technical-Launches'] = ','.join(sorted(technical_launches))
        headers.update({'If-Match': etag} if remote is not None else {'If-None-Match': '*'})
        with client.request('PUT', CATALOG, body=body, headers=headers) as response:
            if response.status == 412:
                raise PublishError('Catalog changed concurrently. Refresh it and merge the new records before retrying.')
            require_status(response, {201}, 'Publish catalog')
    # Confirm the same version is readable after all media checks, including on an idempotent retry.
    confirmed, _, _ = published(client)
    if confirmed != local:
        raise PublishError('Published catalog changed during verification. Refresh it before retrying.')
    print(f'Verified {len(runs)} attempts and {len(local["assets"])} media objects.', flush=True)


def fetch_catalog(client, directory):
    remote, runs, _ = published(client)
    if remote is None:
        remote = {'schema': 1, 'demos': [], 'assets': {}}
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / 'catalog.json'
    # A hard link installs the complete file atomically and cannot overwrite a concurrent edit.
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=directory, prefix='.catalog-') as temp:
        json.dump(remote, temp, ensure_ascii=False, separators=(',', ':'))
        temp.flush()
        os.fsync(temp.fileno())
        try:
            os.link(temp.name, dest)
        except FileExistsError:
            try:
                with dest.open('rb') as current:
                    local, _ = parse_catalog(current.read(MAX_CATALOG + 1))
            except (ValueError, PublishError) as error:
                raise PublishError('Existing local catalog is invalid. Use a new output directory.') from error
            if local != remote:
                raise PublishError('Existing local catalog differs. Use a new output directory.')
    print(f'Prepared {dest} with {len(runs)} published attempts.')


def credentials(from_stdin):
    if from_stdin:
        values = json.load(sys.stdin)
        token = values.get('ATLAS_SITE_TOKEN') if isinstance(values, dict) else None
    else:
        token = os.environ.get('ATLAS_SITE_TOKEN')
        if not token and sys.stdin.isatty():
            token = getpass.getpass('Owner Site token: ')
    if not isinstance(token, str) or not token or not token.isascii() or not all(33 <= ord(c) <= 126 for c in token):
        raise PublishError('Supply ATLAS_SITE_TOKEN through the environment, JSON stdin, or the terminal prompt')
    return token


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, help='Prepared directory containing catalog.json and media/')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--fetch-catalog', action='store_true', help='Seed a fresh local directory with only the published catalog')
    mode.add_argument('--verify', action='store_true', help='Only read the published catalog and verify asset checksums and lengths')
    parser.add_argument('--credentials-stdin', action='store_true', help='Read {"ATLAS_SITE_TOKEN":"..."} from stdin')
    args = parser.parse_args()
    try:
        client = Observatory(credentials(args.credentials_stdin))
        if args.fetch_catalog:
            fetch_catalog(client, args.directory)
        else:
            publish(client, args.directory, verify=args.verify)
    except (OSError, URLError, ValueError, PublishError) as error:
        parser.exit(1, f'Gallery: {error}\n')


if __name__ == '__main__':
    main()
