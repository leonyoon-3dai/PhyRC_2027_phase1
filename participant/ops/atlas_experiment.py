"""Assignment and decisions for fresh, independently verified transport comparisons."""
from statistics import median

from participant.ops import atlas_recipes as recipes

VERSION = 'skill-reuse-v4'
BASELINE = 'baseline'
CANDIDATE = 'candidate'
ARMS = (BASELINE, CANDIDATE)
METHOD = {BASELINE: 7, CANDIDATE: 8}
LIMIT = {BASELINE: 20, CANDIDATE: 5}
WRIST_POLICY = 'single-sleeve-wrist-v1'
WRIST_ROUTE = (
    'Prior camera review showed that bilateral transport can bring the opening to the hands while a rim '
    'overlapping a forearm still leaves the wrist unverified. Preserve retained upstream supports and the '
    'clear transport route. Open the yellow lower hem laterally so the two lips and the real sleeve opening '
    'are distinguishable. Work one hand at a time: see the fingertips INSIDE the intended opening and the '
    'rim straddling the wrist line on both sides of that same limb in two views after neutral settling. '
    'Keep this seated sleeve supported, guide the opposite hand into its own sleeve and verify it separately, '
    'then take each retained edge past its elbow. If cloth rides above the fingertips or misses the hand, '
    'retreat the free edge to just below the fingertips and reopen it laterally with slack. If the rim is '
    'still in front of the wrist, realign on the traced forearm before advancing. If occluded, retain the '
    'supported side and change the free wrist or head sightline. Recheck the same cuff in two views before '
    'counting a passage.'
)
ROLES = ('development', 'development', 'heldout', 'heldout', 'collection')


def experiment_state(data):
    return data.setdefault('skill_experiment', dict(protocol=VERSION, pairs={}, blocks={},
                                                    default_arm=BASELINE, decisions=[],
                                                    common_protocol=dict(id=WRIST_POLICY, scope='all_fresh_v4_arms',
                                                         application='before_launch',
                                                         source_run='atlas-demo0014-a01',
                                                         prompt=WRIST_ROUTE)))


def assign(data, row, get_context, get_analyst=None):
    """Pair by each lane's ordinal, independent of wall time, demo number, or retries."""
    if row.get('experiment'):
        return
    study = experiment_state(data)
    pairs = study['pairs']
    side = row['lane']
    # If the allocator restarted after a technical failure, restore the original assignment.
    existing = next((p for p in pairs.values() if p['demos'].get(side) == row['demo']), None)
    if existing is None:
        index = next((i for i in range(len(pairs) + 1)
                      if side not in pairs.get(str(i), {}).get('demos', {})))
        block, slot = divmod(index, len(ROLES))
        if str(block) not in study['blocks']:
            ids, prompt = get_context()
            frozen = dict(skill_cards=ids, skill_prompt=prompt)
            if block:
                frozen['design'] = recipes.pick_block(data, block, row['goal'], get_analyst() if get_analyst else None)
            study['blocks'][str(block)] = frozen
        if str(index) not in pairs:
            # Official nearest-table reset may advance the requested seed by up to 4095.
            seed = (240, 435)[index] if index < 2 else 10000 + index * 4096
            pairs[str(index)] = dict(index=index, block=block, role=ROLES[slot], requested_seed=seed,
                                     goal=row['goal'], demos={}, deployment_arms={})
        existing = pairs[str(index)]
        existing['demos'][side] = row['demo']
    pair = existing
    block = study['blocks'][str(pair['block'])]
    # Cross within each two-seed stratum, alternating the lane that uses the shorter move.
    arm = ARMS[(pair['index'] + int(side == 'right')) % 2]
    if pair['role'] == 'collection':
        arm = pair['deployment_arms'].setdefault(side, study['default_arm'])
    row.update(method_version=VERSION, method=METHOD[arm], seed=pair['requested_seed'], goal=pair['goal'],
               skill_cards=list(block['skill_cards']), skill_prompt=block['skill_prompt'],
               wrist_prompt=study['common_protocol']['prompt'],
               experiment=dict(protocol=VERSION, pair=pair['index'], block=pair['block'], role=pair['role'],
                               arm=arm, first_transport_max_steps=LIMIT[arm], wrist_policy=study['common_protocol']['id']))
    design = block.get('design')
    if design:
        if pair['role'] == 'collection':
            by_lane = pair.setdefault('deployment_recipes', {})
            recipe_id = by_lane.setdefault(side, study['default_recipe'])
        else:
            recipe_id = design[arm + '_recipe']
        recipe = recipes.catalog(study)[recipe_id]
        factor = design['hypothesis_id']
        summary = ('기본 수집' if pair['role'] == 'collection' else
                   ('기준' if arm == BASELINE else '후보') + ' · ' + recipes.HYPOTHESES[factor][1])
        row.update(method=9 if arm == BASELINE else 10, recipe_summary=summary,
                   recipe_prompt=recipes.recipe_prompt(recipe, row['goal']))
        if recipe.get('presentation_recovery'):
            row['experiment']['presentation_recovery'] = True
        row['experiment'].update(hypothesis_id=factor, target_gate=design['target_gate'],
                                 entry_gate=design['entry_gate'], recipe_id=recipe_id,
                                 first_transport_max_steps=recipe['transport_limit'])
    row.pop('correction', None)


