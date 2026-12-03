import unittest

import numpy as np

from participant.collection.boundary import CONTRACT
from participant.ops import atlas_r1_vertical_yellow as skill


class VerticalYellowTests(unittest.TestCase):
    def observation(self):
        rgb = np.zeros((5,256,256,3),dtype=np.uint8)
        depth = np.full((5,256,256,1),.2,dtype=np.float32)
        wrist = CONTRACT['competition_access']['allowed_cameras'].index('robot_1_wrist')
        rgb[wrist,119:122,99:102] = [230,215,12]
        return dict(base_pose_world=[[0.,0.,0.,1.,0.,0.,0.],[1.,0.,0.,1.,0.,0.,0.]],
                    grasp_pose_base=[[0.,0.,1.,1.,0.,0.,0.],[.4,0.,1.,1.,0.,0.,0.]],
                    fingertip_position_base=[[[0.,0.,1.],[0.,0.,1.]],[[.4,0.,1.09],[.4,0.,.91]]],
                    joint_position=np.zeros((2,13)),gripper_close_command=[True,False],
                    simulation_time_s=1.,rgb=rgb,depth=depth,depth_valid=np.ones_like(depth,dtype=bool))

    def proof(self,**changes):
        return dict(dict(route='clear',support='anchor_only',anchor_retained=True,purpose='close',
                         target=skill.TARGET,contact='between_open_pads',simulation_time_s=1.,
                         views=list(skill.VIEWS),pad_a=dict(u=100,v=70),pad_b=dict(u=100,v=185),
                         target_pixel=dict(u=100,v=120)),**changes)

    def test_only_current_depth_aligned_yellow_between_vertical_pads_can_close(self):
        obs = self.observation()
        proof = self.proof()
        action,plan = skill.candidate({},obs,skill.CLOSE,proof)
        expected = np.zeros((2,9))
        expected[1,8] = 1.
        np.testing.assert_array_equal(action,expected)
        self.assertEqual(plan['minimum_capture_transitions'],28)
        self.assertFalse(skill.close_ready(self.proof(simulation_time_s=.9),obs))
        self.assertFalse(skill.close_ready(self.proof(target='unconfirmed'),obs))
        wrist = CONTRACT['competition_access']['allowed_cameras'].index('robot_1_wrist')
        obs['depth'][wrist,119:122,99:102,0] = .35
        self.assertFalse(skill.close_ready(proof,obs))
        obs['depth'][wrist,119:122,99:102,0] = .2
        obs['fingertip_position_base'][1] = [[.4,.09,1.],[.4,-.09,1.]]
        self.assertFalse(skill.close_ready(proof,obs))

    def test_two_separated_pulses_require_a_full_sweep_review(self):
        obs = self.observation()
        proof = self.proof(purpose='correct',contact='separate',axis='wrist_yaw',sign=1,
                           near_docking=False,batch_clear=True)
        action,plan = skill.candidate({},obs,skill.EXTEND,proof)
        self.assertEqual(plan['authorized_pulses'],2)
        self.assertAlmostEqual(float(action[1,5]),.080)
        self.assertEqual(np.count_nonzero(action),1)
        obs['simulation_time_s'] = 1.2
        skill.candidate({},obs,skill.EXTEND,proof)
        with self.assertRaises(ValueError):
            skill.candidate({},obs,skill.EXTEND,dict(proof,near_docking=True))
        obs['simulation_time_s'] = 1.4
        with self.assertRaises(ValueError):
            skill.candidate({},obs,skill.EXTEND,proof)

    def test_straight_source_can_close_on_blue_only_at_current_pad_depth(self):
        obs = self.observation()
        wrist = CONTRACT['competition_access']['allowed_cameras'].index('robot_1_wrist')
        proof = self.proof(target=skill.STRAIGHT_TARGET)
        obs['rgb'][wrist,119:122,99:102] = [16,22,221]
        self.assertTrue(skill.close_ready(proof,obs,straight=True))
        self.assertFalse(skill.close_ready(proof,obs))
        obs['depth'][wrist,119:122,99:102,0] = .48
        self.assertFalse(skill.close_ready(proof,obs,straight=True))

    def test_straight_source_limits_batch_to_far_visible_gap_and_extension_only(self):
        obs = self.observation()
        proof = self.proof(purpose='extend',target=skill.STRAIGHT_TARGET,contact='separate',
                           axis='arm_extension',sign=1,near_docking=False,batch_clear=True,
                           forward_gap_mm=280.)
        action,plan = skill.candidate({},obs,skill.EXTEND,proof,straight=True)
        self.assertEqual(plan['authorized_pulses'],4)
        self.assertAlmostEqual(float(action[1,4]),.070)
        self.assertEqual(np.count_nonzero(action),1)
        self.assertEqual(skill.candidate({},obs,skill.EXTEND,dict(proof,forward_gap_mm=30.),
                                         straight=True)[1]['authorized_pulses'],1)
        with self.assertRaises(ValueError):
            skill.candidate({},obs,skill.EXTEND,dict(proof,axis='lift'),straight=True)
        obs['simulation_time_s'] = 1.6
        skill.candidate({},obs,skill.EXTEND,proof,straight=True)
        with self.assertRaises(ValueError):
            skill.candidate({},obs,skill.EXTEND,dict(proof,forward_gap_mm=30.),straight=True)
        obs['simulation_time_s'] = 1.8
        with self.assertRaises(ValueError):
            skill.candidate({},obs,skill.EXTEND,proof,straight=True)

    def test_at_pose_scope_checks_the_same_plane_and_emits_only_close(self):
        obs = self.observation()
        proof = self.proof(target=skill.STRAIGHT_TARGET)
        wrist = CONTRACT['competition_access']['allowed_cameras'].index('robot_1_wrist')
        obs['rgb'][wrist,119:122,99:102] = [16,22,221]
        obs['depth'][wrist,119:122,99:102,0] = .222
        self.assertTrue(skill.close_ready(proof,obs,straight=True))
        self.assertFalse(skill.close_ready(proof,obs,grasp_at_pose=True))
        obs['depth'][wrist,119:122,99:102,0] = .204
        action,plan = skill.candidate({},obs,skill.CLOSE,proof,grasp_at_pose=True)
        self.assertEqual(np.count_nonzero(action),1)
        self.assertEqual(action[1,8],1.)
        self.assertEqual(plan['steps'],1)
        self.assertEqual(plan['minimum_capture_transitions'],28)
        with self.assertRaisesRegex(ValueError,'closure and settled verification only'):
            skill.candidate({},obs,skill.EXTEND,proof,grasp_at_pose=True)

    def test_operator_local_pulse_checks_native_clearance_and_stops_for_positive_depth_blocker(self):
        obs = self.observation()
        proof = self.proof(operator_local_step=True,route='unclear',purpose='hold',contact='separate')
        geometry = dict(center_world_xy=[0.,0.],rear_world_xy=[0.,.5])
        pulse = dict(steps=2,rate=1.21,speed=.055)
        action,plan = skill.operator_extension_candidate(geometry,obs,proof,**pulse)
        self.assertEqual(np.argwhere(action).tolist(),[[1,4]])
        self.assertEqual(plan['authorized_pulses'],1)
        self.assertFalse(skill.close_ready(proof,obs,straight=True))
        with self.assertRaisesRegex(ValueError,'without confirmed contact'):
            skill.operator_extension_candidate(geometry,obs,dict(proof,route='unsafe'),**pulse)
        wrist = CONTRACT['competition_access']['allowed_cameras'].index('robot_1_wrist')
        obs['rgb'][wrist,70,100] = [14,18,226]
        obs['depth'][wrist,70,100,0] = .203
        with self.assertRaisesRegex(ValueError,'cloth within the local forward pulse'):
            skill.operator_extension_candidate(geometry,obs,proof,**pulse)


if __name__=='__main__':
    unittest.main()
