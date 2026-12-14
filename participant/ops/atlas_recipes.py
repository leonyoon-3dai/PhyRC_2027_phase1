"""Frozen reversible one-factor recipe changes for fresh Atlas dressing rollouts."""
import hashlib
import json
from statistics import median

from participant.collection.atlas import CAMERAS
from participant.collection.atlas_presentation import grounded
from participant.collection.codex_actor import DEFAULT_MODEL, SOL_MODEL

# Targets are cumulative physical gates. The entry gate defines the denominator for
# testing a maneuver; missed opportunities and final scores remain visible separately.
STAGES = ('first_supported_grasp', 'two_supported_grasps', 'opening_lifted', 'carried_to_hands',
          'one_wrist', 'both_wrists', 'one_elbow', 'both_elbows', 'collar_at_crown',
          'neck_through', 'one_shoulder', 'both_shoulders')
# id, target, Korean operator label, single additional public-motion instruction,
# and compatible non-gripper official action channels on the reported robot.
BILATERAL_WRIST = 'bilateral_wrist_presentation'
WRIST_PROPOSAL = dict(source='operator_observation_2026-11-30', stage='before_first_sleeve_entry',
                       manipulation='present_one_supported_lower_hem_across_both_wrist_lines',
                       comparison='incumbent_sequential_first_sleeve_entry', target='one_wrist',
                       eligibility='hand_waypoint_on_two_training_resets_with_an_unseated_wrist',
                       scoring='unchanged_official_component_awards_and_settled_cuff_gates')
HYPOTHESES = {
    'grasp_sightline': (STAGES[0], '첫 파지 전 측면 시야', 'Before the first pinch, change the free wrist or base yaw to reveal the target edge against the table.', (2, 5, 6)),
    'grasp_edge': (STAGES[0], '첫 파지 가장자리 재선택', 'Approach the nearest exposed outer fold from the free side before the first pinch.', (0, 1, 4)),
    'second_grasp_slack': (STAGES[1], '두 번째 파지 전 장력 완화', 'Before pinching the second fold, ease the free arm toward the anchored fold enough to leave visible local slack.', (0, 1, 4)),
    'second_grasp_oblique': (STAGES[1], '두 번째 파지 사선 접근', 'Approach the opposite free fold obliquely from outside the supporting pads before the second pinch.', (0, 1, 2, 5)),
    'opening_spread': (STAGES[2], '입구 한쪽 측면 벌리기', 'With both folds retained, shift one free-side lip laterally while keeping the opposite lip in place.', (1, 2, 4, 5)),
    'opening_stagger': (STAGES[2], '입구 높이 차로 벌리기', 'Lift only one of the two supported lips slightly to separate the visible opening vertically.', (3,)),
    'transport_short': (STAGES[3], '첫 운반 5전이 제한', 'Limit the first transport action toward the hands to at most 5 transitions.', (0, 1, 4)),
    'transport_oblique': (STAGES[3], '운반 진입 사선 정렬', 'Before straight transport, make one short oblique base alignment to clear the supported opening’s path toward the hands.', (0, 1, 2)),
    BILATERAL_WRIST: (STAGES[4], '첫 소매 전 양 손목에 노란 밑단 정렬',
                      'Before the first sequential sleeve entry, keep both distinct folds supported and make one '
                      'bounded presentation of the same yellow lower hem across BOTH identifiable wrist lines. '
                      'Inspect that bilateral contact after settling, then seat one cuff and the other as usual. '
                      'Contact establishes the starting alignment only; cuff passage still requires fingertips inside '
                      'their own sleeve and the rim retained past the wrist in two views.', (0, 1, 3, 4, 5)),
    'wrist_entry_low': (STAGES[4], '손끝 아래에서 첫 소매 정렬', 'Immediately before entering the first sleeve, lower the free lip just below the visible fingertips as a distinct bounded adjustment.', (3,)),
    'wrist_parallel': (STAGES[4], '손목과 평행하게 소매 정렬', 'Before first sleeve entry, yaw the opening to align its long direction with the traced forearm.', (2, 5)),
    'seat_anchor': (STAGES[5], '첫 소매 고정 후 반대 소매 진입', 'Keep the first seated sleeve-side arm stationary during the opposite side’s bounded entry movement.', (0, 1, 3, 4, 5)),
    'second_wrist_oblique': (STAGES[5], '반대 소매 사선 접근', 'Approach the opposite fingertips slightly from the outside while keeping the first seated sleeve visibly anchored.', (0, 1, 2, 5)),
    'elbow_alternate': (STAGES[6], '팔꿈치 한쪽 선행', 'Once both cuffs are seated, advance only the clearer sleeve toward its traced elbow before moving the partner.', (0, 1, 3, 4)),
    'elbow_slack': (STAGES[7], '반대 팔꿈치 여유분 확보', 'With the first elbow still covered, feed a small amount of slack before moving the second sleeve past its elbow.', (0, 1, 4)),
    'collar_center': (STAGES[8], '목선 중심 정렬', 'With both elbows seated, center the actual neckline above the crown before lifting further.', (0, 1, 4)),
    'neck_clear': (STAGES[9], '목선 앞쪽 여유', 'Ease the front neckline clear of the face before easing its back edge below the crown.', (0, 1, 3, 4)),
    'shoulder_roll': (STAGES[10], '어깨 한쪽 우선 안착', 'Seat the visible neckline on the clearer shoulder with a small outward wrist roll.', (5, 7)),
    'shoulder_slack': (STAGES[11], '반대 어깨 여유분', 'After one shoulder seats, feed slack from that side before seating the opposite shoulder.', (0, 1, 4)),
}
BASE = 'transport-20'
SHORT = 'transport-5'
ANALYST_PROVENANCE = ('astra_ultra', DEFAULT_MODEL, 'ultra')


