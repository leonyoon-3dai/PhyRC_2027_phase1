"""Overhead campaign. A saved visual pair bounds the search, never authorizes load.

The runtime still authenticates the actual state bundle and tests the new restore.
Only the operating lane's numbered directory is considered, including for recovery.
"""
from pathlib import Path

from . import common as c, axis_audit, experience
from .layout import SERIES

RULES = """Operator constraint overrides all reset suggestions. Use only listed local post-wrap saves.
No reset, entry, pickup or transport restart. Compare reset as a hypothetical cost only. Even after
dressing, full replay from zero needs separate operator approval. Preserve both observed wraps.
Skip achieved lifts. Follow the current transfer assignment and protect later gains. Earlier failures
are lessons only. Freshly verify retention, unloading and opening safety. Change the failed mechanism."""
REVIEW = RULES + """
Choose a listed local job@tick. Target forearms, sleeves, neck or full_dress. The reset field is
comparison only and never selectable. A current save also needs this trial's verified restore."""
PENDING = """
If no previous job is listed AND no verified current save is available, complete the review
without a launch. Set selected_slot='none', strategy.replace=true, origin_review.choice='gain',
gain.slot='none', reset.slot='reset' as comparison only, next_mode='adaptive'. Explain the
missing evidence. Do not label an uncertain restore verified to obtain a candidate."""
TARGETS = ('forearms','sleeves','neck','full_dress')
_STAGES = ('wrists','arms','grasp','sleeves','head','finish')
_BAD = (AttributeError, KeyError, IndexError, OSError, TypeError, ValueError)
_IMAGE = 'sha256:e29bb5bd2a8b9ea2cdda31597ae8bb1a03f79f599dc67b35c285079535a69051'
_ANCHORS = {'A':(37,72),'B':(50,36)}
# Two operator-stopped v29 trials. A stop is never evidence of success.
# The independent post-run review, restore probe, source hash and same-frame
# visual pair are still required. The terminal save has no accepted decision.
_PINNED = {
    'A':(40,'dev18207_aa1bac1aff6d',272,
         '8696f45ad81b54e593a7932c6517cd969d578c892c5770d02490861545c7c109',
         'ff88b8d1c37eb11b4e9017daddfd01397628478d155f24263e51d0c1321adcaf'),
    'B':(52,'dev18207_7ad255b999fc',257,
         '2caa8e732232af4f41c621cb00536d18d4bd6f5b387ea239bbd0784892f76f26',
         'a6afacbae63bee70df22913e5b8718892fa5a3e3c0acb6263e7e3eb2d40f0742')
}
# Preserve both v29 anchors. These stopped v30 archives have the same
# requirements. Only reviewed observations can enter a later catalog.
_DIRECT_PINS = {
    'A':(41,'dev18207_83c6ffa34fe4',92,
         '5d7e7a30daeb632b74369d7236e1bd88c07f57a8aee83af76f748c61b5bb7fd7',
         '8d41d09f934204bf1fb42ccc7106fa75114bf085740f8dde1ca7a359fc017aee'),
    'B':(53,'dev18207_5bacfeed4acc',106,
         '18bd37df3f5765e05f2d28e02fc1ff8bf625a0e9ed187c940affca5c36f73fd5',
         '22117daaa482f03e745f4bfc7bd68b34e219ef28f067c38145ae7f454e893747')
}


_A42=(42,'dev18207_679f4c260fae',261,
      '535cf6c8036fe359b2713228ea36aed9f866ee4e4d244c36fc4e9c10e7231b84',
      '635b0aaac5e5124c54322d8159d7b8d165cc171eec93301bdb17ba64c1d2e409')


_B56=(56,'dev18207_f2a600a531d3',417,
      'e1c51347cdd954dba6c0a7d6ed10d328b87973066226ab7287829fb8fb3a04c5',
      '23de3a1ca3100bf6aa5a1eb811b56da7491fd6b589c306080e85d115824dc9cd')


# The two reviews describe the original handoffs, never the current load.
_A43=(43,'dev18207_b22f0bfec942',209,
      '2ab1f2e9b3c70ff7e81e9af09c8e407608c899fc614a0abc8dae8664742de406',
      '3bf80c3ca3f7c2cf0721e989f7c075079caecf4397f4cfdc93e0cf131e98290f')


_B57=(57,'dev18207_e86e92d137ca',152,
      '2c0ecdabd325a93b35118522a5ad03943ee391746cb5c106b2c945fffadc787b',
      '431b0114870013e405189b4a8c459e8e5ddfd1ae7664ecc92fb66b1ea493caeb')


