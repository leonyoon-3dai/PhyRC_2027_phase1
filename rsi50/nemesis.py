"""Private prospective tests. No access to the CP3 scorer from the live controller."""
from pathlib import Path
import time,traceback,os
from . import experience as exp
from .common import (BOOL,TEXT,STAGES,fields,enum,lines,sha,read,write,compact,astra)
from .layout import SERIES

VERSION='rear-v24'
FEEDBACK=('continuity-v14','strategy-v15','wrist-v16','efficiency-v17','origins-v18','bilateral-v19','transfer-v20','passage-v21','forearm-v22','upper-v23',VERSION)
SUPPORTED=('nemesis-v12','adaptive-v13',*FEEDBACK)
DOMAINS=('clearance','reachability','contact_friction','garment_geometry','visibility','replay_drift','controller')
TARGETS=['pickup','carry','opening','first_wrist','both_wrists','forearms','sleeves','neck','full_dress']
MODES=['adaptive','active_test','independent']
BRIEF=dict(type='string',maxLength=240)
RESEARCH=fields(
    assumptions=fields(**{x:fields(status=enum(['suspected','contradicted','unknown','intact','irrelevant']),
        trigger=BRIEF,code_evidence=BRIEF,prediction=BRIEF) for x in DOMAINS}),
    incident=BRIEF,primary=enum([*DOMAINS,'unresolved']),target_status=enum(['retained','failed','unknown']),
    actual_action=BOOL,cloth_response=BRIEF,before_after=BRIEF,trigger_observed=BOOL,
    prediction_result=enum(['supported','contradicted','untested']),test_evidence=BRIEF,
    distinct_mechanism=BOOL,mechanism_evidence=BRIEF,
    regression=enum(['lost','preserved','unclear','inapplicable']),regression_evidence=BRIEF,
    next_mode=enum(MODES),next_target=enum(TARGETS),expected_trigger=BRIEF,
    prediction=BRIEF,disproof=BRIEF,value=BRIEF)
REVIEW_RULES="""
Use research for a physical audit. Assess all seven assumptions. For relevant assumptions state the
observable trigger, specific code/guard evidence and falsifiable prediction. Use empty strings for
irrelevant items. Mark unsupported details unknown. A constant in the code does not mean it fired.
Compare the last useful frame, onset and aftermath. Distinguish rejected, interrupted, actually
executed, actual robot travel, actual cloth effect, retention and next-stage transfer. A surface
sample does not identify a material point. Report the outcome of the previously registered prediction
separately. Never infer causality or solvability from one failure. The legacy counterexample field
means an adverse observation only. Mark target_status for the registered TARGET. Failed requires an
applied attempt with actual response and a clear mechanical failure, not a user stop, untested state,
drift, occlusion, guard or unfinished attempt. Retained needs multiview proof through settling.
Independently check prior skills from pickup and compact rotation or S02 through opening, wrist
retention, sleeves, neck and final pose as applicable. Report specific regressions.
Propose the highest value test with observable expected_trigger, prediction, disproof and value.
Use adaptive to improve or continue, active_test to test the SAME frozen operator and memory in
a different eligible state likely to break a specific assumption, independent for a high-value
unresolved mechanical failure where a fresh operator should try to achieve the SAME target from
the SAME start without seeing the failed solution. Choose the same origin in selected_slot for
independent. Prefer sustained progress over verification work. No automatic repetitions. Keep any
productive live branch. Only claim distinct_mechanism if actual applied actions and effects differ
physically from the supplied baseline. Magnitude or elapsed time alone is insufficient. Give evidence.
"""
LIVE_RULES="""
Treat any old counterexample label as adverse observation only. Track the registered physical
prediction when provided. Report the distinguishing physical effect and falsifier with the next
action. Preserve useful techniques. Allow productive settling. Keep going beyond intermediate goals
toward complete simultaneous dressing. No time or attempt quota.
"""
BAD=(ValueError,TypeError,KeyError,OSError,AttributeError,IndexError)
def origin(src):
    if src and src.get('origin_label')==exp.cross_origin.A036_LABEL:
        if not exp.cross_origin.imported_source(src,'B'):
            raise ValueError('Invalid foreign assignment')
        return exp.cross_origin.A036_LABEL
    if src and src.get('parent_lane')=='A' and src.get('origin_label')=='A028@234':
        return src['origin_label']
    if src and src.get('origin_label')==exp.cross_origin.A029_LABEL:
        if not exp.cross_origin.imported_source(src,'B'):
            raise ValueError('Invalid foreign assignment')
        return exp.cross_origin.A029_LABEL
    return f"{src['id']}@{src['at']}" if src else 'reset'

