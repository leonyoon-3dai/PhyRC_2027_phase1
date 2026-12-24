"""Public evidence for choosing an experiment, never authorization to move or restore."""
from collections import defaultdict

from . import common as c, strategy_memory as memory


GUIDE = (
    'Local catalog groups give every eligible job@tick, including unsampled slots. '
    'Untried means no reviewed launch there, not new geometry. Pair candidates are '
    'reported coverage only, even if both states read held. They can predate slipping. '
    'Compare them to the independent ledger, before/after response and later revocations. '
    'Outcomes are applied tests, untested plans or observation gaps as labelled. '
    'A failed target can still yield a useful subskill. Never count partial, local, '
    'unmatched or interrupted restores as proof of the original technique.'
)


def _local(ref, lane):
    if not ref:
        return None
    if ref == 'reset':
        return ref
    job, sep, tick = ref.partition('@')
    if job.startswith(lane) and job[1:].isdigit() and sep and tick.isdigit():
        return f'{int(job[1:])}@{int(tick)}'


def outcomes(trials, lane, launch, home):
    """Retain the physical hypothesis and negative evidence beyond the recent window."""
    tested = []
    for row, detail, keep in reversed(trials):
        if (not row['id'].startswith(lane) or int(row['id'][1:]) >= launch['id']
                or row.get('verdict') == 'interrupted'):
            continue
        item = dict(ref=row['id'], origin=_local(row['start'],lane), root=row['root'],
                    route=row.get('route'), restore=row['restore'], target=row.get('target'),
                    prediction=row.get('prediction','untested'), outcome=row.get('verdict'),
                    regression=row.get('prior'), constraint=row.get('cause_hypothesis'))
        if row['restore'] in ('probe_verified','fresh'):
            if row.get('verified_target'):
                item['retained_target'] = row['verified_target']
            if row.get('last_recorded_support_only'):
                item['observed_boundary'] = row['last_recorded_support_only']
            if keep and (item.get('retained_target') or item.get('observed_boundary')):
                item['preserve'] = keep.get('retain')
            item['response'] = detail.get('cloth') or row.get('blocked')
        else:
            item['response'] = detail.get('restore_response')
        plan = row.get('mandate') or {}
        item['planned'] = plan.get('mechanism') or row.get('expected')
        # A shortened historical summary must not turn a matching prefix into
        # a repeat or hide a literal replay. Read the complete signed mechanism.
        if item['outcome']=='failure_observed' and item['prediction']=='contradicted':
            folder=home/('parallel' if lane=='B' else '')/'runs'/f"{int(row['id'][1:]):06d}"
            try:
                if c.read(folder/'verified.json')['launch']==c.sha(folder/'launch.json'):
                    item['planned']=(c.read(folder/'launch.json').get('mandate') or {}).get('mechanism')
            except (OSError, ValueError, KeyError, TypeError):
                item['planned']=None
        tested.append({k:v for k,v in item.items() if v is not None})
    return tested


def _views(folder, launch, run):
    """Only read the same signed decision stream used in closure verification."""
    try:
        m = c.read(folder/'launch.json')
        v = c.read(folder/'verified.json')
        if (folder.is_symlink() or not v['valid'] or not v['closed_valid']
                or not (m['run'] == v['run'] == run)
                or any(m[k] != launch[k] for k in ('lane','series','cp3','image','friction','seed'))
                or any((folder/k).exists() for k in ('dispute.json','error.json','quarantine.json'))
                or v['launch'] != c.sha(folder/'launch.json')
                or v['decisions'] != c.sha(folder/'decisions.jsonl')):
            return {}
        return {d['at']:d for d in c.lines(folder/'decisions.jsonl')}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def build(home, launch, slots, history):
    """All keys remain addressable. Group equivalent observations for prompt size."""
    lane = launch['lane']
    root = home/('parallel' if lane=='B' else '')/'runs'
    outcomes_log = history.get('outcomes',[])
    tried = {x['origin'] for x in outcomes_log if x.get('origin')}
    start = history.get('start','')
    tried.add(_local(start,lane))
    grouped = defaultdict(list)
    pairs = defaultdict(list)
    observations = {}
    book = {}
    for key, s in slots.items():
        job, tick = s['id'], s['at']
        if key != f'{job}@{tick}':
            continue
        grouped[job,s.get('stage'),s.get('support'),key not in tried].append(tick)
        if job not in book:
            book[job] = _views(root/f'{job:06d}',launch,s.get('run'))
        d = book[job].get(tick)
        if not d or d.get('effect') == 'slipped':
            continue
        left, right = d.get('left_state'),d.get('right_state')
        if all(x in ('enveloped','held') for x in (left,right)):
            pairs[job,left,right].append(tick)
    # Include outcomes after the actual candidate rather than the earlier action
    # described at that same boundary. Never assign the next command's effect at a save.
    for (job,left,right), ticks in pairs.items():
        rows = book[job]
        for tick in sorted({min(ticks),max(ticks)}):
            d = rows[tick]
            nxt = min((i for i in rows if i>tick),default=None)
            obs = dict(test=memory._obs(d.get('physical_test') or d.get('intent') or '',96))
            if nxt is not None and not d.get('close_run'):
                after = rows[nxt]
                obs.update(until=nxt,effect=after.get('effect'),goal=after.get('goal_delta'),
                           response=memory._obs(after.get('goal_evidence') or after.get('change') or '',125))
            observations[f'{job}@{tick}'] = obs
    partial=[i for i in book if (root/f'{i:06d}'/'interrupted.json').is_file()]
    return dict(guide=GUIDE,interrupted_observations_only=partial,
                catalog_columns=['job','stage','reported_support','untried','ticks'],
                catalog_groups=[[*k,sorted(t)] for k,t in grouped.items()],
                pair_columns=['job','reported_left','reported_right','ticks'],
                pair_candidates=[[*k,sorted(t)] for k,t in pairs.items()],
                examples=observations)


def keys(readings):
    rows = readings.get('transfer_options',{}).get('catalog_groups',[])
    return {f'{job}@{tick}' for job,_,_,_,ticks in rows for tick in ticks}
