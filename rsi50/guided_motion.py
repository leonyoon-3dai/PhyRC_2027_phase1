"""Ultra-authorized, measured translations in the reset wearer frame.

The existing contact, grip and clearance monitors still own every command. Servo
feedback never adds travel time, unrequested strokes or support.
"""
import numpy as np
from participant.score_first import policy
from .common import fields, add, lines
from .continuity import Window, hand_axis
from . import motion_anchor, transfer_pause

RULES="""
Plan ONE useful task per decision. Keep the proven 20Hz helper in safe pickup/carry. For clear
free travel bundle compatible segments up to the next obstacle or observation that can change
the action. Stable transport previously took seconds per decision, contact probes fractions.
Don't copy old timings or default to 5 moving + 10 neutral. Spend time settling only if needed.
Straight closed-grip translations: prefer jaw_goal_W_mm=[R0 right,away,up,R1 right,away,up,
travel_ticks,settle_ticks] in reset wearer mm. Give a full safe target up to the next event.
Both bases and lifts track it at 20Hz. Zero displacement counters drift. Use segments=[],
helper false, no feed or rotation. Travel 1..60 ticks, settling 0..60, <=8 mm/tick per tool.
Choose distance to an observable physical change, then ticks for that distance, not a fixed
small tick count. Measured lag correction within travel can use up to 1.25x nominal speed,
never over 8 mm/tick. A small anchor correction is possible even at zero target.
When motion_window.waypoints=true and the SAME existing wrist remains stable, you may concatenate
2 or 3 eight-number blocks (16 or 24 numbers, no ninth field). Each block is relative to the
MEASURED start of that leg. Prefer one coherent path, e.g. reshape the free corner then spread
it clear. The next leg needs fresh matching layers and actual tool travel. No waypoint for
insertion, new support, a blocked or ineffective test, or a disputed view. Keep a single short
probe for changes of contact. First depth evidence goes to review. Reappearance of the same
unconfirmed pair can be logged locally only after a fresh dual-view check.
When motion_window.check_lower_lip names the approaching hand, prefer appending a ninth
number for wristward approach: a trial tick INSIDE travel. Specify the TOTAL safe travel
and displacement in the first eight fields. Python continues beyond trial only while both
margins actually advance, the opening persists and both grips remain observable. Stop before
new contact. No insertion by extrapolation. Missing central evidence pauses translation
or returns control. New risks preempt the target. Never assign support from this check.
Use [] for ordinary segments, turns, probes with lift_probe, feed, release, helper or branch.
"""
def schema(base,side=None,waypoints=False):
    return fields(**base['properties'],jaw_goal_W_mm=dict(type='array',maxItems=24 if waypoints else 9 if side else 8,items=dict(type='number')))

def _frame(o,actual):
    w=actual.get('wearer') or {}
    if w.get('source')!='reset' or 'base_yaw_W_deg' not in w:
        raise ValueError('No reset wearer frame. Use ordinary segments.')
    base=policy.rot(o['base_pose_world'][0])[:,0]
    a=np.arctan2(base[1],base[0])-np.deg2rad(float(w['base_yaw_W_deg'][0]))
    return np.array([[np.cos(a),-np.sin(a),0],[np.sin(a),np.cos(a),0],[0,0,1.]])

def _command(velocity,o):
    # velocity in world mm per tick. Integrator gains are 616 and 1540 mm/s.
    out=np.zeros((2,9),np.float32)
    for k,base in enumerate(o['base_pose_world']):
        out[k,:2]=velocity[k]@policy.rot(base)[:,:2]/30.8
    out[:,3]=velocity[:,2]/77
    return out

