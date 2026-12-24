"""Post-wrap diagnostics from public RGB-D and issued actions. No motion or approval."""
import math
import numpy as np
from . import upper_hem as hem, rear_geometry

SIDES=('left','right')
KEYS=('upper_mm','lower_mm','blue_front_mm','stripe_start_mm')
# Sensitivity windows for the center vertical section and the sampling scales
# of upper_hem and forearm_progress. They do not end a test or allow a release.
WINDOWS=(15,25,35)
CELL=4.
BIN=10.
GUIDE=('mm in reset W. Body is -Y. jaw, requested and base = [right, body, up, elbow axis, '
       'arm normal]. Descent alone adds axial travel. normal, radial and tool are estimated '
       'geometry, not contact clearance. Center = [body,z] on matched camera, width range '
       'uses 15/25/35 mm half widths. Arm = [upper,lower,blue,stripe]. Null is unknown. '
       'Moving color can be another fold. No support or opening credit.')
SAFE=(' Both closed. Check actual wrap, pad, housing, camera and body paths in two views. '
      'Never press on an arm or stretch the span. Stop for peeling, slipping or a narrowing unsafe path. '
      'Settle and compare the same lower band, blue panel and stripes on each arm.')
ACTIONS={
    'ease_height':'A. Hold forward position. Test a small simultaneous reduction in height with clearance, '
                  'then inspect whether the central backing relaxes while both wrist returns persist. '
                  'Do not pull backward to obtain slack.',
    'follow_slope':'A. Keep the eased position. Drive both bases toward the wearer while lowering along '
                   'the observed forearm slopes. Preserve span. Compare delivered motion with the local normal.',
    'diagonal':'B. In one controlled diagonal movement drive both bases toward the wearer while lowering '
               'each grip along the arm slope. If clearly free, include slight extra easing toward the arm. '
               'Use actual displacement to correct for extension or roll cancellation.',
    'correct_motion':'The intended movement did not transfer to the tools. Inspect base travel versus '
                     'extension, yaw and lift. Change the actuator contribution or path before retrying. '
                     'Do not press harder or interpret the missed motion as a cloth snag.',
    'relieve':'Preserve any advancing edge. Check the lagging arm and backing for a catch. Ease that '
              'side with closed grips before alternating the diagonal feed. If both stall, change one '
              'condition such as contact angle or span at an earlier intact opening. No repeated pull.',
    'settle':'Protect this candidate without repeating the pull. Look for persistent lower band travel '
             'and new blue coverage after relaxation. Save only visually retained progress.',
    'inspect':'Protect the existing purchase. Compare in a different view or use a changed, observable '
              'closed test. Missing stripe or lower-band data does not prove escape or passage.',
    'protect':'Stop transfer. Inspect exposed wrist, loss of grip, recoil or interruption. Protect '
              'remaining contact. Resolve clearance and retention or branch first.'
}


def _n(x):
    return round(float(x),1) if x is not None and math.isfinite(x) else None


def _center(views):
    """Measure in fixed W, never in a camera-following or gripper frame."""
    result={'upper':{},'lower':{}}
    for cam,(yellow,_) in views.items():
        central=yellow[np.abs(yellow[:,0])<max(WINDOWS)]
        for key,area in (('upper',central[:,2]>1),('lower',central[:,2]<-70)):
            pts=central[area]
            for width in WINDOWS:
                patch=pts[np.abs(pts[:,0])<width]
                if len(patch)<12:continue
                y,z=np.median(patch[:,1:],axis=0)
                if np.isfinite([y,z]).all():result[key][cam,width]=[_n(-y),_n(z)]
    return result


def _diff(a,b):
    if a is None or b is None:return
    return [_n(x-y) if x is not None and y is not None else None for x,y in zip(a,b)]


