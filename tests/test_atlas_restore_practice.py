import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from contextlib import contextmanager

import numpy as np

from participant.ops import atlas_restore_practice as practice


def poses():
    p = np.array([[0., 0., 0., 1., 0., 0., 0.]] * 2)
    return {'base_pose_world': p.copy(), 'grasp_pose_base': p.copy(),
            'gripper_close_command': [True, True]}


class PracticeTest(unittest.TestCase):
    def test_direct_conditioning_uses_original_203_and_saves_at_child_local_boundary(self):
        class Sim:
            observation_step = 0
            def dispatch(self, tool, args):
                if tool == 'act':
                    self.assert_zero(args)
                    self.observation_step += args['steps']
                    return {'active':True,'observation':obs(self.observation_step)}
                if tool == 'hold':
                    assert args['hold_id'] == 'milestone-carried_to_hands-000010'
                    return {}
                assert tool == 'save_checkpoint'
                return {'checkpoint':{'slot_sha256':'child','observation_step':10,'simulation_time_s':10}}
            def assert_zero(self,args):
                assert args['steps'] == 5 and not np.any(args['action'])
        def obs(n):
            return dict(poses(),simulation_time_s=n,joint_velocity=np.zeros((2,13)))
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            original=folder/'collections/src/slot.npz'
            original.parent.mkdir(parents=True)
            (original.parent/'receipt.json').write_text('{}')
            parent=dict(slot_path='/output/collections/src/slot.npz',slot_sha256='source',checkpoint_step=203,
                        public_pose={'original':poses(),'restored':poses()})
            report = {}
            @contextmanager
            def launch(_folder,label,run,horizon,options,guided=False):
                self.assertEqual((label,run,guided),('replay','src',True))
                self.assertEqual(options,('--initial-slot',parent['slot_path']))
                yield Sim(),obs(0)
            primary=dict(slot_sha256='source',observation_step=203)
            with patch.object(practice,'OUT',folder), patch.object(practice,'simulation',side_effect=launch), patch.object(
                    practice,'verify_checkpoint',return_value=primary), patch.object(practice,'panel'),patch.object(practice,'wait_for_fresh'):
                child,_,_ = practice.condition_physical_slot(folder,'src','carried_to_hands',parent,report)
                self.assertEqual((report['parent_checkpoint_step'],report['conditioning_start_step'],report['conditioning_steps']),(203,0,10))
                self.assertEqual(child['observation_step'],10)
        review = dict(same_contact='retained',after_motion='retained',evidence='both retained',views=['robot_0_head','robot_0_wrist'])
        reset = practice.pose_change(poses(),poses())
        movement = dict(grasp_lift_m=[.03,.03])
        self.assertEqual(practice.classify(review,reset,movement,[True,True],min_views=3),'uncertain')
        review['views'].append('robot_1_wrist')
        self.assertEqual(practice.classify(review,reset,movement,[True,True],min_views=3),'validated')

    def test_modeled_collector_keeps_exact_unicode_prompt_out_of_native_argv(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / 'private-practice'
            folder.mkdir()
            with patch.object(practice, 'OUT', root), patch.object(practice, 'Simulator') as launch:
                sim = launch.return_value
                sim.receive.return_value = dict(ready=True, observation={})
                sim.observation_step, sim.pending_request = 0, None
                sim.process.poll.return_value = None
                sim.close.return_value = 0
                content = 'Wearer’s left wrist.\n두 시점에서 소매 입구를 확인.'
                with practice.simulation(folder,'rollout','source',10,model='gpt-6.2-astra',prompt=content):
                    command = launch.call_args.args[0]
                    arg = command[command.index('--prompt-file') + 1]
                    self.assertEqual(arg, '/output/private-practice/rollout-prompt.txt')
                    self.assertNotIn(content, command)
                    prompt = root / Path(arg).relative_to('/output')
                    self.assertEqual(prompt.read_text(encoding='utf-8'), content)
                    self.assertEqual(prompt.stat().st_mode & 0o777, 0o640)
                with practice.simulation(folder,'replay','source',10,guided=True):
                    command = launch.call_args.args[0]
                    self.assertNotIn('--prompt-file', command)
                    self.assertEqual(command[command.index('--prompt')+1], 'Isolated unscored slot practice.')

    def test_validation_needs_same_contact_two_views_registered_poses_and_measured_lift(self):
        original, restored, moved = poses(), poses(), poses()
        restored['grasp_pose_base'][0, 3] = -1  # same orientation in the other quaternion representation
        moved['grasp_pose_base'][:, 2] = .002
        reset, motion = practice.pose_change(original, restored), practice.pose_change(restored, moved)
        review = {'same_contact': 'retained', 'after_motion': 'retained',
                  'views': ['overview', 'robot_0_wrist'], 'evidence': '두 위치에서 같은 주름이 들림'}
        status = lambda review: practice.classify(review, reset, motion, [True, True])
        self.assertEqual(status(review), 'validated')
        self.assertEqual(status({**review, 'views': ['overview', 'overview']}), 'uncertain')
        self.assertEqual(status({**review, 'same_contact': 'lost'}), 'lost')
        self.assertEqual(status({**review, 'after_motion': 'uncertain'}), 'uncertain')
        restored['base_pose_world'][0, 1] = .025
        reset = practice.pose_change(original, restored)
        self.assertEqual(status(review), 'uncertain')
        reset = practice.pose_change(original, original)
        moved['grasp_pose_base'][0, 2] = -.003
        motion = practice.pose_change(original, moved)
        self.assertEqual(status(review), 'uncertain')
        self.assertEqual(practice.classify(review, reset, motion, [False, True]), 'validated')

    def test_pending_slots_rank_by_progress_and_do_not_repeat_conclusive_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = 'atlas-demo0015-a01'
            trace = root / 'operator-traces' / run
            trace.mkdir(parents=True)
            milestones = {gate: {'status': 'saved', 'settled_step': n} for gate, n in
                          [('first_supported_grasp', 12), ('two_supported_grasps', 25)]}
            (trace / 'replay-checkpoints.json').write_text(json.dumps({'milestones': milestones}))
            with patch.object(practice, 'OUT', root), patch.object(practice, 'PRACTICE', root / 'atlas-practice'):
                self.assertEqual(practice.next_candidate(), (run, 'two_supported_grasps'))
                folder = practice.PRACTICE / run / 'two_supported_grasps-000025'
                folder.mkdir(parents=True)
                practice.write(folder / 'report.json', {'status': 'lost'})
                self.assertEqual(practice.next_candidate(), (run, 'first_supported_grasp'))
                reset = practice.pose_change(poses(), poses())
                reset['grasp_pose_base_translation_m'][0] = .052
                practice.write(folder / 'report.json', {'status':'uncertain', 'reset_drift':reset,
                               'review':{'same_contact':'retained', 'after_motion':'retained'}})
                self.assertIsNone(practice.next_candidate(conditioned=True))
                capture = root / 'collections' / run
                capture.mkdir(parents=True)
                practice.write(capture / 'validation.json', {'quality_passed': True})
                self.assertEqual(practice.next_candidate(conditioned=True), (run, 'two_supported_grasps'))

    def test_historical_source_requires_two_distinct_views_and_complete_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = 'atlas-demo0011-a01'
            trace = root / 'operator-traces' / run
            trace.mkdir(parents=True)
            (trace / 'replay-checkpoints.json').write_text('{}')
            event = {'type': 'atlas_probe', 'gate': 'one_wrist', 'settled_step': 29,
                     'verdict': 'retained', 'views': ['overview', 'overview']}
            log = trace / 'decisions.jsonl'
            log.write_text(json.dumps(event) + '\n')
            with patch.object(practice, 'OUT', root):
                with self.assertRaisesRegex(ValueError, 'independent'):
                    practice.open_source(run, 'one_wrist', True)
                event['views'] = ['overview', 'robot_1_wrist']
                log.write_text(json.dumps(event) + '\n' + '{"incomplete":')
                self.assertEqual(practice.open_source(run, 'one_wrist', True)[2], event)
                with self.assertRaisesRegex(ValueError, 'no captured'):
                    practice.open_source(run, 'one_wrist', False)

    def test_reviewer_retry_reuses_only_intact_evidence_from_same_slot_and_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            evidence = {'settled_step': 90}
            record = {'status': 'saved', 'receipt': {'slot_sha256': 'abc'}}
            hashes = {}
            for name in ('source.jpg', 'restored.jpg', 'moved.jpg', 'settled.jpg'):
                (folder / name).write_bytes(name.encode())
                hashes[name] = practice.sha256(folder / name)
            prior = dict(public_source_review=evidence, public_frame_sha256=hashes,
                         slot_sha256='abc', probe_motion={'grasp_lift_m': [.002, .002]})
            self.assertTrue(practice.intact_frames(folder, prior, record, evidence))
            self.assertFalse(practice.intact_frames(folder, prior, record, {'settled_step': 60}))
            (folder / 'moved.jpg').write_bytes(b'changed')
            self.assertFalse(practice.intact_frames(folder, prior, record, evidence))

    @patch.object(practice, 'wait_for_fresh')
    def test_conditioning_requires_two_quiet_windows_and_hard_caps_the_extra_steps(self, _wait):
        class Replay:
            observation_step = 105
            def __init__(self, speed):
                self.speed = speed
            def dispatch(self, tool, args):
                assert tool == 'act' and not np.any(args['action'])
                self.observation_step += args['steps']
                obs = poses()
                obs['joint_velocity'] = np.full((2, 13), self.speed)
                return {'active': True, 'observation': obs}

        quiet, moving = Replay(.001), Replay(.1)
        trace = {}
        practice.settle_candidate(quiet, poses(), trace)
        self.assertEqual(quiet.observation_step, 115)
        self.assertEqual([window['quiet_blocks'] for window in trace['conditioning']], [1, 2])
        with self.assertRaises(practice.Unsettled):
            practice.settle_candidate(moving, poses(), {})
        self.assertEqual(moving.observation_step, 105 + practice.MAX_EXTRA_NEUTRAL)

    def test_fresh_gpu_priority_follows_acknowledgements_including_a_partial_last_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = 'atlas-demo0021-a01'
            (root / 'atlas').mkdir()
            practice.write(root / 'atlas/campaign.json', {'lanes': [{'run_id': run}]})
            capture = root / 'collections' / run
            capture.mkdir(parents=True)
            log = capture / 'operator.jsonl'
            request = json.dumps({'event': 'request_accepted', 'request': {'tool': 'act'}}) + '\n'
            with patch.object(practice, 'OUT', root):
                log.write_text(request + '{"event":"req')
                self.assertTrue(practice.fresh_physics_busy())
                log.write_text(request + json.dumps({'event': 'request_finished', 'tool': 'act'}) + '\n')
                self.assertFalse(practice.fresh_physics_busy())

    def test_automatic_deadline_and_drain_survive_restart_and_manual_replay_still_works(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(practice, 'OUT', Path(tmp)):
            ledger = Path(tmp) / 'atlas/campaign.json'
            ledger.parent.mkdir()
            with patch.dict(os.environ, {'PHYRC_ATLAS_AUTOMATIC_PRACTICE': '1'}):
                with self.assertRaisesRegex(practice.WindowClosed, 'ledger'):
                    practice.check_window()
                practice.write(ledger, {'collection_window':{'status':'running', 'deadline_at':'2000-01-01T00:00:00+00:00'}})
                with self.assertRaisesRegex(practice.WindowClosed, 'elapsed'):
                    practice.wait_for_fresh({})
                practice.write(ledger, {'collection_window':{'status':'running', 'deadline_at':'2099-01-01T00:00:00+00:00'}})
                practice.check_window()
                for incomplete in ({'status':'running','deadline_at':None}, {'status':'running','mode':'until_feedback'},
                                   {'status':'paused','mode':'until_feedback','deadline_at':None}):
                    practice.write(ledger, {'collection_window':incomplete})
                    with self.assertRaises(practice.WindowClosed):
                        practice.check_window()
                practice.write(ledger, {'collection_window':{'status':'running','mode':'until_feedback','deadline_at':None}})
                practice.check_window()
                practice.write(ledger.parent / 'drain.json', {'reason':'operator pause'})
                with self.assertRaisesRegex(practice.WindowClosed, 'drain_requested'):
                    practice.check_window()
            with patch.dict(os.environ, {'PHYRC_ATLAS_AUTOMATIC_PRACTICE': ''}):
                practice.check_window()


def test_recorded_provenance_does_not_mix_actors():
    for model in ('gpt-6.2-sol', 'gpt-6.3-astra'):
        report = dict(model=model, review_model=model)
        assert practice.recorded_model_matches(report)
        assert not practice.recorded_model_matches(dict(model=model))
        assert practice.recorded_model_matches(report, dict(model=model))
        assert not practice.recorded_model_matches(report, dict(model='other'))
        assert not practice.recorded_model_matches(dict(report, review_model='other'), dict(model=model))
    assert not practice.recorded_model_matches({}, dict(model='other'))
