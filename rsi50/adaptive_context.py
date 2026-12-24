"""Short live observations. Preserve raw public evidence and full logs outside the prompt."""
from hashlib import sha256
from .common import compact,add

RULES="""
Short factual clauses. Each fact once. No recap of instructions, command arrays or prior
plans. Put actual tool change in change, material change in goal_evidence, next intervention
in physical_test, observable prediction in check and disproof in abort_cue. Empty unused
optional text. Preserve all safety, restoration, branch and two-view support evidence.
A wider, lower or recovered old opening alone is no new gain. Trace the same underside
along the finger with upper margin above. Never force passage.
"""

def focus(packet):
    p=packet.get('progress_watch',{})
    r=packet.get('branch_review',{})
    if p.get('branch_review'):
        r.update(reopen=True,compare_best_at=p.get('best_at'),trajectory_alert=p.get('reason'),
                 check_best='Compare motion and passage with the best local opening. Use a new mechanism or branch.')
    return bool(r.get('reopen') or p.get('detailed_review') or packet.get('operator_alert')
                or packet.get('unresolved_opening') or packet.get('recheck_prior')
                or packet.get('guard_conflict') or packet.get('step')==0)

def reduce_packet(packet):
    deep=focus(packet)
    packet['assessment']='strategy and physical evidence' if deep else 'routine effect and next goal'
    # The intact last proposal is essential for measuring actual vs intended travel.
    if packet.get('history'):
        packet['history']=packet['history'][-1:]
    if packet.get('prior_observations'):
        packet['prior_observations']=[{k:r[k] for k in
            ('at','from_step','stage','goal','evidence','blocked','mechanism','measured','effect') if k in r}
            for r in packet['prior_observations'][-(5 if deep else 2):]]
    # Never truncate live sensor data, continuity claims, branch choices, failsafes or HITL.
    e=packet.get('relevant_experience')
    if e:
        packet['relevant_experience']=dict(e)
        for key in ('review_examples','observed_examples'):
            if isinstance(e.get(key),list):
                packet['relevant_experience'][key]=e[key][-(2 if deep else 1):]
    if packet.get('step') and packet.get('checkpoint_outcomes'):
        rows=packet['checkpoint_outcomes']
        r=packet.get('branch_review',{})
        best=packet.get('progress_watch',{}).get('best_at')
        keep={r.get('origin'),f"{packet.get('job')}@{best}",*r.get('failed_slots',[])}
        # Diversify representative situations. All validated slot ids remain in checkpoint_groups.
        selected=[z for z in rows if z['key'] in keep]
        for z in rows:
            if len(selected)>=(7 if deep else 2):break
            if z not in selected:selected.append(z)
        packet['checkpoint_outcomes']=selected
    # Keep room for a second proposal on the same observation.
    if len(compact(packet).encode())>198000:
        packet['checkpoint_outcomes']=[]
        packet['prior_observations']=[]
    return packet

def prepare(job,packet,audit,options):
    before=len(compact(packet).encode())
    reduce_packet(packet)
    audit.annotate(packet,options)
    add(job/'input-cost.jsonl',dict(at=packet['step'],assessment=packet['assessment'],
        before_bytes=before,after_bytes=len(render(packet).encode())))


