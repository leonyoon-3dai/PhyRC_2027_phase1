import unittest

from participant.ops import atlas_experiment as ex
from participant.ops import atlas_recipes as rr
from participant.ops import dressing_atlas as atlas
from tests.test_atlas_experiment import cohort, fresh, finish


def visible_action(hypothesis, step=12):
    commands = [[0.0]*9 for _ in range(2)]
    commands[0][rr.HYPOTHESES[hypothesis][3][0]] = -0.2 if hypothesis == 'wrist_entry_low' else 0.2
    return dict(factor_id=hypothesis, step=step, action_end_step=step+2, action=commands,
                factor_robot='robot_0', measured_displacement_m={'grasp_pose_base': [[0., 0., -0.01], [0., 0., 0.]]})


def simulate(data, index, candidate_points=5, has_motion=True):
    for lane in ('right', 'left'):
        row = fresh(lane, index)
        ex.assign(data, row, lambda: (['frozen'], 'camera example'))
        row = finish(row, row['seed'])
        if row['experiment'].get('hypothesis_id'):
            spec = row['experiment']
            entry, target = spec['entry_gate'], spec['target_gate']
            times = {g: 10 for g in rr.STAGES[:rr.STAGES.index(target)]}
            times[target] = 44
            event = visible_action(spec['hypothesis_id'])
            row.update(step=60, verified_landmarks=times, gate_attempts={target:1},
                       gate_metrics={target: dict(verdict='retained', settled_step=44, wall_s=30,
                                                  actor_calls=4, reviewer_calls=2)},
                       factor_actions=[event] if has_motion and spec['arm'] == 'candidate' else [],
                       score=candidate_points if spec['arm'] == 'candidate' else 0)
        data['completed'].append(row)
    ex.update_decisions(data, atlas.PROGRESS_ENDS)


