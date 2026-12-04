import json
import math
from concurrent.futures import Future
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

import numpy as np

from participant.collection import named_actions
from participant.ops import atlas_branch, atlas_neck_dressing as neck, atlas_overview_orbit, atlas_plan_hold
from participant.ops import atlas_r1_front_grasp_ccw as front_grasp
from participant.ops import atlas_r1_hem_regrasp as hem
from participant.ops import atlas_r1_vertical_yellow as yellow


VIEWS = ['overview', 'robot_1_head', 'robot_0_wrist', 'robot_1_wrist']


def plan(channel, amount, *, support='both', views=VIEWS):
    commands = {robot: dict.fromkeys(named_actions.CHANNELS, 0.) for robot in named_actions.ROBOTS}
    commands['robot_1'][channel] = amount
    return dict(worker=1, purpose='move', steps=1, action=commands, views=views, support=support,
                route='clear', landmark=True, evidence='The exposed side has space and the anchor holds.')


def crown_plan(purpose, steps=2):
    decision = dict(plan('base_left', 0., support='anchor_only'), worker=0, purpose=purpose, steps=steps,
                    collar_followed=True, prediction='The actual collar follows the supported fold.')
    if purpose in ('handoff', 'move'):
        decision['action']['robot_0']['lift'] = .06
    if purpose == 'handoff':
        decision['support'] = 'both'
        decision['collar_followed'] = False
        decision['action']['robot_1'].update(gripper=-1., base_forward=.06)
    return decision


class FrontGraspEntryTests(unittest.TestCase):
    def test_base_entry_profile_begins_with_clockwise_alignment(self):
        source = dict(source_r1_front_grasp_color='blue',source_r1_front_grasp_base_entry=True,
                      slot_path='/output/test.npz',source_r0_rear_geometry={})
        obs = dict(base_pose_world=[[-1,0,0,1,0,0,0],[1,0,0,1,0,0,0]],
                   controller_target=np.zeros((2,9)),gripper_close_command=[True,False])
        report = {}

        with (TemporaryDirectory() as temporary,
              patch.object(front_grasp,'native_attachments',return_value=(np.arange(256),[256,0],True)),
              patch.object(front_grasp.practice,'read',return_value={'public_interface':{'action_scales':{}}}),
              patch.object(front_grasp.practice,'check_window'),
              patch.object(front_grasp.atlas_plan_hold,'live_frame_notes',return_value=[]),
              patch.object(front_grasp.gates,'write_report'),
              patch.object(front_grasp,'observe',side_effect=RuntimeError('first camera request')) as observe):
            folder = Path(temporary)
            with self.assertRaisesRegex(RuntimeError,'first camera request'):
                front_grasp.run(folder,source,Mock(),Mock(observation_step=0),obs,report,[],None,Mock())

        self.assertEqual(observe.call_args.args[4],front_grasp.ALIGN)
        self.assertEqual(report['working_phase'],front_grasp.ALIGN)


class ContinuousR1ExtensionTests(unittest.TestCase):
    def run_extension(self, mode):
        sim = Mock(observation_step=0)
        source = dict(source_r1_continuous_arm_extension=True,source_group='test')
        report,actions,slots,reviews = {},[],[],[]
        moved_past_review = Event()
        extension = .516 if mode=='limit' else 0.
        target = extension
        base_x = 1.

        def observation():
            joints = np.zeros((2,13))
            joints[1,4:8] = extension/4
            control = np.zeros((2,9))
            control[1,1] = target
            return dict(joint_position=joints,controller_target=control,gripper_close_command=[True,False],
                        base_pose_world=[[-1,0,0,1,0,0,0],[base_x,0,0,1,0,0,0]],
                        grasp_pose_base=[[.2,0,1,1,0,0,0],[.2+extension,0,1,1,0,0,0]],
                        simulation_time_s=.05*sim.observation_step)

        def dispatch(method,arguments):
            nonlocal extension,target,base_x
            self.assertEqual(method,'act')
            command = np.asarray(arguments['action'])
            if np.any(command):
                self.assertEqual(np.argwhere(command).tolist(),[[1,4]])
                self.assertGreater(command[1,4],0.)
                target = min(.52,target+.0066)
                if mode!='stall':
                    extension = target
                    base_x += .0008
            sim.observation_step += arguments['steps']
            if sim.observation_step>=44:
                moved_past_review.set()
            return dict(active=True,observation=observation())

        def review(_folder,_phase,_boundary,step,_item):
            continued = moved_past_review.wait(1.) if mode=='feedback' and step==40 else None
            reviews.append((step,continued))
            return dict(settled_step=step,source_anchor_lost=False,verified_obstruction=mode=='obstruction',
                        contact='obstruction' if mode=='obstruction' else 'unclear',evidence='grounded visual review')

        class ImmediateReview:
            def shutdown(self,*,wait,cancel_futures):
                if mode=='pending_stop':
                    self_test.assertFalse(wait)
                    self_test.assertTrue(cancel_futures)

            def submit(self,action,*args):
                future = Future()
                if mode=='pending_stop':
                    if args[3]==40:
                        future.set_running_or_notify_cancel()
                else:
                    future.set_result(action(*args))
                return future

        self_test = self
        fake_review = mode in ('obstruction','pending_stop')
        model_pool = ImmediateReview if fake_review else neck.ThreadPoolExecutor
        stop_step = {'feedback':84,'pending_stop':124}.get(mode)
        sim.dispatch.side_effect = dispatch
        with (TemporaryDirectory() as tmp,patch.object(neck.practice,'check_window'),
              patch.object(neck.practice,'wait_for_fresh'),patch.object(neck,'_review_r1_extension',side_effect=review),
              patch.object(neck,'ThreadPoolExecutor',side_effect=lambda **opts: model_pool(**({} if fake_review else opts))),
              patch.object(atlas_branch,'capture_review_slot',side_effect=lambda _,__,step,*args: slots.append(step) or {'step':step}),
              patch.object(atlas_plan_hold,'live_frame_notes',side_effect=lambda _folder,step,**k:
                           [{'observation':'stop'}] if step==stop_step else [])):
            status = neck._run_r1_continuous_arm_extension(Path(tmp),source,sim,observation(),report,actions,None)
        return status,report,actions,slots,reviews

    def test_extends_through_unclear_background_review_and_normal_base_creep_until_feedback(self):
        status,report,actions,slots,reviews = self.run_extension('feedback')
        self.assertEqual(status,'operator_feedback')
        self.assertEqual(slots,[40,80])
        self.assertIn((40,True),reviews)
        self.assertEqual(len(actions),21)
        self.assertGreater(report['last_r1_extension_motion']['r1_base_offset_mm'],10.)
        self.assertAlmostEqual(report['r1_extension_mm'],138.6)

    def test_stops_for_grounded_obstruction_not_for_an_unclear_view(self):
        status,report,actions,slots,_ = self.run_extension('obstruction')
        self.assertEqual(status,'uncertain')
        self.assertTrue(report['closure_reason'].endswith('_obstruction'))
        self.assertEqual(slots,[40])
        self.assertEqual(len(actions),10)

    def test_operator_stop_does_not_wait_for_running_or_queued_review(self):
        status,_report,actions,slots,_ = self.run_extension('pending_stop')
        self.assertEqual(status,'operator_feedback')
        self.assertEqual(slots,[40,80,120])
        self.assertEqual([item['review_status'] for item in actions if 'review_slot' in item],
                         ['in_progress_at_stop','cancelled_after_stop','cancelled_after_stop'])

    def test_rotates_no_joints_and_distinguishes_native_stop_from_stall(self):
        for case,status,cause in (('limit','completed','physical_limit'),('stall','uncertain','motion_unverified')):
            with self.subTest(case=case):
                actual,report,actions,_,_ = self.run_extension(case)
                self.assertEqual(actual,status)
                self.assertTrue(report['closure_reason'].endswith(cause))
                self.assertEqual(len(actions),1)


class VerticalYellowGraspTests(unittest.TestCase):
    def run_grasp(self, outcome, *, aligned=False, straight=False, at_pose=False, operator_extend=False,
                  operator_close=False, extend_before_close=False):
        sim = Mock(observation_step=0)
        report,actions,slots,reviews = {},[],[],[]
        joints = np.zeros((2,13))
        grips = [True,False]
        scales = dict(public_interface=dict(action_scales=dict(LIFT_RATE=1.54,WRIST_RATE=5.5,ARM_RATE=1.21)))
        geometry = dict(center_world_xy=[0.,0.],rear_world_xy=[0.,.5])
        source = dict(source_r1_vertical_yellow_grasp=True,source_group='test',source_r0_rear_geometry=geometry)
        if straight:
            source['source_r1_straight_cloth_grasp'] = True
        if at_pose:
            source['source_r1_grasp_at_pose'] = True
        if operator_extend:
            source['source_r1_operator_extend_and_grasp'] = True
        if operator_close:
            source['source_r1_operator_close'] = True
        if extend_before_close:
            source['source_r1_operator_extend_before_close'] = True
        close_step = 20 if extend_before_close else 0 if at_pose or operator_close else 16 if straight else 60
        capture_step = close_step+28

        def observation():
            control = np.zeros((2,9))
            control[1,1] = joints[1,4]
            return dict(joint_position=joints.copy(),gripper_close_command=grips.copy(),
                        base_pose_world=[[-1,0,0,1,0,0,0],[1,0,0,1,0,0,0]],
                        grasp_pose_base=[[0,0,1,1,0,0,0],[.4,0,1,1,0,0,0]],
                        fingertip_position_base=[[[0,0,1],[0,0,1]],[[.4,0,1.09],[.4,0,.91]]],
                        controller_target=control,
                        simulation_time_s=.05*sim.observation_step)

        def dispatch(method, arguments):
            if method=='observe':
                return observation()
            self.assertEqual(method,'act')
            command = np.asarray(arguments['action'])
            if command[1,7]:
                joints[1,10] += 1
            if command[1,4]:
                joints[1,4] += .00847 if extend_before_close else 1
            if command[1,8]:
                grips[1] = command[1,8]>0
            sim.observation_step += arguments['steps']
            return dict(active=True,observation=observation())

        def observe(_folder,_actor,_obs,*,phase,previous_panel,**options):
            self.assertEqual(options.get('straight',False),straight)
            self.assertEqual(options.get('grasp_at_pose',False),at_pose or operator_close or extend_before_close)
            reviews.append((sim.observation_step,phase))
            if phase==yellow.VERIFY:
                self.assertEqual(previous_panel.name,f'{close_step:06d}.jpg')
            blocked = outcome=='unresolved' and phase in (yellow.EXTEND,yellow.CLOSE)
            return dict(route='unclear' if blocked else 'clear',anchor_retained=True,support='anchor_only',
                        purpose='hold' if blocked else 'inspect',evidence='grounded result',
                        operator_local_step=options.get('operator_local_step',False),
                        capture_missed=outcome=='missed' and sim.observation_step==capture_step,
                        capture_verified=outcome=='success' and sim.observation_step==capture_step)

        def candidate(_geometry,_obs,phase,proof,*,steps,**options):
            self.assertFalse(operator_close or extend_before_close,'Direct closure cannot use a model-approved candidate')
            self.assertEqual(options.get('straight',False),straight)
            self.assertEqual(options.get('grasp_at_pose',False),at_pose)
            if proof['route']!='clear':
                raise ValueError('No safe target')
            action = np.zeros((2,9),dtype=np.float32)
            column = {yellow.ROLL:7,yellow.EXTEND:4,yellow.CLOSE:8}[phase]
            if outcome=='lift' and phase==yellow.EXTEND:
                column = 3
            action[1,column] = 1. if phase==yellow.CLOSE else .04
            return action,dict(expected_grips=[True,phase==yellow.CLOSE],steps=1 if phase==yellow.CLOSE else steps,
                               authorized_pulses=5 if straight else 2)

        def local_extension(_geometry,_obs,proof,*,steps,rate,speed):
            self.assertTrue(operator_extend and proof['operator_local_step'])
            action = np.zeros((2,9),dtype=np.float32)
            action[1,4] = speed
            return action,dict(expected_grips=[True,False],steps=steps,authorized_pulses=1)

        def hold(_folder,_report,_sim,_cause,_evaluate,_publish,*,operator_only):
            self.assertTrue(operator_extend and operator_only)
            self.assertEqual(sim.observation_step,4)
            self.assertEqual(len(actions),1)
            return dict(cue={'observation':'Operator chooses the next action separately'})

        sim.dispatch.side_effect = dispatch
        with (TemporaryDirectory() as tmp,patch.object(neck.practice,'read',return_value=scales),
              patch.object(neck.practice,'check_window'),patch.object(neck.practice,'wait_for_fresh'),
              patch.object(neck.practice,'make_actor',return_value=Mock()),
              patch.object(atlas_plan_hold,'live_frame_notes',return_value=[]),
              patch.object(atlas_plan_hold,'reassessment_hold',side_effect=hold),
              patch.object(atlas_branch,'capture_review_slot',side_effect=lambda _,__,step,*args: slots.append(step) or {'step':step}),
              patch.object(yellow,'vertical',side_effect=lambda obs: aligned or obs['joint_position'][1,10]>=11),
              patch.object(yellow,'observe',side_effect=observe),patch.object(yellow,'candidate',side_effect=candidate),
              patch.object(yellow,'operator_extension_candidate',side_effect=local_extension),
              patch.object(yellow,'close_ready',side_effect=lambda proof,obs,**opts: joints[1,4]>=4 and proof['route']=='clear'),
              patch.object(yellow,'grip_verified',side_effect=lambda proof,obs,**opts: proof['capture_verified']),
              patch.object(yellow,'measure',return_value={'verified_direction':True})):
            status = neck._run_r1_vertical_yellow(Path(tmp),source,Mock(),sim,observation(),report,actions,None)
        return status,report,actions,slots,reviews

    def test_roll_extend_close_and_verify_without_pulling(self):
        status,report,actions,slots,reviews = self.run_grasp('success')
        self.assertEqual(status,'goal_reached')
        self.assertEqual(slots,[40,80])
        self.assertIn((88,yellow.VERIFY),reviews)
        self.assertTrue(report['terminal_r1_gripper_closed'])
        self.assertEqual(report['r1_vertical_yellow_close_step'],60)
        commands = np.asarray([item['applied_action'] for item in actions])
        self.assertFalse(np.any(commands[:,0]))
        self.assertFalse(np.any(commands[:,1,:3]))
        self.assertEqual(np.count_nonzero(commands[:,1,8]),1)
        close = next(i for i,item in enumerate(actions) if item['phase']==yellow.CLOSE)
        self.assertFalse(np.any(commands[close+1:]))
        self.assertEqual(actions[-1]['settled_step'],88)

    def test_unclear_approach_rechecks_stationary_and_keeps_gripper_open(self):
        status,report,actions,_,reviews = self.run_grasp('unresolved',aligned=True)
        self.assertEqual(status,'uncertain')
        self.assertEqual(reviews,[(0,yellow.EXTEND),(0,yellow.EXTEND)])
        self.assertFalse(actions)
        self.assertFalse(report['terminal_r1_gripper_closed'])

    def test_visible_missed_capture_reopens_without_pulling(self):
        status,report,actions,_,_ = self.run_grasp('missed')
        self.assertEqual(status,'uncertain')
        self.assertFalse(report['terminal_r1_gripper_closed'])
        action = np.asarray(actions[-1]['applied_action'])
        self.assertEqual(np.count_nonzero(action),1)
        self.assertEqual(action[1,8],-1.)

    def test_straight_cloth_grasp_keeps_pose_and_rechecks_after_four_extensions(self):
        status,report,actions,slots,reviews = self.run_grasp('success',aligned=True,straight=True)
        self.assertEqual(status,'goal_reached')
        self.assertTrue(report['source_r1_straight_cloth_grasp'])
        self.assertEqual(slots,[40])
        self.assertEqual(reviews,[(0,yellow.EXTEND),(16,yellow.EXTEND),(40,yellow.VERIFY),(44,yellow.VERIFY)])
        motion = [np.asarray(item['applied_action']) for item in actions if np.any(item['applied_action'])]
        self.assertEqual([np.argwhere(action).tolist() for action in motion],[[[1,4]]]*4+[[[1,8]]])
        self.assertEqual(actions[-1]['settled_step'],44)

    def test_straight_cloth_grasp_refuses_unaligned_restore_and_lift_action(self):
        status,report,actions,_,reviews = self.run_grasp('success',straight=True)
        self.assertEqual(status,'uncertain')
        self.assertTrue(report['closure_reason'].endswith('source_posture_unverified'))
        self.assertEqual(actions,[])
        self.assertEqual(reviews,[])
        with self.assertRaisesRegex(RuntimeError,'outside its approved axis'):
            self.run_grasp('lift',aligned=True,straight=True)

    def test_at_pose_closes_once_only_on_current_capture_proof(self):
        status,report,actions,_,reviews = self.run_grasp('success',aligned=True,at_pose=True)
        self.assertEqual(status,'goal_reached')
        self.assertTrue(report['source_r1_grasp_at_pose'])
        self.assertEqual(reviews,[(0,yellow.CLOSE),(28,yellow.VERIFY)])
        packed = np.asarray([item['applied_action'] for item in actions])
        self.assertEqual(np.argwhere(packed).tolist(),[[0,1,8]])
        self.assertEqual(actions[-1]['settled_step'],28)
        status,report,actions,_,reviews = self.run_grasp('unresolved',aligned=True,at_pose=True)
        self.assertEqual(status,'uncertain')
        self.assertEqual(reviews,[(0,yellow.CLOSE),(0,yellow.CLOSE)])
        self.assertFalse(report['terminal_r1_gripper_closed'])
        self.assertEqual(actions,[])

    def test_operator_extension_advances_once_then_waits_for_new_command(self):
        status,report,actions,_,reviews = self.run_grasp('unresolved',aligned=True,straight=True,operator_extend=True)
        self.assertEqual(status,'operator_feedback')
        self.assertEqual(reviews,[(0,yellow.EXTEND),(0,yellow.EXTEND),(4,yellow.EXTEND),(4,yellow.EXTEND)])
        self.assertEqual(report['r1_grasp_operator_decision']['step'],4)
        self.assertFalse(report['terminal_r1_gripper_closed'])
        self.assertEqual([np.argwhere(item['applied_action']).tolist() for item in actions],[[[1,4]]])

    def test_operator_close_is_first_native_command_and_only_then_reviews_capture(self):
        for outcome,expected in (('success','goal_reached'),('missed','uncertain')):
            with self.subTest(outcome=outcome):
                status,report,actions,_,reviews = self.run_grasp(outcome,aligned=True,operator_close=True)
                self.assertEqual(status,expected)
                self.assertTrue(report['operator_close_before_review'])
                self.assertEqual(reviews,[(28,yellow.VERIFY)])
                self.assertEqual(np.argwhere([item['applied_action'] for item in actions]).tolist(),[[0,1,8]])
                self.assertTrue(actions[0]['operator_authorized'])
                self.assertIsNone(actions[0]['model'])
                self.assertEqual(actions[-1]['settled_step'],28)
                self.assertTrue(report['terminal_r1_gripper_closed'])

    def test_operator_extension_runs_exact_twenty_transitions_then_closes_before_review(self):
        status,report,actions,slots,reviews = self.run_grasp('missed',aligned=True,extend_before_close=True)
        self.assertEqual(status,'uncertain')
        self.assertEqual(slots,[40])
        self.assertEqual(reviews,[(48,yellow.VERIFY)])
        moving = [item for item in actions if np.any(item['applied_action'])]
        self.assertEqual([item['start_step'] for item in moving],[0,4,8,12,16,20])
        self.assertEqual([item['action_end_step'] for item in moving],[2,6,10,14,18,21])
        self.assertEqual([np.argwhere(item['applied_action']).tolist() for item in moving],[[[1,4]]]*5+[[[1,8]]])
        self.assertTrue(all(item['operator_authorized'] and item['model'] is None for item in moving))
        self.assertEqual(report['r1_vertical_yellow_close_step'],20)
        self.assertTrue(report['terminal_r1_gripper_closed'])


