"""Keep an operator's exchange priority across automatic, same-lane assignments.

The control lineage follows completed reviews, not the checkpoint family.
A reset or selecting an earlier checkpoint changes the observed state, never
the feedback origin. This module cannot set a grip or a support verdict.
"""
from . import common as c, cross_origin, experience, nemesis
from .layout import SERIES
from .wrap_history import parent_wrap_observed


def _update(rows):
    return next((x for x in rows if isinstance(x, dict) and x.get('operator_update')), None)


def _record(job, lane, cases, scope):
    """Use only launches included by experience.freeze in this job's local scope."""
    ref = lane + job.name
    case = cases[ref]
    m = c.read(job/'launch.json')
    if (job.is_symlink() or m['lane'] != lane or m['series'] != SERIES or
            m['id'] != int(job.name) or m['run'] != case['run'] or
            m['operator'] != 'ultra' or case['scope'] != scope or
            [m[k] for k in ('cp3','image','friction','seed')] != scope or
            c.sha(job/'launch.json') != case['launch'] or experience.dispute_step(job,m) is not None or
            any((job/f).exists() for f in ('quarantine.json','interrupted.json','error.json'))):
        raise ValueError('Unverified exchange lineage')
    return m, case


def _direct(m, row, job):
    goal = row.get('exchange_goal')
    if (goal not in ('R0','R1') or row.get('rear_entry') is not True or
            not isinstance(row.get('operator_update'), str) or not row['operator_update'].strip()
            or m['test']['mode'] != 'adaptive' or 'exchange_lineage' in row):
        return
    src = m.get('source') or {}
    if (any(src.get(k,m['lane']) != m['lane'] for k in ('lane','parent_lane'))
            or m['lane']=='B' and src.get('run')==cross_origin.A036):
        if (m['lane']!='B' or m['id']!=50 or src.get('run')!=cross_origin.A036
                or row.get('upper_mission')!='overhead-v28' or row.get('retain_wrap') is not True
                or not cross_origin.imported_source(src,'B') or cross_origin.parent(job,m) is None):
            return
    # Old per-job selectors identify the originating assignment only.
    for key, tool in (('left_first','R0'),('right_first','R1')):
        if key in row:
            ids = row[key]
            if (goal != tool or ids != [m['id'],src.get('id'),src.get('at')] or
                    not all(type(x) is int for x in ids)):
                return
    return goal


def _origin(job, lane, cases, scope):
    """Frozen intervening tests keep their own policy. They cannot author an update."""
    m, case = _record(job,lane,cases,scope)
    while m['test']['mode'] in ('independent','active_test'):
        parent = m['test']['parent_run']
        job = job.parent/f"{m['id']-1:06d}"
        m, case = _record(job,lane,cases,scope)
        if parent != m['run']:
            raise ValueError('Misdirected intervening test')
    row = _update(m['lessons'])
    if not row:
        return None, None, False, False, False
    if 'exchange_lineage' in row:
        # A prior synthetic reminder may point only to a direct, verified
        # operator assignment. Do not recurse through copied free text.
        link = row['exchange_lineage']
        anchor = link['origin']
        prior = m['id']-1
        if (type(anchor) is not int or not 0 < anchor < m['id']
                or link['lane'] != lane or link['previous'] != prior
                or link['review'] != cases[f'{lane}{prior:06d}']['review']):
            raise ValueError('Invalid operator origin')
        job=job.parent/f'{anchor:06d}'
        m, case = _record(job,lane,cases,scope)
        if row['exchange_lineage']['launch'] != case['launch']:
            raise ValueError('Changed operator origin')
        direct = _update(m['lessons']) or {}
        if row.get('exchange_goal') != direct.get('exchange_goal'):
            raise ValueError('Changed exchange goal')
        row = direct
    return (_direct(m, row, job), case, row.get('retain_wrap') is True,
            row.get('upper_mission')=='overhead-v28',row.get('post_wrap_only') is True)


