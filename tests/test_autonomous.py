"""Exercise the autonomous controller and the same intervention journal used by the browser."""
import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from participant.collection import codex_client
from participant.collection.autonomous import CAMERA_BRIEFING, bound_gentle_action, run_autonomous
from participant.collection.replay_checkpoints import ReplayCheckpoints
from participant.collection.segment_bridge import SegmentBridge
from tools import segment_review as journal
from test_user_review import Simulator, decision


def proposal(tool='act', steps=12):
    summary = dict(stage='pickup', outcome='partial', labels=['edge_visible'],
                   analysis='현재 영상에 옷단이 보인다.', next_prompt='양쪽을 이동한다.')
    return dict(decision=dict(decision(tool, steps), observation_review=summary), usage={})


class AutonomousTests(unittest.TestCase):
    def execute(self, responses, interrupt=False, segment_decisions=2, report_stall=False,
                max_steps=90, settle=0, scores=False, end_at_horizon=False, supervised_close=False,
                feedback_on_error=False, camera_briefing=False, gentle_wrist_dressing=False, events=None,
                checkpoint_steps=(), checkpoint_every_review=False, slot_study_stop_step=None, atlas_goal=None):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        trace = root / 'trace'
        trace.mkdir()
        (trace / 'simulator.log').touch()
        (root / 'config').mkdir()
        (root / 'config/execution_lock.json').write_text('{"official_upstream_commit":"acbd000"}')
        path = root / 'journal'
        sim, actor = Simulator(), Mock()
        sim.obs['base_pose_world'][:, 3] = 1
        args = SimpleNamespace(run_id='test-auto', gpt_only=True, model='gpt', max_steps=max_steps,
                               segment_steps=60, segment_decisions=segment_decisions, wrist_depth_panel=False,
                               post_action_settle_steps=settle, initial_slot=None, named_actions=False,
                               save_checkpoint_on_start=False, until_full_score_or_feedback=supervised_close,
                               camera_briefing=camera_briefing, gentle_wrist_dressing=gentle_wrist_dressing,
                               checkpoint_every_review=checkpoint_every_review, slot_study_stop_step=slot_study_stop_step, atlas_goal=atlas_goal)
        web = SegmentBridge(root=root, trace=trace, journal=path, args=args, actor_factory=Mock())
        if atlas_goal:
            web.actor_factory.return_value.invoke.return_value = dict(decision=dict(
                verdict='uncertain', views=['overview'], evidence='손목과 입구가 가려져 있습니다.'))
        control = None
        if checkpoint_steps or checkpoint_every_review:
            control = ReplayCheckpoints(trace)
            control.initialize(0, checkpoint_steps, max_step=max_steps - 1)
            dispatch = sim.dispatch
            def capture_checkpoint(tool, arguments=None):
                if tool == 'save_checkpoint':
                    sim.calls.append((tool, arguments))
                    return {'checkpoint': {'key': arguments['key'], 'observation_step': sim.observation_step,
                                           'simulation_time_s': sim.obs['simulation_time_s']}}
                result = dispatch(tool, arguments)
                if tool in ('hold', 'resume'):
                    result['hold_id'] = arguments['hold_id']
                return result
            sim.dispatch = capture_checkpoint
        if scores:
            evaluation = root / 'output/collections' / args.run_id / 'evaluation/fixture'
            evaluation.mkdir(parents=True)
            values = [dict(physics_tick=i*12, raw_points=min(i, 50), breakdown={}, success=True, success_evaluated=True)
                      for i in range(max_steps + 1)]
            (evaluation / 'score_samples.jsonl').write_text(''.join(json.dumps(v) + '\n' for v in values))
        if end_at_horizon:
            dispatch = sim.dispatch
            def finish_at_limit(tool, arguments=None):
                result = dispatch(tool, arguments)
                if tool == 'act' and sim.observation_step == max_steps:
                    result['active'] = False
                return result
            sim.dispatch = finish_at_limit
        manifest = dict(simulation_steps=0, environment_dispatch_wall_s=0, decisions_completed=0,
                        actor_calls_attempted=0, actor_call_wall_s=0, source_group='test', replay_steps_completed=0)
        if events is None:
            events = []

        def reply(prompt, images, schema):
            initial = journal.get_segment(path, args.run_id)
            self.assertIsNotNone(initial)
            self.assertIn('observation_review', schema['required'])
            if supervised_close:
                self.assertEqual(schema['properties']['tool']['enum'], ['act'])
            for field in ('raw_points', 'evaluator_milestone', 'score_breakdown'):
                self.assertNotIn(field, prompt)
            if interrupt and sim.observation_step == 0 and actor.invoke.call_count == 1:
                req = dict(run_id=args.run_id, id='pause-01')
                self.assertEqual(journal.request_intervention(path, req), journal.request_intervention(path, req))
                self.assertFalse(journal.state(path, args.run_id)['can_feedback'])
            value = responses.pop(0)
            if isinstance(value, Exception):
                raise value
            if report_stall:
                value['decision']['observation_review'].update(outcome='failure', labels=['no_progress'])
            return value

        actor.invoke.side_effect = reply

        def handle_request():
            if (interrupt or feedback_on_error) and journal.control_state(path, args.run_id) == 'held':
                if feedback_on_error:
                    self.assertFalse(manifest['human_intervention'])
                state = journal.state(path, args.run_id)
                self.assertTrue(state['can_feedback'])
                journal.submit_feedback(path, dict(run_id=args.run_id, segment_id=state['latest']['segment_id'],
                                        id='correction', action='revise', text='오른쪽 가장자리를 확인한다.'))

        def encode(frames, start, end, dest):
            dest.write_bytes(b'\x00\x00\x00\x18ftypisom' + bytes(50))
        with patch('participant.collection.segment_bridge.encode_clip', encode):
            run_autonomous(sim=sim, actor=actor, obs=sim.obs, args=args, root=root, trace=trace,
                           actor_root=root, task='Use public observations.', interface={}, manifest=manifest,
                           event=events.append, prepare_observation=lambda obs, folder: ({}, []),
                           validate_decision=codex_client.validate_decision, action_schema=codex_client.SCHEMA,
                           token_usage=codex_client.TokenUsageAccounting(), check_interrupt=handle_request,
                           reset_actor=lambda: actor, web=web, checkpoint_control=control,
                           checkpoint_rejected=codex_client.SimulatorRequestRejected)
        records = [json.loads(line) for line in journal.export_rows(path, args.run_id).splitlines()]
        self.assertEqual(records[0]['review_source'], 'unassessed')
        self.assertEqual(records[-1]['control_state'], 'closed')
        self.assertEqual(sim.calls[-1][0], 'act' if end_at_horizon else 'finish_episode')
        if not atlas_goal:
            web.actor_factory.assert_not_called()
        return actor, sim, manifest, records

    def test_atlas_optional_revision_controls_next_action_in_same_episode(self):
        responses = [proposal(steps=4), proposal(steps=4)]
        for item in responses:
            item['decision']['atlas_observation'] = dict(milestone='approach', covered=[],
                views=['overview'], evidence='접근 중', probe_gate='none', prediction='')
        actor, sim, m, _ = self.execute(responses, atlas_goal='elbows', interrupt=True,
            supervised_close=True, scores=True, max_steps=4)
        self.assertEqual(actor.invoke.call_count, 2)
        self.assertIn('오른쪽 가장자리를 확인한다.', actor.invoke.call_args.args[0])
        self.assertEqual(m['autonomous_control']['intervention_count'], 1)
        self.assertEqual([a['steps'] for t,a in sim.calls if t=='act'], [4])
        self.assertEqual(m['autonomous_control']['close_reason'], 'hard_horizon')

    def test_atlas_three_uncertain_probes_close_on_settled_boundary(self):
        probes = [proposal(steps=12) for _ in range(5)]
        for item in probes:
            item['decision']['atlas_observation'] = dict(milestone='jaw_at_rim', covered=[],
                views=['overview'], evidence='턱이 옷 근처에 있다.', probe_gate='first_supported_grasp',
                prediction='들 때 같은 접힘이 집게를 따라오고 정착 뒤 남는다.')
        events = []
        actor, _, m, _ = self.execute(probes, atlas_goal='elbows', events=events)
        self.assertEqual(m['autonomous_control']['close_reason'], 'recovery_exhausted')
        self.assertEqual(m['simulation_steps'], 31)
        self.assertEqual(m['atlas_verdicts'], {'retained':0,'lost':0,'uncertain':3})
        checks = [x for x in events if x.get('type') == 'atlas_probe']
        self.assertEqual([(x['start_step'],x['action_end_step'],x['settled_step']) for x in checks],
                         [(0,5,7),(12,17,19),(24,29,31)])
        setups = [x for x in events if x.get('type') == 'atlas_recovery_setup']
        self.assertEqual([(x['start_step'],x['end_step']) for x in setups], [(7,12),(19,24)])
        self.assertFalse(m['atlas_progress']['recovery']['active'])
        self.assertIn('Recovery round 2/2', actor.invoke.call_args.args[0])

    def test_v4_physical_proofs_transport_and_common_waypoint(self):
        def ask(gate, robot=None, steps=5, travel=False, close_only=False):
            r = proposal(steps=steps)
            a = np.zeros((2,9))
            if close_only:
                a[robot, 8] = 1
            elif travel:
                a[:,0] = 0.25
            else:
                a[robot,3] = 0.2
            q = r['decision']
            q['action'] = a.tolist()
            q['atlas_observation'] = dict(milestone='jaw_at_rim', covered=[], evidence='fold at pad',
                views=['overview', 'robot_1_wrist'], prediction='follow the same fold',
                probe_gate=gate, proof_robot='none' if robot is None else f'robot_{robot}',
                transport_toward_hands=travel,
                skill_id='example' if gate == 'first_supported_grasp' and not close_only else 'none')
            return r

        dispatch = Simulator.dispatch
        def move(sim, tool, args=None):
            if tool == 'act':
                a = np.array(args['action'])
                # The opposite side is preclosed at this camera fixture boundary.
                sim.obs['gripper_close_command'][0] = True
                sim.obs['gripper_close_command'][a[:,8] > .5] = True
                sim.obs['grasp_pose_base'][:,2] += a[:,3] * args['steps'] * .01
                sim.obs['base_pose_world'][:,0] += a[:,0] * args['steps'] * .01
            return dispatch(sim, tool, args)

        def retained(factory, frames, gate, prediction, start, immediate, settled):
            return dict(gate=gate, prediction=prediction, start_step=start, action_end_step=immediate,
                settled_step=settled, verdict='retained', views=['overview','robot_1_wrist'],
                evidence='selected fold follows and remains pinched', wall_s=.1, partial_gain='none')

        for limit in (5, 20):
            with self.subTest(limit=limit), patch.dict('os.environ', {
                    'PHYRC_ATLAS_METHOD_VERSION':'skill-reuse-v4','PHYRC_ATLAS_TRANSPORT_STEPS':str(limit),
                    'PHYRC_ATLAS_SKILL_IDS':'example'}), patch.object(Simulator,'dispatch',move), patch(
                    'participant.collection.atlas.blinded_probe',side_effect=retained):
                events = []
                # Jaw closure and the already proven first robot cannot establish two supports.
                r = [ask('first_supported_grasp',1,close_only=True), ask('first_supported_grasp',1),
                     ask('two_supported_grasps',1), ask('two_supported_grasps',0),
                     ask('none',steps=20,travel=True), ask('carried_to_hands',steps=5,travel=True)]
                horizon = 5 + 7 + 5 + 7 + limit + 2 + 7
                _, _, m, _ = self.execute(r, atlas_goal='elbows', max_steps=horizon, scores=True,
                    checkpoint_steps=('finish',), events=events)
                self.assertEqual(len([e for e in events if e['type']=='atlas_proof_ineligible']),2)
                self.assertEqual(m['atlas_first_transport']['actual_steps'],limit)
                self.assertTrue(m['atlas_first_transport']['motion_qualified'])
                self.assertEqual(m['atlas_first_transport']['settled_step'],24+limit+2)
                self.assertEqual(m['atlas_transport_endpoint']['settled_step'],horizon)
                self.assertEqual(m['atlas_transport_endpoint']['reviewer_calls'],4)
                self.assertEqual(len(m['atlas_milestone_checkpoints']),3)
                self.assertEqual(next(e for e in events if e['type']=='atlas_probe')['skill_id'],'example')

    def test_fresh_wrist_policy_begins_at_earned_waypoint_and_checks_each_increment(self):
        from participant.collection import atlas_wrist_micro as micro
        views=['overview','robot_0_head']
        def ask(gate,steps,robot=0,channel=3,amount=.10,**annotation):
            r=proposal(steps=steps)
            a=np.zeros((2,9))
            a[robot,channel]=amount
            r['decision'].update(action=a.tolist(),atlas_observation=dict(milestone='jaw_at_rim',probe_gate=gate,
                covered=[],views=views,evidence='film at both pads',prediction='trace the intended sleeve at settling',
                skill_id='none',transport_toward_hands=gate=='carried_to_hands',
                proof_robot=f'robot_{robot}' if 'grasp' in gate else 'none',**annotation))
            return r
        responses=[ask('first_supported_grasp',5,1),ask('two_supported_grasps',5,0),
                   ask('carried_to_hands',5,channel=0),
                   ask('none',4,purpose='insert',side='left_wrist'),
                   ask('none',1,amount=0,purpose='observe',side='none'),
                   ask('one_wrist',1,purpose='insert',side='left_wrist'),
                   ask('none',1,purpose='insert',side='left_wrist'),
                   ask('both_wrists',1,1,purpose='insert',side='right_wrist')]
        dispatch=Simulator.dispatch
        def move(sim,tool,args=None):
            sim.obs['gripper_close_command'][:]=True
            if tool=='act':
                a=np.asarray(args['action'])
                sim.obs['grasp_pose_base'][:,2]+=a[:,3]*args['steps']*.01
                sim.obs['base_pose_world'][:,0]+=a[:,0]*args['steps']*.01
            return dispatch(sim,tool,args)
        def retained(factory,frames,gate,prediction,start,immediate,settled,**kwargs):
            result=dict(gate=gate,prediction=prediction,start_step=start,action_end_step=immediate,settled_step=settled,
                        verdict='retained',views=views,evidence='both sleeve paths traced',wall_s=.1,partial_gain='none')
            if kwargs.get('wrist_micro'):
                result.update(safe_next_sides=list(micro.SIDES),contact_issue='stable')
            if gate in micro.TARGETS:
                result.update(wrist_relation='cuff_seated',seated_wrists=list(micro.SIDES) if gate=='both_wrists'
                              else ['left_wrist'])
            return result
        events=[]
        with patch.dict('os.environ',{'PHYRC_ATLAS_WRIST_MICRO':'1','PHYRC_ATLAS_METHOD_VERSION':'skill-reuse-v4',
                                     'PHYRC_ATLAS_TRANSPORT_STEPS':'5'}),patch.object(Simulator,'dispatch',move),patch(
                'participant.collection.atlas.blinded_probe',side_effect=retained) as review:
            actor,_,m,_=self.execute(responses,atlas_goal='elbows',max_steps=30,scores=True,events=events)
        self.assertEqual(m['atlas_wrist_policy'],micro.VERSION)
        self.assertEqual(m['atlas_verified_landmarks']['carried_to_hands'],21)
        self.assertEqual(m['atlas_verified_landmarks']['one_wrist'],27)
        self.assertEqual(m['atlas_verified_landmarks']['both_wrists'],30)
        self.assertFalse(m['atlas_wrist_micro']['active'])
        self.assertEqual([e['step'] for e in events if e['type']=='atlas_wrist_micro_held'],[21,27])
        self.assertEqual([e['steps'] for e in events if e['type']=='atlas_wrist_micro_action'],[1,1,1])
        self.assertEqual([c.args[-3:] for c in review.call_args_list if c.kwargs.get('wrist_proof')],
                         [(21,22,24),(24,25,27),(27,28,30)])
        for i,call in enumerate(actor.invoke.call_args_list):
            fields=call.args[2]['properties']['atlas_observation']['properties']
            self.assertEqual('purpose' in fields,i>=3)

    def test_bilateral_presentation_reuses_wrist_review_and_cannot_award_wrist(self):
        factor='bilateral_wrist_presentation'
        responses=[]
        for gate,robot,channel in [('first_supported_grasp',1,3),('two_supported_grasps',0,3),
                                   ('carried_to_hands',0,0),('one_wrist',0,3)]:
            r=proposal(steps=5)
            a=np.zeros((2,9))
            a[robot,channel]=.2
            r['decision']['action']=a.tolist()
            r['decision']['atlas_observation']=dict(milestone='jaw_at_rim',probe_gate=gate, covered=[],
                views=['overview','robot_0_head'],evidence='two folds',prediction='check public folds',skill_id='none',
                transport_toward_hands=gate=='carried_to_hands',tested_factor_applied=gate=='one_wrist',
                factor_robot='robot_0' if gate=='one_wrist' else 'none',
                proof_robot=f'robot_{robot}' if 'grasp' in gate else 'none')
            responses.append(r)
        dispatch=Simulator.dispatch
        def move(sim,tool,args=None):
            sim.obs['gripper_close_command'][:]=True
            if tool=='act':
                a=np.array(args['action'])
                sim.obs['grasp_pose_base'][:,2]+=a[:,3]*.05
                sim.obs['base_pose_world'][:,0]+=a[:,0]*.05
            return dispatch(sim,tool,args)
        def review(factory,frames,gate,pred,start,immediate,settled,**kwargs):
            d=dict(gate=gate,prediction=pred,start_step=start,action_end_step=immediate,settled_step=settled,
                   verdict='retained',views=['overview','robot_0_head'],evidence='folds held',wall_s=.1)
            if gate == 'one_wrist':
                d.update(verdict='lost', wrist_relation='fingertip_outside', seated_wrists=[])
            if kwargs.get('presentation'):
                d['bilateral_presentation'] = dict(verdict=next(verdicts), views=d['views'],
                    evidence='hem position at both wrists', presentation_proofs=[],
                    both_folds_supported=True, same_continuous_lower_hem=True)
            return d

        env = {'PHYRC_ATLAS_METHOD_VERSION':'skill-reuse-v4', 'PHYRC_ATLAS_TRANSPORT_STEPS':'5',
               'PHYRC_ATLAS_SKILL_IDS':'', 'PHYRC_ATLAS_TEST_FACTOR':factor}
        for recovery, outcomes, comparison in [(False, ['retained'], factor), (True, ['retained'], factor),
                                               (True, ['uncertain', 'retained'], factor),
                                               (True, ['lost', 'uncertain'], factor),
                                               (True, ['uncertain', 'retained'], 'elbow_alternate')]:
            with self.subTest(recovery=recovery, outcomes=outcomes, comparison=comparison), patch.dict(
                    'os.environ', dict(env, PHYRC_ATLAS_TEST_FACTOR=comparison,
                                       PHYRC_ATLAS_PRESENTATION_RECOVERY=str(int(recovery)))), patch.object(
                    Simulator, 'dispatch', move), patch('participant.collection.atlas.blinded_probe', side_effect=review):
                events = []
                verdicts = iter(outcomes)
                steps = deepcopy(responses)
                if recovery:
                    # Offer the variation twice more as setup. Only the first failure can trigger a retry.
                    setup = deepcopy(steps[-1])
                    setup['decision']['atlas_observation']['probe_gate'] = 'none'
                    steps.extend(deepcopy(setup) for _ in range(2))
                if comparison != factor:
                    for proposal_step in steps:
                        obs = proposal_step['decision']['atlas_observation']
                        obs['presenting_hem'] = obs['tested_factor_applied']
                        obs.update(tested_factor_applied=False, factor_robot='none')
                horizon = 5 * len(steps) + 2 * (3 + len(outcomes))  # add settle steps after each review boundary
                actor, _, m, _ = self.execute(steps, atlas_goal='elbows', max_steps=horizon, events=events)
                checks = [e for e in events if e['type'] == 'atlas_bilateral_presentation']
                self.assertEqual([e['verdict'] for e in checks], outcomes)
                self.assertTrue(all(e['factor_id'] == factor for e in checks))
                if comparison != factor:
                    self.assertFalse(any(e['type'] == 'atlas_factor_action' for e in events))
                self.assertEqual([(e['start_step'],e['action_end_step'],e['settled_step']) for e in checks],
                                 [(21,26,28),(28,33,35)][:len(outcomes)])
                self.assertEqual(m['atlas_bilateral_presentation']['verdict'], outcomes[-1])
                if recovery:
                    self.assertEqual([r['attempt'] for r in m['atlas_presentation_attempts']],
                                     list(range(1, len(outcomes) + 1)))
                    following_prompt = actor.invoke.call_args_list[4].args[0]
                    if outcomes[0] == 'lost':
                        self.assertIn('unload the missed edge', following_prompt)
                        self.assertIn('Return to the sequential sleeve approach', actor.invoke.call_args.args[0])
                    elif outcomes[0] == 'uncertain':
                        self.assertIn('reveal the obscured wrist', following_prompt)
                self.assertNotIn('one_wrist', m['atlas_verified_landmarks'])
                self.assertNotIn(factor, m['atlas_verified_landmarks'])

    def test_later_factor_requires_reported_nonzero_applied_action(self):
        responses = []
        for enabled, velocity in ((False, .1),(True, 0),(True, .2)):
            r = proposal(steps=2)
            a = np.zeros((2,9))
            a[1,3] = velocity
            r['decision']['action'] = a.tolist()
            r['decision']['atlas_observation'] = dict(milestone='approach', covered=[], evidence='public fold',
                views=['overview'], prediction='', probe_gate='none', proof_robot='none', skill_id='none',
                tested_factor_applied=enabled, factor_robot='robot_1' if enabled else 'none',
                transport_toward_hands=False)
            responses.append(r)
        with patch.dict('os.environ',{'PHYRC_ATLAS_METHOD_VERSION':'skill-reuse-v4',
                'PHYRC_ATLAS_TRANSPORT_STEPS':'5','PHYRC_ATLAS_TEST_FACTOR':'wrist_entry_low',
                'PHYRC_ATLAS_SKILL_IDS':''}):
            events=[]
            _, _, m, _ = self.execute(responses, atlas_goal='elbows', max_steps=6, events=events)
        evidence = [e for e in events if e['type'] == 'atlas_factor_action']
        self.assertEqual(len(evidence),1)
        self.assertEqual((evidence[0]['step'],evidence[0]['action_end_step'],evidence[0]['factor_robot']),(4,6,'robot_1'))
        self.assertAlmostEqual(evidence[0]['action'][1][3],.2)
        self.assertEqual(m['simulation_steps'],6)

    def test_v4_score_requires_evaluator_success_on_same_boundary(self):
        responses = [proposal(steps=20) for _ in range(3)]
        for r in responses:
            r['decision']['atlas_observation'] = dict(milestone='approach', covered=[], evidence='table',
                views=['overview'], prediction='', probe_gate='none', proof_robot='none',
                transport_toward_hands=False, skill_id='none')
        score = SegmentBridge.score_at
        def report(bridge, step):
            sample, path = score(bridge, step)
            if sample:
                sample = dict(sample, raw_points=50, success=step>=40)
            return sample,path
        with patch.dict('os.environ', {'PHYRC_ATLAS_METHOD_VERSION':'skill-reuse-v4',
                                      'PHYRC_ATLAS_TRANSPORT_STEPS':'5','PHYRC_ATLAS_SKILL_IDS':''}), patch.object(
                SegmentBridge, 'score_at', report):
            _, _, m, _ = self.execute(responses, atlas_goal='full_dressing', max_steps=60,
                                      supervised_close=True, scores=True)
        self.assertEqual(m['simulation_steps'],40)
        self.assertEqual(m['autonomous_control']['close_reason'],'full_score')

    def test_auto_first_frame_grouped_full_actions_and_model_close(self):
        actor, sim, m, records = self.execute([proposal(steps=20), proposal(steps=20),
                                               proposal(steps=12), proposal('finish_episode')])
        self.assertEqual([(r['start_step'],r['end_step']) for r in records], [(0,0),(0,40),(40,52)])
        self.assertEqual([x['steps'] for tool,x in sim.calls if tool=='act'], [20,20,12])
        self.assertEqual(m['autonomous_control']['close_reason'], 'model_finish_episode')
        self.assertFalse(m['human_intervention'])
        self.assertEqual(actor.invoke.call_count, 4)
        self.assertTrue(all(CAMERA_BRIEFING not in call.args[0] for call in actor.invoke.call_args_list))

    def test_checkpoints_split_dressing_and_settle_then_save_live_final_hold(self):
        events = []
        actor, sim, manifest, records = self.execute(
            [proposal(steps=12), proposal('finish_episode')], settle=2,
            checkpoint_steps=(5, 13, 'finish'), events=events)
        self.assertEqual([args['steps'] for tool, args in sim.calls if tool == 'act'], [5, 7, 1, 1])
        self.assertEqual([args['key'] for tool, args in sim.calls if tool == 'save_checkpoint'],
                         ['step-000005', 'step-000013', 'finish-000014'])
        self.assertEqual([tool for tool, _ in sim.calls[-2:]], ['save_checkpoint', 'finish_episode'])
        self.assertEqual(records[-1]['end_step'], 14)
        self.assertEqual(actor.invoke.call_count, 2)
        self.assertFalse(manifest['human_intervention'])
        self.assertEqual([event['step'] for event in events if event['type'].endswith('_checkpoint')],
                         [5, 13, 14])

    def test_automatic_review_checkpoints_reuse_saved_steps_and_save_at_finish(self):
        _, sim, manifest, records = self.execute(
            [proposal(steps=4), proposal(steps=7), proposal('finish_episode')], segment_decisions=1,
            checkpoint_steps=(4,), checkpoint_every_review=True)
        self.assertEqual([args['key'] for tool, args in sim.calls if tool == 'save_checkpoint'],
                         ['step-000004', 'finish-000011'])
        self.assertEqual([(r['start_step'], r['end_step']) for r in records], [(0, 0), (0, 4), (4, 11)])
        self.assertFalse(manifest['human_intervention'])

    def test_comparison_endpoint_limits_action_before_natural_horizon(self):
        events = []
        actor, sim, manifest, records = self.execute(
            [proposal(steps=20)], supervised_close=True, scores=True, max_steps=90,
            slot_study_stop_step=7, settle=3, checkpoint_steps=(5, 'finish'), events=events)
        self.assertEqual([args['steps'] for tool, args in sim.calls if tool == 'act'], [5, 2])
        self.assertEqual([args['key'] for tool, args in sim.calls if tool == 'save_checkpoint'],
                         ['step-000005', 'finish-000007'])
        self.assertEqual([tool for tool, _ in sim.calls[-2:]], ['save_checkpoint', 'finish_episode'])
        self.assertEqual(sim.observation_step, 7)
        self.assertEqual(records[-1]['end_step'], 7)
        self.assertEqual(records[-1]['hold_reason'], 'comparison_endpoint')
        self.assertEqual(manifest['autonomous_control']['close_reason'], 'comparison_endpoint')
        self.assertEqual(actor.invoke.call_count, 1)
        self.assertEqual([e['executable_steps'] for e in events if e['type'] == 'episode_budget_cap'], [7])

    def test_comparison_endpoint_limits_settle_and_reuses_exact_checkpoint(self):
        events = []
        actor, sim, _, _ = self.execute(
            [proposal(steps=8)], supervised_close=True, scores=True, slot_study_stop_step=9, settle=4,
            checkpoint_steps=(9, 'finish'), events=events)
        actions = [e for e in events if e['type'] == 'applied_segment']
        self.assertEqual([(e['action_source'], e['actual_steps']) for e in actions],
                         [('model', 8), ('controller_settle', 1)])
        self.assertEqual([args['key'] for tool, args in sim.calls if tool == 'save_checkpoint'],
                         ['step-000009'])
        self.assertEqual([e['step'] for e in events if e['type'] == 'final_checkpoint'], [9])
        self.assertEqual(actor.invoke.call_count, 1)
        self.assertEqual(sim.observation_step, 9)

    def test_same_host_phase_timestamps_span_actor_errors_and_action_rpc(self):
        events = []
        self.execute([RuntimeError('retry'), proposal(steps=3), proposal('finish_episode')], events=events)
        phase_events = [row for row in events if row['type'] in ('decision', 'model_error', 'applied_segment')]
        self.assertEqual([row['type'] for row in phase_events],
                         ['model_error', 'decision', 'applied_segment', 'decision'])
        previous = 0
        for row in phase_events:
            phase = 'dispatch' if row['type'] == 'applied_segment' else 'actor'
            start, end = row[phase + '_started_monotonic_s'], row[phase + '_ended_monotonic_s']
            self.assertLessEqual(previous, start)
            self.assertLessEqual(start, end)
            if phase == 'dispatch':
                self.assertEqual(end - start, row['environment_dispatch_wall_s'])
            previous = end

    def test_gentle_bounds_cover_all_stages_and_preserve_coordination_and_grips(self):
        action = np.array([[1, -.5, 0, -.4, .8, 0, -.2, 0, .8],
                           [0, 0, .3, -.1, 0, .4, -.6, 1, -.8]], dtype=np.float32)
        for stage in codex_client.STAGES:
            with self.subTest(stage=stage):
                bounded, steps, scale = bound_gentle_action(action, 20, stage)
                early = stage in ('preparation', 'approach', 'grasp', 'lift')
                self.assertEqual(steps, 8 if early else 4)
                self.assertAlmostEqual(scale, .30 if early else .12)
                np.testing.assert_allclose(bounded[:, :8], action[:, :8] * scale)
                np.testing.assert_array_equal(bounded[:, 8], action[:, 8])
        # With a stationary base, an arm or wrist alone must also respect the early-stage cap.
        action[:, :3] = 0
        bounded, steps, scale = bound_gentle_action(action, 2, 'grasp')
        self.assertEqual((steps, scale), (2, .5))
        np.testing.assert_allclose(bounded[:, :8], action[:, :8] * .5)
        action[:, :8] *= .05
        bounded, steps, scale = bound_gentle_action(action, 2, 'neck')
        self.assertEqual((steps, scale), (2, 1.0))
        np.testing.assert_array_equal(bounded, action)

    def test_gentle_dispatch_matches_logged_limits_and_remaining_episode_budget(self):
        early = proposal(steps=20)
        early['decision']['action'][0][0] = -1
        contact = proposal(steps=20)
        contact['decision'].update(stage='shoulder')
        contact['decision']['action'][1][5] = 1
        contact['decision']['action'][1][8] = -1
        events = []
        actor, sim, _, _ = self.execute([early, contact], gentle_wrist_dressing=True,
                                        max_steps=10, end_at_horizon=True, events=events)
        sent = [value for tool, value in sim.calls if tool == 'act']
        bounds = [e for e in events if e['type'] == 'gentle_wrist_action']
        self.assertEqual([e['sent_steps'] for e in bounds], [8, 2])
        self.assertEqual([e['requested_steps'] for e in bounds], [20, 20])
        self.assertEqual([e['decision_index'] for e in bounds], [0, 1])
        for e, actual in zip(bounds, sent, strict=True):
            self.assertEqual((e['sent_action'], e['sent_steps']), (actual['action'], actual['steps']))
        self.assertEqual(bounds[0]['requested_action'][0][0], -1)
        self.assertAlmostEqual(sent[0]['action'][0][0], -.3)
        self.assertEqual(bounds[1]['requested_action'][1][5], 1)
        self.assertAlmostEqual(sent[1]['action'][1][5], .12)
        self.assertEqual(sent[1]['action'][1][8], -1)
        prompt = actor.invoke.call_args_list[0].args[0]
        for text in ('4 policy steps', '8 steps', '0.12', '0.5', '0.3'):
            self.assertIn(text, prompt)

    def test_camera_briefing_once_per_actor_session(self):
        events = []
        actor, _, _, _ = self.execute([proposal(), RuntimeError('lost session'), proposal(), proposal('stop')],
                                      camera_briefing=True, events=events)
        prompts = [call.args[0] for call in actor.invoke.call_args_list]
        self.assertEqual([p.count(CAMERA_BRIEFING) for p in prompts], [1, 0, 1, 0])
        camera_order = codex_client.CONTRACT['competition_access']['allowed_cameras']
        self.assertIn(', '.join(camera_order), CAMERA_BRIEFING)
        self.assertEqual([e['model_call_index'] for e in events if e['type'] == 'camera_briefing_delivered'],
                         [0, 2])

    def test_recent_visual_reviews_keep_observed_effects_across_segment_boundaries(self):
        decisions = [proposal(steps=3) for _ in range(6)] + [proposal('stop')]
        for i, response in enumerate(decisions):
            response['decision']['observation_review'].update(
                analysis=f'camera report {i}', next_prompt=f'intended action {i}')
        actor, _, _, _ = self.execute(decisions, segment_decisions=1, scores=True)
        last_prompt = actor.invoke.call_args.args[0]
        self.assertNotIn('camera report 1', last_prompt)
        self.assertIn('camera report 3', last_prompt)
        self.assertIn('camera report 5', last_prompt)
        self.assertNotIn('intended action 5', last_prompt)
        self.assertNotIn('raw_points', last_prompt)

    def test_exceptional_intervention_discards_proposed_action_at_same_boundary(self):
        actor, sim, m, records = self.execute([proposal(steps=20), proposal(steps=4), proposal('stop')], True)
        self.assertEqual([x['steps'] for tool,x in sim.calls if tool=='act'], [4])
        self.assertIn('오른쪽 가장자리', actor.invoke.call_args_list[1].args[0])
        self.assertTrue(m['human_intervention'])
        self.assertEqual(records[1]['claimed_feedback_id'], 'correction')
        self.assertEqual(m['autonomous_control']['task_outcome'], 'incomplete')

    def test_actor_errors_retained_and_closed_without_extra_transition(self):
        actor, sim, m, records = self.execute([RuntimeError('x'), RuntimeError('y')])
        self.assertEqual(sim.observation_step, 0)
        self.assertEqual(m['autonomous_control']['task_outcome'], 'technical_failure')
        self.assertEqual([r['hold_reason'] for r in records], ['start_state_review','actor_error','actor_error'])

    def test_four_observed_failures_preserve_new_recovery_chosen_by_actor(self):
        recovery = proposal(steps=9)
        recovery['decision'].update(stage='recovery', visual_assessment='recovering',
                                    reason='Change approach angle and regrasp the exposed rim.')
        attempts = [proposal(steps=3) for _ in range(4)] + [recovery, proposal('stop')]
        actor, sim, m, records = self.execute(attempts, segment_decisions=1, report_stall=True)
        self.assertEqual(m['autonomous_control']['close_reason'], 'model_stop')
        self.assertEqual([x['steps'] for tool,x in sim.calls if tool=='act'], [3,3,3,3,9])
        self.assertEqual(sim.observation_step, 21)
        self.assertTrue(all('no_progress' in r['labels'] for r in records[1:]))

    def test_episode_limit_includes_last_legal_action_and_final_frame(self):
        actor, sim, m, records = self.execute([proposal(steps=20)], max_steps=7, end_at_horizon=True)
        self.assertEqual([x['steps'] for tool,x in sim.calls if tool=='act'], [7])
        self.assertEqual(records[-1]['end_step'], 7)
        self.assertEqual(records[-1]['review_source'], 'unassessed')
        self.assertEqual(m['autonomous_control']['close_reason'], 'hard_horizon')

    def test_full_score_closes_before_settle_or_another_actor_call(self):
        actor, sim, m, records = self.execute(
            [proposal(steps=20), proposal(steps=20), proposal(steps=6)],
            scores=True, settle=2, supervised_close=True)
        self.assertEqual(records[-1]['score_after'], 50)
        self.assertEqual(records[-1]['end_step'], 50)
        self.assertEqual(actor.invoke.call_count, 3)
        self.assertEqual(m['autonomous_control']['close_reason'], 'full_score')

    def test_full_score_reached_during_settle(self):
        _, sim, m, records = self.execute(
            [proposal(steps=20), proposal(steps=20), proposal(steps=4)],
            scores=True, settle=2, supervised_close=True)
        self.assertEqual(sim.observation_step, 50)
        self.assertEqual(records[-1]['score_after'], 50)
        self.assertEqual(m['autonomous_control']['close_reason'], 'full_score')

    def test_repeated_actor_errors_hold_scene_until_feedback(self):
        _, sim, m, records = self.execute([RuntimeError('x'), RuntimeError('y')],
                                           supervised_close=True, feedback_on_error=True)
        self.assertEqual(sim.observation_step, 0)
        self.assertEqual(records[-1]['hold_reason'], 'actor_error')
        self.assertEqual(records[-1]['claimed_feedback_id'], 'correction')
        self.assertEqual(m['autonomous_control']['close_reason'], 'human_feedback')

    def test_submitted_feedback_ends_supervised_run_before_pending_action(self):
        actor, sim, m, records = self.execute([proposal()], interrupt=True, supervised_close=True)
        self.assertEqual(sim.observation_step, 0)
        self.assertEqual(records[-1]['claimed_feedback_id'], 'correction')
        self.assertEqual(m['autonomous_control']['close_reason'], 'human_feedback')

    def test_private_scores_do_not_affect_actions_settling_or_termination(self):
        def example(scores):
            actor, sim, m, records = self.execute([proposal(steps=12),proposal(steps=20),proposal('stop')],
                                                  settle=2, scores=scores)
            return sim.calls, [c.args[0] for c in actor.invoke.call_args_list], records
        a, prompts_a, records_a = example(False)
        b, prompts_b, records_b = example(True)
        self.assertEqual(a,b)
        self.assertEqual(prompts_a,prompts_b)
        self.assertEqual([x['steps'] for tool,x in a if tool=='act'], [12,2,20,2])
        self.assertNotEqual(records_a[-1]['score_after'], records_b[-1]['score_after'])
