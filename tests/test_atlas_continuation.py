import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from participant.ops import atlas_continuation as continuation
from participant.ops import atlas_gate_practice as gates, atlas_restore_practice as practice


def validated(gate='one_wrist', sides=('left_wrist',), sha='slot'):
    views = ['overview','robot_0_head']
    proofs = [dict(side=side,views=views,side_relation='cuff_seated',correct_anatomical_sleeve=True,
                   sleeve_path='opening_A' if side=='left_wrist' else 'opening_B',
                   traced_fingertip_inside_sleeve=True,cuff_encircles_wrist=True,
                   retained_after_settle=True,visual_trace='actual cuff encloses traced wrist') for side in sides]
    hashes = {name:name+'-test-sha' for name in ('source.jpg','restored.jpg','moved.jpg','settled.jpg','replayed.jpg')}
    proof = dict(slot_sha256=sha,checkpoint_step=197,frame_sha256=dict(hashes),verdict='retained',
                 wrist_relation='cuff_seated',views=views,wrist_proofs=proofs,left_retained_throughout=True)
    return dict(source_run='atlas-demo0015-a01',gate=gate,status='validated',slot_sha256=sha,
                checkpoint_step=197,finished_utc='now',source_kind='stabilized_earned_slot',
                public_frame_sha256=hashes, wrist_restore_proof=proof)


