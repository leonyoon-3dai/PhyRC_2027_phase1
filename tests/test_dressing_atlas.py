import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from participant.collection.atlas import Progress, SITES, STALL_SECONDS, blinded_probe
from participant.ops import atlas_recorded_terminal, atlas_visual_feedback, dressing_atlas as atlas
from participant.ops.dressing_atlas import continuation_notice, phase, fresh, successor, drain_run, sync_media, migrate_pair
from tools.segment_review import journal


def view(stage, covered=(), cameras=()):
    return dict(milestone=stage, covered=covered, views=cameras, evidence='관측됨')


class ModelDefaultTests(unittest.TestCase):
    def test_clean_server_launch_uses_astra63_ultra_for_fresh_and_restored_runs(self):
        for restored in (False, True):
            with self.subTest(restored=restored), TemporaryDirectory() as temporary:
                out = Path(temporary)
                row = fresh('left', 107, 9, 'next_gate')
                self.assertEqual((row['model'], row['effort']), ('gpt-6.3-astra', 'ultra'))
                self.assertEqual((row['review_model'], row['review_effort']), ('gpt-6.3-astra', 'ultra'))
                if restored:
                    row.update(start_mode='checkpoint', branch_source='source.json', source_run='atlas-demo0103-a01',
                               source_checkpoint_step=200, continuation_method='test',
                               model='gpt-6.2-astra', review_model='gpt-6.2-astra')
                with (patch.object(atlas, 'OUT', out), patch.object(atlas, 'ATLAS', out / 'atlas'),
                      patch.dict(atlas.os.environ, {'PATH': '/usr/bin'}, clear=True),
                      patch.object(atlas.subprocess, 'Popen') as popen):
                    atlas.launch(row, [], 'test-gpu')
                command = popen.call_args.args[0]
                model_flag = '--action-model' if restored else '--model'
                self.assertEqual(command[command.index(model_flag) + 1], 'gpt-6.3-astra')
                if restored:
                    self.assertEqual(popen.call_args.kwargs['env']['PHYRC_ATLAS_REVIEW_MODEL'], 'gpt-6.3-astra')
                else:
                    self.assertEqual(command[command.index('--effort') + 1], 'ultra')
                self.assertEqual((row['model'], row['effort']), ('gpt-6.3-astra', 'ultra'))
                self.assertEqual((row['review_model'], row['review_effort']), ('gpt-6.3-astra', 'ultra'))


class LiveCrownFeedbackTests(unittest.TestCase):
    def test_feedback_cli_records_coordinated_hem_while_running(self):
        for phase in (atlas.branches.BLUE_HEM_REGRASP_PHASE,atlas.branches.LEFT_FRONT_REGRASP_PHASE,
                      atlas.branches.FIXED_BASE_BLUE_HEM_PROBE_PHASE,atlas.branches.BLUE_HEM_VIEW_CLEARANCE_PHASE,
                      atlas.branches.REAR_ORBIT_PHASE):
            with self.subTest(phase=phase), TemporaryDirectory() as temporary:
                out = Path(temporary)
                rid = 'atlas-demo0107-a01'
                ledger = out/'atlas'/'campaign.json'
                report = out/'atlas-continuations'/rid/'report.json'
                frame = report.parent/'frames'/'000024.jpg'
                ledger.parent.mkdir()
                frame.parent.mkdir(parents=True)
                frame.write_bytes(b'current acknowledged frame')
                atlas.write(ledger, {'lanes': [dict(lane='left',run_id=rid,start_mode='checkpoint',r0_crown_lead=True)]})
                atlas.write(report, dict(status='running',activity='executing_action',acknowledged_steps=24,
                                         source_guidance_phase=phase,
                                         source_continuous_r0_retract=phase==atlas.branches.REAR_ORBIT_PHASE))
                with (patch.object(atlas,'OUT',out),patch.object(atlas,'LEDGER',ledger),
                      patch.object(atlas,'ATLAS',ledger.parent),patch.object(atlas,'LIVE',out/'live'),
                      patch.object(atlas,'alive',return_value=True),patch.object(atlas_visual_feedback,'record') as record,
                      patch('sys.argv',['dressing_atlas','--feedback','left','파란 주름 위쪽 간격을 확인'])):
                    atlas.main()
                record.assert_called_once_with(out,rid,24,'suffix','파란 주름 위쪽 간격을 확인',
                                               expected_frame_sha256=atlas.sha256(frame))

    def test_feedback_cli_records_on_exact_active_hold(self):
        with TemporaryDirectory() as temporary:
            out = Path(temporary)
            rid = 'atlas-demo0081-a01'
            ledger = out/'atlas'/'campaign.json'
            report = out/'atlas-continuations'/rid/'report.json'
            ledger.parent.mkdir()
            report.parent.mkdir(parents=True)
            atlas.write(ledger, {'lanes': [dict(lane='left', run_id=rid, start_mode='checkpoint', r0_crown_lead=True)]})
            atlas.write(report, dict(activity='waiting_plan_review', acknowledged_steps=12,
                                     plan_hold=dict(status='waiting', step=12, frame_sha256='a'*64)))
            with (patch.object(atlas, 'OUT', out), patch.object(atlas, 'LEDGER', ledger),
                  patch.object(atlas, 'ATLAS', ledger.parent), patch.object(atlas, 'LIVE', out/'live'),
                  patch.object(atlas, 'alive', return_value=True),
                  patch.object(atlas_visual_feedback, 'record') as record,
                  patch('sys.argv', ['dressing_atlas','--feedback','left','조금 더 위로 이동'])):
                atlas.main()
            record.assert_called_once_with(out, rid, 12, 'suffix', '조금 더 위로 이동', expected_frame_sha256='a'*64)


