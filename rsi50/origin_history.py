"""Bounded evidence for choosing the next start. No control or slot selection."""
from collections import Counter, defaultdict
from pathlib import Path
import re

from . import strategy_memory as memory
from . import cross_origin
from .common import compact


_LIMIT = 6000  # text only
_GUIDE = (
    'Closed prior runs only. Same root shares history, not independent starts. '
    'Only selectable keys in the current lane catalog can be chosen. '
    'stage is the last reported stage. last_gain is a recorded support boundary, '
    'not further advance, end retention or a transferable claim. '
    'local = a different restored state. unmatched = restoration evidence only. '
    'Similar reports are leads, not proof of identical contact. Compare the actual '
    'fold, delivered motion and response. Counts and seconds never decide a branch.'
)


def _cost(rows):
    pairs = [r['wall_wait_s'] for r in rows if r.get('wall_wait_s')]
    result = dict(runs=len(rows), timed=len(pairs))
    if pairs:
        result['wall_wait_s'] = [round(sum(p[i] for p in pairs), 1) for i in (0, 1)]
    return result


def _recorded(row):
    event = row.get('last_recorded_support_only') or {}
    if (row['restore'] == 'unmatched' or not event.get('goals') or
            type(event.get('at')) is not int or event['at'] <= (row.get('probe_at') or 0)):
        return None
    return dict(ref=row['id'], at=event['at'], held=event.get('held', []),
                goals=event['goals'], restore=row['restore'])


def _lane(rows):
    result = _cost(rows)
    result['roots'] = len({r['root'] for r in rows})
    result['restores'] = dict(Counter(r['restore'] for r in rows))
    result['last_gain'] = next((v for row in rows if (v := _recorded(row))), None)
    result['last_retained_target'] = next(
        (dict(ref=r['id'], target=r['verified_target']) for r in rows
         if r.get('verified_target') and r['restore'] in ('fresh', 'probe_verified')), None)
    return result


def _cue(row):
    """Index explicit review subject and mechanism together. No tick proximity rule."""
    s = row.get('blocked', '').lower()
    if not s:
        return
    cause = 'restore_only' if row['restore'] == 'unmatched' else row.get('cause_hypothesis')
    if cause in (None, 'unresolved', 'replay_drift'):
        return
    # Keep both observed sides distinct. Use only the first reported obstruction,
    # avoiding incidental later consequences on the opposite hand.
    first = re.split(r'[.!?]\s+', s, maxsplit=1)[0]
    sides = sorted(set(re.findall(r'\b(?:left|right)\b', first)))
    if not sides:
        return
    side = '+'.join(sides)
    if re.search(r'\b(?:obscur\w*|occlu\w*|hidden|untraceable|visibility)\b', first):
        subject = 'visibility'
    elif re.search(r'\b(?:fold\w*|bend|margin\w*|upper|lower|curl\w*|return|lip\w*|rim)\b', first):
        subject = 'edge'
    else:
        return
    return side + ' ' + subject, cause


def _put(out, group, item):
    out[group].append(item)
    if len(compact(out)) > _LIMIT:
        out[group].pop()
        return False
    return True


def _start(lane, source):
    return f"{memory._name(lane, source['id'])}@{source['at']}" if source else 'reset'


