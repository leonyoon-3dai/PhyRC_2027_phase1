"""Request a second reading of an unresolved physical premise. No control authority."""
from .axis_audit import _clean
from . import transfer_watch
from .branch_review import _words
from math import isfinite
from numbers import Real


_HANDS=('left','right')
_ENTRY=('align','enter','wrists')
_INCONCLUSIVE=('unclear','retained','stalled','regressed')


def _brief(text):
    return _clean(text)[:180] if isinstance(text,str) else ''


def _positive(x):
    return isinstance(x,(int,float)) and x>0


def _margin(hand,edge):
    rows=[p for p in hand.get(edge,[]) if p.get('near') and p.get('central')]
    return len(rows)==1 and bool(rows[0].get('overlap'))


def _changed(watch,transition,held,now):
    """Defer for potentially productive progress. This never certifies contact."""
    for side in _HANDS:
        if side in held:continue
        view=watch.get(side) or {}
        if view.get('local_recovery'):return True
        if _positive(view.get('lower_travel_mm')) and not view.get('repeated_retreat'):
            return True
        if ((view.get('best_opening') or {}).get('at')==now
            or ((view.get('passage') or '').startswith('past tip')
                and (view.get('furthest') or {}).get('at')==now)):
            return True
        hand=transition.get(side) or {}
        delta=hand.get('delta_mm') or {}
        if all(_margin(hand,e) and _positive(delta.get(e)) for e in ('upper','lower')):
            return True
    return False


def _context(packet,live):
    """Group by physical constraint, not by time, prose, command axes or depth flicker."""
    branch=packet.get('branch_review') or {}
    watch=packet.get('progress_watch') or {}
    confirmed=(packet.get('single_support') or {}).get('confirmed') or {}
    held=sorted(s for s in _HANDS if s in confirmed)
    transition=packet.get('wrist_transition') or {}
    if len(held)==len(_HANDS) or _changed(watch,transition,held,packet['step']):
        return
    blocked=bool((packet.get('executed_motion') or {}).get('blocked') or packet.get('guard_conflict'))
    retreated=any((watch.get(s) or {}).get('repeated_retreat') for s in _HANDS if s not in held)
    hidden=sorted(s for s in _HANDS if s not in held and (
        (watch.get(s) or {}).get('passage')=='unresolved'
        or s in (packet.get('unresolved_opening') or [])
        or ((packet.get('memory') or {}).get('tip_bands') or {}).get(s)=='hidden'))
    if branch.get('restore_mismatch'):
        issue='restored grip or layer response still differs'
    elif retreated or watch.get('branch_review'):
        issue='earlier opening lost again before passage'
    elif packet.get('unresolved_opening') or packet.get('recheck_near_clearance'):
        issue='access or clearance remains disputed'
    elif blocked:
        issue='command execution remains constrained'
    elif hidden or live.get('unanswered_test'):
        issue='same passage or retention test remains unresolved'
    elif live.get('constraint_at') is not None or branch.get('stalled_cloth'):
        issue='prior cloth constraint despite a changed action'
    else:
        return
    return dict(lane=packet.get('lane'),job=packet.get('job'),
                origin=live.get('origin') or branch.get('origin') or 'reset',
                confirmed=held,problem=issue),hidden


def _observed_motion(packet,start,end):
    """Use the completed test interval, never the unassessed latest motion."""
    timeline=packet.get('prior_observations') or []
    if isinstance(timeline,dict):
        timeline=[dict(zip(timeline['columns'],r)) for r in timeline.get('rows',[])]
    def travel(rows):
        try:
            return len(rows)==2 and any(isinstance(v,Real) and isfinite(v) and v!=0
                                        for r in rows for v in r)
        except TypeError:
            return False
    for r in reversed(timeline):
        if r.get('from_step')==start and r.get('at')==end:
            return not r.get('blocked') and travel(r.get('measured'))
    t=packet.get('transfer_attempt') or {}
    return (t.get('issued')==start and t.get('observed')==end and
            t.get('result')=='unresolved' and travel(t.get('actual_W_mm')))


