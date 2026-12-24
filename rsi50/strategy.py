"""Plan 09. Independent live review from observation, with deferred validated branching."""
from collections import defaultdict
import os
from .common import TEXT,add,compact,enum,fields,lines,read,sha,write
from . import intervention,astra,branch_review,post_wrap
from .layout import SERIES

def enabled():
    return os.environ.get('PHYRC_STRATEGY')=='09'

OUTCOMES=('advanced','retained','settling','unclear','stalled','regressed')
def schema(base):
    return fields(**base['properties'],goal_delta=enum(list(OUTCOMES)),goal_evidence=TEXT,
                  physical_test=TEXT,decision_source=enum(['new','operator','prior_record','ultra','mixed']))

def mandate(base):
    return fields(**base['properties'],direction=enum(['continue','change','branch']),
                  goal_delta=enum(list(OUTCOMES)),goal_evidence=TEXT,challenged_assumption=TEXT,
                  untried_method=TEXT,why_here_or_branch=TEXT,selected_slot=TEXT,
                  next_path=enum(['late','early','adapt']),source=enum(['new','operator','prior_record','mixed']))

MAX_RULES="""
Report goal_delta on the last applied motion using goal_evidence about the actual garment.
Measure the next physical milestone: secure both layers, clear approach, passage of a lip,
retained enclosure, load transfer, separate cuffs, head clearance, neckline and front V.
Use advanced only for observable progress toward that milestone, not motor travel, a label
or the survival of an old gain alone. Record productive settling separately. Use physical_test
to name the next falsifiable manipulation in free text. decision_source identifies the source
of that test. Identify inherited operator suggestions honestly. A strategy direction of change
calls for a different physical intervention. If unsafe, propose observation, recovery or a
reasoned alternative instead. Keep safety and live verification. Do not set a time budget.
"""
ULTRA_RULES="""
You are the independent in-episode strategist. Decide from fresh evidence BEFORE seeing the
next Max action. Compare the protected gain, current bottleneck, actual changes of the SAME
cloth in different views over the route, ineffective mechanisms and earlier checkpoints.
Audit the premise shared by prior operators and controllers. A jaw displacement, sensor flicker,
larger gap, continued grasp, or preserved first wrist alone may leave the next goal unchanged.
Compare against real examples and counterexamples and name a physically untried intervention
in free text. Use whatever approach the evidence supports. The axes are hints, never a menu.
For an underpass ask if lifting itself could initiate curl. For retained support distinguish
preserving the enclosure from immobilizing a jaw. For later stages consider load, tool access,
regrasp site, cloth linkage and separate exits. Verify the actual effect and its falsifier.
Choose direction continue while the goal advances, a useful response settles, or a new view
can resolve ambiguity. Choose change to test a different cause here. For both use selected_slot
'none'. If an earlier state enables a materially better experiment than continuing, choose
branch and a specific available local id@tick or reset. This ends the current episode, saves
its final observation, and schedules the selected experiment after validation. No consent
from Max is required. Explain why the useful gain is preserved or worth recovering,
the unsupported assumption, next physical method, observation to disprove it and why the
selected point is better. Do not abandon a productive approach for elapsed time, attempts,
uncertainty or a score. Do not branch from initial inspection alone. Retention never transfers.
next_path late means parallel turn then spread, early means moving-center S02 on eligible resets,
adapt is free-form. source reports whether the next test was newly proposed, operator-provided,
informed by prior records or mixed. No private reasoning. Use short fields.
"""

class Branch(Exception):
    """An accepted Ultra decision ends only this episode, before another action."""

def needs_review(history,packet):
    if not history:return None
    last=history[-1]
    if last.get('goal_delta') in ('stalled','regressed'):
        return 'review unresolved dressing goal against retained gains'
    move=packet.get('executed_motion',{})
    if move.get('blocked'):return 'prior motion was blocked, inspect model of clearance'
    if not move.get('same_scope'):return None
    axes=move.get('last_sent',[])
    if not axes:return None
    if any(r.get('sent')==axes and r.get('effect') in intervention.ERRORS
           for r in move.get('recent',[])):
        return 'previously ineffective mechanism proposed again, compare actual result'
    return None

