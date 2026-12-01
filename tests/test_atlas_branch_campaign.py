import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
from participant.ops import atlas_branch_campaign as branch, atlas_groups, dressing_atlas as atlas


class BranchRoundTest(unittest.TestCase):
    def setUp(self):
        space = TemporaryDirectory()
        self.addCleanup(space.cleanup)
        self.out = Path(space.name)
        for relative, kind, step in zip(branch.INITIAL, ('seed_prefix', 'snapshot'), (239, 203)):
            self.source(relative, kind, 'atlas-demo0026-a01', step, 'carried_to_hands')
        self.data = dict(lanes=[atlas.fresh('left', 25, 9, 'elbows'), atlas.fresh('right', 32, 9, 'elbows')],
                         completed=[dict(atlas.fresh('right', 28, 9, 'next_gate'), start_mode='checkpoint',
                                         display_id='G3-C001')], collection_window={'status':'drained'})
        branch.activate(self.data, set(), self.out, atlas.fresh, self.read, atlas.stamp)

    @staticmethod
    def read(path):
        return json.loads(path.read_bytes())

    def source(self, relative, kind, run, step, gate):
        p = self.out / relative
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(dict(kind=kind, source_run=run, source_step=step, source_gate=gate)))
        return relative

    def finish(self, success, gate='one_wrist'):
        for r in self.data['lanes']:
            r.update(status='waiting_peer', qc=True, step=7)
            if r['lane'] in success:
                rid = r['run_id']
                r['verified_end_source'] = self.source(f'atlas-continuations/{rid}/end-source.json',
                                                       'verified_end', rid, 5, gate)

    def advance(self):
        return branch.advance(self.data, self.out, atlas.fresh, self.read, atlas.stamp)

    def test_history_identity_and_exact_initial_assignment(self):
        original = self.data['completed'][0]
        self.assertEqual((original['run_id'], original['display_id'], original['start_mode'], original['previous_display_id']),
                         ('atlas-demo0028-a01','G2-028','checkpoint','G3-C001'))
        self.assertEqual([(r['display_id'], r['demo'], r['source_checkpoint_step'], r['target_gate']) for r in self.data['lanes']],
                         [('G3-001-L',33,239,'one_wrist'), ('G3-001-R',34,203,'one_wrist')])
        self.assertEqual(len(self.data['retired_assignments']), 2)
        branch.activate(self.data, set(), self.out, atlas.fresh, self.read, atlas.stamp)
        self.assertFalse(self.advance())

    def test_one_success_shared_after_other_closes(self):
        self.finish(['right'])
        self.data['lanes'][0]['status'] = 'running'
        self.assertFalse(self.advance())
        self.data['lanes'][0]['status'] = 'waiting_peer'
        self.assertTrue(self.advance())
        left, right = self.data['lanes']
        self.assertEqual(left['branch_source'], right['branch_source'])
        self.assertEqual([r['source_run'] for r in (left,right)], ['atlas-demo0034-a01'] * 2)
        self.assertEqual((left['display_id'], right['display_id']), ('G3-002-L','G3-002-R'))
        self.assertFalse(self.advance())

    def test_two_successes_keep_own_slot(self):
        self.finish(['right','left'])
        self.advance()
        self.assertEqual([r['source_run'] for r in self.data['lanes']], ['atlas-demo0033-a01','atlas-demo0034-a01'])

    def test_two_failures_preserve_sources_and_vary_motion(self):
        methods = [r['continuation_method'] for r in self.data['lanes']]
        self.finish([])
        self.advance()
        self.assertEqual(tuple(r['branch_source'] for r in self.data['lanes']), branch.INITIAL)
        self.assertNotEqual(methods, [r['continuation_method'] for r in self.data['lanes']])

    def test_no_promotion_from_zero_step_or_failed_qc(self):
        self.finish(['right','left'])
        self.data['lanes'][0]['qc'] = False
        self.data['lanes'][1]['step'] = 0
        self.advance()
        self.assertEqual(self.data['branch_decisions'][-1]['accepted'], {})

    def test_missing_child_proof_falls_back_and_preserves_peer(self):
        self.finish(['left', 'right'])
        (self.out / self.data['lanes'][0]['verified_end_source']).unlink()
        self.advance()
        decision = self.data['branch_decisions'][-1]
        self.assertIn('left', decision['rejected'])
        self.assertEqual(decision['outcome'], 'share_success')
        self.assertEqual(decision['next_sources'], [decision['accepted']['right']] * 2)

    def test_terminal_slot_is_archived_independently_of_promotion(self):
        digest = '1' * 64
        self.assertEqual(atlas.terminal.compact(dict(saved=True, step=0, sha256=digest, private_path='/data'), 0),
                         dict(saved=True, step=0, sha256=digest))
        self.assertIsNone(atlas.terminal.compact(dict(saved=True, step=6, sha256='bad'), 6))
        self.assertEqual(atlas.terminal.compact(dict(saved=False, step=6, reason='private'), 6),
                         dict(saved=False, step=6))
        self.finish([])
        self.data['lanes'][1]['terminal_slot'] = dict(saved=True, step=7, sha256=digest)
        self.advance()
        self.assertEqual(self.data['branch_decisions'][-1]['accepted'], {})

    def test_older_branch_had_no_final_slot_only_if_physically_closed(self):
        left, right = self.data['lanes']
        for row in (left, right):
            row.update(status='closed', qc=True, physical_started=True, step=6)
        self.data['completed'] = [left, right]
        folder = self.out/'atlas-continuations'/left['run_id']
        (folder/'frames').mkdir(parents=True)
        (folder/'frames/000006.jpg').write_bytes(b'frame')
        (folder/'report.json').write_text(json.dumps(dict(finished_utc='2026-12-01', acknowledged_steps=6)))
        with patch.object(atlas, 'OUT', self.out):
            atlas.audit_pre_terminal_branches(self.data)
        self.assertEqual(left['terminal_slot'], dict(saved=False, step=6))
        self.assertNotIn('terminal_slot', right)

    def test_explicit_sources_freeze_numbers_and_wait_only_for_pending_lane(self):
        left, right = self.data['lanes']
        current = [r['run_id'] for r in (left,right)]
        selected = self.source('atlas-branches/selected/37-terminal-000009.json','recorded_terminal',
                               'atlas-demo0037-a01',9,'carried_to_hands')
        branch.set_pair_sources(self.data,[selected,branch.RECONSTRUCTED_35],set(),self.out,atlas.fresh,self.read,atlas.stamp)
        a,b=self.data['lanes']
        self.assertEqual([a['run_id'],b['run_id']],current)
        self.assertEqual((a['status'],a['source_run']),('queued','atlas-demo0037-a01'))
        self.assertEqual((b['status'],b['source_run'],b['source_checkpoint_step']),('waiting_source','atlas-demo0035-a01',9))
        self.assertNotIn('source_slot_sha256',b)
        self.assertEqual(self.data['operator_branch_sources'][0]['prior_sources'],list(branch.INITIAL))

    def test_paused_reset_only_pair_keeps_numbers_and_stages_new_attempts_without_resuming(self):
        self.data['collection_window']['status']='drained'
        rows=self.data['lanes']
        for row in rows:
            row.update(status='waiting_peer',step=0,qc=False,physical_started=True,
                       start_only_observation=False,reason='planned_shutdown')
            self.data['completed'].append(dict(row,status='closed'))
        originals=[r['run_id'] for r in rows]
        selected=[self.source(f'atlas-branches/selected/{i}.json','recorded_terminal',
                              f'atlas-demo{i:04d}-a01',step,'carried_to_hands') for i,step in ((45,43),(46,42))]
        def select():
            return branch.set_pair_sources(self.data,selected,set(originals),self.out,atlas.fresh,self.read,atlas.stamp)
        self.data['completed'][-1]['step']=1
        with self.assertRaises(ValueError):
            select()
        self.data['completed'][-1]['step']=0
        select()
        self.assertEqual([r['attempt'] for r in self.data['lanes']],[2,2])
        self.assertEqual([r['parent_run_id'] for r in self.data['lanes']],originals)
        self.assertEqual([r['display_id'] for r in self.data['lanes']],[r['display_id'] for r in rows])
        self.assertEqual([r['source_checkpoint_step'] for r in self.data['lanes']],[43,42])
        self.assertEqual([r['status'] for r in self.data['lanes']],['queued','queued'])
        self.assertEqual(self.data['collection_window']['status'],'drained')
        select()
        self.assertEqual(len(self.data['operator_branch_sources']),1)

    def test_full_dressing_stops_at_round_boundary(self):
        self.finish(['left'], 'full_dressing_visual')
        self.advance()
        self.assertTrue(all(r['status']=='goal_reached' for r in self.data['lanes']))

    def test_technical_retry_preserves_immutable_source_and_round(self):
        row = self.data['lanes'][1]
        new = branch.retry(row, atlas.run_id, atlas.stamp, 151.)
        self.assertEqual((new['display_id'],new['run_id']),('G3-001-R','atlas-demo0034-a02'))
        self.assertEqual(new['branch_source'], row['branch_source'])
        self.assertEqual(new['continuation_method'], row['continuation_method'])
        self.assertNotIn('pid', new)
        self.assertGreater(new['retry_after'], 151.)
