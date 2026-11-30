import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from participant.collection import atlas_skills as skills


class SkillMemoryTests(unittest.TestCase):
    def test_qualified_reuse_is_distinct_from_presentation_and_excludes_duplicate_reviews(self):
        with TemporaryDirectory() as temp:
            output = Path(temp)
            gate = 'first_supported_grasp'
            source = 'atlas-demo0015-a01'
            skill_id = f'{source}-{gate}-3-10'
            action = [[0.] * 9, [0.] * 9]
            action[1][3] = .2
            delta = {'grasp_pose_base': [[0,0,0],[0,0,.03]], 'base_pose_world': [[0,0,0],[0,0,0]]}
            rows = []
            def trace(n, step, verdict, use, *, qualified=True, qc=True):
                run = f'atlas-demo{n:04}-a01'
                d = output/'operator-traces'/run
                d.mkdir(parents=True)
                status = dict(run_id=run, demo=n, status='closed', qc=qc, reset_verified=True,
                              actual_seed=543210+n, score=35)
                rows.append(status)
                probe = dict(type='atlas_probe', gate=gate, start_step=step, action_end_step=step+5,
                    settled_step=step+7, verdict=verdict, views=['overview','robot_1_wrist'],
                    evidence='same fold remained pinned' if verdict=='retained' else 'fold fell at settling',
                    motion_qualified=qualified, skill_id=use, proof_robot=1, measured_displacement_m=delta)
                events = [dict(type='atlas_observation', step=step, evidence='yellow fold at R1 pad', skill_id=use),
                          dict(type='applied_segment', start_step=step, end_step=step+2, actual_steps=2,
                               action_source='model', applied_action=action),
                          dict(type='applied_segment', start_step=step+2, end_step=step+5, actual_steps=3,
                               action_source='model', applied_action=action),
                          dict(type='applied_segment', start_step=step+5, end_step=step+7, actual_steps=2,
                               action_source='controller_settle', applied_action=[[0]*9,[0]*9]), probe, probe]
                (d/'decisions.jsonl').write_text(''.join(json.dumps(e)+'\n' for e in events))
            trace(15,3,'retained','none')
            trace(16,8,'retained',skill_id)
            trace(17,14,'lost',skill_id)
            trace(18,15,'retained',skill_id,qualified=False)
            trace(19,7,'retained',skill_id,qc=False)
            trace(20,12,'retained',skill_id)
            path = output/'operator-traces/atlas-demo0020-a01/decisions.jsonl'
            events = [json.loads(line) for line in path.read_text().splitlines()]
            for event in events:
                if event.get('action_source') == 'model':
                    # A different real lift direction can still succeed as a new opening.
                    event['applied_action'][1][0] = .9
            path.write_text(''.join(json.dumps(e)+'\n' for e in events))
            registry = skills.refresh_registry(output,rows)
            card = registry['cards'][skill_id]
            self.assertEqual((card['claimed_reuses'],card['reuses'],card['retained'],card['failures']),(4,2,1,1))
            self.assertEqual((card['lost'],card['uncertain'],card['unqualified_claims']),(1,0,1))
            self.assertEqual(card['distinct_reuse_seeds'],[543226])
            self.assertEqual((card['source_actual_seed'],card['distinct_cross_seed_reuse_seeds']),(543225,[543226]))
            self.assertEqual(card['status'],'reproduced_in_training')
            self.assertEqual(card['unmatched_claims'],1)
            self.assertEqual(len(registry['cards']),3)
            self.assertEqual(skills.select_skills(registry),[skill_id])
            prompt = skills.actor_skill_prompt(registry,[skill_id])
            self.assertIn('yellow fold at R1 pad',prompt)
            for private in ['543226','actual_seed','score','distinct_reuse','motion_qualified']:
                self.assertNotIn(private,prompt)
            stored = (output/'atlas/skills.json').read_bytes()
            self.assertEqual(skills.refresh_registry(output,rows),registry)
            self.assertEqual((output/'atlas/skills.json').read_bytes(),stored)
            old = json.loads(stored)
            old['schema'] = 'atlas-public-skill-memory-v1'
            old['cards'][skill_id].update(reuses=999,failures=998)
            (output/'atlas/skills.json').write_text(json.dumps(old))
            self.assertEqual(skills.refresh_registry(output,rows),registry)
            self.assertEqual((output/'atlas/skills.json').read_bytes(),stored)

    def test_grasp_load_requires_target_command_and_measured_height(self):
        a = [[0.]*9,[0.]*9]
        a[1][8] = 1.
        a[0][3] = .2
        delta = {'grasp_pose_base': [[0,0,.03],[0,0,.0001]], 'base_pose_world': [[0,0,0],[.1,0,0]]}
        self.assertFalse(skills.motion_qualified('first_supported_grasp',a,delta,1))
        a[1][3]=.2
        self.assertFalse(skills.motion_qualified('first_supported_grasp',a,delta,1))
        delta['grasp_pose_base'][1][2]=.01
        self.assertTrue(skills.motion_qualified('first_supported_grasp',a,delta,1))
        a[1][8] = -1.
        self.assertFalse(skills.motion_qualified('first_supported_grasp',a,delta,1))

    def test_wrist_path_review_rejects_overpass_hidden_cuff_and_same_opening(self):
        from participant.collection.atlas import grounded_wrists
        views = ['overview','robot_1_wrist']
        def proof(side, sleeve):
            return dict(side=side,sleeve_path=sleeve,views=views,traced_fingertip_inside_sleeve=True,
                        cuff_encircles_wrist=True,retained_after_settle=True,visual_trace='same sleeve cuff past wrist')
        left, right = proof('left_wrist','opening_A'), proof('right_wrist','opening_B')
        review = dict(views=views,verdict='retained',wrist_relation='cuff_seated',wrist_proofs=[left,right])
        self.assertEqual(grounded_wrists(review,'one_elbow')['verdict'],'retained')
        for relation in ('overhead_pass','fingertip_outside','loose_drape','first_wrist_lost'):
            result = grounded_wrists(dict(review,wrist_relation=relation,wrist_proofs=[left]),'both_wrists')
            self.assertEqual(result['verdict'],'lost')
            self.assertEqual(result['seated_wrists'],['left_wrist'])
        for invalid in (dict(right,views=['overview']),dict(right,sleeve_path='opening_A'),
                        dict(right,cuff_encircles_wrist=False),dict(right,traced_fingertip_inside_sleeve=False)):
            result = grounded_wrists(dict(review,wrist_proofs=[left,invalid]),'both_elbows')
            self.assertEqual(result['verdict'],'uncertain')
            self.assertEqual(result['wrist_relation'],'sightline_uncertain')


    def test_rotation_distinguishes_sign_equivalence_and_zero_quaternions(self):
        import numpy as np
        poses = np.zeros((2,7))
        poses[:,3] = 1
        rotated = poses.copy()
        rotated[0,3:5] = [np.cos(.15),np.sin(.15)]
        rotated[1,3] = -1
        self.assertEqual(skills.measured_rotation({'grasp_pose_base':poses},{'grasp_pose_base':rotated}),
                         {'grasp_pose_base':[.3,0.]})
        rotated[0,3:] = 0
        self.assertIsNone(skills.measured_rotation({'grasp_pose_base':poses},{'grasp_pose_base':rotated})
                          ['grasp_pose_base'][0])

    def test_global_miss_never_labels_the_other_occluded_wrist(self):
        from participant.collection.atlas import wrist_side_status
        views = ['overview','robot_0_head']
        target = dict(side='right_wrist',sleeve_path='opening_A',visual_trace='finger outside',views=views)
        hidden = dict(side='left_wrist',sleeve_path='unresolved',visual_trace='occluded',views=views)
        self.assertEqual(wrist_side_status([target,hidden],[],views),
                         {'right_wrist':'unconfirmed','left_wrist':'unconfirmed'})
        target['side_relation']='fingertip_outside'
        hidden['side_relation']='sightline_uncertain'
        self.assertEqual(wrist_side_status([target,hidden],[],views),
                         {'right_wrist':'fingertip_outside','left_wrist':'sightline_uncertain'})
        hidden['side_relation']='fingertip_outside'
        self.assertEqual(wrist_side_status([target,hidden],[],views)['left_wrist'],'unconfirmed')

    def test_frozen_first_block_uses_original_wrist_schema_on_both_arms(self):
        from unittest.mock import Mock
        from participant.collection.atlas import blinded_probe
        for later in (False, True):
            actor = Mock()
            actor.invoke.return_value = dict(decision=dict(verdict='lost',views=['overview','robot_0_head'],
                wrist_relation='fingertip_outside',wrist_proofs=[],partial_gain='none',evidence='outside'))
            diagnostic = blinded_probe(lambda name:actor,Path('.'),'one_wrist','follow the rim',10,15,17,
                                       wrist_proof=True,localized_sides=later)
            schema = actor.invoke.call_args.args[2]
            wrist = schema['properties']['wrist_proofs']['items']
            self.assertEqual('side_relation' in wrist['required'],later)
            self.assertEqual(diagnostic['verdict'],'lost')
            self.assertEqual(set(diagnostic['wrist_side_status'].values()),{'unconfirmed'})

    def test_bilateral_hem_needs_each_wrist_two_views_and_same_supported_edge(self):
        from participant.collection.atlas_presentation import grounded
        from participant.collection.atlas import CAMERAS
        views=['robot_0_head','overview']
        proofs=[dict(side=side,views=views,hem_at_wrist_line_after_settle=True,visual_trace='yellow rim traced')
                for side in ('left_wrist','right_wrist')]
        record=dict(verdict='retained',views=views,evidence='hem lies across both traced wrist lines',
                    both_folds_supported=True,same_continuous_lower_hem=True,presentation_proofs=proofs)
        self.assertEqual(grounded(record,CAMERAS)['verdict'],'retained')
        for change in (dict(presentation_proofs=proofs[:1]),dict(both_folds_supported=False),
                       dict(same_continuous_lower_hem=False),dict(presentation_proofs=[proofs[0],dict(proofs[1],views=views[:1])])):
            self.assertEqual(grounded(dict(record,**change),CAMERAS)['verdict'],'uncertain')


    def test_next_block_selects_one_valid_example_per_real_grasp_robot(self):
        def card(key,gate,role,retained=0,rank=1):
            return dict(id=key,gate=gate,proof_robot=role,retained=retained,reuses=retained,
                        distinct_reuse_seeds=[435] if retained else [],distinct_cross_seed_reuse_seeds=[],
                        failures=0,bootstrap=False,demo=rank,settled_step=70)
        cards = [card('first-left','first_supported_grasp',1), card('first-right','first_supported_grasp',0),
                 card('second-right','two_supported_grasps',0), card('second-left','two_supported_grasps',1),
                 card('reproduced','first_supported_grasp',1,retained=1),card('untested-new','first_supported_grasp',1,rank=30),
                 card('unknown','first_supported_grasp',None),card('opening','opening_lifted',None)]
        def chosen(sequence):
            return skills.select_skills({'cards':{c['id']:c for c in sequence}})
        selected=chosen(cards)
        self.assertEqual(len(selected),5)
        self.assertEqual(set(selected),{'first-right','reproduced','second-right','second-left','opening'})
        self.assertEqual(selected[0],'reproduced')
        self.assertEqual(chosen(reversed(cards)),selected)