def paired_assignment(job,lane,source,row,test):
    """Bind a closed diagnostic to one local restore. Never transfer release authority."""
    if lane not in _PAIR_SOURCES or not source:return False
    n,at,digest=_PAIR_SOURCES[lane]
    return (row.get('paired_lift') is True and Path(job).name==f'{n+1:06d}'
            and source.get('id')==n and source.get('at')==at and source.get('stage')=='wrists'
            and source.get('digest')==digest and source.get('run')==_pin(lane,n)[1]
            and test.get('mode')=='adaptive' and test.get('slot')==f'{n}@{at}'
            and test.get('target')=='forearms' and test.get('parent_run')==source.get('run')
            and not any(k in row for k in ('working_support','direct_center','direct_release',
                        'center_recheck','center_shift','seated_close','exchange_lineage'))
            and left_priority(dict(lane=lane,lessons=[row],source=source,test=test)))


_PAIR_SOURCES={'A':(43,155,'616feadafc275124ff05e1647e35e8809785da46c82bb03402e231880f20f06b'),
               'B':(57,131,'d44b745ef4823f6f59285b177587b6be4c61081ad857d82299b096a05a5a24b6')}


def _pin(lane,number):
    if lane=='B' and number==_B57[0]:return _B57
    if lane=='A' and number==_A43[0]:return _A43
    if lane=='B' and number==_B56[0]:return _B56
    if lane=='A' and number==_A42[0]:return _A42
    return _DIRECT_PINS[lane] if number==_DIRECT_PINS[lane][0] else _PINNED[lane]


def left_priority(m):
    head=(m.get('lessons') or [None])[0]
    return bool(isinstance(head,dict) and head.get('left_priority') is True
                and head.get('post_wrap_only') is True and head.get('operator_update')
                and head.get('retain_wrap') is True and head.get('rear_entry') is True
                and head.get('upper_mission')=='overhead-v28' and head.get('exchange_goal')=='R1'
                and m.get('lane') in _ANCHORS and (m.get('test') or {}).get('mode','adaptive')=='adaptive'
                and (m.get('restore_from') or m.get('source') or {}).get('parent_lane',m['lane'])==m['lane'])


def _stopped(folder,m):
    n,run,t,launch,slots=_pin(m['lane'],m['id'])
    return (m['id']==n and m['run']==run and c.sha(folder/'launch.json')==launch
            and c.sha(folder/'checkpoints.json')==slots
            and c.read(folder/'interrupted.json')==dict(type='user_stop',run=run,at=t)
            and c.read(folder/'verified.json')['steps']==t)


def working_support(m):
    """Coverage continuity for an adaptive local B branch, never load or a score."""
    if m.get('lane')!='B' or not left_priority(m):return False
    row=m['lessons'][0]
    num=m.get('id',m.get('job'))
    src=m.get('source') or m.get('restore_from') or {}
    return (type(num) is int and num>=56 and row.get('working_support') is True
            and row.get('direct_center') is True and src.get('stage') in _STAGES
            and src.get('lane','B')=='B')


def _continuous(folder):
    """A real exposure invalidates continuity until a fresh observed pair."""
    kept=set()
    covered=True  # The parent was already verified for post-wrap launch.
    for d in c.lines(folder/'decisions.jsonl'):
        if observed(d):
            covered=True
        elif any(d.get(s+'_wrap')=='outside' or d.get(s+'_state')=='lost'
                 or d.get(s+'_exposure_view')!='none' for s in ('left','right')):
            covered=False
        if (covered and d.get('stage') in _STAGES and all(
            d.get(s+'_wrap') in ('covered','cuff','occluded','uncertain')
            and d.get(s+'_state') in ('enveloped','held','unknown') and (d.get(s) or '').strip()
            for s in ('left','right'))):
            kept.add(d['at'])
    return kept


def review_rules(rules):
    """Keep the comparison schema, drop contradictory legacy instructions."""
    rules=rules.replace(", or 'reset' to start at zero for reproduction or a fresh strategy","")
    rules=rules.replace('Use reset for reproducing successful branches.', '')
    rules=rules.replace('Support ONE wrist first and retain it while introducing the other.', '')
    rules=rules.replace('including opening presentation, carry or pickup from reset if useful.',
                        'within the post-wrap interval.')
    rules=rules.replace('or reset for a new run.', 'never reset.')
    rules=rules.replace('only repeats the same ineffective test, choose reset.',
                        'only repeats the same ineffective test, change the mechanism.')
    rules=rules.replace('across automatic branches and resets.', 'across automatic post-wrap branches.')
    rules=rules.replace('compare changing the entry or resetting.', 'compare a new post-wrap contact.')
    return rules+'\n'+REVIEW


def enabled(launch):
    """Do not reinterpret an archived v28 review or activate on a foreign lane."""
    if (launch or {}).get('series')!=SERIES or launch.get('lane') not in _ANCHORS:
        return False
    rows=launch.get('lessons') or []
    return ('post_wrap.py' in (launch.get('policy') or {}) or
            bool(rows and isinstance(rows[0],dict) and rows[0].get('post_wrap_only') is True))


