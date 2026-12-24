"""Wrist transfer evidence. Only public observations, never a motor or support authority."""
import json

from . import common as c

SHORT = dict(type='string', minLength=1, maxLength=210)
FINDING = c.fields(disposition=c.enum(['consistent','contrary','unresolved','unobserved']),
                   condition=SHORT, observed_seat=SHORT, opposite_effect=SHORT,
                   contrary_or_unknown=SHORT, next_discriminator=SHORT)
ENTRY = ('check', 'align', 'enter', 'wrists')

LIVE = (
    'Report seat_evidence on upper and lower edges of the SAME supporting loop under load, '
    'and opposite_transfer on the other opening, passage and settling. Name unresolved views. '
    'Compare with the previous motion and a matched or contrary example when useful. '
    'Track the held side too. A smaller axial difference from lower withdrawal alone, '
    'jaw travel, or a suddenly visible patch cannot certify progress. Protect both grips. '
    'Use physical_test/check/abort_cue to distinguish a snag at the support from a closed '
    'opposite fold. Revisit earlier geometry if local changes leave that constraint intact. '
    'No target depth, bias toward symmetry, force estimate or fixed order. Keep real gains.'
)
REVIEW = """
Use disposition consistent or contrary only for visible load transfer evidence about the
seating hypothesis. Unresolved means ambiguous evidence. Unobserved means no transition tested.
Audit wrist transfer in wrist_finding. Give the observed grip, layer and loading condition, first
divergence and its stage in condition. In observed_seat distinguish both edges of the supporting
loop before and after REAL opposite motion. In opposite_effect state passage, settling and
retention at the other hand. Contrast the most similar historical transition and a counterexample
in contrary_or_unknown. State a discriminating test or an alternative in next_discriminator.
Mark hidden, interrupted or unmatched observations unresolved. A new patch can be a different
fold. Compare control and intervention from matched valid states when useful. Timings, sample
depths and closing skew alone never certify support, promotion, termination or causal effect.
No robot commands, hidden state, scores or borrowed support from historical views.
"""
CHOICE = {
    'A': ('Test seating before transfer. Prefer a verified state BEFORE the upper edge '
          'stops following, e.g. first supported left inspection. Keep the lower return under '
          'the hand and both grasps. Test upper follow onto the forearm with slack on the other '
          'side, then load the free opening and check passage. Do not simply drive both deeper.'),
    'B': ('Test seating during transfer. Coordinate the held-side feed and roll with the '
          'other low lateral sweep and opening. See whether the upper edge follows while '
          'the lower remains engaged and the opposite underside passes under the fingers. '
          'Allow productive continuous motion and settling.'),
}
HYPOTHESIS = (
    'HITL hypothesis, open to disproof: an upper edge snag near the first wrist with a '
    'deeper underside may limit the opposite opening. A007 saw the underside persist without '
    'upper follow. If both edges seat and right passage still stalls, inspect right fold, '
    'slack, grip or approach independently. Do not pull off an intact wrap merely for depth. '
    'Separate support, seating and readiness of the opposite side. '
    'Preserve later verified gains, continue through both arms, sleeves, neck and full dressing.'
)


def planning(lane, initial=False):
    from . import wrist_cases
    data = dict(hypothesis=HYPOTHESIS, past=wrist_cases.brief())
    if initial:
        data['first_comparison'] = (CHOICE[lane] + ' Prefer this test if physically applicable. '
            'Explain any departure using current evidence. Do not sacrifice a more advanced gain. '
            'A starting slot is local only. Re-check actual grasp, layer and support on restore.')
    return data


def opportunities(slots, listing, lane):
    """Keep pre-transfer states available even if a long catalog is subsampled."""
    groups = {}
    for key, slot in slots.items():
        if (slot.get('stage') in ENTRY and slot.get('run')
                and slot.get('root') == slot['run'] and slot.get('id')):
            groups.setdefault(slot['id'], []).append((slot['at'], key, slot))
    offered = {v['key'] for v in listing}
    # Include the reviewed original and the most recent independent reset in this lane.
    origin = {'A':6,'B':1}.get(lane)
    for run in dict.fromkeys([origin, max(groups,default=None)]):
        rows = sorted(groups.get(run, []))
        index = next((i for i,(_,_,s) in enumerate(rows) if s.get('support') in ('left','right')),None)
        if index is None:
            continue
        for _,key,s in rows[max(0,index-3):index+3]:
            if key not in offered:
                listing.append(dict(key=key, stage=s['stage'], intent=s['intent'][:100],
                                    context='historical first-support vicinity, reverify after restore'))
                offered.add(key)


