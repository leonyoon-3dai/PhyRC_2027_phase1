import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from participant.ops import atlas_continuation as continuation
from participant.ops import atlas_gate_practice as gates, atlas_restore_practice as practice


class ContinuationTests(unittest.TestCase):
    def test_selection_advances_only_from_validated_gates_and_changes_failed_method(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            starts = out / 'atlas-practice'
            runs = out / 'atlas-continuations'
            hand = starts / 'atlas-demo0015-a01' / 'carried_to_hands-000177' / 'stabilized' / 'report.json'
            hand.parent.mkdir(parents=True)
            source = dict(gate='carried_to_hands', status='validated', slot_sha256='slot', finished_utc='now')
            practice.write(hand, source)
            advanced = hand.parent.parent.parent / 'earned-one_wrist-hash' / 'report.json'
            advanced.parent.mkdir()
            practice.write(advanced, dict(source, gate='one_wrist', status='uncertain', slot_sha256='new'))
            first = runs / 'atlas-demo0030-a01' / 'report.json'
            first.parent.mkdir(parents=True)
            with (patch.object(practice, 'PRACTICE', starts), patch.object(continuation, 'CONTINUATIONS', runs),
                  patch.object(gates, 'source_report', side_effect=lambda path, **kw: practice.read(path))):
                self.assertEqual(continuation.select_start(), (hand, 'unmask_second_lip'))
                practice.write(first, dict(source_slot_sha256='slot', target='one_wrist', status='uncertain',
                                           method='unmask_second_lip', finished_utc='now', acknowledged_steps=0))
                self.assertEqual(continuation.select_start(), (hand, 'opposite_visible_cuff'))
                second = runs / 'atlas-demo0032-a01' / 'report.json'
                second.parent.mkdir()
                practice.write(second, dict(practice.read(first), method='opposite_visible_cuff'))
                self.assertIsNone(continuation.select_start())
                practice.write(advanced, dict(practice.read(advanced), status='validated'))
                self.assertEqual(continuation.select_start(), (advanced, 'supported_progress'))

    def test_heldout_cutoff_during_resource_wait_never_allocates_physics(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            folder = out / 'atlas-continuations/atlas-demo0030-a01'
            folder.mkdir(parents=True)
            parent = out / 'parent.json'
            practice.write(parent, {})
            source = dict(source_run='atlas-demo0015-a01', gate='carried_to_hands', checkpoint_step=197,
                          slot_sha256='sha')
            with (patch.object(practice, 'OUT', out), patch.object(gates, 'source_report', return_value=source),
                  patch.dict('os.environ', {}), patch.object(continuation, 'prior_evidence', return_value=[]),
                  patch.object(practice, 'resources', return_value={}), patch.object(practice, 'has_headroom', return_value=False),
                  patch.object(practice, 'check_window', side_effect=[None, practice.WindowClosed('drain')]),
                  patch.object(continuation.time, 'sleep'), patch.object(gates, 'execute_trial') as worker):
                self.assertEqual(continuation.run(folder, parent, 'unmask_second_lip'), 'stopped_by_window')
                worker.assert_not_called()
            state = practice.read(folder / 'state.json')
            self.assertEqual((state['status'], state['reason'], state['step']), ('closed', 'stopped_by_window', 0))
            self.assertFalse(state['physical_started'])
            self.assertFalse(state['fresh_evaluation'])

    def test_atomic_state_distinguishes_observed_reset_without_motion_from_an_earned_wrist(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'atlas-demo0030-a01'
            folder.mkdir()
            report = dict(status='uncertain', finished_utc='now', method='unmask_second_lip',
                          acknowledged_steps=0, physical_started=True, source_run='atlas-demo0015-a01',
                          source_gate='carried_to_hands', checkpoint_step=197, source_slot_sha256='abc',
                          parent_report='source/report.json', target='one_wrist',
                          source_check={'verdict':'uncertain', 'evidence':'current wrist is occluded'})
            continuation.publish(folder, report)
            state = practice.read(folder/'state.json')
            self.assertEqual((state['run_id'],state['status'],state['reason'],state['step']),
                             ('atlas-demo0030-a01','closed','uncertain',0))
            self.assertTrue(state['physical_started'])
            self.assertIsNone(state['verified_stage'])
            self.assertFalse(state['qc'])
            report.update(status='retained', acknowledged_steps=7, capture_qc=True,
                          source_check={'verdict':'retained'}, last_review={'verdict':'retained'})
            continuation.publish(folder, report)
            state = practice.read(folder/'state.json')
            self.assertEqual((state['verified_stage'],state['source_transitions']),('one_wrist',[0,7]))
            self.assertTrue(state['qc'])
            self.assertFalse(state['evaluation_enabled'])

    def test_foreground_and_timer_cannot_use_the_same_parent_and_target_concurrently(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(practice, 'PRACTICE', Path(tmp)):
            source = {'slot_sha256':'abc'}
            with gates.source_lock(source,'one_wrist') as right:
                self.assertTrue(right)
                with gates.source_lock(source,'one_wrist') as background:
                    self.assertFalse(background)
            with gates.source_lock(source,'one_wrist') as background:
                self.assertTrue(background)

    def test_visual_final_requires_every_component_over_the_same_full_half_second(self):
        self.assertEqual(continuation.target_for('both_shoulders'), gates.DRESSED)
        with tempfile.TemporaryDirectory() as tmp:
            actor = Mock()
            components = {k: dict(verdict='retained', views=['overview','robot_0_head'], evidence='확인')
                          for k in gates.DRESSED_ITEMS}
            actor.invoke.return_value = dict(decision=components)
            with patch.object(practice, 'make_actor', return_value=actor):
                review = gates.dressed_review(Path(tmp), 0, 5, 15, .5)
                self.assertEqual(review['verdict'], 'retained')
                self.assertEqual([p.stem for p in actor.invoke.call_args.args[1]], [f'{i:06d}' for i in range(5,16)])
                components['v_neck_forward']['views'] = ['overview']
                self.assertEqual(gates.dressed_review(Path(tmp), 0, 5, 15, .5)['verdict'], 'uncertain')
                with self.assertRaisesRegex(ValueError, 'ten acknowledged'):
                    gates.dressed_review(Path(tmp), 0, 5, 14, .45)
