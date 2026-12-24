"""Event-based supervision of load transfer, sleeve passage and later dressing."""
from .branch_review import _words
from .axis_audit import _clean
from math import isfinite
from numbers import Real

AFTER=('arms','grasp','sleeves','head','finish')
CONSTRAINT=('stalled','regressed')
MISS=('blocked','ineffective','slipped','uncertain')
INSTRUCTIONS=(
 'Save retained advancement separately per side. A moving rim is partial evidence. Compare the linked blue '
 'boundary and uncovered stripes over the whole stroke. A nearest-wrist sample can stay fixed during feed. '
 'Maintain a deeper return while advancing the lagging side. Track load and the two sleeve exits separately. '
 'For a catch compare actuator shortfall, a fold fixed on one fist, tension spanning both fists, '
 'panel retreat and hidden access. Reuse a verified part, change the causal contact or test a new '
 'principle. State which observation would distinguish it from the prior failed test. '
 'If no such test is available, preserve useful states and select a pre-catch origin, or reset when '
 'grasp, twist or presentation is the obstacle. Use uninterrupted motion while fabric continues to '
 'advance safely. Recheck on recoil, load change or loss. No attempt or time quota.')


def _direction(measured,issued):
    # This labels actual tool travel, never a garment change. No distance cutoff.
    if measured is None or len(measured)!=2:return
    goal=issued.get('jaw_goal_W_mm') or []
    feed=issued.get('r0_feed_W_mm_roll_deg') or []
    def driven(j,k,v):
        if len(goal)>=6:return goal[j*3+k]*v>0
        if j==0 and any(feed):return len(feed)>k and feed[k]*v>0
        return any(len(s.get('robots',[]))>j and any(s['robots'][j][:8]) for s in issued.get('segments',[]))
    parts = [(abs(v),j,k,v) for j,row in enumerate(measured) if row is not None
             for k,v in enumerate(row) if k<3 and isinstance(v,Real) and isfinite(v) and v and driven(j,k,v)]
    if parts:
        _,j,k,v=max(parts)
        return f'R{j}.{"XYZ"[k]}{"+" if v>0 else "-"}'


def compare_contact(packet,history):
    """Recover two *delivered* but unresolved directions under the same
    commanded grips. Geometry equivalence still needs visual adjudication."""
    progress=packet.get('forearm_progress') or {}
    bilateral=packet.get('bilateral_check') or {}
    if (packet.get('stage') not in ('wrists','arms') or
        not all((progress.get(s) or {}).get('change') in ('stable','unclear') for s in ('left','right')) or
        (bilateral.get('forearm_preview') or {}).get('status')=='confirmed'):
        return
    if packet.get('stage')=='wrists' and not (
            outstanding(packet) or bilateral.get('independent_pair') or bilateral.get('continued_pair')
            or (packet.get('single_support') or {}).get('confirmed')):
        return
    grips=packet.get('closed')
    if grips is None or len(grips)!=2 or not all(x[0] for x in grips):return
    rows=packet.get('prior_observations') or []
    if isinstance(rows,dict):
        rows=[dict(zip(rows.get('columns',[]),r)) for r in rows.get('rows',[])]
    measured={(r.get('from_step'),r.get('at')):r for r in rows}
    latest=None
    for i in range(len(history)-2,-1,-1):
        a,b=history[i],history[i+1]
        if (a.get('stage') not in ('wrists','arms') or b.get('stage') not in ('wrists','arms') or
            a.get('contact_differs') or b.get('arms_bearing') or
            b.get('goal_delta') in ('advanced','regressed') or b.get('effect') in ('slipped','recovered') or
            any(row[8] for seg in a.get('segments',[]) for row in seg.get('robots',[]) if len(row)>8)):
            break
        row=measured.get((a.get('at'),b.get('at')))
        if (not row or row.get('blocked') or b.get('effect') not in ('uncertain','ineffective')
            or b.get('goal_delta') not in ('retained','stalled','unclear')
            or not b.get('goal_evidence')):continue
        axis=_direction(row.get('measured'),a)
        if not axis:continue
        item=dict(issued=a['at'],observed=b['at'],dominant_W=axis,
                  effect=_clean(b['goal_evidence'])[:115])
        if latest is None:latest=item
        elif latest['dominant_W']!=axis:
            return dict(tests=[item,latest],
                review='Different travel with closed jaws, still no resolved transfer. Verify the same '
                'fold and grips. Missing samples do not show stagnation. If unchanged, prefer an upstream '
                'change in how the backing is caught '
                'over a new direction alone. Continue here on retained progress, necessary protection, '
                'or a distinct, deliverable contact or load test with a visible discriminator.')


def outstanding(packet):
    """Only carry an unsatisfied *goal*. None of the previous proof carries over."""
    value=packet.get('transfer_attempt') or {}
    if value.get('phase')=='arms' and value.get('result') in ('pending','unresolved'):
        return value


def post(packet):
    return packet.get('stage') in AFTER or (
        packet.get('stage') in ('align','enter','wrists') and bool(outstanding(packet)))


