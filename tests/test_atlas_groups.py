from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from participant.ops import atlas_groups as groups
from participant.ops import dressing_atlas as atlas


class AtlasGroupTest(unittest.TestCase):
    def test_only_startup_incidents_are_excluded_from_research_history(self):
        incident = dict(status='closed', reason='technical_interruption', step=0, physical_started=False,
                        start_only_observation=False, qc=False)
        self.assertTrue(groups.technical_only(incident))
        self.assertFalse(groups.technical_only(dict(incident, step=1)))
        self.assertFalse(groups.technical_only(dict(incident, physical_started=True,
                                                   start_only_observation=True, reason='lost')))
        self.assertFalse(groups.technical_only(dict(status='closed', step=0)))

    def test_boundary_preserves_ids_and_independent_fresh_and_checkpoint_sequences(self):
        rows = [atlas.fresh(side, demo, 7, 'elbows', attempt)
                for side, demo, attempt in [('left', 21, 2), ('left', 23, 1), ('right', 24, 2),
                                            ('right', 26, 1), ('left', 25, 1), ('right', 28, 1)]]
        campaign = dict(completed=rows[:4], lanes=rows[4:])
        groups.activate(campaign)
        groups.activate(campaign)
        self.assertEqual([r['display_id'] for r in rows], ['G2-021','G2-023','G2-024','G2-026','G3-F001','G3-C001'])
        self.assertTrue(all(r['start_mode']=='fresh' for r in rows[:-1]))
        self.assertEqual(rows[-1]['start_mode'], 'checkpoint')
        self.assertEqual(rows[0]['run_id'], 'atlas-demo0021-a02')
        self.assertFalse(any(r['bridge'] for r in rows))
        self.assertEqual(groups.legacy_identify(dict(lane='left',demo=27))['display_id'], 'G3-F002')

    def test_never_relabels_an_existing_fresh_capture_as_continuation(self):
        row=atlas.fresh('right', 28, 7, 'elbows')
        row['started_at']='2026-12-01'
        with self.assertRaises(ValueError):
            groups.activate(dict(completed=[],lanes=[row]))
        self.assertNotIn('group_id',row)

    def test_unstarted_right_reservation_can_be_released_without_touching_left(self):
        row = atlas.fresh('right', 28, 9, 'elbows')
        row['experiment'] = {'pair': 6}
        pair = {'demos': {'right': 28, 'left': 27}}
        campaign = dict(completed=[], lanes=[row], skill_experiment={'pairs': {'6': pair}})
        with self.assertRaises(ValueError):
            groups.activate(campaign, started_run_ids={row['run_id']})
        groups.activate(campaign)
        self.assertEqual(pair['demos'], {'left': 27})
        self.assertNotIn('experiment', row)
        self.assertIsNone(row['seed'])
        self.assertEqual(row['display_id'], 'G3-C001')

    def test_checkpoint_avoids_fresh_allocator_and_preserves_retry_parent(self):
        campaign=dict(group_protocol=groups.PROTOCOL)
        row=atlas.fresh('right',28,9,'elbows')
        with patch.object(atlas.experiment,'assign',side_effect=AssertionError):
            atlas.prepare_queued(campaign,row)
        self.assertEqual((row['display_id'],row['seed'],row['goal']),('G3-C001',None,'next_gate'))
        row.update(source_report='first/report.json',target_gate='one_wrist',continuation_method='changed_view',
                   reason='technical_interruption',step=0)
        retry=atlas.successor(row,[row])
        self.assertEqual((retry['display_id'],retry['attempt'],retry['source_report']),('G3-C001',2,'first/report.json'))
        for receipt in (dict(qc=True, step=7), dict(qc=False, step=0, start_only_observation=True)):
            row.update(receipt,reason='uncertain')
            following=atlas.successor(row,[row])
            self.assertEqual((following['display_id'],following['attempt']),('G3-C002',1))
            self.assertNotIn('source_report',following)

    def test_queued_checkpoint_waits_for_a_real_source(self):
        row=atlas.fresh('right',28,9,'next_gate')
        groups.assign_identity(row)
        from participant.ops import atlas_continuation
        with patch.object(atlas_continuation,'select_start',return_value=None) as select:
            self.assertFalse(atlas.continuation_ready(row))
            self.assertFalse(atlas.continuation_ready(row))
            select.assert_called_once()
            self.assertIsNone(row['started_at'])

    def test_source_hash_and_checkpoint_step_are_frozen_before_execution(self):
        from participant.ops import atlas_continuation
        row=atlas.fresh('right',28,9,'next_gate')
        groups.assign_identity(row)
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            parent=root/'report.json'
            atlas.write(parent,dict(slot_sha256='hash',source_run='atlas-demo0015-a01',checkpoint_step=197,gate='carried_to_hands'))
            with patch.object(atlas,'OUT',root), patch.object(atlas_continuation,'select_start',return_value=(parent,'test')) as pick:
                self.assertTrue(atlas.continuation_ready(row))
                self.assertTrue(atlas.continuation_ready(row))
                pick.assert_called_once()
        self.assertEqual((row['source_checkpoint_step'],row['target_gate'],row['source_slot_sha256']),(197,'one_wrist','hash'))
