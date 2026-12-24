"""Separate observed upper grip coupling from independent bilateral loading.

A diagnostic unlocks a closed probe of one other tool. It never supplies a
wrist verdict, a transfer verdict or permission to open a grip.
"""
import math
from . import single_support as ss


def restored_tool(packet):
    lessons=packet.get('lessons') or []
    if (not packet.get('restore_from') or not isinstance(lessons,list)
            or not lessons or not isinstance(lessons[0],dict)):return
    tool=lessons[0].get('recheck_repinch')
    if tool in ('R0','R1') and lessons[0].get('operator_update'):return tool


def contracted(row,gaps,j):
    if len(gaps)!=2 or not all(isinstance(x,(float,int)) and math.isfinite(x) and x>0 for x in gaps):
        return False
    if row.get('restored'):return True  # no pre-close width or test inherited
    return gaps[j]<row['before_mm']


def _contact(p,j,row):
    if (ss._alerts(p) or (p.get('last_translation') or {}).get('transfer_stop')
            or (p.get('restore_from') and not p.get('memory',{}).get('restore_checked'))):
        return False
    data=p.get('actual') or {}
    closed=p.get('closed') or []
    if (len(closed)!=2 or not all(x and x[0] for x in closed)
            or not contracted(row,data.get('finger_origin_spacing') or [],j)):return False
    # A photographically linked upper edge must also remain local to that
    # tool now. Colour and depth alone never establish co-motion.
    upper=p.get('upper_hem') or {}
    hand=upper.get(f'R{j}') or {}
    rim=hand.get('yellow') or {}
    views=data.get('wrist_view') or []
    if (upper.get('at')!=p['step'] or len(views)!=2
            or not all(((v or {}).get('cloth_px_within63mm') or 0)>0 for v in views)
            or len(set(rim.get('cameras') or []) & {1,2,3,4})<2
            or any((q.get('normal_mm') or 0)<=0 for q in (hand,rim))):return False
    near=(p.get('memory') or {}).get('near_cloth')
    return near is None or (len(near)==2 and all(near))


def _isolated(arm,p,view,j,since):
    # Independent preview already requires nonzero measured jaw displacement
    # and commanded travel. Inspect the complete command stream too: a
    # cancelled partner stroke must not be mistaken for an isolated test.
    if (view.get('at')!=p['step'] or view.get('moved_tools')!=[f'R{j}']
            or not view.get('settled') or not view.get('remaining_secure')
            or not (view.get('exchange_evidence') or '').strip()):return False
    start,end,now=view['before'],view['motion_end'],view['at']
    if not since<=start<end<now:return False
    rows=dict(arm.ring)
    for t in range(start,now+1):
        x=rows.get(t)
        if not x or not all(x['closed']) or any(x['release']):return False
        if t>start and (x['travel'][1-j] or x['travel'][j]!=(t<=end)):return False
    return True


def _still_current(arm,row,until):
    """Never link two tests across a different action, gap or loss."""
    tested=row.get('diagnostic_at')
    if tested is None or tested>until or (arm.origin is not None and tested<arm.origin):return False
    rows=dict(arm.ring)
    for t in range(tested,until+1):
        x=rows.get(t)
        if not x or not all(x['closed']) or any(x['travel']) or any(x['release']):return False
    return True


def update(arm,p,screen,restore):
    """Use only the current episode and a post-closure independent preview."""
    now=p['step']
    if restore and not getattr(arm,'restore_repinch_started',False):
        arm.restore_repinch_started=True
        # Only called after a new paired origin. Before that either closed
        # tool may perform the restoration and reciprocal wrist checks.
        arm.repinch.setdefault(int(restore[1]),dict(at=arm.origin,restored=True,before_mm=None))
    for j,row in arm.repinch.items():
        if row.get('tested') is not None:continue
        tool=f'R{j}'
        linked=screen.get(tool+'_upper_linked')
        full=screen.get('status')=='confirmed'
        local=_contact(p,j,row)
        # B can test local coupling under preserved cover even when a lower fold is hidden.
        # No bilateral credit. bilateral.prepare also checks two views of this same center.
        local_work=bool(j==1 and getattr(arm,'working',False) and local
                and screen.get('status')=='unverified' and screen.get('remaining_secure')
                and screen.get('settled') and screen.get('R0_anchor')
                and (p.get('wrap_context') or {}).get('pair')
                and not p['wrap_context'].get('exposed'))
        if ((full or local_work) and linked and _isolated(arm,p,screen,j,row['at'])
                and contracted(row,(p.get('actual') or {}).get('finger_origin_spacing') or [],j)
                and (not row.get('restored') or local)):
            # Preserve the original full independent single-tool test.
            row['tested']=now
            continue
        if (not local or (screen.get('status') in ('confirmed','unverified') and
                (not linked or not screen.get('remaining_secure') or not screen.get('settled')))):
            row.pop('diagnostic',None)
            row.pop('diagnostic_at',None)
            continue
        if linked and screen.get('status')=='unverified' and _isolated(arm,p,screen,j,row['at']):
            row.update(diagnostic=True,diagnostic_at=now)
        elif (full and linked and row.get('diagnostic_at') is not None and screen.get('event')=='unload'
              and screen.get('tool')==f'R{1-j}' and screen.get('unloaded')
              and _still_current(arm,row,screen['before'])
              and _isolated(arm,p,screen,1-j,row['diagnostic_at'])):
            # Now both tests exist: earlier independent settled co-motion
            # AND present independent bilateral retention under opposite relief.
            row['tested']=now
        elif row.get('diagnostic_at') is not None and not _still_current(arm,row,now):
            row.pop('diagnostic',None)
            # An interrupted probe may still be followed by a neutral tail.
            # Preserve its timestamp only to validate uninterrupted history.
            if screen.get('status')!='pending':row.pop('diagnostic_at',None)


def closed_probe(d,p,row,j):
    """One isolated manual movement or guided translation with a neutral tail."""
    if (not row.get('diagnostic') or not _contact(p,j,row)
            or d.get('stage')!='wrists' or d.get('effect')=='slipped'
            or any(d.get(k) for k in ('arms_bearing','bilateral_now','load_test','settled_both',
                                       'lift_probe','use_pickup_transport'))
            or any(d.get(side+'_state') in ('lost','held') for side in ss.SIDES)
            or any(d.get('r0_feed_W_mm_roll_deg',[]))):return False
    goal=d.get('jaw_goal_W_mm') or []
    parts=d.get('segments') or []
    if goal:
        if (len(goal)!=8 or any(goal[3*j:3*j+3]) or not any(goal[:6])
                or goal[6]<=0 or goal[7]<=0):return False
        # actor passes translated segments, a raw proposal has none.
        if not parts:return True
    if any(any(s['robots'][j]) or s['robots'][1-j][8] for s in parts):return False
    return (sum(bool(any(s['robots'][1-j][:8])) for s in parts)==1
            and not any(parts[-1]['robots'][1-j]) and parts[-1]['steps']>0)
