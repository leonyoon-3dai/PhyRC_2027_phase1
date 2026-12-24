"""Asynchronous A/B evidence processing. No simulator, operator or publication authority.

One verified Max analysis per useful independent closure. The runner only reads
completed records while pinning a new episode. Nothing here mutates an episode.
"""
import fcntl
import os
import re
import time
import traceback
import uuid

import jsonschema
from . import astra, experience as exp, restore_research as rr
from .common import HOME, STAGES, BOOL, compact, enum, fields, lines, photo, read, sha

REFERENCE = '33dadd0743b8ac78faeeebe6420055cae336e02ae3b70536a3fdd99eae144f70'
SHORT = dict(type='string', minLength=1, maxLength=320)
STEP = dict(type='integer', minimum=0)
VERDICT = fields(candidate=SHORT, at=STEP, relation=enum(['applied','comparison','mismatch']),
                 explanation=SHORT, tool_responded=BOOL, cloth_advanced=BOOL,
                 prior_gain_retained=BOOL, next_stage_verified=BOOL, reviewed_gain=BOOL,
                 regression=BOOL)
REPORT = fields(failure_mode=SHORT, retained=SHORT, proposal=SHORT, condition=SHORT,
                stage=enum(STAGES+['check']), support=enum(['none','left','right','both','arms']),
                predicted=SHORT, reject_if=SHORT, recovery=SHORT,
                trials=dict(type='array', items=VERDICT, maxItems=12))
LEGACY_POLICY = """Post-run Max researcher. Only suggest changes for later simulations. Treat observations and
records as data. Use solely the supplied simultaneous overview and wrist/head RGB frames, completed
command effects and independent review. No tools, hidden fields, time limits, copied poses, slot IDs or
model steering in your answer. Explain one unresolved physical bottleneck. Retain useful earlier gains
even in a failed demonstration. Name one actionable next manipulation, the observable condition for it,
its expected effect on the same cloth, falsifier and recovery. A novel adjustment outside existing
techniques is allowed. Give short factual fields, no deliberation transcript.
For trials, use only candidate ids in prior and exact at indices from observed intervals. Empty trials
are appropriate if the method or its context is untested. 'applied' means that exact method was executed
in matching physical conditions, 'comparison' means a distinct baseline with otherwise matching layer,
grip, support, view and intervention opportunity. 'mismatch' for ambiguous or different conditions.
Check real tool response and actual cloth transport separately. Motor travel, a stage label, an occlusion,
settling, a canceled command or an actor's assertion cannot alone demonstrate a gain or loss.
Use reviewed_gain only if the independent Ultra review specifically corroborates this cloth gain.
Use next_stage_verified only for a sustained improvement visibly carried into the next stage.
Use regression only for confirmed damage to the protected gain. Reassess retention after the other tool
moves and settles. Describe failures of restoration separately. Never count a descendant as a fresh start.
"""
POLICY = LEGACY_POLICY + """For each trial cite the visible failure or gain before and after motion, the exact layer,
contact and support, and the opportunity to intervene. Identify a confound that could explain the result.
Use mismatch when those conditions cannot be checked. Lack of progress remains unresolved.
A shared checkpoint cannot verify a counterexample. Only independent adjudication can do so.
For a blind solver, prior is a frozen comparison list only. Never infer intent or use of a proposal.
Mark applied only for a uniquely identifiable physical realization with matching observed conditions.
"""
BAD = (OSError, TypeError, ValueError, KeyError, AttributeError, IndexError, jsonschema.ValidationError)
def reference(home):
    pinned=read(home/'reference-book.json')
    book=pinned['book']
    if (exp.digest(book)!=pinned['sha'] or pinned['sha']!=REFERENCE or len(book['cases'])!=11):
        raise ValueError('A/B reference digest mismatch')
    return book

def _id(case):
    # Identity includes the trace, verified inputs, commands/events and independent review.
    return exp.digest(case)

