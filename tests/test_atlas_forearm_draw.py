from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock,patch

import numpy as np

from participant.collection import atlas_forearm_draw as forearm, atlas_wrist_micro as micro, named_actions
from participant.ops import atlas_branch as branch, atlas_gate_practice as gates, atlas_restore_practice as practice
from participant.ops import atlas_plan_hold


def observation(before=.2,immediate=.26,settled=.25):
    return dict(draped_at_wrist=True,both_pads_support=True,opposite_stable=True,neck_clear=True,tension_lost=False,
        path_clear=True,edge_traced_on_limb=True,retained_after_settle=True,edge_kind='hem',before_fraction=before,
        immediate_fraction=immediate,settled_fraction=settled,working_robot=0,draw_axis='arm_extension',draw_sign=-1,
        views=['robot_0_head','robot_0_wrist'],evidence='The actual yellow-blue edge crosses the next forearm stripe.')


def cue(left=None,right=None,comparison=False):
    sides=dict(left_wrist=left or observation(),right_wrist=right or dict(observation(.1,.1,.1),working_robot=1))
    views={'robot_0_head','robot_0_wrist'}
    positions,allowed=forearm.assess(sides,views,comparison=comparison)
    return dict(views=list(views),evidence='two supported, covered wrists',contact_issue='occluded_lip',
        verified_support=True,safe_next_sides=[],wrist_levels=dict.fromkeys(forearm.SIDES,0),
        physical_gain=False,target_attained=False,forearm_evidence=sides,draw_sides=allowed,forearm_positions=positions)


