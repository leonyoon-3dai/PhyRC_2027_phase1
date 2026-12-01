"""Evidence-backed public motion examples. Registry counts are supervisor-side only."""
import json
import os
from pathlib import Path
import tempfile

import numpy as np

from participant.collection.atlas import CAMERAS, GATES, MILESTONES, SETTLE_STEPS, wrist_side_status
from participant.collection.named_actions import CHANNELS


GRASPS = ('first_supported_grasp', 'two_supported_grasps')
POSE_KEYS = ('grasp_pose_base', 'base_pose_world')
MIN_TRANSLATION_M = 0.002
SEEDS = {(7, 'first_supported_grasp', 76), (7, 'two_supported_grasps', 98),
         (11, 'opening_lifted', 129), (14, 'carried_to_hands', 232)}
FAILURE_RULE = ('If cloth stops following either pad, or a housing hides the fold or target, '
                'stop travel, preserve the other support, change one contact or sightline, then retest.')


COUNT_DEFINITIONS = {
    'claimed_reuses': 'Explicit source-card tags on prospective tested actions in other completed training runs.',
    'unmatched_claims': 'Tagged test with a different gate, tested robot or actual movement direction.',
    'unqualified_claims': 'Source-compatible command without the required ACK, physical motion or hold evidence.',
    'reuses': 'Source-compatible, motion-qualified tests, irrespective of the reviewed outcome.',
    'retained': 'Matched tests independently retained in at least two public views.',
    'lost': 'Matched physical tests for which the independent reviewer saw loss.',
    'uncertain': 'Matched physical tests that did not establish either retained support or visible loss.',
    'failures': 'Compatibility field; lost plus uncertain among matched physical tests.',
    'distinct_cross_seed_reuse_seeds': 'Actual verified retained reuse seeds different from the source seed.',
}


def measured_motion(before, after):
    """Public measured pad-center and base translations, in their original frames."""
    delta = {}
    for key in POSE_KEYS:
        if key not in before or key not in after:
            return {}
        a, b = (np.asarray(obs[key], dtype=float).reshape(2, 7) for obs in (before, after))
        xyz = b[:, :3] - a[:, :3]
        if not np.isfinite(xyz).all():
            return {}
        delta[key] = xyz.round(5).tolist()
    return delta


def measured_rotation(before, after):
    """Smallest quaternion angle in radians in each original public pose frame."""
    result = {}
    for key in POSE_KEYS:
        if key not in before or key not in after:
            continue
        a, b = (np.asarray(obs[key], dtype=float).reshape(2, 7)[:, 3:] for obs in (before, after))
        values = []
        for u, v in zip(a, b):
            scale = np.linalg.norm(u) * np.linalg.norm(v)
            if not np.isfinite(scale) or scale <= 0:
                values.append(None)
            else:
                cosine = np.clip(abs(np.dot(u, v)) / scale, 0, 1)
                values.append(round(float(2 * np.arccos(cosine)), 6))
        result[key] = values
    return result


def closed_grips(obs):
    states = np.asarray(obs.get('gripper_close_command', [])).reshape(-1)
    return [bool(v) for v in states] if len(states) == 2 else []


def held_during_proof(gate, robot, before, immediate, settled):
    if gate in GRASPS:
        required = [robot] if gate == 'first_supported_grasp' else [0, 1]
    elif gate in ('opening_lifted', 'transport_support', 'carried_to_hands','bilateral_wrist_presentation'):
        required = [0, 1]
    else:
        return True
    return all(r in (0, 1) and all(len(states) == 2 and states[r] for states in (before, immediate, settled))
               for r in required)


def command_eligible(gate, action, robot=None):
    a = np.asarray(action)
    if a.shape != (2, 9) or not np.isfinite(a).all():
        return False
    if gate in GRASPS:
        return (robot in (0, 1) and a[robot, 3] >= 0.05 and a[robot, 8] >= -0.5)
    if gate in ('transport_support', 'carried_to_hands'):
        return bool(np.max(np.abs(a[:, :2])) >= 0.05 or np.max(np.abs(a[:, 4])) >= 0.05)
    return bool(np.max(np.abs(a[:, :8])) >= 0.05)


