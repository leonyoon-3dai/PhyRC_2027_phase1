from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np

from participant.collection import atlas_wrist_micro as micro, named_actions
from participant.ops import atlas_continuation as continuation
from participant.ops import atlas_gate_practice as gates, atlas_restore_practice as practice


def cue(**updates):
    return dict(dict(safe_next_sides=list(micro.SIDES),contact_issue='stable',
                     views=['overview','robot_1_wrist'],evidence='two sleeves and fingertips traced'), **updates)


def motion(robot=0, channel=4, amount=.10):
    action = np.zeros((2,9),dtype=np.float32)
    action[robot,channel] = amount
    return action


class WristMicroTests(unittest.TestCase):
    def test_one_side_at_a_time_no_slip_and_justified_recovery(self):
        def check(action, steps=1, purpose='insert', side='left_wrist', **kwargs):
            return micro.validate(action,steps,purpose=purpose,side=side,**{'cue':cue(),**kwargs})
        check(motion(),2)
        with self.assertRaisesRegex(ValueError,'Alternate'):
            check(motion(),previous_side='left_wrist')
        check(motion(),previous_side='left_wrist',cue=cue(safe_next_sides=['left_wrist']))
        check(motion()*0,purpose='observe',side='none',cue=cue(safe_next_sides=[],views=[]))
        for anatomical_side in micro.SIDES:
            check(motion()*0,purpose='observe',side=anatomical_side,cue=cue(safe_next_sides=[],views=[]))
        with self.assertRaisesRegex(ValueError,'all 18'):
            check(motion(),purpose='observe',side='left_wrist')
        for action in (motion()+motion(1), motion()+motion(0,5), motion(0,7), motion(amount=.13),motion(0,8,-1.)):
            with self.assertRaises(ValueError):
                check(action)
        for invalid_cue in (cue(safe_next_sides=[]),cue(views=['overview']),cue(contact_issue='slipped_wrist')):
            with self.assertRaises(ValueError):
                check(motion(),cue=invalid_cue)
        with self.assertRaises(ValueError):
            check(motion(),3)
        with self.assertRaises(ValueError):
            check(motion(1,7,.04),purpose='recover')
        check(motion(1,7,.04),purpose='recover',cue=cue(contact_issue='occluded_lip'))
        check(motion(1,8,.8),purpose='recover',cue=cue(contact_issue='loose_support'),closed_grips=[True,False])
        with self.assertRaises(ValueError):
            check(motion(1,8,.8),purpose='recover',cue=cue(contact_issue='loose_support'),closed_grips=[True,True])

    def test_each_phase_holds_invalid_requests_alternates_and_reviews_even_a_stationary_inspection(self):
        def obs(step):
            pose = np.array([[0,0,.0003*step,1,0,0,0]]*2)
            return dict(grasp_pose_base=pose,base_pose_world=pose,gripper_close_command=[True,True],
                        simulation_time_s=step*.05)
        def decision(action, side='left_wrist', purpose='insert'):
            intent = {robot:dict(zip(named_actions.CHANNELS,action[i].tolist())) for i,robot in enumerate(named_actions.ROBOTS)}
            return dict(action=intent,steps=1,purpose=purpose,side=side,proof_robot=0,views=cue()['views'],
                        source_contact='retained',prediction='continue to enclose the wrist',**{'continue':True})
        class Sim:
            observation_step = 0
            def dispatch(self,tool,args):
                if tool != 'act':
                    raise AssertionError('A visible failure must not register a slot')
                self.observation_step += args['steps']
                return dict(active=True,observation=obs(self.observation_step))
        for gate,target in (('carried_to_hands','one_wrist'),('one_wrist','both_wrists')):
            with self.subTest(gate=gate), tempfile.TemporaryDirectory() as tmp:
                actor = Mock()
                actor.invoke.side_effect=[dict(decision=d) for d in (decision(motion()+motion(1)),
                    decision(motion()),decision(motion()),decision(motion()*0,'left_wrist','observe'),
                    decision(motion(1),'right_wrist'))]
                result = dict(verdict='uncertain',**cue())
                with (patch.object(practice,'wait_for_fresh'),
                      patch.object(gates,'prepare_observation',return_value=({},[])),
                      patch.object(continuation,'review_motion',side_effect=[
                          result,result,{**result,'contact_issue':'slipped_wrist'}]) as reviewer):
                    report = dict(run_id='atlas-demo0030-a01',target=target,source_check=result,wrist_policy=micro.VERSION,
                                  max_decisions=micro.MAX_DECISIONS,method='left_sleeve_reveal_from_hands')
                    items = []
                    outcome = gates.run_decisions(Path(tmp),dict(gate=gate),actor,Sim(),obs(0),report,items)
                self.assertEqual(outcome,'lost')
                self.assertIn('held_without_motion',items[0])
                self.assertIn('held_without_motion',items[2])
                self.assertEqual(report['acknowledged_steps'],9)
                self.assertEqual([i['neutral_steps'] for i in items if 'applied_action' in i],[2,2,2])
                self.assertEqual([c.args[-3:] for c in reviewer.call_args_list],[(0,1,3),(3,4,6),(6,7,9)])
                self.assertTrue(all(c.kwargs['micro_cue'] for c in reviewer.call_args_list))

    def test_repeated_explicit_decline_has_no_target_test_or_qc_failure(self):
        actor=Mock()
        actor.invoke.return_value=dict(decision=dict({'continue':False},source_contact='retained',steps=1,
            purpose='observe',side='left_wrist',views=cue()['views'],prediction='held still',
            proof_robot=0,action={r:{c:0 for c in named_actions.CHANNELS} for r in named_actions.ROBOTS}))
        sim=Mock(observation_step=0)
        with tempfile.TemporaryDirectory() as tmp, patch.object(gates,'prepare_observation',return_value=({},[])):
            report=dict(run_id='atlas-demo0030-a01',target='one_wrist',source_check=dict(cue(),verdict='retained'),
                        wrist_policy=micro.VERSION,max_decisions=micro.MAX_DECISIONS)
            result=gates.run_decisions(Path(tmp),dict(gate='carried_to_hands'),actor,sim,{},report,[])
            self.assertEqual(result,'policy_no_motion')
            self.assertEqual(report['decision_count'],2)
            self.assertNotIn('last_review',report)
            self.assertIn('continue=true, purpose=observe',actor.invoke.call_args.args[0])
            sim.dispatch.assert_not_called()
