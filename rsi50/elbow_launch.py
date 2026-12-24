"""Enforce the operator's post-entry floor at an actual A/B launch boundary."""
import time
from . import common as c, nemesis as n

def checked(job,plan,lane,validator):
    from . import post_wrap
    src=plan.get('source')
    if post_wrap.eligible(job,src):
        try:
            validator(src)
            return plan
        except (OSError,KeyError,ValueError,TypeError,IndexError):
            pass
    # Do not silently turn a frozen comparison or a new explicit operator plan
    # into a different test. Their prerequisites must be repaired independently.
    if ((plan.get('test') or {}).get('mode') in ('active_test','independent') or
        any(isinstance(r,dict) and r.get('operator_update') and not r.get('exchange_lineage')
            for r in plan.get('lessons') or [])):
        return
    rejected={n.origin(src)}
    while True:
        slot=post_wrap.fallback(job,lane,exclude=rejected)
        if not slot or n.origin(slot) in rejected:return
        rejected.add(n.origin(slot))
        if not post_wrap.eligible(job,slot):continue
        try:validator(slot)
        except (OSError,KeyError,ValueError,TypeError,IndexError):continue
        return dict(source=slot,path='early',lessons=[],post_wrap_recovery=True,
                    test=dict(mode='adaptive',target='forearms',slot=n.origin(slot)))

def require(job,src):
    from . import post_wrap
    if not post_wrap.eligible(job,src):
        raise ValueError('Missing verified local post-entry origin. No reset or pre-entry recovery.')

def plan_for(job,plan,lane,validator):
    if plan.get('paired_diagnostic'):
        from . import runner
        if lane!='B':return
        try:runner.diagnostic_slot(job,plan)
        except n.BAD:return
        return plan
    candidate=checked(job,plan,lane,validator)
    if candidate is plan:
        from . import ab_launch, post_wrap
        test=plan.get('test') or {}
        if (ab_launch.PACKAGE in (c.HOME/'code-v30',c.HOME/'code-v31',c.HOME/'code-v32',c.HOME/'code-v33',c.HOME/'code-v34',c.HOME/'code-v35',c.HOME/'code-v36',c.HOME/'code-v37') and plan.get('technical_recovery')
                and test.get('mode')=='adaptive' and test.get('target') not in post_wrap.TARGETS
                and not plan.get('mandate')):
            # An alternate runtime source at 'wrists' can already carry two
            # observed wraps. Do not reconstruct entry as its next objective.
            return dict(plan,test=dict(test,target='forearms'))
        return plan
    record=dict(job=int(job.name),previous=n.origin(plan.get('source')),at=time.time(),
                next_slot=n.origin(candidate['source']) if candidate else None,
                reason='Only verified post-entry origins are enabled.')
    prior=c.read(c.BASE/'origin-guard.json',{})
    if prior.get('job')!=int(job.name) or prior.get('next_slot')!=record['next_slot']:
        c.write(c.BASE/'origin-guard.json',record)
        c.add(c.BASE/'origin-guard.jsonl',record)
    return candidate


def objective(lane):
    if lane=='A':
        return ('Use the existing closed purchases. With the right gain protected, lead the left '
                'panel toward the left elbow. Let the right follow only to ease the span. '
                'Judge the left blue front and lower return against the same stripes through settling.')
    return ('Protect R0 and the right sleeve path. Test R1 relief alone with both closed, R0 fixed, '
            'then settle. Only after independent current unloading, load, clearance and a save, '
            'exchange only R1 for a blue-backed upper yellow bite just right of center from above. '
            'Require fresh upper_ready, a saved isolated close and independent blue coupling. '
            'Use the new load path to advance the left side. Never force or repeat a good exchange.')


AFTER=('Once the left catches up, balance retained travel on both forearms. When seated, '
       'preserve the elbows and feed the front central panel for the sleeves, then neckline, '
       'shoulders and V. Keep later gains. No inherited support or release. No reset.')
