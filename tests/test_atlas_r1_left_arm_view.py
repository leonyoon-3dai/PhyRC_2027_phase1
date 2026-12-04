from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import numpy as np

from participant.ops import atlas_r1_left_arm_view as view
from participant.ops import atlas_r1_front_orbit as orbit
from participant.ops import atlas_r1_gripper_axis_backaway as backaway
from participant.ops import atlas_r1_forward_then_clockwise_yaw as advance
from participant.ops import atlas_r1_face_wearer as face_wearer
from participant.ops import atlas_r1_held_extension as held_extension
from participant.ops import atlas_r1_held_lift as held_lift
from participant.ops import atlas_r1_release_retract_face as release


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
    def test_release_recovery_only_accepts_separating_intergripper_clearance(self):
        clear = dict(view.CLEARANCE_FLOORS)
        initial = dict(clear, fingertip_r0_m=.245)
        improved = dict(clear, fingertip_r0_m=.249)
        self.assertTrue(release._recovery_path_clear([initial, improved, clear]))
        self.assertFalse(release._recovery_path_clear([improved, initial, clear]))
        self.assertFalse(release._recovery_path_clear([initial, dict(improved, grasp_wearer_m=.299), clear]))
        self.assertFalse(release._recovery_path_clear([initial, clear, dict(clear, fingertip_r0_m=.24999)]))

    def test_r1_release_retract_advance_then_yaw_uses_one_stage_at_a_time(self):
        scales = dict(ARM_RATE=1.21, BASE_LINEAR_RATE=.616, BASE_ANGULAR_RATE=2.86)
        source = obs(x=1.2, y=.8, yaw=205.)
        source.update(gripper_close_command=np.array([True, True]), controller_target=np.zeros((2, 9)))
        source['joint_position'][1, 4:8] = .32 / 4
        source['controller_target'][1, 1] = .32
        tracking = release.start(GEOMETRY, source)
        action, plan = release.candidate(GEOMETRY, source, tracking, scales)
        self.assertEqual(np.argwhere(action).tolist(), [[1, 8]])
        self.assertEqual(action[1, 8], -1.)

        opened = {key: np.copy(value) for key, value in source.items()}
        opened['gripper_close_command'][1] = False
        opened['controller_target'][1, 5] = .5
        opened['joint_position'][1, -2:] = .5
        self.assertTrue(release.measure(GEOMETRY, source, opened, opened, plan, tracking)['verified_direction'])
        self.assertEqual(tracking['stage'], release.RETRACT)
        action, plan = release.candidate(GEOMETRY, opened, tracking, scales)
        self.assertEqual(np.argwhere(action).tolist(), [[1, 4]])
        self.assertLess(action[1, 4], 0.)

        retracted = {key: np.copy(value) for key, value in opened.items()}
        retracted['controller_target'][1, 1] -= release.RETRACT_M
        retracted['joint_position'][1, 4:8] -= release.RETRACT_M / 4
        retracted['grasp_pose_base'][1, 0] -= release.RETRACT_M
        retracted['fingertip_position_base'][1, :, 0] -= release.RETRACT_M
        self.assertTrue(release.measure(GEOMETRY, opened, retracted, retracted, plan, tracking)['verified_direction'])
        self.assertEqual(tracking['stage'], release.ADVANCE)
        action, plan = release.candidate(GEOMETRY, retracted, tracking, scales)
        self.assertFalse(np.any(action[0]))
        self.assertTrue(np.any(action[1, :2]))
        self.assertFalse(np.any(action[1, 2:]))

        advanced = {key: np.copy(value) for key, value in retracted.items()}
        advanced['base_pose_world'][1, :2] += release.ADVANCE_M * np.asarray(tracking['wearer_forward_world_xy'])
        self.assertTrue(release.measure(GEOMETRY, retracted, advanced, advanced, plan, tracking)['verified_direction'])
        self.assertEqual(tracking['stage'], release.FACE)
        action, plan = release.candidate(GEOMETRY, advanced, tracking, scales)
        self.assertEqual(np.argwhere(action).tolist(), [[1, 2]])
        self.assertEqual(np.sign(action[1, 2]), np.sign(tracking['aim_error_deg']))
        advanced['controller_target'][0, 0] += .01
        with self.assertRaisesRegex(ValueError, 'original R0 anchor'):
            release.candidate(GEOMETRY, advanced, tracking, scales)

    def test_operator_yaw_exception_applies_only_to_the_approved_left_gripper_floor(self):
        initial = dict(obs(x=1.2, y=-.8, yaw=146.), gripper_close_command=[True, True],
                       controller_target=np.zeros((2, 9)))
        source = dict(face_wearer.OPERATOR_CLEARANCE_SOURCE,
                      source_r1_face_wearer_operator_clearance_override=True)
        with self.assertRaisesRegex(ValueError, 'verified left'):
            face_wearer.start(GEOMETRY, initial, continue_clockwise=True,
                              source=dict(source, target_run='atlas-demo0201-a01'))
        standard = face_wearer.start(GEOMETRY, initial, continue_clockwise=True)
        override = face_wearer.start(GEOMETRY, initial, continue_clockwise=True, source=source)
        margins = view._clearance(GEOMETRY, initial)
        margins['fingertip_r0_m'] = .249
        with patch.object(view, '_clearance', return_value=margins):
            with self.assertRaises(view.MotionClearanceError):
                face_wearer.candidate(GEOMETRY, initial, standard, 2, 2.86)
            action, plan = face_wearer.candidate(GEOMETRY, initial, override, 2, 2.86)
            self.assertEqual(np.argwhere(action).tolist(), [[1, 2]])
            self.assertLess(action[1, 2], 0.)
            self.assertTrue(plan['operator_clearance_override'])
            self.assertGreater(plan['r0_gripper_envelope_gap_m'], 0.)
            settled = dict(initial, base_pose_world=obs(x=1.2, y=-.8, yaw=145.6)['base_pose_world'])
            self.assertTrue(face_wearer.measure(GEOMETRY, initial, settled, settled, plan, override)['verified_direction'])
            overlapping = {key: np.array(value, copy=True) for key, value in initial.items()}
            for key in ('base_pose_world', 'grasp_pose_base', 'fingertip_position_base'):
                overlapping[key][0] = overlapping[key][1]
            with self.assertRaisesRegex(view.MotionClearanceError, 'overlaps'):
                face_wearer.candidate(GEOMETRY, overlapping, override, 2, 2.86)
            margins['grasp_wearer_m'] = .299
            with self.assertRaises(view.MotionClearanceError):
                face_wearer.candidate(GEOMETRY, initial, override, 2, 2.86)

    def test_held_lift_shortens_sweep_and_verifies_only_upward_motion(self):
        initial = dict(obs(x=1.2, y=-.8, yaw=146.), gripper_close_command=[True, True],
                       controller_target=np.zeros((2, 9)))
        tracking = held_lift.start(GEOMETRY, initial)
        margins = view._clearance(GEOMETRY, initial)
        margins['fingertip_r0_m'] = .2577
        with patch.object(view, '_clearance', return_value=margins):
            action, plan = held_lift.candidate(GEOMETRY, initial, tracking, 2, 1.54)
        self.assertEqual(np.argwhere(action).tolist(), [[1, 3]])
        self.assertAlmostEqual(action[1, 3], .03)
        self.assertGreaterEqual(plan['predicted_clearance']['fingertip_r0_m'], .25)

        settled = {key: np.array(value, copy=True) for key, value in initial.items()}
        settled['joint_position'][1, 3] += .004
        settled['controller_target'][1, 0] += .004
        settled['grasp_pose_base'][1, 2] += .004
        settled['fingertip_position_base'][1, :, 2] += .004
        measured = held_lift.measure(GEOMETRY, initial, settled, settled, plan, tracking)
        self.assertTrue(measured['verified_direction'])
        self.assertAlmostEqual(measured['total_lift_mm'], 4.)
        self.assertAlmostEqual(measured['pad_upward_mm'], 4.)
        settled['controller_target'][1, 1] += .004
        self.assertFalse(held_lift.measure(GEOMETRY, initial, settled, settled, plan, tracking)['verified_direction'])

    def test_held_extension_commands_only_telescope_and_verifies_settled_forward_motion(self):
        initial = dict(obs(x=1.2, y=-.8, yaw=146.), gripper_close_command=[True, True],
                       controller_target=np.zeros((2, 9)))
        tracking = held_extension.start(GEOMETRY, initial)
        action, plan = held_extension.candidate(GEOMETRY, initial, tracking, 2, 1.21)
        self.assertEqual(np.argwhere(action).tolist(), [[1, 4]])
        self.assertGreater(action[1, 4], 0.)
        self.assertEqual(plan['expected_grips'], [True, True])

        settled = {key: np.array(value, copy=True) for key, value in initial.items()}
        settled['joint_position'][1, 4:8] += .001
        settled['controller_target'][1, 1] += .004
        settled['grasp_pose_base'][1, 0] += .004
        settled['fingertip_position_base'][1, :, 0] += .004
        measured = held_extension.measure(GEOMETRY, initial, settled, settled, plan, tracking)
        self.assertTrue(measured['verified_direction'])
        self.assertAlmostEqual(measured['total_extension_mm'], 4.)
        self.assertAlmostEqual(measured['pad_forward_mm'], 4.)
        settled['gripper_close_command'][1] = False
        self.assertFalse(held_extension.measure(GEOMETRY, initial, settled, settled, plan, tracking)['verified_direction'])

    def test_face_wearer_turns_in_place_by_the_shortest_gripper_bearing(self):
        for initial_yaw, sign in ((129.,1),(146.,-1)):
            with self.subTest(initial_yaw=initial_yaw):
                yaw = initial_yaw
                current = dict(obs(x=1.2,y=-.8,yaw=yaw),gripper_close_command=[True,True],
                               controller_target=np.zeros(18))
                tracking = face_wearer.start(GEOMETRY,current)
                for _ in range(25):
                    if abs(tracking['aim_error_deg'])<=face_wearer.ALIGNMENT_TOLERANCE_DEG:
                        break
                    action,plan = face_wearer.candidate(GEOMETRY,current,tracking,2,2.86)
                    self.assertEqual(np.argwhere(action).tolist(),[[1,2]])
                    self.assertEqual(plan['yaw_sign'],sign)
                    yaw += plan['nominal_yaw_deg']
                    settled = dict(current,base_pose_world=obs(x=1.2,y=-.8,yaw=yaw)['base_pose_world'])
                    motion = face_wearer.measure(GEOMETRY,current,settled,settled,plan,tracking)
                    self.assertTrue(motion['verified_direction'])
                    self.assertGreater(motion['aim_progress_deg'],0.)
                    current = settled
                self.assertLessEqual(abs(tracking['aim_error_deg']),face_wearer.ALIGNMENT_TOLERANCE_DEG)
                self.assertEqual(tracking['peak_center_slip_mm'],0.)
                with self.assertRaisesRegex(ValueError,'already within'):
                    face_wearer.candidate(GEOMETRY,current,tracking,2,2.86)

    def test_face_wearer_rejects_grasp_retargeting_and_cumulative_base_drift(self):
        initial = dict(obs(x=1.2,y=-.8,yaw=129.),gripper_close_command=[True,True],
                       controller_target=np.zeros(18))
        tracking = face_wearer.start(GEOMETRY,initial)
        retargeted = dict(initial,controller_target=np.r_[.001,np.zeros(17)])
        with self.assertRaisesRegex(ValueError,'arm targets held'):
            face_wearer.candidate(GEOMETRY,retargeted,tracking,2,2.86)
        before = dict(initial,base_pose_world=obs(x=1.205,y=-.8,yaw=129.)['base_pose_world'])
        _,plan = face_wearer.candidate(GEOMETRY,before,tracking,2,2.86)
        after = dict(initial,base_pose_world=obs(x=1.206,y=-.8,yaw=129.4)['base_pose_world'])
        measured = face_wearer.measure(GEOMETRY,before,after,after,plan,tracking)
        self.assertFalse(measured['verified_direction'])
        self.assertAlmostEqual(measured['peak_center_slip_mm'],6.)

    def test_face_wearer_continuation_checks_each_clockwise_pulse(self):
        initial = dict(obs(x=1.2,y=-.8,yaw=146.),gripper_close_command=[True,True],
                       controller_target=np.zeros(18))
        tracking = face_wearer.start(GEOMETRY,initial,continue_clockwise=True)
        before = dict(initial,base_pose_world=obs(x=1.205,y=-.8,yaw=146.)['base_pose_world'])
        _,plan = face_wearer.candidate(GEOMETRY,before,tracking,2,2.86)
        self.assertEqual(plan['yaw_sign'],-1)
        after = dict(initial,base_pose_world=obs(x=1.206,y=-.8,yaw=145.6)['base_pose_world'])
        measured = face_wearer.measure(GEOMETRY,before,after,after,plan,tracking)
        self.assertTrue(measured['verified_direction'])
        self.assertAlmostEqual(measured['peak_center_slip_mm'],6.)
        slipped = dict(after,base_pose_world=obs(x=1.209,y=-.8,yaw=145.6)['base_pose_world'])
        self.assertFalse(face_wearer.measure(GEOMETRY,before,slipped,slipped,plan,tracking)['verified_direction'])

    def test_blue_tip_positioning_never_moves_r0_or_orders_a_grasp(self):
        current = obs()
        scales = dict(BASE_LINEAR_RATE=.616,BASE_ANGULAR_RATE=2.86,LIFT_RATE=1.54,ARM_RATE=1.21,WRIST_RATE=5.5)
        proof = directive(view.TRANSLATE,purpose='shift',target=view.BLUE_TIP,
                          head_target=dict(kind=view.BLUE_TIP,u=85,v=90,usable=True),
                          wrist_target=dict(u=80,v=75,visible=True),later_grasp_feasible=True,
                          arm_axis='lift',sign=1)
        for purpose,channels in (('shift',{0,1}),('yaw',{2}),('arm',{3})):
            with self.subTest(purpose=purpose):
                action,plan = view.blue_tip_action(GEOMETRY,current,dict(proof,purpose=purpose),scales,2)
                self.assertFalse(np.any(action[0]))
                self.assertTrue(set(np.flatnonzero(action[1])) <= channels)
                self.assertTrue(np.any(action[1]))
                self.assertEqual(plan['expected_grips'],[True,False])
        with self.assertRaises(ValueError):
            view.blue_tip_action(GEOMETRY,current,dict(proof,purpose='close'),scales,2)
        self.assertTrue(view.blue_tip_ready(dict(proof,purpose='ready'),current))
        self.assertFalse(view.blue_tip_ready(dict(proof,purpose='ready',later_grasp_feasible=False),current))
        self.assertFalse(view.blue_tip_ready(dict(proof,purpose='ready',target='unconfirmed'),current))

    def test_sleeve_side_view_requests_chassis_motion_before_arm_alignment(self):
        actor = Mock()
        actor.invoke.return_value = dict(decision=directive(view.TRANSLATE,purpose='shift'))
        cameras = [Path(f'{name}.png') for name in sorted(view.REQUIRED_VIEWS)]
        with (TemporaryDirectory() as tmp,
              patch.object(view.gates,'prepare_observation',return_value=({},cameras))):
            view.observe_blue_tip(Path(tmp),actor,obs(),sleeve_side_view=True,side_view_pending=True)
            prompt,_,schema = actor.invoke.call_args.args
            self.assertIn("upper OUTER corner of the actual anatomical left sleeve",prompt)
            self.assertEqual(schema['properties']['purpose']['enum'],['shift','yaw','hold'])
            view.observe_blue_tip(Path(tmp),actor,obs())
            prompt,_,schema = actor.invoke.call_args.args
            self.assertNotIn('First obtain an oblique side view',prompt)
            self.assertIn('arm',schema['properties']['purpose']['enum'])
            self.assertIn('ready',schema['properties']['purpose']['enum'])

    def test_outward_view_uses_only_the_r1_translation_away_from_wearer_and_anchor(self):
        current = obs()
        proof = directive(view.TRANSLATE,purpose='shift')
        scales = dict(BASE_LINEAR_RATE=.616,BASE_ANGULAR_RATE=2.86)
        action,plan = view.blue_tip_action(GEOMETRY,current,proof,scales,2,outward_view_only=True)
        self.assertFalse(np.any(action[0]))
        self.assertFalse(np.any(action[1,2:]))
        self.assertAlmostEqual(np.linalg.norm(action[1,:2]),.11)
        world = np.array(plan['motion_world_xy'])
        pad = view._world_pad(current,1)[:2]
        self.assertGreater(float(world@(pad-GEOMETRY['center_world_xy'])),0.)
        self.assertGreater(float(world@(pad-view._world_pad(current,0)[:2])),0.)
        for purpose in ('yaw','arm','close'):
            with self.subTest(purpose=purpose),self.assertRaisesRegex(ValueError,'chassis translation only'):
                view.blue_tip_action(GEOMETRY,current,dict(proof,purpose=purpose),scales,2,
                                     outward_view_only=True)
        overlap = dict(proof,route='unclear',outward_image_overlap_only=True)
        resumed, _ = view.blue_tip_action(GEOMETRY,current,overlap,scales,2,outward_view_only=True,
                                          outward_until_feedback=True)
        np.testing.assert_array_equal(resumed,action)
        for rejected, continuous in ((overlap,False),(dict(overlap,route='blocked'),True),
                                     (dict(overlap,outward_image_overlap_only=False),True)):
            with self.assertRaisesRegex(ValueError,'clear open-gripper path'):
                view.blue_tip_action(GEOMETRY,current,rejected,scales,2,outward_view_only=True,
                                     outward_until_feedback=continuous)

    def test_r1_forward_line_corrects_measured_cross_drift_and_preserves_arm(self):
        current = obs(x=.68,y=-.7)
        proof = directive(view.TRANSLATE,purpose='shift')
        scales = dict(BASE_LINEAR_RATE=.616,BASE_ANGULAR_RATE=2.86)
        track = view.forward_line_start(GEOMETRY,current)
        np.testing.assert_allclose(track['axis_world_xy'],[0.,-1.])
        opt = dict(outward_view_only=True,outward_until_feedback=True,forward_line=track)
        angle = .026
        drift = np.array([[np.cos(angle),-np.sin(angle)],[np.sin(angle),np.cos(angle)]])
        for pulse in range(10):
            action,plan = view.blue_tip_action(GEOMETRY,current,proof,scales,2,**opt)
            self.assertFalse(np.any(action[0]))
            self.assertFalse(np.any(action[1,2:]))
            self.assertAlmostEqual(np.linalg.norm(action[1,:2]),.12)
            bases = current['base_pose_world'].copy()
            world = np.asarray(plan['motion_world_xy'])
            bases[1,:2] += .616*.1*(drift@world)
            if pulse==1:
                bases[1,0] += .0004
            after = dict(current,base_pose_world=bases)
            measured = view.measure_forward_line(GEOMETRY,current,after,after,plan,track)
            self.assertTrue(measured['verified_direction'])
            self.assertGreater(measured['pad_forward_mm'],0.)
            current = after
        self.assertGreater(track['forward_mm'],70.)
        self.assertLess(abs(track['cross_mm']),.15)
        self.assertTrue(track['within_line'])
        current['base_pose_world'][1,0] += .003
        with self.assertRaisesRegex(ValueError,'no longer follows'):
            view.blue_tip_action(GEOMETRY,current,proof,scales,2,**opt)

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

    def test_gripper_forward_uses_world_grasp_rotation_and_keeps_planar_action(self):
        current = obs(x=.80,y=-.70)
        half = np.deg2rad(4.)
        current['grasp_pose_base'][1,3:] = [np.cos(half),0.,0.,np.sin(half)]
        track = view.gripper_forward_start(current)
        axis = np.array([-np.cos(2*half),-np.sin(2*half)])
        np.testing.assert_allclose(track['axis_world_xy'],axis,atol=1e-10)
        profile = dict(outward_view_only=True,outward_until_feedback=True,forward_line=track,gripper_forward=True)
        proof = directive(view.TRANSLATE,purpose='shift')
        scales = dict(BASE_LINEAR_RATE=.616)
        for _ in range(5):
            action,plan = view.blue_tip_action(GEOMETRY,current,proof,scales,2,**profile)
            self.assertFalse(np.any(action[0]))
            self.assertFalse(np.any(action[1,2:]))
            self.assertEqual(plan['motion_phase'],view.GRIPPER_FORWARD)
            self.assertLess(plan['radial_projection'],0.)
            self.assertAlmostEqual(np.linalg.norm(action[1,:2]),.12)
            bases = current['base_pose_world'].copy()
            bases[1,:2] += .616*.1*np.array(plan['motion_world_xy'])
            after = dict(current,base_pose_world=bases)
            measured = view.measure_forward_line(GEOMETRY,current,after,after,plan,track,gripper_forward=True)
            self.assertTrue(measured['verified_direction'])
            self.assertGreater(measured['pad_forward_mm'],7.)
            current = after
        self.assertGreater(track['forward_mm'],36.)
        self.assertLess(abs(track['cross_mm']),1.)

    def test_r1_clockwise_yaw_needs_no_image_target_and_tracks_fixed_center(self):
        current = obs(x=.68,y=-.7)
        proof = directive(view.YAW,purpose='yaw',target='unconfirmed')
        scales = dict(BASE_ANGULAR_RATE=2.86)
        profile = dict(outward_view_only=True,outward_until_feedback=True,clockwise_yaw=True)
        action,plan = view.blue_tip_action(GEOMETRY,current,proof,scales,2,**profile)
        self.assertEqual(np.count_nonzero(action),1)
        self.assertAlmostEqual(float(action[1,2]),-.045)
        self.assertEqual(plan['motion_phase'],view.CLOCKWISE_YAW)
        self.assertEqual(plan['expected_grips'],[True,False])
        self.assertAlmostEqual(plan['nominal_yaw_deg'],-.7374,places=4)
        track = view.clockwise_yaw_start(current)
        for pulse in range(2):
            after = obs(x=.6802,y=-.7,yaw=179.-pulse)
            measured = view.measure_clockwise_yaw(GEOMETRY,current,after,after,plan,track)
            self.assertTrue(measured['verified_direction'])
            current = after
        self.assertAlmostEqual(track['clockwise_deg'],2.)
        self.assertAlmostEqual(track['center_slip_mm'],.2)
        active = obs(x=.6851,y=-.7,yaw=177.25)
        settled = obs(x=.6803,y=-.7,yaw=177.)
        measured = view.measure_clockwise_yaw(GEOMETRY,current,active,settled,plan,track)
        self.assertFalse(measured['verified_direction'])
        self.assertAlmostEqual(track['peak_center_slip_mm'],5.1)
        with self.assertRaisesRegex(ValueError,'yaw-only'):
            view.blue_tip_action(GEOMETRY,current,dict(proof,purpose='shift'),scales,2,**profile)

    def test_continuous_clockwise_yaw_reports_cumulative_drift_and_checks_single_pulse(self):
        track = view.clockwise_yaw_start(obs(x=.68,y=-.7))
        before = obs(x=.686,y=-.7)
        settled = obs(x=.6863,y=-.7,yaw=179.)
        measured = view.measure_clockwise_yaw(GEOMETRY,before,settled,settled,{'yaw_sign':-1},track,continuous=True)
        self.assertTrue(measured['verified_direction'])
        self.assertAlmostEqual(measured['peak_center_slip_mm'],6.3)
        self.assertAlmostEqual(measured['r1_pulse_peak_center_slip_mm'],.3)
        active = obs(x=.6895,y=-.7,yaw=179.5)
        measured = view.measure_clockwise_yaw(GEOMETRY,before,active,settled,{'yaw_sign':-1},track,continuous=True)
        self.assertFalse(measured['verified_direction'])

    def test_slow_clockwise_yaw_keeps_extended_arm_and_checks_active_pose(self):
        current = obs(x=.68,y=-.7)
        current['joint_position'][1,4:8] = .0608/4
        proof = directive(view.YAW,purpose='yaw')
        scales = dict(BASE_ANGULAR_RATE=2.86)
        profile = dict(outward_view_only=True,outward_until_feedback=True,clockwise_yaw=True)
        with self.assertRaisesRegex(ValueError,'retracted arm'):
            view.blue_tip_action(GEOMETRY,current,proof,scales,2,**profile)
        tracking = view.clockwise_yaw_start(current,hold_current_arm=True)
        self.assertAlmostEqual(tracking['held_arm_extension_m'],.0608)
        profile['clockwise_held_arm'] = tracking['held_r1_joints']
        action,plan = view.blue_tip_action(GEOMETRY,current,proof,scales,2,**profile)
        self.assertEqual(np.argwhere(action).tolist(),[[1,2]])
        self.assertAlmostEqual(float(action[1,2]),-.025)
        self.assertAlmostEqual(plan['nominal_yaw_deg'],-.4097)
        moved = dict(obs(x=.6802,y=-.7,yaw=179.6),joint_position=current['joint_position'].copy())
        settled = dict(obs(x=.6803,y=-.7,yaw=179.59),joint_position=current['joint_position'].copy())
        motion = view.measure_clockwise_yaw(GEOMETRY,current,moved,settled,plan,tracking,continuous=True)
        self.assertTrue(motion['verified_direction'])
        moved['joint_position'][1,4] += .005
        motion = view.measure_clockwise_yaw(GEOMETRY,current,moved,settled,plan,tracking,continuous=True)
        self.assertFalse(motion['verified_direction'])
        with self.assertRaisesRegex(ValueError,'restored lift, arm length and wrist joints'):
            view.blue_tip_action(GEOMETRY,moved,proof,scales,2,**profile)

    def test_slow_clockwise_yaw_keeps_both_closed_only_in_holding_scope(self):
        current = obs(x=.68,y=-.7)
        current['joint_position'][1,4:8] = .13/4
        current['gripper_close_command'] = [True,True]
        tracking = view.clockwise_yaw_start(current,hold_current_arm=True)
        held = tracking['held_r1_joints']
        with self.assertRaisesRegex(ValueError,'clear open-gripper path'):
            view.blue_tip_action(GEOMETRY,current,directive(view.YAW,purpose='yaw'),{'BASE_ANGULAR_RATE':2.86},2,
                                 outward_view_only=True,outward_until_feedback=True,clockwise_yaw=True,
                                 clockwise_held_arm=held)
        action,plan = view._clockwise_yaw_candidate(GEOMETRY,current,2,2.86,held_arm=held,holding_both=True)
        self.assertEqual(np.argwhere(action).tolist(),[[1,2]])
        self.assertAlmostEqual(float(action[1,2]),-.025)
        self.assertEqual(plan['expected_grips'],[True,True])
        settled = obs(x=.6802,y=-.7,yaw=179.59)
        settled.update(joint_position=current['joint_position'].copy(),gripper_close_command=[True,True])
        measured = view.measure_clockwise_yaw(GEOMETRY,current,settled,settled,plan,tracking,continuous=True)
        self.assertTrue(measured['verified_direction'])
        moved = dict(settled,gripper_close_command=[True,False])
        measured = view.measure_clockwise_yaw(GEOMETRY,current,moved,settled,plan,tracking,continuous=True)
        self.assertFalse(measured['verified_direction'])

    def test_supported_front_orbit_tracks_a_short_clockwise_circle_with_xy_only(self):
        current = obs(x=.42,y=-.82,yaw=126.)
        current.update(gripper_close_command=[True,True],controller_target=np.zeros(18))
        tracking = orbit.start(GEOMETRY,current)
        initial_angle = tracking['remaining_deg']
        self.assertGreater(initial_angle,25.)
        for pulse in range(90):
            if abs(tracking['remaining_deg'])<=orbit.FRONT_TOLERANCE_DEG:
                break
            action,plan = orbit.candidate(GEOMETRY,current,tracking,2,.616)
            self.assertEqual(np.argwhere(action).tolist(),[[1,0],[1,1]])
            self.assertAlmostEqual(float(np.linalg.norm(action[1,:2])),.10)
            bases = current['base_pose_world'].copy()
            bases[1,:2] += .0616*np.asarray(plan['motion_world_xy'])
            joints = current['joint_position'].copy()
            joints[1,4:8] = min(pulse*.0005,.005)/4
            settled = dict(current,base_pose_world=bases,joint_position=joints)
            motion = orbit.measure(GEOMETRY,current,settled,settled,plan,tracking)
            self.assertTrue(motion['verified_direction'])
            current = settled
        self.assertLessEqual(abs(tracking['remaining_deg']),orbit.FRONT_TOLERANCE_DEG)
        self.assertGreater(tracking['clockwise_deg'],initial_angle-orbit.FRONT_TOLERANCE_DEG)
        self.assertLess(abs(tracking['radius_error_mm']),.2)
        targets = current['controller_target'].copy()
        targets[10] += .01
        with self.assertRaisesRegex(ValueError,'original closed-gripper targets'):
            orbit.candidate(GEOMETRY,dict(current,controller_target=targets),tracking,2,.616)

    def test_r1_holding_backaway_corrects_cross_drift_along_reversed_world_gripper_axis(self):
        current = obs(x=.68,y=-.70,yaw=157.)
        current.update(gripper_close_command=[True,True],controller_target=np.zeros(18))
        current['joint_position'][1,4:8] = .135/4
        tracking = backaway.start(GEOMETRY,current)
        np.testing.assert_allclose(tracking['axis_world_xy'],-np.asarray(view.gripper_forward_start(current)['axis_world_xy']))
        bias = .027
        drift = np.array([[np.cos(bias),-np.sin(bias)],[np.sin(bias),np.cos(bias)]])
        for _ in range(10):
            action,plan = backaway.candidate(GEOMETRY,current,tracking,2,.616)
            self.assertFalse(np.any(action[0]))
            self.assertFalse(np.any(action[1,2:]))
            bases = current['base_pose_world'].copy()
            bases[1,:2] += .0616*(drift@plan['motion_world_xy'])
            settled = dict(current,base_pose_world=bases)
            measurement = backaway.measure(GEOMETRY,current,settled,settled,plan,tracking)
            self.assertTrue(measurement['verified_direction'])
            current = settled
        self.assertGreater(tracking['holding_reverse_mm'],60.)
        self.assertLess(abs(tracking['cross_mm']),.2)
        opened = dict(settled,gripper_close_command=[True,False])
        self.assertFalse(backaway.measure(GEOMETRY,current,opened,opened,plan,tracking)['verified_direction'])

    def test_r1_held_forward_uses_public_gripper_axis_and_preserves_fixed_targets(self):
        current = obs(x=1.2,y=-.8,yaw=146.)
        current.update(gripper_close_command=[True,True],controller_target=np.zeros((2,9)))
        current['grasp_pose_base'][1,3:] = [np.cos(.3),0.,0.,np.sin(.3)]
        tracking = backaway.start(GEOMETRY,current,gripper_axis_forward=True)
        axis = np.array([np.cos(np.deg2rad(146.)+.6),np.sin(np.deg2rad(146.)+.6)])
        np.testing.assert_allclose(tracking['axis_world_xy'],axis)

        def margins(geometry, obs, movement_xy=(0.,0.)):
            return dict(start_margins,fingertip_r0_m=.256-np.linalg.norm(movement_xy))

        start_margins = view._clearance(GEOMETRY,current)
        with patch.object(view,'_clearance',side_effect=margins):
            action,plan = backaway.candidate(GEOMETRY,current,tracking,2,.616)
        self.assertEqual(plan['purpose'],backaway.GRIPPER_AXIS_FORWARD_PHASE)
        self.assertFalse(np.any(action[0]))
        self.assertFalse(np.any(action[1,2:]))
        self.assertAlmostEqual(np.linalg.norm(action[1,:2]),.05)
        self.assertGreater(np.dot(plan['motion_world_xy'],axis),.049)
        self.assertGreaterEqual(plan['predicted_clearance']['fingertip_r0_m'],.25)

        bases = current['base_pose_world'].copy()
        bases[1,:2] += .003*axis
        settled = dict(current,base_pose_world=bases)
        measurement = backaway.measure(GEOMETRY,current,settled,settled,plan,tracking)
        self.assertTrue(measurement['verified_direction'])
        self.assertAlmostEqual(measurement['total_forward_mm'],3.)
        self.assertAlmostEqual(measurement['r1_pad_forward_mm'],3.)
        changed_targets = settled['controller_target'].copy()
        changed_targets[1,2] += .01
        changed = dict(settled,controller_target=changed_targets)
        with self.assertRaisesRegex(ValueError,'original closed-gripper targets'):
            backaway.candidate(GEOMETRY,changed,tracking,2,.616)
        self.assertFalse(backaway.measure(GEOMETRY,current,settled,changed,plan,tracking)['verified_direction'])

    def test_r1_viewer_left_only_continues_after_two_pulses_at_fixed_heading(self):
        current = obs(x=.68,y=-.70,yaw=157.)
        current.update(gripper_close_command=[True,True],controller_target=np.zeros(18))
        current['joint_position'][1,4:8] = .135/4
        forward = view.gripper_forward_start(current)['axis_world_xy']
        axis = np.array([forward[1],-forward[0]])
        tracking = backaway.start(GEOMETRY,current,gripper_view_left=True,viewer_left_bias=.081)
        np.testing.assert_allclose(tracking['axis_world_xy'],axis)
        angle = .082
        drift = np.array([[np.cos(angle),-np.sin(angle)],[np.sin(angle),np.cos(angle)]])
        for _ in range(10):
            action,plan = backaway.candidate(GEOMETRY,current,tracking,2,.616)
            self.assertEqual(plan['purpose'],backaway.GRIPPER_VIEW_LEFT_PHASE)
            self.assertFalse(np.any(action[0]))
            self.assertFalse(np.any(action[1,2:]))
            bases = current['base_pose_world'].copy()
            bases[1,:2] += .0616*(drift@plan['motion_world_xy'])
            settled = dict(current,base_pose_world=bases)
            measurement = backaway.measure(GEOMETRY,current,settled,settled,plan,tracking)
            self.assertTrue(measurement['verified_direction'])
            self.assertEqual(measurement['r1_heading_drift_deg'],0.)
            current = settled
        self.assertGreater(measurement['total_sideways_left_mm'],60.)
        self.assertLess(abs(measurement['line_cross_mm']),.2)

    def test_r1_viewer_right_progress_is_the_chassis_motion_with_pad_telemetry(self):
        current = obs(x=.68,y=-.70,yaw=157.)
        current.update(gripper_close_command=[True,True],controller_target=np.zeros(18))
        current['joint_position'][1,4:8] = .135/4
        tracking = backaway.start(GEOMETRY,current,gripper_view_right=True)
        fwd = view.gripper_forward_start(current)['axis_world_xy']
        right = np.array([-fwd[1],fwd[0]])
        np.testing.assert_allclose(tracking['axis_world_xy'],right)
        action,plan = backaway.candidate(GEOMETRY,current,tracking,2,.616)
        self.assertEqual(plan['purpose'],backaway.GRIPPER_VIEW_RIGHT_PHASE)
        self.assertFalse(np.any(action[0]))
        self.assertFalse(np.any(action[1,2:]))

        bases = current['base_pose_world'].copy()
        bases[1,:2] += .003*right
        grasp = current['grasp_pose_base'].copy()
        grasp[1,1] -= .006
        settled = dict(current,base_pose_world=bases,grasp_pose_base=grasp)
        motion = backaway.measure(GEOMETRY,current,settled,settled,plan,tracking)
        self.assertTrue(motion['verified_direction'])
        self.assertAlmostEqual(motion['r1_sideways_right_mm'],3.)
        self.assertAlmostEqual(motion['r1_pad_sideways_right_mm'],-3.)

        stalled = dict(current,grasp_pose_base=grasp)
        self.assertFalse(backaway.measure(GEOMETRY,current,stalled,stalled,plan,tracking)['verified_direction'])
        opened = dict(settled,gripper_close_command=[True,False])
        self.assertFalse(backaway.measure(GEOMETRY,current,opened,opened,plan,tracking)['verified_direction'])

    def test_r1_wearer_right_tracks_the_anatomical_axis_at_fixed_heading(self):
        current = obs(x=.68,y=-.70,yaw=157.)
        current.update(gripper_close_command=[True,True],controller_target=np.zeros(18))
        current['joint_position'][1,4:8] = .135/4
        tracking = backaway.start(GEOMETRY,current,wearer_right=True)
        axis = np.asarray(tracking['axis_world_xy'])
        wearer_rear = np.subtract(GEOMETRY['rear_world_xy'],GEOMETRY['center_world_xy'])
        self.assertAlmostEqual(float(axis@wearer_rear),0.)
        self.assertGreater(float(axis@np.array([-wearer_rear[1],wearer_rear[0]])),0.)
        action,plan = backaway.candidate(GEOMETRY,current,tracking,2,.616)
        self.assertEqual(plan['purpose'],backaway.WEARER_RIGHT_PHASE)
        self.assertFalse(np.any(action[0]))
        self.assertFalse(np.any(action[1,2:]))

        bases = current['base_pose_world'].copy()
        bases[1,:2] += .003*axis
        settled = dict(current,base_pose_world=bases)
        motion = backaway.measure(GEOMETRY,current,settled,settled,plan,tracking)
        self.assertTrue(motion['verified_direction'])
        self.assertAlmostEqual(motion['r1_wearer_right_mm'],3.)

    def test_r1_advances_twice_then_uses_only_clockwise_yaw_with_both_grasps(self):
        current = obs(x=.68,y=-.70,yaw=180.)
        current.update(gripper_close_command=[True,True],controller_target=np.zeros(18))
        current['joint_position'][1,4:8] = .135/4
        tracking = advance.start(GEOMETRY,current)
        scales = dict(BASE_LINEAR_RATE=.616,BASE_ANGULAR_RATE=2.86)
        axis = np.asarray(tracking['forward_world_xy'])
        for pulse in range(2):
            action,plan = advance.candidate(GEOMETRY,current,tracking,2,scales)
            self.assertEqual(plan['stage'],'forward')
            self.assertEqual(np.argwhere(action).tolist(),[[1,0]])
            self.assertAlmostEqual(float(action[1,0]),.1)
            bases = current['base_pose_world'].copy()
            bases[1,:2] += .00616*axis
            settled = dict(current,base_pose_world=bases)
            self.assertTrue(advance.measure(GEOMETRY,current,settled,settled,plan,tracking)['verified_direction'])
            current = settled
        self.assertEqual(tracking['forward_mm'],12.32)
        for pulse in range(4):
            action,plan = advance.candidate(GEOMETRY,current,tracking,2,scales)
            self.assertEqual(plan['stage'],'yaw')
            self.assertEqual(np.argwhere(action).tolist(),[[1,2]])
            self.assertAlmostEqual(float(action[1,2]),-.025)
            turn = np.deg2rad((180.-.41*(pulse+1))/2)
            bases = current['base_pose_world'].copy()
            bases[1,3:] = [np.cos(turn),0.,0.,np.sin(turn)]
            joints = current['joint_position'].copy()
            joints[1,4:8] -= .00325/4
            settled = dict(current,base_pose_world=bases,joint_position=joints)
            measured = advance.measure(GEOMETRY,current,settled,settled,plan,tracking)
            self.assertTrue(measured['verified_direction'])
            current = settled
        self.assertAlmostEqual(measured['r1_held_joint_drift'][1],.013)
        self.assertAlmostEqual(tracking['yaw']['clockwise_deg'],1.64)

    def test_r1_viewer_left_uses_the_fixed_gripper_heading_before_clockwise_yaw(self):
        current = obs(x=.68,y=-.70,yaw=145.)
        current.update(gripper_close_command=[True,True],controller_target=np.zeros(18))
        grasp_yaw = np.deg2rad(17./2)
        current['grasp_pose_base'][1,3:] = [np.cos(grasp_yaw),0.,0.,np.sin(grasp_yaw)]
        tracking = advance.start(GEOMETRY,current,gripper_view_left=True)
        forward = np.asarray(view.gripper_forward_start(current)['axis_world_xy'])
        axis = np.array([forward[1],-forward[0]])
        np.testing.assert_allclose(tracking['forward_world_xy'],axis)
        scales = dict(BASE_LINEAR_RATE=.616,BASE_ANGULAR_RATE=2.86)
        for _ in range(2):
            action,plan = advance.candidate(GEOMETRY,current,tracking,2,scales)
            self.assertEqual(plan['stage'],'sideways_left')
            self.assertEqual(plan['purpose'],advance.GRIPPER_VIEW_LEFT_PHASE)
            world = np.asarray(view.project_base_motion(GEOMETRY,current,1,action[1,:2])['motion_world_xy'])
            np.testing.assert_allclose(world,.10*axis,atol=1.e-7)
            self.assertFalse(np.any(action[0]))
            self.assertFalse(np.any(action[1,2:]))
            bases = current['base_pose_world'].copy()
            bases[1,:2] += .0616*world
            settled = dict(current,base_pose_world=bases)
            self.assertTrue(advance.measure(GEOMETRY,current,settled,settled,plan,tracking)['verified_direction'])
            current = settled
        action,plan = advance.candidate(GEOMETRY,current,tracking,2,scales)
        self.assertEqual(plan['stage'],'yaw')
        self.assertEqual(np.argwhere(action).tolist(),[[1,2]])
        self.assertLess(float(action[1,2]),0.)

    def test_clockwise_reassessment_gets_only_current_r1_depth_and_public_rgb(self):
        current = obs()
        current.update(depth=np.zeros((5,256,256,1),dtype=np.float32).tolist(),
                       depth_valid=np.zeros((5,256,256,1),dtype=bool).tolist())
        actor = Mock()
        actor.invoke.return_value = dict(decision=directive(view.YAW,purpose='yaw'))

        def prepare(_obs,folder):
            folder.mkdir()
            return {},[folder/f'{name}.png' for name in sorted(view.REQUIRED_VIEWS)]

        with (TemporaryDirectory() as tmp,patch.object(view.gates,'prepare_observation',side_effect=prepare)):
            proof = view.observe_blue_tip(Path(tmp),actor,current,previous_panel=Path('previous.jpg'),
                                          outward_view_only=True,outward_until_feedback=True,
                                          clockwise_yaw=True,yaw_depth=True,reassess='box depth unclear',slow_clockwise_yaw=True)
        prompt,images,_schema = actor.invoke.call_args.args
        self.assertEqual([image.stem for image in images[-3:]],['previous','robot_1_wrist_depth','robot_1_head_depth'])
        self.assertIn('Attachment 5 is the previous settled reference.',prompt)
        self.assertIn('box depth unclear',prompt)
        self.assertIn('4.1 degrees',prompt)
        self.assertIn('current extended length',prompt)
        self.assertTrue(view.continuous_motion_approved(proof,'yaw'))
        self.assertFalse(view.continuous_motion_approved(dict(proof,route='unsafe',outward_image_overlap_only=True),'yaw'))

    def test_slow_yaw_one_pulse_reassessment_requires_explicit_clear(self):
        current = obs()
        current.update(depth=np.zeros((5,256,256,1),dtype=np.float32),
                       depth_valid=np.zeros((5,256,256,1),dtype=bool))
        actor = Mock()
        actor.invoke.return_value = dict(decision=directive(view.YAW,purpose='yaw',route='unclear',outward_image_overlap_only=True))

        def prepare(_obs,folder):
            folder.mkdir()
            return {},[folder/f'{name}.png' for name in sorted(view.REQUIRED_VIEWS)]

        with (TemporaryDirectory() as tmp,patch.object(view.gates,'prepare_observation',side_effect=prepare)):
            proof = view.observe_blue_tip(Path(tmp),actor,current,outward_view_only=True,outward_until_feedback=True,
                                          clockwise_yaw=True,yaw_depth=True,slow_clockwise_yaw=True,single_yaw_pulse=True)
        self.assertTrue(proof['single_yaw_pulse'])
        self.assertIn('0.41 degrees',actor.invoke.call_args.args[0])
        self.assertFalse(view.continuous_motion_approved(proof,'yaw'))
        self.assertTrue(view.continuous_motion_approved(dict(proof,route='clear'),'yaw'))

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