def has_analyst_provenance(report):
    return (report.get('origin'), report.get('model'), report.get('effort')) in (
        ANALYST_PROVENANCE, ('sol_ultra', SOL_MODEL, 'ultra'), ('astra_ultra', 'gpt-6.2-astra', 'ultra'),
    )


def assignment_label(role, arm, factor, transport_limit):
    """Describe the maneuver assigned to this arm in operator-facing records."""
    if role == 'collection':
        return '기본 수집'
    if factor == BILATERAL_WRIST:
        if arm == 'baseline':
            return '기준 · 한 손씩 소매에 진입해 손목 정착'
        return '후보 · 양 손목에 노란 밑단 정렬 후 한 손씩 소매 진입'
    if arm == 'baseline':
        if factor == 'transport_short' and type(transport_limit) is int:
            return f'기준 · 첫 운반 최대 {transport_limit}전이'
        return '기준 · 현재 채택한 동작'
    return '후보 · ' + HYPOTHESES[factor][1]


def catalog(study):
    return study.setdefault('recipes', {
        BASE: dict(id=BASE, transport_limit=20, factors=[]),
        SHORT: dict(id=SHORT, transport_limit=5, factors=[]),
    })


def insert_recipe(study, baseline, factor):
    if factor == 'transport_short' and baseline['id'] == BASE:
        return catalog(study)[SHORT]
    factors = sorted(baseline['factors'] if factor == 'transport_short' else [*baseline['factors'], factor])
    identity = dict(transport_limit=5 if factor == 'transport_short' else baseline['transport_limit'], factors=factors)
    if factor == BILATERAL_WRIST or baseline.get('presentation_recovery'):
        identity['presentation_recovery'] = True
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:12]
    rid = 'recipe-' + digest
    return catalog(study).setdefault(rid, dict(identity, id=rid, parent=baseline['id'], added_factor=factor))


def training(history):
    return [r for r in history if r.get('qc') and r.get('reset_verified') and r.get('evaluation_valid')
            and type(r.get('actual_seed')) is int and (r.get('experiment') or {}).get('role') != 'heldout'
            and not (r.get('feedback') or r.get('last_guidance') or r.get('user_interventions'))
            and r.get('reason') in ('recovery_exhausted', 'visual_plateau', 'repeated_probe_failure',
                                    'environment_end', 'hard_horizon', 'full_score', 'bilateral_elbow_visual')]


def bottleneck(rows, goal):
    frontier = STAGES if goal == 'full_dressing' else STAGES[:8]
    histogram = dict.fromkeys(frontier, 0)
    for row in rows:
        verified = row.get('verified_landmarks', {})
        furthest = max((i for i, gate in enumerate(frontier) if gate in verified), default=-1)
        if furthest + 1 < len(frontier):
            histogram[frontier[furthest + 1]] += 1
    # More immature failed stages win ties, including when there is no training sample.
    return max(histogram, key=histogram.get), histogram


