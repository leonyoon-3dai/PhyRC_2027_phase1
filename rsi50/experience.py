"""Offline candidate index and episode snapshot. No actuation or score inputs."""
from pathlib import Path
import hashlib, json, os, re, tempfile
from .common import read, sha, STAGES, CHANGE
from .supervisor import support_result
from .layout import SERIES, directories
from . import cross_origin, grip_events

SCHEMA=1
CARDS=Path(__file__).with_name('skill_cards.json')
FIELDS=('matched_condition','retain','observed_progress','blocked_by','counterexample',
        'avoid_repeating','falsifier','next_experiment')
def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def store(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile('w',dir=path.parent,delete=False,encoding='utf-8') as f:
        json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name,path)

def enabled():
    return os.environ.get('PHYRC_ULTRA_AB')=='1'

def dispute_step(job,manifest):
    """First disputed boundary. A malformed A/B notice cannot authorize any slot."""
    path=job/'dispute.json'
    if manifest.get('series')!=SERIES:return None
    if path.is_symlink():return 0
    if not path.exists():return None
    try:
        notice=read(path)
        at=notice['from_step']
        if (notice['run']==manifest['run'] and type(at) is int and at>=0
                and isinstance(notice['reason'],str) and notice['reason'].strip()):
            return at
    except (OSError,ValueError,TypeError,KeyError):
        pass
    return 0

def events(job,v,source,r,*,manifest=None):
    """Candidate observations between accepted decisions. No self-certified successes."""
    seq=job/'decisions.jsonl'
    acts=job/'commands.jsonl'
    if sha(seq)!=v['decisions'] or sha(acts)!=v['commands']:raise ValueError('incomplete events')
    rows=[json.loads(z) for z in seq.read_bytes().splitlines()]
    # A failed or untested restoration teaches about recovery only.
    start=0
    if source:
        if r['restore_action_verified'] is not True or not (job/'restored.json').is_file():
            return None,[]
        record=read(job/'restored.json')
        probe=read(job/'probe.json')
        start=probe['observed_at']
        if not (record['run']==v['run'] and record['parent']==source['digest'] and start>probe['at']
                and any(d['at']==start and d['restore_action']=='worked' for d in rows)):
            raise ValueError('invalid restore evidence')
    # Keep old case digests stable for their signed asynchronous analyses.
    transfer = (manifest or {}).get('revision') in ('transfer-v20','passage-v21','forearm-v22','upper-v23','rear-v24')
    sent={}
    frames={}
    with acts.open() as f:
        for line in f:
            rec=json.loads(line)
            a=rec.get('action')
            sent[rec['step']]=(a is not None, bool(a and any(any(r[:8]) for r in a)),rec.get('flag')=='blocked',a)
            if transfer:frames[rec['step']]=rec.get('frame')
    items=[]
    for index,(a,b) in enumerate(zip(rows,rows[1:])):
        lo,hi=a['at'],b['at']
        if not start<=lo<hi<=v['steps'] or a.get('close_run'):continue
        block=[sent[i] for i in range(lo,hi)]
        if not all(x[0] for x in block):continue
        effect=b['effect']
        grip=follow=None
        if transfer and not any(x[1] or x[2] for x in block):
            if index+2<len(rows) and hi<rows[index+2]['at']<=v['steps']:
                candidate=rows[index+2]
                if all(sent[i][0] and not sent[i][2] for i in range(hi,candidate['at'])):
                    follow=candidate
            grip=grip_events.observe(job,manifest,frames,(x[3] for x in block),a,b,follow)
        outcome=('interrupted' if any(x[2] for x in block) else
                 'no_pose_command' if not grip and not any(x[1] for x in block) else
                 'counterexample' if effect in ('slipped','blocked','ineffective') else
                 'observed_gain' if effect in ('progress','recovered') else 'unresolved')
        # An operator's report of tool travel cannot override a blocked action,
        # lost support or a stalled cloth goal. Preserve both reports for audit.
        goal=b.get('goal_delta')
        if outcome not in ('interrupted','no_pose_command') and goal:
            if goal in ('regressed','stalled'):outcome='counterexample'
            elif outcome=='observed_gain' and goal!='advanced':outcome='unresolved'
        items.append(dict(at=lo,until=hi,stage=a['stage'],outcome=outcome,reported=effect,
                         intent=a['intent'],expected=a['check'],observed=b['change'],next_stage=b['stage'],
                         support_before=support_result(a,lo),support_after=support_result(b,hi)))
        if goal:
            items[-1].update(goal=goal,evidence=b.get('goal_evidence',''),
                             source=a.get('decision_source'),delegated=a.get('use_pickup_transport'))
        if grip:
            event=items[-1]
            event['grip']=grip
            if follow:
                grip['follow_support']=support_result(follow,follow['at'])
            event['outcome']=grip_events.assess(grip,event,grip.get('follow_support'))
    return start,items