def translate(raw,actual,o,side=None,packet=None):
    req=raw.get('jaw_goal_W_mm')
    if not req:return raw,None
    anchor=motion_anchor.Anchor(packet or {},raw)
    if len(req) in (16,24):
        if not anchor.enabled or not packet.get('motion_window',{}).get('waypoints'):
            raise ValueError('Use one translation until the existing wrist and grips are stable.')
        legs=[]
        segments=[]
        for i in range(0,len(req),8):
            d,s=_single(dict(raw,jaw_goal_W_mm=req[i:i+8]),actual,o)
            s.anchor=anchor
            s.part=i//8
            if legs:legs[-1].following=s
            legs.append(s)
            segments.extend(d['segments'])
        return dict(raw,segments=segments),legs[0]
    d,s=_single(raw,actual,o,side)
    s.anchor=anchor
    # A stationary target normally receives feedback compensation. For a
    # one-tool exchange probe that would actuate both tools and invalidate
    # the independent test. Keep actual drift checks on both sides.
    if (len(req)==8 and (packet or {}).get('upper_test',{}).get('exchange_goal') in ('R0','R1')
            and raw.get('stage') in ('wrists','arms')):
        passive=np.flatnonzero(~np.any(s.target,axis=1))
        if len(passive)==1:s.passive_tool=int(passive[0])
    return d,s


def _single(raw,actual,o,side=None):
    req=raw.get('jaw_goal_W_mm')
    if not req:return raw,None
    if (len(req) not in (8,9) or not np.isfinite(req).all() or raw.get('segments') or raw.get('close_run')
        or raw.get('use_pickup_transport') or raw.get('lift_probe') or any(raw.get('r0_feed_W_mm_roll_deg',[]))
        or not np.all(o['gripper_close_command']) or raw.get('effect')=='slipped'):
        raise ValueError('Use [] or one approved translation, closed grips, no slip, branch, lift probe, feed or segments.')
    n,hold=req[6:8]
    trial=req[8] if len(req)==9 else None
    if trial is not None:
        axis=hand_axis(actual.get('wearer') or {},side) if side else None
        if (side not in ('left','right') or axis is None or int(trial)!=trial or not 0<trial<n
                or raw.get('effect') in ('blocked','ineffective') or raw.get('crossing_fold')
                or raw.get('bilateral_now') or raw.get(side+'_state') in ('held','lost')):
            raise ValueError('Trial requires a clear approaching hand and an interior travel tick. Otherwise use eight fields.')
    else:axis=None
    if not (1<=n<=60 and 0<=hold<=60 and int(n)==n and int(hold)==hold):
        raise ValueError('Specify integral travel and settling ticks within the segment limits.')
    displacement=np.asarray(req[:6],dtype=float).reshape(2,3)
    if not np.any(displacement) or np.linalg.norm(displacement,axis=1).max()>8*n:
        raise ValueError('Use ordinary segments for neutral holds. Limit commanded translation to 8 mm/tick.')
    if trial and not np.any(displacement@axis>0):
        raise ValueError('Internal lip checks are for wristward approach. Use eight fields for other moves.')
    axes=_frame(o,actual)
    target=displacement@axes.T
    nominal=_command(target/n,o)
    segments=[dict(steps=int(n),robots=nominal.tolist())]
    if hold:segments.append(dict(steps=int(hold),robots=np.zeros((2,9)).tolist()))
    return dict(raw,segments=segments),Stroke(target,axes,int(n),int(hold),side if trial else None,axis,int(trial) if trial else None)

def _sections(sections):
    return {side:float(sec['at_tip20']['signed_gap_30deg']) for side,sec in (sections or {}).items()
            if sec and sec.get('at_tip20') and sec['at_tip20'].get('two_robot_fraction')
            and sec['at_tip20'].get('signed_gap_30deg') is not None}