def fresh_variation(study, history, goal):
    """Change one maneuver at the latest left-lane bottleneck, preferring the least tried option."""
    base = catalog(study)[study.get('default_recipe', BASE)]
    left = [row for row in training(history) if row['lane'] == 'left']
    target, _ = bottleneck(left[-1:], goal)
    options = [name for name, spec in HYPOTHESES.items() if spec[0] == target
               and name not in base['factors'] and not (name == 'transport_short' and base['transport_limit'] <= 5)]
    if not options:
        return base, None
    used = [(row.get('experiment') or {}).get('fresh_variation') for row in left]
    factor = min(options, key=used.count)
    return insert_recipe(study, base, factor), factor


def pick_block(data, block, goal, analyst=None):
    study = data['skill_experiment']
    recipes = catalog(study)
    baseline = recipes[study.setdefault('default_recipe', SHORT if study['default_arm'] == 'candidate' else BASE)]
    recent = training(data['completed'])[-12:]
    target, histogram = bottleneck(recent, goal)
    if block % 3 == 0 and baseline['id'] != BASE:
        factor = baseline.get('added_factor', 'transport_short')
        gate = HYPOTHESES[factor][0]
        gate_index = STAGES.index(gate)
        return dict(baseline_recipe=baseline.get('parent', BASE), candidate_recipe=baseline['id'], hypothesis_id=factor,
                    target_gate=gate, entry_gate=STAGES[gate_index-1] if gate_index else None,
                    selection='audit_deployed_recipe', training_frontier_counts=histogram,
                    provenance=WRIST_PROPOSAL if factor == BILATERAL_WRIST else None,
                    evidence_run_ids=[r['run_id'] for r in recent])
    earlier = [b.get('design') for b in study['blocks'].values() if b.get('design')]
    previous = [d for d in study['decisions'] if d.get('target_gate') == target]
    forced_upstream = (len(previous) >= 2 and all('exposure' in d['evidence']['development'] for d in previous[-2:])
                       and STAGES.index(target) > 0)
    if forced_upstream:
        target = STAGES[STAGES.index(target) - 1]
    at_hands = [r for r in recent if 'carried_to_hands' in (r.get('verified_landmarks') or {})]
    bilateral_ready = (len({r['actual_seed'] for r in at_hands}) >= 2 and
                       any('one_wrist' not in r['verified_landmarks'] for r in at_hands))
    allowed = [h for h, spec in HYPOTHESES.items() if h not in baseline['factors']
               and (h != BILATERAL_WRIST or bilateral_ready)
               and not (h == 'transport_short' and baseline['transport_limit'] == 5)
               and (goal == 'full_dressing' or STAGES.index(spec[0]) < 8)]
    # Avoid choosing the same negative on the same incumbent while alternatives exist.
    tried = {h['hypothesis_id'] for h in earlier if h['baseline_recipe'] == baseline['id']}
    # The first frozen 20-vs-5 design predates recipe objects and already tested this factor.
    if baseline['id'] == BASE:
        tried.add('transport_short')
    options = [h for h in allowed if HYPOTHESES[h][0] == target]
    untried = [h for h in options if h not in tried]
    if not untried:
        untried = sorted((h for h in allowed if h not in tried),
                         key=lambda h: abs(STAGES.index(HYPOTHESES[h][0]) - STAGES.index(target)))
    if not untried:
        # Revisit the least recently evaluated remaining candidate on new matched resets.
        last = {d['hypothesis_id']: i for i, d in enumerate(earlier)}
        untried = sorted(allowed, key=lambda h: last.get(h, -1))
    hypothesis = untried[0] if untried else None
    origin = 'measured_training_bottleneck'
    for decision in reversed(study['decisions']):
        supported = decision.get('hypothesis_id')
        if (decision.get('action') == 'archive_branch_for_comparison' and supported in allowed
                and supported not in tried):
            hypothesis = supported
            origin = 'retest_supported_branch_on_incumbent'
            break
    known_runs = {r['run_id'] for r in training(data['completed'])}
    note = None
    if (analyst and analyst.get('status') == 'ready' and has_analyst_provenance(analyst)
            and analyst.get('basis_block') == block - 1):
        proposed, refs = analyst.get('hypothesis_id'), analyst.get('evidence_run_ids')
        measured = proposed in allowed and proposed not in tried and histogram.get(HYPOTHESES[proposed][0], 0) > 0
        if (origin == 'measured_training_bottleneck' and (proposed in untried or (measured and not forced_upstream))
                and isinstance(refs, list) and refs and set(refs) <= known_runs):
            hypothesis = proposed
            origin = ('independent_sol_analyst' if analyst['origin'] == 'sol_ultra'
                      else 'independent_astra_analyst')
            note = {k: analyst.get(k) for k in ('positive_ref', 'negative_ref', 'diagnosis', 'prediction', 'origin')}
    # Factor space exhausted after sustained success: independently replicate the last
    # accepted maneuver against its archived parent instead of registering a no-op.
    if hypothesis is None:
        hypothesis = baseline['added_factor']
        candidate, baseline = baseline, recipes[baseline['parent']]
        origin = 'replication_against_parent'
    else:
        candidate = insert_recipe(study, baseline, hypothesis)
    target = HYPOTHESES[hypothesis][0]
    index = STAGES.index(target)
    return dict(baseline_recipe=baseline['id'], candidate_recipe=candidate['id'], hypothesis_id=hypothesis,
                target_gate=target, entry_gate=STAGES[index - 1] if index else None,
                selection=origin, analyst_evidence=note, training_frontier_counts=histogram,
                provenance=WRIST_PROPOSAL if hypothesis == BILATERAL_WRIST else None,
                evidence_run_ids=(analyst['evidence_run_ids'] if note is not None
                                  else [r['run_id'] for r in recent]))


