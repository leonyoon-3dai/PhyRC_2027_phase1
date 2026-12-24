"""Same-episode closed-grip guidance. Never asserts support, clearance or permission."""
import math
from statistics import median

TOOLS=('R0','R1')
SIDES=('left','right')
# Scale of the yellow cloud voxel and the forearm profile bin, respectively.
# These reject ambiguous changes in measurements, never limit travel or retries.
VOXEL=4.
BIN=10.
MISSION='overhead-v28'
GUIDE={
    'probe': 'With clearance, both closed, test paired upward co-motion without widening. '
             'Verify two distinct inside purchases on the SAME long upper lip and blue moving with both. '
             'Do not assume a load transfer. If only trim rises change the purchase.',
    'lift': 'Lift the linked blue panel together over both fists, maintaining span. Check actual '
            'clearance, local blue rise and both returns through settlement. Avoid a side pull.',
    'settle_lift': 'Protect this lift. Inspect settlement, both blue patches and fist clearance. '
                   'Resolve an obscured return from a better view. Do not repeat the lift blindly.',
    'feed': 'Keep the achieved lift. Check clearance above both fists and both blue returns. '
            'If clear, maintain span and feed toward each elbow with the bases. Compare blue and '
            'stripe landmarks after settling. Relieve any catch instead of pulling harder.',
    'settle_feed': 'Keep this advance. Check both panel edges against the same stripes through settlement. '
                   'Check recoil before further feed. Do not claim progress from jaw travel.',
    'retained_feed': 'Save visible retained gains if confirmed. Maintain height and span as needed, '
                     'continue toward elbows while fabric advances. Check actual cuff alignment and '
                     'arm loading before changing to central transfer. Do not repeat a completed lift.',
    'catch': 'Stop the pull. Inspect the indicated side for a trapped fold, peeling or tool shortfall. '
             'Preserve the leading return. Ease the tension with grips closed or change contact or origin.',
    'resolve': 'Protect both purchases. Inspect the uncertain layer or visibility from a changed view. '
               'Check recoil and support. Do not treat a missing sample as permission or repeat a blind stroke.'
}


def _number(x):
    return type(x) in (int,float) and math.isfinite(x)


def overhead(p):
    """Only used under adaptive preparation. Exchange order is a fallback."""
    first=(p.get('lessons') or [None])[0]
    return bool(isinstance(first,dict) and first.get('retain_wrap') is True and
                first.get('rear_entry') is True and first.get('upper_mission')==MISSION)


def _tip_height(p,now):
    # Being above a sloping forearm need not mean a tool is as high as the
    # fist. This is relative W height, never a geometric collision clearance.
    w=(p.get('actual') or {}).get('wearer') or {}
    tips=w.get('tips_right_left_W')
    if (w.get('source')=='reset' and isinstance(tips,(list,tuple)) and len(tips)==2
            and all(isinstance(x,(list,tuple)) and len(x)==3 and _number(x[2]) for x in tips)):
        return [round(z-tip[2],1) for z,tip in zip(now['height'],reversed(tips))]


def _local_axis(p):
    """Extra local witness when a head-camera forearm profile is hidden."""
    result=[]
    for k in TOOLS:
        lip=(p['upper_hem'].get(k) or {}).get('yellow') or {}
        cams=set(lip.get('cameras') or [])
        result.append((cams,lip.get('along_mm')))
    return result


def _local_delta(now,base):
    return [round(y-x,1) if len(a & b)>=2 and _number(x) and _number(y) else None
            for (a,x),(b,y) in zip(base['lip'],now['lip'])]


def _blue(base,now):
    # Report the weaker camera median. A single large jump or a crossed
    # camera identity must never turn a stationary panel into a lifted one.
    by={}
    for key in base.keys() & now.keys():
        by.setdefault(key[0],[]).append(now[key]-base[key])
    ds=[median(v) for v in by.values()]
    if len(ds)<2 or min(ds)*max(ds)<0:return
    return round(min(ds,key=abs),1)


def _front(before,now,side):
    """Compare both landmarks on one camera's arm axis, reject conflicting views."""
    def views(row):return (row.get(side) or {}).get('views') or {}
    a,b=views(before),views(now)
    matched=[]
    for cam in a.keys() & b.keys():
        diff=[]
        for name in ('blue_front_mm','stripe_start_mm'):
            x,y=a[cam].get(name),b[cam].get(name)
            diff.append(round(y-x,1) if _number(x) and _number(y) else None)
        matched.append(diff)
    valid=[r for r in matched if None not in r]
    if not valid:return [None,None]
    if any(x is not None and x<=-BIN for r in matched for x in r):
        return [min(x for x in col if x is not None) for col in zip(*matched)]
    return [min(col) for col in zip(*valid)]


def _commands(p):
    sent=(p.get('executed_motion') or {}).get('last_sent') or []
    return {k for k in TOOLS if any(x.startswith(k+'.') and '.grip' not in x for x in sent)}


