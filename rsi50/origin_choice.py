"""Compare origins before selecting the next experiment. No access to simulator state."""
from . import common as c, transfer_portfolio, passage_plan, upper_origins, post_wrap
from .branch_review import _words

TEXT = dict(type='string', minLength=1, maxLength=240)
OPTION = c.fields(slot=TEXT, change=TEXT, prediction=TEXT, cost=TEXT)
NAMES = ('gain','before','reset')
_LEGACY = c.fields(gain=OPTION, before=OPTION, reset=OPTION,
                  recurring=c.BOOL, constraint=TEXT, choice=c.enum(list(NAMES)),
                  rationale=TEXT, peer_role=TEXT)
LEARNING = c.fields(outcome=TEXT, reuse=TEXT, explore=TEXT, changed_cause=TEXT, revise_if=TEXT)
V20_SCHEMA = c.fields(**dict(_LEGACY['properties'],choice=TEXT,paired=OPTION,
                             alternatives=dict(type='array',items=OPTION),learning=LEARNING))
SCHEMA = c.fields(**V20_SCHEMA['properties'],passage_change=passage_plan.SCHEMA)
V20_RULES = """
Make an independent origin_review on EVERY completed trial. The live preference is provisional.
Give each alternative equal consideration. For each provide slot, physical change, discriminating
observation predicted, and cost (setup, uncertainty, reconstruction drift or useful progress lost).
gain = strongest useful retained state with a specific new opportunity. Support needs independent
evidence. A useful grasp, approach or visible opening can still be a gain. before = a DISTINCT
slot before the suspected cause, such as formation of a fold or asymmetric loading. Use exact
locally offered keys. Use 'none' only for an unavailable alternative and explain why.
reset = slot 'reset', fresh physics at time zero. Specify what changes in pickup, orientation,
transport or presentation, what would improve and how to check. Reuse valuable skills.
Set recurring if the same physical constraint persists across trials or different interventions.
Check origin_history and available images for shared load, folded layers and failed transfer across
different slots. Count neither occlusion, unfinished checks nor restore mismatch as proof of failure.
If recurring, favor changing the earliest cause. To choose gain identify concrete NEW physical
evidence making a different outcome plausible. If every usable restore inherits that cause or
only repeats the same ineffective test, choose reset. Do not restart on time or count.
In rationale compare the winner to the strongest alternative. In peer_role explain how to
complement the other lane: preserve a proven gain when useful and explore a distinct upstream
change in the other lane. Replicate intentionally only for informative tests. A peer's plan is
not evidence of success. Keep the choice consistent with selected_slot, next_path, next_experiment,
strategy and research mode. For controlled tests preserve the specified origin and policy.
Use concise observable facts, not a deliberation transcript.

Use EVERY exact local job@tick in transfer_options.catalog_groups as an available key even
when its prose is omitted in catalog. Do not restrict yourself to the examples or recent runs.
paired = independently compare the strongest opportunity for simultaneous bilateral transfer,
even if the loop is hidden, a later test failed or its route differs. Check pair_candidates
against the signed public views and outcome. Treat this as a candidate, never inherited support.
Compare an actual local candidate when listed. It may coincide with gain. Use none only if
unavailable. Consider downstream states if they preserve greater progress. For any other start
or mechanism include an OPTION in alternatives (any number, [] if none). Set choice to gain,
before, paired, reset or the exact selected_slot of an additional option. All methods are open.

Use origin_history.outcomes and this trial. In learning.outcome identify the previous test and
observed response or why it was untested, including any regression. In reuse name a specific
prior subskill, its evidence and the condition for combining it with another useful skill.
In explore propose an untested causal intervention or discriminating observation and its risk.
In changed_cause specify the physical difference from the closest adverse test, or fresh
evidence supporting replication. In revise_if name an observable contradiction and the
different hypothesis or upstream intervention it would favor. Choose on retained cloth
progress and information value. Never retry the same failed mechanism because the tick,
wording, distance or wait changed. Allow independent tests under their pinned conditions.
Keep useful settling and uncertain support safe. After a useful branch, compare the cost
and evidence needed to reproduce it in an uninterrupted reset-to-dressed run.
"""
RULES=V20_RULES+passage_plan.RULES

def attach(readings, launch, slots, *, handoff=False):
    from . import origin_history
    scope=[launch[k] for k in ('cp3','image','friction','seed')]
    history=origin_history.build(c.HOME,launch['lane'],scope,slots,launch,include_outcomes=True)
    readings['origin_history']=history
    readings['transfer_options']=transfer_portfolio.build(c.HOME,launch,slots,history)
    # Offered in the sampled catalog only for context. A current restore
    # cannot seed its own descendant before a verified physical probe.
    if readings.get('run') == launch['id']:
        readings['transfer_options']['current_start']=dict(origin=history['start'],route=launch.get('route'))
    if launch.get('source') and readings.get('run') == launch['id']:
        probe=(readings.get('probe') or {}).get('observed_at')
        readings['transfer_options']['current_restore']=dict(job=launch['id'],probe_at=probe,
            rule='Select a slot of this job only at or after this probe and only if restore_action_verified.')
    upper_origins.attach(c.HOME,launch,slots,readings,handoff=handoff)
    if post_wrap.enabled(launch):
        readings['post_wrap_only']=True

