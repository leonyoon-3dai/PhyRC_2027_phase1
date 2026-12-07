"""Manual episode boundaries, telemetry and archive checks without model/GPU calls."""

import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from participant.collection.named_actions import CHANNELS
from participant.ops.manual_episodes import (
    CAMERAS, EXTENSION_JOINTS, FINGER_JOINTS, IDENTITY, POSE_JOINTS, RAW_FILES,
    CommandError, EpisodeWorker, ManualEpisodes, file_metadata, translate,
)


def decision(kind='move', moves=(), *, steps=4, speed=.25):
    return dict(kind=kind, moves=[dict(robot=robot, motion=motion) for robot, motion in moves],
                steps=steps, speed=speed, message='')


class FakeEpisode:
    def __init__(self, folder, episode_id):
        self.folder = folder
        self.step = 0
        self.profile = {'verified': True}
        self.friction_error = False
        self.actions = []
        names = [*POSE_JOINTS.values(), *EXTENSION_JOINTS, *FINGER_JOINTS]
        self.joint_names = [names, list(reversed(names))]
        self.observation = dict(
            rgb=np.zeros((len(CAMERAS), 256, 256, 3), dtype=np.uint8),
            gripper_close_command=[[False], [True]], simulation_time_s=1.5,
            base_pose_world=[[1, 2, 3, math.sqrt(.5), 0, 0, math.sqrt(.5)], [0, 0, 1, 1, 0, 0, 0]],
            joint_position=[[.4, .1, .2, .3, .1, .1, .1, .1, .21, .22],
                            [.22, .21, .1, .1, .1, .1, .3, .2, .1, .4]],
        )

    def dispatch(self, tool, arguments=None):
        if tool == 'observe':
            return self.observation
        if tool == 'stop':
            arguments = {'action': np.zeros((2, 9)).tolist(), 'steps': 1}
        self.actions.append((tool, arguments))
        self.step += arguments['steps']
        self.observation['simulation_time_s'] = 1.5 + self.step / 20
        return {'active': True, 'observation': self.observation}

    def revalidate(self):
        if self.friction_error:
            raise RuntimeError('never publish this internal detail')
        self.profile = {'verified': True}
        return self.profile

    def finish(self):
        raw = self.folder / 'raw'
        raw.mkdir()
        for name in RAW_FILES[:-1]:
            (raw / name).write_text(name, encoding='utf-8')
        (raw / 'capture.json').write_text(json.dumps({
            'complete': True, 'termination_reason': 'operator_finished', 'steps': self.step,
            'files': {name: file_metadata(raw / name)['sha256'] for name in RAW_FILES[:2]},
        }), encoding='utf-8')
        return self.step

    def close(self):
        pass


