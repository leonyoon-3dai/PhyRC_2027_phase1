"""Re-enter from the observed overhead pose. No grip, support or closure is inherited."""
from . import common as c, nemesis as n, post_wrap, rear_geometry as rg

DIGEST='830580702ea2be33bafb3cccae95abe95c05a183de30cfc617ebc751f64e5c53'
FRAME='446b8e8b3787db2abf0db718c1945955ffe2e3b11d0e8e8b210b08c00942b1af'
ROUTE='4234738dde99ba8a8449f862cd08077aefbd9ad6b147bc36983ac7b1be7587c7'
TARGET=('Keep R0 closed and still. R1 is open overhead. Seek a DISTINCT upper yellow lip with '
        'connected blue, farther toward the left hand. Aim near wearer X +35 mm, just right of '
        'midline. The prior +67 to +89 area did not shift the load path. Reacquire the live '
        'two-view target at every descent, do not follow a different fold back to the right.')
PROBE=('Observe the actual high route, independent R1 separation, secure R0, both wraps and all '
       'clearances. From the verified high pose use one meaningful open R1 lateral alignment '
       'toward the left while still high, with a neutral settling tail. Keep the descent for '
       'after the probe. Report untried at first. Only after actual travel, settled forearm '
       'evidence and fresh_forearms can worked and arms_retained be used. No hold or load claim.')
DESCEND=('Preserve the overhead approach. Align before descending and compensate for pitch-induced '
         'drift. Check the full pad sweep and both returns. If the same backed patch is lost, '
         'obtain a different view from clear space. No blind closure. Require shift_aligned, '
         'clear straddling at pad depth and fresh independent upper_ready. Save, close R1 alone '
         'and settle. Test coupling to blue before a left-led feed. Verify lasting left blue '
         'and lower edge travel against the same stripe, retaining the right gain.')


LEFT=('Leave the left R0 anchored. R1 is open and already high. Follow the SAME long upper '
      'yellow lip closer to the left wrist. Choose two live views with attached blue and a clear '
      'pad sweep. The right tool can cross the wearer midline. Previous bite is excluded. '
      'Keep XY jaw separation above 105 mm and both full assemblies clear. Never chase a hidden fold. ')
def mission(lane):
    return LEFT+('A: seek a clear negative wearer X. After linked lifting ease height and follow the arm slope.'
        if lane=='A' else 'B: prefer negative X. Use the nearest clear leftward site below +10 mm if necessary. '
        'After linked lifting ease span inward with R1 if clear before left-led feed.')


def left_assignment(job,lane,s,row,test):
    if lane not in ('A','B') or not s or not isinstance(row,dict):return False
    return bool(post_wrap._lane(job)==lane and job.name==('000045' if lane=='A' else '000059')
        and (source(s) if lane=='A' else seat_source(s))
        and all(row.get(k) is True for k in ('left_regrip','direct_center','center_shift','seated_close'))
        and (row.get('working_support') is True if lane=='B' else 'working_support' not in row)
        and not any(k in row for k in ('direct_release','exchange_lineage','paired_lift','paired_diagnostic'))
        and test.get('mode')=='adaptive' and test.get('target')=='forearms'
        and test.get('parent_run')==s.get('run') and test.get('slot')==n.origin(s)
        and post_wrap.left_priority(dict(lane=lane,source=s,lessons=[row],test=test)))


def source(s):
    return (isinstance(s,dict) and s.get('id')==42 and s.get('at')==163
            and s.get('run')==post_wrap._A42[1] and s.get('digest')==DIGEST
            and s.get('frame')==FRAME and s.get('stage')=='wrists'
            and s.get('parent_lane','A')=='A' and s.get('lane','A')=='A')


def assignment(job,lane,s,row,test):
    return (lane=='A' and job.name=='000043' and post_wrap._lane(job)=='A'
            and source(s) and row.get('direct_center') is True and row.get('center_shift') is True
            and not any(k in row for k in ('direct_release','working_support','exchange_lineage'))
            and test.get('slot')==n.origin(s) and test.get('target')=='forearms'
            and post_wrap.left_priority(dict(lane=lane,source=s,lessons=[row],test=test)))


def active(p):
    rows=p.get('lessons') or ()
    return bool((p.get('lane')=='A' or seated(p)) and rows and isinstance(rows[0],dict)
                and rows[0].get('center_shift') is True and rows[0].get('direct_center') is True
                and p.get('wrist_mode')=='adaptive')


