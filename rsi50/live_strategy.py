"""Challenge a stalled strategy at a live decision. No actuation or branch selection."""
from .axis_audit import _clean
from . import transfer_watch
from .branch_review import _words
from .common import TEXT, BOOL, fields


RULES = """
Assess the LAST applied motion. goal_delta advanced needs visible garment advancement.
Distinguish actual tool travel, changed camera samples, retention, settling and an interrupted
command. Credit decision_source. Protect gains and relieve threatened grips. Occlusion proves
neither loss nor support. No time or attempt limit.
On strategy_review.required compare NOW to the useful reference. In strategy_basis briefly
name the fresh evidence or untested physical difference and what it could resolve. Use
upstream_comparison for the alternative origin or reset, changed condition and cost to gains.
local_opportunity=true requires actual progress, useful relaxation, protection, recovery or
a discriminating test here. On unanswered_test, first assess whether the prior prediction
became observable. A new sample, preserved grip or varied command alone does not answer it.
Prefer a changed contact, view or load that exposes the missing effect. Revisit a test only
with fresh evidence in changed_premise. If no such opportunity remains or an earlier state
would resolve the constraint better, choose close_run and branch upstream or reset.
Keep each explanation to one distinct clause. No repeated plan narrative.
An unresolved transfer_attempt stays the elbow objective during wrist recovery. Check the
last measured stroke against rim AND blue motion. With current paired proof, make useful
forearm progress while safe. Until proof returns keep both grips and use a discriminating
recovery. If inspection leaves the same catch, change the contact or load path and give
its visible falsifier, or choose an earlier geometry. Never infer arm load from a wrist.
"""

_HANDS = ('left', 'right')
_ENTRY = ('align', 'enter', 'wrists')


def _context(history, stage):
    """Recover an unresolved premise even across a settling or retention report."""
    failure = gain = None
    for row in reversed(history):
        previous = row.get('stage', stage)
        if previous != stage and not (previous in _ENTRY and stage in _ENTRY):
            break
        if row.get('goal_delta') == 'advanced':
            gain = row.get('at')
            break
        if row.get('goal_delta') in ('stalled', 'regressed') or row.get('effect') in (
                'slipped', 'ineffective'):
            failure = row
    return gain, failure


def _unanswered(history, stage, current):
    """Pair a local-opportunity claim with its FOLLOWING reported outcome.

    No inference from the number of moves. A previous test need not be repeated to
    trigger a comparison. A new support claim or recovery needs its own assessment.
    """
    phases=transfer_watch.AFTER if stage in transfer_watch.AFTER else _ENTRY
    if len(history)<2 or stage not in phases:
        return
    issued, observed = history[-2:]
    if (issued.get('local_opportunity') is not True or not issued.get('check')
            or any(r.get('stage',stage) not in phases for r in (issued,observed))
            or observed.get('goal_delta') not in ('retained','stalled','regressed','unclear')
            or observed.get('effect') not in ('uncertain','ineffective','slipped','blocked')
            or current.get('local_recovery') or (current.get('lower_travel_mm') or 0)>0
            or any(observed.get(k)=='held' and issued.get(k)!='held'
                   for k in ('left_state','right_state'))):
        return
    # The present observation may itself resolve this question. Keep it explicit.
    return dict(from_step=issued.get('at'), observed_at=observed.get('at'),
                expected=issued['check'], reported=observed['effect'],
                reported_goal=observed['goal_delta'])