def _restore_failure(job,m,r):
    """Negative evidence only. Bind the reviewed attempt to the exact parent slot."""
    from .intervention import signature
    s=m['source']
    if not (type(s['id']) is int and 0<s['id']<m['id'] and type(s['at']) is int):
        raise ValueError('invalid parent')
    foreign=cross_origin.parent(job,m)
    parent=foreign or job.parent/f"{s['id']:06d}"
    p=read(parent/'launch.json')
    v=read(parent/'verified.json')
    closed=read(parent/'closed.json')
    keys=('id','run','root','at','stage','frame','digest')
    if not (p['id']==s['id'] and p['run']==s['run']==v['run']
            and p['lane']==(s['parent_lane'] if foreign else m['lane'])
            and all(p[k]==m[k] for k in ('series','cp3','image','friction','seed'))
            and v['launch']==sha(parent/'launch.json') and v['valid'] is True
            and v['closed_valid'] is True and closed['release'] is True and v['trace']==closed['trace']
            and not (parent/'quarantine.json').exists()
            and any(all(x[k]==s[k] for k in keys) for x in read(parent/'checkpoints.json'))):
        raise ValueError('restore lineage')
    disputed=dispute_step(parent,p)
    if (disputed is not None and s['at']>=disputed) or (
            (parent/'error.json').exists() and disputed is None):
        raise ValueError('excluded parent')
    def clip(t):return ' '.join(t.split())[:280]
    info=dict(parent_id=s['id'],parent_run=s['run'],parent_at=s['at'],stage=s['stage'],
              from_slot=s['digest'],prior_condition=clip(r['matched_condition']),
              mismatch=clip(r.get('restore_evidence') or r['blocked_by']),
              avoid=clip(r['avoid_repeating']),reject_if=clip(r['falsifier']),
              counterexample=clip(r['counterexample']),first_axes=[],first_test='',first_effect='',first_at=None)
    if foreign:info['parent_lane']=s['parent_lane']
    decisions=[json.loads(z) for z in (job/'decisions.jsonl').read_bytes().splitlines()]
    sent={x['step']:x.get('action') for x in map(json.loads,(job/'commands.jsonl').read_bytes().splitlines())}
    for a,b in zip(decisions,decisions[1:]):
        axes=signature(sent[i] for i in range(a['at'],b['at']) if sent[i])
        if not axes:continue
        info.update(first_at=a['at'],first_axes=axes,first_test=clip(a.get('physical_test') or a['intent']),
                    first_effect=clip(b.get('restore_check') or b['change']))
        break
    return info

