from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from httpx2 import Request, Response
from huggingface_hub.errors import HfHubHTTPError

from participant.episode_studio import upload


EPISODE = 'episode-' + '1' * 32


def digest(data):
    return hashlib.sha256(data).hexdigest()


class FakeHub:
    def __init__(self):
        self.private = True
        self.snapshots = {'0' * 40: {}}
        self.head = '0' * 40
        self.published = []
        self.revision_race = False
        self.lose_response = False
        self.corrupt_readback = False
        self.metadata_mode = 'lfs'
        self.downloads = []

    def advance(self, contents):
        self.head = f'{len(self.snapshots):040x}'
        self.snapshots[self.head] = contents
        return self.head

    def repo_info(self, repo, *, repo_type, revision):
        assert repo == upload.REPO and repo_type == 'dataset'
        return SimpleNamespace(private=self.private, sha=self.head if revision == 'main' else revision)

    def file_exists(self, repo, path, *, repo_type, revision):
        assert repo == upload.REPO and repo_type == 'dataset'
        return path in self.snapshots[revision]

    def create_commit(self, repo, operations, *, repo_type, revision, parent_commit, commit_message):
        assert repo == upload.REPO and repo_type == 'dataset' and revision == 'main' and parent_commit == self.head
        if self.revision_race:
            self.revision_race = False
            self.advance({**self.snapshots[self.head], 'README.md': b'other commit'})
            response = Response(412, request=Request('POST', 'https://example.invalid'))
            raise HfHubHTTPError('The parent revision changed', response=response)
        pair = {operation.path_in_repo: (operation.path_or_fileobj if isinstance(operation.path_or_fileobj, bytes)
                                        else Path(operation.path_or_fileobj).read_bytes()) for operation in operations}
        self.published.append(pair)
        oid = self.advance({**self.snapshots[self.head], **pair})
        if self.lose_response:
            self.lose_response = False
            raise OSError('Connection closed after the commit')
        return SimpleNamespace(oid=oid)

    def get_paths_info(self, repo, path, *, repo_type, revision):
        assert repo == upload.REPO and repo_type == 'dataset'
        if self.metadata_mode == 'missing':
            return []
        data = self.snapshots[revision][path]
        if self.metadata_mode == 'git':
            blob_id = hashlib.sha1(f'blob {len(data)}\0'.encode('ascii') + data, usedforsecurity=False).hexdigest()
            return [SimpleNamespace(path=path, size=len(data), lfs=None, blob_id=blob_id)]
        sha256 = 'f' * 64 if self.metadata_mode == 'corrupt' else digest(data)
        return [SimpleNamespace(path=path, size=len(data), lfs=SimpleNamespace(sha256=sha256))]

    def download(self, repo, path, *, repo_type, revision, local_dir, force_download):
        assert repo == upload.REPO and repo_type == 'dataset'
        assert force_download
        self.downloads.append(path)
        data = self.snapshots[revision][path]
        if self.corrupt_readback and path.endswith('/raw.tar'):
            data += b'corrupt'
        local = local_dir / Path(path).name
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(data)
        return str(local)


class UploadTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.hub = FakeHub()
        self.uploader = upload.EpisodeUploader(self.root, api=self.hub, download=self.hub.download)
        self.uploader.uploaded.mkdir()

    def save(self, episode=EPISODE, *, complete=True, area='saved'):
        folder = self.root / area / episode
        raw = folder / 'raw'
        raw.mkdir(parents=True)
        members = {'policy.hdf5': b'policy', 'audit.hdf5': b'audit', 'run_metadata.json': b'{}'}
        members['capture.json'] = json.dumps(dict(
            complete=complete, termination_reason='operator_finished', steps=3,
            files={name: digest(members[name]) for name in ('policy.hdf5', 'audit.hdf5')},
        )).encode()
        for name, data in members.items():
            (raw / name).write_bytes(data)
        (folder / 'episode.json').write_text(json.dumps(dict(
            schema=upload.IDENTITY, episode_id=episode, operator_source='human', transitions=3,
            files={f'raw/{name}': dict(bytes=len(data), sha256=digest(data)) for name, data in members.items()},
        )))
        return folder

    def scan(self):
        with redirect_stdout(io.StringIO()):
            return self.uploader.scan()

    def test_deterministic_archive_only_contains_five_exact_members(self):
        folder = self.save()
        encoded = (folder / 'episode.json').read_bytes()
        first, second = (self.root / name for name in ('first.tar', 'second.tar'))
        upload.write_archive(folder, encoded, first)
        for member in (folder / name for name in ('episode.json', *upload.RAW_MEMBERS)):
            os.utime(member, (364, 701))
            member.chmod(0o640)
        upload.write_archive(folder, encoded, second)
        self.assertEqual(first.read_bytes(), second.read_bytes())
        with tarfile.open(first) as archive:
            self.assertEqual(archive.getnames(), ['episode.json', *upload.RAW_MEMBERS])
            for member in archive:
                self.assertTrue(member.isreg())
                self.assertEqual((member.uid, member.gid, member.mtime, member.mode), (0, 0, 0, 0o600))
                self.assertEqual(archive.extractfile(member).read(), (folder / member.name).read_bytes())

    def test_single_commit_upload_and_missing_receipt_recovery(self):
        folder = self.save()
        self.assertTrue(self.scan())
        self.assertEqual(len(self.hub.published), 1)
        pair, = self.hub.published
        prefix = f'episodes/{EPISODE}'
        self.assertEqual(set(pair), {f'{prefix}/episode.json', f'{prefix}/raw.tar'})
        marker = self.root / 'uploaded' / f'{EPISODE}.json'
        receipt = json.loads(marker.read_bytes())
        self.assertEqual(receipt['manifest_sha256'], digest((folder / 'episode.json').read_bytes()))
        self.assertEqual(receipt['archive_sha256'], digest(pair[f'{prefix}/raw.tar']))
        self.assertEqual(receipt['revision'], self.hub.head)
        self.assertEqual(self.hub.downloads, [f'{prefix}/episode.json'])
        self.assertEqual({path.name for path in folder.iterdir()}, {'episode.json', 'raw'})
        self.assertTrue(self.scan())
        marker.unlink()
        self.assertTrue(self.scan())
        self.assertEqual(len(self.hub.published), 1)
        self.assertEqual(json.loads(marker.read_bytes()), receipt)

    def test_parent_commit_race_and_lost_response_are_retryable(self):
        self.save()
        self.hub.revision_race = True
        self.hub.lose_response = True
        marker = self.root / 'uploaded' / f'{EPISODE}.json'
        self.assertFalse(self.scan())
        self.assertFalse(marker.exists())
        self.assertEqual(len(self.hub.published), 1)
        self.assertTrue(self.scan())
        self.assertTrue(marker.exists())
        self.assertEqual(len(self.hub.published), 1)

    def test_mismatched_readback_stays_pending_without_overwriting(self):
        self.save()
        self.hub.metadata_mode = 'missing'
        self.hub.corrupt_readback = True
        self.assertFalse(self.scan())
        self.assertFalse(self.scan())
        self.assertEqual(len(self.hub.published), 1)
        self.assertFalse((self.root / 'uploaded' / f'{EPISODE}.json').exists())

    def test_git_blob_readback_avoids_tar_download(self):
        self.save()
        self.hub.metadata_mode = 'git'
        self.assertTrue(self.scan())
        self.assertEqual(self.hub.downloads, [f'episodes/{EPISODE}/episode.json'])

    def test_conflicting_lfs_checksum_is_not_treated_as_missing_metadata(self):
        self.save()
        self.hub.metadata_mode = 'corrupt'
        self.assertFalse(self.scan())
        self.assertEqual(self.hub.downloads, [f'episodes/{EPISODE}/episode.json'])
        self.assertFalse((self.root / 'uploaded' / f'{EPISODE}.json').exists())

    def test_staging_incomplete_and_unlisted_files_never_upload(self):
        self.save(EPISODE, area='staging')
        self.assertTrue(self.scan())
        self.assertEqual(self.hub.published, [])
        incomplete = 'episode-' + '2' * 32
        self.save(incomplete, complete=False)
        folder = self.save()
        (folder / 'raw' / 'unlisted.txt').write_bytes(b'should never be uploaded')
        self.assertFalse(self.scan())
        self.assertEqual(self.hub.published, [])
        (folder / 'raw' / 'unlisted.txt').unlink()
        (folder / 'raw' / 'policy.hdf5').write_bytes(b'Policy')
        self.assertFalse(self.scan())
        self.assertEqual(self.hub.published, [])

    def test_public_target_and_partial_remote_episode_are_rejected(self):
        self.save()
        self.hub.private = False
        self.assertFalse(self.scan())
        self.hub.private = True
        self.hub.advance({f'episodes/{EPISODE}/episode.json': b'partial'})
        self.assertFalse(self.scan())
        self.assertEqual(self.hub.published, [])


if __name__ == '__main__':
    unittest.main()
