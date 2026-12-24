"""Development-only closed loop. No access to the CP3 scorer or serialized physical state."""
from collections import deque
import h5py
from participant.score_first import hands, policy, transfer, operator_sensors, operator_host, wrist_recheck, forearm_live
from participant.score_first.operator_progress import OperatorProgress
from participant.score_first.v9_host import _observation
from participant.score_first.regrasp_entry import _clearance
from participant.score_first.wrist_slot import obs_hash
from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS

from .common import *
from .layout import AB
from . import direct_open, left_transfer, overhead_policy, wrap_continuity, depth_return, rear_route, upper_hem, upper_strategy, forearm_progress, bilateral, transfer_pause, efficiency, live_strategy, strategy_director, ab_operator, approach_a, restore_policy, guided_motion, axis_audit, adaptive_context, continuity, wrist_observer, stall_review
from . import scoop, direction, entry05, experience, intervention, strategy
from .supervisor import Evidence,ADVICE,BRIEF,peer_state,support_result,preconsult

ROW=dict(type='array',minItems=9,maxItems=9,items=dict(type='number',minimum=-1,maximum=1))
SEG=fields(steps=dict(type='integer',minimum=1,maximum=60),robots=dict(type='array',minItems=2,maxItems=2,items=ROW))
HAND=enum("unknown approaching enveloped held lost".split())
ACT=fields(stage=enum(STAGES),observed=TEXT,intent=TEXT,check=TEXT,change=TEXT,
           effect=enum('initial progress waiting uncertain slipped blocked recovered ineffective'.split()),
           left=TEXT,right=TEXT,left_state=HAND,right_state=HAND,protect=TEXT,request_review=BOOL,
           restore_action=enum("na untried worked different failed".split()),bilateral_now=BOOL,arms_bearing=BOOL,restore_check=TEXT,
           save=BOOL, use_pickup_transport=BOOL, close_run=BOOL,
           segments=dict(type='array',maxItems=8,items=SEG))
RISE=fields(**ACT['properties'],wrap_started=BOOL,wrap_evidence=TEXT)

def approved_rise(d):
    return bool(d.get('wrap_started') and d.get('wrap_evidence','').strip())
RULES="""Act as the single live policy for a development simulation of two Stretch robots dressing a seated wearer.
Use only the supplied public camera and robot data. Treat prior observations and memory as evidence. Respond concisely in English, factual cues, intent, expected change, failure cue, no reasoning transcript.
Images in time order, last is NOW. One frame = big overview at left, top R0/R1 wrists, bottom R0/R1 heads. Match tools across views after turns.
Use stage for CURRENT task, not claimed success. Stage names are for logs, invent any motion.
Fresh start: unless the specified route requires a handoff prefer use_pickup_transport=true, segments empty, for the observation-driven dual hem pickup, lift, transport and moving-center turn. It uses current RGB-D, table and observed corners, secures table ends in sequence, turns if V up and stops before hand contact. Monitor it at events. Override by setting false and supplying your own segments if evidence warrants. No stored trajectory. A restoration or manual takeover disables this helper. Never use it when helper_available=false.
Manual control: segments are simultaneous repeated rows for R0 then R1 in each robot's live local frame. Nine normalized inputs in [-1,1]: [base_forward,base_left,base_CCW,lift,extend,wrist_yaw,pitch_down,roll,grip]. Per second at 1: .616m,.616m,2.86rad,1.54m,1.21m,5.5rad,5.5rad,5.5rad; grip +1 closes, -1 opens, 0 retains command. 20 steps/s. Divide desired displacement by rate and duration. Integrated joint deltas from controller_target[0:5]. B=local base, T=reset R0 frame, W=[wearer right,away from wearer,up], mm and degrees. Hands right,left. Compare actual jaw motion including base turns. Keep bases safely separated, grippers clear of body. No automatic jaw tracking in manual mode. At least one segment unless closing or using helper. Use short movements at contact, longer in free space. The physics clock pauses during inference.
Compare the assigned path against what actually occurred. Both lanes start with identical dual-corner pickup. When path=late, the helper lifts and clears the table then hands off before lateral carry. Use both robots nearly parallel in free space, rotate the supported shirt and bases together toward wearer keeping the opening, compensate for base yaw at the jaws, allow room and SPREAD bases before approaching hands. When path=early, prefer the available helper for the established face_in splay and moving-center turn, then take over just before hand approach. Do not use collision protection as a trigger. Report deviation in change. When no path is assigned follow the new experiment and local evidence. Parent support never carries over.
Both tools stay on the same lower hem. Aim for ONE wrist at a time then simultaneous support. Either hand can lead. If comparable try wearer LEFT first. Do not lock the midpoint between hands. Shift sideways toward the first hand. Unfold a LOCAL opening with differential height, pitch or roll and slack. Move the lower border UNDER fingertips while keeping upper fabric OVER them. If both yellow bands are ABOVE the tip, correct height, offset and fold first. Check two views, actual gap, blue material, tool and fabric travel, not just color, depth or disappearance. Tip bands are noisy cues in W relative to anatomical fingertips, not verdicts. Carry the underside past the tip, follow its axis and gently lift around wrist. Preserve slack on this side while the other tool brings the other lip under the other hand. If a wrist slips, clear its evidence and recover from the side retained. Use time freely on progress. Only move past wrists together.
Require independent evidence both wrists supported before moving on to elbows or releasing. Check two views, above and below each wrist, retention through a gentle motion of the opposite jaw and settling. Identify the live side by geometry. The anatomical left may correspond to either tool. Historical evidence includes 5-10mm inward and 0.5s of retention; do not perturb a good pose just to hit numbers. depth evidence can be occluded. bilateral_now means both supported with actual motion evidence now, not a glimpse. arms_bearing means forearms past wrists physically support the shirt without the intended grip. Lose evidence on a slip. Mark save at stable useful states, before risk, each release and regrasp, even intermediate openings. Preserve progress in the same run.
Mark each left_state/right_state held only with fresh visual evidence of the same hem retained under and over that wrist through actual opposite tool motion and settling. Later the fabric may be farther up the same supported arm. Unknown, loss or contradictory evidence cancels confirmation. bilateral_now requires BOTH held simultaneously. protect names the condition to preserve. request_review asks Ultra when your expected effect failed, an alternative is needed or observations conflict. current_supervision when present is for this boundary. Reassess its advice and apply only if relevant. Do not repeat a failed motion unchanged. Keep fields short.
Next advance to forearms/elbows, keep support. When load transferred, free a tool carefully. Identify central blue fabric connected to short curved yellow neck, regrasp, gently test linkage and guide cuffs with differential tension. Ensure wrists and hands exit two distinct sleeves; retain upper-arm coverage, clear head and exposed neck, shoulders and V facing front together. Verify final posture through settling. No premature release of supporting grips.
Restore: first images show saved context if present, then actual fresh reset. Judge what is safe for your stated next action based on cloth topology, grip layers and response, not numeric proximity or a stage label. Uncertain means inspect alternative view, settle or probe gently. Report evidence in restore_check including whether the first intended action actually worked. Do not inherit previous support. Use restore_action=na for fresh starts, untried until an actual post-restore action is observed, worked only for an effective probe with coherent grip and layer, otherwise different or failed. Confirm the result in restore_check.
Use time freely if useful. Compare intent to observed effect. Do not repeat ineffective moves. Change geometry, view or workload if stuck. A narrow but improving gap is worth preserving. Set close_run only if final posture verified, unsafe, irrecoverable, or a specific earlier branch offers a more informative alternative than continuing. Never end for elapsed time, score, count or indecision. No limit on decisions. No action means pause for a corrected proposal.
"""