PREDICTION=('Left blue and lower material pass the same stripes and stay after easing, '
            'without losing right coverage. Later judge both elbows and distinct sleeve exits.')
FALSIFIER=('Jaw or trim travel alone, recoil, lost purchase, unrelieved tension, or loss of '
           'coverage. Change the load path, delivery or local post-wrap origin.')


def initial(job,lane,at=None):
    """A direct operator plan. The caller verifies its state bundle before launch."""
    from . import post_wrap
    if lane!=post_wrap._lane(job) or lane not in post_wrap._PINNED:return
    parent=post_wrap._PINNED[lane][0]
    if int(job.name)!=parent+1 or at is not None and type(at) is not int:return
    try:
        available=post_wrap._index(job,parent)
        if at is None:at=max(available)
        src=available[at]
        if src['run']!=post_wrap._PINNED[lane][1] or not post_wrap.eligible(job,src):return
    except post_wrap._BAD:return
    goal=objective(lane)
    trigger=('Fresh closed response, clearance and actual coverage on both arms. '
             'Reassess loss or a changed layer before proceeding.')
    lesson=dict(operator_update=f'HITL {lane}{parent+1:03d} from {lane}{parent:03d}@{at}. '+goal,
                post_wrap_only=True,upper_mission='overhead-v28',retain_wrap=True,rear_entry=True,
                exchange_goal='R1',left_priority=True,continuation=AFTER,
                prediction=PREDICTION,falsifier=FALSIFIER)
    value=('Advance the left elbow using current purchases while protecting right coverage.'
           if lane=='A' else 'Test a single safe R1 exchange to unload the stalled left panel while preserving R0.')
    test=dict(mode='adaptive',target='forearms',slot=n.origin(src),parent_run=src['run'],
              trigger=trigger,prediction=PREDICTION,disproof=FALSIFIER,value=value)
    return dict(source=src,path='early',lessons=[lesson],test=test,operator_update=True)


# The exceptions are tied to two individual child, parent and tick triples.
DIRECT = {'A':(42,41,27),'B':(54,53,89)}
WORKING = (56,53,89)
WORKING_DIGEST = '4139cf804b7f44bd1df2dd0621df2577445a9c375a96329a2403dd543eda6929'
WORKING_FRAME = '9c6a7b3c902fefd8fe9ea25ba61d37b1b0ecb610ad52f2d29427e05e4ee2952b'
WORKING_RULE = ('After verified bilateral coverage, keep working support unless any of the five '
                'current views directly shows a fist or wrist outside the displaced bottom opening. '
                'Hidden underside, missing depth or stripe visibility alone must not trigger a wrist '
                'retest, stall or branch. Distinguish a grip slip. No load, held or score credit.')
DIRECT_TARGET = ('Protect R0 on the left. From above, seek a distinct blue-backed point of the '
                 'long yellow upper lip just right of center. Preserve a working grip. '
                 'Recheck actual purchase and both wraps after settling. Then lead the left feed.')
DIRECT_FOLLOW = (DIRECT_TARGET+' The initial R1 release does not carry over. Follow normal fresh '
                 'independent relief, anchoring, saved single-grip and route checks. Never repeat '
                 'a release to reproduce an earlier step.')
WORKING_FOLLOW = (WORKING_RULE+' Protect R0. Continue the current exchange phase. Verify R1 '
                  'disengagement before withdrawal, approach the backed central right lip from above, '
                  'save and close only on a verified live target. Test coupling, then advance the left '
                  'panel and balance both sides. Keep later progress. No inherited opening authority.')


def _spec(job,lane):
    if lane=='B' and job.name==f'{WORKING[0]:06d}':return WORKING
    return DIRECT[lane]


def _same_bite(src):
    return src.get('digest')==WORKING_DIGEST and src.get('frame')==WORKING_FRAME