def motion_qualified(gate, action, delta, robot=None):
    if not command_eligible(gate, action, robot) or not all(k in delta for k in POSE_KEYS):
        return False
    a = np.asarray(action)
    pad, base = (np.asarray(delta[k]) for k in POSE_KEYS)
    if gate in GRASPS:
        return bool(pad[robot, 2] >= MIN_TRANSLATION_M)
    for r in (0, 1):
        if np.max(np.abs(a[r, :2])) >= 0.05 and np.linalg.norm(base[r, :2]) >= MIN_TRANSLATION_M:
            return True
        if np.max(np.abs(a[r, 3:8])) >= 0.05 and np.linalg.norm(pad[r]) >= MIN_TRANSLATION_M:
            return True
    return False


def annotated_schema(base, ids, factor=None, *, separate_presentation=False):
    fields = {'skill_id': {'type': 'string', 'enum': ['none', *ids]},
              'proof_robot': {'type': 'string', 'enum': ['none', 'robot_0', 'robot_1']},
              'transport_toward_hands': {'type': 'boolean'}}
    if factor:
        fields.update(tested_factor_applied={'type':'boolean'},
                      factor_robot={'type':'string','enum':['none','robot_0','robot_1','both']})
    if separate_presentation:
        fields['presenting_hem'] = {'type':'boolean'}
    return dict(base, required=[*base['required'], *fields], properties=dict(base['properties'], **fields))


def action_description(action):
    return {f'R{i}': {name: round(float(val), 3) for name, val in zip(CHANNELS, row) if abs(val) > 0.001}
            for i, row in enumerate(action)}


def read_events(path):
    if not path.exists():
        return []
    events = []
    with path.open() as stream:
        for line in stream:
            if line.endswith('\n'):
                events.append(json.loads(line))
    return events


def proof_action(segments, start, end, settled):
    """Checkpoint boundaries may split a single constant physical command into several ACKs."""
    def covered(a, b, source):
        rows, cursor = [], a
        while cursor < b:
            row = segments.get((cursor, source))
            if not row or not cursor < row['end_step'] <= b or row['actual_steps'] != row['end_step'] - cursor:
                return []
            rows.append(row['applied_action'])
            cursor = row['end_step']
        return rows
    applied, neutral = covered(start, end, 'model'), covered(end, settled, 'controller_settle')
    if (not applied or not neutral or settled - end != SETTLE_STEPS or np.any(neutral)
            or any(a != applied[0] for a in applied[1:])):
        return None
    return applied[0]


def historical_delta(path, start, end):
    import h5py
    if not path.exists():
        return {}
    with h5py.File(path, 'r') as recording:
        data = recording['data/demo_0']
        before = {k: data['obs'][k][start] for k in POSE_KEYS}
        after = {k: data['next_obs'][k][end-1] for k in POSE_KEYS}
    return measured_motion(before, after)