class HemProbeTests(unittest.TestCase):
    def test_forward_slackening_translates_r0_and_its_pad_until_feedback(self):
        sim = Mock(observation_step=0)
        bases = np.array([[-1.,0.,0.,1.,0.,0.,0.],[1.,0.,0.,1.,0.,0.,0.]])
        pads = np.array([[.6,0.,1.,1.,0.,0.,0.],[.5,0.,1.,1.,0.,0.,0.]])
        actions, report = [], dict(review_slots=[])

        def observe():
            return dict(base_pose_world=bases.copy(),grasp_pose_base=pads,gripper_close_command=[True,False],
                        simulation_time_s=.05*sim.observation_step)

        def dispatch(_method,args):
            action = np.asarray(args['action'])
            if np.any(action):
                self.assertEqual(np.argwhere(action!=0).tolist(),[[0,0]])
                self.assertAlmostEqual(action[0,0],.035)
            bases[0,0] += .05*args['steps']*action[0,0]
            sim.observation_step += args['steps']
            return dict(active=True,observation=observe())

        sim.dispatch.side_effect = dispatch
        source = dict(source_forward_slacken=True,source_r0_rear_geometry={'center_world_xy':[0.,0.]})
        with (TemporaryDirectory() as tmp,patch.object(neck.practice,'check_window'),
              patch.object(neck.practice,'wait_for_fresh'),
              patch.object(atlas_plan_hold,'live_frame_notes',side_effect=[[],[{'observation':'충분합니다'}]])):
            result = neck._run_repeated_r0_axis(Path(tmp),source,Mock(),sim,observe(),report,actions,None)

        self.assertEqual(result,'operator_feedback')
        self.assertEqual(sim.observation_step,4)
        self.assertAlmostEqual(report['continued_r0_forward_mm'],3.5)
        self.assertAlmostEqual(report['continued_r0_pad_forward_mm'],3.5)

    def test_retraction_moves_only_r0_telescope_and_records_its_shortening(self):
        sim = Mock(observation_step=0)
        joints = np.zeros((2,13))
        joints[0,4:8] = .05
        actions = []
        report = dict(review_slots=[])

        def observe():
            return dict(joint_position=joints.copy(),gripper_close_command=[True,False],
                        simulation_time_s=.05*sim.observation_step)

        def dispatch(_method,args):
            action = np.asarray(args['action'])
            if np.any(action):
                self.assertEqual(np.argwhere(action != 0).tolist(),[[0,4]])
                self.assertAlmostEqual(action[0,4],-.02)
            joints[0,4] += .05*args['steps']*action[0,4]
            sim.observation_step += args['steps']
            return dict(active=True,observation=observe())

        sim.dispatch.side_effect = dispatch
        with (TemporaryDirectory() as tmp,patch.object(neck.practice,'check_window'),
              patch.object(neck.practice,'wait_for_fresh'),
              patch.object(atlas_plan_hold,'live_frame_notes',side_effect=[[],[{'observation':'충분합니다'}]])):
            result = neck._run_repeated_r0_axis(Path(tmp),{'source_continuous_r0_retract':True},Mock(),sim,
                                                observe(),report,actions,None)

        self.assertEqual(result,'operator_feedback')
        self.assertEqual(sim.observation_step,4)
        self.assertEqual(report['continued_r0_retraction_mm'],2.)
        self.assertEqual(actions[0]['phase'],neck.GUIDE_RETRACT)

    def test_repeated_lower_saves_at_40_and_stops_at_operator_feedback(self):
        sim = Mock(observation_step=0)
        bases = np.array([[0.,0.,0.,1.,0.,0.,0.], [1.,0.,0.,1.,0.,0.,0.]])
        pads = np.array([[0.,0.,1.2,1.,0.,0.,0.], [0.,0.,1.,1.,0.,0.,0.]])
        actions = []
        report = dict(review_slots=[])

        def observe():
            return dict(base_pose_world=bases,grasp_pose_base=pads.copy(),gripper_close_command=[True,False],
                        simulation_time_s=.05*sim.observation_step)

        def dispatch(_method, args):
            command = np.asarray(args['action'])
            if np.any(command):
                self.assertEqual(np.argwhere(command != 0).tolist(), [[0,3]])
                self.assertAlmostEqual(command[0,3], -.02)
            pads[0,2] += .05*args['steps']*command[0,3]
            sim.observation_step += args['steps']
            return dict(active=True,observation=observe())

        def feedback(_folder, step, **_kwargs):
            return [{'observation':'충분합니다'}] if step == 40 else []

        sim.dispatch.side_effect = dispatch
        with (TemporaryDirectory() as tmp, patch.object(neck.practice,'check_window'),
              patch.object(neck.practice,'wait_for_fresh'),
              patch.object(atlas_plan_hold,'live_frame_notes',side_effect=feedback),
              patch.object(atlas_branch,'capture_review_slot',return_value={'step':40}) as checkpoint,
              patch.object(neck,'_review',return_value={'anchor_retained':True,'route':'clear'}) as review):
            result = neck._run_repeated_r0_axis(Path(tmp),{'source_group':'g'},Mock(),sim,observe(),report,actions,None)

        self.assertEqual(result,'operator_feedback')
        self.assertEqual(len(actions),10)
        self.assertEqual(sim.observation_step,40)
        self.assertEqual(report['review_slots'],[{'step':40}])
        self.assertEqual(review.call_args.args[1:3],(0,40))
        checkpoint.assert_called_once()

    def run_probe(self, guidance, proposal, *, stop_step, initial_lower=False, operator_approved=False):
        geometry = {'center_world_xy': [0., 0.], 'rear_world_xy': [0., .4]}
        source = dict(display_step_offset=0, source_group='group', source_guidance_phase=guidance,
                      source_r0_rear_geometry=geometry)
        report = dict(display_step_offset=0, review_slots=[], acknowledged_steps=0,
                      model='gpt-6.2-sol', effort='ultra')
        if initial_lower:
            source['source_initial_r0_lower'] = True
        if operator_approved:
            source['source_operator_r0_lower'] = True
        actor = Mock()
        descent = crown_plan('adjust')
        descent['action']['robot_0']['lift'] = -.04
        sim = Mock(observation_step=0)
        bases = np.array([[-1., 0., 0., 1., 0., 0., 0.], [.6, 0., 0., 1., 0., 0., 0.]])
        pads = np.array([[.7, 0., 1.25, 1., 0., 0., 0.], [.4, -.08, 1., 1., 0., 0., 0.]])
        joints = np.zeros((2, 13))
        motions = []

        def observe():
            return dict(base_pose_world=bases.copy(), grasp_pose_base=pads.copy(),
                        gripper_close_command=[True, False], joint_position=joints.copy(),
                        simulation_time_s=.05 * sim.observation_step)

        def dispatch(method, arguments):
            self.assertEqual(method, 'act')
            action = np.asarray(arguments['action'])
            steps = arguments['steps']
            if np.any(action):
                motions.append((sim.observation_step, action))
            bases[:, :2] += .05 * steps * action[:, :2]
            lift = .05 * steps * action[0, 3]
            joints[0, 3] += lift
            pads[0, 2] += lift
            arm = .05 * steps * action[1, 3:5]
            joints[1, 3:5] += arm
            pads[1, [2, 0]] += arm
            sim.observation_step += steps
            return dict(active=True, observation=observe())

        def read_target(_folder, _reviewer, obs, **_options):
            return dict(views=VIEWS, support='anchor_only', route='clear', r0_route='clear',
                        anchor_retained=True, verified_grip=False, slack='slack', purpose='approach',
                        contact='visible', target=hem.BLUE_HEM, simulation_time_s=obs['simulation_time_s'],
                        evidence='The same fold and both routes are visible.', **proposal(sim.observation_step))

        def check_window():
            if sim.observation_step >= stop_step:
                raise neck.practice.WindowClosed('operator stop')

        sim.dispatch.side_effect = dispatch
        with (TemporaryDirectory() as temporary,
              patch.object(neck.practice, 'check_window', side_effect=check_window),
              patch.object(neck.practice, 'wait_for_fresh'),
              patch.object(neck.practice, 'make_actor', return_value=Mock()),
              patch.object(neck, '_plan_wrist_probe', return_value={'decision': descent}) as lower,
              patch.object(neck, '_review', return_value={'anchor_retained': True, 'route': 'clear'}) as proof,
              patch.object(hem, 'observe_target', side_effect=read_target),
              patch.object(atlas_branch, 'capture_review_slot',
                           side_effect=lambda _folder, _sim, step, _obs, _group: {'step': step}),
              self.assertRaisesRegex(neck.practice.WindowClosed, 'operator stop')):
            neck._run_coordinated_hem(Path(temporary), source, sim, observe(), report, [], None, actor=actor)

        self.assertEqual(report['acknowledged_steps'], stop_step)
        self.assertEqual([slot['step'] for slot in report['review_slots']], list(range(40, stop_step+1, 40)))
        if initial_lower:
            if operator_approved:
                lower.assert_not_called()
                self.assertTrue(report['operator_r0_lower'])
            else:
                lower.assert_called_once()
            proof.assert_called_once()
            self.assertEqual(proof.call_args.args[1:3], (0, 4))
            self.assertLess(report['arm_lower_motion']['r0_lift_change_mm'], 0)
            self.assertLess(report['arm_lower_motion']['r0_pad_change_world_mm'][2], 0)
        return motions

    def test_initial_lower_is_one_r0_lift_before_the_original_lane_plan(self):
        for operator_approved in (False, True):
            with self.subTest(operator_approved=operator_approved):
                motions = self.run_probe('r1_fixed_base_blue_hem_probe', lambda step: dict(axis='lift', sign=1),
                                         stop_step=80, initial_lower=True, operator_approved=operator_approved)

                start, descent = motions[0]
                self.assertEqual(start, 0)
                self.assertEqual(np.argwhere(descent != 0).tolist(), [[0, named_actions.CHANNELS.index('lift')]])
                self.assertAlmostEqual(descent[0, 3], -.04)
                self.assertGreater(motions[1][0], start)
                self.assertTrue(all(not np.any(action[0]) for _, action in motions[1:]))

    def test_fixed_base_probe_only_accepts_one_positive_r1_lift(self):
        def propose(step):
            if step == 0:
                return dict(axis='arm_extension', sign=1)
            return dict(axis='lift', sign=-1 if step == 40 else 1)

        motions = self.run_probe('r1_fixed_base_blue_hem_probe', propose, stop_step=120)

        self.assertEqual(len(motions), 1)
        step, action = motions[0]
        self.assertEqual(step, 80)
        self.assertEqual(np.argwhere(action != 0).tolist(), [[1, named_actions.CHANNELS.index('lift')]])
        self.assertGreater(action[1, named_actions.CHANNELS.index('lift')], 0.)

    def test_clearance_probe_caps_r0_pulses_and_gates_r1_on_corridor_review(self):
        for corridor_step in (None, 40):
            with self.subTest(corridor_step=corridor_step):
                def propose(step):
                    return dict(axis='arm_extension', sign=1, r1_corridor_improved=(
                        corridor_step is not None and step >= corridor_step))

                motions = self.run_probe('r0_blue_hem_view_clearance', propose, stop_step=80)

                r0_steps = [step for step, action in motions if np.any(action[0])]
                r1_steps = [step for step, action in motions if np.any(action[1])]
                self.assertEqual(r0_steps, [0, 4])
                self.assertEqual(r1_steps, [] if corridor_step is None else [corridor_step])
                for _, action in motions:
                    self.assertFalse(np.any(action[0, 2:]))
                    self.assertFalse(np.any(action[1, :3]))


