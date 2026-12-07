from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from participant.ops import atlas_r0_back_lift_held as motion


class BackRaiseTests(unittest.TestCase):
    def setUp(self):
        self.geometry = {'center_world_xy': [0., 0.], 'rear_world_xy': [0., .25]}
        self.obs = {
            'base_pose_world': np.array([[1., 0., 0., 0., 0., 0., 1.],
                                         [-1., 0., 0., 1., 0., 0., 0.]]),
            'grasp_pose_base': np.array([[.65, 0., .95, 1., 0., 0., 0.],
                                         [.40, 0., .90, 1., 0., 0., 0.]]),
            'fingertip_position_base': np.array([[[.65, .02, .95], [.65, -.02, .95]],
                                                 [[.40, .02, .90], [.40, -.02, .90]]]),
            'controller_target': np.zeros((2, 9)),
            'joint_position': np.zeros((2, 13)),
            'gripper_close_command': np.ones((2, 1), dtype=bool),
        }
        self.obs['controller_target'][1, 0] = .8
        self.obs['joint_position'][1, 3] = .8
        self.scales = {'BASE_LINEAR_RATE': .616, 'LIFT_RATE': 1.54}

    def test_aligned_candidate_moves_only_two_requested_channels(self):
        tracking = motion.start(self.obs, base_local=True)
        tracking['contact_minimums'] = {'r0': {}, 'r1': {}}
        action, plan = motion.back_raise_candidate(self.geometry, self.obs, tracking, self.scales)
        np.testing.assert_array_equal(np.argwhere(action), [[0, 0], [1, 3]])
        self.assertLess(action[0, 0], 0.)
        self.assertGreater(action[1, 3], 0.)
        self.assertGreater(plan['nominal_backward_mm'], 0.)
        self.assertGreater(plan['nominal_r1_raise_mm'], 0.)

    def run_motion(self, *, reverse=True, rise=True, target_rise=True, grip_check=True):
        source = dict(source_r0_back_r1_raise=True, source_r0_keep_both_grips=True, source_r0_local_backward=True,
                      slot_path='/output/checkpoint.npz', source_group='atlas-demo0026-a01',
                      source_r0_rear_geometry=self.geometry)
        sim = SimpleNamespace(observation_step=0)
        report, actions, issued = {}, [], []
        observed = self.obs

        def dispatch(simulator, command, count, report, item, *, settling):
            nonlocal observed
            simulator.observation_step += count
            issued.append(command.copy())
            if not settling:
                observed = {key: value.copy() for key, value in observed.items()}
                if reverse:
                    observed['base_pose_world'][0, 0] += .002
                if rise:
                    observed['joint_position'][1, 3] += .0003
                if target_rise:
                    observed['controller_target'][1, 0] += .0005
            return observed, True

        def notes(folder, step, **kwargs):
            return [{'observation': 'Stop after the first settled pulse.'}] if step == 4 else []

        failure = None if grip_check else ValueError('The live checkpoint did not retain both grips')
        with (patch('participant.ops.atlas_review_slot_source.verify_r1_holding_attachments'),
              patch.object(motion.atlas_branch, 'check_native_attachments', side_effect=failure),
              patch.object(motion.practice, 'read',
                           return_value={'public_interface': {'action_scales': self.scales}}),
              patch.object(motion.practice, 'write'), patch.object(motion.practice, 'check_window'),
              patch.object(motion.gates, 'write_report'), patch.object(motion.atlas_plan_hold, 'live_frame_notes', side_effect=notes)):
            outcome = motion.run(Path('run'), source, sim, self.obs, report, actions, None, dispatch)
        return outcome, report, issued

    def test_progress_is_measured_separately_and_settles_neutral(self):
        outcome, report, issued = self.run_motion()
        self.assertEqual(outcome, 'operator_feedback')
        self.assertEqual(len(issued), 2)
        self.assertFalse(issued[1].any())
        self.assertGreater(report['r0_back_r1_raise_r0_backward_mm'], 0.)
        self.assertGreater(report['r0_back_r1_raise_r1_raise_mm'], 0.)

    def test_stops_both_when_either_action_fails_to_progress(self):
        for progress in ({'reverse': False}, {'rise': False}, {'target_rise': False}):
            with self.subTest(progress=progress):
                outcome, report, issued = self.run_motion(**progress)
                self.assertEqual(outcome, 'uncertain')
                self.assertEqual(len(issued), 2)
                self.assertEqual(report['closure_reason'], 'r0_back_r1_raise_native_direction_unconfirmed')

    def test_does_not_start_reverse_at_r1_lift_limit(self):
        self.obs['controller_target'][1, 0] = motion.LIFT_UPPER_LIMIT_M
        outcome, report, issued = self.run_motion()
        self.assertEqual(outcome, 'completed')
        self.assertEqual(report['closure_reason'], 'r0_back_r1_raise_lift_limit')
        self.assertEqual(issued, [])

    def test_does_not_start_when_live_grips_fail_to_match(self):
        outcome, report, issued = self.run_motion(grip_check=False)
        self.assertEqual(outcome, 'uncertain')
        self.assertEqual(report['closure_reason'], 'r0_back_r1_raise_native_grip_unconfirmed')
        self.assertEqual(issued, [])


if __name__ == '__main__':
    unittest.main()