def recipe_prompt(recipe, goal):
    instructions = [HYPOTHESES[h][2] for h in recipe['factors']]
    if recipe.get('presentation_recovery'):
        instructions.append('If the supported hem misses or one wrist is occluded, preserve the stronger '
                            'fold. Change one contact or sightline and allow one repeat presentation before '
                            'the first cuff seats. Use the same transition and recovery budget.')
    if goal == 'full_dressing' and BILATERAL_WRIST in recipe['factors']:
        instructions.append('After both elbows are retained, reuse that established bilateral support while '
                            'presenting the separate collar to the neck and shoulders under the common full-dressing plan.')
    return ' '.join(instructions)


def compatible_factor(event, hypothesis):
    action = event.get('action')
    if not isinstance(action, list) or len(action) != 2 or any(not isinstance(r, list) or len(r) != 9 for r in action):
        return False
    role = event.get('factor_robot')
    robots = {'robot_0': [0], 'robot_1': [1], 'both': [0, 1]}.get(role, [])
    axes = HYPOTHESES[hypothesis][3]
    if not robots or event.get('action_end_step', 0) <= event.get('step', 0):
        return False
    delta = event.get('measured_displacement_m') or {}
    angles = event.get('measured_rotation_rad') or {}
    def translated(r):
        return any(sum(x*x for x in d[r]) >= 0.002**2 for d in delta.values() if len(d) == 2)
    def rotated(r):
        return any(d and d[r] is not None and d[r] >= 0.01 for d in angles.values() if d and len(d) == 2)
    robots = [r for r in robots if translated(r) or rotated(r)]
    if not robots:
        return False
    pad = delta.get('grasp_pose_base')
    if hypothesis == BILATERAL_WRIST:
        grips = event.get('closed_grips_before_after')
        if grips != [[True, True], [True, True]]:
            return False
    if hypothesis == 'wrist_entry_low':
        return bool(pad and any(action[r][3] <= -0.05 and pad[r][2] <= -0.002 for r in robots))
    if hypothesis == 'opening_stagger':
        return bool(pad and any(action[r][3] >= 0.05 and abs(action[1-r][3]) < 0.05
                                and pad[r][2] >= 0.002 for r in robots))
    if hypothesis in ('seat_anchor', 'elbow_alternate'):
        return any(max(abs(action[r][axis]) for axis in axes) >= 0.05 and
                   max(abs(v) for v in action[1-r][:8]) < 0.05 for r in robots)
    return any(abs(action[r][axis]) >= 0.05 for r in robots for axis in axes)


