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

    def test_signed_motion_and_after_gate_required(self):
        d = dict(hypothesis_id='wrist_entry_low', target_gate='one_wrist', entry_gate='carried_to_hands')
        e = visible_action(d['hypothesis_id'], 25)
        source = dict(verified_landmarks={'carried_to_hands':20,'one_wrist':40}, step=55,
                      gate_metrics={'one_wrist':dict(settled_step=40, verdict='retained')}, factor_actions=[e])
        self.assertEqual(rr.stage_metrics(source,d)['factor_actions'], 1)
        for action in (dict(e, step=10, action_end_step=15), dict(e, action_end_step=41),
                       dict(e, measured_displacement_m={}), dict(e, factor_robot='robot_1')):
            self.assertEqual(rr.stage_metrics(dict(source, factor_actions=[action]),d)['factor_actions'], 0)

    def test_astra_only_accepted_on_valid_basis_and_training_rows(self):
        data = cohort()
        ex.update_decisions(data, atlas.PROGRESS_ENDS)
        recent = rr.training(data['completed'])
        digest = dict(status='ready', origin='astra_ultra', basis_block=0, hypothesis_id='opening_stagger',
                      evidence_run_ids=[recent[0]['run_id']])
        design = rr.pick_block(data,1,'elbows',digest)
        self.assertEqual(design['selection'], 'independent_astra_analyst')
        for wrong in (dict(digest,origin='deterministic_fallback'), dict(digest,basis_block=9),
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