def resume(a,p,g):
    if seated(p) and p.get('lane')=='B':return seat_resume(a,p,g)
    if (not active(p) or p.get('step')!=0 or not source(a.source)
            or a.folder.name!=('000045' if p['lessons'][0].get('left_regrip') else '000043') or p.get('closed')!=[[1],[0]]
            or not (p.get('restore_test') or {}).get('arm_probe')
            or not all(g.get(k) for k in ('valid','high_candidate','above_corridor'))
            or g.get('frame')!='reset' or g.get('side')!='right'
            or (g.get('other_axis_mm') or 0)<=rg.NEAR
            or (g.get('arm_clearance_mm') or 0)<=rg.NEAR):
        return
    history=a.folder.parent/'000042'/'rear-route.jsonl'
    if not history.is_file() or c.sha(history)!=ROUTE:return
    seq={v['at']:v for v in c.lines(history)}
    if (seq[76]['next_phase']=='raise' and seq[117]['next_phase']=='approach'
            and seq[163]['phase']=='approach' and seq[163]['tool']=='R1'
            and seq[163]['invalidated_at'] is None):
        return dict(parent='A042',rear_at=76,high_at=117,approach_at=163,load_credit=False)


def instructions(p):
    restore=p.get('restore_test') or {}
    if (p.get('lessons') or [{}])[0].get('left_regrip'):
        return mission(p['lane'])+' '+(HIGH_PROBE if restore.get('arm_probe') else DOWN)
    if seated(p):return SEAT+' '+(HIGH_PROBE if restore.get('arm_probe') else DOWN)
    return TARGET+' '+(PROBE if restore.get('arm_probe') else DESCEND)


def check(d,p,acts):
    if (d.get('effect')=='slipped' or any(d.get(s+'_state')=='lost' or
            d.get(s+'_wrap')=='outside' for s in ('left','right'))) and any(
            any(s['robots'][1]) for s in d.get('segments',())):
        return 'Stop R1 routing on exposed or slipping material. Protect R0.'
    if acts:
        goal=p['rear_route'].get('center_target') or {}
        if seated(p) and not goal.get('seated_ready'):
            return 'Target is not seated between pads at contact depth. Use live offsets and adjust the approach or branch.'
        if not (goal.get('shift_target') and goal.get('shift_aligned')
                and goal.get('at')==p.get('step')):
            return 'Old right bite or missing shifted target. Realign R1 above the new backed central site.'


def review_context(job,launch,decisions,readings):
    """Report an audited open-jaw probe separately from wrist and scoring events."""
    if not active(dict(launch,wrist_mode=(launch.get('test') or {}).get('mode'))):
        return
    history=c.lines(job/'center-shift.jsonl')
    if history:
        r=readings.get('rear_route')
        if r and history[0].get('route'):
            r.update(prior_route=history[0]['route'],instructions=(
                'The saved approach followed the recorded exterior exit and rise. Check the actual '
                'restored open jaw, corridor, later invalidation, and the free tool alone. Never '
                'inherit support. Compare the new central contact against the previous right bite.'))
        readings['center_shift']=[dict(at=row['at'],jaw=row.get('jaw'),
             aligned=(row.get('target') or {}).get('shift_aligned'),
             target=(row.get('target') or {}).get('target_W_mm')) for row in history
             if row.get('close') or row['at']==0]
    for d in decisions:
        if d.get('restore_action')!='worked' or d.get('restore_grips')!='arms_retained':continue
        from . import arm_evidence as ae
        probe=c.read(job/'probe.json')
        ae.validate_restore(job,probe,d)
        # assess() follows validate_support, including its raw trace/image audit.
        rec=c.read(job/'single-support'/f"{d['at']:07d}-forearms"/'audit.json')
        readings['independent_restore_probe']=dict(
            at=d['at'],basis=probe['basis'],confirmed=rec['confirmed'],report=rec['report'],
            working_support=bool(rec.get('working_support')),
            scope='Judge the current open-tool physical test separately from the match to the parent. '
                  'No wrist, later load, pinch or score credit follows from this report.')