def _observation(case):
    # Descriptive fields only. Never relay a launch prompt, a snapshot of
    # the grippers, a support bit, a guard approval or a proposed action.
    item = dict(ref=case['id'])
    if case['kind']=='restore_only':
        item['restore_mismatch'] = case['restore_diagnostic']['mismatch']
    else:
        obs = case['observations']
        item.update(progress=obs['observed_progress'], obstacle=obs['blocked_by'])
    return item


def carry(job, lane, source, plan, test, lessons, pinned):
    """Add one reminder to the live lessons only, leaving signed plans unchanged."""
    if (lane not in ('A','B') or test.get('mode')!='adaptive' or
            plan.get('operator_update') or plan.get('external_origin') or
            _update(lessons) or _update(plan.get('lessons') or ()) or
            (source or {}).get('parent_lane',lane)!=lane):
        return lessons
    try:
        previous = job.parent/f'{int(job.name)-1:06d}'
        book = pinned['book']
        scope = book['scope']
        cases = {r['id']:r for r in book['cases'] if r['id'] not in pinned.get('excluded',{})}
        m, recent = _record(previous,lane,cases,scope)
        # A checkpoint can originate in any earlier episode. Only this
        # lane's immediately preceding review can supply the next assignment.
        # strategy_director.assign drops all slot-specific fields if the
        # suggested source was discarded. Only accept that exact reset form
        # when the sealed next_test also names reset and the same target.
        reset = (source is None and set(test)=={'mode','target','slot'} and not plan.get('mandate'))
        if ((not reset and test.get('parent_run') != m['run']) or test.get('slot') != nemesis.origin(source)
                or plan.get('test') != test):
            return lessons
        goal, origin, retain, overhead, post_wrap = _origin(previous,lane,cases,scope)
        if not goal:
            return lessons
        parent, receipt = nemesis.protect(previous)
        expected = receipt['next_test']
        if m != parent or expected['parent_run'] != m['run'] or receipt['review'] != recent['review']:
            return lessons
        if expected != test and not (reset and all(expected[k]==v for k,v in test.items())):
            from . import strategy_director
            if ((plan.get('mandate') or {}).get('decision')!='transition'
                    or not strategy_director.validated_mandate(job,plan,test,source)):
                return lessons
        history = [_observation(origin)]
        if recent['id'] != origin['id']:
            history.append(_observation(recent))
        note = dict(exchange_goal=goal, rear_entry=True,
            operator_update=(
                f'The operator prioritizes {goal} first for upper hem exchange if still needed. '
                'Use either closed grip to prepare a safer load path. Skip an already achieved '
                'purchase only on fresh independent evidence. History grants no support or '
                'opening permission. Recheck both returns, unloading, clearance and the secure '
                'partner before a saved single opening. Follow the rear exit and overhead route. '
                'Change an unsafe or failed approach without forcing the exchange.'),
            exchange_lineage=dict(origin=int(origin['id'][1:]),lane=lane,launch=origin['launch'],
                                  previous=m['id'],review=recent['review']),
            past_observations_only=history)
        if retain:
            note['retain_wrap']=True
            if overhead:
                note['upper_mission']='overhead-v28'
                note['operator_update']+=(' Seek distinct inside grips above both arms on the same upper '
                    'lip with connected blue. Lift the linked panel together over both fists before '
                    'elbowward feed. Preserve real later gains. Change a repeated low or outer contact.')
                if post_wrap:
                    note['post_wrap_only']=True
                    note['operator_update']+=' Branch only from a listed bilateral wrap. No return to pickup or entry.'
            note['operator_update']+=' Protect each observed wrap through occlusion. Recheck actual continuity and settling before any support claim.'
            history=parent_wrap_observed(job,lane,source)
            if history:note['parent_wrap_observed']=history
        return [note, *lessons]
    except nemesis.BAD:
        # Missing, disputed or mismatched provenance cannot grant a new
        # assignment. The normal reviewed adaptive plan remains intact.
        return lessons