def _center_row(patch,prev,origin):
    cams=sorted(c for c,w in patch if w==25)
    shared=[c for c in cams if (c,25) in prev]
    cam=next(iter(shared or cams),None)
    at=(cam,25)
    shifts=[_diff(patch[c,25],prev[c,25])[0] for c in shared]
    widths=[_diff(patch[cam,w],prev[cam,w])[0] for w in WINDOWS if (cam,w) in patch and (cam,w) in prev]
    return dict(camera=cam,now=patch.get(at),delta=_diff(patch.get(at),prev.get(at)),
                since=_diff(patch.get(at),origin.get(at)),matched=shared,
                width_range=[min(widths),max(widths)] if widths else None,
                conflict=bool(shifts and min(shifts)<=-CELL and max(shifts)>=CELL or
                              widths and min(widths)<=-CELL and max(widths)>=CELL))


def _project(v,axis,norm):
    if v is None:return
    return [_n(k) for k in (v[0],-v[1],v[2],v@axis,v@norm)]


def _requested(p,old):
    """An explicit W goal or a nominal straight local segment. Never infer an
    unseen command from realized travel or integrate unknown wrist kinematics."""
    if old is None:return None,None
    last=(p.get('history') or [{}])[-1]
    guided=p.get('last_translation') or {}
    if guided.get('from_step')==old['at'] and guided.get('at')==p['step']:
        v=hem._array(guided.get('target_W_mm'),(2,3))
        if v is not None:return v,'guided'
    if last.get('at')!=old['at']:return None,None
    goal=last.get('jaw_goal_W_mm') or []
    if len(goal) in (8,9):
        v=hem._array(goal[:6],(6,))
        if v is not None:return v.reshape(2,3),'goal'
    if goal or old['yaw'] is None or not last.get('segments'):return None,None
    total=np.zeros((2,3))
    t=np.deg2rad(old['yaw'])
    for s in last['segments']:
        rows=hem._array(s.get('robots'),(2,9))
        if rows is None or np.any(rows[:,2]) or np.any(rows[:,5:]):return None,None
        f=rows[:,0]*30.8+rows[:,4]*60.5
        l=rows[:,1]*30.8
        total+=s['steps']*np.column_stack((f*np.cos(t)-l*np.sin(t),f*np.sin(t)+l*np.cos(t),77*rows[:,3]))
    return total,'nominal straight'


def _sample(a,p,o):
    data=p.get('actual') or {}
    w=data.get('wearer') or {}
    frame=hem._frame(w) if w.get('source')=='reset' else None
    if frame is None:return
    wrists,axes,norms,jaws=frame
    if np.any(axes[:,1]>=0) or np.any(norms[:,2]<=0):return
    limbs=getattr(a,'limbs',None)
    views=hem._views(o,hem._projector(w,limbs,frame))
    base=hem._array(data.get('base_T'),(2,3))
    angle=w.get('front_yaw_T_deg')
    if base is not None and isinstance(angle,(int,float)) and math.isfinite(angle):
        s,c=math.sin(math.radians(angle)),math.cos(math.radians(angle))
        base=base@np.array([[s,c,0],[-c,s,0],[0,0,1]])
    else:base=None
    rel=jaws-wrists[::-1]
    axes,norms=axes[::-1],norms[::-1]
    normal=(rel*norms).sum(axis=1)
    radial=np.linalg.norm(rel-(rel*axes).sum(axis=1)[:,None]*axes,axis=1)
    tool=[rear_geometry.measure(o,limbs,j).get('arm_clearance_mm') for j in (0,1)] if o else [None,None]
    f=p.get('forearm_progress') or {}
    if f.get('at')!=p['step']:f={}
    arm={s:[(f.get(s) or {}).get(k) for k in KEYS] for s in SIDES}
    tips=hem._array(w.get('tips_right_left_W'),(2,3))
    return dict(at=p['step'],center=_center(views),axes=axes,norms=norms,arm=arm,profiles=f,
                base=base,yaw=hem._array(w.get('base_yaw_W_deg'),(2,)),jaws=jaws,
                normal=normal,radial=radial,tool=tool,span=np.linalg.norm(jaws[1]-jaws[0]),
                above=tips is not None and bool(np.all(jaws[:,2]>tips[::-1,2])))


