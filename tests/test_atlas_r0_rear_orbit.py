import unittest

import numpy as np

from participant.ops import atlas_r0_clockwise_rear_held as motion


class CounterclockwiseRearOrbitTests(unittest.TestCase):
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
        }
        self.scales = {'BASE_LINEAR_RATE': .616, 'BASE_ANGULAR_RATE': 2.86}

    def test_counterclockwise_pulse_advances_inward_facing_r0_base_only(self):
        track = motion._counterclockwise_start(self.geometry, self.obs)
        action, plan = motion.counterclockwise_candidate(self.geometry, self.obs, track, self.scales)
        self.assertEqual(track['remaining_rear_deg'], 90.)
        self.assertGreater(plan['motion_world_xy'][1], 0.)
        self.assertGreater(plan['r0_nominal_yaw_deg'], 0.)
        self.assertEqual(plan['r0_head_bearing_error_deg'], 0.)
        self.assertFalse(action[0, 3:].any())
        self.assertFalse(action[1].any())

        # The original clockwise executor retains its original tangent and yaw.
        old_track = motion.start(self.geometry, self.obs)
        _, clockwise = motion.candidate(self.geometry, self.obs, old_track, self.scales)
        self.assertEqual(old_track['remaining_rear_deg'], 270.)
        self.assertLess(clockwise['motion_world_xy'][1], 0.)
        self.assertLess(clockwise['r0_nominal_yaw_deg'], 0.)

    def test_saved_held_contact_is_allowed_but_reducing_clearance_stops(self):
        self.obs['grasp_pose_base'][0, 0] = .89
        track = motion._counterclockwise_start(self.geometry, self.obs)
        self.assertAlmostEqual(track['clearance_floors']['grasp_wearer_m'], .109)
        motion.counterclockwise_candidate(self.geometry, self.obs, track, self.scales)
        self.obs['grasp_pose_base'][0, 0] = .894
        with self.assertRaisesRegex(ValueError, 'reduce clearance'):
            motion.counterclockwise_candidate(self.geometry, self.obs, track, self.scales)

    def test_initial_chassis_breach_and_lost_head_bearing_fail_closed(self):
        self.obs['base_pose_world'][0, 0] = .47
        with self.assertRaisesRegex(ValueError, 'chassis'):
            motion._counterclockwise_start(self.geometry, self.obs)
        self.obs['base_pose_world'][0, 0] = 1.
        self.obs['base_pose_world'][0, 3:] = [1., 0., 0., 0.]
        track = motion._counterclockwise_start(self.geometry, self.obs)
        with self.assertRaisesRegex(ValueError, 'head camera'):
            motion.counterclockwise_candidate(self.geometry, self.obs, track, self.scales)

    def test_reduced_retry_checks_yaw_ahead_of_translation(self):
        self.obs['grasp_pose_base'][0, :2] = [.89, -.17]
        self.obs['fingertip_position_base'][0, :, 1] -= .17
        start = motion._counterclockwise_start(self.geometry, self.obs)
        frozen = start['clearance_floors']
        track = motion._counterclockwise_start(self.geometry, self.obs, frozen_floors=frozen)
        with self.assertRaisesRegex(ValueError, 'reduce clearance'):
            motion.counterclockwise_candidate(self.geometry, self.obs, track, self.scales,
                                              speed_multiplier=.35, independent_sweep=True)
        action, plan = motion.reduced_counterclockwise_candidate(self.geometry, self.obs, track, self.scales, .35)
        self.assertLess(plan['orbit_speed_multiplier'], .35)
        self.assertGreater(plan['motion_world_xy'][1], 0.)
        self.assertFalse(action[0, 3:].any())
        self.assertFalse(action[1].any())
        self.assertTrue(all(plan['predicted_clearance'][key] >= floor for key, floor in frozen.items()))

    def test_retry_rejects_a_new_restore_below_the_earlier_frozen_floor(self):
        self.obs['grasp_pose_base'][0, 0] = .89
        frozen = motion._counterclockwise_start(self.geometry, self.obs)['clearance_floors']
        self.obs['grasp_pose_base'][0, 0] = .893
        track = motion._counterclockwise_start(self.geometry, self.obs, frozen_floors=frozen)
        self.assertEqual(track['clearance_floors']['grasp_wearer_m'], frozen['grasp_wearer_m'])
        with self.assertRaisesRegex(ValueError, 'No reduced R0 pulse'):
            motion.reduced_counterclockwise_candidate(self.geometry, self.obs, track, self.scales, .35)


if __name__ == '__main__':
    unittest.main()
