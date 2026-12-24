"""Portfolio selection at natural episode boundaries. Never issue motor commands here."""
from . import common as c, nemesis, experience, strategy_memory, wrist_learning, efficiency, origin_choice
from .layout import SERIES, instance

DETAIL=dict(type='string',minLength=1,maxLength=300)
CHOICE=c.fields(replace=c.BOOL,condition=DETAIL,evidence=DETAIL,hypothesis=DETAIL,
                mechanism=DETAIL,expected=DETAIL,upstream=DETAIL,peer_role=DETAIL)
INITIAL=c.fields(strategy=CHOICE,selected_slot=c.TEXT,next_path=c.enum(['late','early','adapt']),
                 target=c.enum(nemesis.TARGETS),trigger=DETAIL,retain=DETAIL,
                 next_experiment=DETAIL,falsifier=DETAIL)
RULES="""
You are also responsible for autonomous experiment selection in this lane of a two-lane series.
Use portfolio as historical observations. Peer assignment is coordination only, never a result.
Compare the actual experiment to its mandate, including action delivery, changed cloth, settling,
information obtained, regression and any independent confirmation or revocation. Distinguish
a hidden fold from loss. Check last_recorded_support_only and the full independent_support_ledger
before relying on a sampled historical summary. A later revocation does not remove the earlier
observation. Always recheck on restore. Treat similar fold, load path, occlusion and hand geometry across
nearby or unrelated starts as one physical problem. New timestamps or wording do not resolve it.
Select the highest information or progress opportunity. Keep stable progress and productive
settling without a time or attempt limit. If the next physical effect cannot be explained
and no discriminating test remains, retire this approach. Change the earliest causal link,
including opening presentation, carry or pickup from reset if useful. A failed restoration
does not falsify its original trajectory. Use only offered local keys, or reset for a new run.
A restore inherits its route. At reset, early=S02 spread then turn, late=compact turn then spread,
adapt=lane default plus a free physical method. Any route permits new direct commands.
Propose any feasible mechanism. Preserve proven skills. Diversify from the other lane unless
deliberately replicating a matched test. Keep pursuing full dressing after intermediate progress.
strategy.replace=true chooses your proposed strategy over the live operator's recommendation.
Use false only to preserve a valuable proposal or its tested mechanism. When a live proposal
exists and you keep it, match its exact origin and reset path. Give condition (shared constraint),
evidence (specific observations), hypothesis, mechanism (what changes physically), expected
(observable discriminating result), upstream (compare a distinctly earlier start and reset),
peer_role (how this lane complements its peer). Supply falsifier and next_experiment.
Never promote a plan to a success. No arbitrary numeric termination. No private reasoning.
"""
INSTRUCTION="""
experiment_strategy is this run's assignment. Implement its physical test when prerequisites
match. Check the actual movement and effect against its expected result and falsifier.
On contradiction or drift protect genuine gains, change the causal condition or choose a
better upstream slot or reset. Do not persist to satisfy the plan. Preserve existing safety,
support and restoration checks. Continue beyond this target through full dressing.
Use the signed transfer fields when present. Match the old skill to the current layer and
grip first. Test changed_cause against the prior outcome. If revise_if occurs, revisit
the hypothesis immediately, protect gains and choose a better causal test. Exploration
is an alternative, never a preauthorized sequence. A previous hold grants no credit.
If experiment_strategy.passage_change is present, protect the current gains, check the
prerequisites and implement first_intervention when applicable. Compare execution_check
to realized motion separately from observable_difference in the garment. Do not revert to
retire for a fresh view or small realignment. On a missed command distinguish delivery
from cloth blockage. Reassess fallback on contradiction. Safety and live evidence override.
"""

