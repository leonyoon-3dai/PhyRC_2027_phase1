import json
import hashlib
from copy import deepcopy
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

    def test_post_close_translation_preserves_the_approved_transition_limit(self):
        for run, profile in branch.POST_CLOSE_TRANSLATION_SOURCES.items():
            with self.subTest(run=run):
                source = dict(target_run=run, branch_lane=profile['lane'], source_run=profile['donor'],
                              source_step=profile['step'], slot_observation_step=profile['step'],
                              source_display_step=profile['step'], source_guidance_phase=profile['phase'],
                              source_r1_vertical_yellow_grasp=True,
                              source_r1_forward_operator=profile.get('r1_forward_operator'),
                              source_r1_counterclockwise_operator=profile.get('r1_counterclockwise_operator'),
                              source_r1_grasp_then_lower=profile.get('r1_grasp_then_lower'),
                              source_r1_grasp_then_raise=profile.get('r1_grasp_then_raise'),
                              source_r1_grasp_lower_forward=profile.get('r1_grasp_lower_forward'),
                              source_r1_forward_and_lower=profile.get('r1_forward_and_lower'),
                              source_r1_forward_without_review_holds=profile.get('r1_forward_without_review_holds'),
                              source_r1_raise_with_grips=profile.get('r1_raise_with_grips'),
                              source_r1_forward_with_grips=profile.get('r1_forward_with_grips'),
                              allow_restore_translation_drift=profile.get('allow_restore_translation_drift'),
                              source_r0_clockwise_rear_held=profile.get('r0_clockwise_rear_held'),
                              source_r0_counterclockwise_rear_held=profile.get('r0_counterclockwise_rear_held'),
                              source_open_gripper_head_views=profile.get('open_gripper_head_views'),
                              source_open_dual_reverse=profile.get('open_dual_reverse'),
                              source_r0_rear_geometry=profile.get('r0_rear_geometry'),
                              source_r0_keep_both_grips=profile.get('r0_keep_both_grips'),
                              source_r0_lower_r1_forward=profile.get('r0_lower_r1_forward'),
                              source_r0_lower_r1_raise=profile.get('r0_lower_r1_raise'),
                              source_r0_back_r1_forward=profile.get('r0_back_r1_forward'),
                              source_r0_back_r1_raise=profile.get('r0_back_r1_raise'),
                              source_opposed_without_review_holds=profile.get('opposed_without_review_holds'),
                              source_r0_backward_lower_without_review_holds=profile.get('r0_backward_lower_without_review_holds'),
                              source_r0_backward_lower=profile.get("r0_backward_lower"),
                              source_r1_forward_operator_lower=profile.get('r1_forward_operator_lower'),
                              source_r1_forward_operator_lower_only=profile.get('r1_forward_operator_lower_only'),
                              source_r0_local_backward=profile.get('r0_local_backward'),
                              source_r0_lower_only=profile.get('r0_lower_only'),
                              source_post_close_translation_steps=profile['post_close_translation_steps'],
                              periodic_source=profile.get('periodic_source', False),
                              post_action_review_pending=False, slot_sha256=profile['slot_sha256'],
                              source_operator_visual_selection=profile['operator_note_id'])
                self.assertEqual(branch.guided_start_source(run, profile['lane'], profile['path'], source), profile)
                if profile.get('r0_counterclockwise_rear_held'):
                    with self.assertRaises(ValueError):
                        branch.guided_start_source(run, profile['lane'], profile['path'],
                                                   dict(source, source_r0_counterclockwise_rear_held=False))
                if profile.get('open_gripper_head_views') or profile.get('open_dual_reverse'):
                    with self.assertRaises(ValueError):
                        branch.guided_start_source(run, profile['lane'], profile['path'],
                                                   dict(source, source_r0_rear_geometry=None))
                source['source_post_close_translation_steps'] ^= 40
                with self.assertRaises(ValueError):
                    branch.guided_start_source(run, profile['lane'], profile['path'], source)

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

    def round_eight(self,eligible=('left','right'),gains=None):
        from participant.ops import atlas_recorded_terminal as recorded
        originals=[self.source(f'atlas-branches/selected/{i}.json','recorded_terminal',
                      f'atlas-demo{i:04d}-a01',step,'carried_to_hands') for i,step in ((45,43),(46,42))]
        rows=branch.pair(8,originals,self.out,atlas.fresh,self.read)
        for side,r,attempt in zip(branch.SIDES,rows,(3,2)):
            rid=r['run_id']=atlas.run_id(r['demo'],attempt)
            step=12 if side=='left' else 18
            r.update(status='waiting_peer',attempt=attempt,step=step,qc=True,
                     terminal_slot=dict(saved=True,step=step,sha256=side[0]*64))
            if side in (gains or {}):
                r['verified_end_source']=self.source(f'atlas-continuations/{rid}/end-source.json',
                    'verified_end',rid,gains[side],'one_wrist')
            self.data['completed'].append(dict(r,status='closed'))
        self.data['lanes']=rows
        def freeze(out,rid):
            r=next(row for row in rows if row['run_id']==rid)
            if r['lane'] not in eligible: raise ValueError('unsafe end or missing true terminal')
            p=out/'atlas-branches/continuity'/f'{rid}.json'
            p.parent.mkdir(parents=True,exist_ok=True)
            source=dict(kind='recorded_terminal',terminal_continuity=True,physically_verified_end=False,
                recheck_terminal_support=True,branch_lane=r['lane'],source_run=rid,source_gate='carried_to_hands',
                source_step=r['step'],slot_sha256=r['terminal_slot']['sha256'])
            receipt=branch.final_request_path(out,rid)
            if receipt.is_file():
                close=self.read(receipt)
                source.update(operator_selected=True,operator_request=receipt.relative_to(out).as_posix(),
                              operator_request_sha256=hashlib.sha256(receipt.read_bytes()).hexdigest(),
                              source_frame_sha256=close['frame_sha256'],post_action_review_pending=True)
            p.write_text(json.dumps(source))
            return p
        freezing=patch.object(recorded,'freeze_lane_terminal',side_effect=freeze)
        freezing.start()
        self.addCleanup(freezing.stop)
        return rows

    def test_47_48_take_their_own_final_pose_without_promoting_it_as_a_new_award(self):
        parents=self.round_eight(gains={'left':6})
        self.advance()
        result=self.data['branch_decisions'][-1]
        self.assertEqual(result['selection_rule'],branch.CONTINUITY_RULE)
        self.assertEqual([r['source_run'] for r in self.data['lanes']],[r['run_id'] for r in parents])
        self.assertEqual([r['source_checkpoint_step'] for r in self.data['lanes']],[12,18])
        self.assertEqual([r['selection_basis'] for r in self.data['lanes']],['own_terminal','own_terminal'])
        self.assertTrue(all(r['continuity_source'] for r in self.data['lanes']))
        self.assertFalse(any(r['end_source_promoted'] for r in self.data['completed'][-2:]))
        left_plan=result['lane_sources']['left']['candidates']
        self.assertEqual([c['basis'] for c in left_plan][:3],['own_terminal','own_verified_partial','peer_terminal'])
        self.assertFalse(any('candidates' in r for r in self.data['lanes']))

    def test_unsafe_terminal_uses_own_verified_intermediate_before_the_healthy_peer(self):
        self.round_eight(eligible=('right',),gains={'left':6,'right':18})
        self.advance()
        left,right=self.data['lanes']
        self.assertEqual((left['selection_basis'],left['source_checkpoint_step']),('own_verified_partial',6))
        self.assertEqual((right['selection_basis'],right['source_checkpoint_step']),('own_verified_terminal',18))
        self.assertTrue(right['continuity_source'])
        self.assertFalse(left['continuity_source'])
        self.assertIn('unsafe',self.data['branch_decisions'][-1]['source_exclusions']['left']['terminal'])
        self.assertTrue(all(r['end_source_promoted'] for r in self.data['completed'][-2:]))

    def test_peer_only_after_own_rejections_and_original_when_neither_end_is_safe(self):
        self.round_eight(eligible=('right',))
        original=deepcopy(self.data)
        self.advance()
        self.assertEqual([r['selection_basis'] for r in self.data['lanes']],['peer_terminal','own_terminal'])
        self.assertEqual(self.data['lanes'][0]['source_run'],'atlas-demo0048-a02')
        self.data=original
        self.data['lanes'][1]['qc']=False
        self.advance()
        self.assertEqual([r['selection_basis'] for r in self.data['lanes']],['own_original','own_original'])
        self.assertEqual([r['source_run'] for r in self.data['lanes']],['atlas-demo0045-a01','atlas-demo0046-a01'])

    def test_reconciles_only_unstarted_previous_rule_succession_under_existing_ids(self):
        parents=self.round_eight()
        old=[r['branch_source'] for r in parents]
        self.data['lanes']=branch.pair(9,old,self.out,atlas.fresh,self.read)
        self.data['branch_decisions']=[dict(branch_round=8,at='before',runs=[r['run_id'] for r in parents],
                                            next_sources=old,outcome='retry_last_sources')]
        def reconcile():
            return branch.reconcile_queued_continuity(self.data,self.out,atlas.fresh,self.read,atlas.stamp)
        artifact=self.out/'atlas/runs'/self.data['lanes'][0]['run_id']
        artifact.mkdir(parents=True)
        before=deepcopy(self.data)
        with self.assertRaisesRegex(ValueError,'artifacts'): reconcile()
        self.assertEqual(self.data,before)
        artifact.rmdir()
        self.assertTrue(reconcile())
        self.assertEqual([r['run_id'] for r in self.data['lanes']],['atlas-demo0049-a01','atlas-demo0050-a01'])
        self.assertEqual(self.data['branch_decisions'][0]['superseded_selection']['next_sources'],old)
        after=deepcopy(self.data)
        self.assertFalse(reconcile())
        self.assertEqual(self.data,after)

    def test_failed_cold_start_tries_finite_alternatives_no_new_round_or_phantom_run(self):
        self.round_eight(gains={'left':5})
        self.advance()
        child=self.data['lanes'][0]
        def rejected(row,flag=True):
            row=dict(row,status='closed',step=0,source_restore_rejected=flag)
            return branch.retry_failed_start(self.data,row,self.out,atlas.fresh,self.read,atlas.stamp)
        self.assertIsNone(rejected(child,False))
        visited=[]
        while child['status']=='queued':
            self.assertNotIn(child['branch_source'],visited)
            visited.append(child['branch_source'])
            self.assertLessEqual(len(visited),4)
            previous=child
            child=rejected(child)
            self.assertEqual(child['display_id'],'G3-009-L')
            if child['status']=='queued':
                self.assertEqual(child['attempt'],previous['attempt']+1)
                self.assertEqual(child['parent_run_id'],previous['run_id'])
        self.assertEqual(child['status'],'feedback_requested')
        self.assertEqual(child['run_id'],previous['run_id'])
        self.assertEqual(len(visited),4)
        self.assertFalse(set(visited)&set(branch.INITIAL))
        self.assertIsNone(self.data['branch_decisions'][-1]['next_sources'][0])
        self.assertFalse(self.advance())
        self.assertEqual(self.data['lanes'][1]['attempt'],1)

    def test_corrupted_alternate_skips_to_peer_and_existing_successor_is_never_reused(self):
        self.round_eight(gains={'left':4})
        self.advance()
        child=dict(self.data['lanes'][0],status='closed',step=0,source_restore_rejected=True)
        plan=self.data['branch_decisions'][-1]['lane_sources']['left']
        prior=self.out/plan['candidates'][1]['source']
        content=self.read(prior)
        content['source_step']=1
        prior.write_text(json.dumps(content))
        def fallback():
            return branch.retry_failed_start(self.data,child,self.out,atlas.fresh,self.read,atlas.stamp)
        alternate=fallback()
        self.assertEqual((alternate['selection_basis'],alternate['source_run']),('peer_terminal','atlas-demo0048-a02'))
        self.assertIn(prior.relative_to(self.out).as_posix(),plan['invalid_sources'])
        (self.out/'atlas/runs'/alternate['run_id']).mkdir(parents=True)
        held=fallback()
        self.assertEqual((held['status'],held['selection_basis'],held['run_id']),
                         ('feedback_requested','existing_attempt_conflict',child['run_id']))

    def test_no_historical_replay_when_last_approved_basis_fails_verification(self):
        self.round_eight(eligible=())
        self.data['lanes'][0]['source_identity_sha256']='0'*64
        self.advance()
        left,right=self.data['lanes']
        self.assertEqual((left['status'],left['selection_basis']),('feedback_requested','no_safe_source'))
        self.assertEqual(right['selection_basis'],'own_original')
        self.assertIsNone(self.data['branch_decisions'][-1]['next_sources'][0])

    def final_requests(self,rows):
        for i,r in enumerate(rows):
            p=branch.final_request_path(self.out,r['run_id'])
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text(json.dumps(dict(schema='phyrc-atlas-operator-close-v1',run_id=r['run_id'],
                requested_utc='fixture',request_step=r['step']-4,max_additional_actions=1,request_id='same-final',
                status='acknowledged',target_step=r['step'],frame_sha256=('a','b')[i]*64)))

    def test_explicit_physical_terminal_reconciles_waiting_peers_while_drained_without_substitution(self):
        rows=self.round_eight(gains={'left':12,'right':5})
        self.final_requests(rows)
        self.data['collection_window']['status']='drained'
        def offline():
            return branch.reconcile_queued_continuity(self.data,self.out,atlas.fresh,self.read,atlas.stamp)
        self.assertTrue(offline())
        self.assertFalse(offline())
        decision=self.data['branch_decisions'][-1]
        self.assertTrue(decision['operator_final_only'])
        self.assertEqual(decision['outcome'],'operator_final_terminals')
        for i,lane in enumerate(self.data['lanes']):
            plan=decision['lane_sources'][lane['lane']]
            self.assertTrue(plan['operator_final_only'])
            self.assertEqual(len(plan['candidates']),1)
            self.assertEqual((lane['selection_basis'],lane['source_run'],lane['source_checkpoint_step']),
                             ('operator_final_terminal',rows[i]['run_id'],rows[i]['step']))
            self.assertTrue(lane['post_action_review_pending'])
            held=branch.retry_failed_start(self.data,dict(lane,status='closed',step=0,source_restore_rejected=True),
                                             self.out,atlas.fresh,self.read,atlas.stamp)
            self.assertEqual(held['status'],'feedback_requested')
            self.assertEqual(held['run_id'],lane['run_id'])
        self.assertEqual(self.data['collection_window']['status'],'drained')

    def test_exact_final_requires_real_receipt_never_uses_prior_gain_or_peer(self):
        for failure in ('missing','unacknowledged','different_step','unsafe'):
            with self.subTest(failure):
                baseline=deepcopy(self.data)
                rows=self.round_eight(eligible=('right',) if failure=='unsafe' else ('left','right'),gains={'left':6})
                self.final_requests(rows)
                path=branch.final_request_path(self.out,rows[0]['run_id'])
                if failure=='missing': path.unlink()
                elif failure in ('unacknowledged','different_step'):
                    note=self.read(path)
                    note.update({'status':'requested'} if failure=='unacknowledged' else {'target_step':11})
                    path.write_text(json.dumps(note))
                self.advance()
                left,right=self.data['lanes']
                self.assertEqual((left['status'],left['selection_basis']),('feedback_requested','no_safe_source'))
                self.assertEqual(right['selection_basis'],'operator_final_terminal')
                self.assertNotIn(left['run_id'],self.data['branch_decisions'][-1]['next_sources'])
                self.data=baseline

    def test_explicit_request_supersedes_already_reconciled_natural_decision_only_if_untouched(self):
        rows=self.round_eight()
        self.advance()
        self.assertFalse(self.data['branch_decisions'][-1].get('operator_final_only'))
        self.final_requests(rows)
        self.assertTrue(branch.reconcile_queued_continuity(self.data,self.out,atlas.fresh,self.read,atlas.stamp))
        self.assertTrue(self.data['branch_decisions'][-1]['operator_final_only'])
        self.assertEqual(len(self.data['branch_decisions']),1)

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