def policy():
    return {p.name:sha(p) for p in Path(__file__).parent.glob('*.py')}

def protect(job):
    """Revalidate the previous sealed review and its experimental record before using it."""
    m=read(job/'launch.json')
    c=read(job/'closed.json')
    n=read(job/'nemesis.json')
    v=read(job/'verified.json')
    a=read(job/'ultra/accepted.json')
    if (m.get('revision') not in SUPPORTED or not c.get('release') or not v['closed_valid'] or not v['valid']
        or exp.dispute_step(job,m) is not None or any((job/f).exists() for f in
            ['interrupted.json','quarantine.json','error.json'])
        or not (m['run']==n['run']==v['run'] and c['trace']==v['trace']==n['trace']
                and c['nemesis']==sha(job/'nemesis.json') and c['review']==n['review']==a['sha']
                and c['review']==sha(job/'ultra'/a['attempt']/'response.json')
                and v['launch']==sha(job/'launch.json') and v['commands']==sha(job/'commands.jsonl')
                and v['decisions']==sha(job/'decisions.jsonl')
                and n['effects_sha']==sha(job/'physical-evidence.json')
                and n['state_sha']==sha(job/'initial-observation.json'))):
        raise ValueError('Unverified research origin')
    if m.get('revision') in FEEDBACK:
        for f in ('guided.jsonl','continuity.jsonl'):
            if v.get('control_logs',{}).get(f)!=(sha(job/f) if (job/f).exists() else None):
                raise ValueError('Changed feedback evidence')
    if m.get('revision') in ('wrist-v16','efficiency-v17','origins-v18','bilateral-v19','transfer-v20','passage-v21','forearm-v22','upper-v23',VERSION) and n.get('transfer_sha'):
        if sha(job/'wrist-transfer.json') != n['transfer_sha']:
            raise ValueError('Changed wrist transfer observations')
    return m,n

def prepare(job,lane,src,scope,plan,lessons):
    """Register before simulation. Scorer and post-run comparisons never go into live prompts."""
    test=plan.get('test',{})
    default=dict(mode='adaptive',target='first_wrist' if lane=='A' else 'both_wrists')
    if test.get('target') not in TARGETS or test.get('mode') not in MODES:
        return default,lessons
    if test['mode']=='adaptive':
        return test,lessons
    try:
        parent=job.parent/f"{int(job.name)-1:06d}"
        prior,n=protect(parent)
        if (n['next_test']!=test or test['parent_run']!=prior['run'] or prior['lane']!=lane
            or prior['policy']!=policy() or prior['series']!=SERIES
            or [prior[x] for x in ('cp3','image','friction','seed')]!=scope
            or origin(src)!=test['slot'] or prior['operator']!='ultra'
            or prior['route']!=os.getenv('PHYRC_AB_ROUTE') or prior['model']!=astra.MODEL or prior['package']!=sha(Path(__file__).parents[1]/'READY')
            or prior['experience_sha']!=sha(parent/'experience.json')):
            raise ValueError('Test policy or provenance changed')
        pinned=read(parent/'experience.json')
        if pinned['sha']!=exp.digest(pinned['book']) or pinned['book']['scope']!=scope:
            raise ValueError('Frozen experience changed')
        if test['mode']=='independent':
            if (n['verdict']!='failure_observed' or origin(prior['source'])!=origin(src)
                or n['target']!=test['target'] or (src and prior['source']['digest']!=src['digest'])):
                raise ValueError('Changed validation origin')
            lessons=[]
        else:
            if not prior['source'] or origin(src)==origin(prior['source']):raise ValueError('No changed instance')
            lessons=prior['lessons']
        exp.store(job/'experience.json',pinned)
        return test,lessons
    except BAD as exc:
        write(job/'test-deferred.json',dict(reason=str(exc),requested=test))
        return default,lessons