def _arm_delta(now,old,s):
    # Recompute the matched head-camera changes for a local episode anchor.
    if not old:return
    a=now['profiles'].get(s) or {}
    b=old['profiles'].get(s) or {}
    if not a or not b:return
    result=_diff(now['arm'][s],old['arm'][s])
    for i,k in enumerate(KEYS[2:],2):
        ds=[]
        for cam,v in (a.get('views') or {}).items():
            x,y=v.get(k),((b.get('views') or {}).get(cam) or {}).get(k)
            if x is not None and y is not None:ds.append(x-y)
        result[i]=_n(np.median(ds)) if ds and min(ds)*max(ds)>=0 else None
    return result


def _side(p,now,old,origin,req,j):
    s=SIDES[j]
    axis=now['axes'][j]
    norm=now['norms'][j]
    def project(v):return _project(v,axis,norm)
    def gap(r):return [_n(r[k][j]) for k in ('normal','radial','tool')]
    def moved(k):
        if old and old[k] is not None and now[k] is not None:return project(now[k][j]-old[k][j])
    independent=p.get('single_support') or {}
    current=((p['bilateral_check'].get('current') or {}).get(s) or {}).get('status')
    return dict(drop_per_30_body=_n(-30*norm[1]/norm[2]),gap=gap(now),
                gap_change=_diff(gap(now),gap(old)) if old else None,
                requested=project(req[j]) if req is not None else None,jaw=moved('jaws'),base=moved('base'),
                jaw_since=project(now['jaws'][j]-origin['jaws'][j]),
                arm=now['arm'][s],arm_change=_arm_delta(now,old,s),arm_since=_arm_delta(now,origin,s),
                wrist_observation=current,independent_at=(independent.get('confirmed') or {}).get(s))


def _layer(row):
    if row.get('conflict') or not row['delta']:return
    return row['delta'][0]


def _phase(lane,event,history,settled):
    sides=[event[s] for s in SIDES]
    upper,lower=(_layer(event['center'][k]) for k in ('upper','lower'))
    moving=[r for r in sides if r['jaw']]
    if not moving:return 'ease_height' if lane=='A' else 'diagonal'
    lag=[]
    for s,r in zip(SIDES,sides):
        sent,actual=r['requested'],r['jaw']
        if sent and any(abs(sent[i])>=2*CELL and actual[i]*np.sign(sent[i])<CELL for i in (1,2)):
            lag.append(s)
    if lag:
        event['motion_shortfall']=lag
        return 'correct_motion'
    if lane=='A' and not history.get('eased'):
        travel=[r.get('jaw_since',r['jaw']) for r in sides]
        eased=[s for s,v in zip(SIDES,travel) if v[2]<=-CELL and v[1]>-CELL and v[4]<0]
        if len(eased)==2:history['eased']=True
        elif eased:
            event['already_eased']=eased
            event['concern']='Protect the side that already eased. Correct the asymmetry before feeding.'
            return 'correct_motion'
    # Retain only corroborated indications. Never infer a lagging arm from
    # disappearance in a single view or from the middle band alone.
    advancing=[]
    retreat=[]
    for name,r in zip(SIDES,sides):
        if not r['arm_change']:continue
        _,edge,blue,stripe=r['arm_change']
        if edge is None:continue
        landmarks=[x for x in (blue,stripe) if x is not None]
        if landmarks and edge>=CELL and min(landmarks)>=BIN:advancing.append(name)
        if landmarks and edge<=-CELL and max(landmarks)<=-BIN:retreat.append(name)
    if advancing:event['advance_candidate']=advancing
    if retreat:
        event['possible_peeling']=retreat
        return 'relieve'
    if lower is not None and lower<=-CELL:
        event['concern']='possible lower band recoil or a changed visible fold'
        return 'relieve'
    if (lower is not None and lower>=CELL) or advancing:
        history['advance_at']=event['at']
        event['concern']='check localized travel after settling before any claim'
        return 'settle'
    if upper is not None and upper>=CELL and lower is not None and lower<CELL:
        if all(r['jaw'][1]>=CELL and r['jaw'][4]<0 for r in sides):
            event['concern']='both grips already approached the arms but the lower band lagged'
            return 'relieve'
        event['concern']='upper alone moved, compare normal changes and alter the path'
    if lower is None and any(r['jaw'][1]>=BIN for r in sides):
        event['concern']='no matched lower band, look for stripe and panel motion'
        return 'inspect'
    if history.get('advance_at') and settled:
        event['recheck_at']=history['advance_at']
        history.pop('advance_at')
    if history.get('advance_at') and not settled:return 'settle'
    return ('follow_slope' if history.get('eased') else 'ease_height') if lane=='A' else 'diagonal'