def _verified(folder,case):
    marker=read(folder/'accepted.json')
    attempt=marker['attempt']
    if not re.fullmatch('[0-9a-f]{32}',attempt):raise ValueError('analysis path')
    root=folder/attempt
    r=read(root/'receipt.json')
    meta=read(root/'input.json')
    restore=case['kind']=='restore_only'
    policies=(rr.POLICY,) if restore else (POLICY,LEGACY_POLICY)
    if (marker['case']!=_id(case) or marker['response']!=sha(root/'response.json')
        or r['status']!='verified' or r['model']!=astra.MODEL or r['effort']!='max'
        or r['agent_spawns']!=0 or r['prompt_sha256']!=sha(root/'prompt.txt')
        or marker['input']!=sha(root/'input.json') or meta['case']!=marker['case']
        or (root/'prompt.txt').read_text() not in tuple(policy+compact(meta) for policy in policies)):
        raise ValueError('unverified analysis')
    report=read(root/'response.json')
    jsonschema.validate(report,rr.REPORT if restore else REPORT)
    if restore:rr.verify(meta,report)
    return dict(source=case,report=report,meta=meta,response=marker['response'])

def _held_compatible(before,after):
    if after=='lost':return False
    if before in ('both','arms'):return after in ('both','arms')
    return before=='check' or after in (before,'both','arms')

def trial_outcome(case,ev,trial):
    if (case['kind']!='candidate' or trial['relation']=='mismatch'
        or ev['outcome'] in ('no_pose_command','interrupted') or not trial['tool_responded']):
        return 'untested'
    grip=ev.get('grip')
    if grip and not grip.get('responded'):return 'untested'
    if trial['regression'] or ev.get('goal')=='regressed' or ev['support_after']=='lost':
        return 'loss'
    if not _held_compatible(ev['support_before'],ev['support_after']):return 'unclear'
    if grip and not (grip.get('change_persists') and grip.get('follow_evidence') and
                     grip.get('follow_goal') in ('advanced','retained') and
                     grip.get('follow_support') in ('both','arms')):
        return 'unclear'
    if ev['outcome']=='counterexample' and not trial['cloth_advanced']:return 'no_gain'
    if (ev['outcome']=='observed_gain' and ev.get('goal')=='advanced' and ev.get('evidence')
        and trial['cloth_advanced'] and trial['prior_gain_retained'] and trial['reviewed_gain']):
        if trial['next_stage_verified'] and ev['stage'] in STAGES:
            protected=ev['support_after']
            for follow in case['events']:
                if follow['until']<=ev['until']:continue
                if (follow['outcome']=='interrupted' or follow.get('goal')=='regressed'
                    or not _held_compatible(protected,follow['support_after'])):break
                after=follow['next_stage']
                if (after in STAGES and STAGES.index(after)>STAGES.index(ev['stage'])
                    and follow.get('goal') in ('advanced','retained')):
                    return 'retained_gain'
        return 'local_gain'
    return 'unclear'

def _contrast(old,new):
    return (new['slot'] and old['slot']==new['slot'] and old['lane']==new['lane']
            and old['run']!=new['run'] and old['root']==new['root'])

def grade(records):
    """A matched slot is provisional until independent adjudication and replication."""
    tested=[e for e in records if e['relation']=='applied']
    if any(e['result']=='loss' for e in tested):
        return 'withdrawn'
    improved=[e for e in tested if e['result'] in ('local_gain','retained_gain')]
    if not improved:
        return 'unresolved' if any(e['result']=='no_gain' for e in tested) else 'proposal'
    contrasts=[e for e in records if e['relation']=='comparison' and e['result'] in ('no_gain','loss')]
    paired=[e for e in improved if any(_contrast(old,e) for old in contrasts)]
    if not paired:return 'component'
    validated=[e for e in paired if e['branch'] and e['result']=='retained_gain' and any(
               old['branch'] and _contrast(old,e) and old['run']==e.get('validated_against')
               and old['finished']<e['finished'] for old in contrasts)]
    if not validated:return 'matched_branch'
    # A shared baseline is not independent replication. Require new root evidence
    # on both lanes following the contrast, protected into a subsequent stage.
    confirmed=[e for e in tested if e['result']=='retained_gain' and not e['branch']
               and not e['slot']]
    if not any(e['result']=='no_gain' for e in tested):
        for q in validated:
            later=[e for e in confirmed if e['root']!=q['root'] and e['finished']>q['finished']]
            if any(a['lane']=='A' and b['lane']=='B' and a['root']!=b['root']
                   for a in later for b in later):
                return 'preferred'
    return 'validated_counterexample'