def _retested(prior,history,packet):
    """A new recommendation that actually ran can be refuted in the same geometry."""
    request=prior.get('request') or {}
    answer=prior.get('answer') or {}
    if answer.get('recommend') not in ('different_test','change_origin') or len(history)<2:
        return
    start=request.get('at')
    issued,result=history[-2:]
    at,end=issued.get('at'),result.get('at')
    if (type(start) is not int or type(at) is not int or type(end) is not int or
            not start<=at<end or result.get('goal_delta') not in _INCONCLUSIVE or
            result.get('effect') not in ('ineffective','uncertain','slipped') or
            not result.get('goal_evidence') or not _observed_motion(packet,at,end)):
        return
    if ('segments' in issued and
            not any((issued.get('jaw_goal_W_mm') or [])[:6]) and
            not any(issued.get('r0_feed_W_mm_roll_deg') or []) and
            not any(v for seg in issued['segments'] for row in seg.get('robots',[]) for v in row)):
        return  # Passive drift does not constitute an applied test.
    attempt=transfer_watch.outstanding(packet) or {}
    if (attempt.get('issued')==at and attempt.get('observed')==end and
            attempt.get('result')=='unresolved' and issued.get('stage')=='arms'
            and issued.get('bilateral_now') and issued.get('settled_both')):
        # The pair was freshly confirmed and measured motion resumed. Reassess
        # even if the outcome or planned transfer reuses an older label.
        return True
    premise=issued.get('changed_premise') or issued.get('new_mechanism') or issued.get('audit_response')
    method=issued.get('physical_test')
    if not (_words(premise) and _words(method)):return
    if _words(method)==_words((request.get('pending') or {}).get('test')) and not issued.get('contact_differs'):
        return
    # An audit_response is attached to the reviewed boundary only. A later
    # implementation has to identify the same physical premise explicitly.
    if at!=start:
        reviewed=next((r for r in history if r.get('at')==start),{})
        if _words(premise) not in {
                _words(reviewed.get(k)) for k in ('changed_premise','new_mechanism','audit_response')
        }:return
    return True


def _same(prior,state,history,packet=None):
    prev=(prior or {}).get('request') or {}
    if prev.get('state')!=state:return False
    if _retested(prior,history,packet or {}):return False
    # Reconsider preservation once a subsequent physical response challenges it.
    # Never count another request, elapsed time, an occlusion or an interrupted action.
    answer=(prior or {}).get('answer',{})
    if (answer.get('recommend')=='preserve' and len(history)>=2
            and prev.get('at') is not None and history[-2].get('at',-1)>=prev['at']
            and history[-1].get('effect')=='ineffective'
            and history[-1].get('goal_delta') in _INCONCLUSIVE
            and history[-1].get('goal_evidence') and not prev.get('reconsider')):
        return False
    # A real gain followed by a setback also merits a fresh audit.
    gained=False
    for d in history:
        if prev.get('at') is None or d.get('at') is None or d['at']<prev['at']:continue
        if d.get('goal_delta')=='advanced':
            gained=True
        elif gained and (d.get('goal_delta')=='regressed' or d.get('effect')=='slipped'):
            return False
    return True


