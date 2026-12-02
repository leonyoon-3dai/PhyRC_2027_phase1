#!/usr/bin/env python3
"""Overlay manifest-verified Atlas source from one private immutable snapshot."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tempfile

from huggingface_hub import HfApi, hf_hub_download


REPO = 'leonayoon/phyrc-dressing-atlas'
PUBLIC_HEAD = 'edd2928da086caba47360c78375d5920deaf6551'
SNAPSHOT_BASE = '21e3f8c256144cba65fbcd9dda56c94e23600a0e'
COMMIT = re.compile(r'[0-9a-f]{40}')
DIGEST = re.compile(r'[0-9a-f]{64}')
SOURCE = re.compile(
    r'(?:README(?:\.ko)?\.md|AGENTS\.md|participant/(?:collection|ops|observatory)/[\w./-]+'
    r'|scripts/[\w-]+\.py|docs/(?:active|gallery)/[\w./-]+'
    r'|docs/assets/(?:mobile-observatory-menu|atlas-1130-review)\.svg|tools/[\w.-]+'
    r'|tests/test_(?:dressing_atlas|autonomous|atlas_[\w]+|replay_checkpoints|preserve_collection)\.py'
    r'|config/[\w.-]+|\.gitignore|run\.sh)')
TEXT = frozenset(('.md','.py','.json','.sh','.js','.mjs','.html','.css','.txt','.service','.timer','.svg'))
ROUTE_IMAGE = 'docs/active/atlas-official-route-1130.jpg'
BLOCKED = frozenset(('auth.json','token','stored_tokens','identity','credentials.json'))


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args]).strip()


def check_checkout(root, commit):
    if os.fsdecode(git(root, 'rev-parse', '--show-toplevel')) != str(root):
        raise ValueError('Use the root of the dedicated public checkout')
    if git(root, 'rev-parse', 'HEAD').decode() != commit:
        raise ValueError(f'Expected public HEAD {commit}')
    if git(root, 'status', '--porcelain=v1', '--untracked-files=all', '-z'):
        raise ValueError('Checkout has local changes; use a clean public checkout')


def source_path(name):
    relative = name.removeprefix('source/')
    path = PurePosixPath(relative)
    if (path.as_posix() != relative or path.is_absolute()
            or relative != '.gitignore' and any(part.startswith('.') or part in BLOCKED for part in path.parts)
            or relative != ROUTE_IMAGE and (not SOURCE.fullmatch(relative)
                or path.suffix not in TEXT and relative != '.gitignore')):
        raise ValueError(f'Unsupported source member: {name}')
    return path


def download(name, revision):
    return Path(hf_hub_download(REPO, name, repo_type='dataset', revision=revision))


def install(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
        staged = Path(stream.name)
    try:
        shutil.copy2(source, staged)
        staged.replace(destination)
    finally:
        staged.unlink(missing_ok=True)


def overlay(root, revision, commit=PUBLIC_HEAD, *, check_only=False):
    if not COMMIT.fullmatch(revision) or not COMMIT.fullmatch(commit):
        raise ValueError('Use full immutable 40-character revision and commit hashes')
    root = Path(root).resolve(strict=True)
    check_checkout(root, commit)
    tracked = {os.fsdecode(path) for path in git(root, 'ls-files', '-z').split(b'\0') if path}
    info = HfApi().dataset_info(REPO, revision=revision, expand=['private','sha'])
    if info.private is not True or info.sha != revision:
        raise ValueError('Expected the requested immutable private Atlas revision')
    manifest_path = download('snapshot.json', revision)
    manifest = json.loads(manifest_path.read_bytes())
    if manifest.get('schema') != 'phyrc-atlas-snapshot-v1' or manifest.get('base_commit') != SNAPSHOT_BASE:
        raise ValueError('Unexpected Atlas snapshot schema or baseline')
    with tempfile.TemporaryDirectory(prefix='atlas-source-') as directory:
        stage = Path(directory)
        pending = {}
        source_count = 0
        for name, entry in sorted(manifest['files'].items()):
            if not name.startswith('source/'):
                continue
            relative = source_path(name)
            target = root / relative
            if target.resolve() != target or target.exists() and not target.is_file():
                raise ValueError(f'Unsafe source destination: {relative}')
            if target.exists() and relative.as_posix() not in tracked:
                raise ValueError(f'Existing untracked source destination: {relative}')
            size, digest, mode = (entry[key] for key in ('bytes','sha256','mode'))
            if (type(size) is not int or size < 0 or not DIGEST.fullmatch(digest)
                    or type(mode) is not int or not 0 <= mode <= 0o777):
                raise ValueError(f'Invalid manifest evidence for {name}')
            blob = download(name, revision)
            staged = stage / 'snapshot' / relative
            staged.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(blob, staged)
            if staged.stat().st_size != size or sha256(staged) != digest:
                raise ValueError(f'Source checksum or size mismatch: {name}')
            staged.chmod(mode)
            source_count += 1
            if target.exists() and sha256(target) == digest and target.stat().st_mode & 0o777 == mode:
                continue
            pending[target] = (staged, stage / 'original' / relative if target.exists() else None)
        if not source_count:
            raise ValueError('Snapshot contains no source files')
        check_checkout(root, commit)
        if not check_only:
            for target, (_, original) in pending.items():
                if original:
                    original.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, original)
            check_checkout(root, commit)
            installed = []
            try:
                for target, (staged, original) in pending.items():
                    if target.resolve() != target or target.exists() != bool(original) or (
                            original and (not target.is_file() or sha256(target) != sha256(original))):
                        raise ValueError(f'Source destination changed before installation: {target.relative_to(root)}')
                    install(staged, target)
                    installed.append((target, original))
            except BaseException:
                for target, original in reversed(installed):
                    if original:
                        install(original, target)
                    else:
                        target.unlink()
                raise
    return {'revision':revision, 'public_commit':commit, 'manifest_sha256':sha256(manifest_path),
            'source_files':source_count, 'changed_files':len(pending), 'applied':not check_only}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', type=Path, default=Path.cwd())
    parser.add_argument('--revision', required=True)
    parser.add_argument('--public-commit', default=PUBLIC_HEAD)
    parser.add_argument('--check', action='store_true', help='Verify the complete overlay without modifying checkout files')
    args = parser.parse_args()
    print(json.dumps(overlay(args.checkout, args.revision, args.public_commit, check_only=args.check), sort_keys=True))