def context(home,launch):
    lane=launch['lane']
    scope=[launch[k] for k in ('cp3','image','friction','seed')]
    info=dict(history=strategy_memory.snapshot(home,lane,scope),this_lane=lane,
              current_strategy=launch.get('mandate',{}))
    if origin_choice.post_wrap.left_priority(launch):
        from . import elbow_launch
        # The first-observation release is spent. Keep only the target
        # geometry and independent checks in future planning.
        direct=launch['lessons'][0].get('direct_center') is True
        info['left_priority']=dict(instruction=elbow_launch.DIRECT_FOLLOW if direct else elbow_launch.objective(lane),
            continuation=elbow_launch.AFTER,rule=(
                'These current operator priorities supersede generic re-lifting or symmetrical '
                'feed suggestions. Identify the remaining constraint, not a mandatory sequence. '
                'Preserve an already seated left arm, an actual center purchase or later progress. '
                'Compare the best retained local advance and a different mechanical alternative.'))
        if launch['lessons'][0].get('paired_lift') or lane=='A' and launch['lessons'][0].get('center_shift'):
            info['left_priority']['instruction']=launch['lessons'][0]['operator_update']
        if origin_choice.post_wrap.working_support(launch):
            info['left_priority'].update(working_support=True,instruction=elbow_launch.WORKING_FOLLOW)
            if launch['lessons'][0].get('seated_close'):
                info['left_priority']['instruction']=launch['lessons'][0]['operator_update']
    # Only objectives can cross lanes while an episode is active. No state or branch ids.
    peer='B' if lane=='A' else 'A'
    root=instance(peer,home)
    try:
        paths=sorted((root/'runs').glob('[0-9]*/launch.json'))
        if paths:
            path=paths[-1]
            m=c.read(path)
            if (m.get('lane')==peer and m.get('series')==SERIES and
                [m.get(k) for k in ('cp3','image','friction','seed')]==scope and
                not (path.parent/'quarantine.json').exists()):
                info['peer_assignment_only']=dict(lane=peer,route=m['route'],target=m.get('test',{}).get('target'),
                    **{k:v for k,v in (m.get('mandate') or {}).items() if k in ('mechanism','hypothesis','peer_role')})
    except (OSError,ValueError,KeyError,TypeError):
        info['peer_assignment_only']='unavailable'
    return info

def describe(job,readings,launch):
    from . import bilateral
    portfolio=context(c.HOME,launch)
    if launch.get('revision')==nemesis.VERSION:
        portfolio['bilateral_plan']=bilateral.planning(launch['lane'],job)
    portfolio['transfer_research']=wrist_learning.planning(launch['lane'])
    # Keep proposals distinct from measured results and from validated re-use of a slot.
    port=job/'portfolio.json'
    c.write(port,portfolio)
    readings['portfolio']=portfolio
    readings['live_suggestion']=c.read(job/'branch-intent.json',{}).get('selected_slot')
    readings['live_next_path']=(c.lines(job/'decisions.jsonl') or [{}])[-1].get('next_path')

def error(answer,live=None):
    s=answer['strategy']
    if not all(s[k].strip() for k in CHOICE['properties'] if k!='replace'):
        return 'Complete the evidence and physical strategy fields.'
    if not all(answer[k].strip() for k in ('falsifier','next_experiment')):
        return 'Give the actual next intervention and observable disproof.'
    if live and not s['replace'] and (live.get('selected_slot')!=answer['selected_slot'] or
        (answer['selected_slot']=='reset' and live.get('next_path')!=answer['next_path'])):
        return 'Select replace=true to change the live origin or its reset route, or match that recommendation.'
    return None

def assign(plan,review,prior_run,receipt,*,initial=False):
    """Attach only a coherent adaptive assignment. Controlled tests stay isolated."""
    if (plan.get('test') or {}).get('mode')!='adaptive':return plan
    actual=nemesis.origin(plan.get('source'))
    if actual!=review['selected_slot'] or not review.get('reviewable',True):
        # An invalid source was discarded. Never apply a slot-dependent action at reset.
        plan['test']={'mode':'adaptive','target':plan['test']['target'],'slot':actual}
        plan['lessons']=[]
        plan.pop('mandate',None)
        return plan
    plan['mandate']=dict(**review['strategy'],origin=actual,parent_run=prior_run,
        target=plan['test']['target'],trigger=plan['test'].get('trigger',''),
        next_test=review['next_experiment'],falsifier=review['falsifier'],protect=review['retain'],
        decision_sha=receipt,decision='transition' if initial else 'review')
    comparison=review.get('origin_review') or {}
    if comparison.get('learning'):
        plan['mandate']['transfer']=dict(comparison['learning'],choice=comparison['choice'])
    if comparison.get('passage_change'):
        plan['mandate']['passage_change']=dict(comparison['passage_change'])
    return plan

