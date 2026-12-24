"""Recover a simulation or program fault without reporting it as a failed skill."""
import traceback
from pathlib import Path
from . import common as c, nemesis


def record(job, plan, exc):
    last = traceback.extract_tb(exc.__traceback__)[-1]
    site = [type(exc).__name__, Path(last.filename).name, last.name, last.lineno]
    launch = c.read(job/'launch.json', {})
    incident = dict(site=site, kind='runtime', run=launch.get('run'),
                    package=launch.get('package'), lane=c.LANE,
                    at=c.marker().get('step') if launch else None,
                    source=nemesis.origin(plan.get('source')), plan=plan,
                    cause='Unreviewed runtime exception. No physical verdict or milestone.')
    c.write(job/'runtime-fault.json', incident)


def _alternatives(prior, incident):
    # The failed run and its provisional frames can never enter the catalog.
    from .review import catalog
    current=c.read(prior/'launch.json',{})
    if not current or current.get('lane')!=c.LANE:return []
    items=catalog(prior)
    def rank(slot):
        status=slot.get('support')
        stage=slot.get('stage')
        task=stage in ('arms','grasp','sleeves','head','finish')
        return (task,status in ('arms','both'),stage=='wrists',slot['id'],slot['at'])
    return sorted((s for s in items.values() if s['id']<int(prior.name)), key=rank,reverse=True)


def recover(prior, validate):
    """Keep the exact validated source first. Exclude origins in an unresolved identical fault chain."""
    incident=c.read(prior/'runtime-fault.json')
    if incident['lane']!=c.LANE:raise ValueError('Cross-lane recovery')
    plan=incident['plan']
    origin=plan.get('source')
    rejected={}
    cursor=prior
    while True:
        cursor=prior.parent/f'{int(cursor.name)-1:06d}'
        old=c.read(cursor/'runtime-fault.json',{})
        if not old or old['site']!=incident['site'] or old['package']!=incident['package']:break
        rejected[old['source']]='same unresolved runtime fault'
    def acceptable(s):
        key=nemesis.origin(s)
        if key in rejected:return False
        if s:
            try:validate(s)
            except nemesis.BAD as exc:
                rejected[key]=str(exc)[:160]
                return False
        return True
    if not acceptable(origin):
        origin=next((s for s in _alternatives(prior,incident) if acceptable(s)),None)
        if not origin:
            c.write(prior/'recovery-status.json',dict(state='no validated substitute',rejected=rejected))
            return
    same=nemesis.origin(origin)==incident['source']
    # A mandate or frozen test signed by an older parent is never silently re-attributed.
    test=plan.get('test') or {}
    adaptive=test.get('mode','adaptive')=='adaptive'
    keep=same and adaptive
    lessons=list(plan.get('lessons') or []) if keep else []
    lessons.append(dict(runtime_recovery='Technical interruption, no physical verdict. Verify the restored geometry and actual tool and fabric response before relying on it.' if origin else
                        'Interrupted fresh start. Reobserve the table and acquire both hem corners.',
                        next_experiment='Protect observed gains. Compare a distinct mechanism to an upstream change.'))
    stage=(origin or {}).get('stage')
    target=('forearms' if stage in ('arms','grasp') else 'both_wrists' if stage=='wrists' else 'opening')
    path=plan.get('path') if same else ('late' if c.read(c.job_id(origin['id'])/'launch.json')['route']=='compact' else 'early')
    new=dict(source=origin,lessons=lessons,path=path,
             test=(dict(test,slot=nemesis.origin(origin)) if keep and test else
                   dict(mode='adaptive',target=target,slot=nemesis.origin(origin))),
             technical_recovery=dict(prior=int(prior.name),incident=c.sha(prior/'runtime-fault.json')))
    c.write(prior/'recovery-status.json',dict(state='revalidated',selected=nemesis.origin(origin),
        rejected=rejected,deferred_test=None if adaptive else test,plan=new))
    return new
