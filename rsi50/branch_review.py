"""Use observed cloth changes and failed restorations in local Ultra decisions."""
import re
from collections import defaultdict

from .common import TEXT, BOOL, fields


def _cue(e):
    """Retrieval tags only. A word or a signed height cannot prove passage."""
    s = e.get('evidence','').lower()
    if e.get('support_before') != e.get('support_after'):
        return 'support changed'
    if 'blue' in s and ('above' in s or 'below' in s):
        # Distinguish the blue layer's own cue from the other edge.
        blue = s.split('blue',1)[1].split('yellow')[0]
        if 'above' in blue:
            return 'blue above'
        if 'below' in blue:
            return 'blue below'
    if 'below' in s and ('lip' in s or 'layers' in s):
        return 'low lip'
    if 'inboard' in s or 'outboard' in s:
        return 'lateral rim'
    if 'yellow' in s:
        return 'yellow cue only'
    return 'other'


def comparisons(cases, offered, stage):
    """Sample distinct interventions and changes of geometry, including unresolved ones.

    The incoming interval describes what was visible at the save. The outgoing one
    describes what happened *after* it. Neither certifies a future restore.
    """
    groups = defaultdict(list)
    for case in cases:
        job=int(case['id'][1:])
        incoming={e['until']:e for e in case['events']}
        for e in case['events']:
            key=f"{job}@{e['at']}"
            if e['stage']!=stage or key not in offered:
                continue
            prev=incoming.get(e['at'],{})
            before=e['support_before']
            switched=bool(prev and prev.get('support_before')!=before)
            cue=_cue(e)
            row=dict(key=key,until=e['until'],outcome=e['outcome'],before=before,
                     after=e['support_after'],at_save=prev.get('evidence','')[:180],
                     test=e.get('intent','')[:120],observed=e['observed'][:155],
                     cloth_effect=e.get('evidence','')[:195])
            # Keep early access, changed support and recovery after a failed attempt.
            # Avoid drowning a route in repeated reports of the same interval type.
            if switched:
                kind='support change'
            elif e['outcome']=='unresolved' and prev.get('outcome')=='counterexample':
                kind='after failure'
            else:
                kind=e['outcome']
            groups[(kind,cue,before,e['support_after'])].append(row)
    # Budget concerns only the prompt. All eligible slots remain selectable.
    ordered=sorted(groups,key=lambda g:(g[0] not in ('support change','after failure'),
                   g[1]=='other',g[0] in ('no_pose_command','unresolved')))
    result=[]
    for end in (0,-1):
        for group in ordered:
            row=groups[group][end]
            if row not in result:
                result.append(row)
                if len(result)==20:
                    return result
    return result


def failures(cases,lane,archive=None):
    """Keep adverse evidence separate from the set of eligible checkpoint origins."""
    result={}
    for c in sorted(cases,key=lambda c:c.get('finished',0)):
        if c.get('kind')!='restore_only' or not re.fullmatch(lane+r'\d+',c['id']):
            continue
        r=c.get('restore_diagnostic') or {}
        if type(r.get('parent_id')) is not int or type(r.get('parent_at')) is not int:
            continue
        key=f"{r['parent_id']}@{r['parent_at']}"
        if archive is not None:
            slot=archive.get(key)
            if not slot or slot['run']!=r.get('parent_run') or slot['digest']!=r.get('from_slot'):
                continue
        old=result.get(key)
        result[key]=dict(ref=c['id'],condition=r.get('prior_condition','')[:160],
                         mismatch=r.get('mismatch','')[:200],test=r.get('first_test','')[:190],
                         effect=r.get('first_effect','')[:155],avoid=r.get('avoid','')[:160])
        if old:
            earlier=old.get('earlier',[])+[{k:old[k] for k in ('ref','test','effect')}]
            result[key]['earlier']=earlier[-3:]
    return result


RULES="""Checkpoint evidence is an observed interval, not transferable support. at_save
is the prior report. cloth_effect is AFTER the action through until. A right yellow
stripe or opposite heights may be a folded sheet. Verify continuity in actual views.
Compare an earlier state with a different layer, slack or access condition. A failed
restore warns about the premise, not the usefulness of the original whole run.
When challenged, name the prior_constraint, new_mechanism and evidence_for_change
in free text. Explain a different cloth interaction, inspection or recovery. A new
angle, duration, command or jaw movement alone does not establish a changed mechanism.
Identify the layer and expected visible difference in check and its falsifier in abort_cue.
Mark contact_differs true only for observed changed contact, never predicted change.
For a failed origin set retested_slot to its exact key, otherwise leave it empty.
Use the previous mismatch explicitly. For related_intervals, compare contact and
access with the linked failed slot. A neighboring save alone is no change of premise. If the condition is unchanged and no new causal
test remains, prefer a different geometry. Allow progress and productive settling."""