class Stroke:
    def __init__(self,target,axes,n,hold,side=None,axis=None,trial=None):
        self.side,self.axis,self.trial=side,axis,trial
        self.changed_view=False
        self.target,self.axes,self.n,self.hold=target,axes,n,hold
        self.step=None
        self.freeze=None
        self.passive_tool=None
        self.anchor=self.following=None
        self.part=0

    def start(self,job,tick,jaws,sections):
        self.job,self.step,self.origin=job,tick,np.array(jaws,copy=True)
        self.gaps=_sections(sections)
        self.window=Window(sections,self.side,self.axis,self.trial)
        self.peak=np.zeros(2)
        self.settled=False
        self.ready=None
        add(job/'guided.jsonl',dict(at=tick,event='start',target_W_mm=(self.target@self.axes).round(4),
            travel=self.n,settle=self.hold,gaps=self.gaps,check=self.trial,side=self.side,
            decision=self.anchor.at if self.part else tick,part=self.part))

    def observed(self,jaws):
        return (np.asarray(jaws)-self.origin)*1000

    def assess(self,tick,o,jaws,sections,grip=None,protected=False):
        k=tick-self.step
        self.ready=None
        if not np.all(o['gripper_close_command']):return 'jaw closure lost'
        if (self.part or self.following) and grip!=[True,True]:return 'waypoint grips no longer clear'
        before=self.window.pausing
        reason=self.window.examine(k,sections,grip,protected)
        self.changed_view=before!=self.window.pausing
        if reason:return reason
        # Preserve the original guard for partially corroborated starts.
        now=_sections(sections)
        for side,gap in self.gaps.items():
            if side not in self.window.gap.start and gap>0 and (side not in now or now[side]<=0):
                return f'{side} visible gap lost during translation'
        moved=self.observed(jaws)
        if not np.all(np.isfinite(moved)):return 'jaw measurement unavailable'
        length=np.linalg.norm(self.target,axis=1)
        along=(moved*self.target).sum(axis=1)/np.maximum(length,1e-6)
        self.peak=np.maximum(self.peak,along)
        # A retreat larger than one commanded increment, or transverse tracking
        # error outside a single stroke's speed envelope, merits a fresh view.
        if np.any(self.peak-along>8):return 'jaw recoiled'
        cross=moved-self.target*(along/np.maximum(length,1e-6))[:,None]
        if np.any(np.linalg.norm(cross,axis=1)>8):return 'unplanned transverse or anchor drift'
        if k>=self.n+self.hold:
            if not self.window.pausing:self.ready=tick
            return 'central lips unresolved at target boundary' if self.window.pausing else 'target interval complete'
        if k<self.n and not self.settled:
            reason=self.window.progress(k,sections,along,length)
            if reason:return reason
        if np.all((length==0)|(along>=length)):self.settled=True
        return None

    def repeated(self,actor,tick,o,event):
        if (not self.anchor or self.trial or self.window.pausing or
            event!=f'new opening or depth cue at {self.anchor.side}; check actual layers'):return False
        proof=self.anchor.check(actor,tick,o,repeat=True)
        if not proof:return False
        self.window.record['repeat_depth']=proof
        return True

    def waypoint(self,actor,tick,o,jaws,sections):
        """Only at the exact end of a previous leg, after all outside guards."""
        if (not self.following or self.ready!=tick or tick!=self.step+self.n+self.hold or
            self.window.pausing or self.window.idle or self.changed_view):
            return 'reinspect before next translation'
        gaps=self.window.record.get('gaps',{})
        if any(gap>0 and (name not in gaps or gaps[name]['status']!='visible'
                or gaps[name]['gap_mm']<.65*gaps[name]['start_mm']) for name,gap in self.gaps.items()):
            return 'recheck diminished or uncorroborated opening before next translation'
        actual=self.observed(jaws)
        lengths=np.linalg.norm(self.target,axis=1)
        # Require actual forward motion, and residual within a single
        # nominal increment. Never compensate missed travel in the next leg.
        error=np.linalg.norm(actual-self.target,axis=1)
        if (np.any(error>np.maximum(1.5,lengths/self.n)) or
            np.any((lengths>0)&((actual*self.target).sum(axis=1)<=0))):
            return 'waypoint actual displacement incomplete'
        proof=self.anchor.check(actor,tick,o)
        if not proof:return 'recheck wrist layers before next translation'
        self.window.record['waypoint']=proof
        self.ready=None
        self.finish(tick,jaws,'waypoint verified')
        self.following.start(self.job,tick,jaws,sections)
        # Keep the earlier reference if a small degradation accumulated.
        # A waypoint may not reset the opening monitor to a narrower baseline.
        first=self.window.gap.start
        for name,gap in self.following.window.gap.start.items():
            self.following.window.gap.start[name]=max(gap,first.get(name,gap))

    def command(self,tick,o,jaws):
        k=tick-self.step
        if self.freeze or k>=self.n or self.settled or self.window.pausing:
            a=np.zeros((2,9),np.float32)
        else:
            a=self._move(k-self.window.idle,o,jaws)
        if self.passive_tool is not None:a[self.passive_tool]=0
        self.window.log(self.job,self.step,k,a)
        return a

    def _move(self,k,o,jaws):
        # Compare actual and intended displacement in the same world frame.
        # No catch-up after an occlusion, no reversal at the endpoint.
        moved=self.observed(jaws)
        ref=self.target*(k/self.n)
        v=self.target/self.n+.35*(ref-moved)
        lengths=np.linalg.norm(self.target,axis=1)
        factor=1. if self.window.idle else 1.25
        limit=np.minimum(8.,np.where(lengths>0,factor*lengths/self.n,1.5))
        v*=np.minimum(1,limit/np.maximum(np.linalg.norm(v,axis=1),1e-8))[:,None]
        direction=self.target/np.maximum(lengths,1e-8)[:,None]
        along=(v*direction).sum(axis=1)
        left=((self.target-moved)*direction).sum(axis=1)
        v+=direction*(np.clip(along,0,np.maximum(left,0))-along)[:,None]
        reached=(moved*self.target).sum(axis=1)>=lengths**2
        v[reached & (lengths>0)]=0.
        return _command(v,o)

    def finish(self,tick,jaws,reason):
        row=dict(at=tick,from_step=self.step,event='observed',reason=reason,
                 target_W_mm=(self.target@self.axes).round(3).tolist(),
                 actual_W_mm=(self.observed(jaws)@self.axes).round(3).tolist(),
                 remaining_W_mm=((self.target-self.observed(jaws))@self.axes).round(3).tolist())
        if getattr(self,'freeze',None):row['transfer_stop']=dict(self.freeze,neutral_ticks=tick-self.freeze['at'])
        row.update(held_ticks=self.window.idle,stationary_rechecks=self.window.rechecks,
                   trial=self.trial,continued=self.window.passed,side=self.side)
        if self.window.record and (self.window.pausing or 'complete' not in reason):
            row['last_evidence']=self.window.record
        add(self.job/'guided.jsonl',row)
        return row