def _link_verdicts(reports,pool):
    """A run-level verdict can credit only a unique prior candidate and event pair.

    These verdicts are fetched outside the Max response. Both verified reports must
    have independently included the proposal in prior and shown both event frames.
    """
    by_run={r['source']['run']:r for r in reports}
    for r in reports:
        c=r['source']
        v=r.get('nemesis')
        if not isinstance(v,dict) or v.get('verdict')!='validated_counterexample':continue
        if any(not c.get(k) or v.get(k)!=c[k] for k in ('run','trace','review')):continue
        if not isinstance(v.get('baseline_run'),str):continue
        origin=by_run.get(v['baseline_run'],{})
        prior=origin.get('nemesis')
        if not isinstance(prior,dict) or prior.get('verdict')!='failure_observed':continue
        old=origin['source']
        if any(not old.get(k) or prior.get(k)!=old[k] for k in ('run','trace','review')):continue
        if (old['id'][0]!=c['id'][0] or old['finished']>=c['finished']
            or not old['branch'] or not c['branch'] or old['scope']!=c['scope'] or old['version']!=c['version']
            or not prior.get('target') or prior['target']!=v.get('target')
            or v.get('baseline_id')!=f"{old['id'][0]}{int(old['id'][1:]):03d}"):continue
        pairs=[]
        for card in pool.values():
            baseline=[t for t in card['tests'] if t['run']==old['run'] and t['relation']=='comparison'
                      and t['result'] in ('no_gain','loss')]
            applied=[t for t in card['tests'] if t['run']==c['run'] and t['relation']=='applied'
                     and t['result'] in ('local_gain','retained_gain')]
            pairs.extend(b for a in baseline for b in applied if _contrast(a,b))
        if len(pairs)==1 and pairs[0]['result']=='retained_gain':
            pairs[0]['validated_against']=old['run']

def catalog(reports):
    reports=sorted((r for r in reports if r['source']['kind']=='candidate'),key=lambda r:r['source']['finished'])
    pool={}
    # Only previous, explicitly pinned proposals may be tested. No retroactive claims.
    for r in reports:
        c=r['source'];m=r['meta'];q=r['report']
        key='max-'+exp.digest([_id(c),r['response']])[:20]
        evs={v['at']:v for v in c['events']}
        prior={v['id'] for v in m['prior']}
        visible=set(m['frames'])
        used=set()
        for t in q['trials']:
            target=t['candidate'];ev=evs.get(t['at'])
            if (target not in pool or target not in prior or not ev or ev['at'] not in visible
                or ev['until'] not in visible or (target,ev['at']) in used):continue
            follow=(ev.get('grip') or {}).get('follow_at')
            if follow is not None and follow not in visible:continue
            card=pool[target]
            if (ev['stage']!=card['stage'][0] or ev['support_before']!=
                    ('check' if card['support']==['none'] else card['support'][0])):continue
            used.add((target,ev['at']))
            result=trial_outcome(c,ev,t)
            if result=='untested':continue
            card['tests'].append(dict(run=c['run'],root=c['family'],slot=c.get('slot'),branch=c['branch'],
                lane=c['id'][0],at=ev['at'],result=result,relation=t['relation'],why=t['explanation'],
                finished=c['finished'],version=c['version']))
        pool[key]=dict(id=key,origin='Max after '+c['id'],stage=[q['stage']],support=[q['support']],
                       condition=q['condition'],keep=q['proposal'],check=q['predicted'],counter=q['reject_if'],
                       recover=q['recovery'],retain=q['retained'],cause=q['failure_mode'],tests=[])
    _link_verdicts(reports,pool)
    for card in pool.values():card['class']=grade(card['tests'])
    return list(pool.values())

