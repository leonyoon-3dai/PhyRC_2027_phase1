import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from participant.ops import dressing_atlas as scheduler
from tools.segment_review import journal, register_autonomy, validate_direction, decide_boundary, claim_feedback


def closed(side='left', demo=7, **updates):
    row = scheduler.fresh(side, demo, scheduler.DIRECT_TRANSPORT, 'elbows')
    row.update(step=140, reason='recovery_exhausted', qc=True, evaluation_valid=True,
               reset_verified=True, actual_seed=240, verified_landmarks={'two_supported_grasps': 105})
    row.update(updates)
    return row


class RecoveryScheduler(TestCase):
    def test_existing_feedback_waits_released_and_migration_idempotent(self):
        history = [closed(), closed('right', 8)]
        data = dict(completed=history, lanes=[dict(scheduler.successor(r, history),
                    status='feedback_requested', method=3, seed=334) for r in history])
        scheduler.activate_recovery(data)
        left, right = data['lanes']
        self.assertEqual([(l['demo'], l['status'], l['method'], l['seed']) for l in data['lanes']],
                         [(9, 'queued', 5, 240), (10, 'queued', 6, 240)])
        self.assertEqual([r['parent_run_id'] for r in data['lanes']], [r['run_id'] for r in history])
        self.assertTrue(all(r['technique_reference_run'] == 'atlas-demo0007-a01' for r in data['lanes']))
        snapshot = json.dumps(data)
        scheduler.activate_recovery(data)
        self.assertEqual(json.dumps(data), snapshot)
        self.assertEqual(len(data['completed']), 2)
        self.assertEqual(left['run_id'], 'atlas-demo0009-a01')
        self.assertEqual(right['run_id'], 'atlas-demo0010-a01')

    def test_same_grasp_instructions_and_no_leak_of_old_lane_context(self):
        history = [closed(observation='source seven unique narrative'),
                   closed('right', 8, observation='source eight unique narrative')]
        l = scheduler.trial_prompt(scheduler.fresh('left', 9, 5, 'elbows'), history)
        r = scheduler.trial_prompt(scheduler.fresh('right', 10, 6, 'elbows'), history)
        self.assertEqual(l.replace(scheduler.PLANS[5][1], ''), r.replace(scheduler.PLANS[6][1], ''))
        self.assertIn(scheduler.GRASP_REFERENCE, l)
        self.assertNotIn('unique narrative', l+r)

    def test_repeated_stagnation_immediately_continues_on_one_lane(self):
        history = [closed(demo=i, reason='visual_plateau') for i in (3, 5, 7)]
        history.append(closed(demo=9, diagnostic={'verdict':'uncertain','gate':'one_wrist'}))
        n = scheduler.successor(history[-1], history)
        self.assertEqual((n['status'], n['demo'], n['attempt']), ('queued', 11, 1))
        self.assertIn('oblique view', n['correction'])

    def test_technical_hold_and_retry_seed_survive_migration(self):
        row = closed(demo=9, reason='reviewer_error')
        row['seed'] = 240
        retry = scheduler.successor(row, [row])
        self.assertEqual((retry['demo'], retry['attempt'], retry['seed']), (9, 2, 240))
        failed_again = dict(retry, reason='reviewer_error')
        hold = scheduler.successor(failed_again, [row, failed_again])
        self.assertEqual(hold['status'], 'technical_hold')
        data = dict(lanes=[hold], completed=[row, failed_again])
        scheduler.activate_recovery(data)
        self.assertEqual(hold['status'], 'technical_hold')

    def test_optional_live_guidance_and_stale_message_isolation(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            paths = {'OUT': base, 'ATLAS': base, 'LEDGER': base / 'campaign.json'}
            with patch.multiple(scheduler, **paths):
                row = dict(scheduler.fresh('left',9,5,'elbows'),status='running')
                data = dict(lanes=[row]); root = base / 'segment-review'; rid = row['run_id']
                register_autonomy(root, rid)
                req = base / 'left-feedback-guide-1.json'
                msg = dict(id='guide-1',run_id=rid,direction='Move the free side to see the wrist.')
                scheduler.write(req,msg)
                scheduler.deliver_guidance(row,data)
                scheduler.deliver_guidance(row,data)
                with journal(root) as db:
                    self.assertEqual(db.execute('select count(*) from interventions').fetchone()[0],1)
                    self.assertEqual(db.execute('select status from autonomous_runs').fetchone()[0],'pause_requested')
                # A real journal boundary takes the instruction exactly once without pausing the other lane.
                segment = 'hold-01'
                with journal(root, write=True) as db:
                    db.execute('insert into segments values (?,?,?,?,?,NULL)',
                               (rid, segment, json.dumps(dict(run_id=rid, segment_id=segment)), 'sha', 't'))
                decide_boundary(root, rid, segment, None)
                scheduler.deliver_guidance(row, data)
                self.assertFalse(req.exists())
                self.assertEqual(claim_feedback(root, rid, segment)['text'], msg['direction'])
                self.assertEqual(row['last_guidance']['segment'], segment)
                scheduler.write(req,dict(msg,run_id='atlas-demo0007-a01'))
                scheduler.deliver_guidance(row,data)
                self.assertFalse(req.exists())
                self.assertNotIn('feedback', row)
                with self.assertRaises(ValueError):
                    validate_direction('seed=43')