def stage_metrics(row, design):
    target, entry = design['target_gate'], design['entry_gate']
    gates = row.get('gate_metrics') or {}
    confirmed = row.get('verified_landmarks') or {}
    endpoint = gates.get(target, {})
    factor = design['hypothesis_id']
    before = endpoint.get('settled_step', row.get('step', 0))
    after = confirmed.get(entry, 0) if entry else 0
    executed = [e for e in row.get('factor_actions', []) if e.get('factor_id') == factor
                and e.get('step', -1) >= after and e['action_end_step'] <= before and compatible_factor(e, factor)]
    presentation = row.get('bilateral_presentation') or {}
    if factor == BILATERAL_WRIST:
        # A moving robot and two closed grips cannot establish where the fabric rested.
        # Credit exposure only for the same independently reviewed, settled intervention.
        try:
            documented = grounded(presentation, CAMERAS)['verdict'] == 'retained'
        except (KeyError, ValueError, TypeError):
            documented = False
        executed = [e for e in executed if documented and presentation.get('factor_id') == factor
                    and presentation.get('decision_index') == e.get('decision_index') and presentation.get('motion_qualified')
                    and presentation.get('start_step') == e.get('step')
                    and presentation.get('action_end_step') == e.get('action_end_step')
                    and e['action_end_step'] < presentation.get('settled_step', 0) <= before]
    return dict(entered=not entry or entry in confirmed, target_retained=target in confirmed and
                endpoint.get('verdict') == 'retained', target_wall_s=endpoint.get('wall_s'),
                target_calls=endpoint['actor_calls'] + endpoint['reviewer_calls'] if
                isinstance(endpoint.get('actor_calls'), int) and isinstance(endpoint.get('reviewer_calls'), int) else None,
                tested_target=(row.get('gate_attempts') or {}).get(target, 0), factor_actions=len(executed),
                presentation_verdict=presentation.get('verdict') if factor == BILATERAL_WRIST else None,
                upstream_retained=[g for g in STAGES[:STAGES.index(target)] if g in confirmed])


def partial_score_status(pairs):
    breakdowns = [v.get('score_breakdown') for a in pairs for v in a.values()]
    if not any(isinstance(b, dict) and b for b in breakdowns):
        return None  # Legacy traces may have only the aggregate.
    if not all(isinstance(b, dict) and set(b) == set(breakdowns[0]) for b in breakdowns):
        return 'insufficient_official_components'
    for stage in breakdowns[0]:
        if any(a['candidate']['score_breakdown'][stage] < a['baseline']['score_breakdown'][stage] for a in pairs):
            return 'regression'
    return None


def assess_stage(comparisons):
    arms = [c['arms'] for c in comparisons]
    exposed = [a for a in arms if all(v['entered'] for v in a.values())]
    if len(exposed) < 2 or not all(all(v['tested_target'] for v in a.values()) for a in exposed):
        return 'insufficient_target_exposure'
    if not all(a['candidate']['factor_actions'] for a in exposed):
        return 'no_observed_factor_exposure'
    if any(a['baseline']['factor_actions'] for a in exposed):
        return 'factor_reported_on_both_arms'
    partial = partial_score_status(arms)
    if partial:
        return partial
    for gate in {g for a in arms for v in a.values() for g in v['upstream_retained']}:
        if sum(gate in a['candidate']['upstream_retained'] for a in arms) < sum(
                gate in a['baseline']['upstream_retained'] for a in arms):
            return 'regression'
    for key in ('target_retained', 'score'):
        if any(v[key] is None for a in arms for v in a.values()):
            return 'insufficient_metrics'
        if sum(a['candidate'][key] for a in arms) < sum(a['baseline'][key] for a in arms):
            return 'regression'
    same = [a for a in exposed if all(v['target_retained'] for v in a.values())]
    if not same:
        return 'insufficient_common_waypoint_evidence'
    ratios = []
    for key in ('target_wall_s', 'target_calls'):
        if any(not v[key] for a in same for v in a.values()):
            return 'insufficient_metrics'
        ratios.append(median(a['candidate'][key] / a['baseline'][key] for a in same))
    if max(ratios) > 1.10:
        return 'regression'
    gain = any(sum(a['candidate'][k] for a in arms) > sum(a['baseline'][k] for a in arms)
               for k in ('target_retained', 'score'))
    return 'improved' if gain or min(ratios) <= 0.90 else 'parity'