class ApproachRestartTests(unittest.TestCase):
    def test_stage_approach_profiles_from_original_donors_after_zero_motion(self):
        from participant.ops import atlas_branch_source

        for target, profile in atlas.branches.APPROACH_PROFILES.items():
            with self.subTest(target=target), TemporaryDirectory() as temporary:
                out=Path(temporary)
                lane,previous,donor,flag=(profile[key] for key in ('lane','previous','donor','flag'))
                previous_demo=int(previous.removeprefix('atlas-demo').split('-')[0])
                branch_round=(previous_demo-atlas.groups.FIRST_PAIR)//2+1
                old_path=f'atlas-branches/continuity/{donor}-for-{previous.removeprefix("atlas-demo")}.json'
                new_path=f'atlas-branches/continuity/{donor}-for-{target.removeprefix("atlas-demo")}.json'
                (out/old_path).parent.mkdir(parents=True)
                shared_source=dict(branch_lane=lane, source_run=donor, source_step=4, slot_observation_step=4,
                                   source_gate='both_elbows', kind='recorded_terminal', terminal_record='record',
                                   slot_sha256='a'*64, slot_path='slot', slot_receipt_sha256='b'*64,
                                   source_frame_sha256='c'*64, anchor_robot=0, r0_crown_continue=True,
                                   r0_approach_and_lower=True)
                atlas.write(out/old_path,dict(shared_source,target_run=previous))
                atlas.write(out/new_path,dict(shared_source,target_run=target))
                old_hash=atlas.sha256(out/old_path)
                row=dict(fresh(lane,previous_demo,9,'next_gate'), status='waiting_peer', branch_round=branch_round,
                         step=0,qc=False,reason='planned_shutdown',r0_approach_and_lower=True,
                         branch_source=old_path,source_identity_sha256=old_hash,source_run=donor,
                         source_checkpoint_step=4,source_slot_sha256=shared_source['slot_sha256'])
                folder=out/'atlas-continuations'/previous
                folder.mkdir(parents=True)
                actions=folder/'actions.json'
                atlas.write(actions,[dict(start_step=0,held_without_motion='retained fold')])
                report=dict(run_id=previous,branch_lane=lane,status='stopped_by_window',activity='closed',
                            reason='campaign_drain_requested',finished_utc='later',acknowledged_steps=0,
                            capture_qc=False,r0_approach_and_lower=True,parent_source=old_path,
                            parent_source_sha256=old_hash,source_identity_sha256=old_hash,decision_count=1,
                            source_run=donor,source_step=4,source_slot_sha256=shared_source['slot_sha256'])
                def store_report():
                    atlas.write(folder/'report.json',dict(report,actions_sha256=atlas.sha256(actions)))
                store_report()
                data=dict(completed=[dict(run_id=donor,lane=lane,status='closed',step=4,qc=True,
                                          terminal_slot=dict(saved=True,step=4,sha256=shared_source['slot_sha256'])),
                                     dict(row,status='closed')])
                request=dict(after_run=previous, run_id=target, source=new_path, r0_crown_lead=True,
                             r0_crown_continue=True,r0_approach_and_lower=True,**{flag:True})
                with patch.object(atlas,'OUT',out),patch.object(atlas_branch_source,'read_source',atlas.read):
                    result=atlas.stage_independent_lane(data,row,request)
                    self.assertEqual((result['run_id'],result['parent_run_id'],result['source_run'],
                                      result['source_checkpoint_step']),(target,previous,donor,4))
                    self.assertTrue(result[flag])
                    self.assertEqual(result['model'],result['review_model'])
                    with self.assertRaisesRegex(ValueError,'exact lane and motion profile'):
                        atlas.stage_independent_lane(data,row,dict(request,**{flag:False}))
                    atlas.write(actions,[dict(start_step=0,held_without_motion='retained fold',applied_action=[])])
                    store_report()
                    with self.assertRaisesRegex(ValueError,'zero-motion evidence'):
                        atlas.stage_independent_lane(data,row,request)

    def test_resumed_review_preserves_display_and_source_local_counters(self):
        from participant.ops import atlas_branch_source

        for target, offset in (('atlas-demo0095-a02',8),('atlas-demo0096-a02',44),
                               ('atlas-demo0097-a02',336),('atlas-demo0098-a02',366),
                               ('atlas-demo0101-a02',80),('atlas-demo0102-a02',82)):
            with self.subTest(target=target), TemporaryDirectory() as temporary:
                lane,previous=atlas.branches.SAME_DEMO_REVIEW_RESUMES[target]
                demo=int(previous.removeprefix('atlas-demo').split('-')[0])
                branch_round=(demo-atlas.groups.FIRST_PAIR)//2+1
                fixed_base=target in atlas.branches.FIXED_BASE_RESUMES
                orbit_view=target in atlas.branches.R1_ORBIT_VIEW_RESUMES
                phase=(atlas.branches.FIXED_BASE_REAR_ARM_PHASE if fixed_base else
                       atlas.branches.REAR_ORBIT_PHASE if orbit_view else 'r0_turn_arm_toward_rear')
                out=Path(temporary)
                relative=f'atlas-branches/continuity/{previous}-for-{target.removeprefix("atlas-demo")}.json'
                (out/relative).parent.mkdir(parents=True)
                source=dict(source_run=previous,source_step=offset,slot_observation_step=offset,kind='recorded_terminal',
                            source_gate='both_elbows',target_run=target,branch_lane=lane,anchor_robot=0,
                            slot_sha256='a'*64,terminal_record='terminal',r0_crown_continue=True,
                            r0_approach_and_lower=True,r0_autonomous_review=True,display_step_offset=offset,
                            source_guidance_phase=phase)
                if orbit_view:
                    source['source_r1_orbit_view']=True
                atlas.write(out/relative,source)
                row=dict(fresh(lane,demo,9,'next_gate'),status='waiting_peer',branch_round=branch_round,step=offset,qc=True,
                         display_id=atlas.groups.identify(dict(lane=lane,demo=demo))['display_id'],
                         continuation_method='protect_seated_side',
                         terminal_slot=dict(saved=True,step=offset,sha256='a'*64))
                data=dict(completed=[dict(row,status='closed')])
                request=dict(after_run=previous,run_id=target,source=relative,r0_crown_lead=True,
                             r0_crown_continue=True,r0_approach_and_lower=True,r0_autonomous_review=True)
                with patch.object(atlas,'OUT',out),patch.object(atlas_branch_source,'read_source',atlas.read), \
                     patch.object(atlas,'media',return_value=(None,None)):
                    staged=atlas.stage_independent_lane(data,row,request)
                    projected=atlas.project_continuation(staged)
                    self.assertEqual((projected['run_id'],projected['display_id']),(target,row['display_id']))
                    self.assertEqual((projected['step'],projected['display_step'],projected['next_review_display_step']),
                                     (0,offset,(offset//40+1)*40))
                    self.assertEqual(projected['source_guidance_phase'],phase)
                    with self.assertRaisesRegex(ValueError,'supported G5 approach profile'):
                        atlas.stage_independent_lane(data,row,dict(request,r0_autonomous_review=False))
                    atlas.write(out/relative,dict(source,display_step_offset=offset+1))
                    with self.assertRaisesRegex(ValueError,'exact validated physical terminal'):
                        atlas.stage_independent_lane(data,row,request)
                    if fixed_base:
                        atlas.write(out/relative,dict(source,source_guidance_phase='r0_clockwise_rear_orbit'))
                        with self.assertRaisesRegex(ValueError,'approved fixed-base arm phase'):
                            atlas.stage_independent_lane(data,row,request)
                    if orbit_view:
                        self.assertTrue(projected['source_r1_orbit_view'])
                        atlas.write(out/relative,dict(source,source_r1_orbit_view=False))
                        with self.assertRaisesRegex(ValueError,'approved R1 view and rear-orbit profile'):
                            atlas.stage_independent_lane(data,row,request)

    def test_guided_motion_restores_exact_donor_after_current_lane_closes(self):
        from participant.ops import atlas_branch_source

        for target, profile in atlas.branches.AUTONOMOUS_GUIDANCE_STARTS.items():
            if profile.get('operator_r0_lower'):
                continue
            with self.subTest(target=target), TemporaryDirectory() as temporary:
                out=Path(temporary)
                lane, previous, donor=(profile[key] for key in ('lane','previous','donor'))
                previous_demo=int(previous.removeprefix('atlas-demo').split('-')[0])
                branch_round=(previous_demo-atlas.groups.FIRST_PAIR)//2+1
                reused='reused_run' in profile
                periodic=profile.get('periodic_source',False)
                reconstructed=profile.get('reconstructed_source',False)
                pre_physics_retry=profile.get('pre_physics_retry',False)
                zero_motion_retry=profile.get('zero_motion_retry',False)
                zero_motion_terminal=profile.get('zero_motion_terminal',False)
                zero_motion_predecessor=profile.get('zero_motion_predecessor',False)
                same_terminal=not (periodic or reconstructed) and donor==previous
                final_step=0 if zero_motion_retry or zero_motion_predecessor else profile['step'] if same_terminal else (
                    160 if periodic and donor!=previous else max(220,profile['step']+16))
                final_step=profile.get('previous_terminal_step',final_step)
                normal_terminal_retry=pre_physics_retry and not reconstructed
                if normal_terminal_retry:
                    final_step=profile['step']
                source_hash=profile.get('slot_sha256','b'*64)
                old_slot=dict(saved=True,step=final_step,
                              sha256=profile.get('previous_terminal_sha256',
                                                 source_hash if same_terminal or normal_terminal_retry else 'a'*64))
                row=dict(fresh(lane,previous_demo,9,'next_gate',int(previous.rsplit('a',1)[-1])),
                         status='waiting_peer',branch_round=branch_round,
                         step=final_step,qc=not (zero_motion_retry or zero_motion_terminal or zero_motion_predecessor),
                         terminal_slot=old_slot,r0_autonomous_review=True)
                if profile.get('retry'):
                    row.update(source_run=donor,source_checkpoint_step=profile['step'],source_slot_sha256=source_hash,
                               continuation_method='trace_cuff_edge')
                if profile.get('r1_gripper_view_right') and not profile.get('r1_gripper_view_right_continuation'):
                    row.update(source_run=donor,source_checkpoint_step=profile['step'],source_slot_sha256=source_hash)
                terminal_path=out/'atlas-continuations'/previous/'terminal-slot.json'
                terminal_path.parent.mkdir(parents=True)
                if pre_physics_retry:
                    original_profiles = (atlas.branches.R1_CLOSE_APPROACH_SOURCES if profile.get('close_approach_startup_predecessor')
                                         else atlas.branches.R1_GRIPPER_AXIS_BACKAWAY_SOURCES)
                    original_path=original_profiles[previous]['path']
                    row.update(step=0,qc=False,physical_started=False,start_only_observation=False,
                               terminal_slot=None,branch_source=original_path,source_identity_sha256='a'*64,
                               reason='technical_interruption')
                else:
                    atlas.write(terminal_path,old_slot)
                if 'previous_feedback_note_id' in profile:
                    prior_report = dict(run_id=previous,status='operator_feedback',source_run=donor,
                                        source_step=profile['step'],source_slot_sha256=source_hash,
                                        operator_plan_feedback=dict(id=profile['previous_feedback_note_id']))
                    atlas.write(terminal_path.with_name('report.json'),prior_report)
                if 'previous_closure_reason' in profile:
                    atlas.write(terminal_path.with_name('report.json'),dict(
                        run_id=previous,branch_lane=lane,activity='closed',source_run=donor,
                        source_step=profile['step'],source_slot_sha256=source_hash,
                        closure_reason=profile['previous_closure_reason'],
                        closure_evidence=profile['previous_closure_evidence']))
                if zero_motion_retry:
                    original=atlas.branches.R1_CONTINUED_CLOCKWISE_YAW_SOURCES[previous]['path']
                    original_path=out/original
                    original_path.parent.mkdir(parents=True)
                    atlas.write(original_path,dict(target_run=previous))
                    identity=atlas.sha256(original_path)
                    actions_path=terminal_path.with_name('actions.json')
                    atlas.write(actions_path,[])
                    row.update(branch_source=original,source_identity_sha256=identity,
                               physical_started=True,start_only_observation=False,reason='technical_interruption')
                    atlas.write(terminal_path.with_name('report.json'),dict(
                        schema='phyrc-atlas-paired-branch-v1',run_id=previous,branch_lane=lane,activity='closed',
                        finished_utc=atlas.stamp(),status='error',
                        error='TypeError: list indices must be integers or slices, not tuple',
                        physical_started=True,capture_qc=False,acknowledged_steps=0,decision_count=0,
                        source_r1_clockwise_yaw_continue=True,source_check=dict(anchor_retained=True),
                        parent_source=original,parent_source_sha256=identity,source_identity_sha256=identity,
                        source_run=donor,source_step=profile['step'],source_slot_sha256=source_hash,
                        actions_sha256=atlas.sha256(actions_path)))
                step=profile['step']
                source=dict(source_run=donor,source_step=step,slot_observation_step=profile.get('slot_observation_step',step),kind='recorded_terminal',
                            source_gate='both_elbows',target_run=target,branch_lane=lane,anchor_robot=0,
                            slot_sha256=source_hash,r0_crown_continue=True,r0_approach_and_lower=True,
                            r0_autonomous_review=True,display_step_offset=0,periodic_source=periodic,
                            source_guidance_phase=profile['phase'])
                if 'source_fixed_base_first_axis' in profile:
                    source['source_fixed_base_first_axis']=profile['source_fixed_base_first_axis']
                if 'source_base_yaw_first_sign' in profile:
                    source['source_base_yaw_first_sign']=profile['source_base_yaw_first_sign']
                if 'source_base_yaw_command_magnitude' in profile:
                    source['source_base_yaw_command_magnitude']=profile['source_base_yaw_command_magnitude']
                if 'source_display_step' in profile:
                    source['source_display_step']=profile['source_display_step']
                if profile.get('initial_r0_lower'):
                    source['source_initial_r0_lower']=True
                if profile.get('continuous_r0_lower'):
                    source['source_continuous_r0_lower']=True
                if profile.get('continuous_r0_retract'):
                    source['source_continuous_r0_retract']=True
                if profile.get('reconstruct_r0_lower'):
                    source['source_reconstruct_r0_lower']=True
                if profile.get('orbit_dress_over_head'):
                    source['source_orbit_dress_over_head']=True
                if profile.get('straight_rear'):
                    source['source_straight_rear']=True
                if profile.get('straight_rear_track_line'):
                    source.update(source_straight_rear_track_line=True,
                                  source_straight_rear_axis_reference=atlas.branches.R0_STRAIGHT_REAR_AXIS_REFERENCE)
                if 'straight_rear_speed_scale' in profile:
                    source['source_straight_rear_speed_scale']=profile['straight_rear_speed_scale']
                if profile.get('r1_blue_sleeve_side_view'):
                    source['source_r1_blue_sleeve_side_view']=True
                if profile.get('r1_outward_view_only'):
                    source['source_r1_outward_view_only']=True
                if profile.get('r1_outward_until_feedback'):
                    source['source_r1_outward_until_feedback']=True
                if profile.get('r1_forward_line'):
                    source['source_r1_forward_line']=True
                if profile.get('r1_clockwise_yaw'):
                    source['source_r1_clockwise_yaw']=True
                if profile.get('r1_clockwise_yaw_continue'):
                    source['source_r1_clockwise_yaw_continue']=True
                if profile.get('r1_slow_clockwise_yaw'):
                    source['source_r1_slow_clockwise_yaw']=True
                if profile.get('r1_gripper_forward'):
                    source['source_r1_gripper_forward']=True
                if profile.get('r1_vertical_yellow_grasp'):
                    source['source_r1_vertical_yellow_grasp']=True
                if profile.get('r1_straight_cloth_grasp'):
                    source['source_r1_straight_cloth_grasp']=True
                if profile.get('r1_grasp_at_pose'):
                    source['source_r1_grasp_at_pose']=True
                for flag in ('r1_operator_extend_and_grasp','r1_operator_yaw_and_grasp'):
                    if profile.get(flag):
                        source['source_'+flag]=True
                if profile.get('r1_continuous_arm_extension'):
                    source['source_r1_continuous_arm_extension']=True
                if zero_motion_terminal:
                    source.update(zero_motion=True,source_capture_qc=False)
                yaw_clearance_predecessor=profile.get('face_wearer_clearance_predecessor',False)
                if (zero_motion_predecessor and not yaw_clearance_predecessor
                        and not profile.get('frontal_face_import_predecessor') and not profile.get('r0_retract_startup_retry')
                        and not profile.get('r1_front_grasp_start_retry') and not profile.get('r1_front_grasp_entry_retry')):
                    source['source_operator_visual_selection']=profile['operator_note_id']
                if profile.get('r1_operator_close'):
                    source.update(source_r1_operator_close=True,source_operator_visual_selection=profile['operator_note_id'])
                if profile.get('r1_operator_extend_before_close'):
                    source.update(source_r1_operator_extend_before_close=True,
                                  source_operator_visual_selection=profile['operator_note_id'])
                if profile.get('r1_clockwise_yaw_while_holding'):
                    source.update(source_r1_clockwise_yaw_while_holding=True,
                                  source_operator_visual_selection=profile['operator_note_id'])
                if profile.get('r1_clockwise_front_orbit'):
                    source.update(source_r1_clockwise_front_orbit=True,
                                  source_operator_visual_selection=profile['operator_note_id'])
                if profile.get('r1_gripper_axis_backaway'):
                    source.update(source_r1_gripper_axis_backaway=True,
                                  source_operator_visual_selection=profile['operator_note_id'])
                if profile.get('r1_forward_then_clockwise_yaw'):
                    source.update(source_r1_forward_then_clockwise_yaw=True,
                                  source_operator_visual_selection=profile['operator_note_id'])
                if profile.get('r1_gripper_view_left_then_clockwise_yaw'):
                    source.update(source_r1_gripper_view_left_then_clockwise_yaw=True,
                                  source_operator_visual_selection=profile['operator_note_id'])
                if profile.get('r1_gripper_view_left'):
                    source.update(source_r1_gripper_view_left=True,
                                  source_operator_visual_selection=profile['operator_note_id'])
                if profile.get('r1_gripper_view_right'):
                    source.update(source_r1_gripper_view_right=True,
                                  source_operator_visual_selection=profile['operator_note_id'])
                if profile.get('r1_gripper_view_right_continuation'):
                    source.update(source_r1_gripper_view_right_continuation=True, post_action_review_pending=True)
                if profile.get('r1_wearer_right'):
                    source.update(source_r1_wearer_right=True, post_action_review_pending=True)
                if profile.get('r1_face_wearer'):
                    source.update(source_r1_face_wearer=True, post_action_review_pending=True)
                if profile.get('r1_face_wearer_continuation'):
                    source['source_r1_face_wearer_continuation'] = True
                if profile.get('r1_face_wearer_operator_clearance_override'):
                    source['source_r1_face_wearer_operator_clearance_override'] = True
                if profile.get('r1_gripper_axis_forward_while_holding'):
                    source.update(source_r1_gripper_axis_forward_while_holding=True, post_action_review_pending=True,
                                  source_operator_stop_note=profile['operator_note_id'])
                if profile.get('r1_release_retract_face'):
                    source.update(source_r1_release_retract_face=True, post_action_review_pending=True)
                if profile.get('r1_release_retract_face_resume_open'):
                    source['source_r1_release_retract_face_resume_open'] = True
                if profile.get('r1_frontal_face'):
                    source.update(source_r1_frontal_face=True, post_action_review_pending=True)
                if profile.get('r1_close_approach'):
                    source.update(source_r1_close_approach=True, post_action_review_pending=False)
                if profile.get('r0_clockwise_rear_held'):
                    source.update(source_r0_clockwise_rear_held=True, post_action_review_pending=False,
                                  source_operator_stop_note=profile['operator_note_id'])
                if profile.get('r0_retract_held'):
                    source.update(source_r0_retract_held=True,post_action_review_pending=False,
                                  source_operator_stop_note=profile['operator_note_id'])
                if profile.get('r0_back_lift_held'):
                    source.update(source_r0_back_lift_held=True,post_action_review_pending=False,
                                  source_operator_stop_note=profile['operator_note_id'])
                if profile.get('r0_withdraw_only'):
                    source['source_r0_withdraw_only'] = True
                if profile.get('r1_open_withdraw'):
                    source.update(source_r1_open_withdraw=True,post_action_review_pending=False,
                                  source_operator_stop_note=profile['operator_note_id'])
                if profile.get('r1_front_grasp_ccw'):
                    source.update(source_r1_front_grasp_ccw=True,source_r1_front_grasp_color=profile['r1_front_grasp_color'],
                                  post_action_review_pending=False,source_operator_stop_note=profile['operator_note_id'])
                if profile.get('r1_front_grasp_base_entry'):
                    source['source_r1_front_grasp_base_entry'] = True
                if profile.get('r1_lower_then_yaw'):
                    source.update(source_r1_lower_then_yaw=True,post_action_review_pending=False,
                                  source_operator_stop_note=profile['operator_note_id'])
                if profile.get('r1_forward_operator'):
                    source.update(source_r1_forward_operator=True, post_action_review_pending=False,
                                  source_r1_forward_operator_lower=profile.get('r1_forward_operator_lower') is True,
                                  source_operator_stop_note=profile['operator_note_id'])
                if profile.get('r1_counterclockwise_operator'):
                    source.update(source_r1_counterclockwise_operator=True,post_action_review_pending=False,
                                  source_operator_stop_note=profile['operator_note_id'])
                if profile.get('r0_rear_head_lift_back'):
                    source.update(source_r0_rear_head_lift_back=True,post_action_review_pending=False,
                                  source_operator_stop_note=profile['operator_note_id'])
                if profile.get('r0_rear_orbit_only'):
                    source['source_r0_rear_orbit_only'] = True
                if profile.get('r0_orbit_lower'):
                    source['source_r0_orbit_lower'] = True
                if profile.get('r0_orbit_back_lower'):
                    source['source_r0_orbit_back_lower'] = True
                if profile.get('orbit_back_lower_start_reuse'):
                    source.update(source_r0_orbit_back_lower_start_reuse=True,
                                  source_r0_orbit_repeat_of=profile['r0_orbit_repeat_of'],
                                  source_r0_orbit_repeat_transitions=profile['r0_orbit_repeat_transitions'],
                                  source_operator_visual_selection=profile['operator_note_id'],
                                  source_operator_stop_note=profile['previous_feedback_note_id'])
                if profile.get('r0_rear_orbit_start_reuse'):
                    source['source_r0_rear_orbit_start_reuse'] = True
                if profile.get('r1_release_before_r0_clockwise_rear'):
                    source['source_r1_release_before_r0_clockwise_rear'] = True
                if 'r0_clockwise_rear_speed_multiplier' in profile:
                    source['source_r0_clockwise_rear_speed_multiplier'] = profile['r0_clockwise_rear_speed_multiplier']
                if profile.get('shared_forward_held'):
                    source.update(source_shared_forward_held=True, post_action_review_pending=False,
                                  source_operator_stop_note=profile['operator_note_id'])
                if profile.get('r0_back_r1_forward'):
                    source.update(source_r0_back_r1_forward=True, post_action_review_pending=False,
                                  source_operator_stop_note=profile['operator_note_id'])
                if profile.get('r1_release_r0_back'):
                    source.update(source_r1_release_r0_back=True,post_action_review_pending=False,
                                  source_operator_stop_note=profile['operator_note_id'])
                if profile.get('r0_backward_lower'):
                    source.update(source_r0_backward_lower=True,post_action_review_pending=False,
                                  source_operator_visual_selection=profile['operator_note_id'])
                if profile.get('r0_lower_only'):
                    selection=('source_operator_visual_selection'
                               if profile.get('lower_after_local_backward') or profile.get('lower_only_start_reuse')
                               else 'source_operator_stop_note')
                    source.update(source_r0_lower_only=True,post_action_review_pending=False,
                                  **{selection:profile['operator_note_id']})
                if profile.get('lower_only_start_reuse'):
                    source.update(source_r0_lower_only_start_reuse=True,
                                  source_r0_lower_repeat_of=profile['r0_lower_repeat_of'],
                                  source_r0_lower_repeat_transitions=profile['r0_lower_repeat_transitions'],
                                  source_operator_stop_note=profile['previous_feedback_note_id'])
                if profile.get('r0_slow_forward'):
                    source.update(source_r0_slow_forward=True,post_action_review_pending=False,
                                  source_operator_stop_note=profile['operator_note_id'])
                if profile.get('r0_local_backward'):
                    source.update(source_r0_local_backward=True,post_action_review_pending=False,
                                  source_operator_stop_note=profile['operator_note_id'])
                if profile.get('r0_slow_forward_start_reuse'):
                    source['source_r0_slow_forward_start_reuse'] = True
                for flag in ('r0_rear_r1_yaw_held','r0_rear_r1_lower_held','r0_rear_r1_forward_held'):
                    if profile.get(flag):
                        source.update({'source_'+flag:True, 'post_action_review_pending':False,
                                       'source_operator_stop_note':profile['operator_note_id']})
                if profile.get('r1_held_lift'):
                    source.update(source_r1_held_lift=True, post_action_review_pending=True,
                                  source_operator_stop_note=profile['operator_note_id'])
                if profile.get('r1_held_extension'):
                    source.update(source_r1_held_extension=True, post_action_review_pending=True)
                    if 'operator_note_id' in profile:
                        note_key = ('source_operator_stop_note' if profile.get('operator_selection_supersedes_stop_note')
                                    else 'source_operator_visual_selection')
                        source[note_key] = profile['operator_note_id']
                    if profile.get('r1_held_extension_fit_clearance'):
                        source['source_r1_held_extension_fit_clearance'] = True
                if reconstructed:
                    source['reconstructed_source']=True
                if pre_physics_retry:
                    source['source_startup_retry']=dict(original_descriptor_sha256=row['source_identity_sha256'])
                if profile.get('forward_slacken'):
                    source['source_forward_slacken']=True
                if profile.get('orbit_until_feedback'):
                    source['source_orbit_until_feedback']=True
                if 'orbit_speed_scale' in profile:
                    source['source_orbit_speed_scale']=profile['orbit_speed_scale']
                completed=[dict(row,status='closed')]
                if not (periodic or reconstructed):
                    source['terminal_record']='terminal'
                if donor!=previous:
                    completed.append(dict(run_id=donor,lane=lane,status='closed',step=final_step if pre_physics_retry else step,qc=True,
                                          terminal_slot=old_slot if pre_physics_retry else dict(saved=True,step=step,sha256=source_hash)))
                if reused:
                    reused_sha256 = profile.get('reused_sha256','c'*64)
                    source.update(source_reused_start=profile['reused_path'],
                                  source_reused_start_sha256=reused_sha256)
                    reused_evidence = dict(run_id=profile['reused_run'],lane=lane,status='closed',
                                           branch_source=profile['reused_path'],source_identity_sha256=reused_sha256,
                                           source_run=donor,source_checkpoint_step=step,source_slot_sha256=source_hash)
                    if profile['reused_run']==previous:
                        completed[0].update(reused_evidence)
                    else:
                        completed.append(reused_evidence)
                relative=profile['path']
                (out/relative).parent.mkdir(parents=True,exist_ok=True)
                atlas.write(out/relative,source)
                data=dict(completed=completed)
                request=dict(after_run=previous,run_id=target,source=relative,r0_crown_lead=True,
                             r0_crown_continue=True,r0_approach_and_lower=True,r0_autonomous_review=True)
                if profile.get('retry'):
                    request.update(retry=True,method=row['continuation_method'])
                predecessor_validator = ('validate_zero_motion_yaw_predecessor' if yaw_clearance_predecessor
                                         else 'validate_zero_motion_extension_predecessor'
                                         if profile.get('held_extension_visual_predecessor')
                                         else 'validate_zero_motion_frontal_predecessor'
                                         if profile.get('frontal_face_import_predecessor')
                                         else 'validate_r0_retract_startup_retry'
                                         if profile.get('r0_retract_startup_retry')
                                         else 'validate_r1_front_grasp_start_retry'
                                         if profile.get('r1_front_grasp_start_retry')
                                         else 'validate_r1_front_grasp_entry_retry'
                                         if profile.get('r1_front_grasp_entry_retry')
                                         else 'validate_zero_motion_grasp_predecessor')
                with patch.object(atlas,'OUT',out),patch.object(atlas_branch_source,'read_source',atlas.read), \
                     patch.object(atlas.terminal,'archive_record',return_value=old_slot), \
                     patch.object(atlas,predecessor_validator,return_value='f'*64) as verify_predecessor:
                    staged=atlas.stage_independent_lane(data,row,request)
                    self.assertEqual((staged['parent_run_id'],staged['source_run'],staged['source_checkpoint_step']),
                                     (previous,donor,step))
                    self.assertEqual(staged.get('source_display_step'),profile.get('source_display_step'))
                    self.assertEqual(staged.get('source_r0_clockwise_rear_speed_multiplier'),profile.get('r0_clockwise_rear_speed_multiplier'))
                    self.assertEqual(staged.get('source_fixed_base_first_axis'),profile.get('source_fixed_base_first_axis'))
                    self.assertEqual(staged.get('source_base_yaw_first_sign'),profile.get('source_base_yaw_first_sign'))
                    self.assertEqual(staged.get('source_base_yaw_command_magnitude'),profile.get('source_base_yaw_command_magnitude'))
                    self.assertEqual(staged.get('source_initial_r0_lower'),profile.get('initial_r0_lower'))
                    self.assertEqual(staged.get('source_continuous_r0_lower'),profile.get('continuous_r0_lower'))
                    self.assertEqual(staged.get('source_continuous_r0_retract'),profile.get('continuous_r0_retract'))
                    self.assertEqual(staged.get('source_reconstruct_r0_lower'),profile.get('reconstruct_r0_lower'))
                    self.assertEqual(staged.get('source_orbit_dress_over_head'),profile.get('orbit_dress_over_head'))
                    self.assertEqual(staged.get('source_straight_rear'),profile.get('straight_rear'))
                    self.assertEqual(staged.get('source_straight_rear_track_line'),profile.get('straight_rear_track_line'))
                    self.assertEqual(staged.get('source_straight_rear_speed_scale'),profile.get('straight_rear_speed_scale'))
                    self.assertEqual(staged.get('source_r1_blue_sleeve_side_view'),profile.get('r1_blue_sleeve_side_view'))
                    self.assertEqual(staged.get('source_r1_outward_view_only'),profile.get('r1_outward_view_only'))
                    self.assertEqual(staged.get('source_r1_outward_until_feedback'),profile.get('r1_outward_until_feedback'))
                    self.assertEqual(staged.get('source_r1_forward_line'),profile.get('r1_forward_line'))
                    self.assertEqual(staged.get('source_r1_clockwise_yaw'),profile.get('r1_clockwise_yaw'))
                    self.assertEqual(staged.get('source_r1_clockwise_yaw_continue'),profile.get('r1_clockwise_yaw_continue'))
                    self.assertEqual(staged.get('source_r1_slow_clockwise_yaw'),profile.get('r1_slow_clockwise_yaw'))
                    self.assertEqual(staged.get('source_r1_gripper_forward'),profile.get('r1_gripper_forward'))
                    self.assertEqual(staged.get('source_r1_vertical_yellow_grasp'),profile.get('r1_vertical_yellow_grasp'))
                    self.assertEqual(staged.get('source_r1_straight_cloth_grasp'),profile.get('r1_straight_cloth_grasp'))
                    self.assertEqual(staged.get('source_r1_grasp_at_pose'),profile.get('r1_grasp_at_pose'))
                    for flag in ('r1_operator_extend_and_grasp','r1_operator_yaw_and_grasp'):
                        self.assertEqual(staged.get('source_'+flag),profile.get(flag))
                    self.assertEqual(staged.get('source_r1_operator_close'),profile.get('r1_operator_close'))
                    self.assertEqual(staged.get('source_r1_operator_extend_before_close'),profile.get('r1_operator_extend_before_close'))
                    self.assertEqual(staged.get('source_r1_clockwise_yaw_while_holding'),profile.get('r1_clockwise_yaw_while_holding'))
                    self.assertEqual(staged.get('source_r1_clockwise_front_orbit'),profile.get('r1_clockwise_front_orbit'))
                    self.assertEqual(staged.get('source_r1_gripper_axis_backaway'),profile.get('r1_gripper_axis_backaway'))
                    self.assertEqual(staged.get('source_r1_forward_then_clockwise_yaw'),profile.get('r1_forward_then_clockwise_yaw'))
                    self.assertEqual(staged.get('source_r1_gripper_view_left_then_clockwise_yaw'),profile.get('r1_gripper_view_left_then_clockwise_yaw'))
                    self.assertEqual(staged.get('source_r1_gripper_view_left'),profile.get('r1_gripper_view_left'))
                    self.assertEqual(staged.get('source_r1_gripper_view_right'),profile.get('r1_gripper_view_right'))
                    self.assertEqual(staged.get('source_r1_continuous_arm_extension'),profile.get('r1_continuous_arm_extension'))
                    self.assertEqual(staged.get('source_forward_slacken'),profile.get('forward_slacken'))
                    self.assertEqual(staged.get('source_orbit_until_feedback'),profile.get('orbit_until_feedback'))
                    self.assertEqual(staged.get('source_orbit_speed_scale'),profile.get('orbit_speed_scale'))
                    self.assertEqual(staged['display_step_offset'],0)
                    if profile.get('retry'):
                        self.assertEqual(staged['branch_round'],branch_round)
                        self.assertEqual(staged['attempt'],row['attempt']+1)
                        completed[0]['source_slot_sha256']='e'*64
                        with self.assertRaisesRegex(ValueError,'original approved start slot'):
                            atlas.stage_independent_lane(data,row,request)
                        completed[0]['source_slot_sha256']=source_hash
                    if zero_motion_retry:
                        self.assertEqual(data['operator_branch_sources'][-1]['retry_report_sha256'],
                                         atlas.sha256(terminal_path.with_name('report.json')))
                        atlas.write(actions_path,[dict(start_step=0)])
                        with self.assertRaisesRegex(ValueError,'exact zero-motion startup failure'):
                            atlas.stage_independent_lane(data,row,request)
                        atlas.write(actions_path,[])
                    if pre_physics_retry:
                        completed[0]['physical_started']=True
                        with self.assertRaisesRegex(ValueError,'exact pre-physics failure'):
                            atlas.stage_independent_lane(data,row,request)
                        completed[0]['physical_started']=False
                        atlas.write(out/relative,dict(source,source_startup_retry=dict(original_descriptor_sha256='f'*64)))
                        with self.assertRaisesRegex(ValueError,'unchanged source'):
                            atlas.stage_independent_lane(data,row,request)
                        atlas.write(out/relative,source)
                    if zero_motion_terminal:
                        completed[0]['qc']=True
                        with self.assertRaisesRegex(ValueError,'close at a validated native terminal'):
                            atlas.stage_independent_lane(data,row,request)
                        completed[0]['qc']=False
                        atlas.write(out/relative,dict(source,zero_motion=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if zero_motion_predecessor:
                        verify_predecessor.assert_called_once_with(completed[0],profile,old_slot)
                        self.assertEqual(data['operator_branch_sources'][-1]['prior_zero_motion_report_sha256'],'f'*64)
                        invalid_source = (dict(source,source_operator_stop_note='e'*64)
                                          if (profile.get('r0_retract_startup_retry') or profile.get('r1_front_grasp_start_retry')
                                              or profile.get('r1_front_grasp_entry_retry'))
                                          else dict(source,post_action_review_pending=False)
                                          if yaw_clearance_predecessor or profile.get('frontal_face_import_predecessor')
                                          else dict(source,source_operator_visual_selection='e'*64))
                        atlas.write(out/relative,invalid_source)
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                        atlas.write(out/relative,source)
                    if periodic and donor!=previous:
                        donor_evidence=next(entry for entry in completed if entry['run_id']==donor)
                        donor_evidence['step']=step-1
                        with self.assertRaisesRegex(ValueError,'verified donor closed before'):
                            atlas.stage_independent_lane(data,row,request)
                        donor_evidence['step']=step
                    if not periodic and donor!=previous:
                        atlas.write(out/relative,dict(source,source_run=previous))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    other_step=final_step+1 if final_step==step else final_step
                    atlas.write(out/relative,dict(source,source_step=other_step,slot_observation_step=other_step))
                    with self.assertRaisesRegex(ValueError,'exact approved source'):
                        atlas.stage_independent_lane(data,row,request)
                    if 'source_fixed_base_first_axis' in source:
                        atlas.write(out/relative,dict(source,source_fixed_base_first_axis='lift'))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if 'source_base_yaw_first_sign' in source:
                        for invalid_sign in (-1,True):
                            atlas.write(out/relative,dict(source,source_base_yaw_first_sign=invalid_sign))
                            with self.assertRaisesRegex(ValueError,'exact approved source'):
                                atlas.stage_independent_lane(data,row,request)
                    if 'source_base_yaw_command_magnitude' in source:
                        atlas.write(out/relative,dict(source,source_base_yaw_command_magnitude=.015))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('initial_r0_lower'):
                        atlas.write(out/relative,dict(source,source_initial_r0_lower=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if 'orbit_speed_scale' in profile:
                        atlas.write(out/relative,dict(source,source_orbit_speed_scale=1.2))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('continuous_r0_retract'):
                        atlas.write(out/relative,dict(source,source_continuous_r0_retract=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('continuous_r0_lower'):
                        atlas.write(out/relative,dict(source,source_continuous_r0_lower=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('straight_rear'):
                        atlas.write(out/relative,dict(source,source_straight_rear=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('straight_rear_track_line'):
                        atlas.write(out/relative,dict(source,source_straight_rear_track_line=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                        atlas.write(out/relative,dict(source,source_straight_rear_axis_reference=None))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if 'straight_rear_speed_scale' in profile:
                        atlas.write(out/relative,dict(source,source_straight_rear_speed_scale=1.0))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_blue_sleeve_side_view'):
                        atlas.write(out/relative,dict(source,source_r1_blue_sleeve_side_view=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_outward_view_only'):
                        atlas.write(out/relative,dict(source,source_r1_outward_view_only=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_outward_until_feedback'):
                        atlas.write(out/relative,dict(source,source_r1_outward_until_feedback=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_forward_line'):
                        atlas.write(out/relative,dict(source,source_r1_forward_line=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_clockwise_yaw'):
                        atlas.write(out/relative,dict(source,source_r1_clockwise_yaw=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_clockwise_yaw_continue'):
                        atlas.write(out/relative,dict(source,source_r1_clockwise_yaw_continue=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_slow_clockwise_yaw'):
                        atlas.write(out/relative,dict(source,source_r1_slow_clockwise_yaw=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_gripper_forward'):
                        atlas.write(out/relative,dict(source,source_r1_gripper_forward=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_vertical_yellow_grasp'):
                        atlas.write(out/relative,dict(source,source_r1_vertical_yellow_grasp=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_straight_cloth_grasp'):
                        atlas.write(out/relative,dict(source,source_r1_straight_cloth_grasp=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_grasp_at_pose'):
                        atlas.write(out/relative,dict(source,source_r1_grasp_at_pose=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    for flag in ('r1_operator_extend_and_grasp','r1_operator_yaw_and_grasp'):
                        if profile.get(flag):
                            atlas.write(out/relative,dict(source,**{'source_'+flag:False}))
                            with self.assertRaisesRegex(ValueError,'exact approved source'):
                                atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_operator_close'):
                        atlas.write(out/relative,dict(source,source_r1_operator_close=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_operator_extend_before_close'):
                        atlas.write(out/relative,dict(source,source_r1_operator_extend_before_close=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_clockwise_yaw_while_holding'):
                        atlas.write(out/relative,dict(source,source_r1_clockwise_yaw_while_holding=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_clockwise_front_orbit'):
                        atlas.write(out/relative,dict(source,source_r1_clockwise_front_orbit=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_gripper_axis_backaway'):
                        atlas.write(out/relative,dict(source,source_r1_gripper_axis_backaway=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                        atlas.write(out/relative,dict(source,reconstructed_source=not reconstructed))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_forward_then_clockwise_yaw'):
                        atlas.write(out/relative,dict(source,source_r1_forward_then_clockwise_yaw=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_gripper_view_left_then_clockwise_yaw'):
                        atlas.write(out/relative,dict(source,source_r1_gripper_view_left_then_clockwise_yaw=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_gripper_view_left'):
                        atlas.write(out/relative,dict(source,source_r1_gripper_view_left=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                        atlas.write(out/relative,source)
                        atlas.write(terminal_path.with_name('report.json'),dict(prior_report,operator_plan_feedback=dict(id='e'*64)))
                        with self.assertRaisesRegex(ValueError,'recorded stop'):
                            atlas.stage_independent_lane(data,row,request)
                        atlas.write(terminal_path.with_name('report.json'),prior_report)
                    if profile.get('r1_gripper_view_right'):
                        atlas.write(out/relative,dict(source,source_r1_gripper_view_right=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                        atlas.write(out/relative,source)
                        if profile.get('r1_gripper_view_right_continuation'):
                            atlas.write(out/relative,dict(source,post_action_review_pending=False))
                            with self.assertRaisesRegex(ValueError,'exact approved source'):
                                atlas.stage_independent_lane(data,row,request)
                        else:
                            completed[0]['source_slot_sha256']='e'*64
                            with self.assertRaisesRegex(ValueError,'same initial checkpoint'):
                                atlas.stage_independent_lane(data,row,request)
                            completed[0]['source_slot_sha256']=source_hash
                    if (profile.get('r1_operator_close') or profile.get('r1_operator_extend_before_close')
                            or profile.get('r1_clockwise_yaw_while_holding') or profile.get('r1_clockwise_front_orbit')
                            or profile.get('r1_gripper_axis_backaway') or profile.get('r1_forward_then_clockwise_yaw')
                            or profile.get('r1_gripper_view_left_then_clockwise_yaw') or profile.get('r1_gripper_view_left')
                            or profile.get('r1_gripper_view_right')):
                        atlas.write(out/relative,dict(source,source_operator_visual_selection='e'*64))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('r1_continuous_arm_extension'):
                        atlas.write(out/relative,dict(source,source_r1_continuous_arm_extension=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('forward_slacken'):
                        atlas.write(out/relative,dict(source,source_forward_slacken=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('orbit_until_feedback'):
                        atlas.write(out/relative,dict(source,source_orbit_until_feedback=False))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)
                    if profile.get('initial_r0_lower') or 'orbit_speed_scale' in profile:
                        atlas.write(out/relative,dict(source,slot_sha256='e'*64))
                        with self.assertRaisesRegex(ValueError,'exact approved source'):
                            atlas.stage_independent_lane(data,row,request)

    def test_operator_retry_keeps_109_attempt_history_and_uses_exact_107_slot(self):
        from participant.ops import atlas_branch_source

        with TemporaryDirectory() as temporary:
            out=Path(temporary)
            profile=atlas.branches.R0_LOWER_RETRY
            target=atlas.branches.R0_LOWER_RETRY_RUN
            previous=profile['previous']
            prior=atlas.branches.R0_LOWER_PAIR[previous]
            original=out/prior['path']
            original.parent.mkdir(parents=True)
            atlas.write(original,dict(target_run=previous,slot_sha256=profile['slot_sha256']))
            original_hash=atlas.sha256(original)
            attempt=out/'atlas-continuations'/previous
            attempt.mkdir(parents=True)
            actions=attempt/'actions.json'
            report=attempt/'report.json'
            stop=dict(phase='r0_arm_lower',start_step=0,decision=dict(purpose='stop'),held_without_motion='Blocked')
            atlas.write(actions,[stop])
            atlas.write(report,dict(run_id=previous,activity='closed',finished_utc='2026-12-02T22:54:28+00:00',
                status='uncertain',closure_reason='initial_r0_lower_unconfirmed',physical_started=True,
                acknowledged_steps=0,source_run=profile['donor'],source_step=profile['step'],
                source_identity_sha256=original_hash,source_slot_sha256=profile['slot_sha256'],
                source_check=dict(verdict='anchor_retained'),decision_count=1,actions_sha256=atlas.sha256(actions)))
            source=out/profile['path']
            atlas.write(source,dict(kind='recorded_terminal',source_run=profile['donor'],source_step=profile['step'],
                slot_observation_step=profile['step'],source_gate='both_elbows',target_run=target,branch_lane='left',
                anchor_robot=0,slot_sha256=profile['slot_sha256'],terminal_record='terminal',r0_crown_continue=True,
                r0_approach_and_lower=True,r0_autonomous_review=True,source_guidance_phase=profile['phase'],
                source_display_step=profile['source_display_step'],source_initial_r0_lower=True,source_operator_r0_lower=True))
            slot=dict(saved=True,step=profile['step'],sha256=profile['slot_sha256'])
            row=dict(fresh('left',109,9,'next_gate'),status='waiting_peer',branch_round=39,step=0,qc=False,
                     physical_started=True,branch_source=prior['path'],source_identity_sha256=original_hash,
                     continuation_method='trace_cuff_edge')
            closed=dict(row,status='closed')
            donor=dict(run_id=profile['donor'],lane='left',status='closed',step=profile['step'],qc=True,terminal_slot=slot)
            right=dict(run_id='atlas-demo0110-a01',lane='right',status='running')
            data=dict(lanes=[row,right],completed=[donor,closed])
            request=dict(after_run=previous,run_id=target,source=profile['path'],retry=True,method='trace_cuff_edge',
                         r0_crown_lead=True,r0_crown_continue=True,r0_approach_and_lower=True,r0_autonomous_review=True)
            with (patch.object(atlas,'OUT',out),patch.object(atlas_branch_source,'read_source',atlas.read),
                  patch.object(atlas.terminal,'archive_record',return_value=slot)):
                with self.assertRaisesRegex(ValueError,'preserve the approved left-lane method'):
                    atlas.stage_independent_lane(data,row,dict(request,method='protect_seated_side'))
                staged=atlas.stage_independent_lane(data,row,request)
                self.assertEqual((staged['run_id'],staged['parent_run_id'],staged['source_run'],staged['source_checkpoint_step']),
                                 (target,previous,profile['donor'],240))
                self.assertTrue(staged['source_operator_r0_lower'])
                self.assertEqual(data['lanes'],[row,right])
                self.assertEqual(data['completed'],[donor,closed])
                self.assertEqual(data['operator_branch_sources'][-1]['retry_report_sha256'],atlas.sha256(report))
                atlas.write(actions,[dict(stop,applied_action=[[0]*9]*2)])
                atlas.write(report,dict(atlas.read(report),actions_sha256=atlas.sha256(actions)))
                with self.assertRaisesRegex(ValueError,'exact closed, zero-motion'):
                    atlas.stage_independent_lane(data,row,request)


class AutomaticContinuationTests(unittest.TestCase):
    def setUp(self):
        self.out = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(atlas, 'OUT', self.out))
        self.atlas = self.out/'atlas'
        self.atlas.mkdir()
        self.enterContext(patch.object(atlas, 'ATLAS', self.atlas))
        self.hold = dict(reason=atlas.FEEDBACK_HOLD_REASON, independent_lanes=True,
                         auto_continue_reviewed_terminal=True,
                         approved_run_ids=['atlas-demo0069-a01', 'atlas-demo0070-a01'])
        self.row = dict(fresh('left', 69, 9, 'next_gate'), status='waiting_peer', start_mode='checkpoint',
                        branch_round=19, reason='budget_exhausted', closure_reason='operator_transition_limit',
                        qc=True, step=200, physical_started=True, continuation_method='trace_cuff_edge',
                        terminal_slot=dict(saved=True, step=200, sha256='a'*64))
        self.history = dict(independent_lanes=True, completed=[dict(self.row, status='closed')])

    def test_automatic_request_uses_the_exact_same_lane_capped_terminal(self):
        source = self.out/'atlas-branches/continuity/atlas-demo0069-a01-auto-for-0071-a01.json'
        with (patch.object(atlas, 'automatic_feedback_pending', return_value=False) as feedback,
              patch.object(atlas_recorded_terminal, 'freeze_automatic_terminal', return_value=source) as freeze):
            request = atlas.automatic_lane_request(self.history, self.row, self.hold)

        feedback.assert_called_once_with(self.row)
        freeze.assert_called_once_with(self.out, 'atlas-demo0069-a01', 'atlas-demo0071-a01')
        self.assertEqual(request['after_run'], 'atlas-demo0069-a01')
        self.assertEqual(request['run_id'], 'atlas-demo0071-a01')
        self.assertEqual(request['source'], source.relative_to(self.out).as_posix())
        self.assertEqual(request['method'], self.row['continuation_method'])

    def test_automatic_request_waits_for_feedback_and_a_matching_closed_capture(self):
        for case, changes in (
            ('feedback pending', {}),
            ('missing archived record', {}),
            ('different archived step', {}),
            ('below cap', {'step': 199}),
            ('no capture QC', {'qc': False}),
            ('earlier demo', {'demo': 67, 'run_id': 'atlas-demo0067-a01'}),
            ('no standing approval', {}),
        ):
            row = dict(self.row, **changes)
            closed = dict(row, status='closed')
            if case == 'different archived step':
                closed['step'] = 199
            history = dict(self.history, completed=[] if case == 'missing archived record' else [closed])
            hold = dict(self.hold, auto_continue_reviewed_terminal=case != 'no standing approval')
            with (self.subTest(case=case),
                  patch.object(atlas, 'automatic_feedback_pending', return_value=case == 'feedback pending'),
                  patch.object(atlas_recorded_terminal, 'freeze_automatic_terminal') as freeze):
                self.assertIsNone(atlas.automatic_lane_request(history, row, hold))
                freeze.assert_not_called()

    def test_automatic_launch_requires_opt_in_and_the_exact_staged_run(self):
        explicit, automatic = 'atlas-demo0069-a01', 'atlas-demo0071-a01'
        with patch.object(atlas, 'launch_hold', return_value=self.hold) as launch_hold:
            self.assertTrue(atlas.launch_approved(explicit, independent=True, staged_run=explicit))
            self.assertTrue(atlas.launch_approved(automatic, independent=True, staged_run=automatic, automatic=True))
            self.assertFalse(atlas.launch_approved(automatic, independent=True, staged_run=automatic))
            self.assertFalse(atlas.launch_approved(automatic, independent=True, staged_run=explicit, automatic=True))

            launch_hold.return_value = dict(self.hold, auto_continue_reviewed_terminal=False)
            self.assertFalse(atlas.launch_approved(automatic, independent=True, staged_run=automatic, automatic=True))
            self.assertTrue(atlas.launch_approved(explicit, independent=True, staged_run=explicit))

            launch_hold.return_value = None
            self.assertFalse(atlas.launch_approved(automatic, independent=True, staged_run=automatic, automatic=True))

    def test_automatic_launch_rechecks_feedback_and_explicit_override(self):
        child = dict(lane='left', run_id='atlas-demo0071-a01', parent_run_id=self.row['run_id'],
                     automatic_source_request='atlas-demo0071-a01')
        history = self.history['completed']
        stale_request = dict(after_run='atlas-demo0067-a02', run_id='atlas-demo0069-a01')
        current_request = dict(after_run=self.row['run_id'], run_id=child['run_id'])
        with (patch.object(atlas, 'launch_hold', return_value=dict(self.hold, lane_requests={'left': stale_request})) as hold,
              patch.object(atlas, 'automatic_feedback_pending', return_value=False) as feedback):
            self.assertTrue(atlas.independent_lane_launch_allowed(child, history, independent=True))
            feedback.assert_called_once_with(history[0])

            feedback.return_value = True
            self.assertFalse(atlas.independent_lane_launch_allowed(child, history, independent=True))

            feedback.return_value = False
            hold.return_value = dict(self.hold, lane_requests={'left': current_request})
            self.assertFalse(atlas.independent_lane_launch_allowed(child, history, independent=True))

    def test_only_parent_feedback_blocks_automatic_continuation(self):
        from participant.ops import atlas_plan_hold

        mailbox = self.atlas/'left-feedback-guide.json'
        atlas.write(mailbox, {'run_id': 'atlas-demo0067-a02', 'direction': 'Previous lane note.'})
        with patch.object(atlas_plan_hold, 'frame_notes', return_value=()) as frame_notes:
            self.assertFalse(atlas.automatic_feedback_pending(self.row))
            folder = self.out/'atlas-continuations'/self.row['run_id']
            frame_notes.assert_called_once_with(folder, 200)

            frame_notes.return_value = ('Check the garment at the settled frame.',)
            self.assertTrue(atlas.automatic_feedback_pending(self.row))

            frame_notes.return_value = ()
            atlas.write(mailbox, {'run_id': self.row['run_id'], 'direction': 'Current lane note.'})
            self.assertTrue(atlas.automatic_feedback_pending(self.row))


class Endpoints(unittest.TestCase):
    def test_control_room_distinguishes_unconfirmed_actions_from_model_timeout(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertIn('동작 확정 불가', continuation_notice(folder, {'activity': 'replanning_on_same_frame'}))
            self.assertIn('동작 확정 불가', continuation_notice(folder, {'closure_reason': 'gripper_alignment_no_safe_path'}))
            self.assertIsNone(continuation_notice(folder, {'activity': 'source_review'}))
            (folder / 'report.json').write_text('{"error":"ActorError: Codex inference timed out; no action returned"}')
            self.assertIn('시간 초과', continuation_notice(folder, {'status': 'error'}))

    def test_independent_observations_required(self):
        p = Progress('elbows')
        bilateral = view('both_elbows', SITES, ['overview', 'robot_0_head'])
        self.assertIsNone(p.observe(bilateral, 1)[1])
        def proof(start, end):
            return dict(gate='both_elbows', start_step=start, settled_step=end, verdict='retained')
        self.assertIsNone(p.record_probe(proof(1,6)))
        self.assertIsNone(p.record_probe(proof(11,16)))
        self.assertEqual(p.record_probe(proof(16,22)), 'bilateral_elbow_visual')
        self.assertIsNone(Progress('full_dressing').record_probe(proof(16,22)))

    def test_nonadvancing_decisions_or_wall_time(self):
        now = Mock(return_value=0)
        p = Progress('elbows', now)
        p.observe(view('approach'), 0)
        now.return_value = STALL_SECONDS + 4
        for step in (10, 10):  # retry at the same step cannot end the run
            self.assertIsNone(p.observe(view('approach'), step)[1])
        info, end = p.observe(view('approach'), 20)
        self.assertIsNone(end)
        self.assertEqual(info['recovery']['trigger'], 'plateau')
        self.assertIsNone(p.observe(view('at_table'), 41)[1])
        p = Progress('elbows', now)
        for step in range(6):
            self.assertIsNone(p.observe(view('at_table'), step)[1])
        info, end = p.observe(view('at_table'), 6)
        self.assertIsNone(end)
        self.assertTrue(info['recovery']['active'])

    def test_robustness_counts_distinct_validated_fresh_seeds(self):
        example = dict(actual_seed=43, evaluation_valid=True, qc=True, reset_verified=True,
                       reason='bilateral_elbow_visual')
        history = [example, example, dict(example, actual_seed=140),
                   dict(example, actual_seed=237, qc=False)]
        self.assertEqual(phase(history), 'elbows')
        self.assertEqual(phase(history + [dict(example, actual_seed=237)]), 'full_dressing')

    def test_technical_retry_preserves_demo_number(self):
        row = fresh('left', 1, 0, 'elbows')
        row.update(reason='technical_interruption', qc=False)
        new = successor(row, [row])
        self.assertEqual((new['demo'], new['run_id']), (1, 'atlas-demo0001-a02'))

    def test_stale_media_after_restore_is_requeued(self):
        with TemporaryDirectory() as directory:
            base = Path(directory)
            rid = 'atlas-demo0001-a01'
            (base / 'runs' / rid).mkdir(parents=True)
            records = [dict(run_id=rid, qc=True, video=f'runs/{rid}.mp4', gif=f'runs/{rid}.gif')]
            workers = {}
            with patch('participant.ops.dressing_atlas.LIVE', base), patch('participant.ops.dressing_atlas.ATLAS', base), patch('subprocess.Popen'):
                sync_media(records, workers)
            self.assertNotIn('video', records[0])
            self.assertNotIn('gif', records[0])
            self.assertIn(rid, workers)

    def test_drain_request_is_idempotent(self):
        from tools.segment_review import control_state, register_autonomy
        with TemporaryDirectory() as directory:
            base = Path(directory)
            row = dict(run_id='atlas-demo0001-a01')
            root = base / 'segment-review'
            register_autonomy(root, row['run_id'])
            with patch('participant.ops.dressing_atlas.OUT', base):
                drain_run(row)
                drain_run(row)
            self.assertEqual(control_state(root, row['run_id']), 'pause_requested')
            with journal(root) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM interventions').fetchone()[0], 1)

    def test_repeated_wrist_failure_and_uncertain_elbow_rank(self):
        p = Progress('elbows')
        wrong = view('both_elbows', ['left_wrist'], ['overview'])
        info, end = p.observe(wrong, 3, ['no_progress'])
        self.assertIsNone(end)
        self.assertEqual(info['best_milestone'], 'jaw_at_rim')
        for start, verdict in [(3, 'lost'), (10, 'uncertain')]:
            self.assertIsNone(p.record_probe(dict(gate='one_wrist', start_step=start,
                              settled_step=start+7, verdict=verdict)))
        info, end = p.observe(wrong, 17, ['alignment_improved'])
        self.assertIsNone(end)
        self.assertEqual((info['failure_mode'], info['repeated_failures']), ('wrist', 2))
        self.assertEqual(info['recovery']['round'], 2)
        self.assertEqual(p.record_probe(dict(gate='one_wrist', start_step=17,
                              settled_step=24, verdict='uncertain')), 'recovery_exhausted')
        self.assertEqual(p.last_probe['verdict'], 'uncertain')

    def test_only_one_extra_round_on_independently_observed_gain(self):
        p = Progress('elbows')
        def failed(n, gain):
            return dict(gate='one_wrist', start_step=7*n, settled_step=7*n+7,
                        verdict='uncertain', partial_gain=gain)
        for i, gain in enumerate(['none', 'sightline_cleared', 'new_contact']):
            self.assertIsNone(p.record_probe(failed(i, gain)))
        self.assertEqual(p.recovery['max_rounds'], 3)
        self.assertEqual(p.record_probe(failed(3, 'limb_advanced')), 'recovery_exhausted')

    def test_regained_support_below_high_water_mark(self):
        p = Progress('elbows')
        p.record_probe(dict(gate='two_supported_grasps', start_step=98, settled_step=105, verdict='retained'))
        info, end = p.observe(view('first_supported_grasp'), 125, ['grasp_slip','support_retained'])
        self.assertIsNone(end)
        self.assertEqual(info['recovery']['gate'], 'two_supported_grasps')
        for step in (125,130,135):
            info, end = p.observe(view('first_supported_grasp'), step, ['recovery'])
            self.assertIsNone(end)
            self.assertEqual(info['next_probe'], 'none')
            p.note_setup()
        info, end = p.observe(view('first_supported_grasp'), 140, ['recovery'])
        self.assertIsNone(end)
        self.assertEqual(info['next_probe'], 'two_supported_grasps')
        p.record_probe(dict(gate='two_supported_grasps', start_step=140, settled_step=147, verdict='retained'))
        self.assertEqual(p.best_milestone, 'two_supported_grasps')
        self.assertEqual(p.recovery['last_status'], 'restored')
        self.assertEqual((p.calls_without_advance,p.last_gate_advance_step), (0,147))

    def test_recovery_reserves_verification_at_hard_budget(self):
        p = Progress('elbows')
        p.begin_recovery('two_supported_grasps', 'regression', 306)
        self.assertEqual(p.reserve('none','',20,7)[2],4)
        g, _, length = p.reserve('none','',20,3)
        self.assertEqual((g, length), ('two_supported_grasps',1))

    def test_reviewer_requires_two_views_and_distinct_frames(self):
        factory = Mock()
        actor = factory.return_value
        actor.invoke.return_value = {'decision':dict(verdict='retained', views=['overview'], evidence='한 시점')}
        data = blinded_probe(factory, Path('frames'), 'first_supported_grasp', '예정된 천이 따라온다', 12, 17, 19)
        self.assertEqual(data['verdict'], 'uncertain')
        self.assertEqual([f.name for f in actor.invoke.call_args.args[1]], ['000012.jpg','000017.jpg','000019.jpg'])
        actor.close.assert_called_once()
        with self.assertRaises(ValueError):
            blinded_probe(factory, Path('frames'), 'one_wrist', '손목 확인', 12, 17, 17)

    def test_plan_migration_preserves_lineage(self):
        closed = [dict(fresh(side, i+1, i, 'elbows'), reason='planned_shutdown', qc=True, step=200)
                  for i,side in enumerate(('left','right'))]
        data = dict(completed=closed, lanes=[successor(r,closed) for r in closed])
        migrate_pair(data)
        migrate_pair(data)
        self.assertEqual([(r['demo'],r['method'],r['seed']) for r in data['lanes']], [(3,3,43),(4,4,43)])
        self.assertEqual([r['parent_run_id'] for r in data['lanes']], [r['run_id'] for r in closed])