def bind(actor,test):
    mode=test['mode']
    actor.wrist_mode=mode
    actor.rules+=LIVE_RULES
    if mode=='independent':
        actor.experience=None
        actor.lessons=[]
        actor.strategist.cases=[]
        actor.strategist.failures={}
        actor.strategist.archive={}
        actor.rules+='\nIndependent solver. Invent your own manipulation from current observations. Intermediate goal: '+test['target']+'. Continue once reached.\n'
    # Active tests keep the failed policy's instructions and memory unchanged.
    # The prediction and adversarial state selection are held by the reviewer only.

def points(decisions,incidents,n):
    """Ordered, bounded frame priorities for actual effects, not evenly spaced snapshots alone."""
    risky=[d['at'] for d in decisions if d.get('effect') in ('ineffective','slipped','blocked')
           or d.get('goal_delta') in ('regressed','stalled')]
    alerts=[e['at'] for e in incidents if e.get('event')]
    out=[]
    for t in (alerts[:1]+risky[:1]+alerts[-1:]+risky[-1:]):
        prev=max((d['at'] for d in decisions if d['at']<t),default=0)
        for k in (prev,t,min(n,t+1),max(0,t-1)):
            if k not in out:out.append(k)
    return out

def collect(job):
    from . import nemesis_state,nemesis_evidence
    state=nemesis_state.capture(job)
    write(job/'initial-observation.json',state)
    evidence=nemesis_evidence.collect(job)
    exp.store(job/'physical-evidence.json',evidence)
    return evidence['summary']

def refresh_costs(job):
    from . import nemesis_evidence
    record=nemesis_evidence.collect(job)
    v=read(job/'verified.json',{})
    exp.store(job/'model-costs.json',dict(updated=time.time(),calls=record['calls'],
        attempts=record.get('attempts',[]),timing=record.get('timing',{}),chapters=read(job/'chapters.json',[]),
        stage_effects=[{k:g.get(k) for k in ('from_step','at','stage','goal','effect','blocked')}
                       for g in lines(job/'goal.jsonl')],raw_points=v.get('raw_points'),
        success=v.get('success'),practice=bool(read(job/'launch.json').get('source')),
        demonstration=(job/'demonstration.json').is_file()))

def inputs(job,m):
    packet=dict(guided=[r for r in lines(job/'guided.jsonl') if r['event']=='observed'][-8:],preregistered=m['test'],origin=origin(m['source']),
                live_branch=read(job/'branch-intent.json',{}).get('selected_slot'),
                physical_summary=collect(job))
    if m.get('revision') in FEEDBACK:
        packet['timing_check']=('Separate productive motion, settling and repeated model waits by stage. '
            'Where evidence allows, propose the next complete goal and its interruption event. '
            'Never optimize for elapsed simulation or idle ticks in place of retained cloth advancement.')
    # Hash-checked source context. An expression is not evidence of a live trigger.
    packet['code_context_only']={}
    for name,terms in [('actor.py',['.049','.165','105,norm']),('hem_watch.py',['self.peak','peeling and']),
                       ('single_support.py',['side in sides','multi_view_evidence','wrist_at']),
                       ('restore_policy.py',["p['jaw_motion']","p['prior_mismatch']"])]:
        path=Path(__file__).with_name(name)
        if sha(path)==m['policy'].get(name):
            packet['code_context_only'][name]=[f"{i} {line.strip()}" for i,line in
                enumerate(path.read_text().splitlines(),1) if any(term in line for term in terms)]
    if m['test']['mode']=='independent':
        prior=job.parent/f"{m['id']-1:06d}"
        try:
            _,n=protect(prior)
            packet['baseline']=dict(audit=n['audit'],effects=read(prior/'physical-evidence.json')['summary'])
        except BAD:packet['baseline']='Unavailable. No paired credit.'
    return packet

