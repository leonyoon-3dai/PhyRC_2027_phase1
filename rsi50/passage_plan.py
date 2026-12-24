"""Compare delivered physical interventions across branches of the same garment history."""
import re
from . import common as c, strategy_memory as memory
from .branch_review import _words

SHORT=dict(type='string',minLength=1,maxLength=230)
SCHEMA=c.fields(delivery=SHORT,shared_constraint=c.BOOL,comparison=SHORT,retire=SHORT,
                first_intervention=SHORT,execution_check=SHORT,observable_difference=SHORT,
                fallback=SHORT)
RULES="""
In origin_review.passage_change audit delivery of the previous assignment. Separate intended
action, measured tool travel, actual garment change and subsequent loss. Treat origin_history.passage
as retrieval cues, not physical diagnoses. Local recoveries, stopped runs and unmatched restores
inform risk and alternative tests without falsifying the original. In comparison cite the closest
specific trial and the condition that persists or has changed. shared_constraint concerns the
proposed starting geometry relative to it. A nearby tick alone cannot change a contact.

When change_required or an unresolved recurring obstruction is reported, take ownership with
strategy.replace=true for an adaptive experiment. You can keep a valuable origin but prescribe a
different physical interaction. A new camera pose, fresh left confirmation, protected coverage or
another realignment alone cannot resolve a stationary panel or a folded return. If the previous
intervention never reached the garment, change the delivery or observation method and identify
what would now distinguish the hypotheses. If evidence shows a real gain, protect and extend it.
Compare independent formation at reset when the available branches all inherit the same fold.

retire names the ineffective interaction. first_intervention specifies the concrete manipulation
once safety, restoration and support prerequisites are satisfied. execution_check describes
observable command delivery. observable_difference identifies a separate material response that
distinguishes a new contact from the prior one. fallback gives a different physical test or
upstream change on contradiction. Test any feasible new hypothesis. Keep both grips and verify
retention separately before advancing. No mandatory perturbation, clock, attempt budget or release.
"""


def _signal(e):
    """Language only indexes the human-readable report. It cannot certify a mechanism."""
    text=(e.get('cloth_report') or '').lower()
    if e.get('goal')=='regressed' or e.get('effect')=='slipped':
        return 'regression'
    if re.search(r'blue|panel|backing',text):
        if re.search(r'together|coupled|against (its |the )?(blue|backing)|as a (single|unit)|inseparable',text):
            return 'possible coupled layers'
        if re.search(r'stripe|stationary|without|unchanged|no (distinct|visible|clear)|unresolved',text):
            return 'panel follow unresolved'
    if e.get('effect')=='ineffective' or e.get('goal')=='stalled':
        return 'reported stall'
    if re.search(r'obscur|hidden|occlu|unresolved',text):
        return 'observation unresolved'


def _effects(events):
    """One example per residual constraint and moving tool set, never a stop condition."""
    examples={}
    for e in events:
        if e.get('stage') not in ('enter','wrists','arms','grasp','sleeves','head'):
            continue
        if e.get('goal')=='advanced' and e.get('effect') not in ('slipped','blocked','ineffective'):
            examples.clear()
            continue
        if e.get('goal')=='settling' or e.get('effect')=='waiting':
            continue
        cue=_signal(e)
        if not cue or not e.get('nonzero_steps') or not any(e.get('path_mm') or []):
            continue
        moving=tuple(sorted({s[:2] for s in e.get('sent',[]) if s[:2] in ('R0','R1')}))
        examples[cue,moving]=dict(at=e['at'],until=e['until'],signal=cue,
            delivery='interrupted' if e.get('blocked') or e.get('raw_plan_equal') is False else 'motion observed',
            tool_path_mm=e['path_mm'],test=memory._obs(e.get('test') or '',140),
            observation=memory._obs(e.get('cloth_report') or '',135))
    return sorted(examples.values(),key=lambda x:x['until'])


