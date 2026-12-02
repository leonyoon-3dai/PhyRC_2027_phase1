from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import numpy as np

from participant.ops import atlas_r1_left_arm_view as view


GEOMETRY = dict(center_world_xy=[0.,0.],rear_world_xy=[0.,.5])
RATES = dict(linear_rate=.616,angular_rate=2.86)
TARGET = dict(kind='left_upper_arm',u=230,v=246,usable=False)


def obs(*, x=.60, y=0., yaw=180., clock=1., inner_tip=(.37,.21,1.)):
    half = np.deg2rad(yaw/2)
    return dict(base_pose_world=np.array([[-.75,0.,0.,1.,0.,0.,0.],[x,y,0.,np.cos(half),0.,0.,np.sin(half)]]),
                grasp_pose_base=np.array([[.28,0.,1.2,1.,0.,0.,0.],[.27,.23,1.,1.,0.,0.,0.]]),
                fingertip_position_base=np.array([[[.28,.015,1.2],[.28,-.015,1.2]],[[.25,.30,1.],inner_tip]]),
                gripper_close_command=np.array([True,False]),joint_position=np.zeros((2,13)), simulation_time_s=clock)


def directive(phase, **changes):
    result = dict(reposition_phase=phase,head_target=TARGET,simulation_time_s=1.,support='anchor_only',
                  route='clear',r0_route='unclear',slack='slack',views=sorted(view.REQUIRED_VIEWS),
                  evidence='들린 왼팔 옆에서 열린 집게 경로를 확인했습니다.',anchor_retained=True)
    result.update(changes)
    return result


class R1LeftArmViewTests(unittest.TestCase):
    def test_translation_is_clockwise_and_outward_with_only_r1_base_translation(self):
        current = obs()
        action,plan = view.allow(GEOMETRY,current,view.TRANSLATE,2,directive(view.TRANSLATE),**RATES)
        self.assertFalse(np.any(action[0]))
        self.assertFalse(np.any(action[1,2:]))
        self.assertEqual(plan['expected_grips'],[True,False])
        self.assertAlmostEqual(plan['clockwise_projection'],.977,places=3)
        self.assertAlmostEqual(plan['radial_projection'],.215,places=3)
        self.assertAlmostEqual(plan['nominal_travel_mm'],4.928)
        measured = view.measure(GEOMETRY,current,obs(x=.601,y=-.004,clock=1.2),view.TRANSLATE,plan)
        self.assertTrue(measured['verified_direction'])
        self.assertGreater(measured['clockwise_travel_mm'],3.9)
        self.assertGreater(measured['radial_change_mm'],0.)

    def test_yaw_spends_an_image_budget_and_blocks_a_near_fingertip_sweep(self):
        current = obs()
        action,plan = view.allow(GEOMETRY,current,view.YAW,2,directive(view.YAW),**RATES)
        self.assertEqual(np.count_nonzero(action),1)
        self.assertAlmostEqual(float(action[1,2]),-.075)
        self.assertEqual(plan['remaining_yaw_deg'],-6.)
        measured = view.measure(GEOMETRY,current,obs(yaw=179.,clock=1.2),view.YAW,plan)
        self.assertTrue(measured['verified_direction'])
        self.assertAlmostEqual(measured['remaining_yaw_deg'],-5.)
        self.assertFalse(view.head_aligned(TARGET))
        self.assertTrue(view.head_aligned(dict(TARGET,u=150,usable=True)))
        with self.assertRaisesRegex(ValueError,'Re-observe'):
            view.allow(GEOMETRY,current,view.YAW,2,directive(view.YAW),remaining_yaw_deg=-.02,**RATES)
        too_near = obs(inner_tip=(.545,.1965,1.))
        with self.assertRaisesRegex(view.MotionClearanceError,'predicted R1'):
            view.allow(GEOMETRY,too_near,view.YAW,2,directive(view.YAW),**RATES)

    def test_uses_four_specific_public_views_and_rejects_stale_or_incomplete_clearance(self):
        actor = Mock()
        decisions = dict(directive(view.YAW))
        decisions.pop('reposition_phase')
        decisions.pop('simulation_time_s')
        decisions.pop('anchor_retained')
        actor.invoke.return_value = dict(decision=decisions,model='gpt-6.2-sol',effort='ultra')
        cameras = [Path(f'{name}.png') for name in (*sorted(view.REQUIRED_VIEWS),'robot_0_head')]
        with (TemporaryDirectory() as tmp,
              patch.object(view.gates,'prepare_observation',return_value=({},cameras))):
            receipt = view.observe_reposition(Path(tmp),actor,obs(),phase=view.YAW)
        self.assertTrue(receipt['anchor_retained'])
        self.assertEqual({image.stem for image in actor.invoke.call_args.args[1]},view.REQUIRED_VIEWS)
        self.assertFalse(receipt['verified_grip'])
        for phase,current,proof in ((view.TRANSLATE,obs(),receipt),
                                    (view.YAW,obs(clock=3.02),receipt),
                                    (view.YAW,obs(),dict(receipt,views=['overview','robot_1_head'])),
                                    (view.YAW,obs(),dict(receipt,route='unclear'))):
            with self.subTest(phase=phase,proof=proof),self.assertRaisesRegex(ValueError,'recent public proof'):
                view.allow(GEOMETRY,current,phase,2,proof,**RATES)


if __name__=='__main__':
    unittest.main()
