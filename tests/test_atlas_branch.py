from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import contextmanager
import hashlib
import subprocess
import unittest
from unittest.mock import Mock,patch
from types import SimpleNamespace

import numpy as np
import h5py

from participant.ops import atlas_branch as branch, atlas_branch_source as sources
from participant.ops import atlas_restore_practice as practice
from participant.collection import atlas_wrist_micro as micro
from scripts import collect_atlas_branch as capture


def reviewed(left=0,right=0):
    views=['overview','robot_0_head']
    def side(n,opening):
        return dict(level=n,correct_sleeve=True,two_lips=True,fingertip_contacts_rim=n>=1,retained_after_settle=True,
                    tip_between_lips=n>=2,encircles_wrist=n>=3,trace='followed intended shoulder seam to cuff',
                    views=views,opening=opening)
    return dict(views=views,evidence='both distinct cuffs traced on settled frames',source_support=True,
                target_attained=True,physical_gain=True,left_wrist=side(left,'A'),right_wrist=side(right,'B'),
                safe_next_sides=list(micro.SIDES),contact_issue='stable',candidate_basis='none',candidate_sides=[])


class FastRestoreReviewTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.panels = [self.folder/'reference.jpg', self.folder/'restored.jpg']
        for panel in self.panels:
            panel.write_bytes(panel.name.encode())
        self.actor = self.enterContext(patch.object(practice, 'make_actor')).return_value
        self.enterContext(patch.object(practice, 'check_window'))
        self.support = dict(support='retained', views=['overview', 'robot_1_wrist'],
                            evidence='Both pads retain the same folds in both panels.')
        self.measured = dict(side='left_wrist', robot=1, axis='base_forward', sign=-1)
        self.alternative = dict(self.support, next_side='right_wrist', axis='base_left', sign=1)

    def review(self, *decisions, measured_direction=None):
        self.actor.invoke.side_effect = [{'decision': decision} for decision in decisions]
        return branch.fast_restore_review(self.folder/'review', self.panels, measured_direction=measured_direction)

    def assert_request(self, index, fields):
        _, images, schema = self.actor.invoke.call_args_list[index].args
        self.assertEqual(list(images), self.panels)
        self.assertEqual(set(schema['properties']), set(fields))
        self.assertEqual(set(schema['required']), set(fields))
        self.assertFalse(schema['additionalProperties'])

    def test_fast_restore_confirms_measured_direction_without_edge_assessment(self):
        result = self.review(dict(self.support, route='clear'), measured_direction=self.measured)

        self.actor.invoke.assert_called_once()
        self.assert_request(0, ('support', 'views', 'evidence', 'route'))
        self.assertTrue(result['verified_support'])
        self.assertEqual(result['draw_sides'], ['left_wrist'])
        proof = result['forearm_evidence']['left_wrist']
        self.assertEqual((proof['working_robot'], proof['draw_axis'], proof['draw_sign']), (1, 'base_forward', -1))
        self.assertEqual(result['edge_change'], 'unclear')

    def test_fast_restore_without_measured_direction_uses_unrestricted_schema_once(self):
        result = self.review(self.alternative)

        self.actor.invoke.assert_called_once()
        self.assert_request(0, ('support', 'views', 'evidence', 'next_side', 'axis', 'sign'))
        self.assertTrue(result['verified_support'])
        self.assertEqual(result['draw_sides'], ['right_wrist'])
        self.assertEqual(result['edge_change'], 'unclear')

    def test_fast_restore_retained_support_reuses_unclear_measured_direction(self):
        result = self.review(dict(self.support, route='unclear'), measured_direction=self.measured)

        self.actor.invoke.assert_called_once()
        self.assert_request(0, ('support', 'views', 'evidence', 'route'))
        self.assertTrue(result['verified_support'])
        self.assertEqual(result['restore_direction_mode'], 'measured')
        self.assertEqual(result['measured_route'], 'unclear')
        self.assertEqual(result['draw_sides'], ['left_wrist'])
        proof = result['forearm_evidence']['left_wrist']
        self.assertEqual((proof['working_robot'], proof['draw_axis'], proof['draw_sign']), (1, 'base_forward', -1))
        self.assertEqual(result['edge_change'], 'unclear')

    def test_fast_restore_blocked_measured_line_requires_a_different_direction(self):
        same_line = dict(self.support, next_side='left_wrist', axis='base_forward', sign=-1)
        no_line = dict(self.support, next_side='none', axis='unknown', sign=0)
        for decision, draw_sides in ((same_line, []), (no_line, []), (self.alternative, ['right_wrist'])):
            with self.subTest(decision=decision):
                self.actor.reset_mock()
                result = self.review(dict(self.support, route='blocked'), decision, measured_direction=self.measured)

                self.assertEqual(self.actor.invoke.call_count, 2)
                self.assert_request(0, ('support', 'views', 'evidence', 'route'))
                self.assert_request(1, ('support', 'views', 'evidence', 'next_side', 'axis', 'sign'))
                self.assertTrue(result['verified_support'])
                self.assertEqual(result['draw_sides'], draw_sides)

    def test_fast_restore_bad_support_never_falls_back_or_admits_direction(self):
        for overrides in (dict(support='lost'), dict(support='unsafe'), dict(support='unclear'),
                          dict(views=['overview', 'overview']), dict(views=['overview', 'outside']),
                          dict(evidence=' '), dict(support='lost', route='clear'), dict(support='unsafe', route='clear')):
            with self.subTest(overrides=overrides):
                self.actor.reset_mock()
                decision = {**self.support, 'route': 'unclear', **overrides}
                result = self.review(decision, measured_direction=self.measured)

                self.actor.invoke.assert_called_once()
                self.assertFalse(result['verified_support'])
                self.assertEqual(result['draw_sides'], [])


class ReconstructedBackawayStartupTests(unittest.TestCase):
    def test_exact_reconstructed_backaway_reaches_native_slot_startup(self):
        from participant.ops import atlas_visual_skills

        root = Path(self.enterContext(TemporaryDirectory()))
        descriptor = root/'source.json'
        descriptor.write_text('{}')
        slot_path = '/output/reconstructed/slot.npz'
        self.enterContext(patch.dict(branch.os.environ))
        self.enterContext(patch.object(practice,'OUT',root))
        self.enterContext(patch.object(practice,'REVIEW_MODEL',branch.DEFAULT_MODEL))
        self.enterContext(patch.object(practice,'check_window'))
        self.enterContext(patch.object(practice,'resources',return_value={'uuid':'unused'}))
        self.enterContext(patch.object(practice,'has_headroom',return_value=True))
        self.enterContext(patch.object(practice,'prepare'))
        self.enterContext(patch.object(atlas_visual_skills,'refresh'))
        self.enterContext(patch.object(branch.atlas_branch_campaign,'guided_start_source',return_value=True))
        selected = self.enterContext(patch.object(sources,'read_source'))
        simulator = self.enterContext(patch.object(practice,'simulation',side_effect=practice.WindowClosed('test boundary')))

        for run_id in ('atlas-demo0173-a01','atlas-demo0173-a02'):
            with self.subTest(run_id=run_id):
                folder = root/run_id
                folder.mkdir()
                selected.return_value = dict(kind='recorded_terminal',target_run=run_id,branch_lane='left',
                    reconstructed_source=True,operator_selected=True,anchor_robot=0,slot_path=slot_path,
                    slot_observation_step=4,source_step=4,source_run='atlas-demo0171-a01',source_group='fixture',
                    source_gate='both_elbows',source_r1_vertical_yellow_grasp=True,source_r1_gripper_axis_backaway=True,
                    source_guidance_phase=branch.atlas_branch_campaign.R1_VERTICAL_YELLOW_GRASP_PHASE,
                    r0_crown_continue=True,r0_approach_and_lower=True,r0_autonomous_review=True,
                    reference_pose={'gripper_close_command':[True,True]})
                outcome = branch.run(folder,descriptor,'trace_cuff_edge','left',Mock(),action_model=branch.DEFAULT_MODEL,
                                     neck_dressing=True,r0_crown_lead=True,r0_crown_continue=True,
                                     r0_approach_and_lower=True,r0_autonomous_review=True)
                self.assertEqual(outcome,'stopped_by_window')
                options = simulator.call_args.args[4]
                index = options.index('--initial-slot')
                self.assertEqual(options[index+1],slot_path)


class AnatomicalDrawReviewTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.actor = self.enterContext(patch.object(practice, 'make_actor')).return_value
        self.decision = dict(support='retained',
                             views=['robot_1_wrist', 'robot_0_wrist', 'overview', 'robot_1_head'],
                             evidence='Both folds remain in the pads and the hem reaches the same left elbow.',
                             edge='advanced', next_target='shoulder', next_side='left_wrist',
                             axis='base_forward', sign=-1)

    def test_anatomical_batch_uses_exact_endpoints_and_keeps_progress_separate(self):
        from participant.ops import atlas_plan_hold

        frames = self.folder/'frames'
        frames.mkdir()
        for step in (20, 36, 38, 40):
            (frames/f'{step:06d}.jpg').write_bytes(f'five cameras at {step}'.encode())
        self.actor.invoke.return_value = {'decision': self.decision}
        report = dict(target='one_wrist', fast_elbow_review=True, anatomical_draw_review=True)
        motion = dict(purpose=branch.forearm.PURPOSE, side='left_wrist')
        action = np.zeros((2, 9))
        action[1, 0] = -.06
        displacement = {'base_pose_world': [[0, 0, 0], [.001, 0, 0]]}

        with patch.object(atlas_plan_hold, 'frame_notes', return_value=()) as notes:
            result = branch.interval(self.folder, {}, report, motion, 36, 38, 40, action, displacement,
                                     comparison_start=20, draw_goal='shoulder')

        self.actor.invoke.assert_called_once()
        notes.assert_called_once_with(self.folder, 40)
        prompt, panels, schema = self.actor.invoke.call_args.args
        self.assertEqual(panels, [frames/'000020.jpg', frames/'000040.jpg'])
        self.assertIn('Use wrist cameras for both pad-to-cloth contacts and slip', prompt)
        self.assertIn('overview and head cameras for arm landmarks and clearance', prompt)
        self.assertIn('same hem on the tested arm against the same fixed white stripe', prompt)
        self.assertIn('cannot be identified in both panels, use unclear', prompt)
        self.assertIn('movement toward the shoulder after settling', prompt)
        self.assertIn('next_target', schema['required'])
        self.assertEqual(result['review_span'], [20, 40])
        self.assertEqual((result['start_step'], result['action_end_step'], result['settled_step']), (36, 38, 40))
        self.assertEqual(result['next_draw_goal'], 'shoulder')
        self.assertTrue(result['batch_edge_advance'])
        self.assertFalse(result['forearm_advance'])
        self.assertFalse(result['physical_gain'])
        self.assertFalse(result['branch_advance'])

    def test_anatomical_shoulder_needs_same_tested_arm_edge_and_two_geometry_views(self):
        wrist_only = ['robot_0_wrist', 'robot_1_wrist']
        one_geometry = ['overview', 'robot_1_wrist']
        cases = (
            ('left_wrist', {}, True),
            ('left_wrist', {'edge': 'unchanged'}, True),
            ('right_wrist', {}, False),
            (None, {}, False),
            ('left_wrist', {'edge': 'unclear'}, False),
            ('left_wrist', {'edge': 'regressed'}, False),
            ('left_wrist', {'views': wrist_only}, False),
            ('left_wrist', {'views': one_geometry}, False),
        )
        panels = [self.folder/'before.jpg', self.folder/'settled.jpg']
        for tested_side, overrides, allowed in cases:
            with self.subTest(tested_side=tested_side, overrides=overrides):
                self.actor.invoke.return_value = {'decision': dict(self.decision, **overrides)}
                result = branch.fast_elbow_review(self.folder/'review', panels, test_side=tested_side,
                                                  anatomical=True)

                self.assertTrue(result['verified_support'])
                self.assertEqual(result['draw_sides'], ['left_wrist'] if allowed else [])
                self.assertEqual(result['next_draw_goal'], 'shoulder' if allowed else None)
                if allowed:
                    cue = result['forearm_evidence']['left_wrist']
                    self.assertEqual((cue['working_robot'], cue['draw_axis'], cue['draw_sign']),
                                     (1, 'base_forward', -1))

    def test_anatomical_wrist_views_confirm_support_without_authorizing_new_elbow_line(self):
        panels = [self.folder/'before.jpg', self.folder/'settled.jpg']
        for views, allowed in ((['robot_0_wrist', 'robot_1_wrist'], False), (self.decision['views'], True)):
            with self.subTest(views=views):
                self.actor.invoke.return_value = {'decision': dict(self.decision, views=views, next_target='elbow')}
                result = branch.fast_elbow_review(self.folder/'review', panels, test_side='left_wrist', anatomical=True)

                self.assertTrue(result['verified_support'])
                self.assertEqual(result['draw_sides'], ['left_wrist'] if allowed else [])
                self.assertEqual(result['next_draw_goal'], 'elbow' if allowed else None)


