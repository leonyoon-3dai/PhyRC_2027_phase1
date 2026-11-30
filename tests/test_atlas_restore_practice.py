import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from participant.ops import atlas_restore_practice as practice


def poses():
    p = np.array([[0., 0., 0., 1., 0., 0., 0.]] * 2)
    return {'base_pose_world': p.copy(), 'grasp_pose_base': p.copy(),
            'gripper_close_command': [True, True]}


class PracticeTest(unittest.TestCase):
    def test_validation_needs_same_contact_two_views_registered_poses_and_measured_lift(self):
        original, restored, moved = poses(), poses(), poses()
        restored['grasp_pose_base'][0, 3] = -1  # same orientation in the other quaternion representation
        moved['grasp_pose_base'][:, 2] = .002
        reset, motion = practice.pose_change(original, restored), practice.pose_change(restored, moved)
        review = {'same_contact': 'retained', 'after_motion': 'retained',
                  'views': ['overview', 'robot_0_wrist'], 'evidence': '두 위치에서 같은 주름이 들림'}
        status = lambda review: practice.classify(review, reset, motion, [True, True])
        self.assertEqual(status(review), 'validated')
        self.assertEqual(status({**review, 'views': ['overview', 'overview']}), 'uncertain')
        self.assertEqual(status({**review, 'same_contact': 'lost'}), 'lost')
        self.assertEqual(status({**review, 'after_motion': 'uncertain'}), 'uncertain')
        restored['base_pose_world'][0, 1] = .025
        reset = practice.pose_change(original, restored)
        self.assertEqual(status(review), 'uncertain')
        reset = practice.pose_change(original, original)
        moved['grasp_pose_base'][0, 2] = -.003
        motion = practice.pose_change(original, moved)
        self.assertEqual(status(review), 'uncertain')
        self.assertEqual(practice.classify(review, reset, motion, [False, True]), 'validated')

    def test_pending_slots_rank_by_progress_and_do_not_repeat_conclusive_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = 'atlas-demo0015-a01'
            trace = root / 'operator-traces' / run
            trace.mkdir(parents=True)
            milestones = {gate: {'status': 'saved', 'settled_step': n} for gate, n in
                          [('first_supported_grasp', 12), ('two_supported_grasps', 25)]}
            (trace / 'replay-checkpoints.json').write_text(json.dumps({'milestones': milestones}))
            with patch.object(practice, 'OUT', root), patch.object(practice, 'PRACTICE', root / 'atlas-practice'):
                self.assertEqual(practice.next_candidate(), (run, 'two_supported_grasps'))
                folder = practice.PRACTICE / run / 'two_supported_grasps-000025'
                folder.mkdir(parents=True)
                practice.write(folder / 'report.json', {'status': 'lost'})
                self.assertEqual(practice.next_candidate(), (run, 'first_supported_grasp'))

    def test_historical_source_requires_two_distinct_views_and_complete_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = 'atlas-demo0011-a01'
            trace = root / 'operator-traces' / run
            trace.mkdir(parents=True)
            (trace / 'replay-checkpoints.json').write_text('{}')
            event = {'type': 'atlas_probe', 'gate': 'one_wrist', 'settled_step': 29,
                     'verdict': 'retained', 'views': ['overview', 'overview']}
            log = trace / 'decisions.jsonl'
            log.write_text(json.dumps(event) + '\n')
            with patch.object(practice, 'OUT', root):
                with self.assertRaisesRegex(ValueError, 'independent'):
                    practice.open_source(run, 'one_wrist', True)
                event['views'] = ['overview', 'robot_1_wrist']
                log.write_text(json.dumps(event) + '\n' + '{"incomplete":')
                self.assertEqual(practice.open_source(run, 'one_wrist', True)[2], event)
                with self.assertRaisesRegex(ValueError, 'no captured'):
                    practice.open_source(run, 'one_wrist', False)

    def test_reviewer_retry_reuses_only_intact_evidence_from_same_slot_and_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            evidence = {'settled_step': 90}
            record = {'status': 'saved', 'receipt': {'slot_sha256': 'abc'}}
            hashes = {}
            for name in ('source.jpg', 'restored.jpg', 'moved.jpg', 'settled.jpg'):
                (folder / name).write_bytes(name.encode())
                hashes[name] = practice.sha256(folder / name)
            prior = dict(public_source_review=evidence, public_frame_sha256=hashes,
                         slot_sha256='abc', probe_motion={'grasp_lift_m': [.002, .002]})
            self.assertTrue(practice.intact_frames(folder, prior, record, evidence))
            self.assertFalse(practice.intact_frames(folder, prior, record, {'settled_step': 60}))
            (folder / 'moved.jpg').write_bytes(b'changed')
            self.assertFalse(practice.intact_frames(folder, prior, record, evidence))