def case(job,lane):
    """Only post-run Ultra records with intact references. No scorer in the prompt."""
    if (job/'quarantine.json').exists() or (job/'error.json').exists():raise ValueError('quarantine')
    m=read(job/'launch.json');end=read(job/'end.json')
    cross_origin.parent(job,m)
    c=read(job/'closed.json');v=read(job/'verified.json')
    if not (m['lane']==lane and m['id']==int(job.name)==end['id']
            and m['run']==v['run']==end['run'] and m['friction']==.5
            and v['launch']==sha(job/'launch.json') and c['trace']==v['trace']
            and v['closed_valid'] is True and v['valid'] is True and c['release'] is True
            and v['steps']==end['step'] and end['stage'] in STAGES+['check']):
        raise ValueError('incomplete run')
    a=read(job/'ultra/accepted.json')
    if not re.fullmatch('[0-9a-f]+',a['attempt']):raise ValueError('invalid review path')
    review=job/'ultra'/a['attempt'];receipt=read(review/'receipt.json')
    if not (a['effort']==receipt['effort']=='ultra' and receipt['status']=='verified'
            and receipt['agent_spawns']==0 and receipt['model']=='gpt-6.3-astra'
            and c['review']==a['sha']==sha(review/'response.json')
            and receipt['prompt_sha256']==sha(review/'prompt.txt')):
        raise ValueError('review integrity')
    r=read(review/'response.json')
    if r['reviewable'] is not True or not all(isinstance(r[k],str) for k in FIELDS):
        raise ValueError('invalid observations')
    if not (m.get('path') in (None,'early','late') and r['change'] in CHANGE and c['change']==r['change'] and isinstance(c['finished'],(int,float))
            and isinstance(m['run'],str) and isinstance(end.get('support'),(str,type(None)))):
        raise ValueError('invalid classification')
    source=m.get('source')
    family=source['root'] if source else m['run']
    if not isinstance(family,str) or not family:raise ValueError('lineage required')
    start,observations=events(job,v,source,r,manifest=m)
    result=dict(id=lane+job.name,run=m['run'],family=family,review=a['sha'],
                stage=end['stage'],method=r['change'],route=m.get('path'),scope=[m['cp3'],m['image'],m['friction'],m['seed']],
                branch=bool(source),kind='candidate' if start is not None else 'restore_only',
                eligible_after=start,support=end.get('support'),finished=c['finished'],
                observations={k:r[k] for k in FIELDS},events=observations)

    # A signed A/B launch has one case digest, also for offline cost readers
    # without the asynchronous worker's environment.
    if (enabled() or m.get('series')==SERIES) and m.get('experience_sha'):
        if m['experience_sha']!=sha(job/'experience.json'):raise ValueError('episode version')
        pinned=read(job/'experience.json')
        if pinned['sha']!=digest(pinned['book']) or pinned['book']['scope']!=result['scope']:
            raise ValueError('pinned evidence')
        result.update(version=pinned['sha'],trace=v['trace'],slot=source and source['digest'],route=m.get('route',m.get('path')),
                      launch=v['launch'],issues=c.get('issues',[]))
        if source and m.get('series')==SERIES:
            if start is None:
                result.update(restore_diagnostic=_restore_failure(job,m,r),support=None,slot=None)
            elif read(job/'probe.json').get('baseline')=='new_local':
                # Recovering a usable local state cannot establish a matched parent baseline.
                result.update(slot=None,from_slot=source['digest'])
    if m.get('series')==SERIES and r.get('wrist_finding'):
        from .wrist_learning import attach_case
        attach_case(job,result,m,r)
    return result

def collect(home):
    items={}; rejected={}
    for lane,root in directories(home).items():
        for closed in sorted((root/'runs').glob('*/closed.json')):
            job=closed.parent
            if not job.name.isdigit():continue
            try:
                # A review can summarize later observations anywhere in its text.
                # Suppress the entire learning source, including any previous Max
                # analysis. This does not relax the original error checks in
                # case() or change checkpoint eligibility or public review.
                if dispute_step(job,read(job/'launch.json')) is not None:
                    rejected[lane+job.name]='disputed'
                    continue
                x=case(job,lane)
                if x['run'] in items:raise ValueError('duplicate run')
                items[x['run']]=x
            except (OSError,AttributeError,TypeError,KeyError,ValueError) as ex:
                rejected[lane+job.name]=type(ex).__name__
    return dict(schema=SCHEMA,cases=list(items.values()),excluded=rejected)