def frames(trace,step):
    return _observation({k:np.asarray(trace[k][step]) for k in RGBD_FIELDS})

def calibrate_branch(progress,initial,trace,steps):
    # A restored branch has its own settling interval. Use its recorded clock
    # for the elapsed-time check and the root reset for uncovered hand geometry.
    origin=float(trace['simulation_time_s'][0])
    samples=[(k,frames(trace,k)) for k in steps]
    for k,o in samples:
        if not np.isclose(float(o['simulation_time_s'])-origin,k/20,atol=1e-4,rtol=0):
            raise ValueError('Branch reference time mismatch')
    geometry={k:v for k,v in initial.items() if k!='simulation_time_s'}
    wrist_recheck._calibrate(progress,geometry,samples)

def vec(x):
    return np.asarray(x).round(5).tolist()

def grid(obs):
    z=np.where(obs['depth_valid'],obs['depth'],0).reshape(5,8,32,8,32)
    n=(z>0).sum((2,4))
    return (1000*z.sum((2,4))/np.maximum(1,n)).round().astype(int).tolist()

def jaws(obs):
    return transfer.grasp_positions(obs,policy)

def velocity_at_jaws(obs,action,p,velocity):
    v=velocity.copy()
    v[:,2]+=action[:,3]*1.54
    for i,(a,b) in enumerate(zip(action,obs['base_pose_world'])):
        v[i]+=policy.rot(b)[:,0]*1.21*a[4]+np.cross([0.,0.,a[2]*2.86],p[i]-b[:3])
    return v

def guard(obs,action,limbs,manual,protected,release,monitor=None,decision=None):
    if action.shape!=(2,9) or not np.isfinite(action).all() or np.max(abs(action))>1:
        return 'invalid action'
    base=obs['base_pose_world'][:,:3].astype(float)
    velocity=np.stack([policy.rot(b)[:,:2]@a[:2]*.616 for a,b in zip(action,obs['base_pose_world'])])
    norm=lambda x:np.linalg.norm(x[0,:2]-x[1,:2])
    if norm(base+velocity*.05)<min(.46,norm(base)-.00001):
        return 'base clearance decreasing'
    if not manual: return
    if protected and not release and np.any((action[:,8]<-.5)&obs['gripper_close_command'][:,0]):
        return 'support for release not established'
    p=jaws(obs)
    v=velocity_at_jaws(obs,action,p,velocity)
    if monitor and decision:
        reason=monitor.motion(decision,action,v)
        if reason:return reason
    nextp=p+v*.05
    if norm(nextp)<min(.105,norm(p)-.0001):
        return 'jaws converging too close'
    if limbs is not None:
        before=_clearance(p,limbs)
        after=_clearance(nextp,limbs)
        if np.any((after<.049)&(after<before-.0001)):
            return 'tool moving onto arm axis'
        if np.any((before<.125)&(np.linalg.norm(v,axis=1)>.165)):
            return 'slow near arms'