def _interrupted(p,bc):
    last=(p.get('history') or [{}])[-1]
    if last.get('effect')=='slipped' or any(last.get(s+'_state')=='lost' for s in SIDES):return True
    if any(len(r)>8 and abs(r[8])>.5 for seg in last.get('segments',[]) for r in seg.get('robots',[])):
        return True
    if (p.get('wrap_context') or {}).get('exposed'):return True
    if p.get('restore_from') and not (p.get('memory') or {}).get('restore_checked'):
        # A new, closed, observed pose may seed a *measurement* for the first
        # paired diagnostic. Never seed a load or a grip from the parent.
        if (not overhead(p) or last.get('restore_action') in ('failed','different')
                or last.get('restore_grips')=='lost'):return True
    if any(not (r and r[0]) for r in p.get('closed') or []) or len(p.get('closed') or [])!=2:return True
    if any(not x for x in (p.get('memory') or {}).get('near_cloth') or []):return True
    repinched=(bc.get('exchange') or {}).get('repinch') or {}
    return (any(not r.get('tested') for r in repinched.values()) or
            (bc.get('recheck_repinch') in TOOLS and not repinched))


def _snapshot(p,obs):
    step=p['step']
    f=p.get('forearm_progress') or {}
    if f.get('at')!=step:f={}
    rows=[p['upper_hem'].get(k) or {} for k in TOOLS]
    if any(r.get('side')!=s or not _number(r.get('along_mm')) for r,s in zip(rows,SIDES)):return
    if obs.jaws is None or obs.last is None or obs.last.get('at')!=step:return
    return dict(at=step,front=f,lip=_local_axis(p),height=[float(v[2]) for v in obs.jaws],
                blue=obs.blue,axis=[r['along_mm'] for r in rows])


def _delta(now,old,key):
    return [round(x-y,1) for x,y in zip(now[key],old[key])]


class Track:
    """Baselines belong to one uninterrupted pair of closed purchases."""
    def __init__(self,p,now,linked):
        self.run=(p.get('lane'),p.get('job'))
        self.origin=now
        self.linked=linked
        self.lift=None
        self.feed=None
        self.retained=None
        self.last=None
        self.summary=None
        self.drive=set()
        self.push=set()
        self.overhead=overhead(p)
        self.stall=None

    def observe(self,p,now,view,neutral):
        step=now['at']
        if self.last and self.last['at']==step:return self.summary
        cmds=_commands(p)
        prev=self.last
        self.last=now
        self.summary=out=dict(since=self.origin['at'],order='R0 left, R1 right',
                              phase='lift' if self.linked else 'probe')
        tip=_tip_height(p,now) if self.overhead else None
        if tip:
            out['jaw_minus_tip_z_mm']=tip
            if min(tip)<0:out['below_tip']=[s for s,z in zip(SIDES,tip) if z<0]
        if not prev:return out
        if self.overhead:
            # A passive jaw may follow a pull. Count a paired upward effort
            # only when both were driven and actually gained W height together.
            step_z=_delta(now,prev,'height')
            if len(cmds)==2 and min(step_z)>0:self.drive.update(cmds)
            if cmds and max(map(abs,step_z))<VOXEL and not self.feed:
                self.stall='no effective paired rise'
            elif min(step_z)>0 and len(cmds)==2 and max(step_z)>=VOXEL:
                self.stall=None
        else:self.drive.update(cmds)
        dz=_delta(now,self.origin,'height')
        db=[_blue(self.origin['blue'].get(j,{}),now['blue'].get(j,{})) for j in range(2)]
        out.update(jaw_up_mm=dz,blue_up_mm=db)
        # Neutral input alone is not settlement. Require an independent settled
        # observation or retained height in a later quiet view.
        settled=(view.get('settled') is True or ('settled' not in view and neutral and not cmds and
                 max(map(abs,_delta(now,prev,'height')))<VOXEL and
                 max(map(abs,_delta(now,prev,'axis')))<VOXEL))
        if not self.feed:
            rising=[k in self.drive and z>=VOXEL and b is not None and b>=VOXEL
                    for k,z,b in zip(TOOLS,dz,db)]
            if all(rising):
                if self.lift is None:self.lift=step
                out.update(phase='settle_lift',lift_at=self.lift)
                if out.get('below_tip'):
                    out['phase']='lift' if settled else 'settle_lift'
                elif settled:
                    self.feed=now
                    out.update(phase='feed',feed_from=step)
            elif self.lift is not None or any(z>=VOXEL for z in dz):
                caught=[s for s,z,b in zip(SIDES,dz,db)
                        if b is not None and b<VOXEL and z>=VOXEL]
                out.update(phase='catch' if caught else 'resolve',inspect=caught)
            if self.overhead and self.stall and not all(rising):
                out.update(phase='resolve',shortfall=self.stall)
            return out

        if self.overhead:
            step_axis=_delta(now,prev,'axis')
            self.push.update(k for k,v in zip(TOOLS,step_axis) if k in cmds and v>0)
            if cmds and max(step_axis)<VOXEL:self.stall='no effective elbowward travel'
            elif cmds:self.stall=None
            out['local_trim_axis_mm']=_local_delta(now,self.feed)
        else:self.push.update(cmds)
        travel=_delta(now,self.feed,'axis')
        fronts=[_front(self.feed['front'],now['front'],s) for s in SIDES]
        out.update(lift_at=self.lift,feed_from=self.feed['at'],axis_mm=travel,blue_stripe_mm=fronts)
        # Some inward purchases obscure the arm camera, e.g. A036@83 left.
        # A local rim following the gripper is useful to preserve and inspect
        # but cannot substitute for independently observed garment advance.
        if self.overhead:
            partial=[s for s,k,x,lip,front in zip(SIDES,TOOLS,travel,out['local_trim_axis_mm'],fronts)
                     if None in front and k in self.push and x>=VOXEL and lip is not None and lip>=VOXEL]
            if partial:out['local_follow_only']=partial
        catches=[]
        advances=[]
        if self.retained:
            out['retained_at']=self.retained['at']
            for s in SIDES:
                delta=_front(self.retained['front'],now['front'],s)
                if None not in delta and min(delta)<=-BIN:catches.append(s)
                if self.overhead and None not in delta and max(delta)<=0:
                    i=SIDES.index(s)
                    if _delta(now,self.retained,'axis')[i]>=BIN and TOOLS[i] in self.push:
                        catches.append(s)
        for k,s,x,front in zip(TOOLS,SIDES,travel,fronts):
            if None in front or s in catches:continue
            if min(front)<=-BIN or (x>=BIN and k in self.push and max(front)<=0):
                catches.append(s)
            elif min(front)>=BIN and k in self.push and x>=VOXEL:
                advances.append(s)
        if catches:out.update(phase='catch',inspect=sorted(set(catches)))
        elif self.overhead and self.stall:
            out.update(phase='resolve',shortfall=self.stall)
        elif len(advances)==2:
            out['phase']='retained_feed' if settled else 'settle_feed'
            # Save a new landmark only for an actual gain. A quiet interval
            # must not erase where the last retained advance was observed.
            if settled and (not self.retained or any(
                    None not in delta and min(delta)>=BIN for delta in (
                    _front(self.retained['front'],now['front'],s) for s in SIDES))):
                self.retained=now
                out['retained_at']=step
        elif advances or any(v>=BIN for v in travel):
            out.update(phase='resolve',inspect=[s for s in SIDES if s not in advances])
        elif any(z<VOXEL or b is None or b<VOXEL for z,b in zip(dz,db)):
            out['phase']='resolve'
        else:out['phase']='feed'
        return out


