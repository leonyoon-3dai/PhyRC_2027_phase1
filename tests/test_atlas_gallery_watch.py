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
