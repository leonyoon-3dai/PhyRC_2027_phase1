from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from participant.ops import atlas_visual_feedback as feedback
from scripts import atlas_backup as backup


class VisualFeedback(unittest.TestCase):
    rid = 'atlas-demo0039-a01'

    def frames(self, out, phase, steps):
        result = {}
        for step in steps:
            path = out/feedback._frame_name(self.rid,step,phase)
            path.parent.mkdir(parents=True,exist_ok=True)
            Image.new('RGB',(32,32),(step,35,90)).save(path)
            result[step] = sha256(path.read_bytes()).hexdigest()
        return result

    def test_exact_clock_neighbors_retry_and_explicit_correction(self):
        with TemporaryDirectory() as tmp, patch('participant.ops.atlas_visual_skills',
                SimpleNamespace(refresh=Mock()),create=True):
            out = Path(tmp)/'output'
            self.frames(out,'prefix',[0,5,10])
            self.frames(out,'original',[0,1,2])
            hashes = self.frames(out,'suffix',[0,1])
            observation = '  왼쪽 손목의 소매 경계를 확인합니다.\n원문 그대로.  '
            def write():
                return feedback.record(out,self.rid,1,'suffix',observation,'left_wrist',hashes[1])
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _:write(),range(8)))
            result = results[0]
            self.assertTrue(all(r == result for r in results))
            folder = out/feedback.BASE/result['id']
            first = (folder/'record.json').read_bytes()
            saved = feedback.validate_record(folder)
            self.assertEqual(saved['observation'],observation)
            self.assertEqual(set(saved['images']),{'before','reference'})
            self.assertEqual(saved['images']['before']['step'],0)
            self.frames(out,'suffix',[2])
            self.assertEqual(write(),result)
            self.assertEqual((folder/'record.json').read_bytes(),first)
            correction = feedback.record(out,self.rid,1,'suffix','수정된 원문',supersedes=result['id'])
            newer = feedback.validate_record(out/feedback.BASE/correction['id'])
            self.assertEqual(newer['supersedes'],result['id'])
            self.assertEqual(newer['images']['after']['step'],2)
            original = feedback.record(out,self.rid,1,'fresh','원본 시연 확인')
            self.assertEqual(original['phase'],'original')
            early = feedback.record(out,self.rid,0,'prefix','기준 프레임')
            early_row = feedback.validate_record(out/feedback.BASE/early['id'])
            self.assertEqual(set(early_row['images']),{'reference','after'})
            self.assertEqual(early_row['images']['after']['step'],5)
            with self.assertRaises(feedback.FrameMismatch):
                feedback.record(out,self.rid,1,'suffix','observed',expected_frame_sha256='a'*64)
            with self.assertRaises(FileNotFoundError):
                feedback.record(out,self.rid,1,'prefix','not a captured prefix frame')
            with self.assertRaises(ValueError):
                feedback.frame_path(out,'../../unrelated',0,'original')
            link = feedback.frame_path(out,self.rid,1,'suffix').with_name('000003.jpg')
            link.symlink_to(feedback.frame_path(out,self.rid,1,'suffix'))
            with self.assertRaises(ValueError):
                feedback.frame_path(out,self.rid,3,'suffix')

    def test_private_archive_restores_exact_images_and_correction(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base/'source'
            out = src/'output'
            self.frames(out,'suffix',[2,5,7])
            first = feedback.record(out,self.rid,5,'suffix','first exact note')
            second = feedback.record(out,self.rid,5,'suffix','corrected exact note',supersedes=first['id'])
            with patch.object(backup,'ROOT',src),patch.object(backup,'source_names',return_value=[]):
                files,ops = backup.snapshot({},base/'staged')
            names = set(files)
            self.assertEqual(len([p for p in names if backup.VISUAL_FEEDBACK.fullmatch(p)]),8)
            self.assertEqual(len([p for p in names if backup.VISUAL_SKILL.fullmatch(p)]),2)
            remote = base/'remote'
            for op in ops:
                path = remote/op.path_in_repo
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(Path(op.path_or_fileobj).read_bytes())
            manifest = dict(schema='phyrc-atlas-snapshot-v1',base_commit=backup.BASE,files=files)
            (remote/'snapshot.json').write_text(json.dumps(manifest))
            dest = base/'restored'
            work = dest/'output/atlas-backup'
            work.mkdir(parents=True)
            with patch.multiple(backup,ROOT=dest,WORK=work),patch.object(backup,'private_info',
                    return_value=SimpleNamespace(sha='test')),patch.object(backup,'download',side_effect=lambda n,r:remote/n):
                backup.restore('test',keep_checkout_source=True)
            restored = dest/'output'/feedback.BASE/second['id']
            self.assertEqual(feedback.validate_record(restored)['supersedes'],first['id'])
            (restored/'reference.jpg').chmod(0o640)
            (restored/'reference.jpg').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'camera (evidence )?differs'):
                backup.verify_visual_feedback(dest,files)