# Each short form applies ONLY to the reviewed source text. If another revision,
# HITL or the current experiment supplies different instructions, transmit verbatim.
_BRIEF={
    # entry05.COMMON only. Keep the exact current lane mission and route.
    '2ed891e9f9084a1665ad':
    'Ultra A/B. Separate preparation, passage and retention. Preserve the first wrist on the '
    'way to full dressing. S02/V9.26/28/29 examples in wearer mm, never thresholds: opposed '
    'headings and rolls, narrower span. At 150 ahead R0 was 78–122 below left tip, crossing '
    '123–142 below and ~100 outboard before rising. Avoid A002/B005 high far-out flat wide fold '
    'with neutral rolls. Four successes included 139 unresolved and 30 oblique samples, no '
    'positive facing detections. A signed yellow sector is a cue. Allow clear reshaping and '
    'low scoop without static straddle. Watch pocket formation, protect grips, require two views '
    'and a retention test. S01 lost support in similar geometry. Stop pushing on obstruction '
    'or persistent outward fold. Allow settling, change cause on stalls. No closure by time, '
    'count or score.',
    # strategy.MAX_RULES
    '225d9f8cb32eb2051066':
    'goal_delta/goal_evidence describe the last applied motion. Advanced requires visible new '
    'garment progress beyond tool motion or preserved gains. Distinguish settling. Give a '
    'falsifiable physical_test, credit inherited suggestions in decision_source. On change, '
    'switch cause safely or propose inspection, recovery or branch. No time budget.',
    # branch_review.RULES
    '5a5568b0c79419fdb413':
    'at_save precedes test; cloth_effect follows through until. Verify actual layer continuity; '
    'opposite heights can be one fold. A restore mismatch challenges that premise only. '
    'When challenged give prior_constraint, new_mechanism, evidence_for_change. Change the cloth '
    'interaction, inspection or recovery, beyond command tuning. check states expected layer '
    'response; abort_cue falsifies it. contact_differs requires observed change. For failed '
    'origins set retested_slot to exact key (else empty), address mismatch. Compare related_intervals '
    'with linked failure. Neighboring ticks alone prove nothing. Preserve progress and settling; '
    'prefer different geometry if no new causal test remains.',
    # restore_policy.RULES
    'f17c650ab465b61c3f8e':
    'Compare saved parent, first settled restore, previous probe, NOW. Preserve plausible wraps '
    'but never inherit support. Check actual edges on both sides of the hand; colored patches '
    'can overhang a closed fold. restore_grips starts untested. both_follow requires actual '
    'jaw motion, continuous cloth response and both corners secure including stationary grip. '
    'In opening_evidence compare actual access to saved scene. Turned edge or shifted coverage '
    'means changed even if both grips work. not_applicable only pre-contact. restore_action '
    'concerns last physical probe only; untried until tested. worked requires real grip-point '
    'motion, coupled fabric and usable geometry. Retention and task progress require separate '
    'evidence. Keep prior mismatch. restore_basis pending unless worked. Different usable '
    'opening with successful local probe can establish new_local only. probe_goal names NEXT '
    'diagnostic. Inspect one motion plus optional neutral settling before another. Protect '
    'progress, seek visibility or distinct tests, branch to genuinely different geometry if '
    'local options exhausted. Failed restore suggestions are hypotheses.',
    # intervention.DIRECT
    'b7821f06389d6963073e':
    'Before lift_probe set under_clear and describe underside, both grips and clearance in '
    'clearance_views across views. Only at live paired rise use helper true + empty segments '
    'for isolated nominal 6/8 mm R0/R1 pulse with driver suspended. Manual allowed on restores. '
    'Initial manual rise before wrap: lift_probe, one small rising segment, reobserve. Continuing '
    'curl needs wrap_started and wrap_evidence. Explain reshape, recovery, safety lift or stage '
    'change in changed_premise. Retry a failed mechanism only on specific new evidence. Give '
    'test and falsifier.',
    # intervention.FEED
    'b18fab4493c0814fcc6d':
    'Optional r0_feed_W_mm_roll_deg [right,away,up,roll_deg]: total R0 in W, XY via base, Z via '
    'lift. One segment, zero R0 row, normal R1, helper false, both closed, left_state held with '
    'fresh retention. Feed gently up and sideways with R1 if far lip lags. Roll can shift grip; '
    'recheck actual travel, clearance, slack and retention before another stroke. Use four zeros '
    'for direct control, restore assessment or closure.',
    # restore_check._GUIDE. The full live axis_audit guide remains present.
    '68c6a20012d8afc09211':
    'mm. Delta=current minus named observation. Jaws R0,R1. W right/away/up. Span=jaw distance. '
    'cloth25=25th nearest wrist-camera cloth return to jaw. See axis_audit for hand, band and '
    'lip axes. gap30=projected clearance only. wristward_mm projects each jaw on a finger axis, '
    'distinct from lateral slack. Verify same fold visually. Samples, spacing and motion alone '
    'cannot establish grip, passage or support.',
    # experience.retrieve scope
    '5ae472b13ba64d9cfab4':
    'Only preferred Max records passed matched-branch and independent A/B tests. Other records '
    'are scoped observations or proposals. Recheck conditions and counterexamples. Avoid revoked '
    'methods. Separate real tool travel, fabric response, retention and opportunity. No pose '
    'import, inherited support or mandatory action.',
}


def _brief(value):
    if not isinstance(value,str):
        return value
    return _BRIEF.get(sha256(value.encode()).hexdigest()[:20],value)


def _same_review(row,lessons):
    """A reviewed plan can arrive twice, with different names for the same fields."""
    names={'context':'matched_condition','keep':'retain','counter':'counterexample',
           'reject_if':'falsifier','proposed':'next_experiment'}
    if not isinstance(row,dict) or not row.get('ref') or set(row)-set(names)-{'ref','family','route'}:
        return False
    return any(isinstance(r,dict) and r.get('ref')==row['ref'] and
               all(k in row and source in r and row[k]==r[source] for k,source in names.items())
               for r in lessons)


