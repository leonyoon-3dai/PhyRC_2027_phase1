"""Read-only pre-launch comparison of closed A/B trials. No scoring or scheduling."""
from collections import Counter, defaultdict
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
import math
import re

from . import experience as exp
from . import cross_origin
from .axis_audit import _clean
from .common import compact, lines, read, sha

_LIMIT = 10000  # Prompt size only. No motion, time or attempt limit.
_FILES = ('launch.json end.json closed.json verified.json experience.json decisions.jsonl '
          'commands.jsonl probe.json restored.json dispute.json interrupted.json error.json '
          'quarantine.json nemesis.json physical-evidence.json initial-observation.json '
          'guided.jsonl continuity.jsonl wrist-transfer.json ultra/accepted.json checkpoints.json '
          'operator-origin.json').split()
_BAD = (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError)
_GUIDE = ('Compare matched grip, layer and intervention. Same root means shared history. '
          'Peer slots unavailable. Unmatched or local restoration informs recovery only. '
          'Disputes excluded. effects counts reported goal/effect pairs between decisions. '
          'wall_wait_s=[wall,wait] seconds. verified_target needs adjudication. '
          'Missing means unknown. Timing and counts never stop trials.')


def _stamp(p):
    try:
        s = p.stat()
        return s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns
    except FileNotFoundError:
        return None


_SLOT_FIELDS = ('run','id','at','root','stage','frame','digest')


@lru_cache(maxsize=128)
def _slots(path, stamp):
    return frozenset(tuple(z[k] for k in _SLOT_FIELDS) for z in read(path))


def _text(v, size=140):
    if not isinstance(v, str):
        return ''
    v = ' '.join(v.split())
    return v if len(v) <= size else v[:size-1] + '…'


def _obs(v, size=140):
    # Historical prose may swap wrist-axis and normal. Never transfer coordinates.
    return _text(_clean(v), size)


def _name(lane, i):
    return f'{lane}{i:03d}'


def _timing(e):
    a, b, w = (e.get(k) for k in ('start', 'end', 'wait'))
    if all(isinstance(x, (int, float)) and math.isfinite(x) for x in (a,b,w)) and b>=a and w>=0:
        return [round(b-a, 1), round(w, 1)]


def _audit(job, m, c, r):
    """Bind richer physical observations to the sealed post-run research record."""
    if not c.get('nemesis'):
        return {}, []
    controls = read(job/'verified.json').get('control_logs', {})
    for name in ('guided.jsonl', 'continuity.jsonl'):
        if name in controls and controls[name] != (sha(job/name) if (job/name).exists() else None):
            raise ValueError('changed control observations')
    n = read(job/'nemesis.json')
    if (sha(job/'nemesis.json') != c['nemesis'] or n['run'] != m['run']
            or n['trace'] != c['trace'] or n['review'] != c['review']
            or n['audit'] != r['research'] or n['effects_sha'] != sha(job/'physical-evidence.json')
            or n['state_sha'] != sha(job/'initial-observation.json')):
        raise ValueError('changed audit')
    evidence = read(job/'physical-evidence.json')
    if evidence['run'] != m['run'] or evidence['lane'] != m['lane']:
        raise ValueError('wrong trial')
    return n, evidence['events']


def _effects(job, physical):
    # Preserve order of command outcome vs goal. Include unresolved restores, never
    # call these matched trials. The last decision has no result until observed.
    ds = lines(job/'decisions.jsonl')
    batches = {(x['at'],x['until']):x for x in physical}
    counts = Counter()
    latest = None
    for a,b in zip(ds, ds[1:]):
        if a.get('close_run') or a['at']>=b['at']:
            continue
        k = a['at'], b['at']
        event = batches.get(k, {})
        effect = b.get('effect','unknown')
        goal = b.get('goal_delta','unknown')
        if event.get('blocked'):
            effect = 'interrupted'
        elif event.get('nonzero_steps') == 0:
            effect = 'no_motion_command'
        counts[f'{goal}/{effect}'] += 1
        if event.get('path_mm') is not None:
            latest = dict(ticks=list(k), jaw_path_mm=event['path_mm'],
                          cloth=_obs(event.get('cloth_report') or b.get('goal_evidence'), 108))
    return dict(counts), latest


def _plan(m):
    mandate = m.get('mandate')
    if not isinstance(mandate, dict):
        return {}
    return {k:_text(mandate[k], 120) for k in ('hypothesis','mechanism','expected','falsifier')
            if isinstance(mandate.get(k), str) and mandate[k].strip()}


