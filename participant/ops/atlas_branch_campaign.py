"""Durable two-lane rounds with independently verified endpoint inheritance."""
import hashlib
import json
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


CONTINUITY_ROUND=8
CONTINUITY_RULE='same_lane_terminal_47_48_v1'
SOURCE_ERRORS=(OSError,ValueError,KeyError,TypeError)


def final_request_path(out,rid):
    return out/'atlas-continuations'/rid/'operator-close.json'


def final_request_present(out,runs):
    return any(path.exists() or path.is_symlink() for path in (final_request_path(out,rid) for rid in runs))


def continuity_candidates(rows,out,load_source,accepted):
    """Freeze the exact physical parents and rank recoveries separately for each child."""
    from participant.ops import atlas_recorded_terminal as recorded
    options={side:{} for side in SIDES}
    errors={side:{} for side in SIDES}
    requested=final_request_present(out,[r['run_id'] for r in rows])
    receipts={}
    def candidate(relative,basis):
        path=out/relative
        source=load_source(path)
        if source['source_gate'] not in MILESTONES:
            raise ValueError('No successor for this source stage')
        return dict(basis=basis,source=relative,source_run=source['source_run'],source_step=source['source_step'],
                    source_sha256=hashlib.sha256(path.read_bytes()).hexdigest()),source
    for i,row in enumerate(rows):
        side=SIDES[i]
        rid=row['run_id']
        if (row.get('demo')!=47+i or row.get('branch_round')!=CONTINUITY_ROUND or row['lane']!=side
                or rid!=f"atlas-demo{47+i:04d}-a{row['attempt']:02d}"):
            raise ValueError('Continuity requires these exact final lane attempts')
        choices=options[side]
        try:
            if requested:
                request_path=final_request_path(out,rid)
                if request_path.resolve()!=request_path:
                    raise ValueError('Final action request path is not canonical')
                raw=request_path.read_bytes()
                request=json.loads(raw)
                receipts[side]={key:request.get(key) for key in ('request_id','request_step','status','target_step',
                                                                 'frame_sha256','no_safe_final_action')}
                receipts[side]['sha256']=hashlib.sha256(raw).hexdigest()
                if (request.get('schema')!='phyrc-atlas-operator-close-v1' or request.get('run_id')!=rid
                        or request.get('max_additional_actions')!=1 or not request.get('request_id')
                        or request.get('status')!='acknowledged' or request.get('target_step')!=row.get('step')):
                    raise ValueError('Exact operator close boundary was not acknowledged')
            if not row.get('qc') or row.get('step',0)<=0:
                raise ValueError('No QC-verified physical suffix')
            path=recorded.freeze_lane_terminal(out,rid)
            expected=out/'atlas-branches/continuity'/f'{rid}.json'
            if path!=expected:
                raise ValueError('Wrong immutable terminal descriptor')
            terminal,source=candidate(path.relative_to(out).as_posix(),'terminal')
            receipt=row.get('terminal_slot')
            if (source.get('kind')!='recorded_terminal' or source.get('terminal_continuity') is not True
                    or source.get('physically_verified_end') is not False or source.get('recheck_terminal_support') is not True
                    or source.get('branch_lane')!=side or source['source_run']!=rid or source['source_step']!=row['step']
                    or not source.get('slot_sha256') or
                    (receipt is not None and (receipt.get('saved') is not True or receipt.get('step')!=row['step']
                                             or receipt.get('sha256')!=source['slot_sha256']))):
                raise ValueError('Terminal descriptor disagrees with the physical lane or final receipt')
            if requested:
                received=receipts[side]
                if (source.get('operator_selected') is not True or
                        source.get('operator_request')!=f'atlas-continuations/{rid}/operator-close.json'
                        or source.get('operator_request_sha256')!=received['sha256']
                        or source.get('source_frame_sha256')!=received['frame_sha256']
                        or receipt is None or type(source.get('post_action_review_pending')) is not bool):
                    raise ValueError('Exact terminal does not match the operator request, frame or final slot')
                terminal.update(basis='operator_final_terminal',post_action_review_pending=source['post_action_review_pending'])
            choices['terminal']=terminal
        except SOURCE_ERRORS as exc:
            errors[side]['terminal']=str(exc)
        if requested:
            continue
        if side in accepted:
            try:
                end,source=candidate(accepted[side],'verified_partial')
                if source['kind']!='verified_end' or end['source_run']!=rid or not 0<end['source_step']<=row['step']:
                    raise ValueError('Invalid verified intermediate or terminal boundary')
                if end['source_step']==row['step']:
                    end['basis']='verified_terminal'
                choices['verified']=end
            except SOURCE_ERRORS as exc:
                errors[side]['verified']=str(exc)
        try:
            option,_=candidate(row['branch_source'],'original')
            if (option['source_run']!=f'atlas-demo{45+i:04d}-a01' or option['source_step']!=(43,42)[i]
                    or option['source_sha256']!=row.get('source_identity_sha256')):
                raise ValueError('Previous lane source no longer matches its selected #45/#46 boundary')
            choices['original']=option
        except SOURCE_ERRORS as exc:
            errors[side]['original']=str(exc)
    plans={}
    for i,side in enumerate(SIDES):
        peer=SIDES[1-i]
        if requested:
            own=options[side].get('terminal')
            plans[side]=dict(candidates=[own] if own else [],selected=own,restore_rejections=[],
                             operator_final_only=True,operator_request=receipts.get(side))
            continue
        ranked=[]
        def offer(route,scope):
            if route and all(r['source']!=route['source'] and
                             (r['source_run'],r['source_step'])!=(route['source_run'],route['source_step']) for r in ranked):
                ranked.append(dict(route,basis=scope+'_'+route['basis']))
        for owner,scope in ((side,'own'),(peer,'peer')):
            choices=options[owner]
            end=choices.get('verified')
            if end and end['basis']=='verified_terminal':
                offer(end,scope)
            offer(choices.get('terminal'),scope)
            offer(end,scope)
        offer(options[side].get('original'),'own')
        plans[side]=dict(candidates=ranked,selected=ranked[0] if ranked else None,restore_rejections=[])
    return plans,errors


