import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import h5py
import numpy as np

from participant.collection import checkpoint
from participant.collection import named_actions
from participant.ops import atlas_neck_dressing as neck
from participant.ops import atlas_branch_source as sources, atlas_recorded_terminal as recorded


class RecordedTerminal(unittest.TestCase):
    def test_fixed_base_source_checks_unsettled_native_tail_and_parked_r1(self):
        native=np.zeros((42,18),dtype=np.float32)
        command=np.zeros((2,9),dtype=np.float32)
        command[0,1]=.05
        native[36:38]=native[40:42]=command.reshape(18)
        grips=np.repeat([[True,False]],42,axis=0)
        episode={'actions':native}
        for group in ('obs','next_obs'):
            episode[f'{group}/gripper_close_command']=grips.copy()
            for key in ('base_pose_world','grasp_pose_base'):
                episode[f'{group}/{key}']=np.zeros((42,14))
        views=['overview','robot_0_wrist','robot_1_wrist']
        review=dict(review_kind='neck_dressing',review_span=[0,40],start_step=36,action_end_step=38,
                    settled_step=40,anchor_retained=True,verified_support=False,source_anchor_lost=False,
                    contact_issue='uncertain',views=views,evidence='The fold remains in the R0 pads.')
        slot=dict(step=40)
        source=dict(verdict='anchor_retained',anchor_robot=0,anchor_retained=True,verified_support=False,
                    views=views,evidence=review['evidence'])
        report=dict(acknowledged_steps=42,run_id='atlas-demo0098-a01',r0_rear_geometry={},
                    r0_autonomous_review=True,display_step_offset=0,review_every_transitions=40,
                    source_guidance_phase=neck.GUIDE_ORBIT,source_check=source,decision_count=4,
                    review_slots=[slot],last_review=review)
        decision=dict(worker=0,steps=2,purpose='move',command_basis='bounded_public_geometry',
                      evidence='Original orbit pulse.')
        motion=dict(verified_direction=True,clockwise_travel_mm=1.)
        actions=[]
        for start,end in ((0,20),(20,36)):
            actions.append(dict(index=len(actions),start_step=start,action_end_step=end,settled_step=end,
                                phase=neck.GUIDE_SETTLE,neutral_steps=end-start,applied_action=np.zeros((2,9)),
                                decision=dict(decision,purpose='settle',steps=end-start)))
        actions.extend([
            dict(index=2,start_step=36,action_end_step=38,settled_step=40,phase=neck.GUIDE_ORBIT,decision=decision,
                 neutral_steps=2,applied_action=command,measured_motion=dict(motion,alternate_tangent=True),
                 review_slot=slot,independent_review=review),
            dict(index=3,start_step=40,phase=neck.GUIDE_ORBIT,decision=decision),
        ])
        with (patch.object(neck,'_clockwise_rear_action',return_value=command),
              patch.object(neck,'_measured_clockwise_rear',return_value=motion)):
            result=recorded.pending_fixed_base_boundary(report,actions,episode)
            self.assertTrue(result['source_terminal_action_unsettled'])
            self.assertFalse(result['source_guidance_motion']['settled'])
            self.assertEqual(result['source_last_reviewed_step'],40)
            native[41,9]=.01
            with self.assertRaisesRegex(ValueError,'different native final orbit pulse'):
                recorded.pending_fixed_base_boundary(report,actions,episode)

    def test_pending_lower_terminal_requires_native_drop_and_exact_camera_confirmation(self):
        native=np.zeros((4,18),dtype=np.float32)
        grips=np.repeat([[True,False]],4,axis=0)
        episode={'actions':native,'obs/gripper_close_command':grips,'next_obs/gripper_close_command':grips.copy()}
        for key,width in (('base_pose_world',7),('grasp_pose_base',7),('joint_position',13)):
            pose=np.zeros((4,2,width))
            if key=='base_pose_world':
                pose[:,:,3]=1.
            episode['obs/'+key]=pose
            episode['next_obs/'+key]=pose.copy()
        episode['next_obs/grasp_pose_base'][3,0,2]=-.002
        episode['next_obs/joint_position'][3,0,3]=-.003
        views=['overview','robot_0_wrist']
        source=dict(verdict='anchor_retained',anchor_robot=0,anchor_retained=True,verified_support=False,
                    views=views,evidence='The same fold remained in R0 after reset')
        neutral={robot:dict.fromkeys(named_actions.CHANNELS,0.) for robot in named_actions.ROBOTS}
        command={**neutral,'robot_0':dict(neutral['robot_0'],lift=-.02)}
        applied=named_actions.pack(command)
        native[:2]=np.asarray(applied).reshape(18)
        move=dict(worker=0,purpose='adjust',route='clear',support='anchor_only',views=views,steps=2,
                  action=command,evidence='Clear space below the supported fold')
        motion=dict(robot=0,phase='r0_arm_lower',step=0,frame='frames/000000.jpg',route='clear',views=views,
                    evidence=move['evidence'],grippers_closed=[True,False],grippers_after=[True,False],
                    outcome='settled',settled_step=4,settled_frame='frames/000004.jpg',lift_command=float(native[0,3]),
                    r0_lift_change_mm=-3.,r0_pad_change_world_mm=[0.,0.,-2.])
        evidence='The same fold remained in R0 after lowering'
        confirm=dict(move,purpose='advance',action=neutral,evidence=evidence)
        check=dict(robot=0,phase='r0_arm_lower_check',step=4,frame='frames/000004.jpg',route='clear',
                   views=views,evidence=evidence,grippers_closed=[True,False])
        actions=[dict(phase='r0_arm_lower',start_step=0,action_end_step=2,settled_step=4,neutral_steps=2,
                      decision=move,applied_action=applied,clearance_check=motion),
                 dict(phase='r0_arm_lower_check',start_step=4,decision=confirm,clearance_check=check,
                      confirmed_without_motion=evidence)]
        report=dict(source_check=source,decision_count=2,review_slots=[],clearance_checks=[motion,check],
                    arm_lower_motion=motion,arm_lower_review=dict(step=4,views=views,evidence=evidence,
                                                                  resumed_phase='r0_guide_over_rear'))
        metadata=recorded.pending_lower_terminal_boundary(report,actions,episode)
        self.assertEqual(metadata,dict(r0_crown_continue=True,r0_approach_and_lower=True,anchor_robot=0))
        with self.assertRaisesRegex(ValueError,'no-motion endpoint camera check'):
            recorded.pending_lower_terminal_boundary(dict(report,arm_lower_review={}),actions,episode)
        episode['next_obs/grasp_pose_base'][3,0,2]=.001
        with self.assertRaisesRegex(ValueError,'drop differ'):
            recorded.pending_lower_terminal_boundary(report,actions,episode)
        episode['next_obs/gripper_close_command'][3,1]=True
        with self.assertRaisesRegex(ValueError,'one-anchor settle'):
            recorded.pending_lower_terminal_boundary(report,actions,episode)

    def test_pending_wrist_terminal_requires_two_exact_pulses_and_controlled_hold(self):
        native=np.zeros((8,18),dtype=np.float32)
        grips=np.repeat([[True,False]],8,axis=0)
        episode={'actions':native,'obs/gripper_close_command':grips,'next_obs/gripper_close_command':grips.copy()}
        views=['overview','robot_0_wrist','robot_1_head']
        source=dict(verdict='anchor_retained',anchor_robot=0,anchor_retained=True,verified_support=False,
                    views=views,evidence='The same fold remained in R0 after reset')
        neutral={robot:dict.fromkeys(named_actions.CHANNELS,0.) for robot in named_actions.ROBOTS}
        actions=[]
        for start,axis,amount in ((0,'wrist_yaw',-.04),(4,'wrist_pitch',.04)):
            end,step=start+2,start+4
            command={**neutral,'robot_0':dict(neutral['robot_0'],**{axis:amount})}
            applied=named_actions.pack(command)
            native[start:end]=np.asarray(applied).reshape(18)
            check=dict(outcome='settled',settled_step=step,grippers_after=[True,False])
            move=dict(worker=0,purpose='adjust',route='clear',support='anchor_only',views=views,steps=2,action=command)
            actions.append(dict(phase='r0_wrist_probe',start_step=start,action_end_step=end,settled_step=step,
                                neutral_steps=2,decision=move,applied_action=applied,clearance_check=check))
            evidence='No verified rear movement of the neckline with this probe'
            stop=dict(worker=0,purpose='stop',route='clear',support='anchor_only',views=views,action=neutral,evidence=evidence)
            actions.append(dict(phase='r0_wrist_probe_check',start_step=step,held_without_motion=evidence,decision=stop,
                                clearance_check=dict(outcome='held',grippers_closed=[True,False])))
        hold=dict(step=8,status='released',outcome='drained',hold_id='plan-000008-0002',
                  evidence=actions[-1]['held_without_motion'])
        history=[dict(step=4,outcome='continue',wake_reason='new_feedback',hold_id='plan-000004-0001',feedback_ids=['a'*64])]
        report=dict(source_check=source,decision_count=4,plan_hold=hold,plan_hold_history=history,
                    clearance_checks=[item['clearance_check'] for item in actions],wrist_probe_motion=actions[-2]['clearance_check'])
        metadata=recorded.pending_wrist_terminal_boundary(report,actions,episode)
        self.assertEqual(metadata,dict(r0_crown_continue=True,r0_arm_lower=True,anchor_robot=0))
        with self.assertRaisesRegex(ValueError,'controlled holds'):
            recorded.pending_wrist_terminal_boundary(dict(report,plan_hold=dict(hold,status='waiting')),actions,episode)
        native[5,15]=.04
        with self.assertRaisesRegex(ValueError,'native yaw or pitch'):
            recorded.pending_wrist_terminal_boundary(report,actions,episode)

    def test_pending_rear_terminal_does_not_lose_earlier_anchor_or_change_parked_r1(self):
        total=197
        geometry=dict(center_world_xy=[0.,0.],rear_world_xy=[0.,.3])
        native=np.zeros((total,18),dtype=np.float32)
        poses=np.zeros((total+1,2,7))
        poses[:,0,0],poses[:,1,0],poses[:,:,3]=-1.,1.,1.
        poses[:,0,1]=.4+np.arange(total+1)*.001
        pads=np.zeros_like(poses)
        views=['overview','robot_0_wrist','robot_1_head']
        source=dict(verdict='anchor_retained',anchor_robot=0,anchor_retained=True,verified_support=False,
                    views=views,evidence='R0 holds the same fold at the restored start')
        report=dict(acknowledged_steps=total,decision_count=51,source_check=source,r0_rear_geometry=geometry)
        commands={robot:dict.fromkeys(named_actions.CHANNELS,0.) for robot in named_actions.ROBOTS}
        commands['robot_0']['base_left']=.08
        applied=named_actions.pack(commands)
        actions=[]
        start=0
        while start<total:
            remaining=50-(start%50)
            steps=1 if remaining in (3,6) else 2
            end=start+steps
            step=end+2
            native[start:end]=np.asarray(applied).reshape(18)
            measured=neck._measured_rear_motion(report,dict(base_pose_world=poses[start],grasp_pose_base=pads[start]),
                                                dict(base_pose_world=poses[step],grasp_pose_base=pads[step]))
            check=dict(outcome='settled',settled_step=step,grippers_after=[True,False],**measured)
            decision=dict(purpose='move',worker=0,support='anchor_only',route='clear',views=views,steps=steps,
                          action=commands,evidence='R0 cloth support and rear path are visible')
            item=dict(start_step=start,action_end_step=end,settled_step=step,neutral_steps=2,phase='r0_guide_over_rear',
                      decision=decision,clearance_check=check,applied_action=applied)
            if step%50==0:
                review=dict(start_step=start,action_end_step=end,settled_step=step,review_kind='neck_dressing',
                            anchor_retained=True,verified_support=False,source_anchor_lost=False,contact_issue='stable',
                            route='clear',views=views,evidence='The same R0 fold is retained at this reviewed step')
                item['independent_review']=report['last_review']=review
            actions.append(item)
            start=step
        report.update(clearance_checks=[item['clearance_check'] for item in actions],last_r0_rear_motion=actions[-1]['clearance_check'])
        grips=np.repeat([[True,False]],total,axis=0)
        episode={'actions':native,'obs/gripper_close_command':grips,'next_obs/gripper_close_command':grips.copy(),
                 'obs/base_pose_world':poses[:-1],'next_obs/base_pose_world':poses[1:],
                 'obs/grasp_pose_base':pads[:-1],'next_obs/grasp_pose_base':pads[1:]}
        metadata=recorded.pending_rear_terminal_boundary(report,actions,episode)
        self.assertEqual(metadata,dict(r0_crown_continue=True,r0_wrist_probe=True,anchor_robot=0,source_r0_rear_geometry=geometry))
        episode['next_obs/gripper_close_command'][2,1]=True
        with self.assertRaisesRegex(ValueError,'one-anchor settle'):
            recorded.pending_rear_terminal_boundary(report,actions,episode)
        episode['next_obs/gripper_close_command'][2,1]=False
        report['last_review']['source_anchor_lost']=True
        with self.assertRaisesRegex(ValueError,'prior independent R0 anchor'):
            recorded.pending_rear_terminal_boundary(report,actions,episode)

    def test_pending_crown_lead_requires_continuous_r0_grip_and_open_r1(self):
        command=np.zeros((2,9),dtype=np.float32)
        command[0,3]=command[1,1]=.12
        command[1,-1]=-1
        native=np.zeros((4,18),dtype=np.float32)
        native[:2]=command.reshape(18)
        grips_before=np.array([[True,True],[True,False],[True,False],[True,False]])
        grips_after=np.repeat([[True,False]],4,axis=0)
        bases=np.zeros((4,2,7))
        bases[:,1,0]=1.
        bases_after=bases.copy()
        bases_after[-1,1,0]+=0.003
        pads=np.zeros_like(bases)
        pads_after=pads.copy()
        pads_after[-1,0,2]=0.005
        episode={'actions':native,'obs/gripper_close_command':grips_before,'next_obs/gripper_close_command':grips_after,
                 'obs/base_pose_world':bases,'next_obs/base_pose_world':bases_after,
                 'obs/grasp_pose_base':pads,'next_obs/grasp_pose_base':pads_after}
        views=['overview','robot_0_head','robot_1_head','robot_0_wrist','robot_1_wrist']
        edge=dict(views=views,evidence='both supports observed',both_pads_support=True,opposite_stable=True,
                  neck_clear=True,tension_lost=False,retained_after_settle=True)
        source=dict(verdict='retained',verified_support=True,contact_issue='stable',views=views,
                    forearm_evidence=dict.fromkeys(recorded.forearm.SIDES,edge))
        check=dict(outcome='settled',settled_step=4,grippers_after=[True,False],signed_outward_travel_mm=3.,r0_pad_lift_mm=5.)
        held=dict(outcome='held')
        commands={robot:dict(zip(named_actions.CHANNELS,command[i].tolist())) for i,robot in enumerate(named_actions.ROBOTS)}
        neutral={robot:dict.fromkeys(named_actions.CHANNELS,0.) for robot in named_actions.ROBOTS}
        motion=dict(worker=0,purpose='handoff',steps=2,support='both',route='clear',views=views,action=commands)
        stop=dict(worker=0,purpose='stop',support='anchor_only',route='unclear',views=views,action=neutral)
        moved=dict(start_step=0,action_end_step=2,settled_step=4,neutral_steps=2,phase='r0_release_lift',
                   decision=motion,clearance_check=check,applied_action=command.tolist())
        declined=dict(start_step=4,phase='crown',held_without_motion='The next route was unclear',decision=stop,clearance_check=held)
        report=dict(source_check=source,clearance_checks=[check,held],crown_handoff_motion=check,
                    closure_evidence=declined['held_without_motion'])
        metadata=recorded.pending_crown_handoff_boundary(report,[moved,declined],episode)
        self.assertEqual(metadata,{'r0_crown_continue':True,'anchor_robot':0})
        for incorrect in ([False,False],[True,True]):
            with self.subTest(grips=incorrect):
                grips_after[-1]=incorrect
                with self.assertRaisesRegex(ValueError,'one-anchor settle'):
                    recorded.pending_crown_handoff_boundary(report,[moved,declined],episode)

    def test_pending_g4_orbit_checks_every_motion_before_carrying_direction(self):
        total=36
        geometry=dict(center_world_xy=[0.,0.])
        native=np.zeros((total,18),dtype=np.float32)
        poses=np.zeros((total+1,2,7),dtype=np.float64)
        poses[:,0,0]=-1.
        poses[:,0,3]=1.
        poses[:,1,0]=1.
        poses[:,1,6]=1.
        views=['overview','robot_1_head','robot_0_wrist','robot_1_wrist']
        edge=dict(views=views,evidence='both supports observed',both_pads_support=True,opposite_stable=True,
                  neck_clear=True,tension_lost=False,retained_after_settle=True)
        source=dict(verdict='retained',verified_support=True,contact_issue='stable',views=views,
                    forearm_evidence=dict.fromkeys(recorded.forearm.SIDES,edge))
        commands={robot:dict.fromkeys(named_actions.CHANNELS,0.) for robot in named_actions.ROBOTS}
        moves={**commands,'robot_1':dict(commands['robot_1'],base_left=.08)}
        actions=[]
        for start in range(0,total,4):
            end,step=start+2,start+4
            native[start:end,10]=.08
            poses[start+1:step+1,1,1]=poses[start,1,1]-.004
            observed=neck._observed_orbit(geometry,dict(base_pose_world=poses[start]),dict(base_pose_world=poses[step]))
            check=dict(outcome='settled',settled_step=step,grippers_after=[True,True],**observed)
            decision=dict(purpose='move',worker=1,support='both',route='clear',views=views,landmark=True,steps=2,action=moves)
            actions.append(dict(start_step=start,action_end_step=end,settled_step=step,neutral_steps=2,
                phase='left_shoulder_orbit',decision=decision,clearance_check=check,applied_action=native[start].reshape(2,9).tolist()))
        stop=dict(purpose='stop',worker=1,support='both',route='unclear',views=views,action=commands)
        actions.append(dict(start_step=total,phase='left_shoulder_orbit',decision=stop,clearance_check=dict(outcome='held'),
                            held_without_motion='the next route was unclear'))
        report=dict(source_check=source,acknowledged_steps=total,left_shoulder_moves=9,left_shoulder_orbit_geometry=geometry,
                    clearance_checks=[a['clearance_check'] for a in actions],closure_evidence=actions[-1]['held_without_motion'])
        grips=np.ones((total,2),dtype=bool)
        episode={'actions':native,'obs/gripper_close_command':grips,'next_obs/gripper_close_command':grips.copy(),
                 'obs/base_pose_world':poses[:-1],'next_obs/base_pose_world':poses[1:]}
        source_meta=recorded.pending_orbit_boundary(report,actions,episode)
        self.assertEqual(source_meta['source_orbit_command'],{'axis':'base_left','sign':1})
        self.assertEqual(source_meta['source_orbit_geometry'],geometry)
        native[2,10]=.08  # The final action is unchanged, but an earlier settle moved.
        with self.assertRaisesRegex(ValueError,'closed-grip settle'):
            recorded.pending_orbit_boundary(report,actions,episode)

    def test_pending_g4_retreat_requires_native_settle_with_both_grips_and_no_release(self):
        native=np.zeros((4,18),dtype=np.float32)
        native[:2,10]=.06
        grips=np.ones((4,2),dtype=bool)
        episode={'actions':native,'obs/gripper_close_command':grips,'next_obs/gripper_close_command':grips.copy()}
        views=['robot_0_wrist','robot_1_wrist']
        edge=dict(views=views,evidence='both supports observed',both_pads_support=True,opposite_stable=True,
                  neck_clear=True,tension_lost=False,retained_after_settle=True)
        source=dict(verdict='retained',verified_support=True,contact_issue='stable',views=views,
                    forearm_evidence=dict.fromkeys(recorded.forearm.SIDES,edge))
        check=dict(outcome='settled',settled_step=4,grippers_after=[True,True],signed_outward_travel_mm=3.0)
        decline_check=dict(outcome='held',phase='release',step=4)
        moved=dict(start_step=0,action_end_step=2,settled_step=4,neutral_steps=2,phase='base_retreat',
                   decision=dict(worker=1,purpose='move',support='both',route='clear'),clearance_check=check,
                   applied_action=native[0].reshape((2,9)).tolist())
        declined=dict(start_step=4,phase='release',held_without_motion='lateral clearance unclear',
                      decision=dict(worker=1,purpose='stop',support='both',route='unclear'),clearance_check=decline_check)
        report=dict(source_check=source,clearance_checks=[check,decline_check],closure_evidence=declined['held_without_motion'])
        recorded.pending_retreat_boundary(report,[moved,declined],episode)
        with self.assertRaises(ValueError):
            recorded.pending_retreat_boundary(report,[moved,dict(declined,action_end_step=5)],episode)
        episode['next_obs/gripper_close_command'][3,0]=False
        with self.assertRaises(ValueError):
            recorded.pending_retreat_boundary(report,[moved,declined],episode)

    def test_timeout_terminal_requires_native_settle_and_recent_support(self):
        step=32
        native=np.zeros((step,18))
        native[26:30,1]=.08
        grips=np.ones((step,2),dtype=bool)
        episode={'actions':native,'next_obs/gripper_close_command':grips}
        action=dict(start_step=26,action_end_step=30,settled_step=step,applied_action=native[26].reshape(2,9))
        views=['robot_0_head','robot_1_head']
        edge=dict(views=views,evidence='both supports independently observed',both_pads_support=True,
                  opposite_stable=True,neck_clear=True,tension_lost=False,retained_after_settle=True)
        review=dict(settled_step=26,source_anchor_lost=False,verified_support=True,contact_issue='stable',
                    views=views,forearm_evidence={side:edge for side in recorded.forearm.SIDES})
        report=dict(last_review=review)
        recorded.timeout_boundary(report,[action],episode,step)
        with self.assertRaises(ValueError):
            recorded.timeout_boundary(dict(last_review=dict(review,settled_step=20)),[action],episode,step)
        with self.assertRaises(ValueError):
            recorded.timeout_boundary(report,[dict(action,settled_step=30)],episode,step)
        grips[-1,0]=False
        with self.assertRaises(ValueError):
            recorded.timeout_boundary(report,[action],episode,step)

    def test_same_lane_continuity_requires_a_true_closed_terminal_and_preserves_only_verified_minima(self):
        self.check_continuity(operator=False)

    def test_operator_exact_terminal_below_minimum_requires_request_single_real_action_and_child_recheck(self):
        self.check_continuity(operator=True)

    def test_automatic_continuity_uses_only_a_closed_cap_and_the_exact_adjacent_run(self):
        self.check_continuity(operator=False,automatic=True)

    def check_continuity(self,operator,automatic=False):
        lanes=((69,'left'),(72,'right')) if automatic else ((47,'left'),(48,'right'))
        for n,lane in lanes:
            with self.subTest(lane=lane),TemporaryDirectory() as tmp:
                out=Path(tmp);run=f'atlas-demo{n:04d}-a01' if automatic else f'atlas-demo{n:04d}-a04'
                step=200 if automatic else 12 if operator else 72;clock=4.
                folder=out/'atlas-continuations'/run;roll=folder/'rollout'
                def put(p,value):
                    p.parent.mkdir(parents=True,exist_ok=True)
                    p.write_bytes(value if isinstance(value,bytes) else json.dumps(value).encode())
                    return checkpoint.sha256(p)
                parent=recorded.SELECTION_PATHS.get(n-2);parent_data=dict(source_gate='carried_to_hands',source_step=43,
                    source_run=f'atlas-demo{n-2:04d}-a01',slot_sha256='b'*64,wrist_levels=dict.fromkeys(recorded.forearm.SIDES,0))
                if automatic:
                    stem=('atlas-demo0067-a02-for-0069-a01' if n==69 else 'atlas-demo0070-a01-auto-for-0072-a01')
                    parent=recorded.CONTINUITY_DIR/(stem+'.json')
                    parent_data.update(terminal_continuity=True,branch_lane=lane,target_run=run)
                parent_sha=put(out/parent,parent_data)
                key=f'terminal-{step:06d}';slot=roll/'checkpoints'/key/f'slot_{key}.npz'
                slot_sha=put(slot,b'actual final topology in fixture')
                receipt_sha=put(slot.parent/'receipt.json',dict(schema='phyrc-held-checkpoint-v1',key=key,
                    run_id=run,source_group=sources.ORIGIN,observation_step=step,episode_tick=step*12,
                    simulation_time_s=clock,world_time_s=clock,slot_path='/output/'+slot.relative_to(out).as_posix(),
                    slot_sha256=slot_sha,slot_bytes=slot.stat().st_size,source_files_sha256={
                        name:checkpoint.sha256(checkpoint.ROOT/name) for name in checkpoint.SOURCE_FILES}))
                frame=folder/'frames'/f'{step:06d}.jpg';frame_sha=put(frame,b'actual final cameras')
                terminal=dict(saved=True,step=step,sha256=slot_sha)
                put(folder/'terminal-slot.json',dict(terminal,schema='phyrc-atlas-terminal-slot-v1',run_id=run,
                    simulation_time_s=clock,source_group=sources.ORIGIN,physically_verified_end=False,
                    slot_path=slot.relative_to(out).as_posix(),frame_sha256=frame_sha,receipt_sha256=receipt_sha))
                views=['robot_0_head','robot_1_head']; levels=dict.fromkeys(recorded.forearm.SIDES,0)
                edge=dict(views=views,evidence='both supports independently observed',both_pads_support=True,
                          opposite_stable=True,neck_clear=True,tension_lost=False,retained_after_settle=True)
                review=dict(views=views,verified_support=True,contact_issue='stable',source_anchor_lost=False,
                    wrist_levels=dict(left_wrist=1,right_wrist=0),garment_entry_levels=levels,
                    forearm_positions=dict(left_wrist=.1,right_wrist=0.),forearm_evidence={s:edge for s in levels},
                    start_step=step-6,action_end_step=step-2,settled_step=step,draw_side='left_wrist')
                native=np.zeros((step,18))
                actions=[]
                for start in range(step%6,step,6):
                    native[start:start+4,4]=.08
                    actions.append(dict(start_step=start,action_end_step=start+4,settled_step=start+6,
                        applied_action=native[start].reshape(2,9).tolist(),decision=dict(purpose='draw_elbowward')))
                actions[-1]['independent_review']=review
                actions.append(dict(decision=dict(purpose='draw_elbowward'),held_without_motion='rejected proposal at boundary'))
                actions_sha=put(folder/'actions.json',actions)
                with h5py.File(roll/'policy.hdf5','w') as h:
                    e=h.create_group('data/demo_0');e['actions']=native;obs=e.create_group('next_obs')
                    obs['simulation_time_s']=np.full((step,1),clock)
                    for k in recorded.practice.POSE_FIELDS:
                        obs[k]=np.ones((step,2,1 if k=='gripper_close_command' else 7))
                audit_sha=put(roll/'audit.hdf5',b'audit')
                counts=dict(active_draw_transitions=step*2//3,draw_settle_transitions=step//3,draw_window_transitions=step)
                qc=dict(quality_passed=True,validated_transitions=step,total_transitions=step,draw_window=counts,
                    sha256={'policy.hdf5':checkpoint.sha256(roll/'policy.hdf5'),'audit.hdf5':audit_sha})
                put(roll/'validation.json',qc)
                report=dict(schema='phyrc-atlas-paired-branch-v1',branch_lane=lane,source_group=sources.ORIGIN,
                    run_id=run,finished_utc='closed',physical_started=True,capture_qc=True,actions_sha256=actions_sha,
                    acknowledged_steps=step,acknowledged_simulation_time_s=clock,terminal_slot=terminal,
                    source_slot_sha256=parent_data['slot_sha256'],source_run=parent_data['source_run'],
                    source_step=parent_data['source_step'],source_gate=parent_data['source_gate'],
                    source_identity_sha256=parent_sha,parent_source=parent.as_posix(),parent_source_sha256=parent_sha,
                    last_review=review,status='visual_plateau',closure_reason='independent_visual_plateau',
                    closure_evidence='same edge remained stationary',draw_summary=counts,
                    plan_hold=dict(step=step,outcome='plateau',status='released',frame_sha256=frame_sha,
                                   evidence='same edge remained stationary'))
                put(folder/'report.json',report)
                original=sources.read_source
                with patch.object(recorded.practice,'OUT',out),patch.object(sources,'read_source',
                        side_effect=lambda path:parent_data if path==out/parent else original(path)):
                    if automatic:
                        report.update(activity='closed',status='budget_exhausted',
                                      closure_reason='operator_transition_limit',max_transitions=step)
                        target=f'atlas-demo{n+2:04d}-a01'
                        for change in (dict(activity='running'),dict(max_transitions=199),dict(acknowledged_steps=199),
                                       dict(closure_reason='operator_requested_stop'),dict(branch_lane='opposite'),
                                       dict(parent_source=str(out/parent)),dict(parent_source='../'+parent.as_posix())):
                            put(folder/'report.json',dict(report,**change))
                            with self.assertRaises(ValueError): recorded.freeze_automatic_terminal(out,run,target)
                        put(folder/'report.json',report)
                        for bad in (run,f'atlas-demo{n+1:04d}-a01',f'atlas-demo{n+2:04d}-a02'):
                            with self.assertRaises(ValueError): recorded.freeze_automatic_terminal(out,run,bad)
                        parent_data['target_run']=target
                        with self.assertRaises(ValueError): recorded.freeze_automatic_terminal(out,run,target)
                        parent_data['target_run']=run
                        frozen=recorded.freeze_automatic_terminal(out,run,target)
                        self.assertEqual(frozen,out/recorded.CONTINUITY_DIR/f'{run}-auto-for-{n+2:04d}-a01.json')
                        data=original(frozen)
                        self.assertTrue(data['automatic_continuity'] and data['recheck_terminal_support'])
                        self.assertFalse(data['operator_selected'] or data['physically_verified_end'])
                        self.assertNotIn('operator_selection',data)
                        self.assertEqual((data['target_run'],data['source_step'],data['wrist_levels']),(target,step,levels))
                        self.assertEqual(recorded.freeze_automatic_terminal(out,run,target),frozen)
                        put(frame,b'changed native boundary')
                        with self.assertRaises(ValueError): original(frozen)
                        continue
                    if operator:
                        path=folder/recorded.OPERATOR_CLOSE
                        request=dict(schema='phyrc-atlas-operator-close-v1',request_id='0123456789abcdef'*2,
                            run_id=run,request_step=step-6,max_additional_actions=1,status='requested',
                            requested_utc='2026-12-01T00:00:00+00:00')
                        put(path,request)
                        self.assertEqual(recorded.operator_close_request(folder),request)
                        # Last physical ACK survived the stop, while the independent read of that frame did not.
                        del actions[-2]['independent_review']
                        report.update(status='stopped_by_window',closure_reason=None,plan_hold={},
                            last_review=dict(review,settled_step=step-6),actions_sha256=put(folder/'actions.json',actions))
                        put(folder/'report.json',report)
                        with self.assertRaisesRegex(ValueError,'does not match'): recorded.freeze_lane_terminal(out,run)
                        ack=dict(request,status='acknowledged',target_step=step,action_start_step=step-6,
                                 action_end_step=step-2,frame_sha256=frame_sha,acknowledged_utc='2026-12-01T00:01:00+00:00')
                        for bad in (dict(frame_sha256='0'*64),dict(run_id='another-run'),
                                    dict(request_step=0,action_start_step=0),dict(no_safe_final_action=True),
                                    dict(action_end_step=step-1),dict(acknowledged_utc='2026-11-01T00:01:00+00:00')):
                            put(path,dict(ack,**bad))
                            with self.assertRaises(ValueError): recorded.freeze_lane_terminal(out,run)
                        put(path,dict(ack,request_step=step,action_start_step=step,action_end_step=step,no_safe_final_action=True))
                        idem=recorded._continuity_evidence(out,run)
                        self.assertEqual(idem['source_step'],step)
                        put(path,ack)
                        put(folder/'report.json',dict(report,plan_hold=dict(step=step,outcome='blocked')))
                        with self.assertRaisesRegex(ValueError,'hazard'): recorded.freeze_lane_terminal(out,run)
                        put(folder/'report.json',report)
                        command=actions[-2]['applied_action'][0][4]
                        actions[-2]['applied_action'][0][4]=command*2
                        put(folder/'report.json',dict(report,actions_sha256=put(folder/'actions.json',actions)))
                        with self.assertRaisesRegex(ValueError,'HDF5'): recorded.freeze_lane_terminal(out,run)
                        actions[-2]['applied_action'][0][4]=command
                        report['actions_sha256']=put(folder/'actions.json',actions)
                        put(folder/'report.json',report)
                        selected=recorded.freeze_lane_terminal(out,run)
                        data=original(selected)
                        self.assertEqual(data['operator_request_sha256'],checkpoint.sha256(path))
                        self.assertTrue(data['operator_selected'] and data['recheck_terminal_support'] and data['post_action_review_pending'])
                        self.assertEqual((data['slot_sha256'],data['reference_review'],data['source_step']),(slot_sha,{},step))
                        self.assertEqual((data['wrist_levels'],data['covered_white_stripes'],data['physically_verified_end']),(levels,{},False))
                        continue
                    for change in (dict(status='error'),dict(acknowledged_steps=0),dict(branch_lane='opposite'),
                            dict(closure_reason='independent_no_safe_path'),dict(source_slot_sha256='other'),
                            dict(plan_hold=dict(report['plan_hold'],frame_sha256='other'))):
                        put(folder/'report.json',dict(report,**change))
                        with self.assertRaises(ValueError): recorded.freeze_lane_terminal(out,run)
                    put(folder/'report.json',report)
                    gain_path=folder/'end-source.json'
                    gained=dict(parent_data,kind='verified_end',source_run=run,source_step=step-6,
                        source_frame_sha256='a'*64,source_gate='carried_to_hands',parent_source=parent.as_posix(),
                        parent_source_sha256=parent_sha,wrist_levels=review['wrist_levels'],forearm_positions=review['forearm_positions'])
                    put(folder/'report.json',dict(report,verified_end_source=gain_path.relative_to(out).as_posix(),
                        verified_end_source_sha256=put(gain_path,gained)))
                    with patch.object(sources,'read_source',side_effect=lambda path:gained if path==gain_path else parent_data):
                        retained=recorded._continuity_evidence(out,run)
                        self.assertEqual((retained['wrist_levels'],retained['forearm_positions']),
                                         (review['wrist_levels'],review['forearm_positions']))
                        gained['forearm_positions']=dict(left_wrist=.3,right_wrist=0.)
                        with self.assertRaisesRegex(ValueError,'verified donor relationship'):
                            recorded._continuity_evidence(out,run)
                    put(folder/'report.json',report)
                    path=recorded.freeze_lane_terminal(out,run)
                    self.assertEqual(path,out/recorded.CONTINUITY_DIR/(run+'.json'))
                    restored=original(path)
                    self.assertFalse(restored['operator_selected'] or restored['physically_verified_end'])
                    self.assertTrue(restored['terminal_continuity'] and restored['recheck_terminal_support'])
                    self.assertEqual((restored['wrist_levels'],restored['forearm_positions']),(levels,recorded.forearm.EMPTY))
                    self.assertEqual(recorded.freeze_lane_terminal(out,run).read_bytes(),path.read_bytes())
                    put(frame,b'different camera')
                    with self.assertRaisesRegex(ValueError,'receipt, clock or camera'): original(path)

    def test_only_the_selected_original_slot_matches_its_final_validated_policy_and_review(self):
        for number in (37,45,46):
            with self.subTest(number=number):
                self.check_selected(number)

    def check_selected(self,number):
        extended=number in recorded.PAIRED_SELECTIONS
        run=f'atlas-demo{number:04d}-a01'
        step=recorded.PAIRED_SELECTIONS[number][0] if extended else 9
        with TemporaryDirectory() as tmp:
            out = Path(tmp)/'output'
            folder = out/'atlas-continuations'/run
            capture = folder/'rollout'
            key = f'terminal-{step:06d}'
            slot = capture/'checkpoints'/key/f'slot_{key}.npz'
            def put(path, data):
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(data if isinstance(data,bytes) else json.dumps(data).encode())
                return checkpoint.sha256(path)

            slot_hash = put(slot,b'physical terminal')
            clock = 13.925
            source_group = sources.ORIGIN
            receipt_sha = put(slot.parent/'receipt.json',dict(schema='phyrc-held-checkpoint-v1',key=key,
                run_id=run,source_group=source_group,observation_step=step,episode_tick=12*step,simulation_time_s=clock,
                world_time_s=clock,slot_path='/output/'+slot.relative_to(out).as_posix(),slot_sha256=slot_hash,
                slot_bytes=slot.stat().st_size,source_files_sha256={name:checkpoint.sha256(checkpoint.ROOT/name)
                                                               for name in checkpoint.SOURCE_FILES}))
            frame_sha = put(folder/'frames'/f'{step:06d}.jpg',b'final original camera')
            claim = dict(saved=True,step=step,sha256=slot_hash)
            put(folder/'terminal-slot.json',dict(**claim,schema='phyrc-atlas-terminal-slot-v1',run_id=run,
                source_group=source_group,simulation_time_s=clock,physically_verified_end=False,
                slot_path=slot.relative_to(out).as_posix(),frame_sha256=frame_sha,receipt_sha256=receipt_sha))
            parent = recorded.PAIRED_SELECTIONS[number][2] if extended else 'atlas-branches/sources/26-prefix-239.json'
            parent_hash = put(out/parent,{})
            report = dict(finished_utc='closed',capture_qc=True,status='budget_exhausted' if extended else 'uncertain',run_id=run,
                acknowledged_steps=step,acknowledged_simulation_time_s=clock,terminal_slot=claim,
                parent_source=parent,parent_source_sha256=parent_hash,start_gate='carried_to_hands',
                last_review=dict(settled_step=step,verified_support=True,wrist_levels=dict(left_wrist=0,right_wrist=0)))
            native=np.zeros((step,18))
            if extended:
                views=['robot_0_head','robot_1_head']
                edge=dict(views=views,evidence='opposite supported hem retained in both views',both_pads_support=True,
                          opposite_stable=True,neck_clear=True,tension_lost=False,retained_after_settle=True)
                report['last_review'].update(views=views,forearm_evidence={s:dict(edge) for s in recorded.forearm.SIDES},
                    start_step=step-4,action_end_step=step-2,source_anchor_lost=False,contact_issue='stable')
                native[step-4:step-2,4]=-.08
                action=dict(start_step=step-4,action_end_step=step-2,settled_step=step,
                    decision=dict(purpose='draw_elbowward'),applied_action=native[step-4].reshape(2,9).tolist(),
                    independent_review=report['last_review'])
                report.update(physical_started=True,closure_reason='draw_window_without_further_progress',
                    source_group=source_group,source_identity_sha256=parent_hash,actions_sha256=put(folder/'actions.json',[action]))
            put(folder/'report.json',report)
            policy = capture/'policy.hdf5'
            with h5py.File(policy,'w') as h:
                episode = h.create_group('data/demo_0')
                episode['actions'] = native
                obs = episode.create_group('next_obs')
                obs['simulation_time_s'] = np.full((step,1),clock)
                for name in recorded.practice.POSE_FIELDS:
                    obs[name] = np.ones((step,2,1 if name=='gripper_close_command' else 7))
            audit_sha = put(capture/'audit.hdf5',b'audit')
            put(capture/'validation.json',dict(quality_passed=True,validated_transitions=step,total_transitions=step,
                sha256={'policy.hdf5':checkpoint.sha256(policy),'audit.hdf5':audit_sha}))
            with (patch.object(recorded.practice,'OUT',out),patch.object(recorded,'SLOT_SHA256',slot_hash),
                  patch.dict(recorded.PAIRED_SELECTIONS, {number:(step,slot_hash,parent,parent_hash)} if extended else {})):
                path = recorded.create_source(number)
                self.assertEqual(path.stat().st_mode & 0o777,0o440)
                data = sources.read_source(path)
                self.assertEqual((data['kind'],data['source_step'],data['slot_observation_step']),
                                 ('recorded_terminal',step,step))
                self.assertFalse(data['physically_verified_end'])
                self.assertEqual(recorded.create_source(number).read_bytes(),path.read_bytes())
                with self.assertRaisesRegex(ValueError,'descriptor differs'):
                    recorded.validate(path,dict(data,source_gate='one_wrist'))
                if extended:
                    self.assertTrue(data['recheck_terminal_support'])
                    self.assertTrue(recorded.supported_boundary(report['last_review'],[True,True]))
                    self.assertFalse(recorded.supported_boundary(report['last_review'],[True,False]))
                    report['last_review']['forearm_evidence']['left_wrist']['neck_clear']=False
                    put(folder/'report.json',report)
                    with self.assertRaisesRegex(ValueError,'intact'):
                        sources.read_source(path)
                    report['last_review']['forearm_evidence']['left_wrist']['neck_clear']=True
                report['last_review']['wrist_levels']['left_wrist'] = 3
                put(folder/'report.json',report)
                with self.assertRaisesRegex(ValueError,'settled review'):
                    sources.read_source(path)
