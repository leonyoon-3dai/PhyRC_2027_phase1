from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import numpy as np

from participant.collection import named_actions
from participant.ops import atlas_r1_side_view as view


def public_obs(*, r1_xy=(1.0, 0.), r1_yaw=0., r0_xy=(-1., 0.), grips=(True, False)):
    robot_0 = [*r0_xy, 0., 1., 0., 0., 0.]
    robot_1 = [*r1_xy, 0., np.cos(r1_yaw/2), 0., 0., np.sin(r1_yaw/2)]
    pads = [[.7, 0., .9, 1., 0., 0., 0.], [.4, 0., .7, 1., 0., 0., 0.]]
    return dict(base_pose_world=np.array([robot_0, robot_1]), grasp_pose_base=np.array(pads),
                gripper_close_command=np.array(grips))


def decision(purpose, action, **fields):
    return dict(purpose=purpose, worker=1, steps=2,
                action={robot: dict(zip(named_actions.CHANNELS, row.tolist(), strict=True))
                        for robot, row in zip(named_actions.ROBOTS, action, strict=True)},
                views=sorted(view.REQUIRED_VIEWS), support='anchor_only', route='clear',
                evidence='R0 파지 유지, R1은 열려 있고 이동 공간이 보입니다.', **fields)


class R1SideViewTests(unittest.TestCase):
    def setUp(self):
        self.obs = public_obs()
        self.report = {'r1_side_view_geometry': {'center_world_xy': [0., 0.]}}
        self.zero = np.zeros((2, 9), dtype=np.float32)

    def test_cameras_approve_the_deterministic_one_pulse_translation(self):
        review = dict(purpose='move', views=sorted(view.REQUIRED_VIEWS), support='anchor_only',
                      route='clear', evidence='열린 집게와 의자 사이에 여유가 있습니다.')
        actor = Mock()
        actor.invoke.return_value = {'decision': review}
        with (TemporaryDirectory() as temporary,
              patch.object(view.gates, 'prepare_observation', return_value=({}, []))):
            result = view.plan(Path(temporary), actor, self.obs, view.TRANSLATE, 2, self.report, '')
        prompt, _, schema = actor.invoke.call_args.args
        self.assertIn('normalized velocity fractions', prompt)
        self.assertNotIn('action', schema['properties'])
        action, proof = view.checked_plan(self.report, result['decision'], self.obs, view.TRANSLATE,
                                          [True, False], 2)
        self.assertAlmostEqual(float(np.linalg.norm(action[1, :2])), view.TRANSLATE_SPEED)
        self.assertGreater(proof['clockwise_projection'], .98)
        self.assertGreater(proof['radial_projection'], 0.)
        self.assertFalse(np.any(action[0]))
        self.assertFalse(np.any(action[1, 2:]))
        changed = action.copy()
        changed[1, 0] *= -1
        with self.assertRaises(ValueError):
            view.checked_plan(self.report, decision('move', changed), self.obs, view.TRANSLATE, [True, False], 2)

        settled = public_obs(r1_xy=(1.001, -.005))
        motion = view.measure_motion(self.report, self.obs, settled, view.TRANSLATE)
        self.assertTrue(motion['verified_direction'])
        self.assertAlmostEqual(motion['clockwise_travel_mm'], 4.995, places=3)
        self.report['r1_side_view_motion'] = {view.TRANSLATE: motion}
        with self.assertRaises(ValueError):
            view.checked_plan(self.report, decision('move', action), self.obs, view.TRANSLATE, [True, False], 2)

    def test_yaw_is_tiny_and_towards_a_current_target_and_requires_motion_before_parking(self):
        self.report['r1_side_view_motion'] = {view.TRANSLATE: {'verified_direction': True}}
        turn = self.zero.copy()
        turn[1, 2] = -.04
        outside = dict(kind='hem_path', u=235, v=176, usable=False)
        accepted, planned = view.checked_plan(self.report, decision('turn', turn, head_target=outside), self.obs,
                                               view.YAW, [True, False], 2)
        np.testing.assert_array_equal(accepted, turn)
        self.assertTrue(view.measure_motion(self.report, self.obs, public_obs(r1_yaw=-.008),
                                           view.YAW, planned)['verified_direction'])
        self.assertFalse(view.measure_motion(self.report, self.obs, public_obs(r1_yaw=.008),
                                            view.YAW, planned)['verified_direction'])
        moving_r0 = public_obs(r1_yaw=-.008, r0_xy=(-1.02, 0.))
        self.assertFalse(view.measure_motion(self.report, self.obs, moving_r0, view.YAW, planned)['verified_direction'])
        for command in (-turn, np.where(turn, -.08, 0.).astype(np.float32)):
            with self.assertRaises(ValueError):
                view.checked_plan(self.report, decision('turn', command, head_target=outside),
                                  self.obs, view.YAW, [True, False], 2)
        with self.assertRaises(ValueError):
            view.checked_plan(self.report, decision('park', self.zero, head_target=outside),
                              self.obs, view.YAW, [True, False], 2)
        centered = dict(outside, u=145, usable=True)
        park, _ = view.checked_plan(self.report, decision('park', self.zero, head_target=centered),
                                    self.obs, view.YAW, [True, False], 2)
        self.assertFalse(np.any(park))

    def test_same_target_drifting_outward_and_unsafe_contact_pause_yaw(self):
        turn = self.zero.copy()
        turn[1, 2] = -.04
        target = dict(kind='left_shoulder', u=218, v=155, usable=False)
        earlier = dict(target, u=208)
        self.report['r1_side_view_motion'] = {
            view.TRANSLATE: {'verified_direction': True},
            view.YAW: {'planned_r1_side_view': {'head_target': earlier}},
        }
        with self.assertRaises(ValueError):
            view.checked_plan(self.report, decision('turn', turn, head_target=target), self.obs,
                              view.YAW, [True, False], 2)
        with self.assertRaises(ValueError):
            view.checked_plan(self.report, decision('turn', turn, head_target=earlier), self.obs,
                              view.YAW, [True, True], 2)


if __name__ == '__main__':
    unittest.main()
