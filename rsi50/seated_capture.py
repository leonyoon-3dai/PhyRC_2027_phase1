"""B057 only. Veto early tests and unsupported feed. Never grant a grip or load."""
import math

import numpy as np

from .upper_hem import PATCH


def _active(p):
    h=(p.get('lessons') or [{}])[0]
    if isinstance(h,dict) and h.get('left_regrip') is True:
        return ((p.get('lane'),p.get('job')) in (('A',45),('B',59)) and p.get('wrist_mode')=='adaptive'
                and all(h.get(k) is True for k in ('direct_center','center_shift','seated_close')))
    return (p.get('lane')=='B' and p.get('job')==57 and p.get('wrist_mode')=='adaptive'
            and isinstance(h,dict) and all(h.get(k) is True for k in
                ('seated_close','direct_center','working_support')))


def _quiet(rows,t,since):
    # Two successive differences distinguish a slowing close from a single
    # stationary sample. Use the public operator_sensors._mm display quantum.
    # No assumed empty width, settling duration or passage threshold.
    gaps=[]
    for i in range(t-2,t+1):
        r=rows.get(i)
        if (i<=since or not r or r.get('closed')!=[True,True] or any(r['release'])
                or any(r['travel']) or len(r.get('gap_mm',[]))!=2):
            return False,gaps
        x=r['gap_mm'][1]
        if not math.isfinite(x) or x<=0:return False,gaps
        gaps.append(x)
    return round(max(gaps)-min(gaps),3)<=.1,gaps


def _sample(p):
    """Public, reset-frame yellow representatives with blue neighbors in BOTH views."""
    w=p.get('actual',{}).get('wearer') or {}
    u=p.get('upper_hem') or {}
    if w.get('source')!='reset' or u.get('at')!=p['step']:return
    jaws=np.asarray(w.get('jaw_W'),float)
    if jaws.shape!=(2,3) or not np.isfinite(jaws).all():return
    candidates=[]
    for r in u.get('right_candidates') or []:
        cams=tuple(r.get('cameras') or ())
        if len(cams)!=2 or len(set(cams)&{1,2,3,4})!=2:continue
        if not all(k in r for k in ('right_W_mm','peer_W_mm')):continue
        pts=np.asarray([r['right_W_mm'],r['peer_W_mm']],float)
        if pts.shape!=(2,3) or not np.isfinite(pts).all() or math.dist(*pts)>PATCH:continue
        candidates.append((cams,pts))
    return p['step'],jaws,candidates


def _compare(start,end):
    """Competing explanations of the observed backing. No point identity assumed.

    Missing/competing matches are ambiguous. The two cameras must agree, using
    the RGB-D patch matching radius already used by upper_hem. Compare actual
    translation in the reset frame, never the command or a wrist image alone.
    """
    if not start or not end:return {}
    _,a,old=start
    _,b,new=end
    d=b[1]-a[1]
    out=dict(travel_W_mm=d.round(1).tolist())
    if not old or not new:return out
    # Correspondence follows the nearest backed sample at the settled start,
    # not a newly selected center elsewhere on the garment.
    distance=lambda q:float(np.linalg.norm(q,axis=1).max())
    cams,pt=min(old,key=lambda x:distance(x[1]-a[1]))
    out['initial_offset_mm']=round(distance(pt-a[1]),1)
    out['nearest_now_mm']=round(min(distance(x-b[1]) for _,x in new),1)
    # Do not transfer the motion of a distant fold to a closed jaw. The
    # initial bound matches rear_geometry's open seated landing envelope.
    if out['initial_offset_mm']>32:return out
    matches=[q for c,q in new if c==cams]
    if not matches:return out
    static=min(distance(q-pt) for q in matches)
    following=min(distance(q-pt-d) for q in matches)
    out.update(cameras=list(cams),stationary_error_mm=round(static,1),
               following_error_mm=round(following,1))
    if np.linalg.norm(d)<=max(PATCH,np.linalg.norm(b[0]-a[0])):return out
    if static<=PATCH<following:out['response']='stationary'
    elif following<=PATCH<static:out['response']='follows'
    return out


