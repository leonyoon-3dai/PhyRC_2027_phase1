from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from participant.ops import atlas_open_gripper_head_views as motion


class OpenHeadViewTests(unittest.TestCase):
    def setUp(self):
        self.geometry = {'center_world_xy': [0., 0.], 'rear_world_xy': [0., .25]}
        root_half = np.sqrt(.5)
        self.obs = {
            'base_pose_world': np.array([[0., 1., 0., root_half, 0., 0., -root_half],
                                         [0., -1., 0., root_half, 0., 0., root_half]]),
            'grasp_pose_base': np.array([[.85, 0., .95, 1., 0., 0., 0.],
                                         [.50, 0., .90, 1., 0., 0., 0.]]),
            'fingertip_position_base': np.array([[[.85, .02, .95], [.85, -.02, .95]],
                                                 [[.50, .02, .90], [.50, -.02, .90]]]),
            'controller_target': np.zeros((2, 9)),
            'joint_position': np.zeros((2, 13)),
            'gripper_close_command': np.ones((2, 1), dtype=bool),
        }
        self.scales = {'BASE_LINEAR_RATE': .616, 'BASE_ANGULAR_RATE': 2.86}

    def opened(self):
        obs = {key: value.copy() for key, value in self.obs.items()}
        obs['gripper_close_command'][:] = False
        obs['controller_target'][:, 5] = .5
        obs['joint_position'][:, -2:] = .45
        return obs

    def test_first_action_only_opens_the_two_grippers(self):
        action = motion.release_candidate()
        np.testing.assert_array_equal(np.argwhere(action), [[0, 8], [1, 8]])
        np.testing.assert_array_equal(action[:, 8], [-1., -1.])
        with self.assertRaisesRegex(ValueError, 'must be open'):
            motion.candidate(self.geometry, self.obs, 0, self.scales)

    def test_near_open_gripper_must_retreat_before_other_base_motion(self):
        obs = self.opened()
        action, plan, _ = motion.candidate(self.geometry, obs, 0, self.scales)
        self.assertEqual(plan['motion_stage'], 'retreat')
        self.assertGreater(plan['movement_world_xy'][1], 0.)
        self.assertFalse(action[1].any())
        self.assertFalse(action[0, 2:].any())

    def test_front_and_rear_aligned_positions_can_stop_for_camera_review(self):
        obs = self.opened()
        obs['grasp_pose_base'][0, 0] = .5
        obs['fingertip_position_base'][0, :, 0] = .5
        for worker in (0, 1):
            _, side, heading = motion.alignment(self.geometry, obs, worker)
            self.assertAlmostEqual(side, 0.)
            self.assertAlmostEqual(heading, 0.)
            self.assertIsNone(motion.candidate(self.geometry, obs, worker, self.scales))

    def test_proximity_cannot_be_worsened_below_open_clearance(self):
        obs = self.opened()
        margins, below = motion._clearance(self.geometry, obs)
        floors = {robot: {key: margins[robot][key] for key in keys} for robot, keys in below.items()}
        closer = motion._project(obs, 0, np.array([0., -.005]), 0.)
        with self.assertRaises(motion.MotionClearanceError):
            motion._check_clearance(self.geometry, closer, floors, 0, retreat=True)

    def test_arm_target_drift_during_release_prevents_base_motion(self):
        source = dict(source_r0_rear_geometry=self.geometry, source_group='atlas-demo0026-a01',
                      slot_path='/output/checkpoint.npz')
        sim = SimpleNamespace(observation_step=0)
        report, actions, issued = {}, [], []
        opened = self.opened()
        opened['controller_target'][0, 1] = .001

        def dispatch(simulator, command, count, *_args, **_kwargs):
            simulator.observation_step += count
            issued.append(command.copy())
            return opened, True

        with (patch.object(motion.atlas_branch, 'check_native_attachments'),
              patch.object(motion.practice, 'read', return_value={'public_interface': {'action_scales': self.scales}}),
              patch.object(motion.practice, 'write'), patch.object(motion.practice, 'check_window'),
              patch.object(motion.gates, 'write_report'),
              patch.object(motion.atlas_plan_hold, 'live_frame_notes', return_value=[])):
            status = motion.run(Path('run'), source, sim, self.obs, report, actions, None, dispatch, reviewer=None)
        self.assertEqual(status, 'uncertain')
        self.assertEqual(report['closure_reason'], 'open_gripper_head_views_release_unconfirmed')
        self.assertEqual(len(issued), 2)
        np.testing.assert_array_equal(issued[0], motion.release_candidate())
        self.assertFalse(issued[1].any())

    def test_dual_reverse_uses_only_two_negative_local_base_axes(self):
        obs = self.opened()
        obs['joint_position'][:, -2] = [.216, .278]
        self.assertFalse(motion.open_jaws(obs))
        self.assertTrue(motion.released_grips(obs))
        action, plan, _ = motion.dual_reverse_candidate(self.geometry, obs, self.scales)
        np.testing.assert_array_equal(np.argwhere(action), [[0, 0], [1, 0]])
        self.assertTrue(np.all(action[:, 0] < 0.))
        self.assertGreater(plan['movement_world_xy'][0][1], 0.)
        self.assertLess(plan['movement_world_xy'][1][1], 0.)

    def test_dual_reverse_rejects_either_chassis_pointing_away_from_wearer(self):
        obs = self.opened()
        obs['base_pose_world'][1, 6] *= -1.
        with self.assertRaisesRegex(motion.MotionClearanceError, 'Both reverse axes'):
            motion.dual_reverse_candidate(self.geometry, obs, self.scales)


if __name__ == '__main__':
    unittest.main()