def snapshot(home,scope,cards=CARDS,*,initial=False):
    shared=enabled() and (home/'reference-book.json').is_file()
    source=dict(cases=[],excluded={}) if shared and initial else collect(home)
    curated=read(cards)
    if len(set(x['id'] for x in curated))!=len(curated):raise ValueError('duplicate card')
    book=dict(schema=SCHEMA,scope=scope,cards=curated,
              cases=[x for x in source['cases'] if x['scope']==scope])
    excluded=source['excluded']
    excluded.update({x['id']:'scope' for x in source['cases'] if x['scope']!=scope})
    if shared:
        from .ab_learning import integrate
        integrate(home,book,excluded)
    return dict(sha=digest(book),book=book,excluded=excluded)

def freeze(home,job,scope,cards=CARDS):
    """A started episode keeps its initial context. Fresh starts see later reviews."""
    dst=job/'experience.json'
    if dst.is_file():
        pinned=read(dst)
        if pinned['sha']!=digest(pinned['book']) or pinned['book']['scope']!=scope:raise ValueError('snapshot mismatch')
        return pinned
    pinned=snapshot(home,scope,cards,initial=job.name=='000001')
    store(dst,pinned)
    return pinned

def screen_legacy(lessons,pinned,lane):
    """Forward a verified local plan once. Peers enter through contextual retrieval.
    Operator interventions (a separate schema) remain intact.
    """
    out=[]
    fields=('retain','blocked_by','avoid_repeating','next_experiment','falsifier','counterexample','matched_condition')
    matched=False
    disputed=any(ref.startswith(lane) and reason=='disputed'
                 for ref,reason in pinned.get('excluded',{}).items())
    failed={x['run'] for x in pinned['book']['cases']
            if x['id'].startswith(lane) and x['kind']=='restore_only'}
    for d in lessons:
        if isinstance(d,dict) and 'approved_branch' in d:
            branch=d['approved_branch']
            if not isinstance(branch,dict) or disputed and not any(
                    x['id'].startswith(lane) and x['run']==branch.get('from_run')
                    for x in pinned['book']['cases']):
                continue
            if branch.get('from_run') in failed:
                hypothesis={k:branch[k] for k in ('selected_slot','next_test','falsifier','from_run','evidence')
                            if k in branch}
                hypothesis['status']='Untested hypothesis from failed restoration. Only consider after independent verification of fresh conditions and support.'
                out.append(dict(approved_branch=hypothesis))
                continue
        if not isinstance(d,dict) or not all(k in d for k in fields):
            out.append(d)
            continue
        if matched or 'context' in d:continue
        for x in pinned['book']['cases']:
            if x['id'][0]!=lane or x['kind']!='candidate' or d.get('stage')!=x['stage'] or d.get('method')!=x['method']:continue
            if all(d[k]==x['observations'][k] for k in fields):
                out.append(dict({k:d[k] for k in fields},ref=x['id'],stage=x['stage'],method=x['method'],
                            status='hypothesis; assess conditions and recheck support before use'))
                matched=True
                break
    return out