class CrownLeadTests(unittest.TestCase):
    def test_left_front_hem_waits_for_measured_view_and_current_face_review(self):
        from participant.ops import atlas_r1_left_arm_view as left_view

        source=dict(display_step_offset=0,source_group='group',source_guidance_phase='r1_left_front_regrasp',
                    source_r0_rear_geometry={'center_world_xy':[0.,0.],'rear_world_xy':[0.,.4]})
        report=dict(display_step_offset=0,review_slots=[],acknowledged_steps=0)
        sim=Mock(observation_step=0)
        world=np.array([[-1.,0.,0.,1.,0.,0.,0.],[.6,0.,0.,1.,0.,0.,0.]])
        pads=np.array([[.7,0.,1.25,1.,0.,0.,0.],[.4,-.08,1.,1.,0.,0.,0.]])
        joints=np.zeros((2,13))
        events,actions=[],[]

        def observe():
            return dict(base_pose_world=world.copy(),grasp_pose_base=pads.copy(),
                        gripper_close_command=[True,False],joint_position=joints.copy(),
                        simulation_time_s=.05*sim.observation_step)

        def dispatch(method,arguments):
            self.assertEqual(method,'act')
            action=np.asarray(arguments['action'])
            self.assertFalse(np.any(action[0]))
            self.assertEqual(action[1,8],0.)
            step=sim.observation_step
            if action[1,1]:
                events.append(('translate',step))
            if action[1,2]:
                events.append(('yaw',step))
            if action[1,3]:
                events.append(('arm',step))
                lift=.05*arguments['steps']*action[1,3]
                joints[1,3]+=lift
                pads[1,2]+=lift
            sim.observation_step+=arguments['steps']
            return dict(active=True,observation=observe())

        def visual_evidence(step):
            return dict(views=VIEWS,support='anchor_only',route='clear',r0_route='blocked',
                        anchor_retained=True,verified_grip=False,slack='slack',simulation_time_s=.05*step,
                        evidence='Both grips and the relevant view were checked.')

        def read_view(_folder,_reviewer,_obs,*,phase,previous_panel,feedback_notes):
            step=sim.observation_step
            events.append(('view',step,phase,previous_panel.name if previous_panel else None))
            return dict(visual_evidence(step),reposition_phase=phase,
                        head_target=dict(kind='left_upper_arm',u=128 if step==20 else 230,v=130,usable=True))

        def read_hem(_folder,_reviewer,_obs,*,phase,previous_panel,feedback_notes):
            step=sim.observation_step
            events.append(('hem',step,phase,previous_panel.name if previous_panel else None))
            return dict(visual_evidence(step),purpose='approach',contact='visible',target=hem.BLUE_HEM,
                        axis='lift',sign=1,route='unsafe' if step==40 else 'clear')

        def allow_view(_geometry,_obs,phase,steps,_directive,*,linear_rate,angular_rate,remaining_yaw_deg,smaller):
            self.assertEqual((steps,linear_rate,angular_rate,smaller),(2,.616,2.86,False))
            action=np.zeros((2,9),dtype=np.float32)
            if phase==left_view.TRANSLATE:
                self.assertIsNone(remaining_yaw_deg)
                action[1,1]=.08
                plan=dict(purpose='left_arm_view_translate',expected_grips=[True,False])
            else:
                self.assertEqual(remaining_yaw_deg,None if sim.observation_step==12 else -3.)
                action[1,2]=-.10
                plan=dict(purpose='left_arm_view_yaw',expected_grips=[True,False],
                          remaining_yaw_deg=-5. if remaining_yaw_deg is None else remaining_yaw_deg)
            return action,plan

        def measure_view(_geometry,_before,_after,phase,plan):
            if phase==left_view.TRANSLATE:
                return dict(verified_direction=True,clockwise_travel_mm=8.)
            return dict(verified_direction=True,remaining_yaw_deg=plan['remaining_yaw_deg']+2.)

        def save(_folder,_sim,step,_obs,_group):
            self.assertEqual(sim.observation_step,step)
            events.append(('save',step))
            return {'step':step}

        sim.dispatch.side_effect=dispatch
        with (TemporaryDirectory() as temporary,patch.object(neck.practice,'check_window'),
              patch.object(neck.practice,'wait_for_fresh'),patch.object(neck.practice,'make_actor',return_value=Mock()),
              patch.object(left_view,'observe_reposition',side_effect=read_view),
              patch.object(left_view,'allow',side_effect=allow_view),
              patch.object(left_view,'measure',side_effect=measure_view),
              patch.object(hem,'observe_target',side_effect=read_hem),
              patch.object(atlas_branch,'capture_review_slot',side_effect=save)):
            folder=Path(temporary)
            (folder/'rollout').mkdir()
            neck.practice.write(folder/'rollout/run_metadata.json',dict(public_interface={
                'action_scales':{'BASE_LINEAR_RATE':.616,'BASE_ANGULAR_RATE':2.86}}))
            result=neck._run_coordinated_hem(folder,source,sim,observe(),report,actions,None)

        self.assertEqual(result,'uncertain')
        self.assertEqual(events,[('view',0,left_view.TRANSLATE,None),('translate',0),('translate',4),
                                 ('translate',8),('view',12,left_view.YAW,'000000.jpg'),('yaw',12),('yaw',16),
                                 ('view',20,left_view.YAW,'000000.jpg'),('hem',20,hem.APPROACH,'000000.jpg'),
                                 ('arm',20),('arm',24),('arm',28),('arm',32),('arm',36),('save',40),
                                 ('hem',40,hem.APPROACH,'000000.jpg')])
        self.assertEqual(report['r1_left_arm_view']['clockwise_travel_mm'],24.)
        self.assertEqual(report['r1_left_arm_view']['front_view_step'],20)
        self.assertEqual(report['review_slots'],[{'step':40}])
        self.assertEqual(actions[-1]['independent_review']['settled_step'],40)

    def test_coordinated_hem_verifies_same_fold_before_pull_and_keeps_review_cadence(self):
        geometry={'center_world_xy':[0.,0.],'rear_world_xy':[0.,.4]}
        source=dict(display_step_offset=0,source_group='group',source_r0_rear_geometry=geometry)
        report=dict(display_step_offset=0,review_slots=[],acknowledged_steps=0)
        sim=Mock(observation_step=0)
        world=np.array([[-1.,0.,0.,1.,0.,0.,0.],[.6,0.,0.,1.,0.,0.,0.]])
        pads=np.array([[.7,0.,1.25,1.,0.,0.,0.],[.4,-.08,1.,1.,0.,0.,0.]])
        joints=np.zeros((2,13))
        grips=[True,False]
        events,actions=[],[]

        def observe():
            return dict(base_pose_world=world.copy(),grasp_pose_base=pads.copy(),
                        gripper_close_command=grips.copy(),joint_position=joints.copy(),
                        simulation_time_s=.05*sim.observation_step)

        def dispatch(method,arguments):
            self.assertEqual(method,'act')
            action=np.asarray(arguments['action'])
            self.assertFalse(np.any(action[:,:3]))
            self.assertFalse(np.any(action[0]))
            steps=arguments['steps']
            if action[1,8]:
                events.append(('close',sim.observation_step))
                grips[1]=bool(action[1,8]>0)
            if action[1,4]:
                if grips[1]:
                    events.append(('pull',sim.observation_step))
                extension=.05*steps*action[1,4]
                joints[1,4]+=extension
                pads[1,0]+=extension
            sim.observation_step+=steps
            return dict(active=True,observation=observe())

        note = dict(id='a'*64, side='left_wrist', step=44, frame_sha256='b'*64,
                    observation='The left wrist view may show that the fold slipped.')

        def read_target(_folder,_reviewer,_obs,*,phase,previous_panel,feedback_notes):
            step=sim.observation_step
            self.assertEqual(feedback_notes, [note] if step >= 48 else [])
            events.append(('review',step,phase,previous_panel.name if previous_panel else None))
            purpose={0:'approach',40:'close',48:'hold',68:'pull',80:'hold'}[step]
            contact={0:'visible',40:'between_open_pads',48:'outside_closed_pads',68:'held_blue_fold',80:'held_blue_fold'}[step]
            return dict(purpose=purpose,contact=contact,support='both' if grips[1] else 'anchor_only',
                        target=hem.BLUE_HEM,route='unsafe' if step==80 else 'clear',r0_route='blocked',
                        anchor_retained=True,between_open_pads=step==40,verified_grip=grips[1] and step!=48,same_fold=grips[1],
                        axis='arm_extension' if purpose in ('approach','pull') else 'none',
                        sign=1 if purpose in ('approach','pull') else 0,slack='slack',capture_missed=step==48,
                        simulation_time_s=.05*step,views=VIEWS,evidence='The same blue fold stays in view.')

        def save(_folder,_sim,step,_obs,_group):
            self.assertEqual(sim.observation_step,step)
            events.append(('save',step))
            return {'step':step}

        sim.dispatch.side_effect=dispatch
        with (TemporaryDirectory() as temporary,patch.object(neck.practice,'check_window'),
              patch.object(neck.practice,'wait_for_fresh'),patch.object(neck.practice,'make_actor',return_value=Mock()),
              patch.object(atlas_plan_hold,'live_frame_notes',side_effect=lambda folder, step, **cache: [note] if step >= 48 else []),
              patch.object(hem,'observe_target',side_effect=read_target),
              patch.object(atlas_branch,'capture_review_slot',side_effect=save)):
            result=neck._run_coordinated_hem(Path(temporary),source,sim,observe(),report,actions,None)

        self.assertEqual(result,'uncertain')
        self.assertEqual(events,[('review',0,hem.APPROACH,None),('save',40),
                                 ('review',40,hem.APPROACH,'000000.jpg'),('close',40),
                                 ('review',48,hem.VERIFY,'000040.jpg'),
                                 ('review',68,hem.VERIFY,'000040.jpg'),('pull',68),('pull',72),('pull',76),
                                 ('save',80),('review',80,hem.PULL,'000040.jpg')])
        self.assertEqual(report['closure_reason'],'neck_dressing_review_hazard')
        self.assertEqual(report['review_slots'],[{'step':40},{'step':80}])
        self.assertEqual(report['r1_hem_capture_review']['settled_step']-report['r1_hem_close_step'],
                         hem.CLOSE_CAPTURE_STEPS)
        self.assertEqual(report['last_live_feedback_review']['notes'],[note])
        periodic_reviews=[action['independent_review'] for action in actions if 'independent_review' in action]
        self.assertEqual([(review['start_step'],review['action_end_step'],review['settled_step'],
                           review['action_purpose']) for review in periodic_reviews],
                         [(36,40,40,'settle'),(76,78,80,'pull')])

    def test_autonomous_r1_view_interleaves_with_r0_and_parks_after_camera_review(self):
        for offset,unsettled in ((80,False),(82,True)):
            with self.subTest(offset=offset):
                flags = dict(r0_crown_lead=True,r0_crown_continue=True,r0_approach_and_lower=True,
                             r0_autonomous_review=True,display_step_offset=offset)
                geometry = {'center_world_xy':[0.,0.],'rear_world_xy':[0.,.4]}
                source = dict(flags,source_group='group',source_guidance_phase=neck.GUIDE_ORBIT,
                              source_r0_rear_geometry=geometry,source_r1_orbit_view=True,
                              source_terminal_action_unsettled=unsettled)
                report = dict(flags,max_transitions=None,review_every_transitions=40,save_review_slots=True,
                              acknowledged_steps=0,source_check={'anchor_retained':True,'anchor_robot':0})
                sim,actor = Mock(observation_step=0),Mock()
                world = np.array([[-1.,0.,0.,1.,0.,0.,0.],[.6,0.,0.,1.,0.,0.,0.]])
                pads = np.array([[.7,0.,1.25,1.,0.,0.,0.],[.4,-.08,1.,1.,0.,0.,0.]])
                r1_yaw = np.deg2rad(-110.)
                events,actions = [],[]
                first_boundary = 40-offset%40

                def observe():
                    world[1,3],world[1,6] = np.cos(r1_yaw/2),np.sin(r1_yaw/2)
                    return dict(base_pose_world=world.copy(),grasp_pose_base=pads.copy(),
                                gripper_close_command=[True,False],joint_position=np.zeros((2,13)),
                                simulation_time_s=.05*sim.observation_step)

                def dispatch(method,arguments):
                    nonlocal r1_yaw
                    self.assertEqual(method,'act')
                    action = np.asarray(arguments['action'])
                    self.assertFalse(np.any(action[:,3:]))
                    self.assertFalse(np.any(action[0]) and np.any(action[1]))
                    steps = arguments['steps']
                    if unsettled and sim.observation_step==0:
                        self.assertEqual(steps,2)
                        self.assertFalse(np.any(action))
                    for index in (0,1):
                        local = np.r_[action[index,:2],0.]
                        world[index,:3] += .05*steps*.616*neck._rotated_public_vector(world[index,3:],local)
                    r1_yaw += .05*steps*2.86*action[1,2]
                    sim.observation_step += steps
                    return dict(active=True,observation=observe())

                def save(_folder,_sim,step,_obs,_group):
                    self.assertEqual(sim.observation_step,step)
                    events.append(('save',step))
                    return {'step':step}

                def review(_folder,previous,step,_item,_grips,_phase,_worker,**options):
                    self.assertEqual(options,{'anchor_robot':0,'autonomous':True,'clockwise_orbit':True,'r1_orbit_view':True})
                    events.append(('review',step,previous))
                    return dict(anchor_retained=True,source_anchor_lost=False,contact_issue='stable',
                                route='unclear' if step==first_boundary else 'blocked',fabric_motion='unchanged',
                                fabric_slack='slack',r1_head_view='grip_and_cloth',evidence='Current R1 head shows the pads and cloth.')

                sim.dispatch.side_effect=dispatch
                with (TemporaryDirectory() as temporary,patch.object(neck.practice,'check_window'),
                      patch.object(neck.practice,'wait_for_fresh'),patch.object(atlas_branch,'capture_review_slot',side_effect=save),
                      patch.object(neck,'_review',side_effect=review),patch.object(atlas_plan_hold,'reassessment_hold') as hold):
                    result=neck.run_decisions(Path(temporary),source,actor,sim,observe(),report,actions)

                self.assertEqual(result,'uncertain')
                self.assertEqual(events,[('save',first_boundary),('review',first_boundary,0),
                                         ('save',first_boundary+40),('review',first_boundary+40,first_boundary)])
                actor.invoke.assert_not_called()
                hold.assert_not_called()
                moving=[a for a in actions if np.any(a['applied_action'])]
                self.assertEqual([a['phase'] for a in moving[:5]],[neck.R1_ORBIT_TRANSLATE,neck.GUIDE_ORBIT,
                                neck.R1_ORBIT_TRANSLATE,neck.GUIDE_ORBIT,neck.R1_ORBIT_YAW])
                yaw_pulses=[a for a in moving if a['phase']==neck.R1_ORBIT_YAW]
                self.assertGreaterEqual(len(yaw_pulses),2)
                self.assertTrue(all(a['applied_action'][1][2]<0 and a['measured_motion']['heading_improvement_deg']>0
                                    and a['measured_motion']['verified_direction'] for a in yaw_pulses))
                self.assertTrue(all(a['phase']==neck.GUIDE_ORBIT for a in moving if a['start_step']>=first_boundary))
                self.assertEqual(report['r1_orbit_view']['last_reviewed_view'],'grip_and_cloth')
                self.assertEqual(report['r1_orbit_view']['parked_step'],first_boundary)

    def test_autonomous_r1_yaw_refuses_unsafe_pad_sweep(self):
        geometry = {'center_world_xy':[0.,0.],'rear_world_xy':[0.,.4]}
        yaw = np.deg2rad(-151.)
        obs = dict(base_pose_world=np.array([[-1.,0.,0.,1.,0.,0.,0.],[.6,0.,0.,np.cos(yaw/2),0.,0.,np.sin(yaw/2)]]),
                   grasp_pose_base=np.array([[.7,0.,1.25,1.,0.,0.,0.],[.46,-.087,1.,1.,0.,0.,0.]]),
                   joint_position=np.zeros((2,13)))
        with self.assertRaisesRegex(ValueError,'clearance'):
            neck._r1_view_action(geometry,obs,neck.R1_ORBIT_YAW,2,2.86)

    def test_continued_orbit_settles_interrupted_source_then_corrects_and_restores_nominal(self):
        flags = dict(r0_crown_lead=True,r0_crown_continue=True,r0_approach_and_lower=True,
                     r0_autonomous_review=True,display_step_offset=0)
        geometry = {'center_world_xy':[0.,0.],'rear_world_xy':[0.,.4]}
        source = dict(flags,source_group='group',source_guidance_phase=neck.GUIDE_ORBIT,
                      source_r0_rear_geometry=geometry,target_run='atlas-demo0102-a01',
                      source_terminal_action_unsettled=True)
        report = dict(flags,max_transitions=None,review_every_transitions=40,save_review_slots=True,
                      acknowledged_steps=0,source_check={'anchor_retained':True,'anchor_robot':0})
        sim,actor = Mock(observation_step=0),Mock()
        world = np.array([[-1.,0.,0.,1.,0.,0.,0.],[1.,0.,0.,1.,0.,0.,0.]])
        pads = np.array([[.7,0.,1.,1.,0.,0.,0.],[.5,0.,1.,1.,0.,0.,0.]])
        actions,events = [],[]

        def observe():
            return dict(base_pose_world=world.copy(),grasp_pose_base=pads.copy(),
                        gripper_close_command=[True,False],simulation_time_s=.05*sim.observation_step)

        def dispatch(method,arguments):
            self.assertEqual(method,'act')
            action = np.asarray(arguments['action'])
            self.assertFalse(np.any(action[1]))
            self.assertFalse(np.any(action[0,2:]))
            start,steps = sim.observation_step,arguments['steps']
            if start==0:
                self.assertEqual(steps,2)
                self.assertFalse(np.any(action))
                world[0,1] += .0002  # Passive residual displacement despite a zero command.
            elif start==2:
                world[0,:2] += [.0006,.005]  # A real clockwise pulse with unacceptable inward drift.
            else:
                world[0,:2] += .05*steps*action[0,:2]
            sim.observation_step += steps
            return dict(active=True,observation=observe())

        def save(_folder,_sim,step,_obs,group):
            self.assertEqual((sim.observation_step,group),(step,'group'))
            events.append(('save',step))
            return {'step':step}

        def review(_folder,previous,step,_item,_grips,_phase,_worker,**_options):
            events.append(('review',step,previous))
            return dict(anchor_retained=True,source_anchor_lost=False,contact_issue='stable',
                        route='unclear' if step==40 else 'blocked',fabric_motion='unchanged',
                        fabric_slack='slack',evidence='The retained folds are slack. The rear view is obscured.')

        sim.dispatch.side_effect=dispatch
        with (TemporaryDirectory() as temporary,patch.object(neck.practice,'check_window'),
              patch.object(neck.practice,'wait_for_fresh'),patch.object(atlas_branch,'capture_review_slot',side_effect=save),
              patch.object(neck,'_review',side_effect=review),patch.object(atlas_plan_hold,'reassessment_hold') as hold):
            result=neck.run_decisions(Path(temporary),source,actor,sim,observe(),report,actions)

        self.assertEqual(result,'uncertain')
        self.assertEqual(events,[('save',40),('review',40,0),('save',80),('review',80,40)])
        actor.invoke.assert_not_called()
        hold.assert_not_called()
        self.assertEqual(report['orbit_initial_settle']['step'],2)
        self.assertAlmostEqual(report['orbit_initial_settle']['r0_base_drift_mm'],.2)
        initial,failed,recovery = actions[:3]
        self.assertEqual(initial['neutral_steps'],2)
        self.assertFalse(failed['measured_motion']['verified_direction'])
        self.assertTrue(recovery['measured_motion']['outward_correction'])
        self.assertTrue(recovery['measured_motion']['verified_direction'])
        self.assertLess(np.linalg.norm(recovery['applied_action']),np.linalg.norm(failed['applied_action']))
        resumed = next(a for a in actions if a['start_step']==40)
        self.assertFalse(resumed['measured_motion']['outward_correction'])
        self.assertFalse(resumed['measured_motion']['alternate_tangent'])
        self.assertAlmostEqual(np.linalg.norm(resumed['applied_action']),.075)
        self.assertGreater(report['r0_clockwise_orbit_totals']['r0_pad_rear_gain_mm'],0.)
        self.assertEqual(report['last_review']['fabric_motion'],'unchanged')

    def test_fixed_base_uses_only_the_approved_arm_axis_until_the_40_review(self):
        for axis, index, sign in (('arm_extension',4,-1), ('wrist_yaw',5,1)):
            for adverse in (False, True):
                with self.subTest(axis=axis, adverse=adverse):
                    flags = dict(r0_crown_lead=True, r0_crown_continue=True, r0_approach_and_lower=True,
                                 r0_autonomous_review=True, display_step_offset=0)
                    geometry = {'center_world_xy':[0.,0.], 'rear_world_xy':[0.,.4]}
                    source = dict(flags,source_group='group',source_guidance_phase=neck.GUIDE_FIXED_REAR,
                                  source_fixed_base_first_axis=axis,source_fixed_base_first_sign=sign,
                                  source_r0_rear_geometry=geometry)
                    report = dict(flags,max_transitions=None,review_every_transitions=40,save_review_slots=True,
                                  acknowledged_steps=0,source_check={'anchor_retained':True,'anchor_robot':0})
                    sim,actor = Mock(observation_step=0),Mock()
                    actions,checks = [],[]
                    extension,wrist_yaw = .4,0.
                    yaw = -np.pi/4

                    def observe():
                        bases = np.array([[-1.,0.,0.,2*np.cos(yaw/2),0.,0.,2*np.sin(yaw/2)],
                                          [1.,.00001*sim.observation_step,0.,1.,0.,0.,0.]])
                        pads = np.array([[.3+extension+.2*np.cos(wrist_yaw),.2*np.sin(wrist_yaw),1.,
                                          np.cos(wrist_yaw/2),0.,0.,np.sin(wrist_yaw/2)],
                                         [.5,0.,1.,1.,0.,0.,0.]])
                        joints = np.zeros((2,13))
                        joints[0,4:8] = extension/4
                        joints[0,8] = wrist_yaw
                        return dict(base_pose_world=bases,grasp_pose_base=pads,joint_position=joints,
                                    gripper_close_command=[True,False],simulation_time_s=.05*sim.observation_step)

                    def dispatch(method,arguments):
                        nonlocal extension,wrist_yaw
                        self.assertEqual(method,'act')
                        action = np.asarray(arguments['action'])
                        self.assertFalse(np.any(action[:,:3]))
                        self.assertFalse(np.any(action[1]))
                        self.assertFalse(np.any(action[0,[3,6,7,8]]))
                        steps = arguments['steps']
                        extension += .05*steps*1.21*action[0,4]
                        wrist_yaw += .05*steps*5.5*action[0,5]
                        sim.observation_step += steps
                        return dict(active=True,observation=observe())

                    def save(_folder,_sim,step,_obs,group):
                        self.assertEqual((sim.observation_step,group),(step,'group'))
                        checks.append(('save',step))
                        return {'step':step}

                    def review(_folder,previous,step,item,grips,_phase,worker,**options):
                        self.assertEqual((grips,worker),([True,False],0))
                        self.assertEqual(options,{'anchor_robot':0,'autonomous':True,'fixed_base_arm':True})
                        self.assertEqual(item['fixed_arm_review_recent_motion']['axis'],axis)
                        checks.append(('review',step,previous))
                        route = 'blocked' if step==80 else 'clear' if adverse else 'unclear'
                        return dict(anchor_retained=True,source_anchor_lost=False,contact_issue='stable',route=route,
                                    fabric_motion='bunched' if adverse else 'unconfirmed',
                                    fabric_slack='taut' if adverse else 'unconfirmed',
                                    arm_recovery='small_reverse' if adverse else 'none',evidence='Current public fabric views.')

                    initial=observe()
                    initial_base=initial['base_pose_world'].copy()
                    initial_grasp=initial['grasp_pose_base'].copy()
                    sim.dispatch.side_effect=dispatch
                    with (TemporaryDirectory() as temporary,patch.object(neck.practice,'check_window'),
                          patch.object(neck.practice,'wait_for_fresh'),patch.object(atlas_branch,'capture_review_slot',side_effect=save),
                          patch.object(neck,'_review',side_effect=review),patch.object(atlas_plan_hold,'reassessment_hold') as hold):
                        result=neck.run_decisions(Path(temporary),source,actor,sim,initial,report,actions)

                    self.assertEqual(result,'uncertain')
                    self.assertEqual(checks,[('save',40),('review',40,0),('save',80),('review',80,40)])
                    actor.invoke.assert_not_called()
                    hold.assert_not_called()
                    np.testing.assert_array_equal(initial['base_pose_world'],initial_base)
                    np.testing.assert_array_equal(initial['grasp_pose_base'],initial_grasp)
                    first=[a for a in actions if a['start_step']<40]
                    self.assertEqual(len(first),10)
                    for item in first:
                        row=np.asarray(item['applied_action'])
                        self.assertEqual(int(np.sign(row[0,index])),sign)
                        self.assertEqual(np.count_nonzero(row),1)
                        self.assertTrue(item['measured_motion']['verified_direction'])
                    later=[a for a in actions if a['start_step']>=40 and np.any(a['applied_action'])]
                    if adverse:
                        self.assertEqual(len(later),1)
                        self.assertEqual(later[0]['fixed_arm_plan']['mode'],'clearance_relief')
                        self.assertEqual(later[0]['fixed_arm_plan']['normalized_velocity'],-.012*sign)
                        self.assertTrue(later[0]['measured_motion']['verified_clearance_relief_response'])
                    else:
                        self.assertEqual(len(later),10)
                        self.assertTrue(all(a['fixed_arm_plan']['normalized_velocity']==.014*sign for a in later))
                    self.assertEqual(report['r0_fixed_base_total_drift']['r0_base_drift_mm'],0.)
                    self.assertGreater(report['r0_fixed_base_total_drift']['r1_base_drift_mm'],0.)

    def test_clockwise_rear_orbit_recovers_weak_motion_and_reacts_only_at_review(self):
        for first_slack, speed_scale in (('taut', 1.), ('unconfirmed', 1.), ('unconfirmed', 1.10)):
            with self.subTest(first_slack=first_slack, speed_scale=speed_scale):
                flags = dict(r0_crown_lead=True, r0_crown_continue=True, r0_approach_and_lower=True,
                             r0_autonomous_review=True, display_step_offset=0)
                geometry = {'center_world_xy': [0., 0.], 'rear_world_xy': [0., .4]}
                source = dict(flags, source_group='group', source_guidance_phase=neck.GUIDE_ORBIT,
                              source_r0_rear_geometry=geometry)
                if speed_scale != 1.:
                    source.update(source_orbit_dress_over_head=True, source_orbit_speed_scale=speed_scale)
                report = dict(flags, max_transitions=None, review_every_transitions=40, save_review_slots=True,
                              acknowledged_steps=0, source_check={'anchor_retained': True, 'anchor_robot': 0})
                sim = Mock(observation_step=0)
                actor = Mock()
                world = np.array([[-1., 0., 0., 1., 0., 0., 0.], [1., 0., 0., 1., 0., 0., 0.]])
                pads = np.array([[.7, 0., 1., 1., 0., 0., 0.], [.5, 0., 1., 1., 0., 0., 0.]])
                checks, actions = [], []

                def observe():
                    return dict(base_pose_world=world.copy(), grasp_pose_base=pads.copy(),
                                gripper_close_command=[True, False], simulation_time_s=.05*sim.observation_step)

                def dispatch(method, arguments):
                    self.assertEqual(method, 'act')
                    action = np.asarray(arguments['action'])
                    steps = arguments['steps']
                    self.assertFalse(np.any(action[1]))
                    self.assertFalse(np.any(action[0, 2:]))
                    if sim.observation_step:
                        world[0, :2] += .05*steps*action[0, :2]
                    sim.observation_step += steps
                    return dict(active=True, observation=observe())

                def save(_folder, _sim, step, _obs, group):
                    self.assertEqual((sim.observation_step, group), (step, 'group'))
                    checks.append(('save', step))
                    return {'step': step}

                def review(_folder, previous, step, _item, grips, _phase, worker, **options):
                    self.assertEqual((grips, worker), ([True, False], 0))
                    expected = {'anchor_robot': 0, 'autonomous': True, 'clockwise_orbit': True}
                    if speed_scale != 1.:
                        expected['over_head'] = True
                    self.assertEqual(options, expected)
                    checks.append(('review', step, previous))
                    return dict(anchor_retained=True, source_anchor_lost=False, contact_issue='stable',
                                route='unclear' if step==40 else 'blocked', fabric_motion='unchanged',
                                fabric_slack=first_slack, evidence='Camera review.')

                sim.dispatch.side_effect = dispatch
                with (TemporaryDirectory() as temporary, patch.object(neck.practice, 'check_window'),
                      patch.object(neck.practice, 'wait_for_fresh'), patch.object(atlas_branch, 'capture_review_slot', side_effect=save),
                      patch.object(neck, '_review', side_effect=review), patch.object(atlas_plan_hold, 'reassessment_hold') as hold):
                    outcome = neck.run_decisions(Path(temporary), source, actor, sim, observe(), report, actions)

                self.assertEqual(outcome, 'uncertain')
                self.assertEqual(report['closure_reason'], 'neck_dressing_review_hazard')
                self.assertEqual(checks, [('save', 40), ('review', 40, 0), ('save', 80), ('review', 80, 40)])
                actor.invoke.assert_not_called()
                hold.assert_not_called()
                first, alternate = actions[:2]
                self.assertAlmostEqual(np.linalg.norm(first['applied_action']), .075*speed_scale)
                self.assertAlmostEqual(np.linalg.norm(alternate['applied_action']), .05*speed_scale)
                self.assertFalse(first['measured_motion']['verified_direction'])
                self.assertFalse(first['measured_motion']['alternate_tangent'])
                self.assertTrue(alternate['measured_motion']['verified_direction'])
                self.assertTrue(alternate['measured_motion']['alternate_tangent'])
                self.assertLess(np.linalg.norm(alternate['applied_action']), np.linalg.norm(first['applied_action']))
                self.assertGreater(report['r0_clockwise_orbit_totals']['rear_gain_mm'], 0.)
                self.assertGreater(report['r0_clockwise_orbit_totals']['clockwise_travel_mm'], 0.)
                self.assertGreater(report['r0_clockwise_orbit_totals']['radial_change_mm'], 0.)
                after_first_review = next(a for a in actions if a['start_step']==40)
                self.assertEqual(after_first_review['phase'], neck.GUIDE_SETTLE if first_slack=='taut' else neck.GUIDE_ORBIT)

    def test_faster_clockwise_resume_inherits_the_preceding_smaller_tangent(self):
        flags = dict(r0_crown_lead=True,r0_crown_continue=True,r0_approach_and_lower=True,
                     r0_autonomous_review=True,display_step_offset=0)
        geometry = {'center_world_xy':[0.,0.],'rear_world_xy':[0.,.4]}
        source = dict(flags,source_group='group',source_guidance_phase=neck.GUIDE_ORBIT,
                      source_r0_rear_geometry=geometry,source_orbit_dress_over_head=True,
                      source_orbit_speed_scale=1.10,source_guidance_motion={'alternate_tangent':True})
        report = dict(flags,max_transitions=None,review_every_transitions=40,save_review_slots=True,
                      source_check={'anchor_retained':True,'anchor_robot':0})
        obs = dict(base_pose_world=[[-1.,0.,0.,1.,0.,0.,0.],[1.,0.,0.,1.,0.,0.,0.]],
                   gripper_close_command=[True,False])
        sim = Mock(observation_step=0)
        sim.dispatch.side_effect = neck.practice.WindowClosed('stop after inspecting first command')
        with (TemporaryDirectory() as tmp,patch.object(neck.practice,'check_window'),
              patch.object(neck.practice,'wait_for_fresh'),self.assertRaises(neck.practice.WindowClosed)):
            neck.run_decisions(Path(tmp),source,Mock(),sim,obs,report,[])

        action = np.asarray(sim.dispatch.call_args.args[1]['action'])
        previous = neck._clockwise_rear_action(geometry,obs,alternate=True)
        np.testing.assert_allclose(action,previous*1.10,rtol=1e-6)
        self.assertAlmostEqual(np.linalg.norm(action),.055)

    def test_clockwise_orbit_closes_at_settled_operator_feedback(self):
        flags = dict(r0_crown_lead=True,r0_crown_continue=True,r0_approach_and_lower=True,
                     r0_autonomous_review=True,display_step_offset=0)
        geometry = {'center_world_xy':[0.,0.],'rear_world_xy':[0.,.4]}
        source = dict(flags,source_group='group',source_guidance_phase=neck.GUIDE_ORBIT,
                      source_r0_rear_geometry=geometry,source_orbit_dress_over_head=True,
                      source_orbit_until_feedback=True)
        report = dict(flags,max_transitions=None,review_every_transitions=40,save_review_slots=True,
                      source_check={'anchor_retained':True,'anchor_robot':0})
        bases = np.array([[-1.,0.,0.,1.,0.,0.,0.],[1.,0.,0.,1.,0.,0.,0.]])
        pads = np.array([[.6,0.,1.,1.,0.,0.,0.],[.5,0.,1.,1.,0.,0.,0.]])
        sim = Mock(observation_step=0)

        def observe():
            return dict(base_pose_world=bases.copy(),grasp_pose_base=pads,gripper_close_command=[True,False],
                        simulation_time_s=.05*sim.observation_step)

        def dispatch(_method,args):
            bases[0,:2] += .05*args['steps']*np.asarray(args['action'])[0,:2]
            sim.observation_step += args['steps']
            return dict(active=True,observation=observe())

        sim.dispatch.side_effect = dispatch
        actions = []
        with (TemporaryDirectory() as tmp,patch.object(neck.practice,'check_window'),
              patch.object(neck.practice,'wait_for_fresh'),
              patch.object(atlas_plan_hold,'live_frame_notes',side_effect=[[],[{'observation':'종료'}]])):
            outcome = neck.run_decisions(Path(tmp),source,Mock(),sim,observe(),report,actions)

        self.assertEqual(outcome,'operator_feedback')
        self.assertEqual(len(actions),1)
        self.assertEqual(sim.observation_step,actions[0]['settled_step'])
        self.assertEqual(report['closure_reason'],'clockwise_orbit_operator_feedback')

    def test_straight_rear_command_aligns_world_base_and_pad_motion(self):
        geometry = {'center_world_xy':[0.,0.],'rear_world_xy':[.8,.6]}
        bases = np.array([[1.,.4,0.,math.cos(.3),0.,0.,math.sin(.3)],[1.,-1.,0.,1.,0.,0.,0.]])
        pads = np.array([[.25,0.,1.,1.,0.,0.,0.],[.25,0.,1.,1.,0.,0.,0.]])
        before = dict(base_pose_world=bases,grasp_pose_base=pads)
        action = neck._straight_rear_action(geometry,before)
        projected = atlas_overview_orbit.project_base_motion(geometry,before,0,action[0,:2])
        np.testing.assert_allclose(projected['motion_world_xy'],np.array([.8,.6])*.055,rtol=1e-6)
        self.assertFalse(np.any(action[0,2:]))
        self.assertFalse(np.any(action[1]))

        after_bases = bases.copy()
        after_bases[0,:2] += np.array([.8,.6])*.002
        motion = neck._measured_straight_rear(geometry,before,dict(before,base_pose_world=after_bases))
        self.assertTrue(motion['verified_direction'])
        self.assertEqual((motion['base_rear_mm'],motion['pad_rear_mm']),(2.,2.))
        after_bases[0,:2] += np.array([-.6,.8])*.001
        self.assertFalse(neck._measured_straight_rear(geometry,before,dict(before,base_pose_world=after_bases))['verified_direction'])

    def test_tracked_straight_rear_corrects_actual_cross_drift_in_both_lanes(self):
        from participant.ops import atlas_branch, atlas_plan_hold

        geometry = {'center_world_xy':[0.,0.],'rear_world_xy':[.8,.6]}
        rear = np.array([.8,.6])
        cross = np.array([-.6,.8])
        cases = (('left',.27,1.),('right',.22,1.),('left',.27,1.10),('right',.22,1.10))
        for lane, actual_ratio, speed_scale in cases:
            with self.subTest(lane=lane,speed_scale=speed_scale), TemporaryDirectory() as tmp:
                bases = np.array([[1.,.4,0.,math.cos(.3),0.,0.,math.sin(.3)],[1.,-1.,0.,1.,0.,0.,0.]])
                pads = np.array([[.25,0.,1.,1.,0.,0.,0.],[.25,0.,1.,1.,0.,0.,0.]])
                base_origin = bases[0,:2].copy()
                angle = math.atan(actual_ratio)
                plant = np.array([[math.cos(angle),-math.sin(angle)],[math.sin(angle),math.cos(angle)]])
                sim = Mock(observation_step=0)

                def observe():
                    return dict(base_pose_world=bases.copy(),grasp_pose_base=pads,gripper_close_command=[True,False],
                                simulation_time_s=.05*sim.observation_step)

                def dispatch(_method,args):
                    action = np.asarray(args['action'])
                    self.assertFalse(np.any(action[0,2:]))
                    self.assertFalse(np.any(action[1]))
                    if np.any(action):
                        self.assertAlmostEqual(np.linalg.norm(action[0,:2]),.055*speed_scale)
                        world = atlas_overview_orbit.project_base_motion(geometry,observe(),0,action[0,:2])['motion_world_xy']
                        bases[0,:2] += .05*(plant @ world)
                        if sim.observation_step == 4:
                            bases[0,:2] += .00045*cross
                    sim.observation_step += args['steps']
                    return dict(active=True,observation=observe())

                sim.dispatch.side_effect = dispatch
                source = dict(branch_lane=lane,display_step_offset=0,source_group='group',r0_autonomous_review=True,
                              source_guidance_phase=neck.GUIDE_ORBIT,source_r0_rear_geometry=geometry,
                              source_straight_rear=True,source_orbit_dress_over_head=True,source_straight_rear_track_line=True)
                if speed_scale != 1.:
                    source['source_straight_rear_speed_scale'] = speed_scale
                report, actions = dict(display_step_offset=0), []
                faster = speed_scale != 1.
                review = dict(anchor_retained=True,source_anchor_lost=False,contact_issue='uncertain',
                              route='clear' if faster else 'blocked',evidence='Observe the periodic boundary')
                def notes(_folder, step, **_kwargs):
                    return [{'observation':'천이 걸리는 위치가 보입니다.'}] if faster and step == 40 else []

                with (patch.object(neck.practice,'check_window'),patch.object(neck.practice,'wait_for_fresh'),
                      patch.object(atlas_branch,'capture_review_slot',return_value={'step':40}),
                      patch.object(atlas_plan_hold,'live_frame_notes',side_effect=notes),
                      patch.object(neck,'_review',return_value=review)):
                    result = neck._run_autonomous_guidance(Path(tmp),source,sim,observe(),report,actions,None)

                self.assertEqual(result,'operator_feedback' if faster else 'uncertain')
                if faster:
                    self.assertEqual(report['closure_reason'],'straight_rear_operator_feedback')
                self.assertEqual(sim.observation_step,40)
                self.assertEqual(len(actions),10)
                self.assertTrue(all(item['straight_rear_line_plan']['steering_rad'] < 0. for item in actions))
                line = report['r0_straight_rear_line']
                self.assertEqual(report.get('source_straight_rear_speed_scale',1.),speed_scale)
                self.assertTrue(line['within_line'])
                self.assertLess(abs(line['cross_mm']),.15)
                self.assertGreater(float((bases[0,:2]-base_origin) @ rear),.025)
                self.assertAlmostEqual(line['bias_rad'],angle,places=2)
                self.assertTrue(all(item['measured_motion']['base_rear_mm']>0
                                    and item['measured_motion']['pad_rear_mm']>0 for item in actions))

    def test_faster_straight_rear_requires_the_approved_tracking_profile(self):
        for scale, track in ((1.20,True),(1.10,False)):
            with self.subTest(scale=scale,track=track):
                source = dict(source_guidance_phase=neck.GUIDE_ORBIT,source_straight_rear=True,
                              source_straight_rear_track_line=track,source_straight_rear_speed_scale=scale)
                with self.assertRaisesRegex(ValueError,'speed must match the approved line-tracking profile'):
                    neck._run_autonomous_guidance(None,source,None,None,{},[],None)

    def test_rear_yaw_moves_pad_with_only_r0_rotation_and_holds_on_center_drift(self):
        from participant.ops import atlas_branch

        geometry = {'center_world_xy':[0.,0.],'rear_world_xy':[0.,1.]}
        bases = np.array([[1.,.25,0.,1.,0.,0.,0.],[1.,-1.,0.,1.,0.,0.,0.]])
        pads = np.array([[.7,0.,1.,1.,0.,0.,0.],[.25,0.,1.,1.,0.,0.,0.]])
        sim = Mock(observation_step=0)
        commanded = []
        angle = 0.

        def observe():
            return dict(base_pose_world=bases.copy(),grasp_pose_base=pads,gripper_close_command=[True,False],
                        simulation_time_s=.05*sim.observation_step)

        def dispatch(_method,args):
            nonlocal angle
            action = np.asarray(args['action'])
            self.assertEqual(np.count_nonzero(action),bool(action[0,2]))
            if action[0,2]:
                commanded.append(float(action[0,2]))
                self.assertEqual(args['steps'],2)
                angle += .05*args['steps']*2.86*action[0,2]
                bases[0,3:] = [math.cos(angle/2),0.,0.,math.sin(angle/2)]
                bases[0,0] += .0011
            sim.observation_step += args['steps']
            return dict(active=True,observation=observe())

        sim.dispatch.side_effect = dispatch
        source = dict(display_step_offset=0,source_group='group',r0_autonomous_review=True,
                      source_guidance_phase=neck.GUIDE_BASE_YAW_REAR,source_r0_rear_geometry=geometry,
                      source_base_yaw_first_sign=1)
        report, actions = dict(display_step_offset=0), []
        review = dict(anchor_retained=True,source_anchor_lost=False,contact_issue='stable',
                      route='clear',evidence='The held fold remains visible',fabric_slack='slack')
        with (TemporaryDirectory() as tmp,patch.object(neck.practice,'check_window'),
              patch.object(neck.practice,'wait_for_fresh'),
              patch.object(atlas_branch,'capture_review_slot',side_effect=[{'step':40},{'step':80}]),
              patch.object(neck,'_review',side_effect=[review,dict(review,route='blocked')]) as reviewer):
            result = neck._run_autonomous_guidance(Path(tmp),source,sim,observe(),report,actions,None)

        self.assertEqual(result,'uncertain')
        self.assertEqual(sim.observation_step,80)
        self.assertEqual(len(commanded),5)
        np.testing.assert_allclose(commanded,[.015]*5)
        self.assertTrue(all(call.kwargs['base_yaw_rear'] for call in reviewer.call_args_list))
        first = actions[0]['measured_motion']
        self.assertTrue(first['verified_direction'])
        self.assertGreater(first['r0_yaw_only_pad_rear_gain_mm'],2.)
        self.assertGreater(first['r0_pad_rear_gain_mm'],2.)
        self.assertAlmostEqual(report['r0_base_yaw_peak_center_slip_mm'],5.5)
        self.assertTrue(all(not np.any(item['applied_action']) for item in actions[5:]))

    def test_base_yaw_retry_rejects_unapproved_magnitude(self):
        source = dict(source_guidance_phase=neck.GUIDE_BASE_YAW_REAR,source_base_yaw_first_sign=1,
                      source_base_yaw_command_magnitude=.09)
        with self.assertRaisesRegex(ValueError,'magnitude must match the approved retry'):
            neck._run_autonomous_guidance(None,source,None,None,{},[],None)

    def test_autonomous_resume_measures_real_pulses_and_reviews_at_displayed_40s(self):
        for offset, phase, turn_hint, first_review in ((8, neck.GUIDE_LOWER, None, 'clear'),
                (44, neck.GUIDE_TURN, -1, 'clear'), (12, neck.GUIDE_TURN, None, 'clear'),
                (16, neck.GUIDE_LOWER, None, 'unclear'), (20, neck.GUIDE_LOWER, None, 'timeout')):
            with self.subTest(offset=offset, phase=phase, turn_hint=turn_hint, first_review=first_review):
                flags = dict(r0_crown_lead=True, r0_crown_continue=True, r0_approach_and_lower=True,
                             r0_autonomous_review=True, display_step_offset=offset)
                source = dict(flags, source_group='group', source_guidance_phase=phase,
                              source_r0_rear_geometry={'center_world_xy': [0., 0.], 'rear_world_xy': [-.1, .4]})
                if turn_hint is not None:
                    source['source_r0_resume_turn_sign'] = turn_hint
                report = dict(flags, max_transitions=None, review_every_transitions=40, save_review_slots=True,
                              acknowledged_steps=0, source_check={'anchor_retained': True, 'anchor_robot': 0})
                sim = Mock(observation_step=0)
                actor = Mock()
                calls, actions, reviews = [], [], []
                native_yaw, wrist_pitch = 0., 0.
                lift, extension = 1., .5
                first_boundary = 40 - offset % 40

                def observe():
                    world = [[-1., 0., 0., np.cos(native_yaw/2), 0., 0., np.sin(native_yaw/2)],
                             [1., 0., 0., 1., 0., 0., 0.]]
                    pads = [[extension, 0., lift, np.cos(wrist_pitch/2), 0., np.sin(wrist_pitch/2), 0.],
                            [.5, 0., .8, 1., 0., 0., 0.]]
                    joints = np.zeros((2, 13))
                    joints[0, 3] = lift
                    return dict(base_pose_world=np.array(world), grasp_pose_base=np.array(pads),
                                joint_position=joints, gripper_close_command=[True, False],
                                simulation_time_s=.05*sim.observation_step)

                def dispatch(method, arguments):
                    nonlocal native_yaw, wrist_pitch, lift, extension
                    self.assertEqual(method, 'act')
                    action = np.asarray(arguments['action'])
                    steps = arguments['steps']
                    calls.append((sim.observation_step, steps, action))
                    native_yaw -= .1*steps*action[0, 2]
                    wrist_pitch += .1*steps*action[0, 6]
                    lift += .1*steps*action[0, 3]
                    extension += .1*steps*action[0, 4]
                    sim.observation_step += steps
                    return dict(active=True, observation=observe())

                def save(_folder, _sim, step, _obs, group):
                    self.assertEqual((step, sim.observation_step, group), (step, step, 'group'))
                    reviews.append(('save', step))
                    return {'step': step}

                def review(_folder, previous, step, _item, grips, _phase, worker, **options):
                    self.assertEqual((grips, worker, options), ([True, False], 0, {'anchor_robot': 0, 'autonomous': True}))
                    reviews.append(('review', step, previous))
                    route = first_review if previous == 0 else 'clear'
                    if route == 'timeout':
                        raise neck.ActorError('Mocked reviewer timeout')
                    return dict(anchor_retained=route=='clear', source_anchor_lost=False, contact_issue='stable',
                                route=route, fabric_motion='down_clear' if route=='clear' else 'unconfirmed',
                                evidence='The lower fabric edge is obscured.' if route=='unclear' else 'Same fold and downward movement.')

                def window():
                    if reviews and reviews[-1] == ('review', first_boundary+40, first_boundary):
                        raise neck.practice.WindowClosed('operator_requested')

                sim.dispatch.side_effect = dispatch
                with (TemporaryDirectory() as temporary, patch.object(neck.practice, 'check_window', side_effect=window),
                      patch.object(neck.practice, 'wait_for_fresh'), patch.object(atlas_branch, 'capture_review_slot', side_effect=save),
                      patch.object(neck, '_review', side_effect=review), patch.object(atlas_plan_hold, 'reassessment_hold') as hold,
                      self.assertRaises(neck.practice.WindowClosed)):
                    folder = Path(temporary)
                    neck.run_decisions(folder, source, actor, sim, observe(), report, actions)

                actor.invoke.assert_not_called()
                hold.assert_not_called()
                self.assertEqual(reviews, [('save', first_boundary), ('review', first_boundary, 0),
                                            ('save', first_boundary+40), ('review', first_boundary+40, first_boundary)])
                self.assertEqual(report['next_review_step'], first_boundary+80)
                self.assertEqual(report['autonomous_active_transitions'], (first_boundary+40)//2)
                self.assertEqual(report['autonomous_neutral_transitions'], (first_boundary+40)//2)
                self.assertTrue(all(not np.any(action[1]) and action[0, -1]==0 for _, _, action in calls))
                self.assertTrue(all(not np.any(action) and steps==2 for _, steps, action in calls[1::2]))
                signs = [int(np.sign(action[0, 2])) for _, _, action in calls if action[0, 2]]
                self.assertEqual(signs, [] if phase == neck.GUIDE_LOWER else [-1] if turn_hint else [1, -1])
                if first_review in ('unclear', 'timeout'):
                    next_motion = next(action for start, _, action in calls if start == first_boundary)
                    self.assertLess(next_motion[0, 4], 0.)
                    self.assertEqual(np.count_nonzero(next_motion), 1)

    def test_guidance_approaches_then_turns_rear_then_lowers_both_axes(self):
        flags = dict(r0_crown_continue=True,r0_approach_and_lower=True)
        report = dict(flags,r0_crown_lead=True,max_transitions=None,review_every_transitions=50,
                      save_review_slots=True,acknowledged_steps=0,source_check={'anchor_retained':True,'anchor_robot':0})
        source = dict(flags,source_r0_rear_geometry=dict(center_world_xy=[0.,0.], rear_world_xy=[0.,.4]))
        world = np.array([[-1.,0.,0.,1.,0.,0.,0.],[1.,0.,0.,1.,0.,0.,0.]])
        pads = np.array([[.5,0.,1.,1.,0.,0.,0.],[.5,0.,1.,1.,0.,0.,0.]])
        joints = np.zeros((2,13))
        sim = Mock(observation_step=0)
        actor = Mock()

        def observe():
            return dict(base_pose_world=world.copy(),grasp_pose_base=pads.copy(),joint_position=joints.copy(),
                        gripper_close_command=[True,False],simulation_time_s=.05*sim.observation_step)

        def choose(prompt,images,schema):
            self.assertNotIn('action',schema['properties'])
            self.assertIn('normalized velocities',prompt)
            self.assertIn({
                0:'base translation for this pulse is 2.77 mm',
                4:'base rotation is 0.328 degrees',
                8:'lift descent is 4.62 mm with 0.788 degrees',
                12:'lift descent is 4.62 mm with 0.788 degrees',
            }[sim.observation_step],prompt)
            if sim.observation_step==12:
                self.assertEqual(images[-1].name,'000008.jpg')
            purpose = 'stop' if sim.observation_step==12 else 'move'
            return {'decision':dict(purpose=purpose,views=VIEWS,support='anchor_only',route='clear',evidence='Visible safe path.')}

        def dispatch(_tool,args):
            a = np.asarray(args['action'])
            dt = .1*args['steps']
            world[0,:2] += dt*a[0,:2]
            if a[0,2]:
                half_angle = .5*dt*a[0,2]
                world[0,3:] = (np.cos(half_angle),0.,0.,np.sin(half_angle))
            pads[0,2] += dt*a[0,3]
            joints[0,3] += dt*a[0,3]
            if a[0,6]:
                half_angle = .5*dt*a[0,6]
                pads[0,3:] = (np.cos(half_angle),0.,np.sin(half_angle),0.)
            sim.observation_step += args['steps']
            return dict(active=True,observation=observe())

        actor.invoke.side_effect = choose
        sim.dispatch.side_effect = dispatch
        actions = []
        with (TemporaryDirectory() as temporary,patch.object(neck.practice,'check_window'),
              patch.object(neck.practice,'wait_for_fresh'),patch.object(neck.gates,'prepare_observation',return_value=({},[])),
              patch.object(atlas_plan_hold,'reassessment_hold',side_effect=neck.practice.WindowClosed('operator_requested')),
              self.assertRaises(neck.practice.WindowClosed)):
            folder = Path(temporary)
            (folder/'rollout').mkdir()
            (folder/'rollout/run_metadata.json').write_text(json.dumps({
                'public_interface': {'action_scales': {
                    'BASE_LINEAR_RATE':.616,'BASE_ANGULAR_RATE':2.86,'LIFT_RATE':1.54,'WRIST_RATE':5.5,
                }},
            }))
            neck.run_decisions(folder,source,actor,sim,observe(),report,actions)

        self.assertEqual([x['phase'] for x in actions], [*neck.GUIDE_PHASES,neck.GUIDE_LOWER])
        self.assertEqual([x['settled_step'] for x in actions[:3]],[4,8,12])
        rows = np.asarray([x['applied_action'] for x in actions[:3]])
        self.assertFalse(np.any(rows[:,1]))
        self.assertFalse(np.any(rows[:,:,-1]))
        self.assertGreater(rows[0,0,0],0)
        self.assertGreater(rows[1,0,2],0)
        self.assertLess(rows[2,0,3],0)
        self.assertGreater(rows[2,0,6],0)
        self.assertTrue(all(v['verified_direction'] for v in report['r0_guidance_motions'].values()))

    def test_g5_actor_timeout_waits_on_the_same_boundary_without_a_motion(self):
        report = dict(r0_crown_continue=True,r0_crown_lead=True,max_transitions=None,review_every_transitions=50,
                      save_review_slots=True,acknowledged_steps=0,source_check={'anchor_retained':True,'anchor_robot':0})
        sim = Mock(observation_step=0)
        actor = Mock()
        actor.invoke.side_effect = neck.ActorError('Codex inference timed out; no action returned')
        actions = []
        with (TemporaryDirectory() as temporary,patch.object(neck.practice,'check_window'),
              patch.object(neck.gates,'prepare_observation',return_value=({},[])),
              patch.object(atlas_plan_hold,'reassessment_hold',side_effect=neck.practice.WindowClosed('operator_requested')) as hold,
              self.assertRaises(neck.practice.WindowClosed)):
            neck.run_decisions(Path(temporary),{'r0_crown_continue':True},actor,sim,
                               {'gripper_close_command':[True,False]},report,actions)

        hold.assert_called_once()
        self.assertTrue(hold.call_args.kwargs['operator_only'])
        self.assertEqual(report['acknowledged_steps'],0)
        self.assertEqual(report['actor_timeouts'],1)
        self.assertEqual(actions,[])
        sim.dispatch.assert_not_called()

    def test_lowering_feedback_keeps_live_run_and_resumes_preceding_dressing_phase(self):
        report = dict(run_id='single-recording',r0_crown_continue=True,r0_crown_lead=True,max_transitions=None,
                      review_every_transitions=50,save_review_slots=True,acknowledged_steps=0,
                      source_check={'anchor_retained':True,'anchor_robot':0})
        source = {'r0_crown_continue':True}
        world = np.array([[-1.,0.,0.,1.,0.,0.,0.],[1.,0.,0.,1.,0.,0.,0.]])
        pads = np.array([[.5,0.,1.2,1.,0.,0.,0.],[.5,0.,1.,1.,0.,0.,0.]])
        joints = np.zeros((2,13)); joints[0,3] = 1.2
        sim = Mock(observation_step=0)
        actor = Mock()
        visits = []

        def observe():
            return dict(base_pose_world=world.copy(),grasp_pose_base=pads.copy(),joint_position=joints.copy(),
                        gripper_close_command=[True,False],simulation_time_s=.05*sim.observation_step)

        def choose(prompt,images,schema):
            phase = report['working_phase']
            visits.append((sim.observation_step,phase))
            if len(visits) == 4:
                raise neck.practice.WindowClosed('operator_requested')
            purpose = {neck.CROWN_CONTINUE:'stop',neck.ARM_LOWER:'adjust',neck.ARM_LOWER_CHECK:'advance'}[phase]
            decision = crown_plan(purpose)
            if phase == neck.ARM_LOWER:
                limits = schema['properties']['action']['properties']['robot_0']['properties']['lift']
                self.assertEqual(limits,dict(type='number',minimum=-neck.ARM_LOWER_LIMIT,maximum=0))
                decision['action']['robot_0']['lift'] = -.04
            if phase == neck.ARM_LOWER_CHECK:
                self.assertEqual(images[-1].name,'000000.jpg')
                self.assertIn('before lowering the arm',prompt)
            return {'decision':decision}

        def dispatch(_tool,args):
            command = np.asarray(args['action'])
            height_change = command[0,3]*.06*args['steps']
            pads[0,2] += height_change
            joints[0,3] += height_change
            sim.observation_step += args['steps']
            return dict(active=True,observation=observe())

        def feedback(_folder,state,simulator,_cause,accept,_publish,*,operator_only):
            self.assertTrue(operator_only)
            self.assertIs(simulator,sim)
            self.assertEqual(sim.observation_step,0)
            state['plan_hold'] = {'operator_feedback':[{'id':'exact-frame-command','observation':atlas_plan_hold.ARM_LOWER_FEEDBACK}]}
            return accept()

        actor.invoke.side_effect = choose
        sim.dispatch.side_effect = dispatch
        actions = []
        with (TemporaryDirectory() as temporary,patch.object(neck.practice,'check_window'),
              patch.object(neck.practice,'wait_for_fresh'),patch.object(neck.gates,'prepare_observation',return_value=({},[])),
              patch.object(atlas_plan_hold,'reassessment_hold',side_effect=feedback) as held,
              self.assertRaises(neck.practice.WindowClosed)):
            neck.run_decisions(Path(temporary),source,actor,sim,observe(),report,actions)

        self.assertEqual(visits,[(0,neck.CROWN_CONTINUE),(0,neck.ARM_LOWER),(4,neck.ARM_LOWER_CHECK),(4,neck.CROWN_CONTINUE)])
        held.assert_called_once()
        self.assertEqual(sim.dispatch.call_count,2)
        vector = np.asarray(actions[1]['applied_action'])
        self.assertEqual(np.count_nonzero(vector),1)
        self.assertLess(vector[0,3],0)
        self.assertLess(report['arm_lower_motion']['r0_lift_change_mm'],0)
        self.assertLess(report['arm_lower_motion']['r0_pad_change_world_mm'][2],0)
        self.assertEqual(report['operator_arm_lower'],dict(step=0,feedback_id='exact-frame-command'))
        self.assertEqual(report['arm_lower_review']['resumed_phase'],neck.CROWN_CONTINUE)
        self.assertEqual(report['run_id'],'single-recording')

    def test_wrist_probe_keeps_bases_fixed_and_rear_motion_requires_the_cloth_follow_check(self):
        for followed in (True, False):
            with self.subTest(followed=followed):
                flags = dict(r0_crown_continue=True,r0_wrist_probe=True)
                report = dict(flags,r0_crown_lead=True,max_transitions=None,review_every_transitions=50,
                              save_review_slots=True,acknowledged_steps=0,
                              source_check={'anchor_retained':True,'anchor_robot':0})
                source = dict(flags,source_r0_rear_geometry=dict(center_world_xy=[0.,0.],rear_world_xy=[0.,.4]))
                world = np.array([[-1.,0.,0.,1.,0.,0.,0.],[1.,0.,0.,1.,0.,0.,0.]])
                pads = np.array([[.5,0.,1.,1.,0.,0.,0.],[.5,0.,1.,1.,0.,0.,0.]])
                sim = Mock(observation_step=0)
                actor = Mock()

                def observe():
                    return dict(base_pose_world=world.copy(),grasp_pose_base=pads.copy(),gripper_close_command=[True,False],
                                simulation_time_s=.05*sim.observation_step)

                def choose(prompt,images,schema):
                    if report['working_phase'] == neck.REAR_GUIDE:
                        self.assertTrue(followed)
                        raise neck.practice.WindowClosed('operator_requested')
                    decision = crown_plan('adjust' if sim.observation_step == 0 else ('advance' if followed else 'stop'))
                    if sim.observation_step == 0:
                        decision['action']['robot_0']['wrist_pitch'] = .06
                    else:
                        self.assertEqual(images[-1].name,'000000.jpg')
                    return {'decision':decision}

                def dispatch(_tool,args):
                    action = np.asarray(args['action'])
                    if action[0,6]:
                        pads[0,3:] = [np.cos(.01),0.,np.sin(.01),0.]
                    sim.observation_step += args['steps']
                    return dict(active=True,observation=observe())

                actor.invoke.side_effect = choose
                sim.dispatch.side_effect = dispatch
                actions = []
                with (TemporaryDirectory() as temporary,patch.object(neck.practice,'check_window'),
                      patch.object(neck.practice,'wait_for_fresh'),patch.object(neck.gates,'prepare_observation',return_value=({},[])),
                      patch.object(atlas_plan_hold,'reassessment_hold',side_effect=neck.practice.WindowClosed('operator_requested')) as hold,
                      self.assertRaises(neck.practice.WindowClosed)):
                    neck.run_decisions(Path(temporary),source,actor,sim,observe(),report,actions)

                self.assertEqual([x['phase'] for x in actions],[neck.WRIST_PROBE,neck.WRIST_CHECK])
                self.assertEqual(sim.dispatch.call_count,2)
                first = np.asarray(actions[0]['applied_action'])
                self.assertEqual(np.count_nonzero(first),1)
                self.assertAlmostEqual(float(first[0,6]),.06)
                self.assertGreater(report['wrist_probe_motion']['r0_pad_rotation_deg'],1.)
                self.assertEqual('wrist_probe_followed' in report,followed)
                self.assertEqual(hold.called,not followed)

    def test_rear_guide_measures_r0_base_and_pad_then_allows_one_wrist_adjustment(self):
        flags = dict(r0_crown_continue=True,r0_rear_guide=True)
        report = dict(flags,r0_crown_lead=True,max_transitions=None,review_every_transitions=50,save_review_slots=True,
                      acknowledged_steps=0,source_check={'anchor_retained':True,'anchor_robot':0})
        poses = np.array([[-1.,0.,0.,1.,0.,0.,0.],[1.,0.,0.,1.,0.,0.,0.]])
        pads = np.zeros((2,7))
        sim = Mock(observation_step=0)
        actor = Mock()

        def observed():
            return dict(base_pose_world=poses.copy(),grasp_pose_base=pads.copy(),gripper_close_command=[True,False],
                        simulation_time_s=.05*sim.observation_step)

        def choose(prompt,_images,schema):
            step = sim.observation_step
            if step == 8:
                raise neck.practice.WindowClosed('operator_requested')
            self.assertNotIn('collar_followed',schema['properties'])
            item = crown_plan('move' if step == 0 else 'adjust')
            item['action']['robot_0']['lift'] = 0
            if step == 0 and actor.invoke.call_count == 1:
                item['action']['robot_0']['base_left'] = -.08
                item['overview_ground_marks'] = dict(robot_0=dict(u=160,v=170),robot_1=dict(u=50,v=170),
                                                     wearer=dict(u=120,v=150),chair_rear=dict(u=120,v=178))
            elif step == 0:
                self.assertIn('Numerical R0 base candidate',prompt)
                item['action']['robot_0'].update(neck._rear_velocity_hint(report['r0_rear_geometry'],observed()))
            else:
                self.assertIn('Actual R0 pad motion in world XYZ',prompt)
                item['action']['robot_0']['wrist_pitch'] = .04
            return {'decision':item}

        def dispatch(_tool,args):
            action = np.asarray(args['action'])
            poses[0,:2] += .03*args['steps']*action[0,:2]
            pads[0,2] += .03*args['steps']*action[0,6]
            sim.observation_step += args['steps']
            return dict(active=True,observation=observed())

        actor.invoke.side_effect = choose
        sim.dispatch.side_effect = dispatch
        actions = []
        floor = dict(center_world_xy=[0.,0.],rear_world_xy=[0.,.40])
        with (TemporaryDirectory() as temporary,patch.object(neck.practice,'check_window'),
              patch.object(neck.practice,'wait_for_fresh'),patch.object(neck.gates,'prepare_observation',return_value=({},[])),
              patch.object(atlas_overview_orbit,'orbit_geometry',return_value=floor),
              self.assertRaises(neck.practice.WindowClosed)):
            neck.run_decisions(Path(temporary),flags,actor,sim,observed(),report,actions)

        self.assertIn('held_without_motion',actions[0])
        vectors = np.asarray([item['applied_action'] for item in actions[1:]])
        self.assertFalse(np.any(vectors[:,1]))
        self.assertFalse(np.any(vectors[:,:, -1]))
        self.assertGreater(vectors[0,0,1],0)
        self.assertEqual(np.count_nonzero(vectors[0,0,3:]),0)
        self.assertEqual(np.count_nonzero(vectors[1]),1)
        self.assertEqual(report['r0_rear_moves'],1)
        self.assertGreater(report['r0_rear_gain_mm'],0)
        self.assertGreater(report['last_r0_rear_motion']['r0_pad_change_world_mm'][2],0)

    def test_shoulder_view_continues_donor_r0_axis_and_verifies_lateral_r1_motion(self):
        flags = dict(r0_crown_continue=True, r0_left_shoulder_view=True)
        report = dict(flags, acknowledged_steps=0, max_transitions=None, review_every_transitions=50,
                      save_review_slots=True, source_check={'anchor_retained': True, 'anchor_robot': 0}, r0_crown_lead=True)
        source = dict(flags, source_r0_motion={'axis':'arm_extension','amount':.06})
        bases = np.array([[-1., 0., 0., 1., 0., 0., 0.], [1., 0., 0., 1., 0., 0., 0.]])
        pads = np.zeros((2, 7))
        sim = Mock(observation_step=0)
        actor = Mock()
        visits = []

        def observation():
            return dict(base_pose_world=bases.copy(), grasp_pose_base=pads.copy(), gripper_close_command=[True,False],
                        simulation_time_s=.05*sim.observation_step)

        def choose(prompt, _images, schema):
            at = sim.observation_step
            visits.append(at)
            if at == 8:
                raise neck.practice.WindowClosed('operator_requested')
            self.assertNotIn('V-neck', prompt)
            self.assertIn('arm_extension +0.060', prompt)
            item = crown_plan('move' if at == 0 else 'park_r1')
            item['views'] = [*VIEWS, 'robot_0_head']
            item.pop('collar_followed')
            item['action']['robot_0'].update(lift=0, arm_extension=.06)
            if at == 0 and len(visits) == 1:
                self.assertIn('overview_ground_marks', schema['properties'])
                item['overview_ground_marks'] = dict(robot_0=dict(u=150,v=200),robot_1=dict(u=60,v=210),wearer=dict(u=100,v=180))
                item['action']['robot_1']['base_left'] = .08
            elif at == 0:
                self.assertNotIn('overview_ground_marks', schema['properties'])
                item['action']['robot_1'].update(neck._shoulder_velocity_hint(report['r1_shoulder_geometry'],observation()))
            return {'decision': item}

        def dispatch(_tool,args):
            commands = np.asarray(args['action'])
            bases[1,:2] += .03*args['steps']*commands[1,:2]
            pads[0,0] += .03*args['steps']*commands[0,4]
            sim.observation_step += args['steps']
            return dict(active=True, observation=observation())

        actor.invoke.side_effect = choose
        sim.dispatch.side_effect = dispatch
        actions = []
        with (TemporaryDirectory() as temporary, patch.object(neck.practice,'check_window'),
              patch.object(neck.practice,'wait_for_fresh'), patch.object(neck.gates,'prepare_observation',return_value=({},[])),
              patch.object(atlas_overview_orbit,'orbit_geometry',return_value={'center_world_xy':[0.,0.]}),
              self.assertRaises(neck.practice.WindowClosed)):
            neck.run_decisions(Path(temporary),source,actor,sim,observation(),report,actions)

        self.assertEqual(visits,[0,0,4,8])
        self.assertIn('held_without_motion',actions[0])
        self.assertGreater(report['r1_shoulder_clockwise_mm'],0)
        self.assertEqual(report['r1_parked']['step'],8)
        self.assertEqual(report['working_phase'],neck.CROWN_CONTINUE)
        applied = np.asarray(actions[1]['applied_action'])
        self.assertAlmostEqual(float(applied[0,4]),.06)
        self.assertFalse(np.any(applied[:,-1]))
        self.assertFalse(np.any(actions[2]['applied_action'][1]))

    def test_continued_retreat_moves_both_rows_then_parks_r1_without_stopping_r0(self):
        report = dict(acknowledged_steps=0, max_transitions=None, review_every_transitions=50, save_review_slots=True,
                      source_check={'anchor_retained': True, 'anchor_robot': 0}, r0_crown_lead=True,
                      r0_crown_continue=True, r0_continue_with_retreat=True)
        source = dict(r0_crown_continue=True, r0_continue_with_retreat=True)
        bases = np.array([[-1., 0., 0., 1., 0., 0., 0.], [1., 0., 0., 1., 0., 0., 0.]])
        pads = np.zeros((2, 7))
        sim = Mock(observation_step=0)
        actor = Mock()

        def observation():
            return dict(base_pose_world=bases.copy(), grasp_pose_base=pads.copy(), gripper_close_command=[True,False],
                        simulation_time_s=.05*sim.observation_step)

        def choose(prompt, _images, schema):
            at = sim.observation_step
            if at == 12:
                raise neck.practice.WindowClosed('operator_requested')
            self.assertNotIn('V-neck', prompt)
            kinds = schema['properties']['purpose']['enum']
            self.assertEqual('park_r1' in kinds, at == 4)
            decision = crown_plan('move')
            decision.pop('collar_followed')
            if at == 0:
                decision['action']['robot_1']['base_forward'] = .12
                if actor.invoke.call_count == 1:
                    decision['action']['robot_1']['base_left'] = .04
                else:
                    self.assertIn('Choose only one signed R1 base axis', prompt)
                with self.assertRaises(ValueError):
                    neck._checked_crown_lead(decision,neck.CROWN_RETREAT,[True,False],2,{'base_forward':-1})
            elif at == 4:
                decision['purpose'] = 'park_r1'
            return {'decision': decision}

        def dispatch(_tool, args):
            vector = np.asarray(args['action'])
            bases[1,0] += .03*args['steps']*vector[1,0]
            pads[0,2] += .03*args['steps']*vector[0,3]
            sim.observation_step += args['steps']
            return dict(active=True, observation=observation())

        actor.invoke.side_effect = choose
        sim.dispatch.side_effect = dispatch
        actions = []
        with (TemporaryDirectory() as temporary, patch.object(neck.practice, 'check_window'),
              patch.object(neck.practice, 'wait_for_fresh'), patch.object(neck.gates, 'prepare_observation', return_value=({}, [])),
              self.assertRaises(neck.practice.WindowClosed)):
            neck.run_decisions(Path(temporary),source,actor,sim,observation(),report,actions)

        self.assertIn('held_without_motion', actions[0])
        applied = actions[1:]
        self.assertEqual([item['phase'] for item in applied], [neck.CROWN_RETREAT,neck.CROWN_RETREAT,neck.CROWN_CONTINUE])
        packed = np.asarray([item['applied_action'] for item in applied])
        self.assertTrue((packed[:,0,3] > 0).all())
        self.assertGreater(packed[0,1,0], 0)
        self.assertFalse(np.any(packed[1:,1]))
        self.assertFalse(np.any(packed[:,:,-1]))
        self.assertEqual(report['r1_retreat_pulses'], 1)
        self.assertGreater(report['r1_retreat_mm'], 0)
        self.assertEqual(report['r1_parked']['step'], 8)

    def test_handoff_requires_both_grips_and_visible_clearance_for_both_rows(self):
        handoff = crown_plan('handoff')
        outward = {'base_forward': 1}
        packed = neck._checked_crown_lead(handoff, neck.CROWN_HANDOFF, [True, True], 2, outward)
        self.assertAlmostEqual(float(packed[0, 3]), .06)
        self.assertEqual(packed[0, -1], 0.)
        self.assertAlmostEqual(float(packed[1, 0]), .06)
        self.assertEqual(packed[1, -1], -1.)
        self.assertEqual(np.count_nonzero(packed), 3)

        for case, decision, grips, directions in (
            ('opposite retreat sign', handoff, [True, True], {'base_forward': -1}),
            ('working jaw already open', handoff, [True, False], outward),
            ('unverified second fold', dict(handoff, support='anchor_only'), [True, True], outward),
            ('clearance unresolved', dict(handoff, route='unclear'), [True, True], outward),
            ('missing R0 wrist', dict(handoff, views=['overview', 'robot_1_head', 'robot_1_wrist']), [True, True], outward),
            ('missing R1 wrist', dict(handoff, views=['overview', 'robot_1_head', 'robot_0_wrist']), [True, True], outward),
            ('only one geometry view', dict(handoff, views=['overview', 'robot_0_wrist', 'robot_1_wrist']), [True, True], outward),
        ):
            with self.subTest(case=case), self.assertRaises(ValueError):
                neck._checked_crown_lead(decision, neck.CROWN_HANDOFF, grips, 2, directions)

        for robot, channel, value in (('robot_0', 'gripper', -1.), ('robot_1', 'arm_extension', .06)):
            mixed = crown_plan('handoff')
            mixed['action'][robot][channel] = value
            with self.subTest(robot=robot, channel=channel), self.assertRaises(ValueError):
                neck._checked_crown_lead(mixed, neck.CROWN_HANDOFF, [True, True], 2, outward)

    def test_followup_requires_same_collar_response_and_zero_r1_commands(self):
        move = crown_plan('move')
        action = neck._checked_crown_lead(move, 'crown', [True, False], 2, {}, verify_lift=True)
        self.assertAlmostEqual(float(action[0, 3]), .06)
        self.assertFalse(np.any(action[1]))
        with self.assertRaises(ValueError):
            neck._checked_crown_lead(dict(move, collar_followed=False), 'crown', [True, False], 2, {}, verify_lift=True)
        with self.assertRaises(ValueError):
            neck._checked_crown_lead(dict(move, support='unclear'), 'crown', [True, False], 2, {})
        for channel in ('base_forward', 'lift', 'gripper'):
            unwanted_r1 = crown_plan('move')
            unwanted_r1['action']['robot_1'][channel] = .06
            with self.subTest(channel=channel), self.assertRaises(ValueError):
                neck._checked_crown_lead(unwanted_r1, 'crown', [True, False], 2, {})
        regrip = crown_plan('move')
        regrip['action']['robot_0']['gripper'] = -1.
        with self.assertRaises(ValueError):
            neck._checked_crown_lead(regrip, 'crown', [True, False], 2, {})

        confirm = crown_plan('confirm')
        self.assertFalse(np.any(neck._checked_crown_lead(confirm, 'crown', [True, False], 2, {})))
        with self.assertRaises(ValueError):
            neck._checked_crown_lead(dict(confirm, landmark=False), 'crown', [True, False], 2, {})

    def test_open_r1_continuation_starts_with_r0_motion_without_collar_field(self):
        report = dict(acknowledged_steps=0, max_transitions=None, review_every_transitions=50, save_review_slots=True,
                      source_check={'anchor_retained': True, 'anchor_robot': 0}, r0_crown_lead=True,
                      r0_crown_continue=True)
        obs = dict(gripper_close_command=[True, False], simulation_time_s=0., base_pose_world=np.zeros((2, 7)),
                   grasp_pose_base=np.zeros((2, 7)))
        sim = Mock(observation_step=0)
        actor = Mock()

        def choose(prompt, images, schema):
            self.assertNotIn('collar_followed', schema['properties'])
            self.assertNotIn('V-neck', prompt)
            self.assertEqual(images, [])
            kind = 'move' if sim.observation_step == 0 or 'Keep lifting' in prompt else 'stop'
            decision = crown_plan(kind)
            decision.pop('collar_followed')
            return {'decision': decision}

        def dispatch(_tool, args):
            sim.observation_step += args['steps']
            return {'active': True, 'observation': obs}

        def feedback(folder, report, simulator, cause, accept, publish, *, operator_only):
            self.assertIs(simulator, sim)
            self.assertEqual(sim.observation_step, 4)
            self.assertTrue(operator_only)
            report['plan_hold'] = {'operator_feedback': [{'id':'same-frame-note','observation':'Keep lifting'}]}
            return accept()

        actor.invoke.side_effect = choose
        sim.dispatch.side_effect = dispatch
        actions = []
        source = {'r0_crown_continue': True}
        with (TemporaryDirectory() as temporary, patch.object(neck.practice, 'check_window'),
              patch.object(neck.practice, 'wait_for_fresh'),
              patch.object(neck.gates, 'prepare_observation', return_value=({}, [])),
              patch.object(atlas_plan_hold, 'reassessment_hold', side_effect=feedback),
              patch.object(neck, '_dispatch', wraps=neck._dispatch) as dispatch_call):
            def stop_after_resumed_motion(prompt, images, schema):
                if sim.observation_step == 8:
                    raise neck.practice.WindowClosed('operator_requested')
                return choose(prompt, images, schema)
            actor.invoke.side_effect = stop_after_resumed_motion
            with self.assertRaises(neck.practice.WindowClosed):
                neck.run_decisions(Path(temporary), source, actor, sim, obs, report, actions)

        self.assertEqual([a['phase'] for a in actions], [neck.CROWN_CONTINUE]*3)
        self.assertEqual([a['start_step'] for a in actions], [0,4,4])
        self.assertEqual(dispatch_call.call_count, 4)
        self.assertEqual(actions[0]['settled_step'], 4)
        self.assertEqual(actions[2]['settled_step'], 8)
        motion = np.asarray(actions[0]['applied_action'])
        self.assertGreater(motion[0, 3], 0)
        self.assertEqual(np.count_nonzero(motion), 1)
        self.assertNotIn('crown_handoff_verified', report)

    def test_simultaneous_handoff_then_r0_only_reaches_exact_review_boundary(self):
        report = dict(acknowledged_steps=0, max_transitions=None, review_every_transitions=50,
                      save_review_slots=True, source_check={'verified_support': True}, r0_crown_lead=True)
        actor = Mock()
        simulator = Mock(observation_step=0)
        grips = [True, True]
        bases = np.array([[-1., 0., 0., 1., 0., 0., 0.], [1., 0., 0., 1., 0., 0., 0.]])
        pads = np.zeros((2, 7))
        calls = []
        events = []

        def observed():
            return dict(base_pose_world=bases.copy(), grasp_pose_base=pads.copy(),
                        gripper_close_command=list(grips), simulation_time_s=.05*simulator.observation_step)

        def dispatch(tool, args):
            self.assertEqual(tool, 'act')
            vector = np.asarray(args['action'])
            calls.append((simulator.observation_step, args['steps'], vector.copy()))
            if vector[1, -1] == -1:
                grips[1] = False
            bases[1, 0] += .03*args['steps']*vector[1, 0]
            pads[0, 2] += .03*args['steps']*vector[0, 3]
            simulator.observation_step += args['steps']
            return dict(active=True, observation=observed())

        def choose(prompt, images, schema):
            self.assertIn('G5 R0 crown lead', prompt)
            count = schema['properties']['steps']['minimum']
            step = simulator.observation_step
            if step == 4:
                self.assertEqual(images[-1].name, '000000.jpg')
            kind = {0: 'handoff', 50: 'stop'}.get(step, 'move')
            return {'decision': crown_plan(kind, count)}

        def save(_folder, sim, step, obs, group):
            self.assertIs(sim, simulator)
            self.assertEqual((sim.observation_step, step, group), (50, 50, 'group'))
            self.assertEqual(obs['gripper_close_command'], [True, False])
            events.append(('save', step))
            return {'step': step}

        def review(_folder, panels, _prompt, _fields, _notes):
            events.append(('review', simulator.observation_step))
            self.assertEqual([panel.name for panel in panels], ['000000.jpg', '000050.jpg'])
            return {'decision': dict(support='anchor_only', views=VIEWS, route='clear', observed='crown',
                                     evidence='R0 still holds its fold while the actual collar reaches the crown.')}

        simulator.dispatch.side_effect = dispatch
        actor.invoke.side_effect = choose
        actions = []
        with (TemporaryDirectory() as temporary, patch.object(neck.practice, 'check_window'),
              patch.object(neck.practice, 'wait_for_fresh'),
              patch.object(neck.gates, 'prepare_observation', side_effect=lambda *_: ({}, [])),
              patch.object(atlas_plan_hold, 'frame_notes', return_value=()),
              patch.object(atlas_branch, 'capture_review_slot', side_effect=save),
              patch.object(atlas_branch, '_fast_visual_call', side_effect=review),
              patch.object(atlas_plan_hold, 'reassessment_hold', side_effect=neck.practice.WindowClosed('operator_requested'))):
            with self.assertRaises(neck.practice.WindowClosed):
                neck.run_decisions(Path(temporary), {'source_group': 'group'}, actor, simulator,
                                   observed(), report, actions)

        self.assertEqual(report['acknowledged_steps'], 50)
        self.assertEqual(report['crown_handoff_verified']['step'], 4)
        self.assertGreater(report['crown_handoff_motion']['r0_pad_lift_mm'], 0)
        self.assertGreater(report['crown_handoff_motion']['signed_outward_travel_mm'], 0)
        self.assertEqual(events, [('save', 50), ('review', 50)])
        self.assertEqual(report['review_slots'], [{'step': 50}])
        self.assertEqual(report['next_review_step'], 100)
        self.assertTrue(report['last_review']['anchor_retained'])
        self.assertFalse(report['last_review']['branch_advance'])
        self.assertEqual(grips, [True, False])

        self.assertEqual(calls[0][:2], (0, 2))
        np.testing.assert_allclose(calls[0][2], named_actions.pack(crown_plan('handoff')['action']))
        for _, steps, vector in calls[1::2]:
            self.assertEqual(steps, 2)
            self.assertFalse(np.any(vector))
        self.assertTrue(all(not np.any(vector[1]) for _, _, vector in calls[2:]))
        self.assertEqual([item['settled_step'] for item in actions if 'applied_action' in item],
                         [*range(4, 45, 4), 47, 50])


class OpenOrbitTests(unittest.TestCase):
    def test_cold_review_separates_r0_anchor_from_bilateral_support(self):
        panels = [Path('donor.jpg'), Path('restored.jpg')]
        anchor = dict(support='anchor_only', views=['robot_0_wrist', 'overview'],
                      evidence='R0 still holds the same fold. R1 has slipped.')
        with patch.object(atlas_branch, '_fast_visual_call', return_value={'decision': anchor}) as review:
            proof = atlas_branch.review_neck_restore(Path('review'), panels, open_gripper_orbit=True, notes=())
            self.assertEqual(review.call_args.args[1], panels)
            self.assertIn('anchor_only', review.call_args.args[3]['support']['enum'])
            self.assertTrue(proof['anchor_retained'])
            self.assertEqual(proof['anchor_robot'], 0)
            self.assertFalse(proof['verified_support'])

            for wrong in (dict(anchor, views=['robot_1_wrist', 'overview']),
                          dict(anchor, views=['robot_0_wrist', 'robot_0_wrist']),
                          dict(anchor, evidence=' '), dict(anchor, support='lost'), dict(anchor, support='unsafe')):
                with self.subTest(wrong=wrong):
                    review.return_value = {'decision': wrong}
                    proof = atlas_branch.review_neck_restore(Path('review'), panels, open_gripper_orbit=True, notes=())
                    self.assertFalse(proof['anchor_retained'])
                    self.assertFalse(proof['verified_support'])

    def test_anchor_only_cold_start_allows_only_the_r1_jaw_to_open(self):
        release = dict(plan('gripper', -1., support='anchor_only'), purpose='release')
        profile = dict(side_regrasp=True, open_orbit=True, initial_anchor_only=True)
        action = neck._checked_plan(release, 'orbit_release', 1, [True, True], 1, **profile)
        self.assertEqual(action[1, -1], -1.)
        self.assertEqual(np.count_nonzero(action), 1)

        with self.assertRaises(ValueError):
            neck._checked_plan(release, 'orbit_release', 1, [True, True], 1, side_regrasp=True, open_orbit=True)

        for robot, channel in (('robot_0', 'lift'), ('robot_1', 'base_left'), ('robot_1', 'wrist_yaw')):
            mixed = dict(plan('gripper', -1., support='anchor_only'), purpose='release')
            mixed['action'][robot][channel] = .06
            with self.subTest(robot=robot, channel=channel), self.assertRaises(ValueError):
                neck._checked_plan(mixed, 'orbit_release', 1, [True, True], 1, **profile)

        for wrong, grips in ((dict(release, views=['robot_1_wrist', 'overview']), [True, True]),
                             (dict(release, support='unclear'), [True, True]), (release, [False, True])):
            with self.subTest(wrong=wrong, grips=grips), self.assertRaises(ValueError):
                neck._checked_plan(wrong, 'orbit_release', 1, grips, 1, **profile)

    def test_run_requires_verified_r0_anchor_before_planning_after_cold_restore(self):
        actor = Mock()
        simulator = Mock(observation_step=0)
        for source_check in (dict(verified_support=False, anchor_retained=True, anchor_robot=1),
                             dict(verified_support=False, anchor_retained=False, anchor_robot=0)):
            report = dict(max_transitions=None, review_every_transitions=50, save_review_slots=True,
                          source_check=source_check, open_gripper_orbit=True)
            with self.subTest(source_check=source_check), self.assertRaisesRegex(ValueError, 'starting support'):
                neck.run_decisions(Path('unused'), {}, actor, simulator, {'gripper_close_command': [True, True]},
                                   report, [])
        actor.invoke.assert_not_called()
        simulator.dispatch.assert_not_called()

    def test_release_orbit_confirmation_and_extra_pulse_use_exact_native_boundaries(self):
        self.check_open_orbit_boundaries({'verified_support': True}, 'both')

    def test_orbit_can_start_after_cold_review_retains_only_r0(self):
        self.check_open_orbit_boundaries(dict(verified_support=False, anchor_retained=True, anchor_robot=0,
                                               verdict='anchor_retained'), 'anchor_only')

    def check_open_orbit_boundaries(self, source_check, release_support):
        source = dict(source_orbit_geometry={'center_world_xy': [0., 0.]},
                      source_orbit_command={'axis': 'base_left', 'sign': 1})
        report = dict(acknowledged_steps=0, max_transitions=None, review_every_transitions=50,
                      save_review_slots=True, source_check=source_check,
                      outward_side_regrasp=True, open_gripper_orbit=True, left_shoulder_moves=0)
        actor = Mock()
        release = dict(plan('gripper', -1., support=release_support), purpose='release', steps=2)
        pulse = dict(plan('base_left', .06, support='anchor_only'), steps=2)
        confirm = dict(plan('base_left', 0., support='anchor_only'), steps=2, purpose='confirm',
                       evidence='The actual left shoulder and side approach are visible.')
        stop = dict(plan('base_left', 0., support='anchor_only'), steps=2, purpose='stop', route='unclear')
        actor.invoke.side_effect = [{'decision': decision} for decision in (release, pulse, confirm, pulse, stop)]
        sim = Mock(observation_step=0)
        grips = [True, True]
        poses = np.array([[-1., 0., 0., 1., 0., 0., 0.], [1., 0., 0., 0., 0., 0., 1.]])
        dispatches = []

        def observed():
            return dict(base_pose_world=poses.copy(), grasp_pose_base=np.zeros((2, 7)),
                        gripper_close_command=list(grips), simulation_time_s=.05*sim.observation_step)

        def dispatch(tool, args):
            self.assertEqual(tool, 'act')
            commands = np.asarray(args['action'])
            dispatches.append((sim.observation_step, args['steps'], commands, list(grips)))
            self.assertFalse(np.any(commands[0]))
            if commands[1, -1]:
                grips[1] = commands[1, -1] > 0
            poses[1, 1] -= .03*args['steps']*commands[1, 1]
            sim.observation_step += args['steps']
            return dict(active=True, observation=observed())

        sim.dispatch.side_effect = dispatch
        actions = []
        with (TemporaryDirectory() as temporary, patch.object(neck.practice, 'check_window'),
              patch.object(neck.practice, 'wait_for_fresh'),
              patch.object(neck.gates, 'prepare_observation', side_effect=lambda *_: ({}, [])),
              patch.object(neck, '_review') as independent):
            outcome = neck.run_decisions(Path(temporary), source, actor, sim, observed(), report, actions)

        independent.assert_not_called()
        self.assertEqual(outcome, 'uncertain')
        self.assertEqual(report['closure_reason'], 'neck_dressing_plan_declined')
        self.assertEqual(report['left_shoulder_orbit_geometry'], source['source_orbit_geometry'])
        self.assertEqual(report['left_shoulder_visibility']['step'], 8)
        self.assertEqual(report['left_shoulder_extra_step'], 12)
        self.assertEqual([(item['phase'], item['start_step'], item.get('settled_step')) for item in actions],
                         [('orbit_release', 0, 4), ('left_shoulder_orbit', 4, 8),
                          ('left_shoulder_orbit', 8, None), ('left_shoulder_extra', 8, 12),
                          ('position', 12, None)])
        self.assertEqual([item['neutral_steps'] for item in actions if 'applied_action' in item], [2, 2, 2])
        self.assertEqual([(at, count) for at, count, _, _ in dispatches], [(at, 2) for at in range(0, 12, 2)])
        self.assertFalse(np.any(dispatches[0][2][:, :3]))
        self.assertEqual(dispatches[0][2][1, -1], -1.)
        self.assertTrue(all(not np.any(dispatches[i][2]) for i in (1, 3, 5)))
        self.assertEqual([before for _, _, _, before in dispatches], [[True, True]] + [[True, False]]*5)
        self.assertEqual(grips, [True, False])

    def test_orbit_release_only_opens_r1_after_current_anchor_and_clearance(self):
        release = dict(plan('gripper', -1.), purpose='release')
        action = neck._checked_plan(release, 'orbit_release', 1, [True, True], 1,
                                    side_regrasp=True, open_orbit=True)
        self.assertEqual(action[1, -1], -1.)
        self.assertEqual(np.count_nonzero(action), 1)

        moving_release = dict(plan('gripper', -1.), purpose='release')
        moving_release['action']['robot_1']['base_left'] = .06
        moving_anchor = dict(plan('gripper', -1.), purpose='release')
        moving_anchor['action']['robot_0']['gripper'] = -1.
        for wrong, grips in (
            (dict(plan('gripper', 1.), purpose='release'), [True, True]),
            (moving_release, [True, True]),
            (moving_anchor, [True, True]),
            (dict(release, support='anchor_only'), [True, False]),
            (dict(release, landmark=False), [True, True]),
            (dict(release, route='unclear'), [True, True]),
            (dict(release, views=['overview', 'robot_1_head', 'robot_1_wrist']), [True, True]),
            (dict(release, views=['robot_0_wrist', 'robot_1_wrist']), [True, True]),
        ):
            with self.subTest(wrong=wrong, grips=grips), self.assertRaises(ValueError):
                neck._checked_plan(wrong, 'orbit_release', 1, grips, 1, side_regrasp=True, open_orbit=True)

    def test_open_orbit_and_extra_pulse_require_r1_open_and_r0_parked(self):
        move = plan('base_left', .06, support='anchor_only')
        anchor_motion = plan('base_left', .06, support='anchor_only')
        anchor_motion['action']['robot_0']['lift'] = .03
        both_axes = plan('base_left', .06, support='anchor_only')
        both_axes['action']['robot_1']['base_forward'] = .03
        for phase in ('left_shoulder_orbit', 'left_shoulder_extra'):
            with self.subTest(phase=phase):
                action = neck._checked_plan(move, phase, 1, [True, False], 1, side_regrasp=True, open_orbit=True)
                np.testing.assert_allclose(action[1], [0., .06, 0., 0., 0., 0., 0., 0., 0.])
                self.assertFalse(np.any(action[0]))

                for wrong, grips in (
                    (dict(move, support='both'), [True, True]),
                    (move, [False, False]),
                    (dict(move, views=[view for view in VIEWS if view != 'overview']), [True, False]),
                    (dict(move, views=[view for view in VIEWS if view != 'robot_1_head']), [True, False]),
                    (plan('gripper', 1., support='anchor_only'), [True, False]),
                    (plan('arm_extension', .06, support='anchor_only'), [True, False]),
                    (anchor_motion, [True, False]),
                    (both_axes, [True, False]),
                ):
                    with self.subTest(wrong=wrong, grips=grips), self.assertRaises(ValueError):
                        neck._checked_plan(wrong, phase, 1, grips, 1, side_regrasp=True, open_orbit=True)

    def test_only_main_open_orbit_accepts_stationary_shoulder_confirmation(self):
        confirm = dict(plan('base_left', 0., support='anchor_only'), purpose='confirm',
                       evidence='The left shoulder is visible with space for side access.')
        action = neck._checked_plan(confirm, 'left_shoulder_orbit', 1, [True, False], 1,
                                    side_regrasp=True, open_orbit=True)
        self.assertFalse(np.any(action))
        with self.assertRaises(ValueError):
            neck._checked_plan(confirm, 'left_shoulder_extra', 1, [True, False], 1,
                               side_regrasp=True, open_orbit=True)


class SideRegraspTests(unittest.TestCase):
    def test_left_shoulder_orbit_allows_only_one_r1_base_translation(self):
        orbit = 'left_shoulder_orbit'
        move = plan('base_left', .06)
        action = neck._checked_plan(move, orbit, 1, [True, True], 1, side_regrasp=True)
        np.testing.assert_allclose(action[1], [0., .06, 0., 0., 0., 0., 0., 0., 0.])
        self.assertFalse(np.any(action[0]))

        anchor_motion = plan('base_left', .06)
        anchor_motion['action']['robot_0']['lift'] = .03
        both_axes = plan('base_left', .06)
        both_axes['action']['robot_1']['base_forward'] = .03
        wrong_worker = plan('base_left', 0.)
        wrong_worker.update(worker=0)
        wrong_worker['action']['robot_0']['base_left'] = .06
        for wrong, worker, grips in (
                (plan('arm_extension', .06), 1, [True, True]),
                (plan('base_CCW_yaw', .06), 1, [True, True]),
                (plan('gripper', -1.), 1, [True, True]),
                (plan('base_left', .13), 1, [True, True]),
                (anchor_motion, 1, [True, True]),
                (both_axes, 1, [True, True]),
                (wrong_worker, 0, [True, True]),
                (dict(move, support='anchor_only'), 1, [True, False]),
                (dict(move, views=[v for v in VIEWS if v != 'overview']), 1, [True, True]),
                (dict(move, landmark=False), 1, [True, True])):
            with self.subTest(wrong=wrong, grips=grips), self.assertRaises(ValueError):
                neck._checked_plan(wrong, orbit, worker, grips, 1, side_regrasp=True)

    def test_left_shoulder_confirmation_requires_zero_motion_and_current_evidence(self):
        orbit = 'left_shoulder_orbit'
        confirm = dict(plan('base_left', 0.), purpose='confirm', evidence='Left shoulder visible from the side.')
        action = neck._checked_plan(confirm, orbit, 1, [True, True], 1, side_regrasp=True)
        self.assertFalse(np.any(action))
        moving_confirmation = dict(plan('base_left', .06), purpose='confirm')
        for wrong in (moving_confirmation, dict(confirm, evidence=''), dict(confirm, landmark=False),
                      dict(confirm, views=[v for v in VIEWS if v != 'overview']),
                      dict(confirm, views=[v for v in VIEWS if v != 'robot_1_head'])):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                neck._checked_plan(wrong, orbit, 1, [True, True], 1, side_regrasp=True)

    def test_outward_axis_reverses_the_atlas_72_lateral_approach(self):
        observation = {'base_pose_world': [
            [-.8153617, .7698968, -.0040996, -.9492026, .00459962, .00409207, .31460536],
            [.38922182, .5441338, -.00424205, -.53724974, .00160063, .00307402, .8434161],
        ]}
        self.assertEqual(neck.outward_base_directions(observation, 1)['base_left'], 1)

    def test_outward_axis_uses_robot_local_heading(self):
        half = math.sqrt(.5)
        observation = {'base_pose_world': [[0., 0., 0., 1., 0., 0., 0.],
                                          [1., 0., 0., half, 0., 0., half]]}
        self.assertEqual(neck.outward_base_directions(observation, 1)['base_left'], -1)

    def test_retreat_requires_two_geometry_views_and_the_outward_sign(self):
        directions = {'base_left': 1}
        outward = plan('base_left', .06)
        checked = neck._checked_plan(outward, 'base_retreat', 1, [True, True], 1,
                                     side_regrasp=True, retreat_directions=directions)
        np.testing.assert_allclose(checked[1], [0., .06, 0., 0., 0., 0., 0., 0., 0.])
        self.assertFalse(np.any(checked[0]))

        mixed = plan('base_left', .06)
        mixed['action']['robot_1']['arm_extension'] = .03
        for wrong in (plan('base_left', -.06), plan('base_forward', .06),
                      plan('base_left', .06, views=['overview', 'overview', 'robot_0_wrist', 'robot_1_wrist']),
                      mixed):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                neck._checked_plan(wrong, 'base_retreat', 1, [True, True], 1,
                                   side_regrasp=True, retreat_directions=directions)
        with self.assertRaises(ValueError):
            neck._checked_plan(outward, 'base_retreat', 1, [True, True], 1)
        with self.assertRaises(ValueError):
            neck._checked_plan(outward, 'base_retreat', 1, [True, True], 1, side_regrasp=True)
        with self.assertRaises(ValueError):
            neck._checked_plan(dict(outward, support='anchor_only'), 'base_retreat', 1, [True, False], 1,
                               side_regrasp=True, retreat_directions=directions)

    def test_release_after_retreat_requires_fresh_side_clearance(self):
        release = dict(plan('gripper', -1.), purpose='release')
        result = neck._checked_plan(release, 'release', 1, [True, True], 1, side_regrasp=True)
        self.assertEqual(result[1, -1], -1)
        self.assertEqual(np.count_nonzero(result), 1)
        for wrong in (dict(release, landmark=False),
                      dict(release, views=['overview', 'robot_0_wrist', 'robot_1_wrist'])):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                neck._checked_plan(wrong, 'release', 1, [True, True], 1, side_regrasp=True)

    def test_side_profile_locks_base_during_position_test_and_neck_work(self):
        for phase, grips, support in (('position', [True, False], 'anchor_only'),
                                      ('test_grasp', [True, True], 'both'),
                                      ('crown', [True, True], 'both')):
            with self.subTest(phase=phase):
                arm_only = plan('arm_extension', .06, support=support)
                result = neck._checked_plan(arm_only, phase, 1, grips, 1, side_regrasp=True)
                self.assertAlmostEqual(float(result[1, named_actions.CHANNELS.index('arm_extension')]), .06)
                for channel in ('base_forward', 'base_left', 'base_CCW_yaw'):
                    with self.subTest(channel=channel), self.assertRaises(ValueError):
                        neck._checked_plan(plan(channel, .06, support=support), phase, 1, grips, 1,
                                           side_regrasp=True, retreat_directions={'base_left': 1})

        prior = neck._checked_plan(plan('base_left', -.06, support='anchor_only'),
                                   'position', 1, [True, False], 1)
        self.assertLess(prior[1, named_actions.CHANNELS.index('base_left')], 0)