def _examples(exp,lessons):
    rows=exp.get('review_examples')
    if not rows:
        return exp
    # Keep family, route and record identity for cross-run validation. Do not
    # conflate close paraphrases, opposing findings or future unknown fields.
    return dict(exp,review_examples=[
        dict(ref=row['ref'],family=row.get('family'),route=row.get('route'),
             same_review_in_lessons=True) if _same_review(row,lessons) else row for row in rows])


def _table(rows):
    """Losslessly remove repeated field names in uniform historical rows only."""
    if not isinstance(rows,list) or not rows or not isinstance(rows[0],dict):
        return rows
    keys=list(rows[0])
    if not all(isinstance(r,dict) and r.keys()==rows[0].keys() for r in rows):
        return rows
    tab=dict(columns=keys,rows=[[r[k] for k in keys] for r in rows])
    return tab if len(compact(tab))<len(compact(rows)) else rows


def _prior_failures(out):
    # Restore diagnostics carry longer versions of the same reviewed observations.
    # Keep the exact test in BOTH places: post-run branch validation uses it.
    exp=out.get('relevant_experience') or {}
    src=(exp.get('restore_diagnostics') or {}).get('source_failures',[])
    review=out.get('branch_review') or {}
    prior=review.get('prior_failures')
    if not src or not prior:
        return
    rows=dict(prior)
    names={'condition':'prior_condition','mismatch':'mismatch','effect':'first_effect','avoid':'avoid'}
    for x in src:
        old=rows.get(x.get('slot'))
        if not old or not old.get('ref') or x.get('ref')!=old['ref']:
            continue
        duplicate={k for k,v in names.items() if isinstance(old.get(k),str)
                   and old[k] and isinstance(x.get(v),str) and x[v].startswith(old[k])}
        if duplicate:
            rows[x['slot']]={k:v for k,v in old.items() if k not in duplicate}
            rows[x['slot']]['full_details_at']='source_failures '+x['ref']
    out['branch_review']=dict(review,prior_failures=rows)


def _history(row):
    """Keep the physical contract, response and support proof, not old deliberations."""
    if not isinstance(row,dict) or not row.get('physical_test') or not row.get('check'):
        return row
    skip={'strategy_basis','upstream_comparison','local_opportunity','request_review',
          'next_path','decision_source','intent','save','selected_slot','branch_reason'}
    if row.get('close_run'):
        return row
    # Never trim actual travel, latest command/intent tests, planned effect,
    # limitations, safety evidence, restore diagnosis or any custom fields.
    return {k:v for k,v in row.items() if k not in skip and not
            (k in ('prior_constraint','evidence_for_change','retested_slot','clearance_views',
                   'probe_goal','opening_evidence','changed_premise','wrap_evidence') and not v)}


def _lessons(rows,plan):
    """The signed mandate supersedes proposed plans from the same review.

    Do not collapse comparisons from a different branch or an operator update.
    Keep what was observed, adverse evidence and the registered disproof.
    """
    out=[]
    for row in rows:
        if not isinstance(row,dict) or 'operator_update' in row:
            out.append(row)
            continue
        row=dict(row)
        test=row.get('registered_test')
        if isinstance(test,dict) and plan.get('target') and test.get('target')==plan['target']:
            # Preserve predictions if the registration and assignment differ.
            row['registered_test']={k:v for k,v in test.items() if v!=plan.get(k)}
            if row.get('protect')==plan.get('protect'):
                row.pop('protect',None)
        branch=row.get('approved_branch')
        if (isinstance(branch,dict) and plan.get('parent_run') and plan.get('origin')
                and branch.get('from_run')==plan['parent_run']
                and branch.get('selected_slot')==plan.get('origin') and plan.get('next_test')
                and plan.get('falsifier') and plan.get('protect')):
            # Old live proposal was replaced or adopted in the subsequent sealed plan.
            # Preserve provenance, reason for this start and the negative evidence.
            row['approved_branch']={k:v for k,v in branch.items()
                                    if k not in ('retain','next_test','expected')}
            row['priority']='See experiment_strategy for the reviewed assignment.'
        if row.get('ref') and row.get('method') and row.get('matched_condition'):
            for k,assigned in [('retain','protect'),('next_experiment','next_test'),('falsifier','falsifier')]:
                if row.get(k) and row[k]==plan.get(assigned):
                    row.pop(k)
        out.append(row)
    return out