def _direct_source(lane,source):
    from . import post_wrap
    return bool(lane in DIRECT and source and source.get('id')==DIRECT[lane][1]
                and source.get('run')==post_wrap._DIRECT_PINS[lane][1]
                and source.get('stage')=='wrists' and type(source.get('at')) is int
                and source['at']==DIRECT[lane][2] and source.get('digest')
                and all(source.get(k,lane)==lane for k in ('lane','parent_lane')))


def direct_initial(job,lane,at=None):
    """One initial assignment per lane. The physical bundle still passes runner.validated."""
    from . import post_wrap
    if lane not in DIRECT or post_wrap._lane(job)!=lane:return
    child,parent,tick=_spec(job,lane)
    if at is None:at=tick
    if job.name!=f'{child:06d}' or type(at) is not int or at!=tick:return
    try:
        src=post_wrap._index(job,parent)[at]
        if not _direct_source(lane,src) or src['at']!=at or not post_wrap.eligible(job,src):return
    except post_wrap._BAD:return
    trigger=('At the first restored observation, if both arms remain covered and left R0 is secure, '
             'SAVE AND OPEN R1 DIRECTLY with R0 fixed. Stop on uncertainty, unsafe release or slip.')
    goal=(f'HITL {lane}{child:03d} from {lane}{parent:03d}@{at}. '+trigger+' Use this exception once. '
          'Do not wait for a target or a load test before opening. No held, bilateral or load claim. Settle. '
          'Verify actual pad separation, disengagement and retained wraps before moving. '
          'Withdraw clear, rise over the arm and approach from above. Save and close in isolation '
          'only on a verified target. '+DIRECT_TARGET)
    prediction=('R0 and both wraps stay through R1 separation. A new center bite couples to blue '
                'under a real test. '+PREDICTION)
    lesson=dict(operator_update=goal,post_wrap_only=True,upper_mission='overhead-v28',
                retain_wrap=True,rear_entry=True,exchange_goal='R1',left_priority=True,
                direct_center=True,direct_release=[child,parent,at],continuation=AFTER,
                prediction=prediction,falsifier=FALSIFIER)
    if (child,parent,tick)==WORKING:
        if not _same_bite(src):return
        trigger=('On the first restored observation check all five views. If no direct exit, R0 is '
                 'secure and release safe, SAVE AND OPEN R1 DIRECTLY with R0 fixed.')
        lesson.update(working_support=True,operator_update=(
            'HITL B056 from B053@89. '+trigger+' Repeat the isolated B054 opening once. '
            'Do not wait for a target or load test before opening. Use one R1 opening tick only, '
            'then neutral settling. Protect against real slip or danger. '+WORKING_FOLLOW))
    test=dict(mode='adaptive',target='forearms',slot=n.origin(src),parent_run=src['run'],
              trigger=trigger,prediction=prediction,disproof=FALSIFIER,value=DIRECT_TARGET)
    return dict(source=src,path='early',lessons=[lesson],test=test,operator_update=True)


def direct_assignment(job,lane,test,row,src):
    """Launch metadata only. Live restore checks must authorize the individual action."""
    from . import post_wrap
    ids=row.get('direct_release')
    if lane not in DIRECT:return False
    spec=_spec(job,lane)
    return bool(job.name==f'{spec[0]:06d}' and post_wrap._lane(job)==lane
                and _direct_source(lane,src)
                and row.get('direct_center') is True and 'exchange_lineage' not in row
                and ids==list(spec) and all(type(x) is int for x in ids)
                and (spec!=WORKING or row.get('working_support') is True and _same_bite(src))
                and test.get('slot')==n.origin(src) and test.get('parent_run')==src['run']
                and test.get('mode')=='adaptive' and test.get('target')=='forearms'
                and post_wrap.left_priority(dict(lane=lane,lessons=[row],test=test,source=src)))