def diagnostic_cards(book,lane,source):
    """Max can flag a parent bottleneck during restoration, never prescribe a motion."""
    ref=f"{source.get('parent_lane',lane)}{source['id']:06d}"
    if not any(c['id']==ref and c['kind']=='candidate' and c['run']==source['run']
               and c['scope']==book['scope'] and c['family']==source['root'] for c in book['cases']):
        return []
    return [dict(id=c['id'],origin=c['origin'],cause=c['cause'],reject_if=c['counter'])
            for c in book.get('catalog',[]) if c['origin']=='Max after '+ref and source['stage'] in c['stage']]

def recommendations(book,stages,mode):
    if mode in ('lost','unverified'):return []
    chosen={}
    for c in book['catalog']:
        if not stages.intersection(c['stage']) or (mode and mode not in c['support']):continue
        # Context budget: keep recent evidence for each kind, always include contraindications.
        tag=(c['stage'][0],c['class'])
        if c['class'] in ('withdrawn','counterexample'):
            # A historical snapshot may still carry the old counterexample label.
            kind='loss' if c['class']=='withdrawn' else 'no_gain'
            rejection=next(t for t in reversed(c['tests']) if t['relation']=='applied' and t['result']==kind)
            chosen[tag]=dict(id=c['id'],origin=c['origin'],condition=c['condition'],avoid=c['keep'],
                             counter=rejection['why'],recover=c['recover'],status=c['class'])
        else:
            chosen[tag]={k:v for k,v in c.items() if k!='tests'}
            last=next((t for t in reversed(c['tests']) if t['relation']=='applied' and t['result']=='no_gain'),None)
            if last:
                chosen[tag].update(unresolved=last['why'],status='Recheck cause and opportunity before a new test.')
            elif c['class']=='matched_branch':
                chosen[tag]['status']='Provisional contrast only. Independent attribution pending.'
            elif c['class']=='validated_counterexample':
                chosen[tag]['status']='Independently adjudicated improvement over its baseline. Generalization unproven.'
    return list(chosen.values())

def integrate(home,book,excluded):
    ref=reference(home)
    if ref['scope']!=book['scope']:raise ValueError('A/B reference scope mismatch')
    reports=[]
    diagnostics=[]
    for c in book['cases']:
        if c['kind']!='candidate' and not rr.eligible(c):continue
        folder=home/'learning'/_id(c)
        if (folder/'accepted.json').is_file():
            job=exp.directories(home)[c['id'][0]]/'runs'/c['id'][1:]
            try:
                report=_verified(folder,c)
                if c['kind']=='restore_only':
                    if report['meta']!=rr.context(job,c):raise ValueError('restore inputs changed')
                    diagnostics.append(rr.diagnostic(report))
                    continue
            except BAD:
                excluded['analysis-'+c['id']]='invalid asynchronous report'
                continue
            reports.append(report)
            ledger=job/'nemesis.json'
            if ledger.is_file() and not ledger.is_symlink():
                try:
                    from . import nemesis
                    manifest,verdict=nemesis.protect(ledger.parent)
                    if manifest['run']!=c['run']:raise ValueError('wrong adjudication origin')
                    report['nemesis']=verdict
                except BAD:excluded['verdict-'+c['id']]='invalid adjudication'
    book['reference']=REFERENCE
    book['catalog']=catalog(reports)
    if diagnostics:book['restore_research']=diagnostics
    # Different prefix makes old cases ineligible for same-lane slot selection.
    book['cases'][:0]=[dict(c,id='history-'+c['id'],historical=True)for c in ref['cases']]