class Policy:
    def __init__(self,folder,source,lessons,path=None):
        self.plan03=scoop.adaptive()
        self.monitor=direction.Monitor() if direction.enabled() else None
        self.action_schema=direction.schema(ACT) if self.monitor else ACT
        self.path=None if source and not self.plan03 else path
        self.calibration=source.get('calibration') if source else None
        self.approach=approach_a.Approach(folder) if AB else None
        self.guided=None
        self.last_track=None
        self.transfer_attempt=None
        self.axis_audit=axis_audit.Audit(folder,LANE) if AB else None
        self.evidence=Evidence(folder)
        self.folder=folder
        self.source=source
        self.lessons=lessons
        self.experience=None
        self.stage='check' if source else 'init'
        self.depth=forearm_live.ForearmLive()
        self.helper=None if source else transfer.Transfer(policy,hands.estimate_hands,entry='v9-scoop')
        self.initial=None
        self.moves=deque()
        self.events=[]
        self.samples=deque(maxlen=80)
        self.last=None
        self.wait=0.
        self.pending=''
        self.status={}
        self.history=[]
        self.forearm_observer=forearm_progress.Observer()
        self.upper_observer=upper_hem.Observer()
        self.rear=rear_route.Route()
        self.rear_boundary=False
        self.mandate={}
        self.protected=bool(source and source["stage"] not in ("init","pickup"))
        self.confirmed=False
        self.release=False
        self.context=[]
        self.chapters=[]
        self.flag=None
        self.refs=[]
        if source:
            with h5py.File(source['trace'],'r') as f:
                if not f.attrs['complete'] or obs_hash(frames(f,source['at']))!=source['frame']:
                    raise ValueError('Mismatched parent frame')
                for k in sorted(set(max(0,source['at']-d) for d in (20,6,0))):
                    self.context.append(photo(folder/f'parent-{k}.png',f['rgb'][k]))
            with h5py.File(source['root_trace'],'r') as f:
                self.initial=frames(f,0)
                self.depth.update(self.initial,0)
                if source['refs']:
                    c=OperatorProgress()
                    if self.plan03 and source.get('calibration_trace'):
                        with h5py.File(source['calibration_trace'],'r') as ref:
                            if not ref.attrs['complete']:raise ValueError('Incomplete calibration')
                            calibrate_branch(c,self.initial,ref,source['refs'])
                    else:
                        wrist_recheck._calibrate(c,self.initial,[(k,frames(f,k)) for k in source['refs']])
                    self.depth=c.depth
                    self.refs=source['refs']
        self.restore=restore_policy.RestorePolicy(folder,source,self.initial) if AB and source else None
        self.guidance=None
        self.v5=entry05.enabled()
        if AB:
            self.wrist_observer=wrist_observer.Observer()
            self.last_verified={}
            self.retained={}
            self.bore=False
            self.probe_frames={}
        self.ledger=intervention.Ledger(folder) if entry05.series08() else None
        self.resolved=None
        self.strategist=strategy.Strategist(folder,LANE) if self.ledger and strategy.enabled() else None
        route=entry05.pick(source,self.path)
        if route:
            self.guidance=entry05.FirstWrist(route,folder,self.initial)
            self.helper=self.guidance
        self.rules=entry05.rules(RULES) if self.guidance or AB else RULES
        if AB:
            self.rules=self.rules.replace('Max','Ultra')+ab_operator.RULES+guided_motion.RULES+adaptive_context.RULES
            if self.approach:self.rules+=approach_a.RULES
            if self.restore:
                self.rules='\n'.join(line for line in self.rules.splitlines() if not line.startswith('Restore: first images'))+'\n'
            self.rules=adaptive_context.static_rules(self.rules)+live_strategy.RULES
            self.evidence.consulted_near=True
    def mark(self,i,stage):
        if self.chapters and self.chapters[-1][1]==stage:return
        self.stage=stage
        self.chapters.append([i,stage])
        write(self.folder/'chapters.json',self.chapters)
    def state(self,i,**extra):
        note(step=i,stage=self.stage,wait=self.wait,flag=self.flag,path=self.path,
             support=self.evidence.held,**extra)
    def advise(self,i,packet,shots,reason):
        if AB:
            packet['operator_alert']=reason
            return
        dst=self.folder/'consult'/f'{i:07d}-{uuid.uuid4().hex[:6]}'
        self.flag={'blocked':'stall','ineffective':'repeat','slipped':'loss'}.get(reason,self.flag)
        self.state(i,state='consult')
        if self.strategist:
            view,images=self.strategist.context(i,packet,shots,reason)
            advice=ask(dst,'ultra',BRIEF+strategy.ULTRA_RULES+'\nSTRATEGY_INPUT\n'+compact(view),
                       strategy.mandate(ADVICE),images,'consult')
        else:
            advice=ask(dst,'ultra',BRIEF+compact(dict(packet,question=reason,peer=peer_state())),
                       ADVICE,shots,'consult')
        self.evidence.advice=advice
        if self.evidence.sides:self.evidence.consulted_near=True
        add(self.folder/'consult.jsonl',dict(at=i,folder=dst.name,reason=reason,**advice))
        if self.strategist:
            rejected=self.strategist.decide(i,advice,dst.name,view)
            if rejected:
                advice=dict(direction='change',selected_slot='none',invalid_branch=rejected,
                    alternative='Reassess current evidence and choose a safe local alternative.',
                    retain='Keep verified gains. No restore authorized.')
                self.evidence.advice=advice
        packet.update(current_supervision=advice)
        self.state(i,state='think')
    def model(self,i,o,cue):
        stamp=time.time()
        self.state(i,state='think',thinking=stamp)
        shots=list(self.context) if i==0 else []
        prior=[(k,rgb) for k,rgb in self.samples if k<i]
        image_steps={k:rgb for k,rgb in prior[::max(1,len(prior)//2)][:2]}
        for a,one,b,two in self.evidence.frames.values():
            image_steps.update({a:one,b:two})
        indices=sorted(k for k in image_steps if k<i)[-6:]
        if self.ledger:
            for key in ('opposite_probe','recovery_comparison'):
                if key in self.evidence.frames:
                    start,_,end,_=self.evidence.frames[key]
                    indices=sorted(set(indices)|{k for k in (start,end) if k<i})
        if self.approach:indices=self.approach.references(i,image_steps,indices)
        pause=(self.last_track or {}).get('transfer_stop')
        if pause:
            for k,rgb in prior:
                if k in (pause['owner'],pause['at'],i-1):
                    image_steps[k]=rgb
                    indices=sorted(set(indices)|{k})
        for k in indices:shots.append(photo(self.folder/f'past-{i}-{k}.png',image_steps[k]))
        shots.append(photo(self.folder/f'now-{i}.png',o['rgb']))
        data=operator_sensors.telemetry(o,self.initial)
        motion=operator_host.delta(self.last,data) if self.last else None
        executed=bool(motion and any(np.any(x) for x in motion.values()))
        packet=dict(step=i,seconds=i/20,event=cue,helper_available=self.helper is not None,
                    lane=LANE,path=self.path,image_steps=indices+[i],memory=self.evidence.packet(),
                    stage=self.stage,robot_targets=vec(o['controller_target']),closed=vec(o['gripper_close_command'].astype(int)),
                    actual=data,last_motion=motion,
                    depth_grid_mm_overview_wrist0_wrist1_head0_head1=grid(o),
                    multi_view_evidence=self.status,history=self.history[-5:],lessons=self.lessons,
                    restore_from=self.source and dict(stage=self.source['stage'],action=self.source['intent'],
                        saved_context_images=len(self.context) if i==0 else 0))
        if self.plan03:
            packet.update(experiment=scoop.ROUTE,entrance=scoop.assessment(self.last,data))
            if self.source:
                packet['restore_from'].update(parent_id=self.source['id'],parent_step=self.source['at'])
                if self.source.get('parent_lane'):
                    packet['restore_from']['parent_lane']=self.source['parent_lane']
                packet['restore_from'].pop('action')
            if packet['entrance']['wider_but_worse_direction']:
                packet['counterevidence']='Vertical spacing grew but clearance worsened. Do not call spacing alone progress.'
        if self.monitor:
            packet.update(experiment=direction.ROUTE,rim_direction=self.monitor.packet())
            for hand,row in packet['entrance']['current'].items():
                row['brackets_height_and_gap']=row.pop('aligned')
                row['aligned']=row['brackets_height_and_gap'] and self.monitor.sides.get(hand,{}).get('face')=='toward'
        if self.v5:
            packet.update(experiment=entry05.guidance(LANE))
            if self.guidance:
                packet.update(first_wrist_controller=dict(self.guidance.status,
                    active=self.helper is self.guidance),delegation=entry05.contract())
            if self.helper is None:
                packet.update(manual='Direct operator control from this boundary. No helper. Use independent contact and retention evidence.')
        if self.helper and self.helper is not self.guidance:
            packet.update(helper_phase=self.mode(),pickup_held=self.helper.pickup.held.tolist())
        if self.restore:self.restore.observe(i,data,packet)
        if self.experience is not None:
            focus=packet.get('stage')
            uncertain=any(word in cue for word in ('retention evidence changed','occluded','loss','slip','no longer brackets','obstruction'))
            packet['relevant_experience']=experience.retrieve(self.experience,focus,self.evidence.held,
                restoring=bool(self.source and not self.evidence.rechecked),uncertain=uncertain,
                lane=LANE,source=self.source)
        check_rise=(self.guidance is not None and self.helper is self.guidance
                    and self.guidance.kind=='paired' and self.guidance.last=='trajectory_rise')
        if check_rise:
            packet['rise_review']=('Use wrap_started and wrap_evidence to assess the actual rim before lifting. '
                'Explain which views show the same edge sliding beneath the fingers and beginning to wrap. '
                'A jaw crossing or a positive score is insufficient. If uncertain, do not delegate the rise. '
                'Use direct commands for a low reorientation, inspection or recovery.')
        schema=RISE if check_rise else self.action_schema
        right=bool(self.ledger and self.helper and self.guidance and self.guidance.right_live)
        closed=bool(np.all(o['gripper_close_command']))
        lift=False
        if self.ledger:
            scope=(self.stage,self.evidence.held or 'unknown')
            packet['executed_motion']=self.ledger.packet(scope,self.last,data)
            lift=bool(check_rise or (not self.helper and (AB or LANE=='A') and
                self.stage in ('check','align','enter','wrists') and self.evidence.held not in ('left','both','arms')))
            schema=intervention.schema(schema,lift,right)
            packet['changed_premise_rule']='Leave empty unless retrying with specific new evidence or a different mechanical purpose.'
            if lift:
                packet['lift_options']=intervention.DIRECT
                if check_rise:
                    packet['rise_review']='A short guarded probe can initiate curl before wrap. Main rise requires fresh wrap evidence.'
            if right:
                packet['right_review']=intervention.RIGHT
                packet['first_left_test']=i==self.guidance.right_start
            if (not self.helper and self.stage in ('check','align','enter','wrists') and
                (AB or LANE=='B' or self.evidence.held=='left') and (data.get('wearer') or {}).get('source')=='reset'):
                schema=intervention.feed_schema(schema)
                packet['paired_feed']=intervention.FEED
        audit=None
        if self.strategist:
            schema=strategy.schema(schema)
            packet['strategy_review']=strategy.MAX_RULES
            audit=self.strategist.audit(packet,self.history)
        unresolved=preconsult(self.history,self.stage)
        if unresolved:
            packet['recheck_prior']=('The prior intervention was unresolved. Check the NEW views and motion first. '
                'Distinguish actual base and jaw travel from cloth travel, recoil or lost support. '
                'Allow progress and settling. If stalled, change the causal intervention or select a useful earlier branch.')
        if (check_rise or 'prior to contact' in cue or 'redesign' in cue or 'loss' in cue or 'retention evidence' in cue or
                'obstruction' in cue or 'transfer interrupted' in cue or
                (self.evidence.sides and not self.evidence.consulted_near)):
            self.advise(i,packet,shots,cue)
        elif audit:
            self.advise(i,packet,shots,audit)
        elif unresolved:
            self.advise(i,packet,shots,'prior '+self.history[-1]['effect']+'; inspect response before next action')
        if AB:
            schema=ab_operator.schema(schema)
            if self.approach:schema=self.approach.prepare(packet,schema)
            # The operator receives live, scoped memory + verified checkpoint menu on every decision.
            packet['wrist_transition']=self.wrist_observer.observe(i,o,self.depth,data)
            view,full=self.strategist.context(i,packet,shots,audit or cue)
            for key in ('checkpoint_groups','job','can_branch','checkpoint_outcomes',
                        'earlier_reference_images','prior_observations','slot_format'):
                packet[key]=view[key]
            packet['branch_review']=view['branch_review']
            if self.last_track:packet['last_translation']=self.last_track
            adaptive_context.focus(packet)
            hand=continuity.offer(packet,self.approach.watch.sections)
            schema=guided_motion.schema(strategy.branch_review.schema(schema,packet),hand,
                                        packet['motion_window']['waypoints'])
            if self.restore:schema=self.restore.schema(schema)
            confirmed=[]
            for tick in sorted(set(self.last_verified.values())):
                name=self.folder/f'now-{tick}.png'
                if name.is_file() and name not in full and len(full)<16:
                    full.insert(len(confirmed),name)
                    confirmed.append(tick)
            shots=full
            packet.update(route=os.environ.get('PHYRC_AB_ROUTE'),last_confirmed_views=confirmed,
                          retention=ab_operator.observations(self))
            progress=self.forearm_observer.observe(packet,o,self.limbs)
            if progress:
                packet['forearm_progress']=progress
                add(self.folder/'forearm-progress.jsonl',progress)
            if (packet.get('lessons') and isinstance(packet['lessons'][0],dict)
                    and any(packet['lessons'][0].get(k) is True for k in ('direct_center','paired_lift'))):
                packet['wrist_mode']=getattr(self,'wrist_mode',None)
            upper=self.upper_observer.observe(packet,o,self.limbs)
            if upper:
                packet["upper_hem"]=upper
                add(self.folder/"upper-hem.jsonl",upper)
            if self.guidance and getattr(self.guidance,"upper",None):
                self.guidance.upper.annotate(packet)
            transfer_pause.prepare(self,packet)
            left_transfer.begin(self,packet)
            self.rear.prepare(self,packet,o)
            depth_return.describe(self,packet)
            schema=wrap_continuity.prepare(self,packet,schema)
            schema=bilateral.prepare(self,packet,schema)
            upper_event=upper_strategy.prepare(packet,getattr(self,"wrist_mode","adaptive"),self.upper_observer)
            schema=self.rear.describe(packet,schema)
            overhead_policy.prepare(self,packet)
            overhead_policy.apply_transfer(self,packet,o,upper_event)
            left_transfer.prepare(self,packet,upper_event)
            schema=direct_open.offer(packet,schema)
            wrap_continuity.working_policy(packet)
            from . import seated_capture, paired_lift
            seated_capture.prepare(packet,self.approach.verifier.arm)
            paired_lift.prepare(packet,self.approach.verifier.arm)
            if packet.get('paired_lift'):
                add(self.folder/'paired-lift.jsonl',packet['paired_lift'])
            if packet.get('seated_capture'):
                add(self.folder/'seated-capture.jsonl',packet['seated_capture'])
            if upper_event and packet.get("rear_route",{}).get("free_tool"):upper_event["focus"]=packet["rear_route"]["phase"]
            if upper_event:add(self.folder/"upper-test.jsonl",upper_event)
            if (packet.get('bilateral_check',{}).get('current') or
                    packet.get('bilateral_check',{}).get('forearm_preview',{}).get('status') in ('confirmed','unverified','working')):
                self.state(i,state='think',thinking=stamp)
            add(self.folder/'retention.jsonl',dict(at=i,**packet['retention']))
            adaptive_context.prepare(self.folder,packet,self.axis_audit,self.strategist.options)
            if self.mandate:packet['experiment_strategy']=self.mandate
            live=live_strategy.build(packet,self.history,self.mandate)
            packet['strategy_review']=live
            schema=live_strategy.schema(schema,live)
            schema,operator_shots=ab_operator.wrist_context(self,packet,schema,shots)
            schema=stall_review.consider(self,packet,schema,operator_shots)
            if 'independent_stall_review' in packet:self.state(i,state='think',thinking=stamp)
        first_review='current_supervision' in packet
        proposals=0
        rejected_guards=set()
        while True:
            dst=self.folder/('operator' if AB else 'max')/f'{i:07d}-{uuid.uuid4().hex[:6]}'
            prompt=self.rules+("\n"+wrap_continuity.WORKING if packet.get("working_pair") else "")+("\n"+direct_open.NOTICE+"\n" if packet.get("direct_open") else "")+(ab_operator.MARKER+adaptive_context.render(packet) if AB else compact(packet))
            context=efficiency.offer(self,i,prompt,dst) if AB else {}
            raw=ask(dst,'ultra' if AB else 'max',prompt,schema,operator_shots if AB else shots,'think',**context)
            d,stroke=raw,None
            if AB:
                error=None
                try:d,stroke=guided_motion.translate(raw,data,o,hand,packet)
                except ValueError as exc:error=str(exc)
                if 'independent_stall_review' in packet and not d.get('audit_response','').strip():
                    error='Explain the independent review with actual physical evidence or choose an earlier origin.'
                error=(error or wrap_continuity.check(d,packet) or overhead_policy.check(d,packet) or ab_operator.check(d,packet,self.strategist.offered)
                       or self.rear.check(d,packet)
                       or seated_capture.check(d,packet)
                       or paired_lift.check(d,packet)
                       or upper_strategy.exchange_order(d,packet)
                       or direct_open.check(d,packet,bilateral.check)
                       or left_transfer.check(d,packet)
                       or self.axis_audit.check(d,packet,self.strategist.options)
                       or strategy.branch_review.check(d,packet)
                       or restore_policy.error(d,packet.get('restore_test'))
                       or stall_review.check(packet,d)
                       or live_strategy.check(d,live))
                if error:
                    add(self.folder/'redirect.jsonl',dict(at=i,folder=dst.name,reason=error,intent=d['intent']))
                    packet.update(error=error,initial_proposal=d)
                    proposals+=1
                    continue
            proposals+=1
            problem=d['effect'] in ('blocked','ineffective','slipped') or d['request_review']
            conflict=(d['bilateral_now'] and
                      (d['left_state']!='held' or d['right_state']!='held' or d['effect']=='slipped'))
            repeated=bool(self.history and problem and d['segments'] and self.history[-1]['segments']==d['segments'])
            escalate=scoop.new_strategy_needed(d,packet['entrance'],self.history[-1] if self.history else None) if self.plan03 else problem
            audit_reason=strategy.proposal_review(d,packet) if self.strategist else None
            if not AB and (escalate or conflict or d['close_run'] or audit_reason) and 'current_supervision' not in packet:
                packet['initial_proposal']=d
                self.advise(i,packet,shots,'inconsistent support' if conflict else
                            'closure or earlier branch' if d['close_run'] else audit_reason or d['effect'])
                continue
            if self.ledger and not d['close_run']:
                error=None
                try:
                    if any(d.get('r0_feed_W_mm_roll_deg',[])) and not self.evidence.ready_for_feed(
                            i,d,bool(self.source),executed):
                        raise ValueError('Recheck the restored layer with a direct probe before using R0 feed.')
                    self.resolved=intervention.feed(d,data,closed)
                except ValueError as exc:
                    error=str(exc)
                if (d['use_pickup_transport'] and 'Recovery redesign' in cue and
                        d['effect'] in intervention.ERRORS and not d['changed_premise'].strip()):
                    error='A failed reseat needs new evidence to continue. Use direct control to change the mechanism or branch.'
                if self.strategist and not error:
                    error=strategy.change_error(d,self.resolved,packet['executed_motion'],packet.get('current_supervision'))
                if lift and not error:error=intervention.lift_error(d,check_rise,closed)
                if right and not error:
                    error=intervention.right_error(d,i==self.guidance.right_start)
                    if not getattr(self,'opposite',None) and d['use_pickup_transport']:
                        error='Opposite test views missing. Inspect under direct control.'
                    if d['use_pickup_transport'] and not d['settle_steps'] and getattr(self.guidance,'reinspect',None):
                        error='Hold interrupted. Finish settling or take direct control.'
                if not error and self.ledger.repeat(dict(d,segments=self.resolved),packet['executed_motion']):
                    error=('Same unsuccessful axes. Test a different physical mechanism, obtain a new view, '
                           'settle or identify the specific changed premise for retrying.')
                if error:
                    add(self.folder/'redirect.jsonl',dict(at=i,folder=dst.name,reason=error,intent=d['intent']))
                    packet.update(error=error,initial_proposal=d)
                    # A failed proposal after a review can mean the proposed strategy
                    # itself is infeasible. Reopen the decision on a recurring guard.
                    if 'current_supervision' not in packet or (self.strategist and error in rejected_guards):
                        packet['guard_conflict']=error
                        self.advise(i,packet,shots,error)
                    rejected_guards.add(error)
                    continue
                repeated=bool(repeated and not d['changed_premise'].strip() and
                              not any(d.get('r0_feed_W_mm_roll_deg',[])) and intervention.proposal(d))
            if self.guidance and self.helper and d['use_pickup_transport'] and not d['close_run']:
                if check_rise and not approved_rise(d) and not d.get('lift_probe'):
                    packet.update(error='No corroborated wrap. Use a safe initiation probe if available, reshape or change approach.')
                    continue
                if d['segments'] or (self.source and i and not self.evidence.rechecked
                                     and (d['restore_action']!='worked' or not executed)):
                    packet.update(error='Delegation needs empty segments and a coherent observed restore probe. Otherwise take manual control and inspect or branch.')
                    continue
            if self.monitor:
                reason=self.monitor.reason(d)
                if not reason and d['segments'] and not d['close_run'] and not d['use_pickup_transport']:
                    a=np.array(d['segments'][0]['robots'],dtype=float)
                    velocity=np.stack([policy.rot(b)[:,:2]@row[:2]*.616 for row,b in zip(a,o['base_pose_world'])])
                    reason=self.monitor.motion(d,a,velocity_at_jaws(o,a,jaws(o),velocity))
                if reason:
                    add(self.folder/'redirect.jsonl',dict(at=i,folder=dst.name,reason=reason,intent=d['intent']))
                    packet.update(error=reason,initial_proposal=d)
                    if 'current_supervision' not in packet:self.advise(i,packet,shots,reason)
                    continue
            if conflict:
                packet.update(error='Conflicting support. Re-evaluate both using current evidence, mark unknown if needed.')
                continue
            if repeated:
                packet.update(error='Same ineffective command. Change motion, geometry or inspect. Protect progress.')
                continue
            if d['close_run'] or (d['use_pickup_transport'] and self.helper is not None) or (not d['use_pickup_transport'] and d['segments']):
                if self.approach:
                    error=self.approach.check(i,d,packet,shots)
                    self.last_verified=dict(self.approach.verifier.confirmed)
                    if error:
                        self.state(i,state='think',thinking=stamp)
                        add(self.folder/'redirect.jsonl',dict(at=i,folder=dst.name,reason=error,intent=d['intent']))
                        packet.update(error=error,initial_proposal=d,single_support=self.approach.verifier.packet())
                        continue
                break
            packet.update(error='Need manual motion or available pickup helper. Re-evaluate.')
        if AB:
            transfer_pause.record(self,d,packet)
            direct_open.record(self,d,packet)
            bilateral.record(self,d,packet)
            wrap_continuity.record(self,packet,d)
            overhead_policy.record(self,packet,d)
            left_transfer.record(self,packet,d)
            self.rear_boundary=self.rear.record(self,d,packet)
            ab_operator.record(self,i,d,dst)
            efficiency.accepted(self,i,dst,prompt)
            self.guided=stroke
            if stroke:
                stroke.start(self.folder,i,jaws(o),self.approach.watch.sections)
            self.last_track=None
        if self.approach:self.last_verified=dict(self.approach.verifier.confirmed)
        add(self.folder/'routing.jsonl',dict(at=i,stage=self.stage,prior_problem=unresolved,
            ultra_first=first_review,ultra_consulted='current_supervision' in packet,
            max_proposals=0 if AB else proposals,operator_proposals=proposals if AB else 0,elapsed=time.time()-stamp))
        self.wait+=time.time()-stamp
        if self.strategist:self.strategist.observe(i,d,packet)
        if self.ledger:self.ledger.record(i,d,scope,packet['executed_motion'])
        self.last=data
        self.flag={'slipped':'loss','ineffective':'repeat','blocked':'stall','recovered':'recover'}.get(d['effect'])
        self.history.append(dict(at=i,**d))
        add(self.folder/'decisions.jsonl',dict(at=i,folder=dst.name,elapsed=time.time()-stamp,**raw))
        support=support_result(d,i) if self.helper is None or not d['use_pickup_transport'] or right else None
        if self.plan03:
            add(self.folder/'entrance.jsonl',dict(at=i,**packet['entrance']))
        if self.restore:
            self.restore.record(i,d,support,self.resolved if self.ledger and not d['close_run'] else d['segments'])
            self.evidence.probe=self.restore.pending
            self.evidence.rechecked=bool(self.restore.verified)
        self.evidence.record(i,d,support,bool(self.source and not self.restore),executed)
        if self.guidance and self.source and not i and d['use_pickup_transport'] and not d['close_run']:
            self.evidence.probe=dict(at=i,intent=d['intent'],expect=d['check'])
        self.state(i,state='run',thinking=None)
        self.samples.clear()
        return d
    def mode(self):
        h=self.helper
        if h.route is None:return h.pickup.phase
        if h.index<len(h.route):return h.route[h.index][0]
        return h.opening.label if h.opening and h.opening.label else 'face_in'
    def tick(self,i,o):
        if self.initial is None:self.initial=o
        if i==0:
            self.mark(0,self.stage)
            self.limbs=hands.estimate_limbs(self.initial)
            if self.monitor:self.pair=hands.estimate_hands(self.initial)
        self.samples.append((i,o['rgb']))
        prev=self.status
        self.status=self.depth.update(o,i)
        if AB:ab_operator.observe(self,i,o,jaws(o))
        if (not self.source or self.plan03) and self.status['reference_steps']: self.refs=self.status['reference_steps']
        cue=self.pending
        self.pending=''
        save=False
        if i==0:cue='restored scene, reassess' if self.source else 'fresh reset'
        sections=None
        if self.approach:
            event=self.approach.observe(i,o,jaws(o),self.limbs,self.stage,self.evidence.held)
            sections=self.approach.watch.sections
            if event:
                self.helper=None
                self.moves.clear()
                cue=event+' / '+cue if cue else event
                self.flag='blocked'
                save=True
        controlled=self.guidance is not None and self.helper is self.guidance
        if controlled:
            candidate,stage,event,record,handoff=self.guidance.step(i,o)
            if event:cue=event
            if stage!='pickup':self.protected=True
            if i or not self.source:self.mark(i,stage)
            if i and not event and not getattr(self.guidance,'reinspect',None) and self.motion_stalled(i,o):
                cue='no actual motion, inspect obstruction and change strategy'
                handoff=True
            if event and getattr(self.guidance,'revisit',None):
                self.evidence.frames['recovery_comparison']=self.guidance.revisit
            right_live=getattr(self.guidance,'right_live',False)
            if AB and getattr(self.guidance,'test_frame',None)==i:
                self.probe_frames={i:o['rgb']}
            if AB and getattr(self.guidance,'test_end',None)==i:
                self.probe_frames[i]=o['rgb']
            if handoff:self.helper=None
            if handoff or (right_live and self.guidance.right_start==i):
                if self.guidance.test_frame is not None:
                    before=next(((k,p) for k,p in self.samples if k==self.guidance.test_frame),None)
                    if before:self.evidence.frames['opposite_probe']=(*before,i,o['rgb'])
                    if AB:
                        start=self.guidance.test_frame
                        end=getattr(self.guidance,'test_end',None)
                        if start in self.probe_frames and end in self.probe_frames:
                            self.evidence.frames['opposite_probe']=(start,self.probe_frames[start],end,self.probe_frames[end])
            save=record or handoff
            if right_live and not handoff:
                event=self.evidence.observe(i,o,jaws(o),self.limbs,self.status,prev,sections)
                if AB and event and event.startswith('new opening or depth cue') and not cue:
                    save=True
                    event=None
                if event:
                    cue=(cue+' / ' if cue else '')+'retention evidence review. '+event
                    save=True
                    if 'grip loss' in event:self.helper=None
                if self.guidance.right_start==i:
                    self.opposite=self.evidence.frames.get('opposite_probe')
                if cue and getattr(self,'opposite',None):
                    self.evidence.frames['opposite_probe']=self.opposite
        if self.helper and not controlled and self.path=='late' and self.mode()=='carry':
            self.protected=True
            self.helper=None
            self.mark(i,'carry')
            cue='lift and clearance complete; take parallel carry and turn now'
            save=True
        if self.helper and not controlled:
            h=self.helper
            mode=self.mode()
            if i:
                stage='pickup' if h.route is None else 'carry' if mode!='present_hem' else 'align'
                self.mark(i,stage)
            if h.route is not None:self.protected=True
            near=self.limbs is not None and np.linalg.norm(jaws(o).mean(0)-self.limbs[:,0].mean(0))<.36
            if (h.paused or (h.opening and (h.opening.finished or (mode=='present_hem' and h.opening.remaining==0))) or near):
                cue='transfer interrupted, inspect grasp' if h.paused else 'approach, take direct control before contact'
                self.helper=None
                save=True
            elif mode!=self.last_mode:
                if mode in ('lift','face_in','present_hem') or (mode=='refine' and mode in self.events):
                    cue=cue or 'inspect after '+str(self.last_mode)+' entering '+mode
                    save=True
                self.events.append(mode)
                self.last_mode=mode
            if self.helper and i and self.motion_stalled(i,o):
                cue='no actual motion during '+mode+'; inspect obstruction'
        if self.helper is None:
            prior_bands=self.evidence.sides if AB and self.stage=='wrists' else {}
            event=self.evidence.observe(i,o,jaws(o),self.limbs,self.status,prev,sections)
            if self.monitor:
                before=self.monitor.sides
                self.monitor.observe(i,o,jaws(o),self.limbs,self.pair if self.evidence.sides else None)
                if self.monitor.changed:
                    save=True
                    add(self.folder/'direction.jsonl',dict(at=i,view=self.monitor.sides))
                if self.moves and self.history:
                    last=self.history[-1]
                    side=last['target_hand']
                    prior=before.get(side,{}).get('face')
                    now=self.monitor.sides.get(side,{}).get('face')
                    if last['advance_to_hand'] and (self.monitor.reason(last) or
                            (prior=='toward' and now!='toward')):
                        cue='entry direction changed during approach, stop and inspect the free edges'
                        save=True
            if event:
                cue=cue+' / '+event if cue else event
                save=True
            if not cue and self.status['sustained'] and not prev.get('sustained'):
                cue='both wrist depth bands newly sustained, check visually'
                save=True
            elif not cue and prev.get('sustained') and not self.status['sustained']:
                cue='two-view bands changed, inspect slip or occlusion'
            if AB and cue and wrap_continuity.defer_depth(self,o,prev,prior_bands,event,cue):
                add(self.folder/"wrap-depth.jsonl",dict(at=i,owner=self.history[-1]["at"],event=cue))
                save=True
                cue=""
            if AB and event and depth_return.manual_tail(self,i,o,prev,prior_bands,event,cue):
                save=True
                cue=''
            if self.guided:
                protected=bool(self.approach.unresolved or self.approach.verifier.confirmed
                    or self.evidence.held in ('left','right','both','arms','lost')
                    or self.release or self.confirmed or any(h.near for h in self.approach.watch.hands.values()))
                reason=self.guided.assess(i,o,jaws(o),sections,self.evidence.grip,protected)
                save=save or self.guided.changed_view
                if AB and event and depth_return.finish_neutral(self,i,o,prev,prior_bands,event,cue,reason):
                    save=True
                    cue=''
                if AB and event and transfer_pause.start(self,i,o,event,cue,reason,jaws(o)):
                    save=True
                    cue=''
                if self.guided.freeze:
                    cue=transfer_pause.stop(self.guided,i,o,self.evidence.grip,jaws(o),cue,reason)
                # A repeated depth-only cue still saves evidence. The same
                # two independently observed layers must already be known.
                if (not self.guided.freeze and event and cue==event and not reason and self.moves
                        and bool(prev.get('sustained'))==bool(self.status.get('sustained'))
                        and self.guided.repeated(self,i,o,event)):
                    cue=''
                if (not cue and reason=='target interval complete' and self.moves
                        and self.guided.following and not self.pending):
                    reason=self.guided.waypoint(self,i,o,jaws(o),sections)
                    if not reason:
                        self.guided=self.guided.following
                        save=True
                if cue or reason or not self.moves:
                    cue=cue or reason or 'end of requested translation'
                    self.last_track=self.guided.finish(i,jaws(o),cue)
                    self.guided=None
                    save=True
            # During the one authorized opening only a planned, all-zero tail
            # remains. Preserve the release boundary for the two-view audit.
            if (AB and i>0 and getattr(self,'direct_at',None)==0 and self.moves
                    and all(not np.any(x) for x in self.moves)
                    and np.array_equal(o['gripper_close_command'],[[1],[0]])):
                if cue:add(self.folder/'release-settling.jsonl',dict(at=i,event=cue))
                cue=''
            if not self.moves:cue=cue or 'compare intended effect with current scene'
        if cue:
            self.moves.clear()
            old=self.stage
            previous=self.evidence.held
            verified_before=self.evidence.rechecked
            before_call=time.time()
            try:
                d=self.model(i,o,cue)
            except strategy.Branch:
                # Ultra owns this terminal action. Do not forge a Max response or move either tool.
                self.wait+=time.time()-before_call
                self.moves.clear()
                self.evidence.held='check'
                self.state(i,state='run',thinking=None)
                return None,True
            if self.plan03 and self.evidence.rechecked and not verified_before:save=True
            if STOP.exists():return None,i>0
            if self.evidence.held!=previous and self.evidence.held in ('left','right','both','arms'):
                save=True
            if not d['use_pickup_transport'] or d['close_run']:
                self.helper=None
                stage=d['stage']
                self.confirmed=self.evidence.held in ('both','arms')
                self.release=self.evidence.held=='arms' and (not self.source or self.evidence.rechecked)
                if stage in STAGES[2:] or self.evidence.held in ('left','right','both','arms'):
                    self.protected=True
                if stage in STAGES[6:] and not self.confirmed and not d['close_run']:
                    self.pending='Need current bilateral support including motion, before advancing; redesign'
                    self.flag='blocked'
                    stage='wrists'
                self.mark(i,stage)
                for seg in (self.resolved if self.ledger and not d['close_run'] else d['segments']):
                    self.moves.extend([np.array(seg['robots'],dtype=np.float32)]*seg['steps'])
                if self.pending:self.moves.clear()
            elif controlled and self.ledger:
                override=self.guidance.authorize(d)
                if override is not None:
                    candidate=override
                    save=True
            if self.ledger and (d.get('lift_probe') or any(d.get('r0_feed_W_mm_roll_deg',[]))):save=True
            save=save or d['save'] or (self.stage!=old and i>0) or d['close_run']
            if AB and self.rear_boundary:save=True
            if d['close_run']: return None,save
        if self.helper and controlled:
            a=candidate
        elif self.helper:
            a=self.helper(o)
            if self.helper.paused:self.pending='verify hold from both cameras'
        else:
            a=self.moves.popleft() if self.moves else np.zeros((2,9),np.float32)
            if self.guided:a=self.guided.command(i,o,jaws(o))
        reject=guard(o,a,self.limbs,self.helper is None or controlled,self.protected,self.release or (AB and direct_open.permits(self,i,a,o)),
                     self.monitor,self.history[-1] if self.history else None)
        if AB and not reject:reject=self.rear.guard(i,o,self.limbs,a)
        if reject:
            save=True
            self.pending=reject+'; redesign motion'
            self.moves.clear()
            self.helper=None
            self.flag='blocked'
            a=np.zeros((2,9),np.float32)
        if self.restore:self.restore.executed(a)
        if self.ledger:self.ledger.push(a,reject)
        if save and i and not (self.folder/f'now-{i}.png').exists():
            photo(self.folder/f'now-{i}.png',o['rgb'])
        if i%10==0 or cue or save:self.state(i,state='run')
        return a.tolist(),bool(save and i>0)
    last_mode=None
    def motion_stalled(self,i,o):
        pos=np.r_[jaws(o).ravel(),o['joint_position'][:,3:].ravel(),o['fingertip_origin_distance'].ravel()]
        if not hasattr(self,'origin') or np.linalg.norm(pos-self.origin)>.005:
            self.origin=pos
            self.moved=i
        if i-self.moved>=60:
            self.moved=i
            return True
        return False
