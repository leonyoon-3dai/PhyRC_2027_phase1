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


# Post-wrap HITL. The caller has authenticated the source slot. Nothing from
# the parent can establish either current contact, wrist retention or load.
_FIRST=('One closed paired vertical test now if both folds and the whole swept path are clear. '
        'Use wrists, wrap_test lift, both enveloped on coverage. jaw_goal_W_mm=[0,0,dZ0,0,0,dZ1,travel,settle], '
        'both dZ positive, segments empty, or one simultaneous manual lift and a neutral segment. '
        'Keep span, avoid turns. Give wrap_evidence or a changed physical premise. '
        'No helper, lift_probe, hold claim, opening or load credit.')
_CONTINUE=('If both backed folds follow, lift together to clear the obstruction. '
           'Compare both jaws, blue folds and the hanging edge through settling. '
           'Once clear, preserve the gain and feed left toward its elbow with right slack.')
_FEED=('Preserve the working lift. Feed left toward its elbow with a coordinated right follow, '
       'wrap_test feed. Compare left blue and stripe motion, preserve the right gain. '
       'If caught relieve tension. Use normal independent checks for any later handoff or release.')
_CATCH=('Do not replay the pull. Inspect the lagging side, any recoil and the actual tool path. '
        'Preserve the other return. Change the physical premise, ease closed tension or branch.')
_PROTECT=('Protect both purchases. Resolve visibility or slip before motion, or change origin. '
          'This observation does not authorize simultaneous motion.')


def _regrip(p):
    row=(p.get('lessons') or [None])[0]
    return isinstance(row,dict) and row.get('left_regrip') is True


def _capture(p,arm):
    """A new two-tool test starts only after this episode's seated R1 proof."""
    bc=p.get('bilateral_check') or {}
    row=((bc.get('exchange') or {}).get('repinch') or {}).get('R1') or {}
    t,verified=row.get('at'),row.get('tested')
    if (row.get('restored') or type(t) is not int or type(verified) is not int or
            not 0<=t<verified<=p['step'] or (bc.get('center_exchange') or {}).get('stage')!='linked'):
        return
    live=p.get('seated_capture') or {}
    state=getattr(arm,'seated_capture',None) or {}
    if live:
        if live.get('phase')!='linked' or live.get('at')!=p['step'] or live.get('close_at')!=t:return
    elif state.get('at')!=t or not state.get('done'):return
    return verified


def active(p):
    """Restrict the new cue to an explicitly assigned, verified post-wrap lineage."""
    head=(p.get('lessons') or [None])[0]
    source=p.get('restore_from') or {}
    return bool(p.get('lane') in ('A','B') and p.get('wrist_mode')=='adaptive'
                and isinstance(head,dict) and (head.get('paired_lift') is True or _regrip(p))
                and head.get('post_wrap_only') is True and head.get('retain_wrap') is True
                and source.get('stage') in ('wrists','arms')
                and type(source.get('parent_id')) is int and type(source.get('parent_step')) is int)


def _scope(p):
    bc=p.get('bilateral_check') or {}
    return (active(p) and p.get('stage') in ('check','enter','wrists','arms')
            and p.get('closed')==[[1],[1]] and not p.get('helper_available')
            and not bc.get('upper_complete') and not (p.get('front_feed') or {}).get('active')
            and not (p.get('rear_route') or {}).get('free_tool')
            and (p.get('seated_capture') or {}).get('phase') in (None,'linked'))


def _present(p):
    """Visible material by EACH closed tool, independent of underside and load."""
    data=p.get('actual') or {}
    w=data.get('wearer') or {}
    hem=p.get('upper_hem') or {}
    views=data.get('wrist_view') or []
    jaws=w.get('jaw_W') or []
    gaps=data.get('finger_origin_spacing') or []
    if (w.get('source')!='reset' or hem.get('at')!=p.get('step')
            or len(jaws)!=2 or any(len(x)!=3 or not all(map(_number,x)) for x in jaws)
            or len(gaps)!=2 or not all(_number(x) and x>0 for x in gaps)
            or len(views)!=2 or not all((r.get('cloth_px_within63mm') or 0)>0 for r in views)
            or any(not x for x in (p.get('memory') or {}).get('near_cloth') or [])):return
    trims=[]
    for tool,side in zip(TOOLS,SIDES):
        h=hem.get(tool) or {}
        y=h.get('yellow') or {}
        # The opposing wrist camera often cannot see inside a closed R1.
        # Local material is sufficient to attempt a CLOSED diagnostic only.
        # R1 may reach the left half of a continuous central lip. In this
        # mission side describes the sample location, never the tool identity.
        left_bite=(_regrip(p) and tool=='R1' and h.get('side')=='left')
        if ((h.get('side')!=side and not left_bite)
                or not _number(h.get('normal_mm')) or h['normal_mm']<=0
                or not _number(h.get('inward_mm')) or h['inward_mm']<=0):return
        trims.append(y.get('distance_mm'))
    return dict(at=p['step'],height=[x[2] for x in jaws],gaps=gaps,trim=trims,
                span=round(math.dist(*jaws),1))