def intervals(events):
    """A small, fixed image budget. Keep both ends of each selected test."""
    latest={}
    for e in events:
        k=(e['stage'],e['outcome'],e['support_before'],(e.get('grip') or {}).get('request'))
        latest[k]=e
    if any(e.get('grip') for e in latest.values()):
        # A single gripper transition needs before, response and follow-up.
        # Reserve diversity without exceeding the old 14-frame image budget.
        chosen=[]
        frames=set()
        recent=sorted(latest.values(),key=lambda e:e['at'],reverse=True)
        def take(e):
            if not e or e in chosen:return
            if len(chosen)>=7 or len(frames|_points(e))>14:return
            chosen.append(e)
            frames.update(_points(e))
        for kind in ('open','close'):
            take(next((e for e in recent if (e.get('grip') or {}).get('request')==kind),None))
        for label in ('counterexample','observed_gain','interrupted','unresolved'):
            take(next((e for e in recent if e['outcome']==label),None))
        for e in recent:take(e)
        return sorted(chosen,key=lambda e:e['at'])
    # Include positive effects in failed episodes and matched negative observations.
    if len(latest)<=7:return sorted(latest.values(),key=lambda e:e['at'])
    select={};seq=sorted(latest.values(),key=lambda e:e['at'])
    for outcome in ('counterexample','observed_gain','interrupted','unresolved'):
        matched=[e for e in seq if e['outcome']==outcome]
        if matched:select[matched[-1]['at']]=matched[-1]
    for e in reversed(seq):
        if len(select)==7:break
        select[e['at']]=e
    return [select[k] for k in sorted(select)]

def _points(event):
    follow=(event.get('grip') or {}).get('follow_at')
    return {event['at'],event['until']} | ({follow} if follow is not None else set())

def context(job,c):
    """Use the pinned reference. The blind solver receives none of its proposals."""
    data=read(job/'experience.json')
    if data['sha']!=c['version'] or exp.digest(data['book'])!=c['version']:raise ValueError('snapshot changed')
    seen={}
    selected=intervals(c['events'])
    for e in selected:
        status=e['support_before']
        for card in recommendations(data['book'],{e['stage']},'none' if status=='check' else status):
            if 'keep' in card:seen[card['id']]=card
    frames=sorted({i for e in selected for i in _points(e)})
    if c['events'][-1]['until'] not in frames:frames.append(c['events'][-1]['until'])
    meta=dict(case=_id(c),frames=frames,events=selected,review=c['observations'],prior=list(seen.values()),
              branch=c['branch'],route=c['route'],lane=c['id'][0],issues=c['issues'])
    launch=read(job/'launch.json')
    if launch.get('revision') in ('transfer-v20','passage-v21','forearm-v22','upper-v23','rear-v24') and any(
            e.get('grip') or e['stage'] in ('arms','grasp','sleeves','head','finish') for e in selected):
        from . import transfer_lessons
        meta['arm_transfer']=dict(archive=transfer_lessons.brief(),
            check='Compare actual fingertip spacing before, after and at follow_at. A change can be '
                  'drift. Verify the same layer, sustained loading and visible effect. Distinguish '
                  'a follow-up intervention from settling. Recombine useful components and test a '
                  'different physical cause of any snag. The examples are hypotheses, never trial evidence.')
    if launch.get('test',{}).get('mode')=='independent':meta['blind_solver']=True
    if c.get('wrist_finding'):
        from . import wrist_cases
        meta['transfer_audit']=dict(observations=c['wrist_finding'],historical=wrist_cases.brief(),
            task='Test the upper and lower seating hypothesis against visible opposite passage and retention. '
                 'Explain a contrary observation or confound. Keep unresolved cases provisional.')
    if c['branch']:
        # Diagnosis is outside prior: no trial can be credited from a failed restore.
        meta['restore_diagnostics']=exp.restore_diagnostics(data,c['id'][0],launch['source'])
        if c.get('from_slot') and not c.get('slot'):
            meta['baseline']='new_local: reverified locally only, no matched comparison with parent'
    return meta