@lru_cache(maxsize=128)
def _summarize(job, lane, stamp):
    # Only small summaries survive between calls. stamp includes all referenced files.
    x = exp.case(job, lane)
    m, c, e = (read(job/name) for name in ('launch.json','closed.json','end.json'))
    a = read(job/'ultra/accepted.json')
    r = read(job/'ultra'/a['attempt']/'response.json')
    n, physical = _audit(job,m,c,r)
    research = n.get('audit', {})
    source = m.get('source')
    if not source:
        restore = 'fresh'
    elif x['kind']=='restore_only':
        restore = 'unmatched'
    else:
        p = read(job/'probe.json')
        restore = ('local' if p.get('baseline')=='new_local' or p.get('basis')=='new_local'
                   or p.get('original_mismatch') else 'probe_verified')
    stop = (job/'interrupted.json').exists() or n.get('verdict')=='interrupted'
    target = n.get('target') or (m.get('test') or {}).get('target')
    verified = (not stop and restore in ('fresh','probe_verified') and n.get('retained') is True
                and n.get('applied') is True and research.get('target_status')=='retained'
                and n.get('verdict') in ('retained_target','validated_counterexample','observation_matched_success'))
    effects, latest = _effects(job, physical)
    item = dict(id=_name(lane,m['id']), stage=x['stage'], route=m.get('route') or x['route'],
                start=f"{_name(lane,source['id'])}@{source['at']}" if source else 'reset',
                restore=restore, wall_wait_s=_timing(e), effects=effects,
                flags=[f for f in r.get('issues',[]) if f!='none'],
                verdict='interrupted' if stop else n.get('verdict','unconfirmed'),
                target=target, verified_target=target if verified else None,
                cause_hypothesis=research.get('primary'), prior=research.get('regression'),
                blocked=_obs(r['blocked_by']), probe_at=x['eligible_after'] if source else None)
    # exp.case already validated the exact human-issued import and parent.
    if m['run'] == cross_origin.CHILD:
        item['start'] = cross_origin.START_LABEL
        item['human_origin'] = 'B terminal comparison only. No inherited support or slot eligibility.'
    if lane == 'B' and source and source.get('run') == cross_origin.A028:
        item['start'] = cross_origin.A028_LABEL
        item['human_origin'] = 'A028 transfer comparison. Verify grips and support anew.'
    if lane == 'B' and source and source.get('run') == cross_origin.A029:
        item['start'] = cross_origin.A029_LABEL
        item['human_origin'] = 'A029 forearm comparison. Verify grips and support anew.'
    if lane == 'B' and source and source.get('run') == cross_origin.A036:
        item['start'] = cross_origin.A036_LABEL
        item['human_origin'] = 'A036 upper hem placement. Recheck both grips and wraps. No inherited load or opening permission.'
    mandate = _plan(m)
    if mandate:
        item['mandate'] = mandate
    elif (m.get('test') or {}).get('prediction'):
        item['expected'] = _text(m['test']['prediction'],105)
    if research:
        item.update(prediction=research.get('prediction_result') if (
            not stop and restore in ('fresh','probe_verified') and research.get('trigger_observed')
            and n.get('applied')) else 'untested')
    detail = dict(restore_response=_obs(r.get('restore_evidence'),126) if source else '',
                  cloth=_obs(research.get('cloth_response') or r['observed_progress'],125),
                  comparison=_obs(r.get('counterexample'),118), last_measured=latest)
    if not stop and restore in ('fresh','probe_verified') and x.get('wrist_finding'):
        item['transfer_observation']={k:_obs(v,115) for k,v in x['wrist_finding'].items()}
    # Preserve the last independently supported boundary even when a later
    # occlusion or a legacy sampled review obscures it. Never restore a claim.
    if not stop and n.get('milestones'):
        item['last_recorded_support_only']=n['milestones'][-1]
    preserve = None
    if not stop and restore != 'unmatched':
        preserve = dict(id=item['id'], scope=restore, retain=_obs(r['retain'],155),
                        observed=_obs(r['observed_progress'],135))
    return ({k:v for k,v in item.items() if v is not None and v!=[]},
            {k:v for k,v in detail.items() if v}, preserve)


