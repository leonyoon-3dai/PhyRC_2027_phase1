"""Durable two-lane rounds with independently verified endpoint inheritance."""
import hashlib
from participant.ops import atlas_groups as groups
from participant.collection.atlas import MILESTONES

SIDES = ('left', 'right')
INITIAL = ('atlas-branches/sources/26-prefix-239.json', 'atlas-branches/sources/26-slot-203.json')
METHODS = ('trace_cuff_edge', 'slacken_then_insert', 'protect_seated_side')


def pair(number, parents, out, fresh, load_source):
    result = []
    for index, (side, relative) in enumerate(zip(SIDES, parents, strict=True)):
        path = out / relative
        source = load_source(path)
        if source['source_gate'] == 'full_dressing_visual':
            raise ValueError('Finished dressing has no successor action')
        stages = (*MILESTONES, 'full_dressing_visual')
        target_gate = stages[stages.index(source['source_gate']) + 1]
        demo = groups.FIRST_PAIR + 2 * (number - 1) + index
        row = fresh(side, demo, 9, 'next_gate')
        groups.regroup(row)
        row.update(branch_round=number, branch_source=relative, source_run=source['source_run'],
                   source_kind=source['kind'], source_checkpoint_step=source['source_step'],
                   source_gate=source['source_gate'], target_gate=target_gate, source_slot_sha256=source.get('slot_sha256'),
                   source_identity_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                   continuation_method=METHODS[(number - 1 + index) % len(METHODS)],
                   seed=None, fresh_evaluation=False)
        result.append(row)
    return result


def activate(data, started, out, fresh, load_source, stamp):
    if data.get('group_protocol') == groups.PAIRED_PROTOCOL:
        return
    if (data.get('collection_window', {}).get('status') != 'drained'
            or any(r['status'] != 'queued' or r.get('started_at') or r['run_id'] in started for r in data['lanes'])):
        raise ValueError('Both old assignments must be fully drained')
    if any(r['demo'] >= groups.FIRST_PAIR for r in data['completed']):
        raise ValueError('An original identifier conflicts with the new pair')
    lanes = pair(1, INITIAL, out, fresh, load_source)
    for row in data['completed']:
        groups.regroup(row)
    data['retired_assignments'] = [dict(run_id=r['run_id'], display_id=r.get('display_id'),
                                        status='unstarted') for r in data['lanes']]
    data.update(group_protocol=groups.PAIRED_PROTOCOL, lanes=lanes, branch_decisions=[])
    data.setdefault('past_collection_windows', []).append(data['collection_window'])
    data['collection_window'] = dict(id='paired-branches-' + stamp(), requested_at=stamp(), mode='until_feedback',
                                     duration_minutes=None, deadline_at=None, status='armed')


def advance(data, out, fresh, load_source, stamp):
    rows = sorted(data['lanes'], key=lambda row: SIDES.index(row['lane']))
    if any(r['status'] != 'waiting_peer' for r in rows):
        return False
    number = rows[0]['branch_round']
    if len(rows) != 2 or [r['lane'] for r in rows] != list(SIDES) or rows[1]['branch_round'] != number:
        raise ValueError('Round is missing its peer')
    accepted = {}
    rejected = {}
    finished = False
    for r in rows:
        expected = f"atlas-continuations/{r['run_id']}/end-source.json"
        if r.get('qc') and r.get('step', 0) > 0 and r.get('verified_end_source') == expected:
            try:
                source = load_source(out / expected)
                if source['source_run'] != r['run_id'] or source['kind'] != 'verified_end':
                    raise ValueError('Wrong endpoint identity')
                if source['source_gate'] not in (*MILESTONES, 'full_dressing_visual'):
                    raise ValueError('Unrecognized endpoint stage')
            except (OSError, ValueError, KeyError, TypeError) as exc:
                rejected[r['lane']] = str(exc)
                continue
            accepted[r['lane']] = expected
            finished = finished or source['source_gate'] == 'full_dressing_visual'
    if len(accepted) == 1:
        parents = [next(iter(accepted.values()))] * 2
    else:
        parents = [accepted.get(r['lane'], r['branch_source']) for r in rows]
    outcome = ('dressing_complete' if finished else
               ('both_advance', 'share_success', 'retry_last_sources')[2-len(accepted)])
    decision = dict(branch_round=number, at=stamp(), outcome=outcome, accepted=accepted, rejected=rejected,
                    runs=[r['run_id'] for r in rows], next_sources=[] if finished else parents)
    if finished:
        for r in rows:
            r.update(status='goal_reached')
    else:
        data['lanes'] = pair(number + 1, parents, out, fresh, load_source)
    data['branch_decisions'].append(decision)
    return True


def retry(row, run_id, stamp, now):
    # Infrastructure retries retain their round and never create a scored or promoted endpoint.
    keep = ('lane', 'demo', 'method', 'goal', 'seed', 'model', 'effort', 'method_version',
            'group_id', 'display_id', 'start_mode', 'bridge', 'branch_round', 'branch_source',
            'source_run', 'source_kind', 'source_checkpoint_step', 'source_gate', 'source_slot_sha256',
            'source_identity_sha256', 'target_gate', 'fresh_evaluation', 'continuation_method')
    assignment = {k: row[k] for k in keep if k in row}
    attempt = row['attempt'] + 1
    method = row['continuation_method']
    if row.get('reason') == 'policy_no_motion':
        method = METHODS[(METHODS.index(method) + 1) % len(METHODS)]
    assignment.update(attempt=attempt, run_id=run_id(row['demo'], attempt), updated_at=stamp(),
                      started_at=None, status='queued', reason=None, parent_run_id=row['run_id'],
                      continuation_method=method, retry_after=now + min(120, 5 * attempt))
    return assignment
