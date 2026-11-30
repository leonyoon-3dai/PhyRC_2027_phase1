import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from participant.collection.atlas import Progress, SITES, STALL_SECONDS, blinded_probe
from participant.ops.dressing_atlas import phase, fresh, successor, drain_run, sync_media, migrate_pair
from tools.segment_review import journal


def view(stage, covered=(), cameras=()):
    return dict(milestone=stage, covered=covered, views=cameras, evidence='관측됨')


class Endpoints(unittest.TestCase):
    def test_independent_observations_required(self):
        p = Progress('elbows')
        bilateral = view('both_elbows', SITES, ['overview', 'robot_0_head'])
        self.assertIsNone(p.observe(bilateral, 1)[1])
        def proof(start, end):
            return dict(gate='both_elbows', start_step=start, settled_step=end, verdict='retained')
        self.assertIsNone(p.record_probe(proof(1,6)))
        self.assertIsNone(p.record_probe(proof(11,16)))
        self.assertEqual(p.record_probe(proof(16,22)), 'bilateral_elbow_visual')
        self.assertIsNone(Progress('full_dressing').record_probe(proof(16,22)))

    def test_nonadvancing_decisions_or_wall_time(self):
        now = Mock(return_value=0)
        p = Progress('elbows', now)
        p.observe(view('approach'), 0)
        now.return_value = STALL_SECONDS + 4
        for step in (10, 10):  # retry at the same step cannot end the run
            self.assertIsNone(p.observe(view('approach'), step)[1])
        self.assertEqual(p.observe(view('approach'), 20)[1], 'visual_plateau')
        self.assertIsNone(p.observe(view('at_table'), 41)[1])
        p = Progress('elbows', now)
        for step in range(6):
            self.assertIsNone(p.observe(view('at_table'), step)[1])
        self.assertEqual(p.observe(view('at_table'), 6)[1], 'visual_plateau')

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
        self.assertEqual(info['best_milestone'], 'jaw_at_rim')
        for start, verdict in [(3, 'lost'), (10, 'uncertain')]:
            self.assertIsNone(p.record_probe(dict(gate='one_wrist', start_step=start,
                              settled_step=start+7, verdict=verdict)))
        info, _ = p.observe(wrong, 17, ['alignment_improved'])
        self.assertEqual((info['failure_mode'], info['repeated_failures']), ('wrist', 2))
        self.assertEqual(p.record_probe(dict(gate='both_wrists', start_step=17,
                              settled_step=24, verdict='uncertain')), 'repeated_probe_failure')
        self.assertEqual(p.last_probe['verdict'], 'uncertain')

    def test_reviewer_requires_two_views_and_distinct_frames(self):
        factory = Mock()
        actor = factory.return_value
        actor.invoke.return_value = {'decision':dict(verdict='retained', views=['overview'], evidence='한 시점')}
        data = blinded_probe(factory, Path('frames'), 'first_supported_grasp', '예정된 천이 따라온다', 12, 17, 19)
        self.assertEqual(data['verdict'], 'uncertain')
        self.assertEqual([f.name for f in actor.invoke.call_args.args[1]], ['000012.jpg','000017.jpg','000019.jpg'])
        actor.close.assert_called_once()
        with self.assertRaises(ValueError):
            blinded_probe(factory, Path('frames'), 'one_wrist', '손목 확인', 12, 17, 17)

    def test_plan_migration_preserves_lineage(self):
        closed = [dict(fresh(side, i+1, i, 'elbows'), reason='planned_shutdown', qc=True, step=200)
                  for i,side in enumerate(('left','right'))]
        data = dict(completed=closed, lanes=[successor(r,closed) for r in closed])
        migrate_pair(data)
        migrate_pair(data)
        self.assertEqual([(r['demo'],r['method'],r['seed']) for r in data['lanes']], [(3,3,43),(4,4,43)])
        self.assertEqual([r['parent_run_id'] for r in data['lanes']], [r['run_id'] for r in closed])