def _research(exp):
    """Compare observed results, omitting superseded proposals from other reviews."""
    out=dict(exp)
    if out.get('review_examples'):
        out['review_examples']=[
            {k:v for k,v in row.items() if k not in ('proposed','reject_if')}
            if isinstance(row,dict) and row.get('ref') and row.get('counter')
            and row.get('context') and 'operator_update' not in row else row
            for row in out['review_examples']]
    diag=exp.get('restore_diagnostics')
    if not diag:
        return out
    # Same-family probes at another origin are useful mismatches. Drop their
    # planned compensations, not the evidence, uncertainty or exact-slot tests.
    diag=dict(diag)
    for group,skip in (('source_failures',{'parent_run','from_slot','reject_if'}),
                       ('max_restore_research',{'recheck','compensation','reject_if'})):
        if diag.get(group):
            diag[group]=[{k:v for k,v in r.items() if k not in skip}
                         if r.get('match')=='same_family' and r.get('mismatch')
                         and 'operator_update' not in r else r for r in diag[group]]
    out['restore_diagnostics']=diag
    return out


def _origin_examples(out, plan):
    """On the first inspection all branch choices are disabled. Keep their ids,
    measured geometry and active-branch evidence. The operator gets alternative
    outcomes again when branching is actually available.
    """
    if out.get('can_branch') is not False or out.get('step')!=0:
        return
    outcomes=out.get('checkpoint_outcomes')
    if not outcomes:
        return
    if isinstance(outcomes,dict) and outcomes.get('columns') and 'rows' in outcomes:
        outcomes=[dict(zip(outcomes['columns'],r)) for r in outcomes['rows']]
    if not isinstance(outcomes,list) or not all(isinstance(r,dict) for r in outcomes):
        return
    review=out.get('branch_review') or {}
    active={plan.get('origin'),review.get('origin')}
    kept=[r for r in outcomes if r.get('key') in active or r.get('outcome')=='observed_gain']
    # Full adverse observations on the same restored slot matter before motion.
    # The exact other slot alternatives and the axis table stay untouched.
    if len(kept)!=len(outcomes):
        out['checkpoint_outcomes']=kept
        out['initial_scope']='Current origin and prior observed gains only. Restore first. Other slots remain in checkpoint_groups.'


def _current_only(out):
    # A standalone first turn must carry its own authoritative hypothesis.
    # Leave legacy and independent starts intact when no mandate was signed.
    plan=out.get('experiment_strategy')
    if not isinstance(plan,dict) or not plan.get('decision_sha'):
        return
    _origin_examples(out,plan)
    if out.get('lessons'):
        out['lessons']=_lessons(out['lessons'],plan)
    if out.get('relevant_experience'):
        out['relevant_experience']=_research(out['relevant_experience'])
    hist=out.get('history')
    if hist:
        out['history']=[_history(r) for r in hist]
    live=out.get('strategy_review')
    if isinstance(live,dict) and live.get('required'):
        live=dict(live)
        if live.get('hypothesis'):
            live['hypothesis']={k:v for k,v in live['hypothesis'].items() if v!=plan.get(k)}
            if not live['hypothesis']:
                live.pop('hypothesis')
        if hist and isinstance(hist[-1],dict):
            for field,key in [('prior_test','physical_test'),('prior_result','goal_evidence')]:
                if live.get(field) and live[field]==hist[-1].get(key):
                    live.pop(field)
        out['strategy_review']=live


def render(packet):
    """Render a disposable view. The actor checks the intact packet on each retry."""
    out=dict(packet)
    for key in ('strategy_review','lift_options','paired_feed'):
        if key in out:
            out[key]=_brief(out[key])
    for section,key in (('branch_review','instructions'),('restore_test','instructions'),
                        ('restore_comparison','guide'),('relevant_experience','scope')):
        block=out.get(section)
        if isinstance(block,dict) and key in block:
            if section=='restore_comparison' and not (out.get('axis_audit') or {}).get('guide'):
                continue
            out[section]=dict(block,**{key:_brief(block[key])})
    if out.get('relevant_experience'):
        out['relevant_experience']=_examples(out['relevant_experience'],out.get('lessons',[]))
    _prior_failures(out)
    _current_only(out)
    if isinstance(out.get('experiment'),str):
        history,mark,mission=out['experiment'].partition('\nUltra A/B ')
        if mark:
            out['experiment']=_brief(history)+mark+mission
    for key in ('prior_observations','checkpoint_outcomes'):
        if key in out:
            out[key]=_table(out[key])
    memory=out.get('memory')
    if memory and 'changes' in memory:
        out['memory']=dict(memory,changes=_table(memory['changes']))
    # Put identical assignment/instruction text before changing sensors. Retries keep
    # the same order and all error/initial_proposal fields. No cache hit is assumed.
    stable=('lane','job','route','path','experiment','lessons','strategy_review','slot_format')
    return compact({**{k:out[k] for k in stable if k in out},**out})

