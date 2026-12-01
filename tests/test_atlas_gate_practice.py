import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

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