def build(packet, history, mandate):
    """Summarize evidence from accepted decisions and this observation only.

    The latest history row describes an earlier outcome and proposes the motion
    just observed. Its outcome still has to be assessed by the operator.
    """
    plan=mandate or {}
    direction=plan.get('passage_change') or {}
    quiet=dict(required=False)
    if direction:
        quiet['assignment']='Use experiment_strategy.passage_change as a new hypothesis. Compare actual cloth response and change course if disproved.'
    if packet.get('step') == 0 or not history:
        return quiet
    last = history[-1]
    stage = packet.get('stage', last.get('stage'))
    gain, failure = _context(history, stage)
    review = packet.get('branch_review') or {}
    watch = packet.get('progress_watch') or {}
    support = packet.get('single_support') or {}
    confirmed = support.get('confirmed') or {}
    protect = [s for s in _HANDS if s in confirmed or
               last.get(s + '_state') in ('held', 'enveloped')]
    focus = watch.get('focus')
    current = watch.get(focus) or {}
    reasons = []
    transfer=transfer_watch.context(packet,history)
    if transfer:
        quiet['transfer']=transfer
    pending=transfer_watch.outstanding(packet)
    if pending and pending['result']=='unresolved' and (
            last.get('goal_delta') in ('retained','unclear','stalled','regressed')
            and last.get('effect') not in ('waiting','initial')):
        reasons.append('resolve the outstanding forearm goal across the return to wrist checks')
    if (transfer and (last.get('goal_delta') in transfer_watch.CONSTRAINT or
            last.get('effect') in transfer_watch.MISS)):
        reasons.append('resolve the load or passage constraint before another draw')
    if review.get('restore_mismatch'):
        reasons.append('restored opening or contact differs')
    if watch.get('branch_review') or current.get('repeated_retreat'):
        reasons.append('recovery reversed short of earlier gain')
    if failure or review.get('stalled_cloth'):
        reasons.append('prior intervention left a constraint unresolved')
    if packet.get('guard_conflict') or last.get('effect') == 'blocked':
        reasons.append('check which motion actually executed')
    missing = current.get('passage') == 'unresolved' or packet.get('unresolved_opening')
    preserved = last.get('goal_delta') in ('retained', 'unclear')
    if preserved and last.get('effect') != 'initial' and (
            missing or protect or last.get('effect') == 'uncertain'):
        reasons.append('distinguish preservation or lost visibility from new progress')
    if (current.get('lower_travel_mm') or 0) < 0 and (
            any(x > 0 for x in current.get('jaw_travel_mm') or []) or
            last.get('goal_delta') == 'regressed'):
        reasons.append('lower edge receded despite approach or earlier setback')
    unanswered = _unanswered(history,stage,current)
    if unanswered:
        reasons.append('verify whether the promised effect appeared or remains unresolved')
    if not reasons and review.get('reopen'):
        reasons.append('reassess the original physical premise')
    if not reasons:
        return quiet

    # These observations are opportunities to investigate, never support grants.
    cues = []
    if current.get('local_recovery') or (current.get('lower_travel_mm') or 0) > 0:
        cues.append('verify renewed edge travel through settling')
    if current.get('local_open') or last.get('effect') == 'recovered':
        cues.append('compare access and depth with previous opening')
    if unanswered:
        cues.append('compare a different origin against a genuinely new local observation or contact')
    elif missing or any(s not in confirmed for s in protect):
        cues.append('protect plausible gains and disambiguate the same layers')
    if last.get('goal_delta') == 'settling':
        cues.append('check residual cloth response')
    if protect and focus in protect and len(protect) == 1:
        cues.append('also check the opposite hand')
    result = dict(required=True, reason=reasons, focus=focus, protect=protect,
                opportunity=cues, origin=review.get('origin') or 'reset',
                last_gain_at=gain, opening_reference_at=watch.get('best_at'),
                prior_test=last.get('physical_test', ''),
                # History predates axis_audit's cleaning of the live prompt.
                prior_result=_clean((failure or last).get('goal_evidence', '')),
                constraint_at=(failure or {}).get('at'),
                hypothesis={k: plan[k] for k in ('target', 'prediction', 'disproof', 'falsifier',
                                                  'next_test', 'trigger')
                            if isinstance(plan.get(k), str) and plan[k]})
    if transfer:result['transfer']=transfer
    if direction:result['assignment']=quiet['assignment']
    if unanswered:
        result['unanswered_test']=unanswered
        result['previous_basis']=_clean(history[-2].get('strategy_basis',''))
    return result


def schema(base, live):
    if not live.get('required'):
        return base
    props = dict(base['properties'], strategy_basis=TEXT, upstream_comparison=TEXT, local_opportunity=BOOL)
    return fields(**props)


def check(d, live):
    """Only challenge missing evidence or a literal repeat of an unresolved test.

    Terminal choices already have their own branch and safety checks. No inferred
    time budget, distance cutoff or requirement to choose a named checkpoint.
    """
    if not live.get('required') or d.get('close_run'):
        return
    repeat=transfer_watch.inspect(d,live)
    if repeat:return repeat
    if d.get('local_opportunity') is False:
        return ('No useful local test identified. Branch upstream or reset with the specific '
                'failed premise and new method, or give fresh evidence of an opportunity here.')
    needed = ('strategy_basis', 'upstream_comparison', 'goal_evidence',
              'physical_test', 'check', 'abort_cue')
    missing = [k for k in needed if not (d.get(k) or '').strip()]
    if missing:
        return 'Give the local evidence, earlier alternative, test and falsifier. Fill ' + ', '.join(missing)
    if _words(d['strategy_basis']) == _words(d['upstream_comparison']):
        return 'Contrast the live opportunity with what an earlier origin or reset would change.'
    if d.get('goal_delta') in ('advanced', 'settling') or d.get('effect') == 'recovered':
        return
    challenged=live.get('unanswered_test')
    if challenged:
        basis=_words(d['strategy_basis'])
        failed=_words(live.get('previous_basis'))
        if (not basis or basis==failed or basis in
                ('yes','true','continue','continue locally','local opportunity','local opportunity true',
                 'local opportunity remains','new information','recheck','verify',
                 'verify again','keep trying','still possible')):
            return ('A local opportunity needs a distinct physical observation, protection '
                    'or mechanism. Identify it and the discriminating effect, or choose upstream.')
        if (basis==_words(d['check']) or basis==_words(d['physical_test'])
                or basis==_words(d['goal_evidence'])):
            return ('Separate evidence of a new opportunity from a repeated result or proposal. '
                    'Give a changed premise, or compare a better earlier state.')
        if (_words(d['check'])==_words(challenged['expected'])
                and not (d.get('changed_premise') or '').strip()
                and not (d.get('new_mechanism') or '').strip()):
            return ('The same diagnostic was previously inconclusive. Give a changed_premise '
                    'or new_mechanism for a meaningful test, or change origin.')
    same = _words(d['physical_test']) == _words(live.get('prior_test'))
    if same and not (d.get('changed_premise') or '').strip():
        return ('A repeated test needs fresh evidence in changed_premise. Otherwise change the '
                'interaction or observation, or compare a different origin.')