class BranchTests(unittest.TestCase):
    def test_recorded_pad_support_does_not_require_sleeve_visibility(self):
        source = dict(kind='recorded_terminal', recheck_terminal_support=True,
                      source_gate='carried_to_hands', wrist_levels=dict.fromkeys(micro.SIDES, 0))
        self.assertTrue(branch.support_only_start(source))
        self.assertFalse(branch.support_only_start(dict(source, wrist_levels={'left_wrist': 1, 'right_wrist': 0})))
        support = dict(views=['robot_0_wrist', 'robot_1_wrist'], evidence='Both pads retain the same folds.',
                       both_pads_support=True, opposite_stable=True, neck_clear=True, tension_lost=False,
                       draped_at_wrist=True, path_clear=False, working_robot=-1, draw_axis='unknown', draw_sign=0)
        with patch.object(practice, 'make_actor') as make_actor:
            actor = make_actor.return_value
            sides = {side: dict(support) for side in micro.SIDES}
            actor.invoke.return_value = {'decision': sides}
            reviewed = branch.review_start_support(Path('review'), Path('reference.jpg'), Path('start.jpg'), None)
            self.assertTrue(reviewed['verified_support'])
            self.assertEqual(reviewed['wrist_levels'], dict.fromkeys(micro.SIDES, 0))
            self.assertEqual(reviewed['draw_sides'], [])
            sides['left_wrist']['both_pads_support'] = False
            rejected = branch.review_start_support(Path('review'), Path('reference.jpg'), Path('start.jpg'), None)
            self.assertFalse(rejected['verified_support'])

    def test_draw_floor_audits_only_dispatched_draws_and_their_own_settling(self):
        command = np.zeros((2, 9), dtype='float32')
        command[1, 4] = -.12
        draw = dict(decision={'purpose':'draw_elbowward'}, applied_action=command.tolist())
        actions = [dict(decision={'purpose':'draw_elbowward'}, held_without_motion='replan'),
                   dict(decision={'purpose':'observe'}, start_step=0, action_end_step=1, settled_step=3),
                   dict(draw, start_step=3, action_end_step=5, settled_step=7),
                   dict(draw, start_step=7, action_end_step=8, settle_ack_step=9)]
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)/'rollout'
            folder.mkdir()
            with h5py.File(folder/'policy.hdf5','w') as capture:
                recorded = capture.create_dataset('data/demo_0/actions', (9,18), dtype='float32')
                recorded[3:5] = command.reshape(18)
                recorded[7] = command.reshape(18)
            expected = dict(active_draw_transitions=3, draw_settle_transitions=3, draw_window_transitions=6)
            report = dict(draw_summary=dict(expected, minimum_draw_transitions=70))
            def qc():
                with patch.object(branch,'validate_capture',return_value=dict(quality_passed=True, errors=[])):
                    return branch.validate_suffix(folder.parent,report,actions)
            self.assertEqual(qc()['draw_window'],expected)
            report['draw_summary']['draw_window_transitions']=8
            self.assertFalse(qc()['quality_passed'])
            with h5py.File(folder/'policy.hdf5','r+') as capture:
                capture['data/demo_0/actions'][5] = command.reshape(18)
            report['draw_summary'].update(expected)
            self.assertFalse(qc()['quality_passed'])

    def test_periodic_slot_preserves_held_boundary_and_verifies_saved_members(self):
        from participant.collection import checkpoint

        out = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(practice, 'OUT', out))
        folder = out/'atlas-continuations/atlas-demo0067-a01'
        step, clock, group = 50, 4., 'atlas-demo0063-a01'
        key = f'review-{step:06d}'
        frame = folder/'frames'/f'{step:06d}.jpg'
        frame.parent.mkdir(parents=True)
        frame.write_bytes(b'exact settled camera panel')
        slot = folder/'rollout/checkpoints'/key/f'slot_{key}.npz'
        receipt_path = slot.parent/'receipt.json'
        observed = {'simulation_time_s': clock}
        simulator = Mock(observation_step=step, pending_request=None)

        def dispatch(tool, args):
            if tool == 'save_checkpoint':
                self.assertEqual(args, {'key': key})
                slot.parent.mkdir(parents=True)
                slot.write_bytes(b'native state')
                receipt = dict(schema='phyrc-held-checkpoint-v1', run_id='rollout', hold_id=key,
                               key=key, source_group=group, observation_step=step, episode_tick=step*12,
                               simulation_time_s=clock, world_time_s=clock, slot_path=practice.out_path(slot),
                               slot_bytes=slot.stat().st_size, slot_sha256=checkpoint.sha256(slot),
                               source_files_sha256={name: checkpoint.sha256(checkpoint.ROOT/name)
                                                    for name in checkpoint.SOURCE_FILES})
                practice.write(receipt_path, receipt)
                return {'checkpoint': receipt}
            return dict(active=True, held=tool == 'hold', hold_id=args['hold_id'], observation=observed)

        simulator.dispatch.side_effect = dispatch
        record = branch.capture_review_slot(folder, simulator, step, observed, group)

        commands = [call.args for call in simulator.dispatch.call_args_list]
        self.assertEqual([tool for tool, _ in commands], ['hold', 'save_checkpoint', 'resume'])
        self.assertEqual(commands[0][1]['hold_id'], key)
        self.assertEqual(commands[-1][1], {'hold_id': key, 'human_feedback': False})
        self.assertEqual((simulator.observation_step, record['step'], record['simulation_time_s']), (step, step, clock))
        self.assertEqual(branch.review_slot_members(out, folder.name, group, record),
                         {path: checkpoint.sha256(path) for path in (slot, receipt_path, frame)})
        frame.write_bytes(b'wrong frame')
        with self.assertRaisesRegex(ValueError, 'acknowledged settled boundary'):
            branch.review_slot_members(out, folder.name, group, record)

    def test_uncapped_environment_removes_horizon_and_preserves_a_genuine_terminal_result(self):
        class Environment:
            def __init__(self):
                self.max_episode_steps = 2
                self._step_id = 0

            def step(self, action):
                self._step_id += 1
                terminated = self._step_id == 5
                truncated = self._step_id >= self.max_episode_steps and not terminated
                return self._step_id, float(terminated), terminated, truncated, {'action': action}

        action = object()
        capped = Environment()
        capped.step(action)
        self.assertTrue(capped.step(action)[3])

        uncapped = capture.uncapped_environment(Environment)()
        for step in range(1, 5):
            self.assertEqual(uncapped.step(action), (step, 0., False, False, {'action': action}))
        self.assertEqual(uncapped.step(action), (5, 1., True, False, {'action': action}))

    def test_terminal_slot_is_held_before_finish_at_zero_partial_and_review_error_boundaries(self):
        from participant.collection import checkpoint
        from participant.collection.boundary import Operator
        for step,reason in ((0,'operator_finished'),(1,'collector_error'),(6,'operator_finished'),
                            (6,'signal_sigterm'),(200,'operator_finished')):
            with self.subTest(step=step,reason=reason),TemporaryDirectory() as tmp,patch.object(practice,'OUT',Path(tmp)):
                folder=Path(tmp)/'atlas-continuations/atlas-demo0037-a01'
                (folder/'frames').mkdir(parents=True)
                (folder/'frames'/f'{step:06d}.jpg').write_bytes(b'final five-view panel')
                clock=1.5+step*.05
                group='atlas-demo0026-a01'
                world=SimpleNamespace(current_time=clock)
                measured=SimpleNamespace(env=SimpleNamespace(world=world))
                writer=Mock()
                def save(env,op,root,key,*,run_id,source_group):
                    self.assertTrue(op._active and op._hold_id)
                    self.assertEqual((op._tick,env.world.current_time),(step*12,clock))
                    writer.finish_episode.assert_not_called()
                    slot=root/key/('slot_'+key+'.npz')
                    slot.parent.mkdir(parents=True)
                    slot.write_bytes(b'physical simulator state')
                    receipt=dict(schema='phyrc-held-checkpoint-v1',key=key,run_id=run_id,source_group=source_group,
                        slot_path=practice.out_path(slot),slot_bytes=slot.stat().st_size,slot_sha256=checkpoint.sha256(slot),
                        observation_step=step,episode_tick=step*12,world_time_s=clock,simulation_time_s=clock,
                        source_files_sha256={n:checkpoint.sha256(checkpoint.ROOT/n) for n in checkpoint.SOURCE_FILES})
                    practice.write(slot.parent/'receipt.json',receipt)
                with patch.object(checkpoint,'save_checkpoint',side_effect=save) as saver:
                    op=capture.terminal_operator(Operator,folder)(measured,writer,source='gpt',source_group=group,
                        model_id='model',prompt='task')
                    op._active=True; op._tick=step*12; op._obs={'simulation_time_s':clock}
                    if reason=='signal_sigterm':
                        op.stop()
                    if step==6 and reason=='operator_finished':
                        op.hold('branch-end-000006','previously acquired')
                    result=op.finish_episode(reason)
                    self.assertEqual(result,dict(complete=step>0,steps=step))
                    writer.finish_episode.assert_called_once_with(reason,valid=step>0)
                    op.finish_episode(reason)
                    saver.assert_called_once()
                report=dict(acknowledged_steps=step,acknowledged_simulation_time_s=clock,physical_started=True,
                            source_group=group,status='uncertain')
                summary=branch.record_terminal(folder,report)
                self.assertEqual(summary,dict(saved=True,step=step,sha256=hashlib.sha256(b'physical simulator state').hexdigest()))
                manifest=practice.read(folder/'terminal-slot.json')
                self.assertFalse(manifest['physically_verified_end'])
                self.assertEqual(manifest['frame_sha256'],checkpoint.sha256(folder/'frames'/f'{step:06d}.jpg'))
                self.assertFalse((folder/'end-source.json').exists())
                self.assertEqual(report['status'],'uncertain')
                self.assertFalse(branch.record_terminal(folder,dict(report,acknowledged_simulation_time_s=clock+.05))['saved'])
                self.assertFalse(branch.record_terminal(folder,dict(report,physical_started=False))['saved'])
                (practice.OUT/manifest['slot_path']).write_bytes(b'corrupt')
                self.assertFalse(branch.record_terminal(folder,report)['saved'])

    def test_terminal_save_failure_still_closes_without_motion_and_no_receipt_cannot_be_registered(self):
        from participant.collection import checkpoint
        from participant.collection.boundary import Operator
        with TemporaryDirectory() as tmp,patch.object(practice,'OUT',Path(tmp)):
            folder=Path(tmp)/'atlas-continuations/atlas-demo0038-a01'
            folder.mkdir(parents=True)
            writer=Mock()
            measured=Mock()
            measured.env.world.current_time=2.5
            with patch.object(checkpoint,'save_checkpoint',side_effect=OSError('storage unavailable')),patch('traceback.print_exc'):
                op=capture.terminal_operator(Operator,folder)(measured,writer,source='gpt',source_group='original',
                    model_id='model',prompt='task')
                op._active=True; op._tick=24; op._obs={'simulation_time_s':2.5}
                op.finish_episode('operator_finished')
            writer.finish_episode.assert_called_once_with('operator_finished',valid=True)
            measured.step.assert_not_called()
            result=branch.record_terminal(folder,dict(physical_started=True,acknowledged_steps=2,
                          acknowledged_simulation_time_s=2.5,source_group='original'))
            self.assertEqual(result,dict(saved=False,step=2,reason='terminal_physical_receipt_missing'))

    def test_both_branch_launch_paths_enable_terminal_and_allow_a_clean_zero_step_close(self):
        for prefix in (False,True):
            with self.subTest(prefix=prefix),TemporaryDirectory() as tmp,patch.object(practice,'OUT',Path(tmp)):
                folder=Path(tmp)/'atlas-continuations/atlas-demo0037-a01'
                (folder/'rollout').mkdir(parents=True)
                practice.write(folder/'rollout/capture.json',dict(steps=0,termination_reason='operator_finished'))
                with patch.object(practice,'Simulator') as launch:
                    sim=launch.return_value
                    sim.receive.return_value=dict(ready=True,observation={'simulation_time_s':1.5})
                    sim.observation_step=0;sim.pending_request=None;sim.process.poll.return_value=None;sim.close.return_value=1
                    with practice.simulation(folder,'rollout','original',120,prefix=prefix,terminal=True,model='model'):
                        cmd=launch.call_args.args[0]
                        self.assertIn('/scripts/collect_atlas_branch.py',cmd)
                        self.assertEqual(cmd[cmd.index('--branch-terminal-folder')+1],practice.out_path(folder))
                        self.assertEqual(cmd[cmd.index('--input-timeout')+1],'1200')
                    sim.dispatch.assert_called_once_with('finish_episode')

    def test_prefix_runs_239_exact_actions_in_same_env_before_new_local_zero(self):
        class Env:
            def __init__(self):
                self.applied=[]
            def step(self,action):
                self.applied.append(action.copy())
                return dict(previous_action=action.copy(),simulation_time_s=.05*len(self.applied)),0,False,False,{}
        actions=np.zeros((239,2,9),dtype=np.float32)
        actions[:,0,0]=np.arange(239)/239
        env=Env()
        with TemporaryDirectory() as tmp, patch('participant.collection.segment_frames.write_boundary') as frame:
            folder=Path(tmp)
            result=capture.replay(env,dict(simulation_time_s=0),actions,folder)
            self.assertTrue(np.array_equal(actions,np.stack(env.applied)))
            self.assertAlmostEqual(result['simulation_time_s'],11.95)
            self.assertEqual(practice.read(folder/'prefix-progress.json')['step'],239)
            self.assertEqual(frame.call_args.args[-1],239)

    def plan_fixture(self, number=12):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        out=Path(temp.name)
        patched=patch.object(practice,'OUT',out)
        patched.start()
        self.addCleanup(patched.stop)
        folder=out/'atlas-continuations'/'atlas-demo0049-a01'
        (folder/'frames').mkdir(parents=True)
        original=out/'original.jpg'
        original.write_bytes(b'camera of original supported pose')
        source=dict(source_frame=original.name,source_frame_sha256=branch.sha256(original))
        views=['robot_0_head','robot_1_wrist']
        actions=[]
        for i in range(number):
            start=6*i
            side=micro.SIDES[i%2]
            cmd=np.zeros((2,9))
            cmd[i%2,4]=.1
            motion={'grasp_pose_base':[[.001,0,0],[.001,0,0]]}
            review=dict(views=views,evidence='same registered hem remained flat through settle',settled_step=start+6,
                physical_gain=False,forearm_advance=False,forearm_evidence={side:dict(edge_kind='hem',
                    before_fraction=0,immediate_fraction=0,settled_fraction=0,opposite_stable=True)})
            actions.append(dict(start_step=start,action_end_step=start+4,settled_step=start+6,
                decision=dict(purpose='draw_elbowward',side=side),applied_action=cmd.tolist(),measured_motion=motion,
                independent_review=review))
        boundary=6*number
        for n in range(boundary+1):
            (folder/'frames'/f'{n:06d}.jpg').write_bytes(f'five-view native camera at {n}'.encode())
        report=dict(run_id=folder.name,source_gate='carried_to_hands',target='one_wrist',
                    start_levels=dict.fromkeys(micro.SIDES,0),acknowledged_steps=boundary,
                    draw_summary=dict(minimum_draw_transitions=70,active_draw_transitions=number*4,
                                      draw_settle_transitions=number*2,draw_window_transitions=boundary))
        proof=reviewed()
        proof['views']=views
        proof.update(verified_support=True,wrist_levels=dict.fromkeys(micro.SIDES,0),garment_entry_levels=dict(branch.garment.EMPTY),
                     forearm_positions=dict(branch.forearm.EMPTY),draw_sides=list(micro.SIDES),
                     forearm_evidence={side:dict(working_robot=i,draw_axis='arm_extension',draw_sign=1,views=views,
                        retained_after_settle=True,edge_traced_on_limb=True) for i,side in enumerate(micro.SIDES)},
                     continuation_assessment=dict(basis='plateau',side='none',original_support=dict.fromkeys(micro.SIDES,'retained'),
                        same_anatomical_landmark=True,recent_trend='unchanged',no_safe_changed_path=True,
                        flat_trial_starts=[0,6*(number-1)],hazard='none',views=views,evidence='Compared the same visible arm stripe.'))
        return folder,report,source,actions,boundary,proof

    def test_possible_plateau_requires_two_measured_lines_since_gain_and_a_current_flat_edge(self):
        for change in ('none','stripe','stripe_switched','below_floor','fake_floor','same_line','gain','current_not_measured',
                       'no_known_station','one_view','moving_edge','narrowing','stale','already_reviewed'):
            with self.subTest(change=change):
                _,report,_,actions,step,_=self.plan_fixture(11 if change=='below_floor' else 12)
                current=actions[-1]
                review=current['independent_review']
                side=current['decision']['side']
                edge=review['forearm_evidence'][side]
                review['verified_support']=True
                edge.update(views=review['views'],evidence='Same blue edge at the same wrist stripe.',
                            both_pads_support=True,neck_clear=True,tension_lost=False,
                            edge_traced_on_limb=True,retained_after_settle=True)
                if change=='fake_floor': report['draw_summary']['draw_window_transitions']+=1
                if change=='same_line':
                    for row in actions:
                        row['decision']['side']=side
                        row['applied_action']=current['applied_action']
                if change=='gain': actions[-2]['independent_review']['branch_advance']=True
                if change=='current_not_measured': current['measured_motion']={'grasp_pose_base':[[.0001,0,0]]*2}
                if change=='no_known_station': edge['before_fraction']=edge['immediate_fraction']=edge['settled_fraction']=-1
                if change in ('stripe','stripe_switched'):
                    edge['before_fraction']=edge['immediate_fraction']=edge['settled_fraction']=-1
                    edge['white_stripe']=dict(ordinal=2,before='visible',immediate='visible',settled='visible',
                        views=edge['views'],same_yellow_hem_and_stripe=True,body_registered=True,other_occlusion_excluded=True,
                        gap_after_motion='unchanged',gap_after_settle='unchanged')
                    review['white_stripe_progress']={side:dict(state='unchanged',ordinal=2 if change=='stripe' else 1)}
                if change=='one_view': edge['views']=['robot_0_head']
                if change=='moving_edge': edge['settled_fraction']=.01
                if change=='narrowing': review['white_stripe_progress']={side:{'state':'narrowing','new_narrowing':True}}
                if change=='stale': report['acknowledged_steps']=step+1
                if change=='already_reviewed': report['plan_hold']={'step':step}
                self.assertEqual(branch.potential_plateau(report,actions,step),change in ('none','stripe'))

    def test_independent_plateau_needs_real_window_distinct_measured_trials_and_original(self):
        for change,outcome in [('none','plateau'),('below','unresolved'),('unearned_count','unresolved'),
                ('same_line','unresolved'),('no_travel','unresolved'),('gain','unresolved'),
                ('single_panel','unresolved'),('trace_unknown','unresolved'),('alternative','unresolved'),
                ('regression','unresolved'),('fresh_narrowing','unresolved'),('lost_gained_coverage','unresolved')]:
            with self.subTest(change):
                folder,r,s,actions,n,proof=self.plan_fixture(10 if change=='below' else 12)
                a=proof['continuation_assessment']
                if change=='unearned_count':
                    r['draw_summary']['active_draw_transitions']+=10
                if change=='same_line':
                    for row in actions:
                        row['decision']['side']='left_wrist'
                        row['applied_action']=actions[0]['applied_action']
                if change=='no_travel':
                    for row in actions:
                        row['measured_motion']={'grasp_pose_base':[[0,0,0],[0,0,0]]}
                if change=='gain': actions[-1]['independent_review']['physical_gain']=True
                if change=='fresh_narrowing':
                    actions[-1]['independent_review']['white_stripe_progress']={'right_wrist':
                        {'ordinal':1,'state':'narrowing','cumulative':True,'new_narrowing':True}}
                if change=='single_panel': a['views']=['robot_0_head']
                if change=='trace_unknown': a['same_anatomical_landmark']=False
                if change=='alternative': proof['forearm_evidence']['right_wrist']['draw_sign']=-1
                if change=='regression': a['recent_trend']='regressing'
                if change=='lost_gained_coverage': r['best_forearm_positions']=dict(left_wrist=.25,right_wrist=0)
                with patch.object(branch,'check_views',return_value=proof) as reviewer:
                    result=branch.reassess_draw_plan(folder,r,s,actions,n,'refused')
                self.assertEqual(result['outcome'],outcome)
                self.assertEqual(result['cue']['draw_sides'],[])
                self.assertTrue(reviewer.call_args.kwargs['continuation_assessment'])
                self.assertIn('original source',result['frames'][0]['roles'])
                self.assertEqual(result['frames'][0]['sha256'],s['source_frame_sha256'])
                self.assertTrue(any('current held boundary' in img['roles'] for img in result['frames']))

    def test_independent_changed_signed_path_or_ongoing_advance_can_continue_without_floor(self):
        for change,outcome in [('new','continue'),('stale','unresolved'),('advancing','continue'),
                ('ambiguous_hazard','unresolved'),('hazard','blocked'),('lost_source','unresolved')]:
            with self.subTest(change):
                folder,r,s,actions,n,p=self.plan_fixture(2)
                a=p['continuation_assessment']
                a.update(basis='changed_path',side='right_wrist',no_safe_changed_path=False)
                p['forearm_evidence']['right_wrist']['draw_sign']=-1 if change!='stale' else 1
                if change=='advancing':
                    a.update(basis='ongoing_advance',recent_trend='advancing')
                    p['forearm_evidence']['right_wrist']['draw_sign']=1
                if change=='lost_source': a['original_support']['left_wrist']='unclear'
                if 'hazard' in change:
                    a.update(basis='hazard',hazard='unsafe_clearance',no_safe_changed_path=True)
                    p['contact_issue']='unsafe' if change=='hazard' else 'occluded_lip'
                with patch.object(branch,'check_views',return_value=p):
                    result=branch.reassess_draw_plan(folder,r,s,actions,n,'proposed stop')
                self.assertEqual(result['outcome'],outcome)
                self.assertEqual(result['cue']['draw_sides'],['right_wrist'] if outcome=='continue' else [])

    def test_plan_pins_raw_images_both_landmarks_and_accepts_only_current_frame_operator_sightings(self):
        folder,r,s,actions,n,p=self.plan_fixture(12)
        # Two earned identities plus two different narrowing anchors across both wearer sides.
        for key,steps in [('best_covered_white_stripes',(1,2)),('white_stripe_tracks',(3,5))]:
            r[key]={side:dict(ordinal=1,run_id=folder.name,step=step,sha256=branch.sha256(folder/'frames'/f'{step:06d}.jpg'))
                    for side,step in zip(micro.SIDES,steps)}
        r['plan_hold']=dict(step=n,frame_sha256=branch.sha256(folder/'frames'/f'{n:06d}.jpg'),
                            operator_feedback=[dict(id='example',side='both',observation='Look under this edge.')])
        for matching in (True,False):
            if not matching: r['plan_hold']['frame_sha256']='f'*64
            with patch.object(branch,'check_views',return_value=p) as reader:
                result=branch.reassess_draw_plan(folder,r,s,actions,n,'recheck')
            panels=reader.call_args.args[1]
            self.assertEqual(len(panels),len(set(panels)))
            self.assertLessEqual(len(panels),16)
            self.assertTrue(all(folder/'frames'/f'{step:06d}.jpg' in panels for step in (0,1,2,3,5,n-2,n)))
            self.assertEqual('Look under this edge.' in reader.call_args.args[4],matching)
            self.assertEqual(result['outcome'],'unresolved')  # No evidence of retention of both prior earned stripes.
        r.pop('plan_hold')
        with patch.object(branch,'check_views') as reader:
            (practice.OUT/s['source_frame']).write_bytes(b'altered original')
            with self.assertRaisesRegex(ValueError,'receipt'): branch.reassess_draw_plan(folder,r,s,actions,n,'recheck')
            reader.assert_not_called()
        (practice.OUT/s['source_frame']).write_bytes(b'camera of original supported pose')
        def changed(*args,**kwargs):
            (folder/'frames'/f'{n:06d}.jpg').write_bytes(b'new image')
            return p
        with patch.object(branch,'check_views',side_effect=changed),self.assertRaisesRegex(ValueError,'input changed'):
            branch.reassess_draw_plan(folder,r,s,actions,n,'recheck')

    def test_special_review_retries_same_frozen_panels_without_teaching_examples_or_dispatch(self):
        folder,r,s,actions,n,p=self.plan_fixture(2)
        panels=[practice.OUT/s['source_frame'],folder/'frames'/'000000.jpg',folder/'frames'/f'{n:06d}.jpg']
        first,second=Mock(),Mock()
        first.invoke.side_effect=branch.ActorError('Codex inference timed out; no action returned')
        second.invoke.return_value={'decision':{**reviewed(),'continuation_assessment':p['continuation_assessment']}}
        with patch.object(practice,'make_actor',side_effect=[first,second]),patch.object(practice,'check_window'),patch(
                'participant.ops.atlas_visual_skills.context') as teaching:
            result=branch.check_views(folder/'plan-review',panels,'carried_to_hands','one_wrist','special review',
                                 continuation_assessment=True)
        self.assertEqual(result['review_input_sha256'],[branch.sha256(path) for path in panels])
        self.assertEqual(first.invoke.call_args,second.invoke.call_args)
        self.assertEqual(first.invoke.call_args.args[1],panels)
        self.assertIn('continuation_assessment',first.invoke.call_args.args[2]['required'])
        teaching.assert_not_called()
        regular=Mock()
        regular.invoke.return_value={'decision':reviewed()}
        with patch.object(practice,'make_actor',return_value=regular):
            branch.check_views(practice.OUT/'regular',panels,'carried_to_hands','one_wrist','ordinary review')
        self.assertNotIn('continuation_assessment',regular.invoke.call_args.args[2]['properties'])

    def test_maximal_frame_pack_keeps_all_original_trial_and_landmark_panels(self):
        folder,r,s,actions,n,p=self.plan_fixture(6)
        actions=actions[:3]
        for start,item in zip((2,12,22),actions):
            item.update(start_step=start,action_end_step=start+4,settled_step=start+6)
            item['independent_review']['settled_step']=start+6
        for key,steps in [('best_covered_white_stripes',(1,3)),('white_stripe_tracks',(4,5))]:
            r[key]={side:dict(ordinal=1,run_id=folder.name,step=step,sha256=branch.sha256(folder/'frames'/f'{step:06d}.jpg'))
                    for side,step in zip(micro.SIDES,steps)}
        with patch.object(branch,'check_views',return_value=p) as reader:
            result=branch.reassess_draw_plan(folder,r,s,actions,n,'single held boundary')
        self.assertEqual(len(result['frames']),16)
        self.assertEqual(set(reader.call_args.args[1]),{practice.OUT/s['source_frame'],
            *(folder/'frames'/f'{step:06d}.jpg' for step in (0,1,3,4,5,2,6,8,12,16,18,22,26,28,n))})

    def test_wrong_sleeve_untraced_hem_and_one_view_cannot_earn_partial(self):
        actor=Mock()
        base=reviewed(3,3)
        with patch.object(practice,'make_actor',return_value=actor):
            for invalid in [dict(correct_sleeve=False),dict(two_lips=False),dict(views=['overview']),
                            dict(retained_after_settle=False),dict(tip_between_lips=False,encircles_wrist=False,
                                                                  fingertip_contacts_rim=False)]:
                actor.invoke.return_value=dict(decision={**base,'left_wrist':{**base['left_wrist'],**invalid}})
                r=branch.check_views(Path('/tmp'),[],'carried_to_hands','one_wrist','')
                self.assertEqual(r['wrist_levels'],dict(left_wrist=0,right_wrist=3))
            actor.invoke.return_value=dict(decision={**base,'left_wrist':{**base['left_wrist'],'opening':'B'}})
            r=branch.check_views(Path('/tmp'),[],'one_wrist','both_wrists','')
            self.assertEqual(r['wrist_levels'],dict(left_wrist=0,right_wrist=0))

    def test_review_retries_only_its_owned_proxy_start_once_in_a_new_directory(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name)/'independent-000006'
        images=[folder.parent/'before.jpg',folder.parent/'settled.jpg']
        for path in images:
            path.write_bytes(path.name.encode())
        timeout=subprocess.TimeoutExpired(['docker','start','phyrc-actor-0123456789abcdef-egress'],30)
        actor=Mock()
        actor.invoke.return_value={'decision':reviewed()}
        with patch.object(practice,'make_actor',side_effect=[timeout,actor]) as start:
            proof=branch.check_views(folder,images,'carried_to_hands','one_wrist','')
            self.assertEqual([c.args[0] for c in start.call_args_list],[folder,folder.with_name(folder.name+'-retry-01')])
            self.assertEqual(proof['reviewer_start_retries'],1)
            actor.invoke.assert_called_once()
            self.assertEqual(actor.invoke.call_args.args[1],images)
            actor.close.assert_called_once()
        with patch.object(practice,'make_actor',side_effect=timeout) as start:
            with self.assertRaises(subprocess.TimeoutExpired):
                branch.check_views(folder,images,'carried_to_hands','one_wrist','')
            self.assertEqual(start.call_count,2)
        unrelated=subprocess.TimeoutExpired(['docker','start','another-owned-resource'],30)
        with patch.object(practice,'make_actor',side_effect=unrelated) as start:
            with self.assertRaises(subprocess.TimeoutExpired):
                branch.check_views(folder,images,'carried_to_hands','one_wrist','')
            start.assert_called_once()
        actor=Mock()
        actor.invoke.side_effect=timeout
        with patch.object(practice,'make_actor',return_value=actor) as start:
            with self.assertRaises(subprocess.TimeoutExpired):
                branch.check_views(folder,images,'carried_to_hands','one_wrist','')
            start.assert_called_once()
            actor.close.assert_called_once()

    def test_inference_retry_reuses_frozen_prompt_schema_and_pixel_hashes_and_never_replays_an_action(self):
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)/'branch-review-000016'
            panels=[Path(tmp)/f'{step:06d}.jpg' for step in (10,14,16)]
            for panel in panels:
                panel.write_bytes(panel.name.encode())
            timeout=branch.ActorError('Codex inference timed out; no action returned')
            for outcome in ('success','double_timeout','changed_frame','invalid','drain','drain_during_retry'):
                with self.subTest(outcome=outcome):
                    first,second=Mock(),Mock()
                    def fail(*args):
                        if outcome=='changed_frame':
                            panels[0].write_bytes(b'changed since first call')
                        raise branch.ActorError('invalid response JSON') if outcome=='invalid' else timeout
                    first.invoke.side_effect=fail
                    second.invoke.return_value={'decision':reviewed()}
                    if outcome=='double_timeout':
                        second.invoke.side_effect=timeout
                    stopped=practice.WindowClosed('operator drain')
                    with patch.object(practice,'make_actor',side_effect=[first,second]) as setup,patch.object(practice,'check_window',
                            side_effect=[stopped] if outcome=='drain' else [None,stopped] if outcome=='drain_during_retry' else [None,None]):
                        if outcome=='success':
                            proof=branch.check_views(folder,panels,'carried_to_hands','one_wrist','')
                            self.assertEqual(proof['reviewer_inference_retries'],1)
                            self.assertEqual(proof['review_input_sha256'],[sources.sha256(p) for p in panels])
                        else:
                            error=(practice.WindowClosed if outcome.startswith('drain') else
                                   ValueError if outcome=='changed_frame' else branch.ActorError)
                            with self.assertRaises(error):
                                branch.check_views(folder,panels,'carried_to_hands','one_wrist','')
                        first.close.assert_called_once()
                        if outcome in ('success','double_timeout','drain_during_retry'):
                            self.assertEqual(setup.call_args_list[-1].args[0],folder.with_name(folder.name+'-inference-retry-01'))
                            self.assertEqual(second.invoke.call_args,first.invoke.call_args)
                            second.close.assert_called_once()
                        else:
                            self.assertEqual(setup.call_count,1)
                        self.assertLessEqual(setup.call_count,2)
                    panels[0].write_bytes(panels[0].name.encode())

    def test_partial_improves_monotonically_only_with_visible_physical_gain(self):
        report=dict(target='one_wrist',source_gate='carried_to_hands',start_levels=dict(left_wrist=1,right_wrist=0))
        action=np.zeros((2,9)); action[0,4]=.10
        displacement={'grasp_pose_base':[[.001,0,0],[0,0,0]]}
        def check(levels,action=action):
            r=dict(reviewed(),wrist_levels=levels,verified_support=True)
            with patch.object(branch,'check_views',return_value=r):
                return branch.interval(Path('/tmp'),{},report,dict(prediction='advance from actual cuff contact'),
                                       1,2,4,action,displacement)
        self.assertFalse(check(dict(left_wrist=0,right_wrist=2))['branch_advance'])
        self.assertFalse(check(dict(left_wrist=1,right_wrist=0))['branch_advance'])
        self.assertFalse(check(dict(left_wrist=2,right_wrist=0),action*0)['branch_advance'])
        gain=check(dict(left_wrist=2,right_wrist=0))
        self.assertTrue(gain['branch_advance'])
        self.assertEqual((gain['earned_gate'],gain['verdict']),('carried_to_hands','uncertain'))
        self.assertEqual(check(dict(left_wrist=1,right_wrist=3))['earned_gate'],'one_wrist')

    def test_final_requires_complete_sustained_component_review_without_unneeded_motion(self):
        from participant.ops import atlas_gate_practice as gates
        levels=dict.fromkeys(micro.SIDES,3)
        rep=dict(target=gates.DRESSED,source_gate='both_shoulders',start_levels=levels)
        for verdict in ('uncertain','retained'):
            check=dict(reviewed(3,3),verified_support=True,wrist_levels=levels,physical_gain=False)
            with patch.object(branch,'check_views',return_value=check) as reviewed_frames,patch.object(
                    gates,'dressed_review',return_value=dict(verdict=verdict)) as final_check:
                out=branch.interval(Path('/tmp/branch-final'),{},rep,dict(prediction='hold both cuffs and neckline'),
                                    1,3,13,np.zeros((2,9)),{})
                self.assertEqual(out['branch_advance'],verdict=='retained')
                self.assertEqual([int(f.stem) for f in reviewed_frames.call_args.args[1]], [1,*range(3,14)])
                self.assertEqual(final_check.call_args.args[1:],(1,3,13,.5))

    def test_source_identity_cannot_be_overwritten_by_second_lane(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/'end-source.json'
            self.assertEqual(sources.put_new(p,{'step':7}),p)
            self.assertEqual(sources.put_new(p,{'step':7}),p)
            with self.assertRaisesRegex(ValueError,'different'):
                sources.put_new(p,{'step':8})

    def test_same_source_retries_use_only_closed_hash_verified_observations_and_a_changed_reveal(self):
        with TemporaryDirectory() as tmp,patch.object(practice,'OUT',Path(tmp)):
            def store(run,sha,*,closed=True,corrupt=False):
                d=Path(tmp)/'atlas-continuations'/run
                d.mkdir(parents=True)
                applied=np.zeros((2,9)); applied[1,3]=.02
                review=dict(settled_step=6,evidence='small left lift left far cuff lip hidden',
                            views=['overview','robot_1_head'],contact_issue='occluded_lip',
                            wrist_levels=dict.fromkeys(micro.SIDES,0),physical_gain=False)
                item=dict(applied_action=applied.tolist(),start_step=3,action_end_step=4,settled_step=6,
                          decision=dict(purpose='recover',side='left_wrist'),independent_review=review)
                a=d/'actions.json'
                practice.write(a,[{'held_without_motion':'rejected'},item])
                practice.write(d/'report.json',dict(branch_source=True,run_id=run,finished_utc='2026' if closed else None,
                    source_identity_sha256=sha,capture_qc=True,acknowledged_steps=6,method='slacken_then_insert',
                    actions_sha256='invalid' if corrupt else sources.sha256(a)))
            store('atlas-demo0034-a01','same')
            store('atlas-demo0033-a03','different')
            store('atlas-demo0035-a01','same',closed=False)
            store('atlas-demo0036-a01','same',corrupt=True)
            h=branch.prior_trials('same','next')
            self.assertEqual([r['run'] for r in h],['atlas-demo0034-a01'])
            e=h[0]['tests']
            self.assertEqual(e[0]['movement'],[dict(robot=1,axis='lift',amount=.02)])
            cue=dict(contact_issue='occluded_lip',safe_next_sides=[],wrist_levels=dict.fromkeys(micro.SIDES,0))
            action=np.zeros((2,9)); action[1,3]=.02
            d=dict(purpose='recover',side='left_wrist')
            with self.assertRaisesRegex(ValueError,'same working pad'):
                branch.forbid_repeated_reveal(action,d,cue,e)
            action[1,3]=-.02
            branch.forbid_repeated_reveal(action,d,cue,e)
            action[1,3]=.05
            branch.forbid_repeated_reveal(action,d,cue,e)
            action[1,3]=0;action[1,4]=-.04
            branch.forbid_repeated_reveal(action,d,cue,e)

    def test_handoff_requires_independent_cold_pose_and_sustained_same_contact(self):
        pose=dict(base_pose_world=[[0,0,0,1,0,0,0]]*2,grasp_pose_base=[[0,0,0,1,0,0,0]]*2,
                  gripper_close_command=[True,True],simulation_time_s=0.)
        class Cold:
            observation_step=0
            def dispatch(self,tool,args):
                assert tool=='act' and not np.any(args['action'])
                self.observation_step+=args['steps']
                return dict(active=True,observation=dict(pose,simulation_time_s=self.observation_step*.05))
        @contextmanager
        def reset(*args,**kwargs):
            yield Cold(),pose
        for allowed,stage,stripe_ok in ((False,'carried_to_hands',None),(True,'carried_to_hands',None),
                (True,'full_dressing_visual',None),(False,'carried_to_hands',False),(True,'carried_to_hands',True)):
            with self.subTest(allowed=allowed,stage=stage,stripe_ok=stripe_ok), TemporaryDirectory() as tmp:
                out=Path(tmp)
                folder=out/'atlas-continuations/atlas-demo0033-a01'
                source_file=out/'atlas-branches/sources/26-prefix-239.json'
                sources.put_new(source_file,{'origin':True})
                key='branch-end-000003'
                slot=folder/'rollout/checkpoints'/key/('slot_'+key+'.npz')
                slot.parent.mkdir(parents=True)
                slot.write_bytes(b'test slot')
                receipt=dict(key=key,source_group=sources.ORIGIN,observation_step=3,
                             slot_path='/output/'+slot.relative_to(out).as_posix(),slot_sha256=sources.sha256(slot))
                practice.write(slot.parent/'receipt.json',receipt)
                (folder/'frames').mkdir()
                (folder/'frames/000003.jpg').write_bytes(b'capture')
                for name in ('policy.hdf5','audit.hdf5'):
                    (folder/'rollout'/name).write_bytes(name.encode())
                practice.write(folder/'rollout/validation.json',dict(quality_passed=True,validated_transitions=3,
                    sha256={n:sources.sha256(folder/'rollout'/n) for n in ('policy.hdf5','audit.hdf5')}))
                levels=dict.fromkeys(micro.SIDES,3) if stage=='full_dressing_visual' else {'left_wrist':0,'right_wrist':1}
                r=dict(acquired_checkpoint=receipt,acquired_public_pose=pose,last_review=dict(
                       earned_gate=stage,wrist_levels=levels))
                p=dict(verified_support=True,target_attained=True,wrist_levels=levels if allowed else dict.fromkeys(micro.SIDES,0))
                if stripe_ok is not None:
                    shown=folder/'frames/000001.jpg'
                    shown.write_bytes(b'white stripe formerly visible before draw')
                    landmarks={'left_wrist':dict(ordinal=2,run_id=folder.name,step=1,sha256=sources.sha256(shown))}
                    r['last_review']['covered_white_stripes']=landmarks
                    cams=['robot_0_head','robot_0_wrist']
                    p.update(views=cams,wrist_levels=levels,forearm_evidence={'left_wrist':dict(views=cams,
                        evidence='same anatomical second stripe covered through both views at every readback',
                        edge_kind='hem',edge_traced_on_limb=True,retained_after_settle=True,white_stripe=dict(
                        views=cams,same_yellow_hem_and_stripe=True,body_registered=True,other_occlusion_excluded=True,
                        reference_ordinal=2 if stripe_ok else 1,reference_covered_in_all_panels=True))})
                with (patch.object(practice,'OUT',out),patch.object(practice,'simulation',side_effect=reset),
                      patch.object(practice,'check_window'),patch.object(practice,'panel',side_effect=
                      lambda d,n,*_: (d/n).write_bytes(n.encode())),patch.object(branch,'check_views',return_value=p),
                      patch.object(branch,'verify_checkpoint',return_value=receipt),patch.object(sources,'verify_checkpoint',return_value=receipt)):
                    branch.verify_end(folder,r,dict(source_group=sources.ORIGIN),source_file,'left')
                    self.assertEqual(bool(r.get('verified_end_source')),allowed)
                    if allowed:
                        f=out/r['verified_end_source']
                        data=sources.read_source(f)
                        self.assertEqual(data['wrist_levels'],levels)
                        if stripe_ok:
                            self.assertEqual(data['covered_white_stripes'],landmarks)
                            changed=shown.read_bytes()
                            shown.write_bytes(b'unrelated nearby white stripe')
                            with self.assertRaisesRegex(ValueError,'native boundary'):
                                sources.read_source(f)
                            shown.write_bytes(changed)
                        practice.write(f,dict(data,garment_entry_levels={'left_wrist':2,'right_wrist':0}))
                        with self.assertRaisesRegex(ValueError,'independent'):
                            sources.read_source(f)
                        practice.write(f,data)
                        if stage=='full_dressing_visual':
                            self.assertEqual(r['end_validation']['neutral_steps'],10)
                            self.assertEqual(len(r['end_validation']['frames_sha256']),12)
                            self.assertEqual(len(list((folder/'end-validation').glob('hold-??.jpg'))),9)
                        (folder/'end-validation/settled.jpg').write_bytes(b'different')
                        with self.assertRaisesRegex(ValueError,'independent'):
                            sources.read_source(f)
                    else:
                        self.assertEqual(r['status'],'unconfirmed_end')
                        self.assertFalse((folder/'end-source.json').exists())