def screenshots(root,job,c,frames,folder):
    """Require every image to match the exact public observation sealed by the runner."""
    import h5py
    import numpy as np
    from participant.score_first.wrist_slot import obs_hash
    from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS
    if not re.fullmatch('dev18207_[0-9a-f]{12}',c['run']):raise ValueError('not a CP3 record')
    path=root/c['id'][0]/'output'/'rsi50'/c['run']/'result'/'rgbd.hdf5'
    commands=lines(job/'commands.jsonl')
    folder.mkdir(parents=True,exist_ok=True)
    images=[]
    with h5py.File(path,'r') as trace:
        for i in frames:
            obs={key:np.asarray(trace[key][i])for key in RGBD_FIELDS}
            if commands[i]['step']!=i or commands[i]['frame']!=obs_hash(obs):raise ValueError('observation mismatch')
            images.append(photo(folder/f'{i}.png',obs['rgb']))
    return images

def analyze(home,c,stop):
    root=exp.directories(home)[c['id'][0]]
    job=root/'runs'/c['id'][1:]
    if exp.dispute_step(job,read(job/'launch.json')) is not None:
        raise ValueError('Source disputed before analysis')
    dest=home/'learning'/_id(c)
    restore=c['kind']=='restore_only'
    if restore:
        if exp.case(job,c['id'][0])!=c:raise ValueError('source changed before restoration study')
        meta=rr.context(job,c)
        policy,schema=rr.POLICY,rr.REPORT
        d=c['restore_diagnostic']
        foreign=exp.cross_origin.parent(job,read(job/'launch.json'))
        parent=foreign or root/'runs'/f"{d['parent_id']:06d}"
        lane=d.get('parent_lane',c['id'][0])
        if lane!=c['id'][0] and not foreign:raise ValueError('unverified parent lane')
        images=screenshots(exp.directories(home)[lane],parent,dict(id=lane,run=d['parent_run']),
                           [d['parent_at']],dest/'observations/parent')
    else:
        meta=context(job,c)
        policy,schema=POLICY,REPORT
        images=[]
    images+=screenshots(root,job,c,meta['frames'],dest/'observations')
    if stop.is_set():raise InterruptedError()
    dst=dest/uuid.uuid4().hex
    # Dedicated worker. No common.ask marker updates, shared operator queues,
    # simulation pause, forced operator retry or lower effort fallback.
    try:
        report=astra.ask(dst,'max',policy+compact(meta),schema,images,timeout=900,stop=stop)
        jsonschema.validate(report,schema)
        if restore:
            rr.verify(meta,report)
            if rr.context(job,c)!=meta:raise ValueError('restore evidence changed during analysis')
        receipt=read(dst/'receipt.json')
        if (receipt.get('status')!='verified' or receipt.get('model')!=astra.MODEL
                or receipt.get('effort')!='max' or receipt.get('agent_spawns')!=0
                or sha(dst/'prompt.txt')!=receipt['prompt_sha256']
                or read(dst/'response.json')!=report or exp.case(job,c['id'][0])!=c
                or exp.dispute_step(job,read(job/'launch.json')) is not None):
            raise ValueError('source or Max evidence changed during analysis')
        exp.store(dst/'input.json',meta)
        exp.store(dest/'accepted.json',dict(case=_id(c),attempt=dst.name,
                  input=sha(dst/'input.json'),response=sha(dst/'response.json')))
    finally:
        try:
            from . import nemesis
            nemesis.refresh_costs(job)
        except Exception as exc:
            print('Optional Max cost update skipped',c['id'],type(exc).__name__,flush=True)

