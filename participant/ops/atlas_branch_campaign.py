"""Durable two-lane rounds with independently verified endpoint inheritance."""
import hashlib
from participant.ops import atlas_groups as groups
from participant.collection.atlas import MILESTONES

SIDES = ('left', 'right')
INITIAL = ('atlas-branches/sources/26-prefix-239.json', 'atlas-branches/sources/26-slot-203.json')
METHODS = ('trace_cuff_edge', 'slacken_then_insert', 'protect_seated_side')


RECONSTRUCTED_35 = 'atlas-branches/reconstructed/35-terminal-000009/source.json'


def assignment(number, side, relative, out, fresh, load_source, *, allow_pending=False, attempt=1):
    index = SIDES.index(side)
    demo = groups.FIRST_PAIR + 2 * (number - 1) + index
    row = fresh(side, demo, 9, 'next_gate', attempt)
    groups.regroup(row)
    row.update(branch_round=number, branch_source=relative,
               continuation_method=METHODS[(number - 1 + index) % len(METHODS)], seed=None, fresh_evaluation=False)
    path = out / relative
    if allow_pending and relative == RECONSTRUCTED_35 and not path.exists():
        row.update(status='waiting_source', source_run='atlas-demo0035-a01', source_kind='reconstructed_terminal',
                   source_checkpoint_step=9, source_gate='carried_to_hands', target_gate='one_wrist',
                   historical_source_run='atlas-demo0026-a01', historical_prefix_steps=239, suffix_steps=9,
                   reason='35번 종료 장면을 재현한 물리 슬롯의 복원 판독 대기')
        return row
    source = load_source(path)
    if source['source_gate'] == 'full_dressing_visual':
        raise ValueError('Finished dressing has no successor action')
    stages = (*MILESTONES, 'full_dressing_visual')
    row.update(source_run=source['source_run'], source_kind=source['kind'], source_checkpoint_step=source['source_step'],
               source_gate=source['source_gate'], target_gate=stages[stages.index(source['source_gate']) + 1],
               source_slot_sha256=source.get('slot_sha256'), source_identity_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    if source['kind'] in ('recorded_terminal', 'reconstructed_terminal'):
        for field in ('historical_source_run','historical_prefix_steps','suffix_steps','slot_observation_step'):
            if field in source:
                row[field] = source[field]
    return row


def pair(number, parents, out, fresh, load_source):
    return [assignment(number, side, relative, out, fresh, load_source)
            for side, relative in zip(SIDES, parents, strict=True)]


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


def set_pair_sources(data, parents, started, out, fresh, load_source, stamp):
    """Stage the selected donors, keeping reset-only stopped attempts in the historical ledger."""
    if data.get('group_protocol') != groups.PAIRED_PROTOCOL:
        raise ValueError('Paired collection required')
    current = sorted(data['lanes'], key=lambda r: SIDES.index(r['lane']))
    if (len(current) != 2 or [r['lane'] for r in current] != list(SIDES)
            or current[0]['branch_round'] != current[1]['branch_round']):
        raise ValueError('Both lanes must belong to the same paired round')
    history = {r['run_id']:r for r in data['completed']}
    def stopped_before_motion(row):
        archived = history.get(row['run_id'],{})
        return (row['status']=='waiting_peer' and archived.get('status')=='closed'
                and archived.get('step')==0 and archived.get('reason')=='planned_shutdown'
                and groups.technical_only(archived))
    reset_only = (data.get('collection_window',{}).get('status')=='drained'
                  and all(stopped_before_motion(row) for row in current))
    if not reset_only and any(r['status']!='queued' or r.get('started_at') or r['run_id'] in started for r in current):
        raise ValueError('Both next-round assignments must be unstarted or drained before motion')
    if not reset_only and list(parents) == [r['branch_source'] for r in current]:
        return
    number = current[0]['branch_round']
    new = [assignment(number, r['lane'], path, out, fresh, load_source, allow_pending=True,
                      attempt=r['attempt']+int(reset_only)) for r,path in zip(current,parents,strict=True)]
    for old,row in zip(current,new,strict=True):
        if row['demo']!=old['demo'] or row['display_id']!=old['display_id']:
            raise ValueError('Source selection cannot change reserved demonstration IDs')
        if reset_only:
            rid=row['run_id']
            if rid in history or rid in started or any((out/root/rid).exists() for root in ('atlas/runs','collections','atlas-continuations')):
                raise ValueError('Selected retry already has historical artifacts')
            row['parent_run_id']=old['run_id']
    data.setdefault('operator_branch_sources', []).append(dict(
        branch_round=number, at=stamp(), runs=[r['run_id'] for r in new], prior_sources=[r['branch_source'] for r in current],
        sources=list(parents), source_identities=[r.get('source_identity_sha256') for r in new],
        prior_runs=[r['run_id'] for r in current]))
    data['lanes'] = new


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
    promoted = {r['run_id']: r['lane'] in accepted for r in rows}
    for r in data['completed']:
        if r.get('run_id') in promoted:
            r['end_source_promoted'] = promoted[r['run_id']]
    if finished:
        for r in rows:
            r.update(end_source_promoted=promoted[r['run_id']], status='goal_reached')
    else:
        data['lanes'] = pair(number + 1, parents, out, fresh, load_source)
    data['branch_decisions'].append(decision)
    return True


def retry(row, run_id, stamp, now):
    # Infrastructure retries retain their round and never create a scored or promoted endpoint.
    keep = ('lane', 'demo', 'method', 'goal', 'seed', 'model', 'effort', 'method_version',
            'group_id', 'display_id', 'start_mode', 'bridge', 'branch_round', 'branch_source',
            'source_run', 'source_kind', 'source_checkpoint_step', 'source_gate', 'source_slot_sha256',
            'source_identity_sha256', 'target_gate', 'historical_source_run', 'historical_prefix_steps',
            'suffix_steps', 'slot_observation_step', 'fresh_evaluation', 'continuation_method')
    assignment = {k: row[k] for k in keep if k in row}
    attempt = row['attempt'] + 1
    method = row['continuation_method']
    if row.get('reason') == 'policy_no_motion':
        method = METHODS[(METHODS.index(method) + 1) % len(METHODS)]
    assignment.update(attempt=attempt, run_id=run_id(row['demo'], attempt), updated_at=stamp(),
                      started_at=None, status='queued', reason=None, parent_run_id=row['run_id'],
                      continuation_method=method, retry_after=now + min(120, 5 * attempt))
    return assignment