def proposal_review(d,packet):
    # Escalate disagreement with apparent motor progress even if Max never requests review.
    if d['close_run']:return 'Max proposes closure, compare current options and saved states'
    if d['goal_delta'] in ('stalled','regressed') or d['effect'] in intervention.ERRORS:
        return 'audit the unresolved physical goal and alternate strategies'
    if d['restore_action'] in ('different','failed'):return 'restore differs, compare origins'
    if d['goal_delta'] in ('retained','unclear') and d['effect'] not in ('initial','waiting'):
        return 'movement or preservation alone, check next garment milestone'
    if d['goal_delta']=='advanced' and not d['goal_evidence'].strip():
        return 'apparent gain without garment evidence'
    return None

def lane_keys(manifest,slots,after=0,before=None):
    """Identity and scope only. No solver state, actor inputs or scorer output."""
    out={}
    for s in slots:
        if (s.get('id')!=manifest['id'] or s.get('run')!=manifest['run'] or
            type(s.get('at')) is not int or s['at']<after or (before is not None and s['at']>=before)
            or not s.get('frame') or not s.get('digest')):continue
        out[f"{manifest['id']}@{s['at']}"]=s
    return out

def prior_slots(folder,lane,pinned):
    # Use only same-lane, reviewed, scope-matched records in the episode snapshot.
    from . import a_revision
    out={}
    for c in pinned['book']['cases']:
        if c['kind']!='candidate' or c['id'][0]!=lane:continue
        path=folder.parent/c['id'][1:]
        m=read(path/'launch.json',{})
        if a_revision.restricted(path,m):continue
        if (m.get('lane')!=lane or m.get('run')!=c['run']
            or not (path/'closed.json').is_file()):continue
        out.update(lane_keys(m,read(path/'checkpoints.json',[]),c['eligible_after'] or 0))
    # A001 is excluded as a learning case. Its independently approved pre-contact
    # slots may still be offered with no inherited wrist support.
    if lane=='A' and folder.name!='000001':
        current=read(folder/'launch.json',{})
        if (current.get('lane')==lane and
                a_revision.scope(current)==pinned['book'].get('scope')):
            out.update(a_revision.approved(folder.parent/'000001',lane,current.get('series'),
                                           a_revision.scope(current)))
    return out

def menu(slots):
    # Group every eligible tick by stage and observed support. Keep the complete local
    # map for validation even if the model's input has to be compressed.
    groups=defaultdict(list)
    for key,s in slots.items():
        groups[(s['id'],s['stage'],s.get('support') or 'unverified')].append(s['at'])
    runs=[]
    for (job,stage,support),ticks in groups.items():
        runs.append(dict(job=job,stage=stage,support=support,ticks=sorted(ticks)))
    if len(compact(runs))>28000:
        # Keep different groups and their earliest and latest opportunities.
        runs=[dict(r,ticks=[r['ticks'][0],r['ticks'][-1]])for r in runs]
        while len(compact(runs))>28000:runs=runs[1:]
    return runs

def offered(rows):
    return {f"{r['job']}@{i}" for r in rows for i in r['ticks']}

def compact_history(entries):
    """Retain changes of goal, gains and distinct failures across the whole route."""
    latest={}
    first={}
    for x in entries:
        key=(x['stage'],x['support'],x['goal'])
        first.setdefault(key,x)
        latest[key]=x
    return sorted({x['at']:x for x in [*first.values(),*latest.values(),*entries[-4:]]}.values(),
                  key=lambda x:x['at'])[-28:]

def strategy_error(d,allowed,can_close):
    if d['direction']!='branch':return
    if not can_close:return 'Initial observation cannot trigger a branch.'
    if d['selected_slot']!='reset' and d['selected_slot'] not in allowed:
        return 'Branch checkpoint not offered in this lane.'
    if any(not d[k].strip() for k in ('why_here_or_branch','challenged_assumption','alternative',
                 'goal_evidence','expected','abort_cue','retain','untried_method')):
        return 'Missing evidence, preservation plan, distinct test or falsifier.'