def validate(job,decisions,commands,legacy=False):
    """Each feedback action must belong to the exact interval Ultra authorized."""
    events=lines(job/'guided.jsonl')
    observations=iter([] if legacy else lines(job/'continuity.jsonl'))
    boundaries={d['at']:d for d in decisions}
    pending=None
    next_leg=None
    requests={d['at']:d['jaw_goal_W_mm'] for d in decisions if d.get('jaw_goal_W_mm')}
    for e in events:
        k=e['at']
        if e['event']=='start':
            if next_leg is None:
                owner=k
                part=0
                route=requests.pop(k,None)
                if not route or len(route) not in ((8,) if legacy else (8,9,16,24)):
                    raise ValueError('Missing translation authorization')
            else:
                if next_leg!=k or k in boundaries:raise ValueError('Noncontiguous waypoint')
                part+=1
                next_leg=None
            r=route if len(route)<=9 else route[8*part:8*part+8]
            if (pending or not r or e.get('decision',k)!=owner or e.get('part',0)!=part
                or [e['travel'],e['settle']]!=r[6:8]
                or e.get('check')!=(r[8] if len(r)==9 else None)
                or len(r)==9 and (e.get('side') not in ('left','right') or not 0<r[8]<r[6])
                or not np.allclose(np.reshape(r[:6],(2,3)),e['target_W_mm'],atol=.0001)):
                raise ValueError('No matching translation authorization')
            pending=e
        elif e['event']=='observed':
            if not pending or pending['at']!=e['from_step']:raise ValueError('Unpaired translation event')
            stop=_interval(commands,pending,k,observations,boundaries,legacy)
            if stop and e.get('transfer_stop')!=dict(stop,neutral_ticks=k-stop['at']):
                raise ValueError('Missing stationary handover')
            if not stop and e.get('transfer_stop'):raise ValueError('Unexpected stationary handover')
            if e.get('reason')=='waypoint verified':
                proof=(e.get('last_evidence') or {}).get('waypoint')
                if (len(route)<16 or (part+1)*8>=len(route) or
                    k-pending['at']!=sum(r[6:8]) or e.get('held_ticks')!=0):
                    raise ValueError('Waypoint not authorized')
                _proof(proof,commands,k,owner)
                actual=np.array(e['actual_W_mm'])
                target=np.reshape(r[:6],(2,3))
                lengths=np.linalg.norm(target,axis=1)
                if (actual.shape!=(2,3) or not np.isfinite(actual).all() or
                    np.any(np.linalg.norm(target-actual,axis=1)>np.maximum(1.5,lengths/r[6])+.002)
                    or np.any((lengths>0)&((actual*target).sum(axis=1)<=0))):
                    raise ValueError('Missing physical waypoint progress')
                next_leg=k
            pending=None
        else:raise ValueError('Unrecognized translation event')
    if pending:_interval(commands,pending,len(commands)-1,observations,boundaries,legacy)
    if next(observations,None) is not None:raise ValueError('Unowned feedback evidence')
    if requests or next_leg is not None:raise ValueError('Unrecorded translation request')

