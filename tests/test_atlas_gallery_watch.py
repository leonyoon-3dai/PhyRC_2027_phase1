import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from participant.ops import watch_atlas_gallery as watch


class Response(io.BytesIO):
    def __init__(self, status, body=b'', **headers):
        super().__init__(body)
        self.status = status
        self.headers = headers


class Site:
    """Exercise the same immutable uploads and ETag preconditions as the Site."""
    def __init__(self):
        self.doc = watch.gallery.ordered_catalog([], {})
        self.etag = '"1"'
        self.media = {}
        self.requests = []
        self.before_cas = None
        self.reject_media_for = None

    def request(self, method, path, *, body=None, headers=None):
        self.requests.append((method, path))
        if path == watch.publisher.CATALOG:
            if method == 'GET':
                return Response(200, json.dumps(self.doc).encode(), ETag=self.etag)
            if self.before_cas:
                self.before_cas()
                self.before_cas = None
            if headers['If-Match'] != self.etag:
                return Response(412)
            self.doc = json.loads(body)
            self.etag = '"' + hashlib.sha256(body).hexdigest() + '"'
            return Response(201)
        if method == 'PUT':
            if self.reject_media_for and self.reject_media_for in path:
                return Response(413)
            data = body.read()
            self.media[path] = data
            assert hashlib.sha256(data).hexdigest() == headers['X-Atlas-SHA256']
            return Response(201)
        if path not in self.media:
            return Response(404)
        data = self.media[path]
        return Response(200, **{'Content-Length': str(len(data)), 'X-Atlas-SHA256': hashlib.sha256(data).hexdigest()})


class GalleryWatchTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.stage = self.root / 'stage'
        (self.stage / 'media').mkdir(parents=True)
        self.site = Site()

    def row(self, n, attempt=1, **kwargs):
        return dict(demo=n, attempt=attempt, run_id=f'atlas-demo{n:04d}-a{attempt:02d}', status='closed',
                    step=2, qc=True, **kwargs)

    def encode(self, entry, source, dest, assets):
        if source.read_bytes() == b'bad':
            raise ValueError('corrupt video')
        fields = {}
        for suffix, name in [('gif', 'gif'), ('jpg', 'poster')]:
            local = dest / ('test.' + suffix)
            local.write_bytes(entry['id'].encode() + suffix.encode())
            fields[name] = watch.gallery.asset(local, dest, entry['id'], assets)
        return fields

    def sync(self, rows):
        state = self.root / 'state.json'
        state.write_text(json.dumps(dict(dataset='PhyRC Dressing Atlas', completed=rows)))
        return watch.sync(self.site, watch.completed(state, self.root), self.root, self.stage)

    def test_pending_and_corrupt_attempts_upgrade_without_blocking_ready_peers(self):
        ready, late, bad = self.row(8), self.row(4, 10), self.row(4, 2)
        for row, data in [(ready, b'ready'), (bad, b'bad')]:
            (self.root / (row['run_id'] + '.mp4')).write_bytes(data)
        with patch.object(watch.gallery, 'video_fields', side_effect=self.encode) as encode:
            self.assertFalse(self.sync([bad, late, ready]))
            demos = self.site.doc['demos']
            self.assertEqual([d['number'] for d in demos], [8, 4])
            self.assertEqual([r['id'] for r in demos[1]['attempts']], [late['run_id'], bad['run_id']])
            self.assertTrue(demos[0]['attempts'][0]['gif'])
            self.assertTrue(all('gif' not in r for r in demos[1]['attempts']))
            self.site.requests.clear()
            for row in [late, bad]:
                (self.root / (row['run_id'] + '.mp4')).write_bytes(b'recovered')
            self.assertTrue(self.sync([bad, late, ready]))
            self.assertEqual(encode.call_count, 4)
            self.assertFalse(any(ready['run_id'] in path for _, path in self.site.requests))
            self.assertEqual(len(self.site.media), 6)
            self.assertEqual(list((self.stage / 'media').iterdir()), [])

    def test_archiving_a_terminal_slot_does_not_promote_its_run(self):
        row = self.row(39, group_id='G3', branch_round=4, display_id='G3-004-L', start_mode='checkpoint',
                       end_validation={'qualified': True},
                       terminal_slot={'saved': True, 'step': 2, 'sha256': 'b'*64, 'slot_path': '/private'})
        self.assertTrue(self.sync([row]))
        card = self.site.doc['demos'][0]['attempts'][0]
        self.assertEqual(card['terminal_slot'], {'saved': True, 'step': 2, 'sha256': 'b'*64})
        self.assertFalse(card['end_source_promoted'])
        self.assertNotIn('slot_path', json.dumps(card))
        row['verified_end_source'] = f"atlas-continuations/{row['run_id']}/end-source.json"
        self.assertTrue(self.sync([row]))
        card = self.site.doc['demos'][0]['attempts'][0]
        self.assertTrue(card['end_source_promoted'])
        self.assertNotIn('end-source.json', json.dumps(card))
        del row['terminal_slot']
        self.assertTrue(self.sync([row]))
        self.assertEqual(card['terminal_slot'], self.site.doc['demos'][0]['attempts'][0]['terminal_slot'])
        row['terminal_slot'] = {'saved': True, 'step': 2, 'sha256': 'c'*64}
        self.assertFalse(self.sync([row]))
        self.assertEqual(card, self.site.doc['demos'][0]['attempts'][0])

    def test_manually_reconstructed_source_has_a_distinct_start(self):
        row = self.row(39, group_id='G3', branch_round=4, display_id='G3-004-L', start_mode='checkpoint',
                       source_kind='reconstructed_terminal', source_run='atlas-demo0035-a01',
                       source_checkpoint_step=9, historical_source_run='atlas-demo0026-a01', historical_prefix_steps=239)
        self.assertTrue(self.sync([row]))
        saved = self.site.doc['demos'][0]['attempts'][0]
        self.assertIn('35번 종료 자세 재현 슬롯', saved['start'])
        self.assertIn('원본 종료 9전이', saved['start'])
        self.assertIn('26번 원본 239전이 재생', saved['start'])
        self.assertNotIn('terminal_slot', saved)
        self.assertFalse(saved['end_source_promoted'])

    def test_recorded_terminal_and_independent_garment_entry_evidence(self):
        row = self.row(39, group_id='G3', branch_round=4, display_id='G3-004-L', start_mode='checkpoint',
                       source_kind='recorded_terminal', source_run='atlas-demo0037-a01', source_checkpoint_step=9,
                       wrist_levels={'left_wrist':0, 'right_wrist':0}, diagnostic={
                           'garment_entry_levels':{'left_wrist':1,'right_wrist':0},
                           'garment_entry_states':{'left_wrist':'fingertips_inside','right_wrist':'covered_only','extra':'private'}})
        old = self.row(35, group_id='G3', branch_round=2, display_id='G3-002-L', start_mode='checkpoint')
        self.assertTrue(self.sync([row,old]))
        cards = {d['number']:d['attempts'][0] for d in self.site.doc['demos']}
        self.assertIn('37번 원본 종료 슬롯 · 운영자 지정',cards[39]['start'])
        self.assertEqual(cards[39]['garment_entry_levels'], {'left_wrist':1,'right_wrist':0})
        self.assertEqual(cards[39]['garment_entry_states'], {'left_wrist':'fingertips_inside','right_wrist':'covered_only'})
        self.assertEqual(cards[39]['wrist_levels'], {'left_wrist':0,'right_wrist':0})
        self.assertFalse(cards[39]['end_source_promoted'])
        self.assertFalse(cards[39]['scoreValid'])
        self.assertNotIn('garment_entry_levels',cards[35])
        self.assertNotIn('garment_entry_states',cards[35])

    def test_g4_preserves_periodic_lineage_and_joint_diagnosis_in_gallery(self):
        row = self.row(72, lane='right', group_id='G4', branch_round=20, display_id='G4-001-R',
                       start_mode='checkpoint', source_kind='recorded_terminal', periodic_source=True,
                       source_run='atlas-demo0070-a01', source_checkpoint_step=100,
                       garment_entry_levels={'left_wrist': 1, 'right_wrist': 0})
        self.assertTrue(self.sync([row]))
        card = self.site.doc['demos'][0]['attempts'][0]
        self.assertEqual((card['group_id'], card['display_id'], card['branch_round']), ('G4', 'G4-001-R', 20))
        self.assertIn('70번 주기 저장 슬롯 · 운영자 지정', card['start'])
        self.assertTrue(card['periodic_source'])
        self.assertEqual(card['garment_entry_levels'], row['garment_entry_levels'])

    def test_g5_preserves_group_identity_and_pinned_periodic_origin_in_gallery(self):
        row=self.row(79,lane='left',group_id='G5',branch_round=24,display_id='G5-001-L',
                     start_mode='checkpoint',source_kind='recorded_terminal',periodic_source=True,
                     source_run='atlas-demo0069-a01',source_checkpoint_step=100,
                     garment_entry_levels={'left_wrist':1,'right_wrist':0})
        self.assertTrue(self.sync([row]))
        card=self.site.doc['demos'][0]['attempts'][0]
        self.assertEqual((card['group_id'],card['display_id'],card['branch_round']),('G5','G5-001-L',24))
        self.assertIn('69번 주기 저장 슬롯 · 운영자 지정',card['start'])
        self.assertEqual(card['garment_entry_levels'],row['garment_entry_levels'])
        self.assertFalse(card['end_source_promoted'])

    def test_named_white_stripe_is_published_only_from_new_independent_fields(self):
        row = self.row(47, group_id='G3', branch_round=8, display_id='G3-008-L', start_mode='checkpoint')
        old = self.row(45, group_id='G3', branch_round=7, display_id='G3-007-L', start_mode='checkpoint')
        cameras = ['robot_1_head','robot_1_wrist']
        row['diagnostic'] = {'white_stripe_progress':{
            'left_wrist':{'state':'narrowing','ordinal':2,'views':cameras,'cumulative':True,'other':'private'},
            'right_wrist':{'state':'covered','ordinal':1,'views':['robot_0_head'],'cumulative':False}}}
        self.assertTrue(self.sync([row,old]))
        records = {d['number']:d['attempts'][0] for d in self.site.doc['demos']}
        self.assertNotIn('white_stripe_progress',records[45])
        self.assertEqual(records[47]['white_stripe_progress'],{'left_wrist':dict(state='narrowing',ordinal=2,views=cameras,cumulative=True)})
        self.assertFalse(records[47]['end_source_promoted'])
        row['diagnostic']['white_stripe_progress']['right_wrist']['views'].append('robot_0_wrist')
        self.assertTrue(self.sync([row,old]))
        right=self.site.doc['demos'][0]['attempts'][0]['white_stripe_progress']['right_wrist']
        self.assertEqual(right['state'],'covered')
        self.assertEqual(watch.gallery.stripe_label(right),'손목부터 1번째 흰 줄 · 노란 밑단이 덮음')
        retained=dict(records[47]['white_stripe_progress']['left_wrist'],new_narrowing=False)
        self.assertIn('앞선 프레임보다 좁은 간격 유지',watch.gallery.stripe_label(retained))

    def test_physical_forearm_review_preserves_three_actual_boundaries(self):
        row = self.row(45, group_id='G3', branch_round=7, display_id='G3-007-L', start_mode='checkpoint',
                       diagnostic=dict(start_step=0, action_end_step=1, settled_step=2, forearm_evidence={
                           'left_wrist':dict(before_fraction=.1, immediate_fraction=.4, settled_fraction=.3,
                                             edge_kind='hem', tension_lost=True, retained_after_settle=False,
                                             extra_private_path='/private'),
                           'right_wrist':dict(before_fraction=-1, immediate_fraction=.99, settled_fraction=2)}))
        self.assertTrue(self.sync([row]))
        saved=self.site.doc['demos'][0]['attempts'][0]['forearm_motion']
        self.assertEqual(saved['steps'],[0,1,2])
        self.assertTrue(saved['sides']['left_wrist']['tension_lost'])
        self.assertNotIn('extra_private_path',saved['sides']['left_wrist'])
        self.assertNotIn('settled_fraction',saved['sides']['right_wrist'])
        self.assertEqual(saved['sides']['right_wrist']['before_fraction'],-1)

    def test_terminal_absent_unknown_and_wrong_step_are_distinct(self):
        missing = self.row(40, terminal_slot={'saved':False, 'step':2, 'reason':'private'})
        old = self.row(41)
        wrong = self.row(42, terminal_slot={'saved':True, 'step':1, 'sha256':'c'*64})
        self.assertTrue(self.sync([missing, old, wrong]))
        cards = {d['number']:d['attempts'][0] for d in self.site.doc['demos']}
        self.assertEqual(cards[40]['terminal_slot'], {'saved':False, 'step':2})
        for number in (41,42):
            self.assertNotIn('terminal_slot', cards[number])

    def test_matching_historical_finish_requires_the_actual_npz_bytes(self):
        row = self.row(26)
        run, key = row['run_id'], 'finish-000002'
        folder = self.root/'collections'/run
        checkpoint = folder/'checkpoints'/key
        checkpoint.mkdir(parents=True)
        slot = checkpoint/f'slot_{key}.npz'
        slot.write_bytes(b'saved pose')
        checksum = hashlib.sha256(slot.read_bytes()).hexdigest()
        (checkpoint/'receipt.json').write_text(json.dumps(dict(schema='phyrc-held-checkpoint-v1',
            run_id=run, source_group=run, key=key, observation_step=2, slot_bytes=10,
            slot_path='/output/' + slot.relative_to(self.root).as_posix(), slot_sha256=checksum)))
        (folder/'validation.json').write_text(json.dumps(dict(quality_passed=True, total_transitions=2,
                                                             validated_transitions=2)))
        (folder/'run_metadata.json').write_text(json.dumps(dict(source_group=run)))
        record = watch.gallery.terminal.archive_record(self.root, row)
        self.assertEqual(record, dict(saved=True, step=2, sha256=checksum))
        other = self.row(35, start_mode='checkpoint', branch_round=2)
        ledger = dict(completed=[row,other])
        self.assertEqual(watch.gallery.terminal.audit_historical_finishes(self.root,ledger),1)
        self.assertEqual(row['terminal_slot'], record)
        self.assertNotIn('terminal_slot', other)
        self.assertEqual(watch.gallery.terminal.audit_historical_finishes(self.root,ledger),0)
        slot.write_bytes(b'wrong pose')
        with self.assertRaises(ValueError):
            watch.gallery.terminal.archive_record(self.root, row)

    def test_paired_terminal_binds_run_receipt_and_final_frame_at_local_zero(self):
        row = dict(self.row(37, start_mode='checkpoint', branch_round=3), step=0)
        rid, group = row['run_id'], 'atlas-demo0026-a01'
        folder = self.root/'atlas-continuations'/rid
        key = 'terminal-000000'
        checkpoint = folder/'rollout/checkpoints'/key
        checkpoint.mkdir(parents=True)
        (folder/'frames').mkdir()
        frame = folder/'frames/000000.jpg'
        frame.write_bytes(b'physical R0')
        slot = checkpoint/f'slot_{key}.npz'
        slot.write_bytes(b'end slot bytes')
        digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        raw = dict(run_id=rid, key=key, source_group=group, observation_step=0, schema='phyrc-held-checkpoint-v1',
                   slot_path='/output/'+slot.relative_to(self.root).as_posix(), slot_bytes=slot.stat().st_size,
                   slot_sha256=digest(slot), simulation_time_s=3.0)
        receipt = checkpoint/'receipt.json'
        receipt.write_text(json.dumps(raw))
        manifest = dict(schema='phyrc-atlas-terminal-slot-v1', run_id=rid, source_group=group, saved=True,
                        physically_verified_end=False, step=0, sha256=digest(slot),
                        slot_path=slot.relative_to(self.root).as_posix(), receipt_sha256=digest(receipt),
                        frame_sha256=digest(frame), simulation_time_s=3.0)
        (folder/'terminal-slot.json').write_text(json.dumps(manifest))
        record = watch.gallery.terminal.archive_record(self.root, row)
        self.assertEqual(record, dict(saved=True, step=0, sha256=digest(slot)))
        frame.write_bytes(b'different R0')
        with self.assertRaises(ValueError):
            watch.gallery.terminal.archive_record(self.root, row)

    def test_checkpoint_lineage_survives_reconciliation_without_a_fresh_score(self):
        row = self.row(30, group_id='G3', display_id='G3-C002', start_mode='checkpoint',
                       source_run='atlas-demo0024-a02', source_continuation_run='atlas-demo0028-a01',
                       source_gate='first_supported_grasp', source_checkpoint_step=79,
                       target_gate='two_supported_grasps', evaluation_valid=True, score=5.0)
        self.assertTrue(self.sync([row]))
        saved = self.site.doc['demos'][0]['attempts'][0]
        self.assertEqual(saved['source_checkpoint_step'], 79)
        self.assertEqual(saved['source_continuation_run'], 'atlas-demo0028-a01')
        self.assertIsNone(saved['score'])
        self.assertFalse(saved['scoreValid'])
        self.assertIn('체크포인트', saved['start'])
        self.assertTrue(self.sync([row]))
        self.assertEqual(saved, self.site.doc['demos'][0]['attempts'][0])

    def test_regrouping_preserves_checkpoint_provenance_and_immutable_media(self):
        old = self.row(28, attempt=4, group_id='G3', display_id='G3-C001', start_mode='checkpoint',
                       source_run='atlas-demo0021-a01', source_checkpoint_step=219, source_gate='carried_to_hands',
                       target_gate='one_wrist', evaluation_valid=False)
        (self.root / (old['run_id'] + '.mp4')).write_bytes(b'old recording')
        with patch.object(watch.gallery, 'video_fields', side_effect=self.encode) as encode:
            self.assertTrue(self.sync([old]))
            prior = self.site.doc['demos'][0]['attempts'][0]
            prior.update(group_id='G3', display_id='G3-C001')
            first = prior.copy()
            assets = self.site.doc['assets'].copy()
            self.assertTrue(self.sync([old]))
            current = self.site.doc['demos'][0]['attempts'][0]
            self.assertEqual(current, {**first, 'group_id':'G2', 'display_id':'G2-028'})
            self.assertEqual(self.site.doc['assets'], assets)
            self.assertEqual(encode.call_count, 1)

    def test_private_startup_record_removes_only_its_empty_public_placeholder(self):
        aborted = {**self.row(28), 'step': 0, 'qc': False, 'reason': 'technical_interruption'}
        observed = {**aborted, 'attempt': 2, 'run_id': 'atlas-demo0028-a02',
                    'physical_started': True, 'start_only_observation': True, 'reason': 'uncertain'}
        self.assertTrue(self.sync([aborted, observed]))
        self.assertEqual(len(self.site.doc['demos'][0]['attempts']), 2)
        aborted.update(physical_started=False, start_only_observation=False)
        self.assertTrue(self.sync([aborted, observed]))
        self.assertEqual([r['id'] for r in self.site.doc['demos'][0]['attempts']], [observed['run_id']])
        self.assertTrue(self.sync([aborted]))
        self.assertEqual([r['id'] for r in self.site.doc['demos'][0]['attempts']], [observed['run_id']])

    def test_operator_stop_with_only_the_inherited_stage_is_not_target_progress(self):
        entry = dict(first=0, last=0, start_mode='checkpoint', source_gate='carried_to_hands',
                     verified_stage='carried_to_hands', target_gate='one_wrist')
        self.assertTrue(watch.gallery.retractable_start(entry))
        self.assertFalse(watch.gallery.retractable_start({**entry, 'verified_stage': 'one_wrist'}))
        self.assertFalse(watch.gallery.retractable_start({**entry, 'start_only_observation': True}))

    def test_restart_after_cas_race_reuses_staged_encode_and_preserves_remote_only_attempt(self):
        row = self.row(9)
        (self.root / (row['run_id'] + '.mp4')).write_bytes(b'ready')
        def concurrent_publisher():
            self.site.doc = watch.gallery.ordered_catalog([watch.gallery.validated_summary(self.row(20))], {})
            self.site.etag = '"changed"'
        self.site.before_cas = concurrent_publisher
        with patch.object(watch.gallery, 'video_fields', side_effect=self.encode) as encode:
            with self.assertRaises(watch.publisher.PublishError):
                self.sync([row])
            self.assertTrue(list(self.stage.glob('*.json')))
            self.assertTrue(self.sync([row]))
            self.assertEqual([d['number'] for d in self.site.doc['demos']], [20, 9])
            self.assertEqual(encode.call_count, 1)
            self.assertEqual(list(self.stage.glob('*.json')), [])
            self.site.requests.clear()
            self.assertTrue(self.sync([row]))
            self.assertEqual(self.site.requests, [('GET', watch.publisher.CATALOG)])

    def test_idle_and_active_only_state_changes_do_not_touch_remote(self):
        state = self.root / 'state.json'
        def save(step):
            state.write_text(json.dumps(dict(dataset='PhyRC Dressing Atlas', completed=[],
                                             lanes=[dict(run_id='active', step=step)])))
        save(0)
        args = SimpleNamespace(output=self.stage, state=state, media_dir=self.root, interval=5, once=False)
        ticks = iter([1, 2])
        def tick(_):
            save(next(ticks))
        with patch.object(watch.time, 'sleep', side_effect=tick), self.assertRaises(StopIteration):
            watch.watch(args, self.site)
        self.assertEqual(self.site.requests, [('GET', watch.publisher.CATALOG)])

    def test_rejected_media_does_not_block_peer_and_valid_scores_survive_incomplete_state(self):
        blocked, ready = self.row(18), self.row(20)
        for row in (blocked, ready):
            (self.root / (row['run_id'] + '.mp4')).write_bytes(b'video')
        self.site.reject_media_for = blocked['run_id']
        with patch.object(watch.gallery, 'video_fields', side_effect=self.encode) as encode:
            self.assertFalse(self.sync([blocked, ready]))
            self.assertTrue(self.site.doc['demos'][0]['attempts'][0]['gif'])
            self.assertNotIn('gif', self.site.doc['demos'][1]['attempts'][0])
            self.site.reject_media_for = None
            self.assertTrue(self.sync([blocked, {**ready, 'observation': 'corrected', 'evaluation_valid': True,
                                                 'score': 5, 'dressing_success': False}]))
            self.assertTrue(self.sync([blocked, ready]))
            archived = self.site.doc['demos'][0]['attempts'][0]
            self.assertEqual(archived['observation'], 'corrected')
            self.assertTrue(archived['scoreValid'])
            self.assertEqual(archived['score'], 5)
            self.assertIs(archived['success'], False)
            self.assertEqual(encode.call_count, 2)