def applied_summary(folder):
    records=lines(folder/'strategy.jsonl')
    results=lines(folder/'goal.jsonl')
    return dict(reviews=len(records),changes=sum(r['direction']=='change' for r in records),
                branch_requests=sum(r['direction']=='branch' for r in records),
                source_reports=[dict(at=r['at'],source=r['source'],direction=r['direction'])
                                for r in records if r['direction']!='continue'],
                evidence=compact_history(results))

class Strategist:
    def __init__(self,folder,lane):
        self.folder=folder
        self.lane=lane
        self.manifest=None
        self.archive={}
        self.cases=[]
        self.failures={}
        self.first_test=""
        self.timeline=[]
        self.previous=None
        self.last_verdict=None
        self.by_scope={}
        self.visible={}
        self.reviewed_signal=None

    def bind(self,manifest,pinned):
        self.manifest=manifest
        self.archive=prior_slots(self.folder,self.lane,pinned)
        if post_wrap.enabled(manifest):
            self.archive=post_wrap.filter_slots(self.folder,self.archive)
        if manifest.get('series')==SERIES:
            self.failures=branch_review.failures(pinned['book']['cases'],self.lane,self.archive)
        self.cases=[c for c in pinned['book']['cases'] if c['kind']=='candidate'
                    and c['id'][0]==self.lane and c.get('events')]
        self.origin=dict(operator_informed_wrist_policy=manifest.get('plan')=='08',
                         assigned_by_operator=any('operator_update' in x or 'objective' in x
                         for x in manifest['lessons'] if isinstance(x,dict)),
                         inherited_operator_cards=[x['id'] for x in pinned['book'].get('cards',[])
                            if 'HITL' in x.get('origin','').upper()],
                         inherited_branch=next((x['approved_branch'] for x in manifest['lessons']
                            if isinstance(x,dict) and 'approved_branch' in x),None))
        write(self.folder/'attribution.json',dict(**self.origin,
              note='Live strategy and actor sources are self-reports. Prior HITL may inform every run.'))

    def available(self,i):
        slots=dict(self.archive)
        if not self.manifest:return slots
        probe=read(self.folder/'probe.json',{})
        if self.manifest['source'] and not probe:return slots
        local=lane_keys(self.manifest,read(self.folder/'checkpoints.json',[]),
                        probe.get('observed_at',0),i)
        if post_wrap.enabled(self.manifest):
            local=post_wrap.filter_slots(self.folder,local)
        slots.update(local)
        return slots

    def outcome(self,i,d,move,observer):
        if self.previous:
            earlier=self.previous
            item=dict(at=i,from_step=earlier['at'],stage=earlier['stage'],support=earlier['support'],
                      goal=d['goal_delta'],evidence=d['goal_evidence'][:240],test=earlier['test'][:180],
                      source=earlier['source'],actuation=move['last_sent'],together=move['simultaneous'],
                      measured=move['actual'].get('jaws_W_mm'),blocked=bool(move['blocked']),
                      ultra_review_at=earlier['advice'],observer=observer,effect=d.get('effect'))
            if earlier.get('mechanism'):
                item['mechanism']=earlier['mechanism'][:150]
            self.timeline.append(item)
            add(self.folder/'goal.jsonl',item)
            scope=(item['stage'],item['support'])
            self.by_scope.setdefault(scope,set()).update(move['last_sent'])

    def observe(self,i,d,packet):
        self.outcome(i,d,packet['executed_motion'],'ultra' if (self.manifest or {}).get('series')==SERIES else 'max')
        if not self.first_test and d.get('physical_test'):
            self.first_test=d['physical_test'][:190]
        self.previous=dict(at=i,restore_action=d.get('restore_action'),restore_check=d.get('restore_check',''),
                 mechanism=d.get('new_mechanism',''),stage=packet['stage'],support=packet['memory'].get('held_at_last_decision') or 'check',
                 source=d['decision_source'],test=d['physical_test'],
                 advice=self.last_verdict['at'] if self.last_verdict and self.last_verdict['at']==i else None)

    def audit(self,packet,history):
        # An occluded lip provides no negative evidence. Keep the earlier visible sample
        # only as a comparison, never as present enclosure or a permission to lift.
        scope=(packet['stage'],packet['memory'].get('held_at_last_decision'))
        last=self.visible.setdefault(scope,{})
        packet['earlier_visible_lips']=dict(last)
        entry=packet.get('entrance',{})
        for side,row in entry.get('current',{}).items():
            if row:last[side]=dict(row,at=packet['step'])
        signal=contradiction(packet)
        urgent=needs_review(history,packet)
        marker=(scope,signal)
        # An identical already-reviewed opportunity alone needn't interrupt progress.
        # Failures, a new signal or a disputed proposal can still re-open review.
        seen=marker==self.reviewed_signal
        self.reviewed_signal=marker
        return urgent or (None if seen else signal)

    def comparisons(self,stage):
        return branch_review.comparisons(self.cases,self.offered,stage)

    def context(self,i,packet,shots,reason):
        self.options=self.available(i)
        slots=menu(self.options)
        self.offered=offered(slots)
        # Do not expose a pending Max answer, operator orders, previous advice or score.
        keys=['step','lane','path','stage','actual','closed','image_steps','entrance',
              'guard_conflict','earlier_visible_lips','last_motion','multi_view_evidence','executed_motion','first_wrist_controller']
        view={k:packet[k]for k in keys if k in packet}
        mem=packet['memory']
        refs=packet.get('relevant_experience',{})
        if 'initial_proposal' in packet:reason='Independent review of this observation and viable alternatives.'
        view.update(question=reason,checkpoint_outcomes=self.comparisons(packet['stage']),retention={k:mem.get(k) for k in
            ('held_at_last_decision','tip_bands','restore_checked','changes','near_cloth')},
            prior_observations=compact_history(self.timeline),prior_test=self.previous and
                {k:self.previous[k]for k in ['at','stage','test','support']},
            prior_skills=refs.get('cards',[]),historical_examples=refs.get('observed_examples',[])[-8:],
            checkpoint_groups=slots,slot_format='job@tick from groups, local lane only. Current run provisional.',
            job=self.manifest and self.manifest['id'],can_branch=bool(i and self.previous and self.manifest),
            routes=[dict(stage=k[0],support=k[1],sent=sorted(v))for k,v in self.by_scope.items()])
        if (self.manifest or {}).get('series')==SERIES:
            focus=packet
            # The first local stage is 'check'. Retrieve comparable geometry from
            # the saved task without treating the parent's support as current.
            if packet['stage']=='check' and self.manifest.get('source'):
                phase=self.manifest['source'].get('stage') or 'check'
                focus=dict(packet,stage=phase)
                view['checkpoint_outcomes']=self.comparisons(phase)
            view['branch_review']=branch_review.packet(self,focus)
        anchors=[]
        images=[]
        for x in compact_history(self.timeline):
            if x['goal'] not in ('advanced','regressed','stalled') or x['at'] in packet['image_steps']:continue
            key=(x['stage'],x['goal'])
            anchors=[p for p in anchors if p[0]!=key]+[(key,x['at'])]
        for side,row in packet.get('earlier_visible_lips',{}).items():
            if row['at'] not in packet['image_steps']:
                anchors.append((('lip',side),row['at']))
        for _,k in anchors[-4:]:
            f=self.folder/f'now-{k}.png'
            if f not in images and len(shots)+len(images)<16 and f.is_file() and not f.is_symlink():images.append(f)
        images.sort(key=lambda p:int(p.stem[4:]))
        view['earlier_reference_images']=[int(p.stem[4:])for p in images]
        view['restored_parent_images']=len(shots)-len(packet['image_steps'])
        # Factual summaries are bounded. Retain current telemetry and the comparison.
        if len(compact(view).encode())>210000:
            view.pop('historical_examples',None)
            view['prior_observations']=view['prior_observations'][-6:]
        return view,images+shots

    def decide(self,i,advice,folder,view):
        reason=strategy_error(advice,self.offered,view['can_branch'])
        row=dict(at=i,folder=folder,**advice)
        if reason:row['rejected']=reason
        self.last_verdict=row
        add(self.folder/'strategy.jsonl',row)
        if reason:return reason
        if advice['direction']=='branch':
            self.outcome(i,advice,view['executed_motion'],'ultra')
            key=advice['selected_slot']
            s=self.options.get(key)
            write(self.folder/'branch-intent.json',dict(lane=self.lane,run=self.manifest['run'],at=i,
                folder=folder,selected_slot=key,digest=s and s['digest'],frame=s and s['frame']))
            raise Branch