def _trial(folder,launch,root,*,current=False):
    try:
        m=c.read(folder/'launch.json')
        v=c.read(folder/'verified.json')
        if ((m.get('source') or {}).get('root',m['run'])!=root or not v['valid'] or not v['closed_valid']
            or v['launch']!=c.sha(folder/'launch.json') or m['run']!=v['run']
            or any(launch[k]!=m[k] for k in ('series','cp3','image','friction','seed'))
            or any((folder/k).exists() for k in ('quarantine.json','dispute.json','error.json'))):
            return
        if current:
            if m['run']!=launch['run']:return
        else:
            # Historical rows were already validated by strategy_memory._collect.
            n=c.read(folder/'nemesis.json')
            if n['effects_sha']!=c.sha(folder/'physical-evidence.json'):return
        evidence=c.read(folder/'physical-evidence.json')
        if (m['run'],m['lane'])!=(evidence['run'],evidence['lane']):return
        remaining=_effects(evidence['events'])
        return remaining, ((m.get('mandate') or {}).get('passage_change') or {}).get('first_intervention')
    except (KeyError,TypeError,ValueError,OSError,AttributeError):
        return


def build(home,trials,launch,slots):
    lane=launch['lane']
    root=(launch.get('source') or {}).get('root',launch.get('run'))
    out=dict(same_root_jobs=sorted({s['id'] for s in slots.values() if root and s.get('root')==root}),
             earlier=[],current=[],change_required=False)
    if not root:return out
    here=home/('parallel' if lane=='B' else '')/'runs'/f"{launch['id']:06d}"
    current,_=_trial(here,launch,root,current=True) or ([],None)
    out['current']=current
    for row,_,_ in reversed(trials):
        ref=row['id']
        if ref[0]==lane and int(ref[1:])>=launch['id']:continue
        folder=home/('parallel' if ref[0]=='B' else '')/'runs'/f"{int(ref[1:]):06d}"
        events,assignment=_trial(folder,launch,root) or ([],None)
        if not events:continue
        item=dict(ref=ref,scope=row['restore'],verdict=row['verdict'],
            signals=sorted({e['signal'] for e in events}),last=events[-1])
        if assignment:item['assigned_only']=assignment
        out['earlier'].append(item)
    # Current motion must provide its own adverse evidence. An imported or
    # unresolved example alone cannot trigger a change or deny a restore.
    cues={e['signal'] for e in current}
    prior={s for r in out['earlier'] for s in r['signals']}
    out['change_required']=bool(cues & prior or 'regression' in cues or
        ('reported stall' in cues and cues & {'possible coupled layers','panel follow unresolved'}))
    return out


def check(answer,readings):
    history=readings.get('origin_history',{})
    evidence=history.get('passage')
    if evidence is None:return
    review=answer['origin_review']
    change=review.get('passage_change')
    if not change or any(not _words(change[k]) for k in SCHEMA['properties'] if k!='shared_constraint'):
        return 'Complete the physical passage_change, including delivery, changed intervention and fallback.'
    if _words(change['execution_check'])==_words(change['observable_difference']):
        return 'Distinguish delivered tool travel from the observable change in the garment.'
    audit=answer.get('research') or {}
    if audit.get('next_mode') in ('independent','active_test'):return
    unresolved=review['recurring'] and audit.get('target_status') in ('failed','unknown')
    if not (evidence['change_required'] or unresolved):return
    if not answer['strategy']['replace']:
        return 'Reassess the recurring constraint with strategy.replace=true. Keep the origin if useful and change the physical intervention.'
    first=_words(change['first_intervention'])
    if first in (_words(change['retire']),_words(change['fallback'])):
        return 'Give a distinct physical intervention and a genuinely different fallback.'
    if not change['shared_constraint']:return
    key=answer['selected_slot']
    if key=='reset' or key.split('@')[0] not in {str(x) for x in evidence['same_root_jobs']}:return
    earlier=[r['last'] for r in evidence['earlier']]+evidence['current']
    previous=(readings.get('portfolio') or {}).get('current_strategy') or {}
    old=(previous.get('passage_change') or {}).get('first_intervention')
    retired={_words(e['test']) for e in earlier}|{_words(old)}
    retired.update(_words(r.get('assigned_only')) for r in evidence['earlier'])
    if first in retired:
        return 'That intervention is already unresolved in this family. Change contact, loading, delivery or the discriminating observation.'