def _lane(job):
    return 'B' if job.parent.parent.name=='parallel' else 'A'


def observed(d):
    """Two affirmative anatomical readings in this frame, never accumulated hints."""
    if d.get('stage') not in _STAGES:return False
    for side in ('left','right'):
        if (d.get(side+'_state') not in ('enveloped','held') or
                d.get(side+'_wrap') not in ('covered','cuff') or
                d.get(side+'_exposure_view')!='none' or not (d.get(side) or '').strip()):
            return False
    return True


def _index(job, n):
    from participant.score_first import wrist_slot
    folder=job.parent/f'{n:06d}'
    lane=_lane(job)
    m=c.read(folder/'launch.json')
    if (folder.is_symlink() or m['series']!=SERIES or m['operator']!='ultra'
            or m['lane']!=lane or m['id']!=n or m['friction']!=.5 or m['seed']!=18207
            or m['cp3']!=wrist_slot.CP3 or m['image']!=_IMAGE
            or experience.dispute_step(folder,m) is not None
            or any((folder/name).exists() for name in ('error.json','quarantine.json'))):
        return {}
    interrupted=(folder/'interrupted.json').exists()
    pin=_pin(lane,n)
    if (interrupted or n==pin[0] and m['run']==pin[1]) and (
            folder==job or not _stopped(folder,m)):return {}
    # A provisional current source may be proposed, but never used until
    # closed, accepted, revalidated here and by runner.validated.
    current=folder==job and not (folder/'closed.json').exists()
    if current:
        start=c.read(folder/'probe.json')['observed_at'] if m['source'] else 0
    else:
        case=experience.case(folder,lane)
        if case['kind']!='candidate':return {}
        start=case['eligible_after']
    index=axis_audit._index(folder,folder if current and not (folder/'verified.json').exists() else None,lane)
    if current and m['source'] and (index.get(start,(None,{}))[1].get('restore_action')!='worked'
            and not any(d['at']==start and d.get('restore_action')=='worked'
                        for d in c.lines(folder/'decisions.jsonl'))):
        return {}
    preserved=_continuous(folder) if working_support(m) else set()
    return {at:s for at,(s,d) in index.items() if at>=start and s['stage'] in _STAGES
            and s.get('digest') and (observed(d) or at in preserved)}


def filter_slots(job,slots):
    """Subset of the upstream integrity-checked local catalog, keyed identically."""
    job=Path(job)
    grouped={}
    keep={}
    for key,slot in slots.items():
        try:
            n=slot['id']
            if (type(n) is not int or type(slot['at']) is not int or not 0<n<=int(job.name)
                    or slot.get('stage') not in _STAGES or key!=f"{n}@{slot['at']}"):
                continue
            if n not in grouped:
                grouped[n]={}
                grouped[n]=_index(job,n)
            if grouped[n].get(slot['at'])==slot:keep[key]=slot
        except _BAD:
            continue
    return keep


def eligible(job,slot):
    """Final pre-launch predicate. Does not require the child directory to exist."""
    try:
        job=Path(job)
        if not slot or type(slot['id']) is not int or not 0<slot['id']<int(job.name):return False
        clean={k:v for k,v in slot.items() if k not in ('trace','root_trace','calibration_trace')}
        return bool(filter_slots(job,{f"{slot['id']}@{slot['at']}":clean}))
    except _BAD:
        return False


def recovery(job,slots):
    """During review the caller already verified the catalog's state bundles."""
    anchor=_ANCHORS[_lane(job)]
    recent=_PINNED[_lane(job)][0]
    prior=(s for s in slots.values() if s['id']<int(job.name))
    return max(prior,key=lambda s:(s['id']>=recent,(s['id'],s['at'])==anchor,s['id'],s['at']),default=None)


def pending(job,slots,answer):
    """Keep an otherwise valid review even if no next launch is possible."""
    return (not recovery(job,slots) and
            (not slots or not answer.get('restore_action_verified') or not answer.get('reviewable')))


def fallback(job,lane=None,exclude=()):
    """Prefer the approved baseline after a fault. Never synthesize a reset."""
    job=Path(job)
    lane=lane or _lane(job)
    if lane!=_lane(job) or lane not in _ANCHORS:return
    anchor,at=_ANCHORS[lane]
    # Preserve the reviewed lower-band gain across technical recoveries.
    rejected=set(exclude)
    recent=_PINNED[lane][0]
    for n in dict.fromkeys((*range(int(job.name)-1,recent-1,-1),anchor,*range(recent-1,0,-1))):
        if n>=int(job.name):continue
        try:
            slots=_index(job,n)
            for tick in sorted(slots,key=lambda k:(n==anchor and k==at,k),reverse=True):
                if f'{n}@{tick}' not in rejected:return slots[tick]
        except _BAD:
            continue