def validated_mandate(job,plan,test,source):
    if test['mode']=='independent':return {}
    parent=job.parent/f'{int(job.name)-1:06d}'
    if test['mode']=='active_test':
        return c.read(parent/'launch.json').get('mandate',{})
    m=plan.get('mandate',{})
    if not m:return {}
    if (m.get('origin')!=nemesis.origin(source) or m.get('target')!=test['target']
        or m.get('parent_run')!=c.read(parent/'launch.json')['run']):
        raise ValueError('Misrouted strategy')
    folder=job/'strategy-init' if m['decision']=='transition' else parent/'ultra'
    accepted=c.read(folder/'accepted.json')
    attempt=folder/accepted['attempt']
    receipt=c.read(attempt/'receipt.json')
    if not (m['decision_sha']==accepted['sha']==c.sha(attempt/'response.json')
            and receipt['status']=='verified' and receipt['model']==c.astra.MODEL
            and receipt['effort']==accepted['effort']=='ultra' and not receipt['agent_spawns']
            and c.sha(attempt/'prompt.txt')==receipt['prompt_sha256']):
        raise ValueError('Unverified strategy')
    response=c.read(attempt/'response.json')
    rebuilt=assign(dict(plan,mandate=None),response,m['parent_run'],accepted['sha'],
                   initial=m['decision']=='transition')
    registered=response if m['decision']=='transition' else response['research']
    expected=(registered.get('target'), registered.get('trigger')) if m['decision']=='transition' else (
        registered['next_target'], registered['expected_trigger'])
    if (rebuilt.get('mandate')!=m or (m['target'],m['trigger'])!=expected
        or (not source and response['next_path']!=(plan.get('path') or 'adapt'))):
        raise ValueError('Strategy differed from the accepted response')
    return m