def eligible(row, ends):
    return (row.get('reason') in ends and row.get('qc') and row.get('reset_verified')
            and row.get('evaluation_valid') and type(row.get('actual_seed')) is int
            and not (row.get('user_interventions') or row.get('feedback') or row.get('last_guidance')))


def metrics(row):
    first = row.get('first_transport') or {}
    endpoint = row.get('transport_endpoint') or {}
    reached = endpoint.get('verdict') == 'retained'
    actual_steps = first.get('actual_steps')
    attempted = (isinstance(actual_steps, int) and actual_steps > 0
                 and first.get('verdict') in ('retained', 'lost', 'uncertain'))
    return dict(run_id=row['run_id'], actual_seed=row['actual_seed'], score=row.get('score'),
                score_breakdown=row.get('score_breakdown'),
                supported='two_supported_grasps' in (row.get('verified_landmarks') or {}),
                attempted=attempted, first_steps=actual_steps, first_motion_qualified=first.get('motion_qualified'),
                first_verdict=first.get('verdict'), retained=first.get('verdict') == 'retained', reached=reached,
                selected_skills=row.get('skill_cards', []), skill_trials=row.get('skill_trials', []),
                elapsed_s=endpoint.get('wall_s') if reached else None,
                calls=(endpoint['actor_calls'] + endpoint['reviewer_calls']
                       if reached and isinstance(endpoint.get('actor_calls'), int)
                       and isinstance(endpoint.get('reviewer_calls'), int) else None))


def comparison(pair, history, ends, design=None):
    rows = [r for r in history if (r.get('experiment') or {}).get('pair') == pair['index']]
    arms = {r['experiment']['arm']: r for r in rows if eligible(r, ends)}
    if set(arms) != set(ARMS):
        finished = {r['experiment']['arm'] for r in rows if r.get('reason') in ends}
        return dict(status='ineligible_fresh_pair' if finished == set(ARMS) else 'pending')
    baseline, candidate = (arms[arm] for arm in ARMS)
    seed = baseline['actual_seed']
    if seed != candidate['actual_seed'] or baseline['lane'] == candidate['lane']:
        return dict(status='unmatched_actual_reset_or_lane')
    if pair['role'] == 'heldout' and any(
            r.get('actual_seed') == seed and (r.get('experiment') or {}).get('pair') != pair['index']
            for r in history):
        return dict(status='heldout_reset_previously_seen')
    results = {arm: metrics(arms[arm]) for arm in ARMS}
    if design:
        for arm in ARMS:
            results[arm].update(recipes.stage_metrics(arms[arm], design))
    return dict(status='matched', actual_seed=seed, arms=results)