def restore_diagnostics(pinned,lane,source,stages=None):
    """Only compare this lane's matching source family and phase in the pinned scope."""
    if lane not in ('A','B') or not source or not all(source.get(k) for k in ('run','root','stage','digest','id')):
        return {}
    if stages is not None and not {source['stage'],'check'}.intersection(stages):return {}
    book=pinned['book']
    failures=[]
    research={(r['ref'],r['run'],r['review']):r for r in book.get('restore_research',[])}
    diagnostics=[]
    for x in sorted(book['cases'],key=lambda x:x['finished'],reverse=True):
        d=x.get('restore_diagnostic')
        if (not d or x['kind']!='restore_only' or x['scope']!=book['scope'] or x['id'][0]!=lane
                or x['family']!=source['root'] or d['stage']!=source['stage']):continue
        slot=(f"{d['parent_lane']}{d['parent_id']:03d}@{d['parent_at']}" if d.get('parent_lane') and d['parent_lane']!=lane
              else f"{d['parent_id']}@{d['parent_at']}")
        same=d['parent_run']==source['run'] and d['parent_id']==source['id']
        exact=same and d['parent_at']==source.get('at') and d['from_slot']==source['digest']
        if same and d['parent_at']==source.get('at') and not exact:continue
        match='same_slot' if exact else 'same_parent' if same else 'same_family'
        failures.append(dict(d,ref=x['id'],slot=slot,match=match))
        report=research.get((x['id'],x['run'],x['review']))
        if report:
            diagnostics.append(dict({k:v for k,v in report.items() if k not in ('response','run','review')},
                                    match=match))
    from .ab_learning import diagnostic_cards
    cards=diagnostic_cards(book,lane,source)
    if not failures and not cards:return {}
    rank={'same_slot':0,'same_parent':1,'same_family':2}
    return dict(source_failures=sorted(failures,key=lambda d:rank[d['match']])[:3],
                max_restore_research=sorted(diagnostics,key=lambda d:rank[d['match']])[:2],
                max_diagnostics=cards,checks=[
                    'Restoration discrepancies only. No inherited support, proven technique failure or success.',
                    'Max restoration studies are diagnostic only. Jaws W mm = [right, away, up] for R0 then R1. '
                    'Recheck live drift before considering compensation. Never copy offsets or assume a fixed bias.',
                    'Compare fresh folds, grip, real tool response and retention after settling. Check each prior condition.',
                    'Do not copy a probe. A repeated mismatch needs changed evidence or a distinct physical premise.'])

def retrieve(pinned,stage,support=None,restoring=False,uncertain=False,*,lane=None,source=None):
    """Adjacent memories can suggest investigations, never grant support or motion."""
    book=pinned['book']
    mode='unverified' if restoring or uncertain else support if support in ('left','right','both','arms','lost') else 'none'
    lookup=set((stage,))
    if mode in ('unverified','lost'):lookup.add('check')
    if stage=='wrists' and mode=='none':lookup.add('enter')
    selected=[x for x in book['cards'] if lookup.intersection(x['stage']) and mode in x['support']]
    # Keep independent conditions and contrary outcomes distinct. Full cases are pinned.
    groups={}
    effects={}
    transfers={}
    recheck=mode in ('unverified','lost')
    key=mode if mode!='none' else 'check'
    for x in sorted(book['cases'],key=lambda z:z['finished']):
        if x['kind']=='restore_only' or recheck:continue
        if x['stage'] in lookup and (x['support'] or 'check')==key:
            groups[x['stage'],x['method'],x['route'],x['id'][0]]=x
        for event in x['events']:
            if event['stage']!=stage or event['support_before']!=key:continue
            grip=event.get('grip')
            if grip and event['outcome']!='interrupted':
                # An opening and a reclosure may share stage and outcome.
                # Preserve both, including a command with no verified change.
                transfers[grip['request'],event['outcome']]=dict(
                    ref=x['id'],at=event['at'],until=event['until'],kind=event['outcome'],
                    intent=event['intent'][:120],reported=event['observed'][:160],grip=grip)
                continue
            if event['outcome'] not in ('observed_gain','counterexample'):continue
            effects[x['route'],x['id'][0],event['outcome'],event['support_after']]=dict(
                ref=x['id'],at=event['at'],kind=event['outcome'],after=event['support_after'],
                family=x['family'],route=x['route'],
                intent=event['intent'],effect=event['observed'])
    lessons=[]
    for x in groups.values():
        o=x['observations']
        lessons.append(dict(ref=x['id'],family=x['family'],route=x['route'],context=o['matched_condition'],keep=o['retain'],
                    counter=o['counterexample'],reject_if=o['falsifier'],proposed=o['next_experiment']))
    if 'catalog' in book:
        from .ab_learning import recommendations
        selected=selected+recommendations(book,lookup,mode)
    extra={}
    if transfers:
        extra['grip_examples']=list(transfers.values())
        extra['grip_scope']=('Spacing at start, end and optional next observation. Separation or closure alone '
                             'does not verify release, grasp or arm support. Recheck the same cloth after unloading.')
    return dict(version=pinned['sha'],status=mode,cards=selected,review_examples=lessons,observed_examples=list(effects.values()),**extra,
        restore_diagnostics=restore_diagnostics(pinned,lane,source,lookup) if recheck else {},
        scope=('Only preferred Max records passed matched-branch comparison and independent A/B reproduction. '
               'Other proposals and history-* records are scoped observations. Avoid revoked methods. '
               if 'catalog' in book else '')+'Reported observations and untested proposals. Recheck conditions and negatives. '
              'A command or ineffective result alone does not prove actual tool motion. Separate tool response, '
              'cloth response, retention and opportunity. No pose import, no inherited support or mandatory action.')