# Only known blocks are shortened. Manual rates, translation authority, active
# experiment instructions and every unrecognized section pass through verbatim.
_STATIC={
    # Legacy ACT asks for another adviser, overridden by the sole-operator AB rules.
    '07912839b636c8a8df31':
    'left_state/right_state held needs fresh views of this hem under AND over the wrist '
    'through actual opposite motion and settling, or sustained support farther up that arm. '
    'Unknown, loss or conflict cancels confirmation. bilateral_now requires both held together. '
    'Name what to preserve in protect. Reassess any current_supervision for this boundary only. '
    'Change a failed motion. Use request_review=false.',
    '50a1d78a98af51929a87':
    'Keep both grips on the same lower hem. Enter one hand first, preferably wearer left if '
    'comparable. Shift toward it, never lock the midpoint. Create a local opening by differential '
    'height, pitch or roll and slack. If both yellow bands are above, correct height, offset and '
    'fold. Trace blue, gap, tool and cloth in two views. Tip bands relative to fingertips in W '
    'are noisy. Carry underside under and past fingers, upper fabric over, follow hand axis and '
    'lift gently around wrist. Keep slack while bringing opposite lip under second hand. On '
    'slip clear evidence, recover from retained side. Advance past wrists together only.',
    '8084c9378961685f0cff':
    'Before elbows or release independently verify BOTH wrists in two views, above and below, '
    'through gentle opposite jaw motion and settling. Identify wearer sides by geometry, either '
    'tool may map to left. Historical 5–10 mm inward and 0.5 s retention are not targets. Do '
    'not perturb a good pose for numbers. Depth may be occluded. arms_bearing requires load '
    'past wrists without intended grip. Save useful stable states and intermediate openings, '
    'before risk and each release/regrasp. Preserve in-run progress.',
    '009b9dbbe7d2b9379124':
    'Compare intent to actual response. Preserve narrow but improving gaps. Change '
    'geometry, view or workload on stalls. close_run only for verified final posture, unsafe '
    'or irrecoverable state, or a more informative specific earlier branch. No closure by '
    'time, score, count or indecision. Missing action pauses for correction.',
    '1188c6b3dd9e47293dfb':
    'Sole Ultra operator, request_review=false. Use assigned live helper through pickup, carry '
    'and local approach while safe and effective. Never replay actions. Start restores from '
    'actual views. Track same cloth. Protect gains and settling. Visible hand, jaw travel, '
    'time or old tests cannot confirm capture. Current assignment overrides history. '
    'Compare last_confirmed_views, earlier_reference_images, parent if present, then image_steps. '
    'NOW last. Anatomical wearer sides. bilateral_now and settled_both require fresh multiview '
    'wrap of same hem on both wrists retained through real opposite jaw motion and settling. '
    'Explain left and right, check peeling, monitor continued support after arm transfer. '
    'Branch only after first observation: close_run=true, helper false, empty segments, '
    'selected_slot=offered local job@tick or reset. branch_reason names failed premise and '
    'earlier advantage; physical_test=new method, protect=gain, check=expected effect, '
    'abort_cue=falsifier. Otherwise selected_slot=none including terminal closure. Empty '
    'branch_reason if continuing. next_path late=compact turn then spread, early=S02, '
    'adapt=lane default plus free test. No duration, retry or hypothesis limits. Distinguish '
    'unapplied/interrupted from ineffective. Use changed_premise on revisit. Change cause '
    'or branch promptly on evidence of earlier advantage, before damage if no local recovery.',
}


def static_rules(rules):
    """Compact only the AB policy with its explicit sole-operator override."""
    if 'Use request_review=false.' not in rules:
        return rules
    result=[]
    for section in rules.split('\n\n'):
        brief=_STATIC.get(sha256(section.encode()).hexdigest()[:20])
        if brief is None:
            brief='\n'.join(_STATIC.get(sha256(line.encode()).hexdigest()[:20],line)
                            for line in section.split('\n'))
        result.append(brief)
    return '\n\n'.join(result)