def build(packet,history,prior):
    """Only a reviewed local prediction AND its observed result make a causal pair.

    The latest accepted decision both reported that result and proposed another
    local move. Its new outcome is explicitly undecided until NOW is inspected.
    """
    live=packet.get('strategy_review') or {}
    if (not packet.get('step') or packet.get('stage') not in _ENTRY+transfer_watch.AFTER
        or not isinstance(live,dict) or not live.get('required') or not history):
        return
    previous=iter(reversed(history))
    reported=next(previous)
    issued=next(previous,None)
    if not issued:return
    comparison=(live.get('transfer') or {}).get('contact_review')
    preview=((packet.get('bilateral_check') or {}).get('forearm_preview') or {}).get('status')
    if preview=='confirmed' and packet.get('stage') in ('wrists','arms'):
        # A completed independent loading review changes the action premise.
        return
    if transfer_watch.post(packet):
        state=transfer_watch.audit_state(packet,live,issued,reported)
        if state and comparison:state['problem']='check repeated direction changes under the same grips'
        if not state or _same(prior,state,history,packet):return
        hidden=[]
    else:
        for d in (issued,reported):
            if (d.get('stage',packet['stage']) not in _ENTRY or d.get('close_run')
                or d.get('local_opportunity') is not True or d.get('goal_delta') not in _INCONCLUSIVE
                or d.get('effect') in ('initial','slipped') or d.get('bilateral_now')):
                return
        if not (issued.get('check') or issued.get('physical_test')):return
        if reported.get('effect') in ('recovered','waiting'):return
        if issued.get('effect')=='recovered' and not (
            reported.get('goal_delta')=='regressed' or (packet.get('progress_watch') or {}).get('branch_review')):
            return
        for side in _HANDS:
            # A new wrap, new loss or revocation deserves fresh evaluation first.
            states=[d.get(side+'_state') for d in (issued,reported)]
            if states[0]!=states[1] and set(states)&{'held','lost','enveloped'}:return
            measurement=((packet.get('retention') or {}).get('measured') or {}).get(side) or {}
            # A newly visible retention probe with actual opposite travel can
            # resolve this prediction. Older motion alone cannot do that.
            if (states[1]=='enveloped' and _positive(measurement.get('opposite_mm'))
                and measurement.get('since') is not None and issued.get('at') is not None
                and measurement['since']>=issued['at']):return
        current=_context(packet,live)
        if not current:return
        state,hidden=current
        if comparison:state['problem']='check repeated direction changes under the same grips'
        if _same(prior,state,history,packet):return
        # An interrupted verification can change stored support before the next
        # operator decision. Let that immediate safety review stand on its own.
        if 'single_support' in packet and any(
                (s in state['confirmed'])!=(reported.get(s+'_state')=='held') for s in _HANDS):
            return
        # Local gain claims can be valid despite the absence of a score change.
        # Require unresolved evidence beyond wording or a lone hidden slice.
        branch=packet.get('branch_review') or {}
        if not (branch.get('restore_mismatch') or branch.get('stalled_cloth')
                or live.get('unanswered_test') or live.get('constraint_at') is not None
                or (packet.get('progress_watch') or {}).get('branch_review')
                or reported.get('goal_delta') in ('stalled','regressed')
                or reported.get('effect') in ('blocked','ineffective')
                or (hidden and issued.get('effect')=='uncertain' and reported.get('effect')=='uncertain')):
            return
    execution=packet.get('executed_motion') or {}
    actual=(execution.get('actual') or {}).get('jaws_W_mm')
    protect=sorted(set(live.get('protect') or []) | set(state['confirmed']) |
                   {s for s in _HANDS if reported.get(s+'_state') in ('enveloped','held')})
    old=(prior or {}).get('request',{})
    reconsider=None
    if old.get('state')==state and (prior or {}).get('answer'):
        reconsider=dict(at=old.get('at'),previous=prior['answer'],
            question='Check the implemented alternative or preserved pose against the predicted cloth effect. '
                     'Identify a genuinely different local load path or compare a pre-catch origin.')
    request=dict(at=packet['step'],state=state,reason=state['problem'],origin=state['origin'],reconsider=reconsider,
        prior_test=dict(at=issued.get('at'),expected=_brief(issued.get('check') or issued.get('physical_test'))),
        observed=dict(at=reported.get('at'),goal=reported.get('goal_delta'),effect=reported.get('effect'),
                      result=_brief(reported.get('goal_evidence') or reported.get('observed'))),
        pending=dict(test=_brief(reported.get('physical_test') or reported.get('intent')),
                     prediction=_brief(reported.get('check')),basis=_brief(reported.get('strategy_basis'))),
        evidence=dict(unresolved=hidden,previous_constraint_at=live.get('constraint_at'),
                      useful_opening_at=live.get('opening_reference_at'),last_gain_at=live.get('last_gain_at'),
                      jaws_W_mm=actual,interruption=_brief((packet.get('last_translation') or {}).get('reason'))),
        protect=protect,
        query=('Check the pending test against NOW. Is there new cloth travel, useful settling, '
               'a changed contact or a discriminating view? Protect plausible support. Compare '
               'a specific local test to an upstream change. Missing visibility alone proves no loss.'))
    if comparison:request['contact_review']=comparison
    return request