def continuity_row(side,chosen,out,fresh,load_source,attempt=1):
    if chosen:
        row=assignment(9,side,chosen['source'],out,fresh,load_source,attempt=attempt)
        if row['source_identity_sha256']!=chosen['source_sha256']:
            raise ValueError('Continuity candidate changed after it was selected')
        row.update(selection_basis=chosen['basis'],continuity_source=chosen['basis'].endswith('_terminal'))
        if chosen['basis']=='operator_final_terminal':
            row['post_action_review_pending']=chosen['post_action_review_pending']
        return row
    row=fresh(side,49+SIDES.index(side),9,'next_gate',attempt)
    groups.regroup(row)
    row.update(branch_round=9,status='feedback_requested',selection_basis='no_safe_source',continuity_source=False,
               reason='검증된 출발 자세가 남지 않아 운영자 확인 대기',seed=None,fresh_evaluation=False)
    return row


def used_run_id(data,out,rid):
    return (any(r['run_id']==rid for r in data['completed']) or any(
        (out/root/rid).exists() for root in ('atlas/runs','collections','atlas-continuations','operator-traces')))


def reconcile_queued_continuity(data,out,fresh,load_source,stamp):
    """Apply the new rule under the owner's ledger lock if an older scheduler reserved 49/50."""
    if data.get('group_protocol')!=groups.PAIRED_PROTOCOL:
        return False
    current=sorted(data.get('lanes',[]),key=lambda row:SIDES.index(row['lane']))
    demos=[r.get('demo') for r in current]
    if demos==[47,48]:
        parent_ids=[r['run_id'] for r in current]
        if (data.get('collection_window',{}).get('status')!='drained' or
                not all(r.get('branch_round')==8 and r.get('status')=='waiting_peer' for r in current)
                or not final_request_present(out,parent_ids)):
            return False
        if any(used_run_id(data,out,f'atlas-demo{number:04d}-a01') for number in (49,50)):
            raise ValueError('Future reservations already have launch artifacts')
        archived={r['run_id']:r for r in data['completed'] if r.get('status')=='closed'}
        if any(r['run_id'] not in archived or archived[r['run_id']].get('step')!=r.get('step') for r in current):
            raise ValueError('Missing exact finished parents for offline operator selection')
        if any(d.get('branch_round')==8 for d in data.get('branch_decisions',[])):
            raise ValueError('A prior decision already allocated these parent runs')
        return advance(data,out,fresh,load_source,stamp)
    if demos!=[49,50] or any(r.get('branch_round')!=9 for r in current):
        return False
    decisions=data.get('branch_decisions') or []
    if not decisions or decisions[-1].get('branch_round')!=CONTINUITY_ROUND:
        raise ValueError('Missing authorized parent round decision')
    previous=decisions[-1]
    if previous.get('selection_rule')==CONTINUITY_RULE:
        if previous.get('operator_final_only') or not final_request_present(out,previous['runs']):
            return False
    if ([r['lane'] for r in current]!=list(SIDES) or
            any(r.get('status')!='queued' or r.get('attempt')!=1 or r.get('started_at')
            or r['run_id']!=f"atlas-demo{r['demo']:04d}-a01" for r in current)
            or any(r.get('branch_round')==9 for r in data.get('operator_branch_sources',[]))):
        raise ValueError('Continuity reconciliation requires both untouched queued assignments')
    if any(used_run_id(data,out,r['run_id']) for r in current):
        raise ValueError('A successor already has physical or launch artifacts')
    history={r['run_id']:r for r in data['completed'] if r.get('status')=='closed'}
    rows=[dict(history[rid],status='waiting_peer') for rid in previous['runs']]
    if [r['demo'] for r in rows]!=[47,48]:
        raise ValueError('Prior decision does not identify these exact parent runs')
    # Evaluate a private copy. Publish all replacements together after both donors have been checked.
    staged=dict(data,lanes=rows,completed=[dict(r) for r in data['completed']],branch_decisions=[])
    if not advance(staged,out,fresh,load_source,stamp):
        raise ValueError('Could not reconcile the closed parent pair')
    decision=staged['branch_decisions'][0]
    decision['superseded_selection']={k:previous.get(k) for k in ('at','next_sources','outcome')}
    data['lanes']=staged['lanes']
    data['completed']=staged['completed']
    decisions[-1]=decision
    return True


