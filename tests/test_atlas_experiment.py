from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from participant.ops import atlas_experiment as ex
from participant.ops import dressing_atlas as atlas


def fresh(side, ordinal=0):
    demo = (15 if side == 'left' else 16) + 2 * ordinal
    return atlas.fresh(side, demo, 5, 'elbows')


def finish(row, actual_seed, cost=10, first='retained', reached=True):
    endpoint = dict(verdict='retained', wall_s=cost, actor_calls=cost//2, reviewer_calls=cost-cost//2)
    return dict(row, status='closed', qc=True, reset_verified=True, evaluation_valid=True,
                actual_seed=actual_seed, reason='recovery_exhausted', score=0,
                first_transport=dict(verdict=first, actual_steps=row['experiment']['first_transport_max_steps']),
                verified_landmarks={'two_supported_grasps': 40},
                transport_endpoint=endpoint if reached else None)


def cohort():
    data = dict(completed=[])
    for i in range(4):
        for side in ('right', 'left'):
            row = fresh(side, i)
            ex.assign(data, row, lambda: (['id'], 'grip cue'))
            cost = 8 if row['experiment']['arm'] == ex.CANDIDATE else 10
            data['completed'].append(finish(row, row['seed']+1, cost))
    return data


class Experiment(unittest.TestCase):
    def test_zero_step_continuity_restore_rejection_is_separate_from_inference_timeout(self):
        rid='atlas-demo0049-a01'
        row=dict(run_id=rid,demo=49,start_mode='checkpoint',selection_basis='own_terminal',
                 branch_round=9,source_identity_sha256='abc',branch_source='parent.json')
        with TemporaryDirectory() as tmp,patch.object(atlas,'OUT',Path(tmp)):
            path=Path(tmp)/'atlas-continuations'/rid
            (path/'frames').mkdir(parents=True)
            (path/'frames/000000.jpg').write_bytes(b'frame')
            for verdict in ('uncertain','technical_interruption'):
                atlas.write(path/'state.json',dict(run_id=rid,status='closed',step=0,physical_started=True,reason=verdict))
                atlas.write(path/'report.json',dict(run_id=rid,finished_utc='time',source_identity_sha256='abc',
                    source_restore_rejected=verdict=='uncertain',source_check={'verdict':verdict}))
                closed=dict(row)
                with patch('participant.ops.atlas_branch_source.read_source',return_value={}),patch.object(atlas,'sha256',return_value='abc'):
                    atlas.closeout(closed,{})
                self.assertEqual(bool(closed.get('source_restore_rejected')),verdict=='uncertain')
            with patch('participant.ops.atlas_branch_source.read_source',side_effect=ValueError('changed receipt')):
                closed=dict(row)
                atlas.closeout(closed,{})
                self.assertTrue(closed['source_restore_rejected'])

    def test_asynchronous_lane_order_crosses_arms_and_freezes_context_across_heldout(self):
        data = dict(completed=[])
        context = Mock(return_value=(['edge'], 'old frozen context'))
        left, right, later = fresh('left'), fresh('right'), fresh('right', 1)
        ex.assign(data, right, context)
        ex.assign(data, later, context)
        ex.assign(data, left, context)
        self.assertEqual([r['seed'] for r in (right, later, left)], [240, 435, 240])
        self.assertEqual([r['method'] for r in (right, later, left)], [8, 7, 7])
        l = atlas.trial_prompt(left, [dict(lane='left', observation='forbidden previous observation')])
        r = atlas.trial_prompt(right, [])
        self.assertEqual(l.replace(atlas.PLANS[7][1], ''), r.replace(atlas.PLANS[8][1], ''))
        self.assertNotIn('forbidden', l)
        self.assertIn(ex.WRIST_ROUTE, l)
        self.assertIn(ex.WRIST_ROUTE, r)
        self.assertEqual(data['skill_experiment']['common_protocol']['application'], 'before_launch')
        self.assertNotIn('feedback', left)
        context.return_value = (['different'], 'new context')
        heldout = fresh('right', 2)
        ex.assign(data, heldout, context)
        self.assertEqual(heldout['skill_cards'], ['edge'])
        self.assertEqual(heldout['experiment']['role'], 'heldout')
        context.assert_called_once()
        retry = atlas.successor(dict(right, reason='reviewer_error'), [])
        ex.assign(data, retry, context)
        self.assertEqual(retry['experiment'], right['experiment'])
        self.assertEqual(retry['skill_cards'], right['skill_cards'])
        self.assertEqual(retry['demo'], right['demo'])

    def test_incomplete_or_failed_waypoint_cannot_promote_even_with_retained_short_probe(self):
        data = cohort()
        data['completed'].pop()
        ex.update_decisions(data, atlas.PROGRESS_ENDS)
        self.assertEqual(data['skill_experiment']['decisions'], [])
        data = cohort()
        for row in data['completed']:
            row['transport_endpoint'] = None
        ex.update_decisions(data, atlas.PROGRESS_ENDS)
        decision = data['skill_experiment']['decisions'][0]
        self.assertEqual(decision['default_arm'], ex.BASELINE)
        self.assertEqual(decision['evidence']['heldout'], 'insufficient_common_waypoint_evidence')

    def test_unexercised_cap_cannot_promote(self):
        data = cohort()
        for row in data['completed']:
            row['first_transport']['actual_steps'] = 4
        ex.update_decisions(data, atlas.PROGRESS_ENDS)
        decision = data['skill_experiment']['decisions'][0]
        self.assertEqual(decision['default_arm'], ex.BASELINE)
        self.assertEqual(decision['evidence']['heldout'], 'no_observed_transport_length_contrast')

    def test_actual_seeds_and_external_feedback_excluded(self):
        data = cohort()
        data['completed'][0]['actual_seed'] = 999
        data['completed'][3]['last_guidance'] = {'direction':'external'}
        data['completed'].append(dict(actual_seed=data['completed'][4]['actual_seed']))
        ex.update_decisions(data, atlas.PROGRESS_ENDS)
        pairs = data['skill_experiment']['pairs']
        self.assertEqual(pairs['0']['comparison']['status'], 'unmatched_actual_reset_or_lane')
        self.assertEqual(pairs['1']['comparison']['status'], 'ineligible_fresh_pair')
        self.assertEqual(pairs['2']['comparison']['status'], 'heldout_reset_previously_seen')
        self.assertEqual(data['skill_experiment']['default_arm'], ex.BASELINE)

    def test_promotion_applies_and_heldout_regression_rolls_back_after_audit(self):
        data = cohort()
        ex.update_decisions(data, atlas.PROGRESS_ENDS)
        self.assertEqual(data['skill_experiment']['default_arm'], ex.CANDIDATE)
        for i in range(4, 19):
            for side in ('left', 'right'):
                row = fresh(side, i)
                ex.assign(data, row, lambda: ([], ''))
                if i == 4:
                    self.assertEqual(row['experiment']['arm'], ex.CANDIDATE)
                if i in (15, 16, 17, 18):
                    self.assertEqual(row['experiment']['hypothesis_id'], 'transport_short')
                cost = 20 if i in (17, 18) and row['experiment']['arm'] == ex.CANDIDATE else 10
                data['completed'].append(finish(row, row['seed']+3, cost))
            ex.update_decisions(data, atlas.PROGRESS_ENDS)
        ex.update_decisions(data, atlas.PROGRESS_ENDS)
        self.assertEqual(len(data['skill_experiment']['decisions']), 4)
        self.assertEqual(data['skill_experiment']['default_arm'], ex.BASELINE)
        self.assertEqual(data['skill_experiment']['decisions'][-1]['evidence']['heldout'], 'regression')

    def test_deadline_anchors_at_first_launch_persists_and_drains_once(self):
        now = datetime(2026, 11, 30, 6, tzinfo=timezone.utc)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.multiple(atlas, ATLAS=root, LEDGER=root/'campaign.json', DRAIN=root/'drain.json'):
                atlas.write(root/'window-request.json', dict(id='a', duration_minutes=120))
                data = dict(completed=[])
                atlas.update_window(data, now)
                self.assertEqual(data['collection_window']['status'], 'armed')
                atlas.start_window(data, 'first', now)
                atlas.start_window(data, 'second', now + timedelta(minutes=1))
                atlas.write(atlas.LEDGER, data)
                data = atlas.read(atlas.LEDGER)
                atlas.update_window(data, now + timedelta(minutes=119))
                self.assertFalse(atlas.DRAIN.exists())
                atlas.update_window(data, now + timedelta(minutes=120))
                initial = atlas.read(atlas.DRAIN)
                self.assertEqual(data['collection_window']['first_run_id'], 'first')
                self.assertEqual(data['collection_window']['status'], 'draining')
                atlas.update_window(data, now + timedelta(minutes=121))
                self.assertEqual(atlas.read(atlas.DRAIN), initial)

    def test_continue_until_feedback_preserves_window_and_ignores_old_deadline_after_restore(self):
        now = datetime(2026, 11, 30, 5, tzinfo=timezone.utc)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.multiple(atlas, ATLAS=root, LEDGER=root/'campaign.json', DRAIN=root/'drain.json'):
                window = dict(id='live', status='armed', duration_minutes=120)
                data = dict(collection_window=window, lanes=[fresh('right')])
                atlas.start_window(data, 'original-worker', now)
                old_deadline = window['deadline_at']
                atlas.write(atlas.LEDGER,data)
                atlas.request_continuation(now)
                atlas.request_continuation(now)
                command = atlas.read(root/'window-continuation.json')
                atlas.update_window(data,now)
                self.assertEqual(len(window['control_history']), 1)
                self.assertEqual(window['control_history'][0]['previous_deadline_at'],old_deadline)
                self.assertEqual(window['control_history'][0]['previous_duration_minutes'],120)
                self.assertEqual((window['mode'],window['status'],window['deadline_at'],window['duration_minutes']),
                                 ('until_feedback','running',None,None))
                self.assertEqual((window['id'],window['first_run_id']),('live','original-worker'))
                # Replaying the same mailbox after a crash is idempotent.
                atlas.write(root/'window-continuation.json',command)
                data = atlas.read(atlas.LEDGER)
                atlas.update_window(data,now+timedelta(days=1))
                atlas.request_continuation(now+timedelta(days=1))
                self.assertEqual(len(data['collection_window']['control_history']),1)
                self.assertFalse(atlas.DRAIN.exists())
                # An explicit operator drain remains effective and survives a lost marker on restore.
                atlas.write(atlas.DRAIN,dict(reason='operator_requested',requested_at=now.isoformat()))
                atlas.update_window(data,now+timedelta(days=1))
                self.assertEqual(data['collection_window']['status'],'draining')
                self.assertEqual(data['collection_window']['drain_reason'],'operator_requested')
                atlas.DRAIN.unlink()
                atlas.update_window(atlas.read(atlas.LEDGER),now+timedelta(days=1))
                self.assertEqual(atlas.read(atlas.DRAIN)['reason'],'operator_requested')

    def test_stale_or_late_command_cannot_disarm_another_window(self):
        now = datetime(2026,11,30,5,tzinfo=timezone.utc)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.multiple(atlas, ATLAS=root, LEDGER=root/'campaign.json', DRAIN=root/'drain.json'):
                timer = (now+timedelta(hours=2)).isoformat()
                data = dict(collection_window=dict(id='live',status='running',deadline_at=timer))
                atlas.write(atlas.LEDGER,data)
                request = dict(id='old-request', window_id='previous', action='continue_until_feedback',
                               previous_deadline_at=timer)
                atlas.write(root/'window-continuation.json',request)
                atlas.update_window(data,now)
                self.assertEqual(data['collection_window']['deadline_at'],timer)
                self.assertEqual(data['last_window_control']['status'],'stale_or_draining')
                atlas.request_continuation(now)
                atlas.update_window(data,now+timedelta(hours=2))
                self.assertEqual(data['collection_window']['status'],'draining')
                self.assertEqual(data['collection_window']['deadline_at'],timer)
                self.assertTrue(atlas.DRAIN.exists())

    def test_registry_projection_separates_tagged_and_matched_trials_and_preserves_legacy_unknowns(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(atlas, 'ATLAS', root):
                base = dict(reuses=3, retained=0, bootstrap=True, distinct_reuse_seeds=[])
                path = root/'skills.json'
                atlas.write(path, dict(schema='atlas-public-skill-memory-v1', cards=dict(a=base)))
                v1 = atlas.skill_counts()
                self.assertEqual((v1['named_trials'], v1['matched_trials'], v1['retained_reuses']), (3, None, 0))
                r = dict(base, claimed_reuses=4, unmatched_claims=1, unqualified_claims=0, lost=2, uncertain=1)
                atlas.write(path, dict(schema='atlas-public-skill-memory-v2', cards=dict(a=r)))
                v2 = atlas.skill_counts()
                self.assertEqual((v2['named_trials'], v2['matched_trials'], v2['unmatched_claims']), (4, 3, 1))
                self.assertEqual((v2['lost_trials'], v2['uncertain_trials'], v2['retained_reuses']), (2, 1, 0))

    def test_clean_restore_can_resume_a_finished_window_without_live_projection(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = dict(ATLAS=root, LIVE=root/'live', LEDGER=root/'campaign.json', DRAIN=root/'drain.json')
            with patch.multiple(atlas, **paths), patch('sys.argv', ['scheduler', '--resume']):
                atlas.write(atlas.DRAIN, {'reason': 'collection_window_elapsed'})
                data = dict(lanes=[fresh('left'), fresh('right')], collection_window=dict(id='old', status='drained'))
                atlas.write(atlas.LEDGER, data)
                atlas.main()
                self.assertFalse(atlas.DRAIN.exists())
                atlas.update_window(data)
                self.assertFalse(atlas.DRAIN.exists())

    def test_explicit_resume_opens_a_new_continuous_window_for_prepared_retries(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = dict(ATLAS=root, LIVE=root/'live', LEDGER=root/'campaign.json', DRAIN=root/'drain.json')
            with patch.multiple(atlas, **paths), patch('sys.argv', ['scheduler', '--resume']):
                atlas.write(atlas.DRAIN, {'reason':'operator_requested'})
                data = dict(group_protocol=atlas.groups.PAIRED_PROTOCOL,
                            lanes=[dict(fresh(side), branch_round=8) for side in ('left','right')],
                            collection_window=dict(id='old',status='drained',mode='until_feedback'))
                atlas.write(atlas.LEDGER,data)
                atlas.update_window(data)
                self.assertEqual(data['collection_window']['status'],'drained')
                atlas.main()
                self.assertFalse(atlas.DRAIN.exists())
                atlas.update_window(data)
                self.assertEqual(data['collection_window']['status'],'armed')
                atlas.start_window(data,'test-run')
                self.assertEqual(data['collection_window']['status'],'running')
                self.assertIsNone(data['collection_window']['deadline_at'])
                self.assertEqual(data['past_collection_windows'][0]['id'],'old')

    def test_queued_migration_skips_inflight_and_existing_run_spec(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.multiple(atlas, ATLAS=root, DRAIN=root/'drain.json'), patch.object(
                    atlas, 'skill_context', return_value=([], '')) as build:
                running = dict(fresh('left'), status='starting')
                adopted = fresh('right')
                (root/'runs'/adopted['run_id']).mkdir(parents=True)
                data = dict(completed=[], lanes=[running, adopted])
                for row in data['lanes']:
                    atlas.prepare_queued(data, row)
                build.assert_not_called()
                self.assertNotIn('experiment', running)
                self.assertNotIn('experiment', adopted)
                ready = fresh('left', 1)
                atlas.prepare_queued(data, ready)
                atlas.prepare_queued(data, ready)
                build.assert_called_once()
                self.assertEqual(ready['experiment']['first_transport_max_steps'], 20)

    def test_final_goal_requires_50_and_dressing_success(self):
        row = dict(experiment={'protocol':ex.VERSION}, qc=True, reset_verified=True,
                   evaluation_valid=True, reason='full_score', score=50, dressing_success=False)
        self.assertFalse(atlas.confirmed(row))
        self.assertTrue(atlas.confirmed(dict(row, dressing_success=True)))
