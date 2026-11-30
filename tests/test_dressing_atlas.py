import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from participant.collection.atlas import Progress, SITES, STALL_SECONDS
from participant.ops.dressing_atlas import phase, fresh, successor, drain_run, sync_media
from tools.segment_review import journal


def view(stage, covered=(), cameras=()):
    return dict(milestone=stage, covered=covered, views=cameras, evidence='관측됨')


class Endpoints(unittest.TestCase):
    def test_independent_observations_required(self):
        p = Progress('elbows')
        bilateral = view('both_elbows', SITES, ['overview', 'robot_0_head'])
        for step, observation in ((1, bilateral), (1, bilateral), (5, view('both_wrists')), (8, bilateral)):
            self.assertIsNone(p.observe(observation, step)[1])
        self.assertEqual(p.observe(bilateral, 11)[1], 'bilateral_elbow_visual')
        p = Progress('full_dressing')
        self.assertIsNone(p.observe(bilateral, 3)[1])
        self.assertIsNone(p.observe(bilateral, 11)[1])

    def test_nonadvancing_decisions_and_wall_time(self):
        now = Mock(return_value=0)
        p = Progress('elbows', now)
        p.observe(view('approach'), 0)
        now.return_value = STALL_SECONDS + 4
        for step in (10, 20, 30):
            self.assertIsNone(p.observe(view('approach'), step)[1])
        self.assertEqual(p.observe(view('approach'), 40)[1], 'visual_plateau')
        self.assertIsNone(p.observe(view('at_table'), 41)[1])

    def test_robustness_counts_distinct_validated_fresh_seeds(self):
        example = dict(actual_seed=43, evaluation_valid=True, qc=True, reset_verified=True,
                       reason='bilateral_elbow_visual')
        history = [example, example, dict(example, actual_seed=140),
                   dict(example, actual_seed=237, qc=False)]
        self.assertEqual(phase(history), 'elbows')
        self.assertEqual(phase(history + [dict(example, actual_seed=237)]), 'full_dressing')

    def test_technical_retry_preserves_demo_number(self):
        row = fresh('left', 1, 0, 'elbows')
        row.update(reason='technical_interruption', qc=False)
        new = successor(row, [row])
        self.assertEqual((new['demo'], new['run_id']), (1, 'atlas-demo0001-a02'))

    def test_stale_media_after_restore_is_requeued(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            rid = 'atlas-demo0001-a01'
            (base / 'runs' / rid).mkdir(parents=True)
            records = [dict(run_id=rid, qc=True, video=f'runs/{rid}.mp4', gif=f'runs/{rid}.gif')]
            workers = {}
            with patch('participant.ops.dressing_atlas.LIVE', base), patch('participant.ops.dressing_atlas.ATLAS', base), patch('subprocess.Popen'):
                sync_media(records, workers)
            self.assertNotIn('video', records[0])
            self.assertNotIn('gif', records[0])
            self.assertIn(rid, workers)

    def test_drain_request_is_idempotent(self):
        from tools.segment_review import control_state, register_autonomy
        with TemporaryDirectory() as directory:
            base = Path(directory)
            row = dict(run_id='atlas-demo0001-a01')
            root = base / 'segment-review'
            register_autonomy(root, row['run_id'])
            with patch('participant.ops.dressing_atlas.OUT', base):
                drain_run(row)
                drain_run(row)
            self.assertEqual(control_state(root, row['run_id']), 'pause_requested')
            with journal(root) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM interventions').fetchone()[0], 1)

    def test_repeated_wrist_failure_and_uncertain_elbow_rank(self):
        p = Progress('elbows')
        wrong = view('both_elbows', ['left_wrist'], ['overview'])
        info, end = p.observe(wrong, 3, ['no_progress'])
        self.assertIsNone(end)
        self.assertEqual(info['best_milestone'], 'one_wrist')
        info, _ = p.observe(wrong, 6, ['no_progress'])
        self.assertEqual((info['failure_mode'], info['repeated_failures']), ('right_wrist', 2))