class ManualEpisodeTest(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.store = ManualEpisodes(self.root)
        self.commands = []
        self.worker = EpisodeWorker(self.store, parser=self.parse, runtime_factory=FakeEpisode)

    def parse(self, text):
        self.commands.append(text)
        if text == 'parse error':
            raise RuntimeError('fake-secret')
        return decision(moves=[('R0', 'reverse'), ('R1', 'counterclockwise')])

    def run_command(self, text, request_id):
        self.store.submit(text, request_id)
        self.assertTrue(self.worker.next_command())
        return self.store.events()[-1]

    def test_native_model_translation_masks_unused_channels(self):
        kind, action, steps = translate(decision(moves=[('R0', 'reverse'), ('R1', 'counterclockwise')]))
        self.assertEqual((kind, steps), ('move', 4))
        expected = np.zeros((2, len(CHANNELS)), dtype=np.float32)
        expected[0, CHANNELS.index('base_forward')] = -.25
        expected[1, CHANNELS.index('base_CCW_yaw')] = .25
        np.testing.assert_array_equal(action, expected)
        _, action, _ = translate(decision(moves=[('R1', 'open')]))
        self.assertEqual(action[1, CHANNELS.index('gripper')], -1)
        for bad in (decision(moves=[('R0', 'reverse'), ('R0', 'close')]),
                    decision(moves=[('R2', 'forward')]), decision(moves=[('R0', 'reverse')], steps=True),
                    decision(moves=[('R0', 'reverse')], speed=float('nan'))):
            with self.assertRaises(CommandError):
                translate(bad)

    def test_explicit_episode_flow_telemetry_error_and_archive(self):
        self.assertEqual(self.store.status()['phase'], 'idle')
        self.assertEqual(self.run_command('에피소드 시작', 'start')['kind'], 'command_ack')
        episode_id = self.store.status()['episode']['id']
        self.assertEqual(self.commands, [])
        self.assertEqual(self.store.status()['simulation_time_s'], 1.5)
        for camera in CAMERAS:
            self.assertTrue(self.store.frame(camera).is_file())
        robot, second = self.store.status()['robots']
        self.assertEqual(robot['base_position'], [1., 2., 3.])
        self.assertAlmostEqual(robot['base_yaw'], 90.)
        self.assertAlmostEqual(robot['extension'], .4)
        self.assertEqual(second['wrist_yaw'], .1)
        self.assertEqual(second['gripper_joint_positions'], [.21, .22])
        self.assertTrue(second['gripper_closed'])
        failed = self.run_command('parse error', 'invalid')
        self.assertEqual(failed['kind'], 'command_error')
        self.assertNotIn('fake-secret', str(failed))
        self.assertEqual(self.worker.runtime.step, 0)
        self.assertEqual(self.run_command('R0 후진, R1 반시계 회전', 'move')['kind'], 'command_ack')
        self.assertEqual(self.store.status()['simulation_time_s'], 1.7)
        self.assertEqual(self.store.frame(CAMERAS[0], f'{episode_id}:1').parent.name, '1')
        self.assertEqual(self.store.frame(CAMERAS[0]).parent.name, '2')
        self.assertEqual(self.run_command('관찰', 'observe')['data']['transition_count'], 0)
        self.assertEqual(self.worker.runtime.step, 4)
        self.assertEqual(list((self.root / 'saved').iterdir()), [])
        self.assertEqual(self.run_command('저장', 'save')['kind'], 'command_ack')
        status = ManualEpisodes(self.root).status()
        self.assertEqual(status['phase'], 'saved')
        self.assertEqual(status['last_saved']['episode_id'], episode_id)
        archive = self.root / status['last_saved']['archive']
        manifest = json.loads((archive / 'episode.json').read_text(encoding='utf-8'))
        self.assertEqual((manifest['schema'], manifest['transitions']), (IDENTITY, 4))
        self.assertEqual(manifest['files'], {f'raw/{name}': file_metadata(archive / 'raw' / name) for name in RAW_FILES})
        self.assertIn(('command_error', 'invalid'), [(e['kind'], e['request_id']) for e in manifest['events']])
        self.assertEqual((manifest['events'][-1]['kind'], manifest['events'][-1]['request_id']), ('command_ack', 'save'))
        self.assertFalse((self.root / 'staging' / episode_id).exists())
        self.assertEqual(self.run_command('다음 에피소드', 'again')['kind'], 'command_ack')
        self.assertNotEqual(self.store.status()['episode']['id'], episode_id)
        self.assertEqual(self.run_command('버리기', 'discard')['data'], {'discarded': True})
        self.assertEqual(list((self.root / 'saved').iterdir()), [archive])

    def test_invalid_friction_and_quantities_hold_motion(self):
        self.run_command('에피소드 시작', 'start')
        self.worker.runtime.friction_error = True
        self.assertEqual(self.run_command('마찰 재검증', 'revalidate')['kind'], 'command_error')
        self.assertEqual(self.store.status()['episode']['profile'], {'verified': False})
        self.assertEqual(self.run_command('R0와 R1 후진', 'blocked')['kind'], 'command_error')
        self.assertEqual(self.worker.runtime.actions, [])
        self.worker.runtime.friction_error = False
        self.assertEqual(self.run_command('마찰 재검증', 'verified')['kind'], 'command_ack')
        self.assertEqual(self.run_command('R0를 정확히 20도 돌려', 'metric')['kind'], 'command_error')
        self.assertEqual(self.worker.runtime.actions, [])
        self.assertEqual(self.run_command('정지', 'stop')['kind'], 'command_ack')
        self.assertEqual(self.worker.runtime.actions[0][0], 'stop')
        self.assertEqual(self.worker.runtime.step, 1)

    def test_request_ids_are_idempotent(self):
        initial = self.store.submit('에피소드 시작', 'one')
        self.assertEqual(initial, self.store.submit('에피소드 시작', 'one'))
        with self.assertRaises(CommandError):
            self.store.submit('저장', 'one')
        with self.assertRaises(CommandError):
            self.store.submit('저장', '../bad')
        self.assertTrue(self.worker.next_command())
        self.assertFalse(self.worker.next_command())


if __name__ == '__main__':
    unittest.main()