def _loss(p):
    prev=(p.get('history') or [{}])[-1]
    cue=str(p.get('event','')).lower()
    return bool((p.get('wrap_context') or {}).get('exposed')
            or any(word in cue for word in ('grip loss','support lost','peel','slip'))
            or (p.get('last_translation') or {}).get('transfer_stop')
            or prev.get('effect')=='slipped' or prev.get('restore_grips')=='lost'
            or any(prev.get(s+'_wrap')=='outside' or prev.get(s+'_state')=='lost' for s in SIDES))


def _paired_response(p,arm,now,out):
    """Use one episode's actual, adjacent measurements. No accumulation across gaps."""
    key=(p['lane'],p.get('job'),p['restore_from']['parent_id'],p['restore_from']['parent_step'])
    state=getattr(arm,'paired_lift_state',None)
    if not state or state['key']!=key or state['last']['at']>now['at']:
        state=dict(key=key,origin=now,last=now)
        if arm is not None:arm.paired_lift_state=state
    prev=state['last']
    hem=p['upper_hem']
    origin=state['origin']
    tip=_tip_height(p,now)
    out.update(since=origin['at'],height_W_mm=now['height'],jaw_vs_origin_mm=_delta(now,origin,'height'),
               gap_change_mm=_delta(now,origin,'gaps'),span_change_mm=round(now['span']-origin['span'],1),
               trim_distance_mm=now['trim'],jaw_minus_tip_z_mm=tip)
    if prev['at']==now['at']:
        if state.get('result'):out.update(state['result'])
        return
    state['last']=now
    prior=(p.get('history') or [{}])[-1]
    linked=prior.get('at')==prev['at']==hem.get('previous_at')
    z=_delta(now,prev,'height')
    blue=[(hem.get(tool) or {}).get('blue_rise_mm') if linked else None for tool in TOOLS]
    ledger=p.get('executed_motion') or {}
    sent=(linked and prior.get('wrap_test')=='lift' and ledger.get('simultaneous') is True
          and all(tool+'.lift+' in (ledger.get('last_sent') or ()) for tool in TOOLS))
    raised=sent and min(z)>0 and max(z)>=VOXEL
    follow=[None if not _number(b) or dz<VOXEL else b>0 and abs(b-dz)<abs(dz)
            for dz,b in zip(z,blue)]
    read=dict(previous_at=prev['at'],jaw_up_mm=z,blue_up_mm=blue,blue_follows=follow,
              simultaneous_rise=raised,prior_test=prior.get('wrap_test'))
    central=(p.get('elbow_transfer') or {}).get('center') or {}
    lower=central.get('lower') or {}
    if linked and not lower.get('conflict'):read['lower_change_mm']=lower.get('delta')
    if raised:
        state['moved_at']=now['at']
        if all(follow):
            state['supported_rise']=now
        elif False in follow:
            state.pop('supported_rise',None)
    # Remember the witnessed co-rise through a quiet view, never across a
    # grip change, lost purchase or a return to the pre-lift height.
    witness=state.get('supported_rise')
    if witness and (not linked or min(out['jaw_vs_origin_mm'])<=0 or
            (prior.get('wrap_test')!='feed' and any(
                _number(b) and b<=-VOXEL and b<dz-VOXEL for dz,b in zip(z,blue)))):
        read['check_recoil']=True
        state.pop('supported_rise')
    if state.get('moved_at') is not None:read['moved_at']=state['moved_at']
    if state.get('supported_rise'):read['co_rise_at']=state['supported_rise']['at']
    read['inspect']=bool(read.get('check_recoil') or (sent and (not raised or False in follow))
                         or ledger.get('blocked'))
    if _regrip(p):
        # Never latch continuation on a command. Observed response governs
        # the next phase even when an actuator moved without carrying cloth.
        _transfer_response(p,state,read,linked,prior)
    elif prior.get('wrap_test')=='feed' and linked and _commands(p) and not read['inspect']:
        state['feeding']=True
    read['feeding']=state.get('feeding',False)
    state['result']=read
    out.update(read)


