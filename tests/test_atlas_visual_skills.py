import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from participant.ops import atlas_visual_feedback as feedback, atlas_visual_skills as skills


class VisualSkillsTest(unittest.TestCase):
    def setUp(self):
        workspace=TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.out=Path(workspace.name)
        self.rid='atlas-demo0039-a01'
        self.frames=self.out/'atlas-continuations'/self.rid/'frames'
        self.frames.mkdir(parents=True)
        for i in range(4):
            (self.frames/f'{i:06d}.jpg').write_bytes(f'fixture pixels {i}'.encode())
        self.image=self.frames/'000003.jpg'
        self.sha=hashlib.sha256(self.image.read_bytes()).hexdigest()

    def record(self,note,**options):
        return feedback.record(self.out,self.rid,3,'suffix',note,'both',self.sha,**options)

    def test_same_frame_feedback_becomes_a_labeled_example_only(self):
        saved=self.record('Blue fold at wrist. Check if the pad supports it.')
        prompt,images,ids=skills.context(self.out,'atlas-demo0041-a01',self.rid,'one_wrist',
                                         reviewer=True,image_offset=3)
        self.assertEqual(len(ids),1)
        self.assertIn('"image_ordinal": 4',prompt)
        self.assertIn('"phase": "suffix"',prompt)
        card=skills.validated_card(self.out,self.out/skills.BASE/(ids[0]+'.json'))
        self.assertEqual((card['kind'],card['evidence_id']),('human_observation',saved['id']))
        self.assertEqual(images[0].read_bytes(),self.image.read_bytes())

    def test_correction_preserves_original_and_replaces_eligible_example(self):
        old=self.record('left only')
        new=self.record('both',supersedes=old['id'])
        rows=skills.refresh(self.out)
        self.assertEqual([r['evidence_id'] for r in rows],[new['id']])
        self.assertTrue((self.out/feedback.BASE/old['id']/'record.json').is_file())

    def test_invalid_or_half_written_evidence_does_not_block_actual_physics(self):
        saved=self.record('note')
        damaged=self.out/feedback.BASE/saved['id']/'reference.jpg'
        damaged.chmod(0o600)
        damaged.write_bytes(b'mismatch')
        staging=self.out/feedback.BASE/'.record-incomplete'
        staging.mkdir()
        (staging/'record.json').write_bytes(b'{')
        with self.assertLogs(level='WARNING'):
            self.assertEqual(skills.context(self.out,self.rid,None,'one_wrist'),('',[],[]))