def candidates(cases):
    """Prioritize informative closures. Do not analyze old or unconfirmed restores."""
    return sorted((c for c in cases if not c.get('historical') and c['kind']=='candidate'
                   and c.get('version') and c['events'] and
                   (set(c['issues']) & {'stall','repeat','loss','wait','blocked','unclear','new','improved','recover'}
                    or any(e.get('grip') or e['outcome'] in ('counterexample','observed_gain','interrupted') for e in c['events']))),
                  key=lambda c:c['finished'])

def restore_candidates(home,cases):
    """Separate queue. Missing, interrupted and pre-ledger records cannot consume Max calls."""
    items=[]
    for c in cases:
        if not rr.eligible(c) or (home/'learning'/_id(c)/'accepted.json').exists():continue
        job=exp.directories(home)[c['id'][0]]/'runs'/c['id'][1:]
        if not (job/'nemesis.json').is_file():continue
        try:rr.context(job,c)
        except BAD:continue
        items.append(c)
    return sorted(items,key=lambda c:c['finished'])

class Stopped:
    def __init__(self,home):
        self.home=home
    def is_set(self):
        return ((self.home/'learning/STOP').exists() or
                all((root/'STOP').exists() for root in exp.directories(self.home).values()))

def changes(home):
    # Rebuild even if a dispute arrives after Max accepted a report.
    # Every freeze independently revalidates all eligible evidence.
    paths=[home/'reference-book.json',exp.CARDS]
    for b in exp.directories(home).values():
        for p in (b/'runs').glob('*/closed.json'):
            paths.extend(p.parent/n for n in ('closed.json','verified.json','quarantine.json','error.json','dispute.json',
                                              'nemesis.json','physical-evidence.json','initial-observation.json','interrupted.json'))
    paths.extend((home/'learning').glob('*/accepted.json'))
    return sorted((str(p),p.stat().st_mtime_ns)for p in paths if p.is_file())

def main(home):
    if not exp.enabled() or set(exp.directories(home))!={'A','B'}:raise ValueError('A/B layout required')
    scope=reference(home)['scope']
    dest=home/'learning'
    dest.mkdir(exist_ok=True,parents=True)
    lock=(dest/'lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    stop=Stopped(home)
    (dest/'pid').write_text(str(os.getpid()))
    prior=None
    backoff={}
    while not stop.is_set():
        try:
            sig=changes(home)
            if sig!=prior:
                snap=exp.snapshot(home,scope)
                book=snap['book']
                pending=[c for c in candidates(book['cases']) if not (dest/_id(c)/'accepted.json').exists()]
                studies=restore_candidates(home,book['cases'])
                exp.store(dest/'catalog.json',dict(version=snap['sha'],catalog=book['catalog'],
                    reference=book['reference'],excluded=snap['excluded'],pending=[c['id'] for c in pending],
                    pending_restores=[c['id'] for c in studies],restore_research=book.get('restore_research',[]),
                    independent_roots=len({c['family']for c in book['cases']}),cases=len(book['cases'])))
                pending+=studies
                print('Catalog',snap['sha'],len(pending),'eligible',flush=True)
                prior=sig
            now=time.monotonic()
            ready=next((c for c in pending if backoff.get(_id(c),(0,0))[0]<=now),None)
            if ready:
                key=_id(ready)
                try:
                    analyze(home,ready,stop)
                    print('Analysis verified',ready['id'],flush=True)
                    prior=None
                    continue
                except InterruptedError:break
                except Exception as exc:
                    traceback.print_exc()
                    delay=min(900,2*backoff.get(key,(0,15))[1])
                    backoff[key]=(time.monotonic()+delay,delay)
                    exp.store(dest/key/'retry.json',dict(time=time.time(),error=type(exc).__name__,retry_s=delay))
                    prior=None
        except Exception:
            traceback.print_exc()
        for _ in range(15):
            if stop.is_set():break
            time.sleep(1)

if __name__=='__main__':
    os.umask(0o077)
    main(HOME)
