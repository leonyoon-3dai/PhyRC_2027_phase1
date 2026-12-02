import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import h5py
import numpy as np

from participant.collection import named_actions
from participant.ops import atlas_gate_practice as gates, atlas_restore_practice as practice


def decision():
    action = {name: {channel: .2 if channel == 'lift' else 0. for channel in named_actions.CHANNELS}
              for name in named_actions.ROBOTS}
    return dict(action=action, steps=4, prediction='양쪽 접힌 단이 들린 채 유지된다.',
                source_contact='retained', views=['overview', 'robot_1_wrist'],
                proof_robot=0, reason='두 접촉을 유지하며 리프트', **{'continue': True})


def obs(z):
    pads = np.array([[.3, 0., z, 1., 0., 0., 0.]] * 2)
    return dict(grasp_pose_base=pads, base_pose_world=np.array([[0.,0.,0.,1.,0.,0.,0.]] * 2),
                gripper_close_command=[True,True], simulation_time_s=z)


class GatePracticeTest(unittest.TestCase):
    def test_fifty_transition_draw_batches_leave_two_neutral_steps_per_action(self):
        expected = [*range(4, 45, 4), 47, 50]
        for batch_start in (0, 50):
            with self.subTest(batch_start=batch_start):
                settled = batch_start
                settle_steps = 2
                boundaries = []
                for boundary in expected:
                    active = gates.batched_draw_steps(batch_start + 50 - settled, settle_steps)
                    self.assertEqual(active, 1 if boundary in (47, 50) else 2)
                    settled += active + settle_steps
                    boundaries.append(settled)
                self.assertEqual(boundaries, [batch_start + boundary for boundary in expected])

    def test_fifty_transition_draw_reviews_and_periodic_saves_use_exact_settled_boundaries(self):
        self.check_periodic_draw_reviews(transition_limit=200, last_step=200)

    def test_uncapped_draw_saves_and_reviews_every_fifty_transitions_past_two_hundred(self):
        self.check_periodic_draw_reviews(transition_limit=None, last_step=250)

    def check_periodic_draw_reviews(self, *, transition_limit, last_step):
        from participant.ops import atlas_branch, atlas_plan_hold, atlas_visual_skills

        source = dict(gate='carried_to_hands', source_run='test-donor', source_step=0)
        side = 'left_wrist'
        visual = dict(support='retained', edge='advanced', next_side=side, axis='base_forward', sign=-1,
                      views=['overview', 'robot_1_head'], evidence='The same hem advanced with cloth in both pads.')
        cue = atlas_branch._fast_review_proof(visual, test_side=side, elapsed=0, timing=None)
        report = dict(target='one_wrist', branch_source=True, wrist_policy=gates.micro.VERSION,
                      continue_last_draw=True, review_every_transitions=50, max_transitions=transition_limit,
                      fast_elbow_review=True, anatomical_draw_review=True, source_check=cue,
                      save_review_slots=True, source_group='test-group')
        motion = decision()
        motion.update(purpose=gates.forearm.PURPOSE, side=side, steps=2, proof_robot=1)
        for command in motion['action'].values():
            command['lift'] = 0.
        motion['action']['robot_1']['base_forward'] = -.06
        actor = Mock()
        actor.invoke.side_effect = lambda *_: {'decision': dict(motion)}
        sim = Mock(observation_step=0)
        base_x = 0.
        timeline = []

        def dispatch(tool, args):
            nonlocal base_x
            self.assertEqual(tool, 'act')
            sim.observation_step += args['steps']
            self.assertLessEqual(sim.observation_step, last_step)
            base_x += .01 * args['steps'] * args['action'][1][0]
            observed = obs(.05 * sim.observation_step)
            observed['base_pose_world'][1, 0] = base_x
            return dict(active=True, observation=observed)

        def review_interval(*args, **_):
            step = args[6]
            timeline.append(('review', step))
            proof = cue
            if transition_limit is None and step == last_step:
                lost = dict(visual, support='lost', evidence='The fold slipped out of the working pad.')
                proof = atlas_branch._fast_review_proof(lost, test_side=side, elapsed=0, timing=None)
            return dict(proof, settled_step=step, branch_advance=False, forearm_advance=False,
                        next_draw_goal='elbow')

        def save_slot(folder, simulator, step, observed, source_group):
            self.assertEqual(folder, Path(tmp))
            self.assertIs(simulator, sim)
            self.assertEqual(simulator.observation_step, step)
            self.assertAlmostEqual(observed['simulation_time_s'], step * .05)
            self.assertEqual(source_group, 'test-group')
            self.assertEqual(actions[-1]['settled_step'], step)
            timeline.append(('save', step))
            return {'step': step}

        sim.dispatch.side_effect = dispatch
        actions = []
        with (tempfile.TemporaryDirectory() as tmp, patch.object(practice, 'check_window'),
              patch.object(practice, 'wait_for_fresh'), patch.object(practice, 'read', return_value=[]),
              patch.object(gates, 'prepare_observation', return_value=({}, [])),
              patch.object(atlas_plan_hold, 'frame_notes', return_value=()),
              patch.object(atlas_visual_skills, 'context', return_value=('', [], [])),
              patch.object(atlas_branch, 'capture_review_slot', side_effect=save_slot) as save,
              patch.object(atlas_branch, 'interval', side_effect=review_interval) as review):
            result = gates.run_decisions(Path(tmp), source, actor, sim, obs(0.), report, actions)

        batch_starts = range(0, last_step, 50)
        review_steps = list(range(50, last_step+1, 50))
        save_steps = [step for step in review_steps if step != transition_limit]
        expected = [start + stop for start in batch_starts for stop in (*range(4, 45, 4), 47, 50)]
        self.assertEqual([item['settled_step'] for item in actions], expected)
        self.assertEqual([(call.kwargs['comparison_start'], call.args[6]) for call in review.call_args_list],
                         list(zip(batch_starts, review_steps, strict=True)))
        self.assertEqual(timeline, [(event, step) for step in review_steps for event in ('save', 'review')
                                    if event == 'review' or step in save_steps])
        self.assertEqual(save.call_count, len(save_steps))
        self.assertEqual(report['review_slots'], [{'step': step} for step in save_steps])
        self.assertTrue(all(item['neutral_steps'] == 2 for item in actions))
        self.assertEqual([item['settled_step'] for item in actions if item['decision']['steps'] == 1],
                         [start + stop for start in batch_starts for stop in (47, 50)])
        self.assertEqual(report['acknowledged_steps'], last_step)
        self.assertNotIn('acquired_checkpoint', report)
        if transition_limit is None:
            self.assertEqual(result, 'lost')
            self.assertEqual(report['closure_reason'], 'draw_support_or_tension_lost')
            self.assertEqual(report['next_review_step'], last_step + 50)
        else:
            self.assertEqual(result, 'budget_exhausted')
            self.assertIsNone(report['next_review_step'])

    def test_branch_at_transition_limit_closes_without_planning_or_dispatch(self):
        for step in (99, 100):
            with self.subTest(step=step), tempfile.TemporaryDirectory() as tmp, patch.object(practice, 'check_window'):
                sim = Mock(observation_step=step)
                actor = Mock()
                report = dict(target='opening_lifted', branch_source=True, max_transitions=100, acknowledged_steps=step)
                actions = []

                result = gates.run_decisions(Path(tmp), {'gate':'two_supported_grasps'}, actor, sim, obs(0.), report, actions)

                self.assertEqual(result, 'budget_exhausted')
                self.assertEqual(report['closure_reason'], 'operator_transition_limit')
                self.assertEqual(report['acknowledged_steps'], step)
                self.assertEqual(actions, [])
                actor.invoke.assert_not_called()
                sim.dispatch.assert_not_called()

    def test_branch_transition_limit_counts_motion_and_settling_and_keeps_final_review(self):
        from participant.ops import atlas_branch, atlas_visual_skills

        report = dict(target='opening_lifted', branch_source=True, max_transitions=100, acknowledged_steps=96)
        sim = Mock(observation_step=96)
        actor = Mock()
        actor.invoke.side_effect = [{'decision': dict(decision(), steps=2)}]
        review = dict(verdict='uncertain', settled_step=100, branch_advance=False)

        def dispatch(tool, args):
            self.assertEqual(tool, 'act')
            sim.observation_step += args['steps']
            self.assertLessEqual(sim.observation_step, 100)
            return dict(active=True, observation=obs(.05*sim.observation_step))

        sim.dispatch.side_effect = dispatch
        actions = []
        with (tempfile.TemporaryDirectory() as tmp, patch.object(practice, 'check_window'),
              patch.object(practice, 'wait_for_fresh'), patch.object(gates, 'prepare_observation', return_value=({}, [])),
              patch.object(atlas_visual_skills, 'context', return_value=('', [], [])),
              patch.object(atlas_branch, 'interval', return_value=review) as independent):
            result = gates.run_decisions(Path(tmp), {'gate':'two_supported_grasps'}, actor, sim, obs(4.8), report, actions)

        self.assertEqual(result, 'budget_exhausted')
        self.assertEqual(report['closure_reason'], 'operator_transition_limit')
        self.assertEqual(report['acknowledged_steps'], 100)
        self.assertEqual(report['last_review'], review)
        independent.assert_called_once()
        self.assertEqual(independent.call_args.args[4:7], (96, 98, 100))
        actor.invoke.assert_called_once()
        self.assertEqual(actor.invoke.call_args.args[2]['properties']['steps']['maximum'], 2)
        movement, settle = [call.args[1] for call in sim.dispatch.call_args_list]
        self.assertEqual((movement['steps'], settle['steps']), (2, 2))
        self.assertTrue(np.any(movement['action']))
        self.assertFalse(np.any(settle['action']))

    def test_branch_transition_limit_rejects_oversized_plan_before_dispatch(self):
        from participant.ops import atlas_visual_skills

        report = dict(target='opening_lifted', branch_source=True, max_transitions=100, acknowledged_steps=97)
        sim = Mock(observation_step=97)
        actor = Mock()
        actor.invoke.return_value = {'decision': decision()}
        with (tempfile.TemporaryDirectory() as tmp, patch.object(practice, 'check_window'),
              patch.object(gates, 'prepare_observation', return_value=({}, [])),
              patch.object(atlas_visual_skills, 'context', return_value=('', [], [])),
              self.assertRaisesRegex(RuntimeError, 'transition limit')):
            gates.run_decisions(Path(tmp), {'gate':'two_supported_grasps'}, actor, sim, obs(4.85), report, [])

        self.assertEqual(actor.invoke.call_args.args[2]['properties']['steps']['maximum'], 1)
        self.assertEqual(report['acknowledged_steps'], 97)
        sim.dispatch.assert_not_called()

    def test_full_draw_with_unchanged_controller_target_detects_blocked_direction(self):
        review = dict(action_side='left_wrist', settled_step=4, applied_draw=dict(
            axis='arm_extension', robot=1, amount=-.12, steps=2, measured=False, travel_m=.00017))
        stationary = {'controller_target': np.zeros((2, 9))}
        blocked = gates.blocked_draw_direction(review, stationary, stationary, stationary, 2)
        self.assertEqual((blocked['robot'], blocked['axis'], blocked['sign']), (1, 'arm_extension', -1))

        translated = {'controller_target': np.zeros((2, 9))}
        translated['controller_target'][1, 1] = .0001
        self.assertIsNone(gates.blocked_draw_direction(review, stationary, translated, translated, 2))
        self.assertIsNone(gates.blocked_draw_direction(review, stationary, stationary, stationary, 4))
        self.assertIsNone(gates.blocked_draw_direction(dict(review, forearm_advance=True),
                                                       stationary, stationary, stationary, 2))

    def test_source_and_velocity_constraints(self):
        d = decision()
        self.assertEqual(gates.checked_action(d, 'opening_lifted').shape, (2, 9))
        self.assertIsNone(gates.checked_action({**d, 'views':['overview']}, 'opening_lifted'))
        d['action']['robot_0']['lift'] = .31
        with self.assertRaisesRegex(ValueError, 'bounded'):
            gates.checked_action(d, 'opening_lifted')
        d['action']['robot_0']['lift'] = .2
        d['action']['robot_1']['gripper'] = -1.
        with self.assertRaisesRegex(ValueError, 'release'):
            gates.checked_action(d, 'opening_lifted')
        travel = decision()
        travel['steps'] = 12
        self.assertEqual(gates.checked_action(travel, 'carried_to_hands', 0).shape, (2,9))
        with self.assertRaisesRegex(ValueError, 'bounded'):
            gates.checked_action(travel, 'carried_to_hands', 3)
        self.assertIsNone(gates.next_gate('both_shoulders'))

    def test_anchored_cuff_preserves_far_support_and_uses_fresh_view_criteria(self):
        attempt = decision()
        with self.assertRaisesRegex(ValueError, 'stationary'):
            gates.checked_action(attempt, 'one_wrist', method=gates.ANCHORED_RIGHT_CUFF)
        for key in attempt['action']['robot_1']:
            attempt['action']['robot_1'][key] = 0
        action = gates.checked_action(attempt, 'one_wrist', method=gates.ANCHORED_RIGHT_CUFF)
        self.assertFalse(np.any(action[1]))
        self.assertIn('two lips', gates.actor_prompt('carried_to_hands', 'one_wrist', gates.ANCHORED_RIGHT_CUFF))
        self.assertNotIn('two lips', gates.actor_prompt('carried_to_hands', 'one_wrist'))
        attempt['action']['robot_0']['gripper'] = -1
        with self.assertRaisesRegex(ValueError, 'both grips closed'):
            gates.checked_action(attempt, 'one_wrist', method=gates.ANCHORED_RIGHT_CUFF)

    def test_practice_replay_checks_the_recorded_actions_against_the_closed_hdf5(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = root / 'report.json'
            practice.write(parent, {'metadata': 'approved source pose'})
            folder = root / 'next-opening_lifted'
            rollout = folder / 'rollout'
            rollout.mkdir(parents=True)
            vector = gates.checked_action(decision(), 'opening_lifted')
            records = [{'applied_action':vector.tolist(), 'start_step':0, 'action_end_step':4, 'settled_step':6}]
            practice.write(folder / 'actions.json', records)
            path = rollout / 'policy.hdf5'
            with h5py.File(path, 'w') as hdf:
                ep = hdf.create_group('data/demo_0')
                ep['actions'] = np.array([vector]*4 + [np.zeros_like(vector)]*2).reshape(6,18)
                group = ep.create_group('next_obs')
                for k in practice.POSE_FIELDS:
                    group[k] = np.stack([np.asarray(obs(0.)[k]).ravel()]*6)
            practice.write(rollout / 'validation.json', {'quality_passed':True,'validated_transitions':6,
                           'sha256':{'policy.hdf5':practice.sha256(path)}})
            report = dict(capture_qc=True, parent_report_sha256=practice.sha256(parent), source_slot_sha256='abc',
                          actions_sha256=practice.sha256(folder/'actions.json'), acknowledged_steps=6,
                          status='retained',target='opening_lifted')
            practice.write(folder/'report.json',report)
            with patch.object(gates,'source_report', return_value={'gate':'two_supported_grasps','slot_sha256':'abc'}):
                self.assertEqual(gates.verified_actions(folder/'report.json')[2].shape,(6,2,9))
                records[0]['applied_action'][0][3] = -.2
                practice.write(folder/'actions.json',records)
                report['actions_sha256'] = practice.sha256(folder/'actions.json')
                practice.write(folder/'report.json',report)
                with self.assertRaisesRegex(ValueError,'differ from HDF5'):
                    gates.verified_actions(folder/'report.json')

    def test_independent_retention_saves_only_after_action_and_neutral_acknowledged(self):
        class FakeActor:
            def invoke(self, prompt, images, schema):
                return {'decision': decision()}

        class Sim:
            observation_step = 0
            def dispatch(self, tool, args):
                if tool == 'act':
                    self.observation_step += args['steps']
                    return {'observation': obs(.02), 'active': True}
                if tool == 'save_checkpoint':
                    return {'checkpoint': {'observation_step': self.observation_step,'simulation_time_s': .02}}
                return {}

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            frames = folder / 'frames'
            frames.mkdir()
            (frames / '000006.jpg').write_bytes(b'public frame')
            report = {'target': 'opening_lifted'}
            actions = []
            with (patch.object(practice, 'wait_for_fresh'), patch.object(gates, 'prepare_observation', return_value=({},[])),
                  patch.object(gates, 'blinded_probe', return_value={'verdict':'retained','views':['overview','robot_1_wrist']})):
                result = gates.run_decisions(folder, {'gate':'two_supported_grasps'}, FakeActor(), Sim(), obs(0.), report, actions)
            self.assertEqual(result, 'retained')
            self.assertEqual((report['decision_count'],report['acknowledged_steps']), (1,6))
            self.assertEqual(report['acquired_slot_restore_status'], 'pending')
            self.assertTrue(actions[0]['motion_qualified'])
            self.assertEqual(json.loads((folder / 'actions.json').read_bytes())[0]['settled_step'],6)

    def test_registered_presentation_needs_qualified_side_review_and_never_earns_cuff(self):
        factor = gates.atlas_presentation.FACTOR
        with patch.object(gates, 'source_report', return_value={'gate':'opening_lifted'}):
            with self.assertRaisesRegex(ValueError, 'hand waypoint'):
                gates.train(Path('/unused'), presentation=True)
        class Actor:
            def invoke(self, prompt, images, schema):
                return {'decision':decision()}
        class Sim:
            observation_step = 0
            def dispatch(self, kind, arguments):
                if kind != 'act':
                    raise AssertionError('a presentation must never earn an anatomical checkpoint')
                self.observation_step += arguments['steps']
                return {'active':True, 'observation':obs(.01*self.observation_step)}
        for side_verdict, expected in [('uncertain','budget_exhausted'), ('retained','retained')]:
            review = {'verdict':'retained', 'bilateral_presentation':{'verdict':side_verdict, 'views':['overview','robot_1_wrist'], 'evidence':'both wrist lines checked'}}
            with (tempfile.TemporaryDirectory() as tmp, patch.object(practice,'wait_for_fresh'),
                  patch.object(gates,'prepare_observation',return_value=({},[])),
                  patch.object(gates,'blinded_probe',side_effect=lambda *a, **kw: dict(review)) as independent):
                report = {'target':factor}
                self.assertEqual(gates.run_decisions(Path(tmp), {'gate':'carried_to_hands'}, Actor(), Sim(), obs(0.), report, []), expected)
                self.assertTrue(independent.call_args.kwargs['presentation'])
                self.assertNotIn('acquired_checkpoint', report)