def contradiction(packet):
    """Review a mechanical blind spot even if the actor reported local progress."""
    move=packet['executed_motion']
    if not move.get('same_scope') or not move['last_sent']:return
    ctx=packet.get('entrance',{})
    if ctx.get('wider_but_worse_direction'):return 'increasing gap despite worsening direction'
    stage=packet['stage']
    held=packet['memory'].get('held_at_last_decision')
    if stage not in ('enter','wrists'):return
    missing=move['not_commanded_here']
    lifts={'left':'R0.lift+','right':'R1.lift+'}
    if held in lifts and ('joint motion' in missing or lifts[held] in missing):
        return 'assess support-side follow and retention independently of free-jaw travel'
    for side,row in ctx.get('current',{}).items():
        earlier=ctx.get('prior',{}).get(side) or packet.get('earlier_visible_lips',{}).get(side,{})
        if not row.get('below') or not earlier.get('below'):continue
        if lifts.get(side) in missing:
            return 'verify low passage, test whether withholding upward motion prevents curl'
        if (side not in ctx.get('prior',{}) or
            (row.get('high_mm') is not None and earlier.get('high_mm') is not None
             and row['high_mm']<=earlier['high_mm'])):
            return 'lip still below on reinspection, verify actual curl even if an upward command was sent'