class Recipes(unittest.TestCase):
    def test_fresh_variations_use_the_latest_left_failure_and_change_the_approach(self):
        left = dict(lane='left', qc=True, reset_verified=True, evaluation_valid=True, actual_seed=19,
                    reason='recovery_exhausted', verified_landmarks={'opening_lifted': 80})
        right = dict(left, lane='right', verified_landmarks={'one_wrist': 95})
        study = {}
        first, factor = rr.fresh_variation(study, [left, right], 'elbows')
        self.assertEqual((factor, first['transport_limit']), ('transport_short', 5))
        retry = dict(left, experiment={'role': 'collection', 'fresh_variation': factor})
        second, factor = rr.fresh_variation(study, [left, retry, right], 'elbows')
        self.assertEqual((factor, second['factors']), ('transport_oblique', ['transport_oblique']))

    def test_single_change_frozen_and_partial_score_can_promote_only_with_actual_exposure(self):
        for observed in (True, False):
            data = cohort()
            ex.update_decisions(data, atlas.PROGRESS_ENDS)
            for i in range(4, 9):
                simulate(data, i, has_motion=observed)
            study = data['skill_experiment']
            design = study['blocks']['1']['design']
            self.assertNotEqual(design['hypothesis_id'], 'transport_short')
            recipes = study['recipes']
            parent = recipes[design['baseline_recipe']]
            candidate = recipes[design['candidate_recipe']]
            self.assertEqual(parent['transport_limit'], candidate['transport_limit'])
            self.assertEqual(set(candidate['factors']) - set(parent['factors']), {design['hypothesis_id']})
            winner = candidate if observed else parent
            self.assertEqual(study['default_recipe'], winner['id'])
            self.assertEqual(study['decisions'][-1]['action'], 'promote' if observed else 'retain_incumbent')
            if not observed:
                self.assertEqual(study['decisions'][-1]['evidence']['heldout'], 'no_observed_factor_exposure')

    def test_each_matched_arm_and_each_candidate_require_attributable_exposure(self):
        data = cohort()
        ex.update_decisions(data, atlas.PROGRESS_ENDS)
        for i in range(4, 9):
            simulate(data, i)
        pairs = data['skill_experiment']['pairs']
        arms = [pairs[str(i)]['comparison'] for i in (5,6)]
        arms[1]['arms']['candidate']['factor_actions'] = 0
        self.assertEqual(rr.assess_stage(arms), 'no_observed_factor_exposure')
        arms[1]['arms']['candidate']['factor_actions'] = 1
        arms[0]['arms']['baseline']['tested_target'] = 0
        self.assertEqual(rr.assess_stage(arms), 'insufficient_target_exposure')
        arms[0]['arms']['baseline']['tested_target'] = 1
        for pair in arms:
            for v in pair['arms'].values():
                v.update(score=5, score_breakdown={'pickup': 5, 'first_sleeve': 0})
        arms[1]['arms']['candidate']['score_breakdown'] = {'pickup':0, 'first_sleeve': 5}
        self.assertEqual(rr.assess_stage(arms), 'regression')
        arms[1]['arms']['candidate']['score_breakdown'] = None
        self.assertEqual(rr.assess_stage(arms), 'insufficient_official_components')

    def test_earlier_gate_after_two_unexposed_trials_no_holdout_in_selection(self):
        data = cohort()
        ex.update_decisions(data, atlas.PROGRESS_ENDS)
        s = data['skill_experiment']
        recent = rr.training(data['completed'])
        expected, _ = rr.bottleneck(recent, 'elbows')
        self.assertEqual(expected, 'opening_lifted')
        s['decisions'] += [dict(target_gate=expected, evidence=dict(development='insufficient_target_exposure'))]*2
        data['completed'] += [dict(recent[0], experiment=dict(role='heldout'),
                                   verified_landmarks={'both_elbows': 133})]*16
        design = rr.pick_block(data, 1, 'elbows')
        self.assertEqual(design['target_gate'], 'two_supported_grasps')

    def test_operator_prealignment_is_conditional_and_preserves_separate_cuff_and_collar_targets(self):
        data = cohort()
        ex.update_decisions(data, atlas.PROGRESS_ENDS)
        before = data['skill_experiment']['blocks']['0'].copy()
        self.assertNotEqual(rr.pick_block(data,1,'elbows')['hypothesis_id'], rr.BILATERAL_WRIST)
        rows = rr.training(data['completed'])
        for row in rows:
            row['verified_landmarks']['carried_to_hands'] = 70
        first_seed = rows[0]['actual_seed']
        for row in rows:
            row['actual_seed'] = first_seed
        self.assertNotEqual(rr.pick_block(data,1,'elbows')['hypothesis_id'], rr.BILATERAL_WRIST)
        rows[-1]['actual_seed'] = first_seed+1
        selected = rr.pick_block(data,1,'elbows')
        self.assertEqual(selected['hypothesis_id'], rr.BILATERAL_WRIST)
        self.assertEqual(selected['provenance']['source'], 'operator_observation_2026-11-30')
        self.assertEqual((selected['entry_gate'], selected['target_gate']), ('carried_to_hands', 'one_wrist'))
        candidate = data['skill_experiment']['recipes'][selected['candidate_recipe']]
        self.assertIn('Before the first sequential sleeve entry', rr.recipe_prompt(candidate,'elbows'))
        self.assertTrue(candidate['presentation_recovery'])
        self.assertIn('one repeat presentation', rr.recipe_prompt(candidate, 'elbows'))
        old = dict(candidate)
        del old['presentation_recovery']
        self.assertNotIn('one repeat presentation', rr.recipe_prompt(old, 'elbows'))
        self.assertTrue(rr.insert_recipe(data['skill_experiment'], candidate, 'seat_anchor')['presentation_recovery'])
        self.assertNotIn('separate collar', rr.recipe_prompt(candidate,'elbows'))
        self.assertIn('After both elbows are retained', rr.recipe_prompt(candidate,'full_dressing'))
        self.assertEqual(before, data['skill_experiment']['blocks']['0'])

    def test_bilateral_drape_requires_its_own_settled_review_and_does_not_award_wrist(self):
        h = rr.BILATERAL_WRIST
        d = dict(hypothesis_id=h, target_gate='one_wrist', entry_gate='carried_to_hands')
        e = dict(visible_action(h, 80), decision_index=12, closed_grips_before_after=[[True,True],[True,True]])
        views = ['robot_0_head', 'robot_1_head']
        review = dict(verdict='retained', evidence='same yellow hem across both wrist lines', factor_id=h,
                      decision_index=12, motion_qualified=True, start_step=80, action_end_step=82,
                      settled_step=84, views=views, both_folds_supported=True, same_continuous_lower_hem=True,
                      presentation_proofs=[dict(side=side, views=views, hem_at_wrist_line_after_settle=True,
                                                visual_trace='visible wrist line to yellow hem')
                                           for side in ('left_wrist','right_wrist')])
        row = dict(verified_landmarks={'carried_to_hands':70}, step=100, gate_metrics={}, factor_actions=[e])
        self.assertEqual(rr.stage_metrics(row,d)['factor_actions'], 0)
        complete = rr.stage_metrics(dict(row, bilateral_presentation=review),d)
        self.assertEqual(complete['factor_actions'], 1)
        self.assertFalse(complete['target_retained'])
        self.assertFalse(complete['tested_target'])
        for mismatch in (dict(review,verdict='uncertain'), dict(review,start_step=78),
                         dict(review,views=['robot_0_head']), dict(review,settled_step=82),
                         dict(review, decision_index=99), dict(review, presentation_proofs=review['presentation_proofs'][:1])):
            self.assertEqual(rr.stage_metrics(dict(row,bilateral_presentation=mismatch),d)['factor_actions'], 0)

    def test_signed_motion_and_after_gate_required(self):
        d = dict(hypothesis_id='wrist_entry_low', target_gate='one_wrist', entry_gate='carried_to_hands')
        e = visible_action(d['hypothesis_id'], 25)
        source = dict(verified_landmarks={'carried_to_hands':20,'one_wrist':40}, step=55,
                      gate_metrics={'one_wrist':dict(settled_step=40, verdict='retained')}, factor_actions=[e])
        self.assertEqual(rr.stage_metrics(source,d)['factor_actions'], 1)
        for action in (dict(e, step=10, action_end_step=15), dict(e, action_end_step=41),
                       dict(e, measured_displacement_m={}), dict(e, factor_robot='robot_1')):
            self.assertEqual(rr.stage_metrics(dict(source, factor_actions=[action]),d)['factor_actions'], 0)

    def test_model_proposals_require_valid_provenance_basis_and_training_rows(self):
        data = cohort()
        ex.update_decisions(data, atlas.PROGRESS_ENDS)
        recent = rr.training(data['completed'])
        digest = dict(status='ready', origin='sol_ultra', model='gpt-6.2-sol', effort='ultra',
                      basis_block=0, hypothesis_id='opening_stagger',
                      evidence_run_ids=[recent[0]['run_id']])
        design = rr.pick_block(data,1,'elbows',digest)
        self.assertEqual(design['selection'], 'independent_sol_analyst')
        historical = dict(digest,origin='astra_ultra',model='gpt-6.2-astra')
        self.assertEqual(rr.pick_block(data,1,'elbows',historical)['selection'], 'independent_astra_analyst')
        for wrong in (dict(digest,origin='deterministic_fallback'), dict(digest,origin='astra_ultra'),
                      dict(digest,effort='max'), dict(digest,basis_block=9),
                      dict(digest,evidence_run_ids=['heldout-only'])):
            self.assertEqual(rr.pick_block(data,1,'elbows',wrong)['selection'], 'measured_training_bottleneck')

    def test_peer_ahead_does_not_overwrite_a_newly_certified_incumbent(self):
        data = cohort()
        ex.update_decisions(data, atlas.PROGRESS_ENDS)
        for i in range(4, 9):
            simulate(data, i)
        s = data['skill_experiment']
        version = s['default_recipe']
        frozen = s['blocks']['1']['design']
        self.assertEqual(version, frozen['candidate_recipe'])
        # Simulate asynchronous certification of a different branch after this design was frozen.
        s['default_recipe'] = rr.BASE
        s['decisions'].pop()
        ex.update_decisions(data, atlas.PROGRESS_ENDS)
        self.assertEqual(s['default_recipe'], rr.BASE)
        self.assertEqual(s['decisions'][-1]['action'], 'archive_branch_for_comparison')
        next_plan = rr.pick_block(data,2,'elbows')
        self.assertEqual(next_plan['selection'], 'retest_supported_branch_on_incumbent')
        self.assertEqual(next_plan['baseline_recipe'], rr.BASE)
        self.assertEqual(next_plan['hypothesis_id'], frozen['hypothesis_id'])
