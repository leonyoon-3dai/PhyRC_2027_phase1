"""Manual episode boundaries, telemetry and archive checks without model/GPU calls."""

from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from participant.collection.named_actions import CHANNELS
from participant.ops.manual_episodes import (
    CAMERAS, EXTENSION_JOINTS, FINGER_JOINTS, IDENTITY, POSE_JOINTS, RAW_FILES,
    CommandError, ControlConflict, EpisodeWorker, ManualEpisodes, file_metadata, translate,
)


def decision(kind='move', moves=(), *, steps=4, speed=.25):
    return dict(kind=kind, moves=[dict(robot=robot, motion=motion) for robot, motion in moves],
                steps=steps, speed=speed, message='')


def control(request_id, kind, episode_id=None, *, moves=(), steps=1):
    return dict(request_id=request_id, kind=kind, episode_id=episode_id, steps=steps,
                moves=[dict(robot=robot, motion=motion, speed=speed) for robot, motion, speed in moves])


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
        self.observation['base_pose_world'][0][1] += arguments['action'][0][0] * arguments['steps'] * .02
        lift_joint = self.joint_names[1].index('lift_joint')
        self.observation['joint_position'][1][lift_joint] += arguments['action'][1][3] * arguments['steps'] * .01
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
        self.assertEqual(manifest['control_modes'], ['exact', 'model'])
        self.assertEqual(manifest['used_parser_models'], [{'model': manifest['parser_model'], 'effort': 'ultra'}])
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

    def test_direct_control_records_channels_ack_and_archive_without_text_parser(self):
        start = control('direct-start', 'start')
        response = self.store.submit_control(start)
        self.assertEqual(response['control'], start)
        self.assertEqual(response['status'], 'queued')
        self.assertTrue(self.worker.next_command())
        episode_id = self.store.status()['episode']['id']
        self.assertEqual(self.store.submit_control(start)['episode_id'], episode_id)

        move = control('direct-move', 'move', episode_id, steps=4,
                       moves=[('R1', 'raise', .7), ('R0', 'reverse', .25)])
        response = self.store.submit_control(move)
        self.assertEqual(response, self.store.submit_control(dict(move, moves=list(reversed(move['moves'])))))
        self.assertTrue(self.worker.next_command())
        _, native = self.worker.runtime.actions[-1]
        expected = np.zeros((2, len(CHANNELS)), dtype=np.float32)
        expected[0, CHANNELS.index('base_forward')] = -.25
        expected[1, CHANNELS.index('lift')] = .7
        np.testing.assert_array_equal(native['action'], expected)
        ack = self.store.events()[-1]['data']
        self.assertEqual(ack['transition_count'], 4)
        self.assertEqual(ack['applied_action'], native['action'])
        self.assertAlmostEqual(ack['observed_changes']['R0']['base_position_delta_m'][1], -.02)
        self.assertAlmostEqual(ack['observed_changes']['R1']['lift_delta_m'], .028)
        self.assertEqual(self.store.submit_control(move)['status'], 'done')
        self.assertFalse(self.worker.next_command())

        self.store.submit_control(control('direct-stop', 'stop', episode_id))
        self.assertTrue(self.worker.next_command())
        self.assertEqual(self.worker.runtime.actions[-1][0], 'stop')
        self.assertEqual(self.store.events()[-1]['data']['transition_count'], 1)
        self.store.submit_control(control('direct-save', 'finish', episode_id))
        self.assertTrue(self.worker.next_command())
        archive = self.root / self.store.status()['last_saved']['archive']
        manifest = json.loads((archive / 'episode.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['transitions'], 5)
        self.assertEqual(manifest['control_modes'], ['direct'])
        self.assertEqual(manifest['used_parser_models'], [])
        self.assertEqual(self.commands, [])
        parsed = [event['data'] for event in manifest['events'] if event['kind'] == 'command_parsed']
        self.assertEqual([p['kind'] for p in parsed], ['start', 'move', 'stop', 'finish'])
        self.assertTrue(all(p['parser'] == 'direct' and p['model'] is None and p['effort'] is None for p in parsed))
        queued = [event['data']['control'] for event in manifest['events'] if event['kind'] == 'command_queued']
        self.assertEqual([entry['request_id'] for entry in queued], ['direct-start', 'direct-move', 'direct-stop', 'direct-save'])
        self.assertIn(ack, [event['data'] for event in manifest['events'] if event['kind'] == 'command_ack'])

    def test_direct_control_validates_shape_and_exact_active_episode(self):
        no_motion = control('invalid', 'move', 'episode-' + 'a' * 32)
        start = control('start', 'start')
        for bad in (dict(start, extra=True), dict(start, steps=True), dict(start, steps=2),
                    dict(start, episode_id='episode-' + 'a' * 32), dict(start, kind='observe'),
                    dict(start, request_id='../bad'), no_motion,
                    dict(no_motion, moves=[{'robot': 'R0', 'motion': 'open', 'speed': True}]),
                    dict(no_motion, moves=[{'robot': 'R1', 'motion': 'fly', 'speed': .2}]),
                    dict(no_motion, moves=[{'robot': 'R0', 'motion': 'forward', 'speed': float('inf')}]),
                    dict(no_motion, moves=[{'robot': 'R0', 'motion': 'close', 'speed': 0}]),
                    control('duplicate', 'move', no_motion['episode_id'],
                            moves=[('R0', 'open', .2), ('R0', 'close', .2)])):
            with self.subTest(body=bad), self.assertRaises(CommandError):
                self.store.submit_control(bad)
        self.assertEqual(self.store.events(), [])
        with self.assertRaises(ControlConflict):
            self.store.submit_control(control('early', 'discard', no_motion['episode_id']))
        self.store.submit_control(start)
        self.assertTrue(self.worker.next_command())
        episode_id = self.store.status()['episode']['id']
        with self.assertRaises(ControlConflict):
            self.store.submit_control(control('stale', 'move', no_motion['episode_id'], moves=[('R0', 'raise', .2)]))
        with self.assertRaises(ControlConflict):
            self.store.submit_control(control('second-start', 'start'))
        self.store.submit_control(control('direct-discard', 'discard', episode_id))
        self.assertTrue(self.worker.next_command())
        self.assertEqual(self.store.status()['phase'], 'discarded')
        self.assertFalse(list((self.root / 'saved').iterdir()))

    def test_direct_moves_never_accumulate_behind_other_commands(self):
        self.run_command('에피소드 시작', 'text-start')
        episode_id = self.store.status()['episode']['id']
        prior = self.store.submit('관찰', 'text-observe')
        motion = control('direct-move', 'move', episode_id, moves=[('R0', 'forward', .1)])
        with self.assertRaises(ControlConflict):
            self.store.submit_control(motion)
        with self.store.connection(write=True) as db:
            db.execute("UPDATE commands SET status='working' WHERE seq=?", (prior['seq'],))
        with self.assertRaises(ControlConflict):
            self.store.submit_control(motion)
        with self.store.connection(write=True) as db:
            db.execute("UPDATE commands SET status='queued' WHERE seq=?", (prior['seq'],))
        self.assertTrue(self.worker.next_command())

        controls = [motion, dict(motion, request_id='racing-move')]

        def attempt(payload):
            try:
                return self.store.submit_control(payload)['request_id']
            except ControlConflict:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            accepted = [request_id for request_id in pool.map(attempt, controls) if request_id is not None]
        self.assertEqual(len(accepted), 1)
        pending = next(payload for payload in controls if payload['request_id'] == accepted[0])
        self.assertEqual(self.store.submit_control(pending)['status'], 'queued')
        self.store.submit_control(control('stop-while-busy', 'stop', episode_id))
        self.assertTrue(self.worker.next_command())
        self.assertTrue(self.worker.next_command())
        self.assertFalse(self.worker.next_command())
        self.assertEqual([tool for tool, _ in self.worker.runtime.actions], ['act', 'stop'])

    def test_existing_text_rows_and_request_ids_remain_separate(self):
        self.store.submit('에피소드 시작', 'legacy-start')
        with self.store.connection(write=True) as db:
            db.execute('DROP TABLE direct_commands')
        reopened = ManualEpisodes(self.root)
        with self.assertRaises(ControlConflict):
            reopened.submit_control(control('legacy-start', 'start'))
        self.assertTrue(self.worker.next_command())
        episode_id = reopened.status()['episode']['id']
        move = control('text-id', 'move', episode_id, moves=[('R1', 'close', .25)])
        spoof = json.dumps(move)
        self.run_command(spoof, move['request_id'])
        self.assertEqual(self.commands, [spoof])
        self.assertEqual(self.worker.runtime.actions[-1][1]['action'][1][CHANNELS.index('gripper')], 0.)
        with self.assertRaises(ControlConflict):
            reopened.submit_control(move)
        reopened.submit_control(dict(move, request_id='direct-id'))
        with self.assertRaises(CommandError):
            reopened.submit(spoof, 'direct-id')
        self.assertTrue(self.worker.next_command())
        self.assertEqual(self.worker.runtime.actions[-1][1]['action'][1][CHANNELS.index('gripper')], 1.)


if __name__ == '__main__':
    unittest.main()