def _fresh(v,now,start,rows):
    """One independently inspected actual R1-only move, with a settled baseline."""
    if not start or v.get('at')!=now or v.get('status') not in ('confirmed','unverified'):return False
    a,b=v.get('before'),v.get('motion_end')
    if not (type(a) is int and type(b) is int and start[0]==a<b<now
            and v.get('moved_tools')==['R1'] and v.get('settled')):return False
    for t in range(a+1,now+1):
        x=rows.get(t)
        if (not x or x['closed']!=[True,True] or any(x['release'])
                or x['travel']!=[False,t<=b]):return False
    return True


SETTLE=('Keep both closed. R1 spacing is changing or the neutral trace is incomplete. '
        'Send only all-zero segments until the measured contraction settles. No position test yet.')
PROBE=('With R0 fixed, test the CLOSED R1 alone, wrap_test capture. Use one observable, '
       'clear stroke and a separate neutral tail. Prefer a gentle vertical test if clear, '
       'enough to distinguish motion from camera uncertainty. Compare the same yellow fold '
       'AND attached blue through settling against the stationary background.')
CHANGE=('Capture unresolved. Do not repeat a tiny tug. Branch for a different seated bite, '
        'or explain a genuinely different discriminating test in changed_premise. '+PROBE)
BRANCH=('Protect R0 and both wraps. No feed, reopening or more probes on this purchase. '
        'Branch to an eligible open approach before closure for a changed contact, depth or '
        'view, or a different protected post-wrap source. Revalidate clearance and capture there.')