def prepare(p,arm=None):
    """Fresh closed-pair guidance, independent of permission to open or claim support."""
    p.pop('paired_lift',None)
    capture=_capture(p,arm) if _regrip(p) and _scope(p) else None
    if not _scope(p) or (_regrip(p) and capture is None):
        if arm is not None and hasattr(arm,'paired_lift_state'):arm.paired_lift_state=None
        return
    now=_present(p)
    phase='probe'
    pending=not ((p.get('restore_test') or {}).get('verified') or
                 (p.get('memory') or {}).get('restore_checked'))
    out=dict(at=p['step'],order='R0 left, R1 right',restore_pending=pending,load_credit=False)
    if capture is not None:out['capture_tested_at']=capture
    if _loss(p) or not now:
        if arm is not None:arm.paired_lift_state=None
        phase,advice='protect',_PROTECT
    else:
        _paired_response(p,arm,now,out)
        lower=min(range(2),key=now['height'].__getitem__)
        cue=(' Give the lower '+TOOLS[lower]+' slightly more rise if clear.'
             if abs(now['height'][0]-now['height'][1])>=VOXEL else ' Keep the rise balanced.')
        tips=out.get('jaw_minus_tip_z_mm')
        if out.get('correction'):
            phase=out['correction']
            advice=_ADJUST[phase]
        elif out.get('inspect'):
            phase,advice='resolve',_CATCH
        elif out.get('feeding') or (out.get('co_rise_at') is not None and tips and min(tips)>=0):
            phase,advice='left_feed',_FEED
        elif out.get('moved_at') is not None:
            phase,advice='lift',_CONTINUE+cue
            if out.get('co_rise_at') is None:
                advice='Check both backing folds in current images. Missing blue is unresolved. '+advice
        else:
            advice=_FIRST+cue
        if _regrip(p) and phase in ('lift','left_feed','correct_motion'):
            advice+=' '+_LANE[p['lane']]
        if pending:
            advice+=(' First view: untried and untested. Then assess the prior stroke. '
                     'Only actual coupled travel can verify restoration.')
    out.update(phase=phase,next=advice)
    p['paired_lift']=out
    # Replace contradictory generic motion suggestions only. Preserve the
    # evidence, stage identifiers, exchange logic and independent decisions.
    for section,key in (('upper_test','next_check'),('overhead_strategy','priority'),
            ('left_transfer','advice'),('elbow_transfer','advice'),('rear_route','order'),
            ('bilateral_check','load_policy')):
        # Only bilateral.prepare can add load-policy fields and their response schema.
        if section=='bilateral_check' and key not in (p.get(section) or {}):continue
        if p.get(section):p[section][key]=advice
    center=(p.get('bilateral_check') or {}).get('center_exchange')
    if center:center['advice']=advice
    strategy=p.get('overhead_strategy')
    if strategy:
        strategy.update(instruction='The current paired_lift supersedes old single-jaw and lowering advice. '
             'Use wrists, no held, arm or bilateral claim. Both grips remain closed. '
             'Stop on slip, exposure, snag or unsafe clearance.',
             objective='Lift the same backed lip together. Then preserve the right gain and advance the left arm.')
    if capture is not None:
        # Publish the current priority without changing the baseline phase
        # or the mode/permissions used by independent checks.
        if strategy:
            strategy.update(phase=phase,instruction=(
                'Current paired_lift governs closed movement. Use wrists, no opening, load or hold claim. '
                'Compare actual jaw, upper lip, lower band and blue response separately. '
                'Change the physical premise or branch if this correction fails.'))
        if p.get('upper_test'):p['upper_test']['focus']=phase
    return out


def _moving(d):
    return bool(d.get('jaw_goal_W_mm') or d.get('lift_probe') or d.get('use_pickup_transport')
       or any(d.get('r0_feed_W_mm_roll_deg') or [])
       or any(any(row) for part in d.get('segments') or [] for row in part['robots']))