def _trace(output, row):
    run = row['run_id']
    events = read_events(output / 'operator-traces' / run / 'decisions.jsonl')
    observations = {e['step']: e for e in events if e['type'] == 'atlas_observation'}
    segments = {(e['start_step'], e['action_source']): e for e in events if e['type'] == 'applied_segment'}
    cards, trials, failures = [], [], []
    seen = set()
    if row['demo'] == 14:
        failures.append(dict(run_id=run, gate='one_wrist', start_step=246,
            verdict='operator_observation', wrist_relation='overhead_pass', views=[],
            evidence='사용자 관찰: 운반 후 천이 손목 위로 지나갔다. 당시 독립 카메라 리뷰는 손목 통과를 확인하지 못했다.'))
    for e in events:
        if e['type'] != 'atlas_probe' or e.get('gate') not in GATES:
            continue
        gate, verdict = e['gate'], e['verdict']
        start, end, settled = (e[k] for k in ('start_step', 'action_end_step', 'settled_step'))
        seeded = (row['demo'], gate, start) in SEEDS
        skill = e.get('skill_id', 'none')
        key = (gate, start, end, settled)
        if key in seen:
            continue
        seen.add(key)
        action = proof_action(segments, start, end, settled)
        direct = action is not None and settled > end > start
        robot = e.get('proof_robot')
        if seeded and gate in GRASPS:
            robot = 1 if gate == 'first_supported_grasp' else 0
        historical = 'motion_qualified' not in e
        if historical and not seeded:
            # Archive actual failure evidence and jaw-only false positives without seeding new skills.
            reason = ('no_target_pad_load_test' if gate in GRASPS and action is not None
                      and not any(command_eligible(gate, action, r) for r in (0, 1)) else None)
            if verdict != 'retained' or reason:
                failures.append(dict(run_id=run, gate=gate, start_step=start, settled_step=settled,
                    verdict=verdict, views=e['views'], evidence=e['evidence'],
                    note=reason or 'historical_camera_review', applied_action=action))
            continue
        delta = e.get('measured_displacement_m', {})
        if seeded and direct and not delta:
            delta = historical_delta(output / 'collections' / run / 'policy.hdf5', start, end)
        qualified = bool(direct and motion_qualified(gate, action, delta, robot)
                         and e.get('motion_qualified', True))
        views = list(dict.fromkeys(e['views']))
        valid = qualified and len(views) >= 2 and set(views) <= set(CAMERAS) and bool(e['evidence'].strip())
        result = dict(run_id=run, gate=gate, start_step=start, settled_step=settled, verdict=verdict,
                      views=views, evidence=e['evidence'], motion_qualified=qualified)
        if 'wrist_relation' in e:
            result.update(wrist_relation=e['wrist_relation'], wrist_proofs=e.get('wrist_proofs', []),
                          wrist_side_status=wrist_side_status(e.get('wrist_proofs', []),e.get('seated_wrists', []),views),
                          seated_wrists=e.get('seated_wrists', []))
        if skill != 'none':
            trials.append(dict(result, skill_id=skill, proof_robot=robot,
                               action=action, valid=valid, actual_seed=row.get('actual_seed')))
        if verdict != 'retained':
            failures.append(result)
        if not (valid and verdict == 'retained'):
            continue
        card_id = f'{run}-{gate}-{start}-{settled}'
        observation = observations.get(start, {})
        cards.append(dict(id=card_id, gate=gate, source=run, demo=row['demo'], bootstrap=seeded,
                          start_step=start, action_end_step=end, settled_step=settled,
                          proof_robot=robot, precondition=observation.get('evidence', ''),
                          applied_action=action, action=action_description(action), steps=end-start,
                          measured_displacement_m=delta, views=views, evidence=e['evidence'],
                          failure_rule=FAILURE_RULE,
                          wrist_proofs=e.get('wrist_proofs', [])))
    return cards, trials, failures


def refresh_registry(output, rows):
    """Rebuild from completed, QC-accepted training rows. Each immutable review counts once."""
    output = Path(output)
    path = output / 'atlas' / 'skills.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    stored = path.read_text() if path.exists() else ''
    sources = json.loads(stored).get('sources', {}) if stored else {}
    for row in rows:
        if (row.get('status') != 'closed' or row.get('qc') is not True or not row.get('reset_verified')
                or row.get('evaluation_valid') is False or (row.get('experiment') or {}).get('role') == 'heldout'):
            continue
        run = row['run_id']
        if run in sources:
            sources[run] = dict(sources[run], actual_seed=row.get('actual_seed'))
            continue
        if not (output / 'operator-traces' / run / 'decisions.jsonl').exists():
            continue
        cards, trials, failures = _trace(output, row)
        sources[run] = dict(cards=cards, trials=trials, failures=failures, actual_seed=row.get('actual_seed'))
    # Old experiments reported one global wrist relation. Preserve raw receipts and
    # normalize the supervisor-side projection without assigning that miss to an occluded side.
    for source in sources.values():
        for record in (*source['trials'], *source['failures']):
            if 'wrist_proofs' in record:
                record['wrist_side_status'] = wrist_side_status(record['wrist_proofs'],
                        record.get('seated_wrists', []), record.get('views', []))
    cards = {c['id']: dict(c, claimed_reuses=0, reuses=0, retained=0, lost=0, uncertain=0, failures=0,
                           unmatched_claims=0, unqualified_claims=0, distinct_reuse_seeds=[],
                           source_actual_seed=source.get('actual_seed'), distinct_cross_seed_reuse_seeds=[])
             for source in sources.values() for c in source['cards']}
    for source in sources.values():
        for use in source['trials']:
            c = cards.get(use['skill_id'])
            if not c or c['source'] == use['run_id']:
                continue
            c['claimed_reuses'] += 1
            if (c['gate'] != use['gate'] or use['proof_robot'] != c['proof_robot']
                    or not compatible_actions(c['applied_action'], use['action'])):
                c['unmatched_claims'] += 1
                continue
            if not use.get('motion_qualified'):
                c['unqualified_claims'] += 1
                continue
            c['reuses'] += 1
            if use['verdict'] == 'retained' and use['valid']:
                c['retained'] += 1
                if use['actual_seed'] is not None and use['actual_seed'] not in c['distinct_reuse_seeds']:
                    c['distinct_reuse_seeds'].append(use['actual_seed'])
            else:
                c['lost' if use['verdict'] == 'lost' else 'uncertain'] += 1
                c['failures'] += 1
    for card in cards.values():
        card['distinct_cross_seed_reuse_seeds'] = [
            seed for seed in card['distinct_reuse_seeds']
            if card['source_actual_seed'] is not None and seed != card['source_actual_seed']]
        card['status'] = 'reproduced_in_training' if card['retained'] else 'candidate'
    registry = dict(schema='atlas-public-skill-memory-v2', count_definitions=COUNT_DEFINITIONS,
                    cards=cards, sources=sources)
    encoded = json.dumps(registry,ensure_ascii=False,allow_nan=False)
    if encoded != stored:
        with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as stream:
            stream.write(encoded)
            tmp = stream.name
        os.replace(tmp, path)
    return registry