class ForearmDrawTests(unittest.TestCase):
    def test_same_white_stripe_narrows_across_actions_then_yellow_hem_covers_after_settle(self):
        with TemporaryDirectory() as tmp,patch.object(practice,'OUT',Path(tmp)):
            folder=practice.OUT/'atlas-continuations/atlas-demo0047-a01'
            (folder/'frames').mkdir(parents=True)
            for step in range(13):
                (folder/'frames'/f'{step:06d}.jpg').write_bytes(f'five cameras at {step}'.encode())
            action=np.zeros((2,9));action[0,4]=-.1
            decision=dict(purpose=forearm.PURPOSE,side='left_wrist',prediction='follow same white stripe')
            w=dict(ordinal=2,before='visible',immediate='visible',settled='visible',
                gap_after_motion='narrower',gap_after_settle='narrower',same_yellow_hem_and_stripe=True,
                body_registered=True,other_occlusion_excluded=True,same_anchor_gap_retained=False,
                reference_ordinal=0,reference_covered_in_all_panels=False,views=observation()['views'])
            def proof(**changes):
                return cue(dict(observation(-1,-1,-1),white_stripe=dict(w,**changes)))
            report=dict(target='one_wrist',source_gate='carried_to_hands',start_levels=dict.fromkeys(forearm.SIDES,0))
            def run(start,review,delta=.001):
                with patch.object(branch,'check_views',return_value=review) as judge:
                    result=branch.interval(folder,{},report,decision,start,start+2,start+4,action,{'grasp_pose_base':[[delta,0,0],[0,0,0]]})
                return result,[p.name for p in judge.call_args.args[1]]
            first,_=run(0,proof())
            self.assertEqual(first['white_stripe_progress']['left_wrist']['state'],'narrowing')
            self.assertFalse(first['branch_advance'])
            self.assertFalse(first['white_stripe_progress']['left_wrist']['cumulative'])
            second,frames=run(4,proof(gap_after_motion='unchanged',gap_after_settle='unchanged',same_anchor_gap_retained=True))
            self.assertEqual(frames,['000004.jpg','000006.jpg','000008.jpg','000000.jpg'])
            self.assertTrue(second['white_stripe_progress']['left_wrist']['cumulative'])
            self.assertFalse(second['branch_advance'])
            self.assertFalse(second['white_stripe_progress']['left_wrist']['new_narrowing'])
            # Beyond the 70-transition floor, an additional registered advance can extend the same episode.
            budget=dict(applied=20,draw_limit=20,decision_limit=21,draw_window_transitions=80)
            def extend(review):
                forearm.renew_narrowing(budget,dict(review,applied_draw={'measured':True}),'left_wrist',21)
            extend(second)
            self.assertNotIn('narrowing_extensions',budget)
            fresh,_=run(4,proof(same_anchor_gap_retained=True))
            self.assertFalse(fresh['branch_advance'])
            self.assertEqual(fresh['white_stripe_frame_sha256']['4'],branch.sources.sha256(folder/'frames/000004.jpg'))
            extend(fresh)
            extend(fresh)
            self.assertEqual((budget['draw_limit'],budget['decision_limit'],budget['narrowing_extensions']),(28,33,1))
            crossed,_=run(8,proof(immediate='partly_covered',settled='yellow_hem_covers',same_anchor_gap_retained=True))
            finding=crossed['white_stripe_progress']['left_wrist']
            self.assertEqual((finding['state'],finding['ordinal']),('covered',2))
            self.assertTrue(crossed['white_stripe_advance'] and crossed['branch_advance'])
            self.assertFalse(crossed['forearm_advance'])
            self.assertEqual(crossed['earned_forearm_positions'],forearm.EMPTY)
            self.assertEqual((crossed['earned_gate'],crossed['verdict']),('carried_to_hands','uncertain'))
            earned=crossed['covered_white_stripes']
            self.assertEqual(branch.sources.stripe_frames(practice.OUT,earned)['left_wrist'],folder/'frames/000008.jpg')
            for changes in (dict(ordinal=0),dict(before='unobservable'),dict(immediate='unobservable'),
                    dict(views=['robot_0_head']),dict(same_yellow_hem_and_stripe=False),
                    dict(body_registered=False),dict(other_occlusion_excluded=False)):
                invalid,_=run(0,proof(settled='yellow_hem_covers',**changes))
                self.assertFalse(invalid['branch_advance'],changes)
            motionless,_=run(0,proof(settled='yellow_hem_covers'),delta=0)
            self.assertFalse(motionless['branch_advance'])
            run(0,proof())
            switched,_=run(4,proof(ordinal=3,same_anchor_gap_retained=True,gap_after_motion='unchanged',gap_after_settle='unchanged'))
            self.assertEqual(switched['white_stripe_progress']['left_wrist']['state'],'unchanged')
            self.assertFalse(switched['white_stripe_progress']['left_wrist']['cumulative'])
            report['best_covered_white_stripes']=earned
            missed,_=run(8,proof(ordinal=3,settled='yellow_hem_covers',reference_ordinal=1,reference_covered_in_all_panels=True))
            self.assertFalse(missed['branch_advance'])
            (folder/'frames/000008.jpg').write_bytes(b'substituted')
            with self.assertRaisesRegex(ValueError,'native boundary'):
                run(8,proof())

    def test_physical_draw_window_excludes_other_ticks_and_continues_on_retained_gain(self):
        def pose(step):
            xyz=[[step*.001,0,1,1,0,0,0]]*2
            return dict(simulation_time_s=step*.05,base_pose_world=xyz,grasp_pose_base=xyz,gripper_close_command=[True,True])
        for gain_at_floor in (False,True):
            with self.subTest(gain_at_floor=gain_at_floor),TemporaryDirectory() as tmp:
                folder=Path(tmp)
                frames=folder/'frames'
                frames.mkdir()
                class Sim:
                    observation_step=0
                    def dispatch(self,tool,args):
                        if tool=='act':
                            self.observation_step+=args['steps']
                            (frames/f'{self.observation_step:06d}.jpg').write_bytes(b'boundary')
                            return dict(active=True,observation=pose(self.observation_step))
                        if tool=='save_checkpoint':
                            return dict(checkpoint=dict(observation_step=self.observation_step,simulation_time_s=self.observation_step*.05))
                        return {}
                blocked=cue(dict(observation(),path_clear=False),dict(observation(),path_clear=False))
                report=dict(branch_source=True,run_id='trial',target='one_wrist',source_check=blocked,
                            wrist_policy=micro.VERSION,source_reference_frame='old.jpg',max_decisions=12)
                def decide(prompt,images,schema):
                    summary=report['draw_summary']
                    number=report.get('decision_count',0)
                    completed=summary['applied']
                    side=forearm.SIDES[completed%2]
                    a=np.zeros((2,9))
                    purpose='observe' if number==0 else 'recover' if number==1 else forearm.PURPOSE
                    steps=1
                    if purpose=='recover':
                        a[0,4]=-.05
                    if purpose==forearm.PURPOSE:
                        steps=4 if completed%2 else 2
                        if number!=2:  # Reject a draw labeled as motion with all-zero commands.
                            a[completed%2,4]=-.10
                    return dict(decision=dict(steps=steps,side=side,purpose=purpose,proof_robot=completed%2,
                        prediction='follow the supported edge to the next stripe',reason='visible clearance',
                        source_contact='retained',views=observation()['views'],**{'continue':True},
                        action={r:dict(zip(named_actions.CHANNELS,row.tolist())) for r,row in zip(named_actions.ROBOTS,a)}))
                def review(folder,source,report,decision,start,immediate,settled,action,physical):
                    summary=report['draw_summary']
                    newly_retained=gain_at_floor and summary['draw_window_transitions']==70
                    return dict(blocked if decision['purpose']=='observe' else cue(),verdict='uncertain',
                        forearm_advance=newly_retained,branch_advance=newly_retained,earned_gate='carried_to_hands',
                        earned_forearm_positions=dict(left_wrist=.21,right_wrist=.23))
                sim=Sim()
                items=[]
                actor=Mock()
                actor.invoke.side_effect=decide
                reviewed_windows=[]
                def reassess(folder,report,source,actions,start,reason):
                    window=report['draw_summary']['draw_window_transitions']
                    reviewed_windows.append(window)
                    result='continue' if window==70 else 'plateau'
                    return dict(outcome=result,evidence='two controlled lines compared in the same views',cue=cue())
                with patch.object(practice,'wait_for_fresh'),patch.object(gates,'prepare_observation',return_value=({},[])),patch(
                        'participant.ops.atlas_visual_skills.context',return_value=('',[],[])),patch.object(branch,'interval',side_effect=review),patch.object(
                        atlas_plan_hold,'reassessment_hold',side_effect=lambda f,r,s,c,e,p,**kw: e()),patch.object(branch,'reassess_draw_plan',side_effect=reassess):
                    outcome=gates.run_decisions(folder,dict(gate='carried_to_hands'),actor,sim,pose(0),report,items)
                self.assertEqual(outcome,'visual_plateau')
                self.assertEqual(report['closure_reason'],'independent_visual_plateau')
                self.assertEqual(reviewed_windows,[110] if gain_at_floor else [70,110])
                summary=report['draw_summary']
                applied=[i for i in items if i['decision']['purpose']==forearm.PURPOSE and 'applied_action' in i]
                self.assertEqual(summary['minimum_draw_transitions'],70)
                self.assertEqual(summary['applied'],22)
                self.assertEqual(summary['active_draw_transitions'],sum(i['action_end_step']-i['start_step'] for i in applied))
                self.assertEqual(summary['draw_settle_transitions'],2*len(applied))
                self.assertEqual(summary['draw_window_transitions'],110)
                self.assertEqual(sim.observation_step,summary['draw_window_transitions']+6)
                self.assertIn('held_without_motion',items[2])
                self.assertTrue(all(i['independent_review'] for i in applied))
                self.assertEqual(summary['extensions'],int(gain_at_floor))

    def test_partial_draw_and_settle_receipts_count_only_new_acknowledged_ticks(self):
        summary=dict(attempts=[],applied=0,settled=0,active_draw_transitions=0,draw_settle_transitions=0)
        with self.assertRaises(ValueError):
            forearm.record_draw_ack(summary,'left_wrist',48,48)
        forearm.record_draw_ack(summary,'left_wrist',48,49)
        self.assertEqual((summary['draw_window_transitions'],summary['settled']),(1,0))
        forearm.record_draw_ack(summary,'left_wrist',48,50)
        forearm.record_draw_ack(summary,'left_wrist',48,50,51)
        forearm.record_draw_ack(summary,'left_wrist',48,50,51)
        self.assertNotIn('settled_step',summary['attempts'][0])
        self.assertEqual((summary['draw_window_transitions'],summary['settled']),(3,0))
        forearm.record_draw_ack(summary,'left_wrist',48,50,52,complete=True)
        forearm.record_draw_ack(summary,'left_wrist',48,50,52,complete=True)
        # Even a longer neutral hold at that same draw boundary cannot raise the credit past two.
        forearm.record_draw_ack(summary,'left_wrist',48,50,60,complete=True)
        self.assertEqual((summary['active_draw_transitions'],summary['draw_settle_transitions']),(2,2))
        self.assertEqual((summary['applied'],summary['settled'],summary['draw_window_transitions']),(1,1,4))

    def test_retained_new_stations_renew_both_windows_without_limit_on_continuing_progress(self):
        summary=dict(progress_positions=forearm.EMPTY.copy(),extensions=0,draw_limit=8,decision_limit=12,applied=0)
        for i in range(1,16):
            side=forearm.SIDES[i%2]
            levels=dict(summary['progress_positions'])
            levels[side]=round(levels[side]+.03,2)
            proof=dict(earned_forearm_positions=levels,branch_advance=True,forearm_advance=True,verified_support=True)
            summary['applied']=i
            forearm.renew(summary,proof,side,i+1,i*4)
            self.assertEqual(summary['extensions'],i)
            self.assertGreater(summary['draw_limit'],i)
            self.assertGreater(summary['decision_limit'],i+1)
            old=dict(summary)
            forearm.renew(summary,proof,side,i+2,i*4+3)
            self.assertEqual(summary,old)
            new=dict(levels);new[side]+=.01
            for change in ({'verified_support':False},{'forearm_advance':False},{'branch_advance':False}):
                forearm.renew(summary,dict(proof,earned_forearm_positions=new,**change),side,i+3,i*4+6)
                self.assertEqual(summary,old)
        self.assertEqual((summary['decision_limit'],summary['draw_limit']),(28,23))

    def test_two_real_draws_can_accumulate_one_percent_each_on_same_recorded_edge(self):
        action=np.zeros((2,9));action[0,4]=-.10
        physical={'grasp_pose_base':[[.001,0,0],[0,0,0]]}
        d=dict(purpose=forearm.PURPOSE,side='left_wrist',prediction='follow the marked stripe')
        def test(continuous=True,second_before=.21):
            report=dict(target='one_wrist',source_gate='carried_to_hands',start_levels=dict.fromkeys(forearm.SIDES,0),
                        start_forearm_positions={'left_wrist':.2,'right_wrist':.1})
            with patch.object(branch,'check_views',side_effect=[cue(observation(.20,.21,.21)),
                    cue(dict(observation(second_before,.22,.22),matches_prior_anchor_edge=continuous))]) as judge:
                first=branch.interval(Path('/tmp/branch'),{},report,d,0,2,4,action,physical)
                second=branch.interval(Path('/tmp/branch'),{},report,d,4,6,8,action,physical)
            self.assertFalse(first['branch_advance'])
            self.assertEqual([int(p.stem) for p in judge.call_args.args[1]],[0,4,6,8])
            return second
        self.assertEqual(test()['forearm_advance_mode'],'cumulative')
        self.assertFalse(test(False)['branch_advance'])
        self.assertFalse(test(True,.22)['branch_advance'])

    def test_intermediate_anatomical_gate_saves_resumes_and_reviews_next_target_in_place(self):
        for gate,target,next_target in (('carried_to_hands','one_wrist','both_wrists'),
                ('one_wrist','both_wrists','one_elbow'),('both_wrists','one_elbow','both_elbows')):
            with self.subTest(gate=gate),TemporaryDirectory() as tmp:
                folder=Path(tmp);(folder/'frames').mkdir()
                (folder/'frames/000003.jpg').write_bytes(b'settled proof')
                ops=[]
                class Sim:
                    observation_step=0
                    def dispatch(self,tool,args):
                        ops.append(tool)
                        if tool=='act':
                            self.observation_step+=args['steps']
                            coord=float(self.observation_step)*.001
                            return dict(active=True,observation=dict(simulation_time_s=self.observation_step*.05,
                                base_pose_world=[[coord,0,0,1,0,0,0]]*2,grasp_pose_base=[[coord,0,0,1,0,0,0]]*2,
                                gripper_close_command=[True,True]))
                        if tool=='save_checkpoint':
                            return dict(checkpoint=dict(observation_step=self.observation_step,simulation_time_s=self.observation_step*.05))
                        return {}
                cam=observation()['views']
                def decide(purpose,amount):
                    a=np.zeros((2,9));a[0,4]=amount
                    return dict(steps=1,side='left_wrist',purpose=purpose,proof_robot=0,prediction='observe checked edge',
                        source_contact='retained',views=cam,**{'continue':True},
                        action={r:dict(zip(named_actions.CHANNELS,row.tolist())) for r,row in zip(named_actions.ROBOTS,a)})
                src=dict(cue(),safe_next_sides=['left_wrist'])
                actor=Mock()
                actor.invoke.side_effect=[dict(decision=decide(forearm.PURPOSE if target=='one_elbow' else 'insert',-.09)),
                                          dict(decision=decide('observe',0))]
                reviews=[]
                def judge(folder,source,report,decision,start,immediate,settled,action,physical):
                    reviews.append(report['target'])
                    return dict(cue(),draw_sides=[],branch_advance=len(reviews)==1,forearm_advance=False,
                        verdict='retained' if len(reviews)==1 else 'uncertain',earned_gate=target,
                        contact_issue='stable' if len(reviews)==1 else 'unsafe',settled_step=settled)
                report=dict(branch_source=True,run_id='atlas-demo0043-a01',target=target,source_gate=gate,source_check=src,
                            wrist_policy=micro.VERSION,source_reference_frame='old.jpg',max_decisions=1)
                checkpoint=dict(gate=gate)
                obs=dict(gripper_close_command=[True,True],base_pose_world=[[0,0,0,1,0,0,0]]*2,
                         grasp_pose_base=[[0,0,0,1,0,0,0]]*2,simulation_time_s=0.)
                with patch.object(gates,'prepare_observation',return_value=({},[])),patch.object(practice,'wait_for_fresh'),patch(
                        'participant.ops.atlas_visual_skills.context',return_value=('',[],[])),patch.object(branch,'interval',side_effect=judge):
                    gates.run_decisions(folder,checkpoint,actor,Sim(),obs,report,[])
                self.assertEqual(reviews,[target,next_target])
                self.assertEqual(ops,['act','act','hold','save_checkpoint','resume','act','act'])
                self.assertEqual(report['gate_transitions'],[dict(step=3,attained=target,next_target=next_target)])
                self.assertEqual((report['source_gate'],checkpoint['gate'],report['acknowledged_steps']),(gate,gate,6))
                prompt,_,schema=actor.invoke.call_args.args
                self.assertIn(gates.GATES[next_target],prompt)
                self.assertNotIn('6–12 step setup',prompt)
                self.assertNotIn('At most eight decisions',prompt)
                self.assertLessEqual(schema['properties']['steps']['maximum'],4)

    def test_occluded_cuff_allows_only_reviewed_single_axis_pair_closed_and_clear(self):
        a=np.zeros((2,9));a[0,4]=-.1
        current=cue()
        args=dict(purpose=forearm.PURPOSE,side='left_wrist',cue=current,closed_grips=[True,True],draw_enabled=True)
        micro.validate(a,2,**args)
        micro.validate(a,4,**dict(args,extended_draw=True))
        with self.assertRaises(ValueError):
            micro.validate(a,3,**args)
        micro.validate(a,2,**dict(args,previous_side='left_wrist',cue=cue(right=dict(observation(),draped_at_wrist=False))))
        for vector,kwargs in ((-a,{}),(a,dict(previous_side='left_wrist')),(a,dict(closed_grips=[True,False])),
                (a,dict(draw_enabled=False)),(np.roll(a,1,axis=1),{}),(a,dict(cue=cue(dict(observation(),neck_clear=False)))),
                (a,dict(cue=cue(dict(observation(),draped_at_wrist=False))))):
            with self.assertRaises(ValueError):
                micro.validate(vector,2,**dict(args,**kwargs))

    def test_unmeasured_draw_needs_a_changed_feasible_test(self):
        action=np.zeros((2,9));action[0,4]=-.06
        reviewed=cue(right=dict(observation(),path_clear=False))
        reviewed.update(action_side='left_wrist',applied_draw=dict(robot=0,axis='arm_extension',
                        amount=-.06,steps=1,measured=False))
        args=dict(purpose=forearm.PURPOSE,side='left_wrist',cue=reviewed,previous_side='left_wrist',
                  closed_grips=[True,True],draw_enabled=True)
        with self.assertRaisesRegex(ValueError,'increase the magnitude'):
            micro.validate(action,1,**args)
        micro.validate(action,2,**args)
        micro.validate(action*2,1,**args)
        reviewed['applied_draw']['measured']=True
        micro.validate(action,1,**args)

    def test_position_is_measured_against_stripes_and_cold_requires_all_panels(self):
        self.assertEqual(cue(comparison=True)['forearm_positions']['left_wrist'],.2)
        action=np.zeros((2,9));action[0,4]=-.12
        decision=dict(purpose=forearm.PURPOSE,side='left_wrist',prediction='track yellow edge across one stripe')
        report=dict(target='one_wrist',source_gate='carried_to_hands',start_levels=dict.fromkeys(forearm.SIDES,0),
                    start_forearm_positions={'left_wrist':.2,'right_wrist':.1})
        def run(c):
            with patch.object(branch,'check_views',return_value=c):
                return branch.interval(Path('/tmp/branch'),{},report,decision,0,2,4,action,{'grasp_pose_base':[[.001,0,0],[0,0,0]]})
        good=run(cue())
        self.assertTrue(good['forearm_advance'] and good['branch_advance'])
        self.assertEqual((good['earned_gate'],good['verdict'],good['action_purpose']),('carried_to_hands','uncertain',forearm.PURPOSE))
        self.assertEqual(good['earned_forearm_positions'],{'left_wrist':.25,'right_wrist':.1})
        for fields in (dict(edge_traced_on_limb=False),dict(opposite_stable=False),dict(neck_clear=False),
                       dict(immediate_fraction=.201),dict(settled_fraction=.19),dict(views=['robot_0_head'])):
            self.assertFalse(run(cue(dict(observation(),**fields)))['branch_advance'])

    def test_declined_safe_draw_replans_and_executes_one_plus_two_no_padding(self):
        def pose(step):
            xyz=[[0.,0.,1.,1.,0.,0.,0.]]*2
            return dict(simulation_time_s=step*.05,base_pose_world=xyz,grasp_pose_base=xyz,gripper_close_command=[True,True])
        def decision(proceed,purpose):
            a=np.zeros((2,9))
            if proceed and purpose==forearm.PURPOSE: a[0,4]=-.12
            return dict(action={r:dict(zip(named_actions.CHANNELS,a[i].tolist())) for i,r in enumerate(named_actions.ROBOTS)},
                steps=1,side='left_wrist',purpose=purpose,prediction='follow the same striped forearm',reason='based on two supports',
                proof_robot=0,source_contact='retained',views=observation()['views'],**{'continue':proceed})
        class Sim:
            observation_step=0
            def dispatch(self,tool,args):
                assert tool=='act'
                self.observation_step+=args['steps']
                return dict(active=True,observation=pose(self.observation_step))
        actor=Mock()
        actor.invoke.side_effect=[dict(decision=d) for d in (decision(True,'observe'),decision(False,'observe'),
            decision(True,forearm.PURPOSE),decision(False,'observe'),decision(False,'observe'))]
        with TemporaryDirectory() as tmp,patch.object(atlas_plan_hold,'reassessment_hold',return_value=dict(
                outcome='blocked',evidence='newly verified loss of safe clearance',cue={})) as held,patch.object(
                practice,'wait_for_fresh'),patch.object(gates,'prepare_observation',return_value=({},[])),patch(
                'participant.ops.atlas_visual_skills.context',return_value=('',[],[])),patch.object(branch,'interval',return_value=dict(
                cue(),forearm_advance=False,branch_advance=False,verdict='uncertain',start_step=0,settled_step=3)):
            folder=Path(tmp); report=dict(branch_source=True,run_id='atlas-demo0043-a01',target='one_wrist',
                wrist_policy=micro.VERSION,source_check=cue(),source_reference_frame='source.jpg',max_decisions=5)
            items=[]
            status=gates.run_decisions(folder,dict(gate='carried_to_hands'),actor,Sim(),pose(0),report,items)
            self.assertEqual((status,report['acknowledged_steps'],report['draw_summary']['decline_replans']),('uncertain',3,2))
            self.assertEqual(report['draw_summary']['attempts'],[dict(side='left_wrist',start_step=0,action_end_step=1,
                settled_step=3,retained=True,advanced=False,measured=False)])
            held.assert_called_once()
            self.assertEqual(held.call_args.args[3],'actor_declined')
            self.assertEqual(report['closure_reason'],'independent_no_safe_path')
            self.assertEqual(report['draw_summary']['applied'],1)
            self.assertEqual(items[2]['independent_review']['applied_draw']['travel_m'],0.)
            self.assertIn('increase the magnitude',items[2]['independent_review']['draw_adjustment'])

    def test_twelve_rejected_plans_at_zero_can_still_lead_to_the_first_draw(self):
        sim=Mock(observation_step=0)
        def pose():
            xyz=[[sim.observation_step*.001,0.,1.,1.,0.,0.,0.]]*2
            return dict(simulation_time_s=sim.observation_step*.05,base_pose_world=xyz,grasp_pose_base=xyz,
                        gripper_close_command=[True,True])
        def dispatch(tool,args):
            self.assertEqual(tool,'act')
            sim.observation_step+=args['steps']
            return dict(active=True,observation=pose())
        sim.dispatch.side_effect=dispatch
        items=[]
        def decide(*args):
            action=np.zeros((2,9))
            if len(items)==12:
                action[0,4]=-.1
            self.assertLessEqual(len(items),12)
            named={r:dict(zip(named_actions.CHANNELS,row.tolist())) for r,row in zip(named_actions.ROBOTS,action)}
            return dict(decision=dict(action=named,steps=1,side='left_wrist',purpose=forearm.PURPOSE,
                prediction='watch the same stripe',reason='clear direction',proof_robot=0,
                source_contact='retained',views=observation()['views'],**{'continue':True}))
        actor=Mock()
        actor.invoke.side_effect=decide
        report=dict(branch_source=True,run_id='trial',target='one_wrist',source_check=cue(),
                    wrist_policy=micro.VERSION,source_reference_frame='old.jpg',acknowledged_steps=0)
        review=dict(cue(),contact_issue='unsafe',verdict='uncertain',forearm_advance=False,branch_advance=False)
        with TemporaryDirectory() as tmp,patch.object(practice,'wait_for_fresh'),patch.object(
                gates,'prepare_observation',return_value=({},[])),patch(
                'participant.ops.atlas_visual_skills.context',return_value=('',[],[])),patch.object(
                branch,'interval',return_value=review),patch.object(atlas_plan_hold,'reassessment_hold',
                return_value=dict(outcome='continue',cue=cue(),evidence='visible safe path')) as held:
            status=gates.run_decisions(Path(tmp),dict(gate='carried_to_hands'),actor,sim,pose(),report,items)
        self.assertEqual(held.call_args.args[3],'planning_window')
        self.assertTrue(all(i['start_step']==0 and 'held_without_motion' in i for i in items[:12]))
        self.assertEqual((len(items),sim.dispatch.call_count,sim.observation_step),(13,2,3))
        self.assertEqual((status,report['closure_reason']),('uncertain','draw_support_or_tension_lost'))
