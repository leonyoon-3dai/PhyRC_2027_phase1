"""Keep a closed-jaw probe's evidence through depth flicker. No authority to claim retention."""
import numpy as np
from . import common as c

SIDES=('left','right')


def eligible(a):
    return (getattr(a,'wrist_mode','adaptive')=='adaptive' and a.stage=='wrists'
            and a.approach is not None and a.helper is None and not a.release
            and not a.confirmed and not a.approach.unresolved and a.history
            and not (a.source and not a.evidence.rechecked)
            and a.evidence.grip==[True,True] and a.evidence.held in ('check','left','right','none'))


def recoveries(a,i):
    """Read-only view of continuous camera and sensor history across a missing depth sample."""
    if not eligible(a):return {}
    v=a.approach.verifier
    floor=max(a.history[-1]['at'],v.grip_change or 0)
    frames={t:pos for t,pos,_ in v.frames if floor<=t<=i}
    data={t:z for t,z in v.arm.ring if floor<=t<=i}
    if (not floor<i or len(frames)!=i-floor+1 or len(data)!=len(frames)
            or any(not d or not all(d['closed']) or any(d['release']) for d in data.values())):return {}
    result={}
    for j,side in enumerate(SIDES):
        if not a.status.get(side):continue
        # The visible-band log records depth and geometry changes. Require a
        # positive sample before the dropout and a later recovery in this probe.
        changes=[x for x in a.evidence.events if x['side']==side and x['at']<=i]
        prior=[x for x in changes if x['at']<=floor]
        if not prior or not prior[-1]['depth']:continue
        gaps=[x['at'] for x in changes if x['at']>floor and not x['depth']]
        if not gaps:continue
        other=1-j
        active=[t for t,d in data.items() if t>floor and d['travel'][other]]
        if not active:continue
        travel=np.asarray([np.linalg.norm(pos[other]-frames[floor][other])*1000 for pos in frames.values()])
        if not np.isfinite(travel).all() or not travel.max():continue
        result[side]=dict(before=floor,missing=gaps[0],returned=next(x['at'] for x in changes
                          if x['at']>gaps[-1] and x['depth']),tool='R'+str(other),
                          peak_from_start_mm=round(float(travel.max()),2),last_command_observed=active[-1])
    return result


def describe(a,p):
    info=recoveries(a,p['step'])
    if info:
        p['retention']['interrupted_depth']=info
        p['retention']['review']=(
            'The narrow depth interval restarted. Use the pictured sequence across the gap to judge '
            'the same loop and stripes during actual travel and settling. A depth return, drift or '
            'the recorded excursion alone grants no hold. Use current independent_pair when verified. '
            'Otherwise protect grips and change the view or test only the missing fact. Do not '
            'repeat the same motion to reset a depth counter.')


def finish_neutral(a,i,o,prev,old_sides,event,cue,reason):
    """On reappearance alone, stop travel and spend at most the existing neutral tail."""
    if not event or event!=cue or reason or not eligible(a):return False
    s=a.guided
    if (not s or not a.moves or a.pending or s.freeze or s.part or s.following or s.trial
            or s.window.pausing or s.changed_view or s.hold<=0 or a.history[-1]['at']!=s.step
            or old_sides!=a.evidence.sides or set(old_sides)!=set(SIDES)
            or bool(prev.get('sustained'))!=bool(a.status.get('sustained'))
            or not np.all(o['gripper_close_command']) or s.step>=i):return False
    changed=[k for k in SIDES if bool(prev.get(k))!=bool(a.status.get(k))]
    if len(changed)!=1:return False
    side=changed[0]
    if (event!=f'new opening or depth cue at {side}; check actual layers'
            or not a.status.get(side) or side not in recoveries(a,i)):return False
    active=np.flatnonzero(np.any(s.target,axis=1))
    if active.tolist()!=[1-SIDES.index(side)]:return False
    end=s.step+s.n+s.hold
    if getattr(s,'neutral_review',None) is None:end=min(end,i+s.hold)
    else:end=s.neutral_review['until']
    if not 0<end-i<=len(a.moves):return False
    if getattr(s,'neutral_review',None) is None:
        s.neutral_review=dict(at=i,owner=s.step,side=side,until=end)
        s.settled=True
        a.moves.clear()
        a.moves.extend(np.zeros((2,9),np.float32) for _ in range(end-i))
        a.approach.verifier.boundaries.append(i)
        c.add(a.folder/'wrist-settle.jsonl',s.neutral_review)
    return True


def manual_tail(a,i,o,prev,old_sides,event,cue):
    """Let an authorized zero-action tail finish if only a lost depth ray returned."""
    if (not event or event!=cue or a.guided or not a.moves or a.pending
            or not eligible(a) or not a.approach.verifier.arm.upper
            or a.approach.verifier.arm.origin is None or not np.all(o['gripper_close_command'])
            or old_sides!=a.evidence.sides or set(old_sides)!=set(SIDES)
            or bool(prev.get('sustained'))!=bool(a.status.get('sustained'))):return False
    if any(np.any(row) for row in a.moves):return False
    changed=[k for k in SIDES if bool(prev.get(k))!=bool(a.status.get(k))]
    if len(changed)!=1:return False
    side=changed[0]
    if (event!=f'new opening or depth cue at {side}; check actual layers'
            or side not in recoveries(a,i)):return False
    v=a.approach.verifier
    v.boundaries.append(i)
    c.add(a.folder/'wrist-settle.jsonl',dict(at=i,owner=a.history[-1]['at'],side=side,
          until=i+len(a.moves),manual=True))
    return True