def _summarize(trials, lane, slots, launch, *, imported=False):
    peer = 'B' if lane == 'A' else 'A'
    this_id = launch.get('id')
    current = memory._name(lane, this_id) if type(this_id) is int else None
    # Trials are sorted by run number within each lane by the validated collector.
    rows = [r for r, _, _ in reversed(trials)
            if r.get('verdict') != 'interrupted' and
            not (r['id'].startswith(lane) and current and int(r['id'][1:]) >= this_id)]
    own = [r for r in rows if r['id'].startswith(lane)]
    by_id = {r['id']: r for r in own}
    source=launch.get('source') or {}
    # Interrupted parents identify ancestry only, never a transferable achievement.
    parent_lane=source.get('parent_lane',source.get('lane',lane)) if imported else lane
    origin = _start(parent_lane,source)
    ancestor=origin.split('@')[0]
    root = current if not source else next((r['root'] for r,_,_ in trials if r['id']==ancestor),None)
    if imported and launch.get('run')==getattr(cross_origin,'CHILD',None):
        origin, root = cross_origin.START_LABEL, cross_origin.ROOT_LABEL
    elif imported and source.get('run') and source['run']==getattr(cross_origin,'A028',None):
        origin, root = cross_origin.A028_LABEL, cross_origin.ROOT_LABEL
    elif imported and source.get('run') and source['run']==getattr(cross_origin,'A029',None):
        origin, root = cross_origin.A029_LABEL, cross_origin.ROOT_LABEL
    elif imported and source.get('run') and source['run']==getattr(cross_origin,'A036',None):
        origin, root = cross_origin.A036_LABEL, cross_origin.ROOT_LABEL
    available = {_start(lane, v): k for k, v in slots.items()
                 if type(v.get('id')) is int and type(v.get('at')) is int
                 and k == f"{v['id']}@{v['at']}"}
    out = dict(guide=_GUIDE, lane=lane, start=origin, root=root,
               lanes={lane: _lane(own), peer: _lane([r for r in rows if r['id'].startswith(peer)])},
               families=[], same_slot=[], similar_reports=[], routes=[])
    families, repeated, related = defaultdict(list), defaultdict(list), defaultdict(list)
    for row in own:
        families[row['root']].append(row)
        if row['start'] == 'reset':
            continue
        repeated[row['start']].append(row)
        cue = _cue(row)
        if cue:
            related[row['root'], row['stage'], row['restore'], cue].append(row)

    for family in sorted(families, key=lambda f: f != root):
        group = families[family]
        data = dict(root=family, **_cost(group),
                    starts=len({r['start'] for r in group}),
                    last_gain=next((v for r in group if (v := _recorded(r))), None))
        if family in by_id:
            data['route'] = by_id[family].get('route')
        if not _put(out, 'families', data) or len(compact(out['families'])) >= 1150:
            break

    for start in sorted(repeated, key=lambda s: (s != origin, s not in available)):
        group = repeated[start]
        if len(group) < 2 and start != origin:
            continue
        item = dict(start=start, selectable=available.get(start), **_cost(group),
                    outcomes=[[r['id'], r['restore'], r['stage']] for r in group[:5]])
        if not _put(out, 'same_slot', item) or len(compact(out['same_slot'])) >= 1150:
            break

    for family, stage, restore, cue in sorted(related, key=lambda k: (k[0] != root, k[2] == 'unmatched')):
        group = related[family, stage, restore, cue]
        # Distinct starts must actually differ in tick, never merely in wording.
        examples = {}
        for row in group:
            examples.setdefault(row['start'].split('@')[1], row)
        if len(examples) < 2:
            continue
        item = dict(root=family, stage=stage, restore=restore, cue=list(cue),
                    examples=[[r['id'], r['start'], memory._obs(r['blocked'], 100)]
                              for r in list(examples.values())[:3]])
        if not _put(out, 'similar_reports', item) or len(compact(out['similar_reports'])) >= 1500:
            break

    for r in sorted(own, key=lambda r: (r['start'] != origin, r['root'] != root)):
        data = dict(ref=r['id'], start=r['start'], stage=r['stage'], restore=r['restore'])
        if r.get('flags'):
            data['issues'] = r['flags']
        if r.get('blocked'):
            data['obstruction'] = memory._obs(r['blocked'], 86)
        if not _put(out, 'routes', data):
            break
    return out


def build(home, lane, scope, slots, launch, *, include_outcomes=False):
    """Read only same-scope, independently reviewed closures with verified lineage."""
    if lane not in ('A', 'B') or launch.get('lane', lane) != lane:
        raise ValueError('wrong lane')
    # Reuse the closure, review, parent-slot, audit, version and dispute checks.
    # The shared cache is keyed by the file stamps of all supporting evidence.
    trials, _ = memory._collect(Path(home), list(scope))
    current = Path(home)/('parallel' if lane == 'B' else '')/'runs'/f"{launch.get('id',0):06d}"
    imported = cross_origin.parent(current, dict(launch, lane=lane))
    if imported and [launch[k] for k in ('cp3','image','friction','seed')] != list(scope):
        raise ValueError('wrong import scope')
    result = _summarize(trials, lane, slots, launch, imported=bool(imported))
    if include_outcomes:
        from . import transfer_portfolio, passage_plan
        result['outcomes'] = transfer_portfolio.outcomes(trials,lane,launch,Path(home))
        if launch.get('revision') in ('transfer-v20','passage-v21','forearm-v22','upper-v23','rear-v24'):
            result['passage']=passage_plan.build(Path(home),trials,launch,slots)
    return result