def error(answer, offered, readings=None):
    if (readings or {}).get('post_wrap_only'):
        if (answer.get('selected_slot')=='reset' or
                answer.get('selected_slot') not in set(offered)|transfer_portfolio.keys(readings)):
            return 'Choose only a listed post-wrap job@tick. Reset is hypothetical and not selectable.'
        if (answer.get('research') or {}).get('next_target',answer.get('target')) not in post_wrap.TARGETS:
            return 'Choose a post-wrap target: forearms, sleeves, neck or full_dress.'
    r=answer.get('origin_review')
    full=readings is not None or isinstance(r,dict) and 'learning' in r
    modern='passage' in ((readings or {}).get('origin_history') or {}) or isinstance(r,dict) and 'passage_change' in r
    schema=SCHEMA if modern else V20_SCHEMA if full else _LEGACY
    if not isinstance(r,dict) or not c.jsonschema.Draft202012Validator(schema).is_valid(r):
        return 'Give the complete origin_review including comparative evidence.'
    offered=set(offered)|transfer_portfolio.keys(readings or {})
    for key in ('rationale','constraint','peer_role'):
        if not r[key].strip():return 'Explain the constraint, comparison and peer role.'
    if r['reset']['slot']!='reset':
        return "Always evaluate slot 'reset' as a time-zero alternative."
    if r['gain']['slot']!='none' and r['gain']['slot']==r['before']['slot']:
        return "Use distinct earlier and gain slots, or 'none' if unavailable."
    options=[r[k] for k in NAMES]
    if full:
        options.extend([r['paired'],*r['alternatives']])
        learning=r['learning']
        if any(not _words(v) for v in learning.values()):
            return 'Describe the observed outcome, reusable skill, alternative, causal change and revision condition.'
        if _words(learning['reuse'])==_words(learning['explore']):
            return 'Distinguish the tested skill to preserve from the new intervention.'
        if (readings or {}).get('transfer_options',{}).get('pair_candidates') and r['paired']['slot']=='none':
            return 'Compare the most useful available paired candidate, even if rejecting it as unverified.'
    for item in options:
        if item['slot'] not in ('reset','none') and item['slot'] not in offered:
            return 'Compare only offered local slots or mark this alternative unavailable.'
        if item['slot']=='reset' and item is not r['reset'] and item not in r.get('alternatives',[]):
            return 'Use the reset alternative for a time-zero launch.'
        if any(not item[f].strip() for f in ('change','prediction','cost')):
            return 'Fill change, prediction and cost for each origin.'
        if item['slot']!='none' and _words(item['change'])==_words(item['prediction']):
            return 'Distinguish the intervention from the expected cloth effect.'
    if r['choice'] in (*NAMES,'paired'):
        selected=r[r['choice']]
    else:
        selected=next((o for o in r.get('alternatives',[]) if o['slot']==r['choice']),None)
    if not selected or selected['slot']=='none' or selected['slot']!=answer.get('selected_slot'):
        return 'Choose an available origin and set selected_slot to its exact slot.'
    if any(_words(selected['change'])==_words(r[k]['change'])
           for k in NAMES if r[k]['slot'] not in ('none',selected['slot'])):
        return 'Explain what distinguishes the chosen mechanism or physical starting condition.'
    if readings is not None:
        return (_check_trial(answer,readings) or passage_plan.check(answer,readings)
                or upper_origins.check(answer,readings))


def _check_trial(answer,readings):
    key=answer['selected_slot']
    restore=readings.get('transfer_options',{}).get('current_restore')
    if restore and key.startswith(f"{restore['job']}@"):
        if (not answer.get('restore_action_verified') or restore.get('probe_at') is None
                or int(key.split('@')[1])<restore['probe_at']):
            return 'Current restore lacks a verified probe before this save. Choose another eligible origin.'
    audit=answer.get('research') or {}
    if audit.get('next_mode') in ('active_test','independent'):
        return
    # Only reject a literal or magnitude-only replay of an actually failed,
    # matched test. Related starts are a causal comparison for Ultra.
    past=list(readings.get('origin_history',{}).get('outcomes',[]))
    mechanism=_words((answer.get('strategy') or {}).get('mechanism'))
    current=readings.get('transfer_options',{}).get('current_start',{})
    if (current and audit.get('actual_action') and audit.get('trigger_observed') and
        audit.get('target_status')=='failed' and audit.get('prediction_result')=='contradicted'
        and (not restore or (answer.get('restore_action_verified')
             and (readings.get('probe') or {}).get('basis')=='original'
             and not readings['probe'].get('original_mismatch')))):
        plan=(readings.get('portfolio') or {}).get('current_strategy') or {}
        past.append(dict(ref='This run',origin=transfer_portfolio._local(current['origin'],
            readings['origin_history']['lane']),route=current['route'],outcome='failure_observed',
            restore='probe_verified' if restore else 'fresh', prediction='contradicted',planned=plan.get('mechanism')))
    for event in past:
        if (event.get('origin')!=key or event.get('outcome')!='failure_observed'
                or event.get('restore') not in ('probe_verified','fresh')
                or event.get('prediction')!='contradicted'):
            continue
        if key=='reset':
            route={'early':'reference','late':'compact'}.get(answer['next_path'])
            if route is None:
                route='compact' if readings['origin_history']['lane']=='A' else 'reference'
            if event.get('route')!=route:
                continue
        if mechanism and mechanism==_words(event.get('planned')):
            return (f"{event['ref']} already contradicted this test here. Specify the new physical "
                    "condition or evidence in strategy.mechanism, or choose another start.")

def record(job,answer,receipt,actual):
    if 'origin_review' not in answer:return
    c.write(job/'origin-review.json',dict(decision=receipt,comparison=answer['origin_review'],
        selected=answer['selected_slot'],effective=actual,route_if_reset=answer['next_path'],
        executed=False,scope='Decision only. Check the next launch for actual execution.'))