def retry_failed_start(data,row,out,fresh,load_source,stamp):
    """Move a physically rejected cold start down its finite, already-authorized source list."""
    if (row.get('source_restore_rejected') is not True or row.get('status')!='closed' or row.get('step')!=0
            or row.get('branch_round')!=9 or row.get('lane') not in SIDES
            or row.get('demo')!=49+SIDES.index(row['lane'])):
        return None
    decision=next((d for d in reversed(data.get('branch_decisions',[])) if d.get('selection_rule')==CONTINUITY_RULE),None)
    if not decision:
        return None
    side=row['lane']
    plan=decision['lane_sources'][side]
    candidates=plan['candidates']
    index=next((i for i,c in enumerate(candidates) if c['source']==row.get('branch_source') and
                c['source_sha256']==row.get('source_identity_sha256')),None)
    if index is None:
        raise ValueError('Rejected cold start is outside the authorized fallback list')
    rejections=plan['restore_rejections']
    if not any(old['run_id']==row['run_id'] for old in rejections):
        rejections.append(dict(run_id=row['run_id'],source=candidates[index]['source'],at=stamp(),
                               reason='cold_source_restore_rejected'))
    next_id=f"atlas-demo{row['demo']:04d}-a{row['attempt']+1:02d}"
    if used_run_id(data,out,next_id):
        plan['reservation_conflict']=next_id
        return dict(row,status='feedback_requested',reason='다음 시도 ID에 기존 기록이 있어 운영자 확인 대기',
                    selection_basis='existing_attempt_conflict',continuity_source=False)
    failed_sources={r['source'] for r in rejections}
    for candidate in candidates[index+1:]:
        if candidate['source'] in failed_sources or candidate['source'] in plan.get('invalid_sources',{}):
            continue
        try:
            child=continuity_row(side,candidate,out,fresh,load_source,row['attempt']+1)
        except SOURCE_ERRORS as exc:
            plan.setdefault('invalid_sources',{})[candidate['source']]=str(exc)
            continue
        child['parent_run_id']=row['run_id']
        plan['selected']=candidate
        break
    else:
        plan['selected']=None
        # A held lane keeps the already closed attempt's ID.
        child=dict(row,status='feedback_requested',reason='검증된 출발 자세가 남지 않아 운영자 확인 대기',
                   selection_basis='no_safe_source',continuity_source=False)
    decision.setdefault('initial_next_sources',list(decision['next_sources']))
    decision['next_sources'][SIDES.index(side)]=plan['selected']['source'] if plan['selected'] else None
    for parent in data['completed']:
        if parent['run_id'] in decision['runs']:
            verified=decision['accepted'].get(parent['lane'])
            parent['end_source_promoted']=bool(verified and verified in decision['next_sources'])
    return child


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
    next_lanes=None
    if number==CONTINUITY_ROUND and not finished:
        plans,errors=continuity_candidates(rows,out,load_source,accepted)
        chosen=[plans[side]['selected'] for side in SIDES]
        next_lanes=[continuity_row(side,selected,out,fresh,load_source) for side,selected in zip(SIDES,chosen)]
        selected_paths=[c['source'] if c else None for c in chosen]
        final_only=all(plans[s].get('operator_final_only') for s in SIDES)
        decision.update(selection_rule=CONTINUITY_RULE,outcome='operator_final_terminals' if final_only else 'lane_terminal_continuity',
                        lane_sources=plans,source_exclusions=errors,next_sources=selected_paths)
        if final_only:
            decision['operator_final_only']=True
        promoted={r['run_id']:accepted.get(r['lane']) in selected_paths and r['lane'] in accepted for r in rows}
    for r in data['completed']:
        if r.get('run_id') in promoted:
            r['end_source_promoted'] = promoted[r['run_id']]
    if finished:
        for r in rows:
            r.update(end_source_promoted=promoted[r['run_id']], status='goal_reached')
    else:
        data['lanes'] = next_lanes or pair(number + 1, parents, out, fresh, load_source)
    data['branch_decisions'].append(decision)
    return True


def retry(row, run_id, stamp, now):
    # Infrastructure retries retain their round and never create a scored or promoted endpoint.
    keep = ('lane', 'demo', 'method', 'goal', 'seed', 'model', 'effort', 'method_version',
            'group_id', 'display_id', 'start_mode', 'bridge', 'branch_round', 'branch_source',
            'source_run', 'source_kind', 'source_checkpoint_step', 'source_gate', 'source_slot_sha256',
            'source_identity_sha256', 'target_gate', 'historical_source_run', 'historical_prefix_steps',
            'suffix_steps', 'slot_observation_step', 'fresh_evaluation', 'continuation_method','selection_basis','continuity_source','post_action_review_pending')
    assignment = {k: row[k] for k in keep if k in row}
    attempt = row['attempt'] + 1
    method = row['continuation_method']
    if row.get('reason') == 'policy_no_motion':
        method = METHODS[(METHODS.index(method) + 1) % len(METHODS)]
    assignment.update(attempt=attempt, run_id=run_id(row['demo'], attempt), updated_at=stamp(),
                      started_at=None, status='queued', reason=None, parent_run_id=row['run_id'],
                      continuation_method=method, retry_after=now + min(120, 5 * attempt))
    return assignment