def wrist_evidence(decisions,claims,start):
    """Track current certified support separately from transient intermediate gains."""
    active=set()
    by_step={}
    for e in claims:by_step.setdefault(e['at'],[]).append(e)
    milestones=[]
    current=set()
    for d in decisions:
        i=d['at']
        if i<=start:continue
        for e in by_step.get(i,[]):
            if e['verdict']=='confirmed':active.add(e['side'])
            else:active.discard(e['side'])
        active.intersection_update(h for h in ('left','right') if d.get(h+'_state')=='held')
        if d.get('effect')=='slipped':active.clear()
        current=set()
        if active:current.add('first_wrist')
        if len(active)==2 and d.get('bilateral_now') and d.get('settled_both'):
            current.add('both_wrists')
            if d.get('arms_bearing'):current.add('forearms')
        if current:milestones.append(dict(at=i,held=sorted(active),goals=sorted(current)))
    return current,milestones

def actions(job):
    return exp.digest([x['action'] for x in lines(job/'commands.jsonl') if x.get('action')
                       and any(any(row) for row in x['action'])])

def verdict(*,valid,restored,interrupted,success,failed,solver,comparison,distinct):
    if interrupted:return 'interrupted'
    if not valid:return 'unconfirmed'
    if not restored:return 'restore_unmatched'
    if solver:
        if not success or not distinct:return 'solvability_unconfirmed'
        if comparison.get('strict') and comparison.get('observed_match'):return 'validated_counterexample'
        if comparison.get('observed_match'):return 'observation_matched_success'
        return 'alternative_success_unmatched'
    if success:return 'retained_target'
    return 'failure_observed' if failed else 'unconfirmed'

def schedule(m,review,status,source,slots):
    a=review['research']
    t=dict(mode='adaptive',target=a['next_target'],trigger=a['expected_trigger'],prediction=a['prediction'],
           disproof=a['disproof'],value=a['value'],parent_run=m['run'],slot=origin(source))
    if source is None and 'post_wrap.py' in (m.get('policy') or {}):
        t['slot']='pending'
        return t
    if (status in ('interrupted','restore_unmatched','unconfirmed','solvability_unconfirmed')
        or m['test']['mode']=='independent' or not all(t[k].strip() for k in ('trigger','prediction','disproof','value'))):
        return t
    same=origin(m['source'])==origin(source)
    if (a['next_mode']=='independent' and status=='failure_observed' and same
        and review['selected_slot']==origin(source) and (not source or origin(source) in slots)):
        t.update(mode='independent',target=m['test']['target'])
    if (a['next_mode']=='active_test' and not same and m['source'] and source
        and source.get('id')!=m['id'] and review['selected_slot']==origin(source)
        and a['primary']!='unresolved' and origin(source) in slots):
        t.update(mode='active_test',target=m['test']['target'])
    return t