def compatible_actions(source, applied):
    """Normalized per-robot velocity direction; adapting speed is permitted."""
    if applied is None:
        return False
    a, b = (np.asarray(x)[:, :8] for x in (source, applied))
    return all(np.max(np.abs(v)) >= 0.05 and np.dot(u, v) >= 0.65 * np.linalg.norm(u) * np.linalg.norm(v)
               for u, v in zip(a, b) if np.linalg.norm(u) > 0.025)


def select_skills(registry):
    """Bound next-block context to one example per gate, per actual load-tested pad on grasps."""
    best = {}
    for card in registry['cards'].values():
        gate = card['gate']
        role = card.get('proof_robot') if gate in GRASPS else None
        if gate in GRASPS and role not in (0,1):
            continue
        retained = card['retained']
        rank = (len(card.get('distinct_cross_seed_reuse_seeds', [])), bool(retained),
                retained / max(1,card['reuses']), len(card['distinct_reuse_seeds']),
                retained-card['failures'], card['bootstrap'], card['demo'], card['settled_step'], card['id'])
        key = (gate,role)
        if key not in best or rank > best[key][0]:
            best[key] = (rank,card['id'])
    selected = []
    for gate in MILESTONES:
        selected.extend(card_id for _,card_id in sorted(
            (candidate for (g,_),candidate in best.items() if g==gate), reverse=True))
    return selected


def actor_skill_prompt(registry, ids):
    lines = ['Past independently reviewed public-camera motion examples. Match current camera conditions '
             'before adapting an action; identify the card in skill_id only on its actual proof action.']
    for skill in ids:
        c = registry['cards'][skill]
        role = f" | actual load-tested pad R{c['proof_robot']}" if c['gate'] in GRASPS else ''
        lines.append(f"{skill} | {c['gate']}{role} | before: {c['precondition'][:240]} | "
                     f"applied normalized channels: {c['action']} for {c['steps']} transitions; "
                     f"then {SETTLE_STEPS} neutral | {' / '.join(c['views'])}: {c['evidence'][:330]}")
    # Bring the next failed transition along with a positive example. A proven opening
    # is conditional and need not survive the trip to the hands.
    cautions = {}
    for skill in ids:
        card = registry['cards'][skill]
        for failure in registry['sources'][card['source']]['failures']:
            if failure['verdict'] == 'operator_observation':
                cautions['operator_' + failure['gate']] = failure
            elif (failure['start_step'] >= card['settled_step'] and failure['verdict'] in ('lost', 'uncertain')
                    and (failure['gate'] not in cautions or failure['verdict'] == 'lost')):
                cautions[failure['gate']] = failure
    for f in list(cautions.values())[:5]:
        lines.append(f"{f['gate']} ({f['verdict']}, {f.get('wrist_relation', '')}, "
                     f"{', '.join(f['views'])}): {f['evidence'][:225]}")
    return '\n'.join([*lines, FAILURE_RULE])