def _closed_test(d):
    if (d.get('stage')!='wrists' or d.get('effect')=='slipped'
            or d.get('restore_grips')=='lost' or d.get('restore_action')=='failed'
            or any(d.get(k) for k in ('arms_bearing','bilateral_now','settled_both','load_test',
                                      'lift_probe','use_pickup_transport'))
            or any(d.get('r0_feed_W_mm_roll_deg') or [])
            or any(d.get(s+'_state') in ('held','lost') or d.get(s+'_wrap')=='outside' for s in SIDES)):
        return False
    return all(not row[8] for part in d.get('segments') or [] for row in part['robots'])


def _stroke(d,vertical):
    """Check both raw goals and translated commands. A grip switch is never exempt."""
    parts=d.get('segments') or []
    goal=d.get('jaw_goal_W_mm') or []
    if goal:
        if (len(goal)!=8 or not all(map(_number,goal)) or min(goal[6:])<=0
                or not all(any(goal[j:j+3]) for j in (0,3))):return False
        if vertical and (min(goal[2],goal[5])<=0 or any(goal[j] for j in (0,1,3,4))):return False
        if not parts:return True
    if len(parts)!=2 or any(any(r) for r in parts[1]['robots']) or min(s['steps'] for s in parts)<=0:
        return False
    for row in parts[0]['robots']:
        if not any(row[:8]) or row[8]:return False
        if vertical:
            if row[3]<=0 or row[2] or any(row[4:]):return False
            # A pure wearer-Z goal projects onto slightly pitched bases.
            # Only guided_motion translates such goals (raw segments must
            # be empty). Reject a physical horizontal stroke, even if guided.
            if any(row[:2]) and (not goal or
                    math.hypot(*row[:2])*30.8*parts[0]['steps']>=VOXEL):return False
    return True


def permits(d,p):
    """Only for the pending-repinch motion veto. Never bypass a safety or grip check."""
    cue=p.get('paired_lift') or {}
    if (not _scope(p) or not cue or cue.get('at')!=p.get('step') or d.get('close_run')
            or cue.get('phase')=='protect' or _loss(p) or not _present(p)
            or not _closed_test(d)):return False
    if _regrip(p):
        # The seated path never waives an untested closure, including when
        # an independent verifier has invalidated it since preparation.
        bc=p.get('bilateral_check') or {}
        row=((bc.get('exchange') or {}).get('repinch') or {}).get('R1') or {}
        if not row.get('tested') or cue.get('capture_tested_at')!=row['tested']:return False
    if cue.get('phase')=='probe' and (p.get('restore_test') or {}).get('first_view'):
        if d.get('restore_action')!='untried':return False
    test=d.get('wrap_test')
    if test=='lift':
        return _stroke(d,True)
    # Differential feed is assessed by the existing transfer/retention guards.
    # It has no vertical prescription. Do not accept it as a restoration probe.
    if test=='feed' and cue.get('moved_at') is not None and cue.get('phase') in ('lift','left_feed'):
        return (not cue.get('restore_pending') or d.get('restore_action')=='worked') and _stroke(d,False)
    return False


def check(d,p):
    """Veto only the paired diagnostic. Original rules own handoffs and later work."""
    cue=p.get('paired_lift') or {}
    if (not _scope(p) or not cue or cue.get('at')!=p.get('step')
            or d.get('close_run') or not _moving(d)):return
    if cue.get('phase')=='probe':
        if not permits(d,p):return _FIRST+' Use untried at first view. If unsafe, settle or branch.'
    elif d.get('wrap_test')=='lift' and d.get('stage') in ('wrists','check'):
        if not permits(d,p):return _PROTECT if cue.get('phase')=='protect' else _FIRST
    elif cue.get('phase')=='protect' and d.get('wrap_test')=='feed':
        return _PROTECT


_LANE={
    'A':'A: after clearance, ease excess height without pressing, then carry left-led down the observed '
        'forearm slope. Preserve the right gain. Verify the lower edge follows, not just the elevated trim.',
    'B':'B: after clearance, supply slack by bringing R1 inward without dragging its return. '
        'Lead toward the left elbow with R0 and coordinate a shorter right follow.'}