def _center_was_linked(job,src):
    """Exact historical physical frame only. Re-test the grip, never restore its permissions."""
    from . import axis_audit, upper_origins
    try:
        folder=job.parent/f"{src['id']:06d}"
        from . import post_wrap
        lane=post_wrap._lane(job)
        _,d=axis_audit._index(folder,None,lane)[src['at']]
        p=upper_origins._packet(folder,lane,d) or {}
        bc=p.get('bilateral_check') or {}
        test=((bc.get('exchange') or {}).get('repinch') or {}).get('R1') or {}
        tick=test.get('tested')
        return ((bc.get('center_exchange') or {}).get('stage')=='linked'
                and type(tick) is int and 0<tick<=src['at'])
    except n.BAD:
        return False


def continue_mission(job,lane,test,lessons,source):
    """Called by the adaptive route after review lineage verification."""
    from . import post_wrap
    if (lane not in post_wrap._PINNED or lane!=post_wrap._lane(job)
            or test.get('mode')!='adaptive' or not source or not lessons
            or not isinstance(lessons[0],dict) or source.get('parent_lane',lane)!=lane):
        return lessons
    row=lessons[0]
    if row.get('exchange_goal')!='R1':return lessons
    anchor=post_wrap._PINNED[lane][0]+1
    if int(job.name)<anchor:return lessons
    lineage=row.get('exchange_lineage') or {}
    center=working=False
    if lineage:
        # carry() already checked this origin against the pinned case book,
        # prior signed review and next test. Re-read only that immutable launch.
        try:
            origin=lineage['origin']
            if (type(origin) is not int or not anchor<=origin<int(job.name)
                    or lineage['lane']!=lane or lineage['previous']!=int(job.name)-1):return lessons
            path=job.parent/f'{origin:06d}'/'launch.json'
            if path.is_symlink() or c.sha(path)!=lineage['launch']:return lessons
            direct=c.read(path)
            if (direct['id']!=origin or direct['lane']!=lane or direct['series']!=post_wrap.SERIES
                    or not post_wrap.left_priority(direct)):return lessons
            center=direct_assignment(path.parent,lane,direct['test'],direct['lessons'][0],direct.get('source'))
            working=post_wrap.working_support(direct) and (center or
                     (origin==57 and direct['lessons'][0].get('seated_close') is True))
        except n.BAD:return lessons
    elif row.get('mission_source')!='deployment' and row.get('left_priority') is not True:
        # A new explicit instruction takes precedence over the campaign default.
        return lessons
    head=dict(row,left_priority=True)
    if not post_wrap.left_priority(dict(lane=lane,lessons=[head],source=source,test=test)):return lessons
    if lineage or row.get('mission_source')=='deployment':
        head.pop('direct_release',None)
        head.pop('direct_center',None)
        head.pop('working_support',None)
        if row.get('mission_source')=='deployment' and lane=='B' and int(job.name)>WORKING[0]:
            from . import ab_launch
            working=ab_launch.PACKAGE in (c.HOME/'code-v32',c.HOME/'code-v34')
        if working:
            center=True
            head['working_support']=True
        if center:head['direct_center']=True
        head.update(operator_update=DIRECT_FOLLOW if center else objective(lane),continuation=AFTER)
        if row.get('mission_source')=='deployment':head.pop('next_experiment',None)
    head.pop('center_recheck',None)
    if (lane=='B' or center) and source['id']>=anchor and _center_was_linked(job,source):
        head['center_recheck']=True
        head['operator_update']=('The previous R1 center grip is a candidate. Keep both closed and '
            'recheck the same blue-backed contact in this restoration. No second exchange merely '
            'to repeat the assignment. Protect R0. No inherited permission or load.')
    if source.get('stage') in ('sleeves','head','finish'):
        head['operator_update']=('Confirm the present sleeve and elbow gains. Do not re-create '
            'earlier contacts or exchange a working grip. Help the left side only where still needed.')
        head['continuation']=AFTER
    if working:
        head['operator_update']=(WORKING_RULE+' '+head['operator_update']
                if head.get('center_recheck') or source.get('stage') in ('sleeves','head','finish')
                else WORKING_FOLLOW)
    return [head,*lessons[1:]]
