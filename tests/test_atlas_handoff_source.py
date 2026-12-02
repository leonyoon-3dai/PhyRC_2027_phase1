import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from participant.ops import atlas_handoff_source as handoff


class AtlasHandoffSourceTests(unittest.TestCase):
    def setUp(self):
        with_dir = tempfile.TemporaryDirectory()
        self.addCleanup(with_dir.cleanup)
        self.stage = Path(with_dir.name)
        self.root = self.stage / 'checkout'
        self.root.mkdir()
        self.scripts = self.root / 'participant/ops'
        self.scripts.mkdir(parents=True)
        for name in ('alpha.py', 'beta.py'):
            (self.scripts / name).write_text('old\n')
        self.git('init', '--quiet')
        self.git('add', '.')
        self.git('-c','user.name=Test','-c','user.email=test@example.invalid','commit','--quiet','-m','base')
        self.commit = self.git('rev-parse','HEAD').decode().strip()
        self.revision = '1'*40
        self.files = {}
        self.blobs = {}
        self.manifest = self.stage / 'snapshot.json'
        self.blobs['snapshot.json'] = self.manifest
        for name in ('alpha.py', 'beta.py'):
            source = f'source/participant/ops/{name}'
            blob = self.stage / name
            blob.write_text('new\n')
            self.blobs[source] = blob
            self.files[source] = {'bytes':blob.stat().st_size,'sha256':handoff.sha256(blob),'mode':0o644}
        private_api = patch.object(handoff, 'HfApi',
            return_value=SimpleNamespace(dataset_info=lambda *args,**kw: SimpleNamespace(private=True,sha=self.revision)))
        mock_download = patch.object(handoff, 'download',side_effect=self.download)
        self.addCleanup(private_api.stop)
        self.addCleanup(mock_download.stop)
        private_api.start()
        mock_download.start()

    def git(self, *args):
        return subprocess.check_output(['git','-C',str(self.root),*args])

    def download(self, name, revision):
        self.assertEqual(revision,self.revision)
        return self.blobs[name]

    def overlay(self, *, check_only=False):
        self.manifest.write_text(json.dumps({'schema':'phyrc-atlas-snapshot-v1',
            'base_commit':handoff.SNAPSHOT_BASE,'files':self.files}))
        return handoff.overlay(self.root,self.revision,self.commit,check_only=check_only)

    def test_check_validates_everything_and_leaves_checkout_clean(self):
        self.assertEqual(self.overlay(check_only=True)['changed_files'],2)
        self.assertEqual(self.git('status','--porcelain'),b'')
        self.assertTrue(self.overlay()['applied'])
        self.assertEqual((self.scripts/'alpha.py').read_text(),'new\n')

    def test_bad_later_blob_leaves_earlier_destination_untouched(self):
        self.blobs['source/participant/ops/beta.py'].write_text('corrupt\n')
        with self.assertRaisesRegex(ValueError,'checksum'):
            self.overlay()
        self.assertEqual(self.git('status','--porcelain'),b'')

    def test_dirty_checkout_and_credential_path_fail_closed(self):
        (self.scripts/'alpha.py').write_text('unsaved\n')
        with self.assertRaisesRegex(ValueError,'local changes'):
            self.overlay()
        self.assertEqual((self.scripts/'alpha.py').read_text(),'unsaved\n')
        for name in ('source/participant/ops/../auth.json','source/participant/ops/auth.json',
                     'source/participant/ops/.private/site-key.json','source//etc/systemd/atlas.service'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                handoff.source_path(name)

    def test_install_failure_restores_already_replaced_sources(self):
        install = handoff.install
        def interrupted(source, target):
            if target.name == 'beta.py':
                raise OSError('interrupted')
            install(source,target)
        with patch.object(handoff,'install',side_effect=interrupted), self.assertRaisesRegex(OSError,'interrupted'):
            self.overlay()
        self.assertEqual(self.git('status','--porcelain'),b'')


if __name__ == '__main__':
    unittest.main()