def handoff(previous):
    """Describe the previous package's signed diagnostic without guessing at hidden lips."""
    decisions = c.lines(previous/'decisions.jsonl')
    stages = {d['at']:d for d in decisions if d.get('stage') in ENTRY}
    seen = []
    for rec in c.lines(previous/'commands.jsonl'):
        i = rec['step']
        sample = (rec.get('status') or {}).get('left_probe_mm')
        if i in stages and sample and len(sample)==3:
            u, l, wrist = sample
            seen.append([i, u-wrist, l-wrist, stages[i].get('right_state')])
    if not seen:
        return 'No usable upper/lower pair at previous decision boundaries. Reacquire geometry.'
    return dict(guide='Previous run decision, upper and lower mm past left wrist, reported right state. '
                'Legacy first matching ordered sample only. Missing observations may interrupt continuity. '
                'Use as a hypothesis. Recheck restored layers from scratch.',
                first_middle_last=[seen[i] for i in sorted({0,len(seen)//2,len(seen)-1})])


def attach_case(job, case, launch, review):
    """Only the verified review can supply a hypothesis. A restore mismatch is diagnostic."""
    item = review.get('wrist_finding')
    if not item or case['kind'] != 'candidate' or not case.get('events'):
        return
    if item.get('disposition') == 'unobserved':
        return
    if (job/'interrupted.json').exists() or (job/'quarantine.json').exists():
        return
    if launch.get('source'):
        probe = c.read(job/'probe.json', {})
        if (not case.get('slot') or probe.get('original_mismatch')
                or 'new_local' in (probe.get('basis'), probe.get('baseline'))):
            return
    if not all(isinstance(item.get(k), str) and item[k].strip() for k in FINDING['required']):
        return
    closed = c.read(job/'closed.json', {})
    n = c.read(job/'nemesis.json', {})
    if (not n.get('transfer_sha') or n.get('run') != case['run']
            or n.get('review') != case['review'] or closed.get('nemesis') != c.sha(job/'nemesis.json')
            or n['transfer_sha'] != c.sha(job/'wrist-transfer.json')):
        return
    # The response is hashed by the normal case validator. Keep this observational.
    case['wrist_finding'] = {k:item[k][:210] for k in FINDING['required']}


def history(pinned, lane):
    """Bound prompt cost without discarding earlier findings in the sealed book."""
    book = (pinned or {}).get('book', {})
    cases = [x for x in book.get('cases', []) if x.get('wrist_finding')
             and x.get('scope') == book.get('scope') and x.get('kind') == 'candidate']
    records = []
    cases.sort(key=lambda x:x['finished'],reverse=True)
    for side in (lane, 'B' if lane == 'A' else 'A'):
        matches = [x for x in cases if x['id'].startswith(side)]
        if not matches:
            continue
        row = matches[0]
        records.append(dict(ref=row['id'], **row['wrist_finding']))
    # A later occlusion should not evict the last visible contrary result.
    for outcome in ('contrary','consistent'):
        trial = next((x for x in cases if x['wrist_finding']['disposition']==outcome), None)
        if trial and not any(r['ref']==trial['id'] for r in records):
            f = trial['wrist_finding']
            records.append(dict(ref=trial['id'], disposition=outcome, condition=f['condition'],
                                opposite_effect=f['opposite_effect'], caveat=f['contrary_or_unknown']))
    return records


def reference_images(packet, shots, seen=()):
    """An explicitly labelled archive prefix on the operator prompt only."""
    from . import wrist_cases
    if len(shots) >= 16:
        return shots
    archive = wrist_cases.references(None if 'transfer_research' in packet else packet)
    if not archive:
        return shots
    label, path = archive[0]
    if path.name in seen:
        return shots
    packet['historical_first_image'] = label + ' Exclude image 1 from ALL live observations and support checks.'
    packet['historical_sha256'] = c.sha(path)
    return [path, *shots]


def live(actor, packet, schema, shots):
    from . import wrist_cases
    if getattr(actor, 'wrist_mode', None) == 'independent' or not getattr(actor, 'experience', None):
        return schema, shots
    if packet.get('stage') not in ENTRY:
        return schema, shots
    examples = wrist_cases.live(packet)
    if not examples:
        return schema, shots
    transfer = dict(rule=LIVE, hypothesis=HYPOTHESIS, historical=examples)
    prior = history(actor.experience, packet.get('lane', c.LANE))
    if prior:
        transfer['unverified_observations'] = prior
    packet['wrist_comparison'] = transfer
    # Leave current photos unmodified and keep the newest observation last.
    seen = getattr(actor, '_wrist_archive_seen', set())
    updated = reference_images(packet, shots, seen)
    if len(updated) > len(shots):
        actor._wrist_archive_seen = seen | {updated[0].name}
    return c.fields(**schema['properties'], seat_evidence=SHORT, opposite_transfer=SHORT), updated


def _input(job, d):
    # review.validate has already checked model, agent count and accepted response.
    from .ab_operator import MARKER
    root = job/'operator'/d['folder']
    path = root/c.read(root/'accepted.json')['attempt']
    if c.sha(path/'prompt.txt') != c.read(path/'receipt.json')['prompt_sha256']:
        raise ValueError('Unverified wrist observation')
    q = json.loads((path/'prompt.txt').read_text().split(MARKER, 1)[1])
    if q['step'] != d['at']:
        raise ValueError('Wrist observation at wrong step')
    return q


def _side(data):
    # Retain the detector's ambiguity. Do not select a second fold to manufacture a pair.
    if not data:
        return None
    out = {}
    for edge in ('upper','lower','middle'):
        rows = data.get(edge) or []
        out[edge] = [[x.get('depth_mm'), x.get('normal_mm'), x.get('cameras'),
                      x.get('central'), x.get('overlap')] for x in rows]
    out['skew'] = data.get('skew_mm')
    out['delta_mm'] = data.get('delta_mm')
    return out


def timeline(job, decisions):
    """Preserve every accepted observation and the immediately preceding test in private logs."""
    trace = []
    prev = None
    for d in decisions:
        if 'seat_evidence' in d or d.get('stage') in ENTRY:
            q = _input(job, d)
            w = q.get('wrist_transition') or {}
            pose = (q.get('actual') or {}).get('wearer') or {}
            trace.append(dict(at=d['at'], source=w.get('source'), left=_side(w.get('left')),
                right=_side(w.get('right')), jaw_W=pose.get('jaw_W'),
                before=prev and prev['at'], test=prev and prev.get('physical_test'),
                effect=d.get('effect'), goal=d.get('goal_delta'),
                precheck=(q.get('single_support') or {}).get('confirmed',{}),
                seat=d.get('seat_evidence'), transfer=d.get('opposite_transfer')))
        prev = d
    return trace


def excerpt(rows, budget=7000):
    """Prioritize changed evidence and onset. The full sequence stays with the episode."""
    if not rows:
        return []
    def signature(r):
        return (tuple(sorted(r['precheck'])), r['goal'], r['effect'],
                tuple((s, bool((r[s] or {}).get('upper')), bool((r[s] or {}).get('lower')))
                      for s in ('left','right')))
    priority = [0, len(rows)-1]
    for i in range(1,len(rows)):
        if signature(rows[i-1]) != signature(rows[i]):
            priority.extend([i-1,i])
    priority.extend(range(len(rows)))
    out = {}
    for i in dict.fromkeys(priority):
        item = rows[i]
        size = len(c.compact(item).encode())+1
        if size <= budget:
            out[i] = item
            budget -= size
    return [out[i] for i in sorted(out)]


def report(job, decisions):
    rows = timeline(job, decisions)
    if not rows:
        return None
    c.write(job/'wrist-transfer.json', rows)
    return dict(sample=excerpt(rows), count=len(rows),
        guide='upper/lower candidates [depth past wrist mm, normal mm, cameras, central, overlap]. '
              'Skew is axial lower minus upper. Jaws R0,R1 in wearer mm. Each test starts at before. '
              'Rows may be nonadjacent. Precheck predates current support verification. '
              'Compare current views, command effects and independent retention records.')