_ADJUST={
    'correct_motion':'Stop the missed translation. Compare actual base and jaw travel. Check extension, '
        'heading or drift cancellation before assigning a snag. Change the base path or joint contribution '
        'with both closed. Verify the delivered forward motion. If that fails, change mechanism or origin.',
    'ease_height':'Do not repeat the level pull. Preserve forward depth and both closed grips. '
        'Ease excess height with clearance, then follow the forearm slope with R0 leading. '
        'Check for slack and lower-band follow. If still caught, change path or branch.',
    'ease_span':'Do not repeat the pull. Keep both closed and preserve the right return. '
        'Supply slack by easing R1 inward. Compare actual span and the left backing, then feed left-led '
        'only if clear. If still caught, change path or branch.',
    'resolve':_CATCH}


def _component(row,k,i):
    a=row.get(k) or []
    if len(a)>i and _number(a[i]):return a[i]


def _transfer_response(p,state,read,linked,prior):
    """Separate control failure and garment lag using matching public observations."""
    e=p.get('elbow_transfer') or {}
    mode=prior.get('wrap_test')
    state['feeding']=False
    if mode not in ('feed','settle','recover') or (
            mode!='feed' and not state.get('transfer_started')):return
    state['transfer_started']=True
    if not linked or e.get('at')!=p['step'] or e.get('previous_at')!=prior.get('at'):
        read['correction']='resolve'
        return
    phase=e.get('baseline_phase',e.get('phase'))
    rows=[e.get(s) or {} for s in SIDES]
    def values(key,index):return [_component(row,key,index) for row in rows]
    def center(name):
        row=(e.get('center') or {}).get(name) or {}
        return _component(row,'delta',0) if not row.get('conflict') else None
    request,jaw,base=(values(k,1) for k in ('requested','jaw','base'))
    blue=values('arm_change',2)
    upper,lower=center('upper'),center('lower')
    rim=_component(rows[0],'arm_change',0)
    # An obscured hand or a camera switch is not a zero. A positive upper
    # sample alone cannot establish progress of the hanging panel.
    advance=any(_number(x) and x>=VOXEL for x in (upper,rim))
    lag=bool(advance and _number(lower) and lower<VOXEL)
    backing_lag=bool(advance and _number(blue[0]) and blue[0]<=0)
    delivered=any(_number(x) and x>=VOXEL for x in jaw)
    missing=[s for s,want,got in zip(SIDES,request,jaw)
             if _number(want) and want>=VOXEL and _number(got)
             and (got<VOXEL or want-got>max(VOXEL,got))]
    opposed=[s for s,b,g in zip(SIDES,base,jaw) if _number(b) and _number(g)
             and b>=VOXEL and b-g>max(VOXEL,g)]
    event=str(p.get('event','')).lower()
    drift=bool('transverse or anchor drift' in event or 'jaw recoiled' in event)
    read['feed_evidence']=dict(baseline_phase=phase,request_body_mm=request,jaw_body_mm=jaw,
        base_body_mm=base,blue_front_mm=blue,upper_body_mm=upper,lower_body_mm=lower,
        left_rim_axis_mm=rim,lower_lag=lag,backing_lag=backing_lag,
        missed=missing,base_jaw_mismatch=opposed,drift_or_recoil=drift)
    if (e.get('possible_peeling') or phase=='protect' or
            (p.get('left_transfer') or {}).get('response',{}).get('right')=='retreat_candidate'):
        read['correction']='resolve'
    elif missing or opposed or drift or phase=='correct_motion' or e.get('motion_shortfall'):
        read['correction']='correct_motion'
    elif (lag or backing_lag or phase in ('relieve','ease_height') or
          (_number(lower) and lower<=-VOXEL) or
          delivered and _number(lower) and lower<VOXEL and _number(blue[0]) and blue[0]<=0):
        read['correction']='ease_height' if p['lane']=='A' else 'ease_span'
    elif read.get('inspect') or (mode=='feed' and not delivered):
        read['correction']='resolve'
    elif (_number(lower) and lower>=VOXEL or
          _number(blue[0]) and blue[0]>=VOXEL and advance or e.get('advance_candidate')):
        state['feeding']=True
        state.pop('last_correction',None)
    elif mode=='feed':
        read['correction']='resolve'
    elif mode=='settle' and state.get('last_correction'):
        read['correction']=state['last_correction']
    elif mode=='recover':
        # A relief test can change span or height without elbowward travel.
        # Observe its actual effect before proposing a changed feed.
        span=e.get('span_change')
        ease=(_number(span) and span<=-VOXEL or any(
            _number(x) and x<=-VOXEL for x in values('gap_change',0)))
        if not ease:read['correction']='resolve'
        else:read['relief_observed']=True
    if read.get('correction'):state['last_correction']=read['correction']
