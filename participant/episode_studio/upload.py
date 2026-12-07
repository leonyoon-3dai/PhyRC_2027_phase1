"""Publish explicitly saved Episode Studio captures to their private HF dataset."""

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import signal
import stat
import tarfile
import tempfile
from threading import Event

from huggingface_hub import CommitOperationAdd, HfApi, hf_hub_download
from huggingface_hub.errors import HfHubHTTPError

from participant.ops.manual_episodes import DEFAULT_ROOT, IDENTITY, RAW_FILES


REPO = 'leonayoon/phyrc-interactive-episodes-v1'
BRANCH = 'main'
RECEIPT_SCHEMA = f'{IDENTITY}-upload'
EPISODE_ID = re.compile(r'episode-[0-9a-f]{32}')
REVISION = re.compile(r'[0-9a-f]{40}')
SHA256 = re.compile(r'[0-9a-f]{64}')
RAW_MEMBERS = tuple(f'raw/{name}' for name in RAW_FILES)


class UploadError(ValueError):
    """An upload validation failure with a message safe for the worker log."""


@contextmanager
def regular_file(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise UploadError('A saved episode member is not a regular file.')
        yield stream


def read_member(path):
    with regular_file(path) as stream:
        return stream.read()


def validate_manifest(folder, encoded):
    manifest = json.loads(encoded)
    if not isinstance(manifest, dict):
        raise UploadError('A saved episode has an invalid manifest.')
    files = manifest.get('files')
    if (manifest.get('schema') != IDENTITY or manifest.get('episode_id') != folder.name
            or manifest.get('operator_source') != 'human' or type(manifest.get('transitions')) is not int
            or manifest['transitions'] < 1 or not isinstance(files, dict) or set(files) != set(RAW_MEMBERS)):
        raise UploadError('The manifest does not identify a complete saved human-operated episode.')
    for entry in files.values():
        if (not isinstance(entry, dict) or set(entry) != {'bytes', 'sha256'}
                or type(entry['bytes']) is not int or entry['bytes'] < 1 or not is_sha(entry['sha256'], SHA256)):
            raise UploadError('A saved raw member has invalid manifest size or checksum.')
    return manifest


def is_sha(value, pattern):
    return isinstance(value, str) and bool(pattern.fullmatch(value))


def fingerprint(path):
    with regular_file(path) as stream:
        return (os.fstat(stream.fileno()).st_size, hashlib.file_digest(stream, 'sha256').hexdigest())


def git_blob_id(path, size):
    prefix = f'blob {size}\0'.encode('ascii')
    with regular_file(path) as stream:
        return hashlib.file_digest(stream, lambda: hashlib.sha1(prefix, usedforsecurity=False)).hexdigest()


class DigestReader:
    def __init__(self, stream):
        self.stream = stream
        self.digest = hashlib.sha256()

    def read(self, size):
        data = self.stream.read(size)
        self.digest.update(data)
        return data


def tar_member(name, size):
    info = tarfile.TarInfo(name)
    info.size = size
    info.mode = 0o600
    return info


def write_archive(folder, encoded, target):
    """Write a deterministic tar from the exact saved manifest and four raw files."""
    raw = folder / 'raw'
    if (folder.is_symlink() or raw.is_symlink() or not raw.is_dir()
            or {entry.name for entry in folder.iterdir()} != {'episode.json', 'raw'}
            or {entry.name for entry in raw.iterdir()} != set(RAW_FILES)):
        raise UploadError('A saved episode must contain exactly the manifest and the four declared raw files.')
    manifest = validate_manifest(folder, encoded)
    capture_bytes = read_member(raw / 'capture.json')
    capture = json.loads(capture_bytes)
    if (not isinstance(capture, dict) or capture.get('complete') is not True
            or capture.get('termination_reason') != 'operator_finished' or capture.get('steps') != manifest['transitions']
            or not isinstance(capture.get('files'), dict)
            or any(capture['files'].get(name) != manifest['files'][f'raw/{name}']['sha256']
                   for name in ('policy.hdf5', 'audit.hdf5'))):
        raise UploadError('The native capture does not confirm an explicitly finished episode.')
    # Long RGB-D recordings can exceed the 8 GiB limit of a USTAR member.
    with tarfile.open(target, 'w', format=tarfile.PAX_FORMAT) as archive:
        archive.addfile(tar_member('episode.json', len(encoded)), io.BytesIO(encoded))
        for name in RAW_MEMBERS:
            expected = manifest['files'][name]
            size = expected['bytes']
            with (io.BytesIO(capture_bytes) if name == 'raw/capture.json' else regular_file(folder / name)) as stream:
                source_size = len(capture_bytes) if name == 'raw/capture.json' else os.fstat(stream.fileno()).st_size
                if source_size != size:
                    raise UploadError('A saved raw member differs from its manifest size.')
                reader = DigestReader(stream)
                archive.addfile(tar_member(name, size), reader)
                if reader.digest.hexdigest() != expected['sha256'] or stream.read(1):
                    raise UploadError('A saved raw member differs from its manifest checksum.')


class EpisodeUploader:
    def __init__(self, root=DEFAULT_ROOT, *, api=None, download=hf_hub_download):
        self.root = Path(root).resolve()
        self.saved = self.root / 'saved'
        self.uploaded = self.root / 'uploaded'
        self.api = api if api is not None else HfApi()
        self.download = download

    def revision(self, ref):
        info = self.api.repo_info(REPO, repo_type='dataset', revision=ref)
        if info.private is not True or not is_sha(info.sha, REVISION):
            raise UploadError('The Episode Studio upload target must be private and have a valid revision.')
        return info.sha

    def readback(self, prefix, revision, encoded, tar_path, archive, temporary):
        if self.revision(revision) != revision:
            raise UploadError('The Hub did not return the requested immutable dataset revision.')
        remote_manifest = Path(self.download(REPO, f'{prefix}/episode.json', repo_type='dataset', revision=revision,
                                             local_dir=temporary / 'readback', force_download=True))
        if read_member(remote_manifest) != encoded:
            raise UploadError('The private Hub manifest differs from the saved episode.')

        archive_name = f'{prefix}/raw.tar'
        entries = self.api.get_paths_info(REPO, archive_name, repo_type='dataset', revision=revision)
        remote = next((entry for entry in entries if entry.path == archive_name), None)
        size, sha256 = archive
        if remote is not None and isinstance(getattr(remote, 'size', None), int):
            if remote.size != size:
                raise UploadError('The private Hub archive size differs from the saved episode.')
            lfs = getattr(remote, 'lfs', None)
            lfs_sha = getattr(lfs, 'sha256', None)
            if is_sha(lfs_sha, SHA256):
                if lfs_sha != sha256:
                    raise UploadError('The private Hub archive SHA-256 differs from the saved episode.')
                return
            blob = getattr(remote, 'blob_id', None)
            if lfs is None and is_sha(blob, REVISION):
                if blob != git_blob_id(tar_path, size):
                    raise UploadError('The private Hub archive Git blob differs from the saved episode.')
                return
        downloaded = Path(self.download(REPO, archive_name, repo_type='dataset', revision=revision,
                                        local_dir=temporary / 'readback', force_download=True))
        if fingerprint(downloaded) != archive:
            raise UploadError('The downloaded private Hub archive differs from the saved episode.')

    def publish(self, episode_id, encoded, tar_path, temporary):
        prefix = f'episodes/{episode_id}'
        paths = (f'{prefix}/episode.json', f'{prefix}/raw.tar')
        archive_operation = CommitOperationAdd(path_in_repo=paths[1], path_or_fileobj=tar_path)
        archive = (archive_operation.upload_info.size, archive_operation.upload_info.sha256.hex())
        for attempt in range(3):
            head = self.revision(BRANCH)
            exists = tuple(self.api.file_exists(REPO, name, repo_type='dataset', revision=head) for name in paths)
            if all(exists):
                revision = head
                break
            if any(exists):
                raise UploadError('The private Hub episode already contains an incomplete archive pair.')
            if attempt:
                archive_operation = CommitOperationAdd(path_in_repo=paths[1], path_or_fileobj=tar_path)
            operations = [CommitOperationAdd(path_in_repo=paths[0], path_or_fileobj=encoded),
                          archive_operation]
            try:
                commit = self.api.create_commit(REPO, operations, repo_type='dataset', revision=BRANCH,
                                                parent_commit=head, commit_message=f'Save interactive {episode_id}')
            except HfHubHTTPError as exc:
                if getattr(exc.response, 'status_code', None) not in (409, 412) or attempt == 2:
                    raise
            else:
                revision = commit.oid
                break
        if not is_sha(revision, REVISION):
            raise UploadError('The Hub did not return a valid episode commit SHA.')
        self.readback(prefix, revision, encoded, tar_path, archive, temporary)
        return revision, archive

    def upload(self, folder):
        episode_id = folder.name
        if folder.parent != self.saved or not EPISODE_ID.fullmatch(episode_id) or folder.is_symlink():
            raise UploadError('Only atomically published saved episode directories are eligible.')
        encoded = read_member(folder / 'episode.json')
        manifest_sha = hashlib.sha256(encoded).hexdigest()
        marker = self.uploaded / f'{episode_id}.json'
        if marker.exists() or marker.is_symlink():
            receipt = json.loads(read_member(marker))
            if (not isinstance(receipt, dict) or receipt.get('schema') != RECEIPT_SCHEMA
                    or receipt.get('episode_id') != episode_id or receipt.get('repo') != REPO
                    or receipt.get('manifest_sha256') != manifest_sha or not is_sha(receipt.get('revision'), REVISION)
                    or not is_sha(receipt.get('archive_sha256'), SHA256)
                    or type(receipt.get('archive_bytes')) is not int or receipt['archive_bytes'] < 1):
                raise UploadError('The local upload receipt differs from the saved episode.')
            return False

        with tempfile.TemporaryDirectory(prefix='episode-upload-', dir=self.uploaded) as directory:
            temporary = Path(directory)
            tar_path = temporary / 'raw.tar'
            write_archive(folder, encoded, tar_path)
            revision, archive = self.publish(episode_id, encoded, tar_path, temporary)
            receipt = dict(schema=RECEIPT_SCHEMA, episode_id=episode_id, repo=REPO, revision=revision,
                           manifest_sha256=manifest_sha, archive_bytes=archive[0], archive_sha256=archive[1])
            staged_marker = temporary / marker.name
            with staged_marker.open('x', encoding='utf-8') as stream:
                os.fchmod(stream.fileno(), 0o600)
                json.dump(receipt, stream, sort_keys=True)
                stream.write('\n')
                stream.flush()
                os.fsync(stream.fileno())
            staged_marker.replace(marker)
        return True

    def scan(self):
        if self.saved.is_symlink():
            raise UploadError('The saved episode directory must be a local directory.')
        if not self.saved.is_dir():
            return True
        succeeded = True
        for folder in sorted(self.saved.iterdir()):
            if not EPISODE_ID.fullmatch(folder.name):
                continue
            try:
                if self.upload(folder):
                    print(json.dumps(dict(episode_id=folder.name, upload='verified')), flush=True)
            except (OSError, ValueError, HfHubHTTPError) as exc:
                succeeded = False
                error = str(exc) if isinstance(exc, UploadError) else type(exc).__name__
                print(json.dumps(dict(episode_id=folder.name, upload='pending', error=error)), flush=True)
        return succeeded


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=DEFAULT_ROOT)
    parser.add_argument('--interval', type=float, default=15., help='Seconds between scans')
    parser.add_argument('--once', action='store_true', help='Scan once and exit')
    args = parser.parse_args()
    if not 0 < args.interval <= 3600:
        parser.error('--interval must be positive and at most 3600 seconds')
    uploader = EpisodeUploader(args.root)
    uploader.uploaded.mkdir(mode=0o700, parents=True, exist_ok=True)
    if uploader.uploaded.is_symlink():
        raise SystemExit('The upload receipt directory must be a local directory.')
    lock_fd = os.open(uploader.uploaded / 'worker.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_fd, 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.once:
            return 0 if uploader.scan() else 1
        stopping = Event()
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, lambda *_: stopping.set())
        while not stopping.is_set():
            uploader.scan()
            stopping.wait(args.interval)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
