"""Episode-local operator windows, decision evidence and efficiency accounting."""
import json
from pathlib import Path
from . import common as c

# These bounds rotate a CLI conversation only. They never issue motion or end a run.
WINDOW_TURNS = 8
CONTEXT_TOKENS = 96000
_STABLE = ('experiment', 'lessons', 'experiment_strategy', 'slot_format',
           'wrist_comparison', 'relevant_experience', 'paired_feed', 'lift_options')
_CONTINUE = """Continue this operator's task under the same instructions. Use the NEW schema.
Only the listed unchanged references carry over. Prior observations and proposed commands are
historical. Use current actual motion, grip and support evidence. Re-evaluate contact and opening
from fresh views. A changed, hidden or missing field grants no authority. Use only THIS step's
offered keys. Only the attached images describe this observation, with archive and saved images
excluded. NOW is last. Use short distinct facts. Do not recite the plan or coordinates.
Prefer one guarded continuous action to the next meaningful event while the path remains clear.
Choose short probes for uncertain contact. No time or attempt quota."""

def _decode(prompt):
    from .ab_operator import MARKER
    rules, data = prompt.split(MARKER,1)
    return rules, json.loads(data)

def _phase(q):
    stage=q.get('stage')
    return 'entry' if stage in ('align','enter','wrists') else stage

def _fingerprint(q, rules):
    from hashlib import sha256
    return dict(job=q['job'],lane=q['lane'],route=q.get('route'),phase=_phase(q),
                rules=sha256(rules.encode()).hexdigest())

def _reference(q):
    return {key:q[key] for key in _STABLE if key in q}

def offer(actor, step, prompt, dst):
    """Only reuse the most recent command-producing observation of this in-memory actor."""
    from .ab_operator import MARKER
    prev=getattr(actor,'_accepted_operator',None)
    if not prev or step<=prev['step'] or getattr(actor,'wrist_mode',None)=='independent':
        return {}
    if dst.parent.resolve()!=actor.folder.resolve()/'operator' or str(dst.parent.resolve())!=prev['scope']:
        return {}
    if not actor.history or actor.history[-1]['at']!=prev['step']:
        return {}
    if len(prev['turn_ids'])>=WINDOW_TURNS or prev['last_tokens']>=CONTEXT_TOKENS:
        return {}
    rules,q=_decode(prompt)
    if ('error' in q or 'initial_proposal' in q or q.get('step')!=step
        or _fingerprint(q,rules)!=prev['identity'] or q.get('stage')=='check'):
        return {}
    unchanged=[]
    for key, value in _reference(q).items():
        if key in prev['stable'] and value==prev['stable'][key]:
            unchanged.append(key)
            del q[key]
    q['continuation']=dict(previous_at=prev['step'],previous_decision=prev['parent_sha'],
                           unchanged_references=unchanged)
    prior={k:prev[k] for k in ('session_id','thread_usage','turn_ids','scope','parent_sha','step')}
    return dict(reuse=dict(prior=prior,prompt=_CONTINUE+MARKER+c.compact(q)))

def accepted(actor, step, dst, complete):
    """Called after guards and verification. No proposal, verifier or review can seed a window."""
    actor._accepted_operator=None
    if getattr(actor,'wrist_mode',None)=='independent':
        return
    try:
        a=c.read(dst/'accepted.json')
        path=dst/a['attempt']
        rec=c.read(path/'receipt.json')
        if (dst.parent.resolve()!=actor.folder.resolve()/'operator' or rec['status']!='verified'
                or rec['model']!=c.astra.MODEL or rec['effort']!='ultra' or rec['agent_spawns']
                or rec['prompt_sha256']!=c.sha(path/'prompt.txt') or a['sha']!=c.sha(path/'response.json')):
            return
        rules,q=_decode(complete)
        if q['step']!=step or q['lane']!=c.LANE or q['job']!=int(actor.folder.name):
            return
        actor._accepted_operator=dict(session_id=rec['session_id'],thread_usage=rec['thread_usage'],
            turn_ids=rec['turn_ids'],scope=str(dst.parent.resolve()),step=step,parent_sha=a['sha'],
            identity=_fingerprint(q,rules),stable=_reference(q),last_tokens=rec['usage']['input_tokens']
                +rec['usage']['output_tokens'])
    except (ValueError,KeyError,OSError,TypeError,AttributeError):
        # Optional memory failure always results in the next full observation.
        return