def discoveries(pinned):
    """Use newly observed transitions to locate candidates, not to claim new skills."""
    first={}
    proposals=[]
    for x in sorted(pinned['book']['cases'],key=lambda c:c['finished']):
        if x['kind']=='restore_only':continue
        o=x['observations']
        proposals.append(dict(ref=x['id'],family=x['family'],kind=x['kind'],condition=o['matched_condition'],
            retain=o['retain'],counter=o['counterexample'],test=o['next_experiment'],falsifier=o['falsifier']))
        for ev in x['events']:
            if ev.get('grip') and ev['outcome']!='observed_gain':continue
            before=(ev['stage'],ev['support_before'])
            after=(ev['next_stage'],ev['support_after'])
            if before==after or ev['outcome']=='interrupted':continue
            key=(before,after)
            if key not in first:
                first[key]=dict(before=list(before),after=list(after),first=x['id'],at=ev['until'],
                    roots=[],latest=x['id'],example=ev['observed'],kind='reported_transition')
            current=first[key]
            if x['family'] not in current['roots']:current['roots'].append(x['family'])
            current['latest']=x['id']
    return dict(version=pinned['sha'],transitions=list(first.values()),reviews=proposals)

def review_context(pinned,stages,*,lane=None,source=None):
    index={}
    for x in sorted(pinned['book']['cases'],key=lambda z:z['finished']):
        if x['kind']=='restore_only' or x['stage'] not in stages:continue
        o=x['observations']
        index[x['stage'],x['method'],x['route'],x['id'][0],x['kind'],x['support']]=dict(
            ref=x['id'],family=x['family'],kind=x['kind'],support=x['support'],condition=o['matched_condition'],
            counter=o['counterexample'],prediction=o['next_experiment'],reject_if=o['falsifier'])
    cards=[c for c in pinned['book']['cards'] if stages.intersection(c['stage'])]
    if 'catalog' in pinned['book'] and not source:
        from .ab_learning import recommendations
        cards+=recommendations(pinned['book'],stages,None)
    return dict(version=pinned['sha'],candidates=cards,
        restore_diagnostics=restore_diagnostics(pinned,lane,source,stages),
        prior_predictions=list(index.values()),
        context='Compare intended intervention with actual motion and prior predictions. Keep useful components. '
                'Separate no opportunity, failed actuation, no cloth motion, actual improvement and regression. '
                'Restore-only records describe restoration, never an intervention failure. '
                'Do not interpret repeated descendants of one root as independent resets.')