B_DIGEST='72f0b48cb8fcaed558585b6ea6ee9e14ea51f3fd33927495f8c6ebbb9e2f638e'
B_FRAME='a8567c1bb2daa205d71b31cf42bacd2b6529f46991a05f3156104ad29e65469d'
B_ROUTE='ba7b13ff6d399405c687751ed7f2e29a29504b093cfea5ed73acdd4e890dd420'
SEAT=('Protect the closed left R0, both working wraps and right forearm gain. R1 only. '
      'Target the continuous yellow UPPER lip with adjoining blue just right of midline, '
      'near wearer X +19 mm. The previous attempted closure near X +39 was high and '
      'early. Seek a different bite leftward AND slightly forward along the diagonal, '
      'using fresh RGB-D to find its depth. Never reuse a stale XYZ or force contact.')
HIGH_PROBE=('R1 is OPEN with the rear exit and high approach already observed. Confirm '
            'disengagement, R0 security, both covered arms and clear sweep. With the current '
            'high approach, make one meaningful R1-only alignment toward the new bite in '
            'clear space, followed by neutral settlement. Stay high during the first probe. '
            'Check the same fold after actual travel. At first report untried. Use worked '
            'and arms_retained only with fresh_forearms and coherent access. No load claim.')
DOWN=('Preserve the upper approach. Use the diagonal. Before descent adjust wrist roll so '
      'the forward (+Y) finger is higher than the rear finger to follow the arm slope. '
      'Check both actual pad heights and full sweep clear of head, arms and R0. Compensate '
      'for pitch-induced XY drift. If clearance limits depth, change angle in free space '
      'before trying to descend. Reacquire in two views if obscured. A projected straddle '
      'or generic near-cloth flag is insufficient. Require seated_ready, actual upper edge '
      'and backing at pad depth, and fresh independent upper_ready. Save and close R1 '
      'alone. Give the fingers time to fully contract and settle, using a long neutral '
      'tail. Test the settled pinch for local blue travel before left-led feed. On a miss '
      'change contact and depth from an open overhead save. Never repeat ambiguous tugs.')


def seat_source(s):
    return (isinstance(s,dict) and s.get('id')==56 and s.get('at')==307
            and s.get('run')==post_wrap._B56[1] and s.get('digest')==B_DIGEST
            and s.get('frame')==B_FRAME and s.get('stage')=='wrists'
            and s.get('parent_lane','B')=='B' and s.get('lane','B')=='B')


def seated(p):
    row=(p.get('lessons') or [None])[0]
    if isinstance(row,dict) and row.get('left_regrip') and p.get('lane')=='A':
        return p.get('wrist_mode')=='adaptive' and all(row.get(k) is True for k in ('direct_center','center_shift','seated_close'))
    return (p.get('lane')=='B' and isinstance(row,dict) and p.get('wrist_mode')=='adaptive'
            and all(row.get(k) is True for k in
                    ('direct_center','center_shift','seated_close','working_support')))


def seat_assignment(job,lane,s,row,test):
    packet=dict(lane=lane,source=s,lessons=[row],test=test,wrist_mode=test.get('mode'))
    return (job.name=='000057' and post_wrap._lane(job)=='B'
            and seat_source(s) and seated(packet)
            and not any(k in row for k in ('direct_release','exchange_lineage'))
            and test.get('slot')==n.origin(s) and test.get('parent_run')==s['run']
            and test.get('target')=='forearms' and post_wrap.left_priority(packet))


def seat_resume(a,p,g):
    if (not seated(p) or p.get('step')!=0 or not seat_source(a.source)
            or a.folder.name!=('000059' if p['lessons'][0].get('left_regrip') else '000057') or post_wrap._lane(a.folder)!='B'
            or p.get('closed')!=[[1],[0]] or not (p.get('restore_test') or {}).get('arm_probe')
            or not all(g.get(k) for k in ('valid','high_candidate','above_corridor'))
            or g.get('frame')!='reset' or g.get('side')!='right'
            or min(g.get('other_axis_mm') or 0,g.get('arm_clearance_mm') or 0)<=rg.NEAR):
        return
    file=a.folder.parent/'000056'/'rear-route.jsonl'
    if not file.is_file() or c.sha(file)!=B_ROUTE:return
    rows={r['at']:r for r in c.lines(file)}
    # The first pass was invalidated at 144. Only the later exit and lift count.
    if (rows[172]['next_phase']=='raise' and rows[212]['next_phase']=='approach'
            and rows[307]['phase']=='approach' and rows[307]['tool']=='R1'
            and rows[307]['rear_at']==172 and rows[307]['high_at']==212
            and (rows[307].get('invalidated_at') or 0)<172):
        return dict(parent='B056',rear_at=172,high_at=212,approach_at=307,load_credit=False)