def packet(st, live):
    stage=live['stage']
    memory=live.get('memory',{})
    source=st.manifest.get('source') or {}
    origin=f"{source.get('id')}@{source.get('at')}" if source else None
    if source.get('origin_label'):
        origin=source['origin_label']
    failed={k:v for k,v in st.failures.items() if k in st.offered}
    last=st.previous or {}
    mismatch=bool(origin and not memory.get('restore_checked') and
                  last.get('restore_action') in ('different','failed'))
    if mismatch and origin in st.offered:
        old=failed.pop(origin,{})
        failed[origin]=dict(old,live_mismatch=last.get('restore_check','')[:200],live_test=st.first_test)
        if not old:
            failed[origin].update(ref='current',test=st.first_test)
    unresolved=[]
    for row in reversed(st.timeline):
        if row['stage']!=stage or row['goal']=='advanced':
            break
        if row['goal'] in ('stalled','regressed') or row.get('effect') in ('ineffective','slipped','blocked'):
            unresolved.append(row)
    review=bool(unresolved or mismatch)
    # Preserve a causal comparison even if the current command axes differ.
    examples=[]
    for row in (unresolved[-1:],unresolved[:1]):
        if row and row[0] not in examples:
            examples.append(row[0])
    # Interval neighbors can encode the same unresolved opening. Flag the
    # connection without declaring either checkpoint equivalent or ineligible.
    linked={}
    if failed:
        for case in getattr(st,'cases',[]):
            job=int(case['id'][1:])
            for e in case['events']:
                if e['stage']!=stage or e['support_before']!=e['support_after']:
                    continue
                a,b=(f"{job}@{e[k]}" for k in ('at','until'))
                if a not in st.offered or b not in st.offered:
                    continue
                for old,near in ((a,b),(b,a)):
                    if old in failed and near not in failed:
                        linked[near]=dict(failed_slot=old,interval=[a,b],
                                          reported_cloth=e.get('evidence','')[:130])
    return dict(reopen=review,origin=origin,restore_mismatch=mismatch,
                related_intervals=dict(list(linked.items())[-6:]),
                failed_slots=list(failed),prior_failures=dict(list(failed.items())[-4:]),
                stalled_cloth=[{k:r.get(k) for k in ('at','test','measured','blocked','evidence','mechanism')}
                               for r in examples],
                instructions=RULES)


def schema(base,live):
    review=live.get('branch_review',{})
    if not (review.get('reopen') or review.get('failed_slots')):
        return base
    return fields(**base['properties'],prior_constraint=TEXT,new_mechanism=TEXT,
                  evidence_for_change=TEXT,retested_slot=TEXT,contact_differs=BOOL)


def _words(text):
    # Catch literal repeats and scalar-only edits. Semantics remain a visual judgment.
    value=(text or '').casefold().replace('−','-')
    return ' '.join(re.findall(r'\br[01]\b|[+-](?=\d)|[^\W\d_]+',value))


def check(d,live):
    """Challenge the proposal. Never close, execute a move or choose a slot here."""
    r=live.get('branch_review',{})
    key=d.get('selected_slot','none')
    retry=key in r.get('failed_slots',[])
    linked=r.get('related_intervals',{}).get(key)
    if d.get('close_run') and key=='none':
        return
    if retry and d.get('retested_slot')!=key:
        return 'Identify the rejected restore in retested_slot and address its actual mismatch.'
    if not retry and not linked and not r.get('reopen'):
        return
    if not retry and key=='none':
        if not r.get('trajectory_alert') and d.get('goal_delta')=='advanced' and d.get('goal_evidence','').strip():
            return
        if d.get('goal_delta')=='settling' and not d.get('use_pickup_transport') and not any(
                any(row) for seg in d.get('segments',[]) for row in seg['robots']) and not any(
                d.get('r0_feed_W_mm_roll_deg',[])):
            return
    if not all(_words(d.get(k,'')) for k in ('prior_constraint','new_mechanism','evidence_for_change',
                                               'goal_evidence','physical_test','check','abort_cue')):
        return 'Reopen strategy. Describe the observed constraint, different mechanism, evidence, test and falsifier.'
    if _words(d['prior_constraint'])==_words(d['new_mechanism']):
        return 'Describe the causal change in the interaction beyond its magnitude.'
    if d.get('contact_differs'):
        if _words(d['evidence_for_change'])==_words(d['new_mechanism']):
            return 'Ground the changed contact in fresh visual evidence distinct from the proposed mechanism.'
        return
    previous=list(r.get('stalled_cloth',[]))
    if retry or linked:
        failed=key if retry else linked['failed_slot']
        rejected=r.get('prior_failures',{}).get(failed,{})
        previous.append(rejected)
        if rejected.get('live_test'):
            previous.append(dict(test=rejected['live_test']))
        previous.extend(rejected.get('earlier',[]))
    for p in previous:
        if (_words(d['physical_test'][:180])==_words(p.get('test','')[:180]) or
                _words(d['new_mechanism'])==_words(p.get('mechanism',''))):
            return 'The same condition and intervention already failed. Choose a new physical test or explain newly observed contact.'