def prepare(p,arm=None):
    """Called after left_transfer.prepare. State is local to this arm and closure."""
    if not _active(p):return
    bc=p.get('bilateral_check') or {}
    row=((bc.get('exchange') or {}).get('repinch') or {}).get('R1') or {}
    if (p.get('closed')!=[[1],[1]] or row.get('restored') or type(row.get('at')) is not int
            or bc.get('upper_complete') or p.get('stage') in ('sleeves','head','finish')):return
    at,now=row['at'],p['step']
    state=getattr(arm,'seated_capture',None)
    if not state or state['at']!=at:
        state=dict(at=at,seen=set())
        if arm is not None:arm.seated_capture=state
    if state.get('done'):return
    rows=dict(getattr(arm,'ring',()))
    quiet,gaps=_quiet(rows,now,at)
    v=bc.get('forearm_preview') or {}
    target=bc.get('center_exchange') or {}
    out=dict(at=now,close_at=at,neutral_gap_mm=gaps,spacing_quiet=quiet)
    w=p.get('wrap_context') or {}
    prior=(p.get('history') or [{}])[-1]
    def put(phase,reason,advice):
        out.update(phase=phase,reason=reason)
        p['seated_capture']=out
        if phase=='linked':return
        if phase=='branch':state['blocked']=reason
        out['next']=advice
        for section,key in (('left_transfer','advice'),('elbow_transfer','advice'),
                ('upper_test','next_check'),('overhead_strategy','priority'),
                ('rear_route','order'),('bilateral_check','load_policy')):
            if section=='bilateral_check' and key not in (p.get(section) or {}):continue
            if section in p:p[section][key]=advice
        if target:target['advice']=advice
    if state.get('blocked'):return put('branch',state['blocked'],BRANCH)
    if w.get('exposed') or prior.get('effect')=='slipped':
        return put('branch','Observed exit or slip.',BRANCH)
    if not quiet:return put('settle','Need stationary spacing after closure.',SETTLE)
    if not row.get('before_mm') or max(gaps)>=row['before_mm']:
        return put('branch','No observed contraction.',BRANCH)
    start=state.get('sample')
    end=_sample(p)
    state['sample']=end
    if not start:
        return put('probe','First settled baseline. Width alone cannot establish capture.',PROBE)
    delta=_compare(start,end)
    out.update(delta)
    fresh=_fresh(v,now,start,rows)
    local=bool(fresh and v.get('R1_upper_linked') and v.get('remaining_secure')
        and v.get('center_linked') and v.get('R0_anchor')
        and v.get('center_a')!=v.get('center_b') and
        all(v.get(k) and v[k]!='unknown' for k in ('center_a','center_b'))
        and (v.get('center_evidence') or '').strip() and (v.get('exchange_evidence') or '').strip())
    u=p.get('upper_hem') or {}
    hand=u.get('R1') or {}
    rise=hand.get('blue_rise_mm')
    dz=delta.get('travel_W_mm',[0,0,0])[2]
    # Blue rise is independently sampled in shared wearer XY cells in two
    # cameras. An unseen blue surface says nothing about wrist retention.
    blue=bool(u.get('previous_at')==start[0] and rise is not None and
              abs(dz)>PATCH and abs(rise-dz)<abs(rise) and abs(rise-dz)<=PATCH)
    response=delta.get('response')
    out.update(independent_link=local,blue_rise_agrees=blue)
    if fresh and response=='stationary' and not blue:
        return put('branch','Probable miss. The backed patch fits the stationary scene better than R1.',BRANCH)
    if (local and (response=='follows' or blue and response!='stationary') and target.get('stage')=='linked'
            and row.get('tested') is not None and row['tested']>at):
        state['done']=True
        return put('linked','Independent test and local motion agree. No load credit.',None)
    if (fresh and not v.get('R1_upper_linked') and not v.get('center_linked')
            and not target.get('near_target') and not blue and response!='follows'):
        return put('branch','Neither the independent probe nor local geometry supports capture.',BRANCH)
    # Retire an unchanged evidence state, not a test count or elapsed time.
    key=(fresh,local,response,blue,bool(target.get('near_target')),
         tuple((hand.get('yellow') or {}).get('cameras') or []))
    if key in state['seen']:
        return put('branch','No new distinguishing evidence on this closed purchase.',BRANCH)
    state['seen'].add(key)
    return put('change','Current linkage, local backing motion and tested status do not all agree.',CHANGE)


def check(d,p):
    """A further veto only. All ordinary independent and grip checks still apply."""
    status=p.get('seated_capture') or {}
    if (not _active(p) or d.get('close_run') or not status or status.get('at')!=p.get('step')
            or status['phase']=='linked'):return
    phase=status['phase']
    parts=d.get('segments') or []
    if phase=='branch':return BRANCH
    if (d.get('jaw_goal_W_mm') or d.get('lift_probe') or d.get('use_pickup_transport')
            or any(d.get('r0_feed_W_mm_roll_deg') or []) or d.get('stage')!='wrists'
            or any(d.get(k) for k in ('settled_both','arms_bearing','bilateral_now','load_test'))
            or any(d.get(s+'_state')=='held' for s in ('left','right'))
            or any(any(x['robots'][0]) or x['robots'][1][8] for x in parts)):
        return 'Use wrists without credit, both grip commands zero, R0 fixed. '+status['next']
    if phase=='settle':
        if not parts or any(any(x['robots'][1]) for x in parts):return SETTLE
        return
    if (d.get('effect')=='slipped' or any(d.get(s+'_wrap')=='outside' or
            d.get(s+'_state')=='lost' for s in ('left','right'))):return BRANCH
    if phase=='change' and not (d.get('changed_premise') or '').strip():return CHANGE
    if (len(parts)<2 or not all(any(s['robots'][1][:8]) for s in parts[:-1]) or any(parts[-1]['robots'][1])
            or parts[-1]['steps']<=0 or d.get('wrap_test')!='capture'):return PROBE