def change_error(d,resolved,observation,verdict):
    if not verdict or verdict['direction']!='change' or d['close_run']:return
    if d.get('changed_premise','').strip():return
    if d['use_pickup_transport']:
        if d.get('settle_steps'):return
        if not d.get('lift_probe'):
            return 'Ultra requests a change. Explain new physical evidence for continuing the helper, or change the approach.'
        sent=intervention.signature([intervention.lift_action()])
    else:sent=intervention.signature(seg['robots'] for seg in resolved)
    if sent and sent==observation.get('last_sent'):
        return 'Match the new intervention to a different physical mechanism or explain the changed premise.'

def verified_choice(job,launch,end,slots,review,valid_restore,verified):
    """Read a branch only from an authenticated, terminal in-run Ultra receipt."""
    if launch.get('strategy')!='09' or not (job/'branch-intent.json').exists():return None
    intent=read(job/'branch-intent.json')
    ab=launch.get('series')==SERIES
    if ab:from . import ab_operator
    decisions=lines(job/('decisions.jsonl' if ab else 'consult.jsonl'))
    if not decisions:return None
    raw=decisions[-1]
    if ab and not raw.get('close_run'):return None
    advice=dict(ab_operator.advice(raw),at=raw['at'],folder=raw['folder']) if ab else raw
    same=(intent.get('lane')==launch['lane'] and intent.get('run')==launch['run']==end['run']
          and intent.get('at')==end['step']==advice['at'] and end['step']>0
          and intent.get('folder')==advice['folder'] and advice.get('direction')=='branch'
          and advice.get('selected_slot')==intent.get('selected_slot'))
    if not (same and review['reviewable'] and verified['closed_valid'] and verified['valid']):return None
    # A branch has to preserve its terminal boundary even when choosing a reset.
    terminal=slots.get(f"{launch['id']}@{end['step']}")
    if post_wrap.enabled(launch):
        if intent['selected_slot']=='reset':return None
        # Loss at closure is a valid reason to return to a different, earlier
        # pair. Authenticate the terminal save without offering it as a source.
        if not terminal:
            terminal=next((s for s in read(job/'checkpoints.json',[]) if s['at']==end['step']
                           and s['id']==launch['id'] and s.get('digest')),None)
    tail=lines(job/'commands.jsonl')[-1:]
    if (not terminal or not tail or terminal['run']!=launch['run'] or not tail[0]['save']
        or tail[0]['action'] is not None or tail[0]['step']!=end['step']
        or terminal['frame']!=tail[0]['frame']):return None
    import json,re
    if not re.fullmatch(r'[0-9]+-[a-f0-9]+',advice['folder']):return None
    decision=job/('operator' if ab else 'consult')/advice['folder']
    receipt=read(decision/'accepted.json',{})
    if receipt.get('effort')!='ultra' or not re.fullmatch('[a-f0-9]+',receipt.get('attempt','')):return None
    d=decision/receipt['attempt']
    if sha(d/'response.json')!=receipt['sha']:return None
    answer=read(d/'response.json')
    skip={'folder','at','elapsed'} if ab else {'folder','at','reason'}
    if answer!={k:v for k,v in raw.items() if k not in skip}:return None
    if ab:answer=ab_operator.advice(answer)
    logged=read(d/'receipt.json')
    if (logged['status']!='verified' or logged['effort']!='ultra' or logged['model']!=astra.MODEL
        or logged['agent_spawns']!=0 or sha(d/'prompt.txt')!=logged['prompt_sha256']):return None
    prompt=(d/'prompt.txt').read_text()
    marker=ab_operator.MARKER if ab else '\nSTRATEGY_INPUT\n'
    if marker not in prompt:return None
    payload=json.loads(prompt.split(marker,1)[1])
    if (payload['lane']!=launch['lane'] or payload['job']!=launch['id'] or payload['step']!=end['step']
        or strategy_error(answer,offered(payload['checkpoint_groups']),payload['can_branch'])):return None
    if ab and branch_review.check(raw,payload):return None
    key=intent['selected_slot']
    if key!='reset':
        from . import a_revision
        item=slots.get(key)
        if (not item or item['digest']!=intent['digest'] or item['frame']!=intent['frame']
            or f"{item['id']}@{item['at']}"!=key):return None
        if item['id']==launch['id']:
            if a_revision.restricted(job,launch):return None
            if item['at']>=end['step'] or item['run']!=launch['run']:return None
            if launch['source'] and (not valid_restore or item['at']<read(job/'probe.json')['observed_at']):return None
        else:
            parent=job.parent/f"{item['id']:06d}"
            old=read(parent/'launch.json',{})
            if old.get('lane')!=launch['lane'] or old.get('run')!=item['run']:return None
            if any(k in launch and old.get(k)!=launch[k] for k in ('cp3','image','friction','seed')):return None
            if item not in read(parent/'checkpoints.json',[]):return None
            if a_revision.restricted(parent,old):
                vetted=a_revision.approved(parent,launch['lane'],launch.get('series'),a_revision.scope(launch))
                if vetted.get(key)!=item:return None
            elif not eligible_parent(parent,launch,item):return None
    return dict(selected_slot=key,next_path=advice['next_path'],source=advice['source'],from_run=launch['run'],
        at=end['step'],retain=advice['retain'],next_test=advice['alternative'],falsifier=advice['abort_cue'],
        why=advice['why_here_or_branch'],expected=advice['expected'],evidence=receipt['sha'])

def eligible_parent(parent,launch,item):
    from .experience import case
    try:
        record=case(parent,launch['lane'])
        return (record['kind']=='candidate' and record['run']==item['run']
                and item['at']>=record['eligible_after']
                and record['scope']==[launch[k] for k in ('cp3','image','friction','seed')])
    except (KeyError,ValueError,TypeError,OSError,AttributeError):return False

def public_summary(job):
    data=applied_summary(job)
    data['source_reports']=data['source_reports'][-10:]
    return dict(data,origin=read(job/'attribution.json',{}),pending=read(job/'branch-intent.json',{}).get('selected_slot'),
                policy='Independently review the original run. A validated live Ultra branch has priority. '
                       'Select a safe alternative in case validation fails. Test autonomy from proposed, '
                       'actually executed and verified outcomes. Do not credit a suggested or inherited test as new.')