def bootstrap(job,previous,plan):
    """Reconsider the last adaptive assignment once with the new evidence at handoff."""
    from . import review, bilateral
    prior=c.read(previous/'launch.json',{})
    # A one-time external assignment wins at launch. Never infer this from a
    # prior launch's lessons, since a normal closure restores autonomous review.
    if (plan.get('external_origin') or plan.get('operator_update')
            or any(isinstance(x,dict) and x.get('operator_update') for x in plan.get('lessons') or [])):
        return plan
    handover=prior.get('revision') in ('origins-v18','bilateral-v19','transfer-v20','passage-v21','forearm-v22','upper-v23')
    upgrade=(prior.get('revision')==nemesis.VERSION
             and 'upper_origins.py' not in (prior.get('policy') or {})
             and (plan.get('test') or {}).get('mode')=='adaptive'
             and bool(origin_choice.upper_origins.assignment(prior,handoff=True)))
    handover=handover or upgrade
    if (prior.get('revision')==nemesis.VERSION and not upgrade
        or (not handover and prior.get('revision') not in ('continuity-v14','strategy-v15','wrist-v16','efficiency-v17'))
        or prior.get('lane')!=c.LANE
        or (not handover and (plan.get('test') or {}).get('mode','adaptive')!='adaptive')
        or prior.get('series')!=SERIES or not (previous/'closed.json').is_file()
        or (previous/'interrupted.json').is_file() or (previous/'quarantine.json').is_file()):
        return plan
    try:
        prior,_=nemesis.protect(previous)
    except nemesis.BAD:
        # Ineligible or disputed sources get no new credit.
        return plan
    deferred=job/f"deferred-{prior['revision'].split('-')[-1]}.json"
    if handover and (plan.get('test') or {}).get('mode') in ('active_test','independent'):
        # This is a policy change. Never claim the proposed frozen comparison ran.
        c.write(deferred,dict(executed=False,prior=prior['run'],test=plan['test'],policy=prior['package']))
    slots=review.catalog(previous)
    restricted=origin_choice.post_wrap.enabled(prior)
    if restricted:
        slots=origin_choice.post_wrap.filter_slots(job,slots)
        if not slots:raise ValueError('No verified post-wrap handoff')
    if prior.get('source'):
        case=experience.case(previous,c.LANE)
        slots={k:v for k,v in slots.items() if v['id']!=prior['id'] or
               (case['kind']=='candidate' and v['at']>=case['eligible_after'])}
    portfolio=context(c.HOME,prior)
    prev=c.read(previous/'ultra/accepted.json')
    response=c.read(previous/'ultra'/prev['attempt']/'response.json')
    live=dict(selected_slot=nemesis.origin(plan.get('source')),next_path=plan.get('path') or 'adapt')
    listing=[dict(key=k,stage=v['stage'],intent=v['intent'][:100]) for k,v in slots.items()]
    if len(listing)>180:listing=review.excerpts(listing[:-100],80)+listing[-100:]
    wrist_learning.opportunities(slots,listing,c.LANE)
    offered={r['key'] for r in listing}
    if live['selected_slot'] in slots and live['selected_slot'] not in offered:
        listing.append(dict(key=live['selected_slot'],stage=slots[live['selected_slot']]['stage']))
        offered.add(live['selected_slot'])
    inputs=dict(portfolio=portfolio,live_proposal=live,catalog=listing,prior_analysis={
         k:response[k] for k in ('observed_progress','blocked_by','retain','avoid_repeating','next_experiment',
         'falsifier','why_this_start','restore_evidence')},protected_conditions='CP3, friction 0.5, same hem, dual grasp, both wrists before advancing both arms')
    photos=[]
    compare=handover or prior['revision']=='efficiency-v17'
    if handover:
        inputs['bilateral_plan']=bilateral.planning(c.LANE,previous)
        if deferred.is_file():
            inputs['prior_comparison']='Frozen-policy proposal archived unexecuted at handover. Plan a new adaptive trial.'
    if prior.get('revision') in ('strategy-v15','wrist-v16') or compare:
        inputs['transfer_research']=wrist_learning.planning(c.LANE,initial=prior['revision']=='strategy-v15')
        if prior['revision']=='wrist-v16' or compare:
            inputs['operating_goal']=('Choose a productive, feedback-controlled motion spanning safe intermediate '
              'positions. Identify what stops the motion. Prefer a branch that resolves a known obstacle '
              'over repeating an unchanged inspection. Continue real progress, preserve wrist evidence, '
              'use small probes at uncertain contact. No duration goal. Compare cumulative time spent to '
              'the visible change in cloth and stage. Revisit the supporting-side and transfer hypotheses.')
        inputs['previous_transfer']=wrist_learning.handoff(previous)
        inputs.update(efficiency.support_evidence(c.lines(previous/'single-support.jsonl'),
                      c.read(previous/'branch-intent.json',{}).get('selected_slot'),prior['id']))
        inputs['support_scope']='All independent verdicts in the previous episode. Reconcile previous review with this ledger. No previous hold transfers after restore.'
        photos=wrist_learning.reference_images(inputs,photos)
    schema=INITIAL
    comparison_rules=''
    if compare:
        if upgrade:origin_choice.attach(inputs,prior,slots,handoff=True)
        else:origin_choice.attach(inputs,prior,slots)
        offered.update(slots)
        modern='passage' in inputs['origin_history']
        comparison_rules=origin_choice.RULES if modern else origin_choice.V20_RULES
        if inputs.get('upper_origins'):comparison_rules+=origin_choice.upper_origins.RULES
        schema=c.fields(**INITIAL['properties'],origin_review=origin_choice.SCHEMA if modern else origin_choice.V20_SCHEMA)
        # Review the actual last approach, separately from historical reference images.
        ticks=sorted(int(p.stem.split('-')[1]) for p in previous.glob('check-*.png'))
        focus=review.excerpts(ticks, min(5,16-len(photos)))
        inputs['last_trial_views_appended']=focus
        photos=list(photos)+[previous/f'check-{k}.png' for k in focus]
        inputs['prior_route']=prior['route']
        inputs['prior_test']=prior['test']
        inputs['prior_assessment']={k:response.get(k) for k in ('wrist_finding','strategy','why_this_start')}
        inputs['prior_times']=c.read(previous/'efficiency.json',{}).get('summary')
    c.write(job/'portfolio-start.json',inputs)
    folder=job/'strategy-init'
    request=RULES+comparison_rules+'\nTransition. Plan a new adaptive experiment for this lane. Reconfirm all restored gains. '+c.compact(inputs)
    if restricted:
        request=origin_choice.post_wrap.review_rules(RULES+comparison_rules)+'\nTransition. Plan a new adaptive experiment. '+c.compact(inputs)
    prompt=request
    while True:
        result=c.ask(folder,'ultra',prompt,schema,photos,'learn')
        reason=error(result,live)
        if compare:reason=reason or origin_choice.error(result,offered,inputs)
        if restricted and result['selected_slot'] not in slots:
            reason='Pick a listed post-wrap origin.'
        elif result['selected_slot'] not in offered|{'reset'}:
            reason='Pick an available catalog key or reset.'
        if not reason:break
        prompt=request+'\nCorrection: '+reason
    target=result['selected_slot']
    test=dict(mode='adaptive',target=result['target'],slot=target,parent_run=prior['run'],
              trigger=result['trigger'],prediction=result['strategy']['expected'],
              disproof=result['falsifier'],value=result['strategy']['upstream'])
    updated=dict(source=slots.get(target),lessons=[],test=test,
                 path=result['next_path'] if result['next_path']!='adapt' else None)
    receipt=c.read(folder/'accepted.json')['sha']
    assign(updated,result,prior['run'],receipt,initial=True)
    if compare:origin_choice.record(folder,result,receipt,nemesis.origin(updated['source']))
    c.write(job/'transition-plan.json',dict(previous=live,selected=updated))
    return updated