def issue(packet,reported):
    if reported.get('effect')=='slipped':return 'retention changed'
    if reported.get('effect')=='blocked':return 'tool path constrained'
    if reported.get('goal_delta')=='regressed':return 'fabric or support retreated'
    if reported.get('effect')=='ineffective':return 'loaded motion without garment progress'
    if reported.get('goal_delta')=='stalled':return 'unchanged garment under load'
    if reported.get('effect')=='uncertain':return 'transfer evidence incomplete'
    if outstanding(packet) and reported.get('goal_delta') in ('retained','unclear'):
        return 'wrist preserved without demonstrated forearm progress'
    return None


def context(packet,history):
    if not history:return
    comparison=compare_contact(packet,history)
    if not post(packet) and not comparison:return
    last=history[-1]
    attempt=outstanding(packet)
    prior=[]
    for a,b in zip(history,history[1:]):
        if b.get('goal_delta')=='advanced':
            prior=[]
        elif (b.get('stage')==packet['stage'] or
              attempt and a.get('stage') in ('arms','wrists','enter','align')) and issue(packet,b):
            prior.append(dict(issued=a.get('at'),observed=b.get('at'),
                         method=a.get('physical_test','')[:160],expected=a.get('check','')[:150],
                         outcome=_clean(b.get('goal_evidence',''))[:180],constraint=issue(packet,b)))
    out=dict(instructions=INSTRUCTIONS,phase=packet['stage'],unresolved=prior[-3:],
             pending=last.get('check','')[:160],last_load_report=_clean(last.get('arm_response',''))[:180])
    if comparison:out['contact_review']=comparison
    if attempt:
        out['unfinished']=dict(issued=attempt.get('issued'),result=attempt['result'],
            objective='Carry both blue panels and rims toward elbows, then demonstrate independent forearm load.',
            instruction='Inspect transfer_attempt first. The original elbow goal survives return to wrists. '
            'A change of view, regained coverage or wrist retention alone does not resolve it. '
            'Keep grips. Reconfirm lost evidence before feeding. On safe progress continue a purposefully '
            'sized stroke, not another inspection. If interrupted separate the unexecuted remainder from '
            'a catch. Never blindly resume. If cloth stays fixed change the actual load path, '
            'contact geometry or earlier presentation. No opening until current load is independently confirmed.')
    return out


def audit_state(packet,live,issued,reported):
    # A prior test has a measured outcome. The last motion itself still needs inspection.
    if not post(packet):return
    attempt=outstanding(packet)
    if attempt:
        if attempt['result']=='pending':
            # A new stroke awaits its first observation. An earlier completed
            # arm transfer in the same phase can still have failed.
            if issued.get('stage')!='arms' or reported.get('stage')!='arms':return
        elif (issued.get('at') is None or type(attempt.get('issued')) is not int
              or issued['at']<attempt['issued']):return
    elif issued.get('stage')!=reported.get('stage') or reported.get('stage')!=packet.get('stage'):return
    if (reported.get('goal_delta') in ('advanced','settling') or
        reported.get('effect') in ('recovered','waiting','initial') or
        issued.get('close_run') or reported.get('close_run')):return
    why=issue(packet,reported)
    if not why or not (issued.get('physical_test') or issued.get('check')):return
    confirmed=(packet.get('single_support') or {}).get('confirmed') or {}
    return dict(lane=packet.get('lane'),job=packet.get('job'),origin=live.get('origin') or 'reset',
                phase='arms' if attempt else packet['stage'],confirmed=sorted(confirmed),problem=why,
                closed=[bool(x[0]) for x in packet.get('closed',[])],
                loaded=bool(reported.get('arms_bearing')))


def inspect(d,live):
    if d.get('close_run') or not live.get('transfer'):return
    if d.get('goal_delta') in ('advanced','settling') or d.get('effect') in ('recovered','waiting'):return
    if live['transfer'].get('contact_review') and d.get('effect') in ('uncertain','ineffective'):
        change=_words(d.get('changed_premise') or d.get('new_mechanism'))
        if not change or change in (_words(d.get('physical_test')),_words(d.get('goal_evidence'))):
            return ('Different tools or directions have left the transfer unresolved. Identify a new '
                    'contact, load path or fresh protective need in changed_premise and the visible '
                    'test, or choose an earlier acquisition. A direction change alone is insufficient.')
    recent=live['transfer']['unresolved']
    if not recent:return
    test=_words(d.get('physical_test') or '')
    unfinished=live['transfer'].get('unfinished')
    if unfinished and unfinished['result']=='unresolved' and d.get('goal_delta') in (
            'retained','stalled','unclear','regressed'):
        alternative=_words(d.get('changed_premise') or d.get('new_mechanism'))
        check=_words(d.get('check'))
        if check and any(check==_words(r.get('expected')) for r in recent) and not alternative:
            return ('The forearm goal is still open. This repeats a previously unresolved prediction. '
                    'Give the new physical premise, test another loading or contact method, or change origin.')
    if test and any(_words(r['method'])==test for r in recent):
        premise=_words(d.get('changed_premise') or d.get('new_mechanism') or '')
        if not premise or premise==test:
            return 'An earlier transfer test is unresolved. Give specific changed contact or evidence before retrying, or change origin.'