def _proof(proof,commands,k,owner):
    if (not proof or proof.get('at')!=k or proof.get('decision')!=owner or
            not motion_anchor.matches(proof.get('before'),proof.get('now'))):
        raise ValueError('Missing matching layer evidence')
    side=next(iter(proof['before']))
    for t in (owner,k):
        status=commands[t].get('status',{})
        if (status.get('sustained') or side not in motion_anchor.SIDES or
            any(status.get(s)!=(s==side) for s in motion_anchor.SIDES)):
            raise ValueError('Missing matching wrist status')
    return side

def _interval(commands,start,end,observations,boundaries,legacy):
    a=start['at']
    if not a<end<=a+start['travel']+start['settle']:raise ValueError('Interval ownership')
    idle=0
    waiting=False
    stop=None
    for k in range(a,end):
        if k!=a and k in boundaries:raise ValueError('Crossed a decision boundary')
        x=np.asarray(commands[k]['action'])
        if x.shape!=(2,9) or not np.isfinite(x).all():raise ValueError('Missing feedback action')
        if not legacy:
            rec=next(observations,None)
            if (not rec or rec['at']!=k or rec['owner']!=a or rec['checking']!=start.get('check')
                    or x.any() and not rec['active']):
                raise ValueError('Feedback ownership mismatch')
            stop=transfer_pause.validate_stop(rec,k,commands,start,boundaries.get(a),stop)
            ev=rec['evidence']
            rows=ev.get('gaps',{})
            if 'repeat_depth' in ev:
                side=_proof(ev['repeat_depth'],commands,k,start.get('decision',a))
                if (k==a or rec['hold'] or commands[k-1]['status'].get(side)!=False or
                    not commands[k].get('save') or any(r['status']!='visible' for r in rows.values())):
                    raise ValueError('Invalid repeated depth cue')
            if rec['hold']:
                if rec['active'] or x.any() or not any(r['status']=='occluded' for r in rows.values()):
                    raise ValueError('No motion during occlusion')
                idle+=1
                waiting=True
            elif waiting:
                if not ev.get('reacquired') or not rows or any(r['status']!='visible' for r in rows.values()):
                    raise ValueError('Missing reacquisition before resuming')
                waiting=False
            if x.any() and start.get('check') and k-a-idle>=start['check']:
                p=ev.get('progress',{})
                if (not rec['continued'] or p.get('side')!=start['side'] or p['lower_mm']<=0
                    or p['upper_mm']<0 or p['gap_mm']<.65*p['initial_gap_mm']):
                    raise ValueError('No cloth evidence to continue')
        v=np.column_stack((x[:,:2]*30.8,x[:,3]*77))
        if (x[:,[2,4,5,6,7,8]].any() or np.linalg.norm(v,axis=1).max()>8.001
            or k>=a+start['travel'] and x.any()):
            raise ValueError('Unexpected feedback action')
    return stop