def prepare(a,packet,o):
    """Called once per decision, never per simulation tick. Return a JSON log event."""
    p=packet
    bc=p.get('bilateral_check') or {}
    if (getattr(a,'wrist_mode',None)!='adaptive' or p.get('helper_available') or not bc
            or bc.get('upper_complete') or p.get('stage') not in ('check','align','enter','wrists','arms','grasp')):
        if hasattr(a,'_elbow_state'):a._elbow_state=None
        return
    state=getattr(a,'_elbow_state',None)
    ident=(p.get('lane'),p.get('job'))
    if not state or state['id']!=ident or p['step']<state['last']['at']:
        state=dict(id=ident)
    if state.get('last') and state['last']['at']==p['step']:
        p['elbow_transfer']=state['event']
        return state['event']
    now=_sample(a,p,o)
    if now is None:
        a._elbow_state=None
        return
    old=state.get('last')
    wrap=p.get('wrap_context') or {}
    last=(p.get('history') or [{}])[-1]
    closed=p.get('closed') or []
    lost=(wrap.get('exposed') or last.get('effect')=='slipped' or
          any(last.get(s+'_state')=='lost' for s in SIDES) or
          (p.get('last_translation') or {}).get('transfer_stop'))
    switch=any(abs(r[8])>.5 for seg in last.get('segments',[]) for r in seg['robots'])
    interrupted=lost or switch or len(closed)!=2 or not all(r and r[0] for r in closed)
    if interrupted:
        state=dict(id=ident)
        old=None
    g=(p.get('upper_test') or {}).get('jaw_then_trim') or {}
    positions=all(g.get(k)==['inner_upper','inner_upper'] for k in ('R0','R1'))
    pending=any(not row.get('tested') for row in ((bc.get('exchange') or {}).get('repinch') or {}).values())
    origin_hint=(p.get('restore_from') and p.get('step')==0 and now['above'] and positions)
    plausible=(wrap.get('pair') or bc.get('independent_pair') or bc.get('continued_pair') or origin_hint)
    pair=positions and plausible and (now['above'] or state.get('tracking'))
    active=bool(pair and not interrupted and not pending and not (p.get('rear_route') or {}).get('free_tool'))
    if active and not state.get('tracking'):state['origin']=now
    origin=state.setdefault('origin',now)
    req,kind=_requested(p,old)
    center={k:_center_row(sample,old['center'][k] if old else {},origin['center'][k])
            for k,sample in now['center'].items()}
    preview=bc.get('forearm_preview') or {}
    out=dict(at=p['step'],previous_at=old and old['at'],since=origin['at'],center=center,
             request_kind=kind,span_change=_n(now['span']-old['span']) if old else None,
             evidence=dict(visible_history=wrap.get('protected',[]),exposed=wrap.get('exposed',[]),
                           load_preview=preview.get('status'),load_at=preview.get('at')),
             **{s:_side(p,now,old,origin,req,j) for j,s in enumerate(SIDES)})
    near=(p.get('memory') or {}).get('near_cloth')
    observable=(all(x is not None for x in now['tool']) and not (near and not all(near))
                and any(row['now'] for row in center.values()))
    phase='protect' if lost else 'inspect'
    if active:
        state['tracking']=True
        action=hem._array((o or {}).get('previous_action'),(2,9))
        quiet=bool(action is not None and not action.any())
        phase=_phase(p['lane'],out,state,quiet) if observable else 'inspect'
    out.update(active=active,phase=phase,guide=GUIDE+' gap = [normal, radial, tool].',
               advice=ACTIONS[phase]+SAFE if active else ACTIONS[phase])
    if active and p.get('restore_from') and not p.get('memory',{}).get('restore_checked'):
        out['advice']+=' First verify the live restore with one controlled probe. Never inherit a hold.'
    state.update(last=now,event=out)
    a._elbow_state=state
    p['elbow_transfer']=out
    return out