class ContinuationTests(unittest.TestCase):
    def test_pilot2_replay_requires_pinned_episode_and_all_five_frames_before_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            starts = out/'atlas-practice'
            path = starts/gates.PILOT2_RUN/'one_wrist-000698/report.json'
            slot = path.parent/'retry-002/replay/checkpoints/milestone-one_wrist-000698/slot_milestone-one_wrist-000698.npz'
            slot.parent.mkdir(parents=True)
            slot.write_bytes(b'test replay state')
            receipt_path = slot.parent/'receipt.json'
            receipt = dict(slot_sha256=gates.sha256(slot),observation_step=698)
            practice.write(receipt_path,receipt)
            source = validated(sha=receipt['slot_sha256'])
            source.update(source_run=gates.PILOT2_RUN,source_kind=gates.PILOT2_KIND,checkpoint_step=698,
                          fresh_evaluation=False,settled_step=698,slot_receipt_sha256=gates.sha256(receipt_path),
                          slot_path='/output/'+slot.relative_to(out).as_posix(),attempt=2)
            for name in source['public_frame_sha256']:
                (path.parent/name).write_bytes(name.encode())
                source['public_frame_sha256'][name] = gates.sha256(path.parent/name)
            source['wrist_restore_proof'].update(checkpoint_step=698,frame_sha256=dict(source['public_frame_sha256']))
            pin = practice.read(practice.ROOT/'docs/active/20261125-demo1-18-private-backup.json')
            original = next(r for r in pin['runs'] if r['run_id']==gates.PILOT2_RUN)
            source['pilot_source'] = dict(dataset='phyrc-dressing-pilot-45',demo=2,source_run=gates.PILOT2_RUN,
                source_step=698,repo_id=pin['repo_id'],revision=pin['revision'],archive_sha256=original['archive']['sha256'],
                frames_sha256=original['review_frames']['sha256'],manifest_sha256=original['manifest_sha256'],
                source_commit='275ef4b57458e2bdc86014677c3caaee1dff971d',policy_sha256=gates.PILOT2_POLICY_SHA,
                validated_transitions=2195,source_frame_sha256=source['public_frame_sha256']['source.jpg'])
            source['replay_lineage'] = dict(parent_attempt=gates.PILOT2_RUN,source_group=gates.PILOT2_RUN,
                source_steps=2195,replay_steps=698,source_policy_sha256=gates.PILOT2_POLICY_SHA)
            drift = dict(grip_intent_matches=True,grasp_pose_base_translation_m=[0,0],base_pose_world_translation_m=[0,0],
                         grasp_pose_base_rotation_deg=[0,0],base_pose_world_rotation_deg=[0,0])
            source.update(original_to_replayed=drift,reset_drift=drift,probe_motion=dict(grasp_lift_m=[.005,.005]),
                          probe_action=[[0,0,0,.20],[0,0,0,.20]],review=dict(views=['overview','robot_0_head'],
                              same_contact='retained',after_motion='retained',evidence='tracked left cuff'))
            with (patch.object(practice,'OUT',out),patch.object(practice,'PRACTICE',starts),
                  patch.object(continuation,'CONTINUATIONS',out/'atlas-continuations'),
                  patch.object(gates,'verify_checkpoint',return_value=receipt),
                  patch.object(gates,'PILOT2_FRAME_SHA',source['public_frame_sha256']['source.jpg'])):
                practice.write(path,source)
                self.assertEqual(continuation.select_start(),(path,'anchor_left_present_right'))
                source['pilot_source']['revision'] = 'wrong'
                practice.write(path,source)
                self.assertIsNone(continuation.select_start())
                source['pilot_source']['revision'] = pin['revision']
                practice.write(path,source)
                (path.parent/'replayed.jpg').write_bytes(b'differs from the reviewed frame')
                self.assertIsNone(continuation.select_start())

    def test_selection_advances_only_from_validated_anatomical_left_and_changes_failed_method(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            starts = out / 'atlas-practice'
            runs = out / 'atlas-continuations'
            hand = starts / 'atlas-demo0015-a01' / 'carried_to_hands-000177' / 'stabilized' / 'report.json'
            hand.parent.mkdir(parents=True)
            practice.write(hand, validated(gate='carried_to_hands'))
            wrist = hand.parent.parent.parent / 'earned-one_wrist-hash' / 'report.json'
            wrist.parent.mkdir()
            practice.write(wrist, validated(sides=('right_wrist',)))
            advanced = wrist.parent.parent / 'earned-both_wrists-both' / 'report.json'
            advanced.parent.mkdir()
            practice.write(advanced, validated(gate='both_wrists',sides=('left_wrist',),sha='both'))
            first = runs / 'atlas-demo0028-a01' / 'report.json'
            first.parent.mkdir(parents=True)
            with (patch.object(practice, 'PRACTICE', starts), patch.object(continuation, 'CONTINUATIONS', runs),
                  patch.object(gates, 'source_report', side_effect=lambda path, **kw: practice.read(path))):
                self.assertIsNone(continuation.select_start())
                practice.write(wrist, validated())
                self.assertEqual(continuation.select_start(), (wrist, 'anchor_left_present_right'))
                for i, method in enumerate(continuation.WRIST_METHODS):
                    path = runs / f'atlas-demo{28+i*2:04d}-a01' / 'report.json'
                    path.parent.mkdir(exist_ok=True)
                    self.assertEqual(continuation.select_start(),(wrist,method))
                    practice.write(path, dict(source_slot_sha256='slot', target='both_wrists', status='lost',
                                              method=method, finished_utc='now', acknowledged_steps=6))
                self.assertIsNone(continuation.select_start())
                practice.write(advanced, validated(gate='both_wrists',sides=('left_wrist','right_wrist'),sha='both'))
                self.assertEqual(continuation.select_start(), (advanced, 'supported_progress'))

    def test_verified_hand_fallback_yields_to_left_and_retries_on_physical_evidence(self):
        hand = validated(gate='carried_to_hands')
        hand.update(public_source_review=dict(gate='carried_to_hands', verdict='retained',views=['overview','robot_0_head']),
                    review=dict(same_contact='retained',after_motion='retained',views=['robot_0_head','robot_0_wrist']))
        self.assertTrue(continuation.qualified_parent(hand))
        self.assertEqual(continuation.target_for('carried_to_hands'),'one_wrist')
        self.assertIsNone(continuation.target_for('opening_lifted'))
        self.assertEqual(continuation.select_method('one_wrist',[]),'left_sleeve_reveal_from_hands')
        prior = [(Path(str(i)), dict(method=m,acknowledged_steps=7,finished_utc=str(i),
                  last_review=dict(wrist_relation='fingertip_outside', evidence='right fingertip outside')))
                 for i,m in enumerate(continuation.WRIST_METHODS)]
        repeated = continuation.select_method('both_wrists',prior)
        self.assertIn('--retry-',repeated)
        self.assertNotEqual(prior[-1][1]['method'],repeated.partition('--retry-')[0])
        hand['review']['same_contact']='uncertain'
        self.assertFalse(continuation.qualified_parent(hand))

    def test_prep_wrist_review_requires_actual_anatomical_left_even_if_right_is_seated(self):
        actor=Mock()
        report=validated(sides=('right_wrist',))['wrist_restore_proof']
        report['evidence']='right cuff visible'
        actor.invoke.return_value=dict(decision=report)
        with patch.object(practice,'make_actor',return_value=actor):
            checked=continuation.review_motion(Path('/tmp/c-review-test'),'one_wrist','left enters',0,5,7)
            self.assertEqual(checked['verdict'],'uncertain')
            self.assertEqual(checked['seated_wrists'],['right_wrist'])
            self.assertFalse(checked['source_anchor_lost'])
        report=validated(sides=('left_wrist','right_wrist'))['wrist_restore_proof']
        report.update(evidence='both sleeves seated',left_retained_throughout=False)
        actor.invoke.return_value=dict(decision=report)
        with patch.object(practice,'make_actor',return_value=actor):
            self.assertEqual(continuation.review_motion(Path('/tmp/c-review-test'),'both_wrists','compare',0,5,7)['verdict'],'uncertain')

    def test_wrong_sleeve_stale_slot_or_unverified_stabilization_cannot_start(self):
        for key,value in (('slot_sha256','other'),('checkpoint_step',13),('left_retained_throughout',False)):
            source=validated()
            source['wrist_restore_proof'][key]=value
            self.assertFalse(continuation.qualified_parent(source))
        for key,value in (('correct_anatomical_sleeve',False),('traced_fingertip_inside_sleeve',False),
                          ('views',['overview']),('sleeve_path','unresolved')):
            source=validated()
            source['wrist_restore_proof']['wrist_proofs'][0][key]=value
            self.assertFalse(continuation.qualified_parent(source))
        source=validated()
        del source['wrist_restore_proof']['frame_sha256']['replayed.jpg']
        self.assertFalse(continuation.qualified_parent(source))
        source=validated(gate='both_wrists',sides=('left_wrist','right_wrist'))
        source['wrist_restore_proof']['wrist_proofs'][1]['sleeve_path']='opening_A'
        self.assertFalse(continuation.qualified_parent(source))

    def test_heldout_cutoff_during_resource_wait_never_allocates_physics(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            folder = out / 'atlas-continuations/atlas-demo0030-a01'
            folder.mkdir(parents=True)
            parent = out / 'parent.json'
            practice.write(parent, {})
            source = validated()
            with (patch.object(practice, 'OUT', out), patch.object(gates, 'source_report', return_value=source),
                  patch.dict('os.environ', {}), patch.object(continuation, 'prior_evidence', return_value=[]),
                  patch.object(practice, 'resources', return_value={}), patch.object(practice, 'has_headroom', return_value=False),
                  patch.object(practice, 'check_window', side_effect=[None, practice.WindowClosed('drain')]),
                  patch.object(continuation.time, 'sleep'), patch.object(gates, 'execute_trial') as worker):
                self.assertEqual(continuation.run(folder, parent, 'anchor_left_present_right'), 'stopped_by_window')
                worker.assert_not_called()
            state = practice.read(folder / 'state.json')
            self.assertEqual((state['status'], state['reason'], state['step']), ('closed', 'stopped_by_window', 0))
            self.assertFalse(state['physical_started'])
            self.assertFalse(state['fresh_evaluation'])

    def test_atomic_state_distinguishes_observed_reset_without_motion_from_an_earned_wrist(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'atlas-demo0030-a01'
            folder.mkdir()
            report = dict(status='uncertain', finished_utc='now', method='anchor_left_present_right',
                          acknowledged_steps=0, physical_started=True, source_run='atlas-demo0015-a01',
                          source_gate='one_wrist', checkpoint_step=197, source_slot_sha256='abc',
                          parent_report='source/report.json', target='both_wrists',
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
            self.assertEqual((state['verified_stage'],state['source_transitions']),('both_wrists',[0,7]))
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
