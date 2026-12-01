from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock,patch

import numpy as np

from participant.collection import atlas_forearm_draw as forearm, atlas_wrist_micro as micro, named_actions
from participant.ops import atlas_branch as branch, atlas_gate_practice as gates, atlas_restore_practice as practice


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
        with TemporaryDirectory() as tmp,patch.object(practice,'wait_for_fresh'),patch.object(gates,'prepare_observation',return_value=({},[])),patch(
                'participant.ops.atlas_visual_skills.context',return_value=('',[],[])),patch.object(branch,'interval',return_value=dict(
                cue(),forearm_advance=False,branch_advance=False,verdict='uncertain',start_step=0,settled_step=3)):
            folder=Path(tmp); report=dict(branch_source=True,run_id='atlas-demo0043-a01',target='one_wrist',
                wrist_policy=micro.VERSION,source_check=cue(),source_reference_frame='source.jpg',max_decisions=5)
            items=[]
            status=gates.run_decisions(folder,dict(gate='carried_to_hands'),actor,Sim(),pose(0),report,items)
            self.assertEqual((status,report['acknowledged_steps'],report['draw_summary']['decline_replans']),('uncertain',3,2))
            self.assertEqual(report['draw_summary']['attempts'],[dict(side='left_wrist',start_step=0,action_end_step=1,
                settled_step=3,retained=True,advanced=False,measured=False)])
            self.assertEqual(report['closure_reason'],'tested_draw_without_gain')
            self.assertEqual(report['draw_summary']['applied'],1)
            self.assertEqual(items[2]['independent_review']['applied_draw']['travel_m'],0.)
            self.assertIn('increase the magnitude',items[2]['independent_review']['draw_adjustment'])