def validate_link(previous, receipt, payload):
    """Check resumed calls against the previous accepted decision and incremental billing."""
    prior=payload.get('continuation')
    ids=receipt.get('turn_ids',[])
    if len(ids)==1 and prior is None and 'parent_step' not in receipt:
        if receipt['usage']!=receipt['thread_usage']:
            raise ValueError('Inconsistent fresh call usage')
        return
    if (not previous or not prior or len(ids)<2 or len(ids)>WINDOW_TURNS
            or previous['turn_ids']!=ids[:-1] or receipt['session_id']!=previous['session_id']
            or receipt.get('parent_step')!=previous['at'] or prior.get('previous_at')!=previous['at']
            or receipt.get('parent_sha')!=previous['sha'] or prior.get('previous_decision')!=previous['sha']
            or previous['at']>=payload['step']):
        raise ValueError('Invalid operator context lineage')
    old=previous['thread_usage']
    if (old.keys()!=receipt['thread_usage'].keys() or old.keys()!=receipt['usage'].keys()
        or any(old[k]+receipt['usage'][k]!=receipt['thread_usage'][k] for k in old)):
        raise ValueError('Inconsistent resumed call usage')

def support_evidence(claims, suggested=None, job_id=None):
    """Every event survives, including a confirmation followed by an immediate challenge."""
    ledger=[[x['at'],x['side'],x['verdict']] for x in claims]
    if len(claims)<=16:
        details=claims
    else:
        focus=set()
        if isinstance(suggested,str) and suggested.startswith(str(job_id)+'@'):
            when=suggested.split('@',1)[1]
            if when.isdigit():
                tick=int(when)
                for side in ('left','right'):
                    before=[i for i,r in enumerate(claims) if r['side']==side and r['at']<=tick]
                    after=[i for i,r in enumerate(claims) if r['side']==side and r['at']>tick]
                    focus.update(before[-2:]+after[:2])
        for side in ('left','right'):
            successes=[i for i,r in enumerate(claims) if r['side']==side and r['verdict']=='confirmed']
            focus.update(successes[:1]+successes[-1:])
        focus.update([0,len(claims)-1])
        for i in reversed(range(len(claims))):
            if len(focus)>=16:break
            focus.add(i)
        details=[claims[i] for i in sorted(focus)]
    return dict(independent_support_ledger=ledger,independent_support=details)

def accounting(job, decisions, end):
    """Separate waiting, motion intervals, retention, redirects and thread reuse."""
    rows=[]
    for d in decisions:
        root=Path(job)/'operator'/d['folder']
        marker=c.read(root/'accepted.json')
        call=c.read(root/marker['attempt']/'receipt.json')
        usage=call['usage']
        rows.append(dict(at=d['at'],stage=d['stage'],elapsed_s=round(d['elapsed'],3),
            request_s=call['wall_s'],resumed='parent_step' in call,bytes=call['prompt_bytes'],
            input_tokens=usage['input_tokens'],cached=usage.get('cached_input_tokens',0),
            output_tokens=usage['output_tokens'],goal_from_previous=d.get('goal_delta')))
    for a,b in zip(rows,rows[1:]):
        a['next_observation_s']=(b['at']-a['at'])/20
    total=end['end']-end['start']
    attempts=c.lines(job/'redirect.jsonl')
    result=dict(wall_s=round(total,2),decision_wait_s=round(end['wait'],2),
        simulated_s=end['step']/20,decisions=len(rows),redirects=len(attempts),
        resumed=sum(x['resumed'] for x in rows),observed_intervals=max(0,len(rows)-1),
        scope='Wait includes rechecks. Per-call rows cover accepted operators only. Check model-costs for retries.')
    c.write(job/'efficiency.json',dict(summary=result,decisions=rows))
    return result