def update(p,obs,spots):
    """Produce an optional diagnostic recommendation. Never modify verifier data."""
    bc=p['bilateral_check']
    wrap=p.get('wrap_context') or {}
    view=bc.get('forearm_preview') or {}
    if view.get('at')!=p['step']:view={}
    if _interrupted(p,bc) or (view.get('status')=='confirmed' and view.get('lower_free') in TOOLS):
        obs.paired_lift=None
        return
    now=_snapshot(p,obs)
    tr=obs.paired_lift
    if tr and (tr.run!=(p.get('lane'),p.get('job')) or (tr.last or tr.origin)['at']>p['step']):
        obs.paired_lift=tr=None
    # A newly observed potential upper pair may be tested without inherited
    # retention. The next view still needs the actual response on both arms.
    initial=overhead(p) and p.get('step')==0 and p.get('restore_from')
    pair=initial or wrap.get('pair') or bc.get('independent_pair') or bc.get('continued_pair') or view.get('status')=='confirmed'
    linked=all(view.get(k+'_upper_linked') for k in TOOLS)
    inside=all(spots[k]==['inner_upper','inner_upper'] for k in TOOLS)
    if not tr:
        if not now or not pair or not inside:return
        if not linked and not (p['upper_hem'].get('linked_pair') or all(
                len(set(p['upper_hem'][k]['yellow'].get('cameras') or []))>=2 for k in TOOLS)):return
        obs.paired_lift=tr=Track(p,now,linked)
    if linked:tr.linked=True
    if (not now or not pair or not inside or (p.get('last_translation') or {}).get('transfer_stop')
            or any(r.get('status')=='unverified' for r in (bc.get('current') or {}).values())):
        return dict(since=tr.origin['at'],phase='resolve')
    result=tr.observe(p,now,view,obs.neutral)
    if (tr.overhead and p.get('restore_from') and not (p.get('memory') or {}).get('restore_checked')
            and result['phase'] in ('feed','retained_feed','settle_feed')):
        # Keep the measured reference but withhold a transfer suggestion
        # until the operator resolves the physical restore in this episode.
        return dict(result,phase='settle_lift',restore_pending=True)
    return result