def _collect(home, scope):
    trials, disputes = [], []
    for lane, base in [('A',home),('B',home/'parallel')]:
        parents = {}
        for marker in sorted((base/'runs').glob('*/closed.json')):
            job = marker.parent
            if not job.name.isdigit() or job.is_symlink():
                continue
            try:
                m = read(job/'launch.json')
                i = m['id']
                if (m.get('series') != exp.SERIES or m['lane']!=lane or i!=int(job.name)
                        or [m[k] for k in ('cp3','image','friction','seed')]!=scope):
                    continue
                key = _name(lane,i)
                cutoff = exp.dispute_step(job,m)
                if cutoff is not None:
                    # Never import any review, claimed gain or raw user message in a dispute.
                    issue = dict(id=key, from_step=cutoff, excluded='HITL')
                    disputes.append(issue)
                    if cutoff and read(job/'dispute.json').get('type')=='support_misclassification':
                        issue['support']='unverified'
                    v, c = read(job/'verified.json'), read(marker)
                    if not (v['valid'] is True and v['closed_valid'] is True and c['release'] is True
                            and v['run']==m['run'] and v['trace']==c['trace']
                            and v['launch']==sha(job/'launch.json') and not (job/'quarantine.json').exists()):
                        continue
                    parents[i] = (m['run'],m['run'],key,cutoff)
                    continue
                s = m.get('source')
                root = key
                tracked = [job/f for f in _FILES]
                imported = cross_origin.parent(job,m)
                if imported:
                    root = cross_origin.ROOT_LABEL
                    tracked.extend(imported/f for f in _FILES)
                elif s:
                    parent,family,root,cut = parents[s['id']]
                    if (parent!=s['run'] or family!=s['root'] or s['id']>=i
                            or (cut is not None and s['at']>=cut)):
                        continue
                    parent_job = job.parent/f"{s['id']:06d}"
                    slots = parent_job/'checkpoints.json'
                    if tuple(s[k] for k in _SLOT_FIELDS) not in _slots(slots, _stamp(slots)):
                        continue
                    tracked.extend(parent_job/f for f in _FILES)
                attempt = read(job/'ultra/accepted.json')['attempt']
                if not re.fullmatch('[0-9a-f]+',attempt):
                    continue
                tracked.extend(job/'ultra'/attempt/f for f in ('response.json','prompt.txt','receipt.json'))
                stamp = tuple(_stamp(p) for p in tracked)
                row,detail,preserve = deepcopy(_summarize(job,lane,stamp))
                if stamp!=tuple(_stamp(p) for p in tracked):
                    continue
                parents[i] = (m['run'],s['root'] if s else m['run'],root,None)
                row['root'] = root
                trials.append((row,detail,preserve))
            except _BAD:
                continue
    return trials,disputes


def snapshot(home:Path, lane:str, scope:list) -> dict:
    """Bounded strategy context only. Never opens active episodes or writes a cache."""
    if lane not in ('A','B'):
        raise ValueError('unknown lane')
    trials,disputes = _collect(Path(home),list(scope))
    out = dict(guide=_GUIDE, lane=lane, disputed=disputes[-6:], totals={}, shared_patterns={},
               preserve=[], recent=[])
    by_lane = {}
    patterns = defaultdict(list)
    for side in (lane,'B' if lane=='A' else 'A'):
        rows = by_lane[side] = [t for t in reversed(trials) if t[0]['id'][0]==side]
        times = [r['wall_wait_s'] for r,_,_ in rows if 'wall_wait_s' in r]
        out['totals'][side] = dict(closed=len(rows), timed=len(times),
            wall_wait_s=[round(sum(v[i] for v in times),1) for i in (0,1)],
            verified_targets=dict(Counter(r['verified_target'] for r,_,_ in rows if r.get('verified_target'))))
        for r,_,_ in rows:
            if r['start']!='reset':
                patterns['start '+r['start']].append(r['id'])
            if r['restore']=='unmatched':
                patterns['restore unmatched'].append(r['id'])
            if r.get('cause_hypothesis') not in (None,'unresolved'):
                patterns['suspected '+r['cause_hypothesis']].append(r['id'])
            for issue in r.get('flags',[]):
                if issue in ('loss','recover','hidden','repeat','stall'):
                    patterns[issue].append(r['id'])
    for k,refs in sorted(patterns.items(),key=lambda p:not p[0].startswith('start ')):
        if len(refs)>1 and len(compact(out['shared_patterns']))<1000:
            out['shared_patterns'][k] = refs[:10]

    def put(key,item):
        if item and len(compact(out))+len(compact(item))+2<=_LIMIT:
            out[key].append(item)
            return True

    # Keep proven targets and independently reviewed gains before recent stalls.
    for rows in by_lane.values():
        good = [t for t in rows if t[2]]
        best = (next((t for t in good if t[0].get('verified_target')),None)
                or next((t for t in good if t[0]['restore']=='fresh'),None)
                or next((t for t in good if 'improved' in t[0].get('flags',[])),None))
        if best:
            put('preserve',best[2])
    # Interleave so that a faster lane cannot erase the peer's latest evidence.
    details = []
    for i in range(max(map(len,by_lane.values()))):
        for rows in by_lane.values():
            if i<len(rows):
                row, detail, _ = rows[i]
                if i == 0:
                    row.update(detail)
                if put('recent',row) and i:
                    details.append((row,detail))
    for row,detail in details:
        for k,v in detail.items():
            if len(compact(out))+len(compact({k:v}))<=_LIMIT:
                row[k] = v
    return out