def assess(comparisons):
    """Compare exposure and retention on identical resets; compare effort only at the same hand waypoint."""
    both = [p['arms'] for p in comparisons]
    exposed = [arms for arms in both if all(v['supported'] and v['attempted'] for v in arms.values())]
    if len(exposed) < 2:
        return 'insufficient_transport_exposure'
    if not any(a[BASELINE]['first_steps'] > LIMIT[CANDIDATE] >= a[CANDIDATE]['first_steps'] for a in exposed):
        return 'no_observed_transport_length_contrast'
    partial = recipes.partial_score_status(both)
    if partial:
        return partial
    for field in ('supported', 'retained', 'reached', 'score'):
        rows = both if field in ('supported', 'score') else exposed
        if any(v[field] is None for arms in rows for v in arms.values()):
            return 'insufficient_metrics'
        if sum(a[CANDIDATE][field] for a in rows) < sum(a[BASELINE][field] for a in rows):
            return 'regression'
    successful = [arms for arms in exposed if all(v['reached'] for v in arms.values())]
    if not successful:
        return 'insufficient_common_waypoint_evidence'
    ratios = []
    for field in ('elapsed_s', 'calls'):
        if any(not v[field] for arms in successful for v in arms.values()):
            return 'insufficient_metrics'
        ratios.append(median(a[CANDIDATE][field] / a[BASELINE][field] for a in successful))
    if max(ratios) > 1.10:
        return 'regression'
    gain = any(sum(a[CANDIDATE][f] for a in exposed) > sum(a[BASELINE][f] for a in exposed)
               for f in ('retained', 'reached', 'score'))
    return 'improved' if gain or min(ratios) <= 0.90 else 'parity'


def update_decisions(data, ends):
    """Decide once per frozen block, in order. Collection-only pairs use the last certified default."""
    study = data.get('skill_experiment')
    if not study:
        return
    for p in study['pairs'].values():
        if p['role'] != 'collection':
            design = study['blocks'][str(p['block'])].get('design')
            p['comparison'] = comparison(p, data['completed'], ends, design)
    done = {d['block'] for d in study['decisions']}
    for block in sorted(map(int, study['blocks'])):
        if block in done:
            continue
        pairs = [p for p in study['pairs'].values() if p['block'] == block and p['role'] != 'collection']
        if len(pairs) != 4 or any(p['comparison']['status'] == 'pending' for p in pairs):
            break
        design = study['blocks'][str(block)].get('design')
        assessor = recipes.assess_stage if design and design['hypothesis_id'] != 'transport_short' else assess
        results = {}
        for role in ('development', 'heldout'):
            cohort = [p['comparison'] for p in pairs if p['role'] == role]
            results[role] = (assessor(cohort) if all(p['status'] == 'matched' for p in cohort)
                             else 'ineligible_fresh_pair')
        before_arm = study['default_arm']
        store = recipes.catalog(study)
        current = study.setdefault('default_recipe', recipes.SHORT if before_arm == CANDIDATE else recipes.BASE)
        base = design['baseline_recipe'] if design else recipes.BASE
        candidate = design['candidate_recipe'] if design else recipes.SHORT
        chosen = current
        action = 'retain_incumbent'
        if 'regression' in results.values():
            if current == candidate:
                chosen, action = base, 'rollback'
            else:
                action = 'archive_negative'
        elif results['development'] in ('improved', 'parity') and results['heldout'] == 'improved':
            # A faster lane may have frozen this block before the prior one promoted.
            # Archive a positive branch and retain the certified incumbent until they are compared.
            if current == base:
                chosen, action = candidate, 'promote'
            elif current != candidate:
                action = 'archive_branch_for_comparison'
        study['default_recipe'] = chosen
        study['default_arm'] = CANDIDATE if store[chosen]['transport_limit'] == 5 else BASELINE
        study['decisions'].append(dict(block=block, previous_arm=before_arm, default_arm=study['default_arm'],
                                       previous_recipe=current, default_recipe=chosen, action=action,
                                       hypothesis_id=design['hypothesis_id'] if design else 'transport_short',
                                       target_gate=design['target_gate'] if design else 'carried_to_hands',
                                       baseline_recipe=base, candidate_recipe=candidate,
                                       evidence=results, actual_seeds=[p['comparison'].get('actual_seed') for p in pairs]))