def adjudicate(job,m,review,v,slots,plan):
    from . import nemesis_state
    audit=review['research']
    test=m['test']
    solver=test['mode']=='independent'
    target=test['target']
    baseline_id=baseline_run=None
    comparison={}
    changed=False
    if solver:
        prior=job.parent/f"{m['id']-1:06d}"
        try:
            old,n=protect(prior)
            if (n['verdict']=='failure_observed' and n['next_test']==test and n['target']==target
                and m['experience_sha']==old['experience_sha'] and m['package']==old['package']
                and old['run']==test['parent_run'] and not m['lessons']):
                first=read(prior/'initial-observation.json')
                comparison=nemesis_state.compare(first,read(job/'initial-observation.json'))
                baseline_id=f"{old['lane']}{old['id']:03d}"
                baseline_run=old['run']
                changed=actions(prior)!=actions(job)
        except BAD:
            comparison=dict(strict=False,reason='Baseline no longer eligible.')
    probe=read(job/'probe.json',{})
    original=not m['source'] or ((job/'restored.json').is_file() and probe.get('basis')=='original'
                                and not probe.get('original_mismatch'))
    decisions=lines(job/'decisions.jsonl')
    evidence=read(job/'physical-evidence.json')
    intervals=evidence['events']
    real=[e for e in intervals if e.get('nonzero_steps') and any(e.get('path_mm',[]))
          and not e['blocked'] and e['at']>=probe.get('observed_at',0)]
    claims=lines(job/'single-support.jsonl')
    current,milestones=wrist_evidence(decisions,claims,probe.get('observed_at',0))
    retained=target in current
    if target=='full_dress':retained=(job/'demonstration.json').is_file()
    awards={x['item'] for x in v['awards'] if x['step']>probe.get('observed_at',0) and x['points']>0}
    if target=='pickup':retained='pickup' in awards
    if target=='sleeves':retained={'first_sleeve','second_sleeve'}<=awards
    if target in ('opening','carry'):
        # Strong downstream confirmation, avoiding credit for a widened jaw span alone.
        retained=bool(current)
    if target=='neck':retained=bool(v['success'] and review['terminal_dressed'])
    valid=bool(v['closed_valid'] and review['reviewable'] and evidence['trace'].get('usable')
               and exp.dispute_step(job,m) is None)
    applied=bool(real and audit['actual_action'] and audit['cloth_response'].strip())
    failed=applied and audit['trigger_observed'] and audit['target_status']=='failed' and not retained and any(
        e['goal'] in ('regressed','stalled') or e['effect'] in ('ineffective','slipped') for e in real)
    success=bool(applied and retained and audit['target_status']=='retained'
                 and audit['regression'] in ('preserved','inapplicable'))
    distinct=bool(changed and audit['distinct_mechanism'] and audit['mechanism_evidence'].strip()
                  and comparison.get('context_match') and comparison.get('distinct_runs'))
    status=verdict(valid=valid,restored=original,
        interrupted=(job/'interrupted.json').exists() or not decisions or not decisions[-1].get('close_run'),
        success=success,failed=failed,solver=solver,comparison=comparison,distinct=distinct)
    test_next=schedule(m,review,status,plan.get('source'),slots)
    if test_next['mode']!='adaptive':
        # Route and base controller are pinned even for independently generated actions.
        plan['path']=m['path'] if m['source'] else ('late' if m['route']=='compact' else 'early')
    else:
        plan['lessons'].insert(0,dict(registered_test={k:test_next[k] for k in
            ('target','trigger','prediction','disproof')},prior_outcome=status,
            test_result=audit['prediction_result'],effect=audit['test_evidence'],
            regression=audit['regression'],protect=review['retain'],
            guidance='Prospective test only. Verify conditions after restore, protect existing gains.'))
    plan['test']=test_next
    entry=dict(run=m['run'],trace=v['trace'],review=read(job/'ultra/accepted.json')['sha'],
        baseline_id=baseline_id,baseline_run=baseline_run,verdict=status,comparison=comparison,
        registered=test,mode=test['mode'],target=target,applied=applied,retained=retained,
        milestones=milestones,prior_skills=audit['regression'],audit=audit,next_test=test_next,
        state_sha=sha(job/'initial-observation.json'),effects_sha=sha(job/'physical-evidence.json'))
    if m.get('revision')==VERSION and review.get('wrist_finding'):
        entry['transfer_sha']=sha(job/'wrist-transfer.json')
    write(job/'nemesis.json',entry)
    return plan

def finish_costs(job):
    try:refresh_costs(job)
    except Exception:
        traceback.print_exc()
        write(job/'cost-error.json',dict(at=time.time(),error=traceback.format_exc()))
