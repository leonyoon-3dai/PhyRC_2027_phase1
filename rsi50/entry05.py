"""Observation-driven first wrist controller and the handoff back to Max."""
import os
from pathlib import Path
import numpy as np
from .common import LANE, add, read, sha
from . import direction, intervention
from participant.score_first import hands, policy, transfer

S02='cf426463283bd23847bf3386856da0e7f8d96e8b1c8ae62bc62ae8f94ff6c1f2'

def ultra_ab():
    return os.environ.get('PHYRC_ULTRA_AB')=='1'

def ab_route(lane):
    if lane not in ('A','B'):raise ValueError('Only A and B are active')
    selected=os.environ.get('PHYRC_AB_ROUTE') or ('compact' if lane=='A' else 'reference')
    if selected not in ('compact','reference'):raise ValueError('Unknown transport')
    return selected

def series08():
    return ultra_ab() or os.environ.get('PHYRC_WRIST_PLAN')=='08'

def series07():
    return series08() or os.environ.get('PHYRC_WRIST_PLAN')=='07'

def paired():
    return LANE=='A' and (series07() or os.environ.get('PHYRC_WRIST_PLAN')=='06')

def enabled():
    return paired() or series07() or os.environ.get('PHYRC_WRIST_PLAN')=='05'

def identity():
    import wrist_control
    root=Path(wrist_control.__file__).resolve().parent.parent
    manifest=read(root/'s02-manifest.json')
    assert manifest['zip_sha256']==S02 and len(manifest['files'])==29
    if any(sha(root/name)!=digest for name,digest in manifest['files'].items()):
        raise ValueError('S02 controller differs from the verified release')
    return dict(zip=S02,manifest=sha(root/'s02-manifest.json'),files=len(manifest['files']))

def pick(source,path):
    if ultra_ab():
        if LANE not in ('A','B'):raise ValueError('Only A and B are active')
        # Never match a legacy id@tick in a freshly numbered series.
        return 'S02' if source is None and path=='early' else None
    if not enabled():return
    if paired() and source and (source['id'],source['at'],path)==(5,89,'late'):return 'paired'
    if (LANE=='B' or (series07() and LANE=='C')) and source is None and path=='early':return 'S02'
    if LANE=='A' and source and source['id']==2 and source['at']==832 and path=='late':return 'parallel'

COMMON="""RSI 05. Separate free-space preparation, passage and retention. A left wrist is a milestone,
then preserve it while bringing the other hand in, then continue toward complete dressing.
Observed first approaches in S02 and V9.26/28/29: opposite base headings, narrower span and
opposed tool rolls. At about 150 mm in front of the left tip R0 was already 78-122 mm BELOW
it. R0 crossed the tip plane 123-142 mm under it and about 100 mm outboard before lifting.
These are examples in the wearer's frame, never pass/fail bounds. A002 and B005 held R0 high,
far outboard, rolls nearly neutral and a flat wide fold. Do not repeat that mechanism.
A local signed yellow sector is a cue. In all four successful records across this approach
there were 139 unresolved and 30 oblique left samples, no positive wrist-facing detections.
Do not demand a static opening above and below the tip or a positive sign to reshape
in clear space or scoop below it. Watch for a pocket forming as the low edge passes under
and rises. If fabric would be pushed against a blocked hand or the same outward fold
persists, stop that approach, change the cause. Protect grips. Use live two-view evidence
and a retention test, not roll, jaw depth, a single directional reading or test metadata
alone. S01 had similar geometry but lost the wrist. Allow productive recovery and settling.
Never close for time, count or score. Keep changing the intervention if stalled."""
CONTRACT="""For a live first_wrist_controller, use_pickup_transport=true with empty segments
delegates the current closed-loop movement to that controller, including on a verified A restore.
Prefer it while the grips, geometry and response remain coherent. This is live feedback,
not stored actions. Max may take over at any review with false and manual commands. This disables
the controller for the remainder of this run. It will yield before proceeding from a new left
test, loss or safety conflict. Check the recorded test against current views and actual opposite
jaw movement. On a restored start use untried first, then verify the productive movement in
restore_check and restore_action. Do not continue delegating a failed restore."""
REVIEW=COMMON+"""
Assess grip layers, turn, synchronized presentation, low sweep, rise, motion test and retention
separately. A keeps the parallel carry, completes base spread about the held corners and joins
the V9.26 approach. A 2@832 is the pre-spread control point. B reset early means live S02 with
its original simultaneous pickup, turn, V9.26-based presentation, adaptive wrist recovery and
MLP. Compare by phase and actual hand-relative poses. Distinguish changes in grip from changes
in presentation and from loss after entry. A and B do not isolate rotation alone. Select a verified
point before the failed mechanism. New branches from intermediate states use Max. Preserve a
verified first wrist and explore the other without losing it. Avoid repetition without a change.
B may choose another method or a branch after the baseline. Reproduce progress from reset."""
PAIRED="""A005 at 4.45 s already has opposed bases and intact grips after the parallel carry.
Keep the carry. Lower BOTH tools together, shift the pair toward the left, counter-roll and
ease the span in clear space. At fingertip passage A005 had R1 123 mm high, span 444 mm
and an early R0 climb of 32 degrees over the next 86 mm. The rim stayed in front.
Across prior successful runs R1 was 6-49 mm below, span 348-372 mm, R0 stayed low on
a nearly horizontal sweep. These are observations, never gates. Watch actual rim motion.
Do not repeat the high R1 pivot or keep widening a flat fold. Start lifting only as the
lower edge goes beneath the fingers and the same cloth starts to wrap. Do not require
complete enclosure before rising. If the cloth is still forward, adapt the low sweep
or feed slack using fresh views. Recheck for blockage, avoid pressing against the hand.
Compare the rim and blue panels across views and motion. A saved pose is not support."""

ROLES={
 'A':'Preserve useful transport and low presentation. Focus on an actual hem curl and first retention. A larger gap alone may mask two sinking edges. Preserve any later gain.',
 'B':'Protect a live first wrist. Check base drift and actual free-jaw travel before judging cloth response. Try coordinated slack feed if the opposite rim recoils.',
 'C':'Independent reproduction from reset and validation of promising components. On an early reset use the live S02 helper through handoff while safe. Recheck each wrist and both layers independently. Verify whether supporting-side follow feeds the opposite rim without losing first support, if applicable. Use reset for reproduction. A branch can diagnose a new failure but never counts as a reset.'
}
def mission(lane):
    if ultra_ab():
        return (f'Ultra A/B {lane} reset transport {ab_route(lane)}. Preserve proven grip and wrist gains. '
                'Use independent observations of both tools, try a new physical intervention if needed, '
                'or choose a verified local branch. Continue to complete dressing. Never inherit support.')
    return ROLES[lane]+(' Treat roles as initial research priorities. Continue any progress through both wrists, '
        'forearm load, separate sleeve exits, head, neckline, V and retained complete dressing. '
        'Peer observations are unmatched hypotheses. Never import their motions or state. '
        'Preserve a working subskill and change the earliest failed link. No time or attempt budget.')

def paired_instructions():
    if not series08():return PAIRED
    return PAIRED.replace('Start lifting only as the\nlower edge goes beneath the fingers and the same cloth starts to wrap.',
        'Consider a small paired lift to INITIATE curl if the underside is clear. Confirm wrap before the main rise.')

def contract():
    if ultra_ab():
        return """Ultra controls both robots. On a fresh reset, prefer the live first_wrist_controller
with use_pickup_transport=true and empty segments while grips, clearance and cloth response hold.
Take direct control with false and your own commands if needed. This retires the helper for this
episode. Never delegate without a live helper. Recheck a restore with an actual useful motion.
The left motion test can precede visual confirmation. Inspect the actual test and current views.
Keep that distinction when deciding whether the right approach is ready. At right spread,
check the held side and both layers before advancing. If the right lip stalls, preserve
the left wrap and follow toward the right to relieve tension rather than retract both jaws."""
    if not series08():return CONTRACT
    return CONTRACT.replace('It will yield before proceeding from a new left\ntest, loss or safety conflict.',
        'On C the S02 helper pauses for independent left inspection; use the RIGHT supervision rule there. '
        'Else take direct control after the left test. Always yield for loss or safety conflict.')

def guidance(lane):
    if ultra_ab():
        route=('Simultaneous pickup, coordinated short turn during transfer, compensated base '
               'spread in free space, paired descent and counter-roll.' if ab_route(lane)=='compact' else
               'Simultaneous pickup and original S02 transport and presentation.')
        return COMMON.replace('RSI 05','Ultra A/B')+'\n'+mission(lane)+' '+route+"""
Both routes use the S02 low approach and recovery. Allow coordinated rise to initiate curl
when clear below the fingers. Watch actual lip movement across views. If a layer recedes or
support changes, protect the gain and reassess. Continue to both wrists, arms, separate cuffs,
neck, shoulders and final V. Never assume support survives a restore or a later motion."""
    if series08():
        return '\n'.join([COMMON.replace('RSI 05','RSI 08'),mission(lane),intervention.RULE,
                    intervention.LANE_NOTE[lane],paired_instructions() if lane=='A' else ''])
    if series07():
        return COMMON.replace('RSI 05','RSI 07')+'\n'+mission(lane)+('\n'+PAIRED if lane=='A' else '')
    if paired() and lane=='A':return COMMON.replace('RSI 05','RSI 06')+'\n'+PAIRED
    return COMMON+(' A keeps parallel carry then spreads bases around held corners and joins the low V9.26 approach.'
                   if lane=='A' else ' B uses the S02 baseline from reset when assigned early.')

def rules(original):
    before,rest=original.split('Fresh start:',1)
    _,rest=rest.split('Manual control:',1)
    manual,rest=rest.split('Compare the assigned path',1)
    _,rest=rest.split('Both tools stay',1)
    return before+contract()+'\nManual control:'+manual+'Both tools stay'+rest

def phase_stage(phase):
    if phase in ('lift','clear','carry','transport','face_in','slacken','turn','turn_roll','carry_arc','carry_space'):return 'carry'
    if phase in ('presentation','parallel_probe','paired_probe','paired_lower','parallel_spread','low_presentation','parallel_pocket','trajectory_present','trajectory_spread'):return 'align'
    if phase.startswith('trajectory_') or phase in ('test','recheck','recovery_view','bridge_left','bridge_view'):return 'enter'
    return 'wrists'

class FirstWrist:
    """Only accepts observed frames. No scorer, pre-recorded actions or simulation state."""
    def __init__(self,kind,folder,initial):
        from wrist_control.recovery_entry import RecoveryPolicy
        from wrist_control.advisor_weights import PARAMS
        from wrist_control.wrist_mlp import WristMLP
        self.identity=identity()
        self.kind=kind
        self.folder=folder
        model=WristMLP(*PARAMS)
        if kind in ('parallel','paired'):
            from .parallel05 import Parallel
            self.driver=Parallel(model,initial,paired=kind=='paired')
        elif ultra_ab() and ab_route(LANE)=='compact':
            from .parallel05 import ShortCarry
            self.driver=ShortCarry(model=model)
        else:self.driver=RecoveryPolicy(model=model)
        self.upper=None
        if ultra_ab():
            from . import upper_pickup
            if upper_pickup.assigned(folder,LANE,kind):
                self.upper=upper_pickup.UpperPickup(self.driver.approach.pickup)
        self.last=None
        self.status={}
        self.recovery_seen=False
        self.test_frame=None
        self.monitor=direction.Monitor()
        self.pair=hands.estimate_hands(initial) if initial else None
        self.limbs=hands.estimate_limbs(initial) if initial else None
        self.probe_checked=False
        self.left_test=None
        self.test_end=None

    def _link(self, i, phase, entry, tests, changed, interrupted):
        """Correlate one live left test across a delayed S02 route transition.

        Probe receipts are on the S02 clock. Images use the outer actuator clock.
        Neither a stale receipt nor a previous episode authorizes the transition.
        """
        now=getattr(self.driver.support,'step',i)
        self.await_left=False
        prior=getattr(self,'right_live',False)
        if entry is not None and phase=='test' and changed and not prior:
            self.test_frame=i
            self.test_tick=now
            self.left_test=self.test_end=None
        left=tests.get('left')
        if not left and not getattr(self,'left_test',None) and not prior and not tests:
            return False,False
        states=getattr(entry,'state',None)
        lost=bool(states and states[0] in ('outside','slipped','lost'))
        if interrupted or lost or not left or tests.get('right'):
            self.left_test=None
            return False,True
        if (getattr(self,'test_tick',None) is not None and left.get('start')==self.test_tick
                and left.get('end')==now and left.get('jaw')=='R1'
                and (left.get('inward_mm') or 0)>0 and self.test_tick<now):
            self.left_test=dict(left)
            self.test_end=i
        if left!=getattr(self,'left_test',None):
            self.left_test=None
            return False,True
        right=getattr(entry,'route',None)=='RIGHT'
        if not prior and not right and phase in ('test','recheck'):
            self.await_left=True
            return False,False
        ready=(states and states[0]=='wrist' and getattr(entry,'tested',[False])[0])
        if not right or not (prior or ready) or phase in ('elbow','release'):
            self.left_test=None
            return False,True
        return True,False

    def authorize(self,d):
        """Replace just this candidate with a pulse or settle. No stale action is replayed."""
        if d.get('lift_probe'):
            action=intervention.lift_action()
            steps=intervention.LIFT_STEPS
            self.reinspect='Inspect paired lift response prior to contact. Main rise requires observed wrap.'
        elif d.get('settle_steps'):
            action=np.zeros((2,9),np.float32)
            steps=d['settle_steps']
            self.reinspect='Check retention evidence after settling. Inspect actual opposite travel and both views.'
        else:return
        self.pause_left=steps-1
        self.pause_action=action
        return action

    def step(self,i,o):
        p=self.driver
        if i==0 and self.kind=='S02':
            self.pair=hands.estimate_hands(o)
            self.limbs=hands.estimate_limbs(o)
        if p.tick!=i-getattr(self,'paused_ticks',0):raise ValueError('Discontinuous live controller clock')
        if getattr(self,'pause_left',0):
            self.pause_left-=1
            self.paused_ticks=getattr(self,'paused_ticks',0)+1
            lost=not np.all(o['gripper_close_command'])
            return self.pause_action,self.status['stage'],'grip loss during inspection' if lost else None,lost,lost
        recheck=getattr(self,'reinspect',None)
        self.reinspect=None
        a=p(o)
        h=p.approach
        entry=p.entry
        phase=p.previous
        if phase=='transport' and h.route and h.index<len(h.route):phase=h.route[h.index][0]
        if entry is not None:phase=getattr(entry,'leg',None) or phase
        stage='pickup' if p.turn is None and h.route is None else phase_stage(phase)
        upper=getattr(self,'upper',None)
        if upper:
            if phase=='present':stage='carry'
            if phase=='present_hem':stage='align'
        changed=self.last!=phase
        save=bool(changed and i>0)
        cue=None
        yield_control=False
        if self.kind=='paired' and i==0:
            cue=('Restored after spread. Inspect grips. Delegate the built-in short paired descent probe '
                 'with use_pickup_transport=true, empty segments and untried if safe. It yields for '
                 'inspection before proceeding. Do not replace it just to make a restore probe.')
        elif self.kind=='paired' and self.last=='paired_probe' and changed:
            cue=('Check how both corners and blue panels followed the paired descent. If coherent, '
                 'confirm the probe and delegate synchronized descent, left shift and counter-roll.')
        elif self.kind=='paired' and phase=='trajectory_under' and changed:
            cue='Inspect prior to contact. Check both jaw heights, fold and clearance for a low level passage.'
        elif self.kind=='paired' and phase=='trajectory_rise' and changed:
            cue=('Inspect prior to contact with the upper rim. Pending rise is NOT executed. '
                 'Confirm the low edge moving under the fingers and incipient wrapping across views '
                 'before allowing rise. Otherwise use direct control to reshape or protect progress.')
        elif self.kind=='parallel' and i==0:
            cue='restored scene, assess before a productive parallel_probe using the controller'
        elif i==0:
            cue=('Inspect before delegating S02 simultaneous pickup and the assigned '+ab_route(LANE)+' route.'
                 if ultra_ab() else 'fresh reset, inspect before delegating the S02 baseline')
        elif self.kind=='parallel' and self.last=='parallel_probe' and changed:
            cue='check restored grip and layer motion after the compensated pivot before continuing'
        elif changed and phase=='lift':
            cue='check actual simultaneous pickup and coherent fabric lift'
        elif changed and phase in ('presentation','low_presentation'):
            cue='inspect prior to contact, low approach in clear space'
        if series08() and self.kind=='paired' and phase=='trajectory_rise' and changed:
            cue=('Pending rise. Inspect underside and clearance for a short paired lift_probe even '
                 'before curl. Do not commit to the main rise before seeing the wrap start.')
        if recheck:
            cue=recheck
            save=True
            if self.kind=='paired' and phase!='trajectory_rise':
                yield_control=True
                cue+=' Driver advanced past inspection. Use direct control.'
        if stage!='pickup' and not np.all(o['gripper_close_command']):
            cue='grip loss during transfer, inspect both before recovery'
            yield_control=True
        if getattr(p,"interrupt",None):
            cue=p.interrupt
            yield_control=True
        if getattr(h,'paused',False):
            cue='transfer interrupted, inspect actual grip and clearance'
            yield_control=True
        tests=p.support.tests.copy()
        ab=ultra_ab() and self.kind=='S02'
        if entry is not None and phase=='test' and changed and not ab:self.test_frame=i
        prior_right=getattr(self,'right_live',False)
        if ab:
            self.right_live,invalid=self._link(i,phase,entry,tests,changed,yield_control)
            if invalid:
                cue=cue or 'Left test no longer sufficient or both tests present. Inspect both before any further movement.'
                yield_control=True
                a=np.zeros_like(a)
            if self.await_left and self.test_end==i:
                save=True
            if getattr(p,'transport',None)=='reference_fallback' and not getattr(self,'fallback_seen',False):
                self.fallback_seen=True
                save=True
                cue=cue or 'Compact preconditions not met. Verify grip, shirt orientation and fallback to S02.'
            if changed and phase in ('carry_space','parallel_spread','paired_probe','trajectory_under','trajectory_rise'):
                cue=cue or {
                    'carry_space':'Check table clearance and grip before the compensated short turn.',
                    'parallel_spread':'Check the completed short turn, both grips and free space before base spread.',
                    'paired_probe':'Verify opposed bases and coherent hem before coordinated descent.',
                    'trajectory_under':'Check low clearance and the actual opening below the fingers.',
                    'trajectory_rise':'Allow paired rise to initiate curl when clear underneath. Inspect cloth response.'
                }[phase]
        else:
            probe=tests.get('left') or {}
            linked=bool(prior_right or (getattr(self,'test_frame',None) is not None and
                probe.get('start')==self.test_frame and probe.get('end')==i and
                probe.get('jaw')=='R1' and (probe.get('inward_mm') or 0)>0))
            self.right_live=bool(series08() and linked and LANE=='C' and self.kind=='S02'
                and not yield_control and tests.get('left') and not tests.get('right')
                and getattr(entry,'route',None)=='RIGHT' and phase not in ('elbow','release')
                and getattr(self,'test_frame',None) is not None)
        if self.right_live:
            stage='wrists'
            if not prior_right:
                self.right_start=i
                cue='First left retention evidence. Save and settle under inspection before delegating RIGHT.'
            elif ab and changed and phase=='trajectory_spread':
                cue=('Inspect before RIGHT spread. Check current left wrap, the low right pocket and R0 follow. '
                     'Delegate only if the loaded hem can keep advancing. Protect support if it stalls.')
            elif ab and changed and phase in ('lower','align','cross','recheck','retry'):
                cue=('RIGHT fallback pending. The retreat command was withheld. Check left retention, '
                     'preserve the low pocket and adjust feed or branch before losing the gain.')
                yield_control=True
                self.right_live=False
                a=np.zeros_like(a)
            elif changed and not recheck:
                cue='Check retention evidence and R0 follow before continuing RIGHT at '+phase
            save=save or bool(cue)
        elif prior_right:
            cue=cue or 'RIGHT supervision ended. Reassess retention evidence and take direct control.'
            yield_control=True
        elif ab and self.await_left:
            pass
        elif tests.get('left') or tests.get('right'):
            cue='retention evidence after opposite jaw motion. Independently assess both hands now. Take direct control.'
            yield_control=True
        elif entry is not None and (getattr(entry,'route',None)=='RIGHT' or phase in ('elbow','release')):
            cue='retention evidence must be verified before continuing past the first hand'
            yield_control=True
        elif phase=='recovery_view' and changed and self.recovery_seen and self.last!='trajectory_seat':
            cue='reassess repeated recovery, preserve useful motion and change cause if the fold persists'
        self.revisit=None
        if phase=='recovery_view' and changed:
            self.recovery_seen=True
            # The S02 recovery policy can alternate two reseats indefinitely.
            # Compare equivalent failures even if another route intervenes.
            if series08() and not yield_control and not tests and not self.right_live:
                context=(self.last,getattr(entry,'route',None),tuple(getattr(entry,'state',())),
                         bool((p.support.current or {}).get('left')))
                if not hasattr(self,'recoveries'):self.recoveries={}
                prior=self.recoveries.get(context)
                if prior is not None:
                    self.revisit=(*prior,i,o['rgb'])
                    cue=('Recovery redesign. Same route and hand observation returned after a failed approach. '
                         'Compare the paired views and actual cloth motion. If improving, continue. If ineffective, '
                         'change the physical intervention or explain new evidence in changed_premise.')
                    save=True
                self.recoveries[context]=(i,o['rgb'])
        if upper and not yield_control and not recheck:
            inspection,stop=upper.inspect(i,o,p,phase,stage,changed)
            if inspection:
                cue=inspection
                save=bool(i)
                if stop:
                    yield_control=True
                    self.right_live=False
                    a=np.zeros_like(a)
        if changed or cue or (ab and save):
            g=transfer.grasp_positions(o,policy)
            self.monitor.observe(i,o,g,self.limbs,self.pair if stage in ('align','enter','wrists') else None)
            self.status=dict(kind=self.kind,phase=phase,stage=stage,tests=tests,
                     depth=p.support.current,active=not yield_control,
                     sectors=self.monitor.sides,previous=self.last,
                     entry_state=list(getattr(entry,'state',[])),restored=self.kind in ('parallel','paired'))
            if upper:
                self.status.update(upper_pickup=upper.report)
            if series08():
                self.status.update(supervised_right=self.right_live,driver_tick=p.tick,
                                   recovery_comparison=self.revisit[0] if self.revisit else None,
                                   paused=getattr(self,'paused_ticks',0))
            if ab:
                self.status.update(transport=getattr(p,'transport','reference'),await_left=self.await_left,
                                   test_observations=[self.test_frame,self.test_end],
                                   route=getattr(entry,'route',None),point=getattr(entry,'point',None))
            if self.kind=='paired' and self.limbs is not None:
                rel=(g-p.pivot.tip)@p.pivot.axes*1000
                self.status.update(jaw_minus_tip_W_mm=rel.round(1).tolist(),
                    span_mm=round(float(np.linalg.norm(g[1]-g[0]))*1000,1),
                    rolls_deg=np.degrees(o['joint_position'][:,10].astype(float)).round(1).tolist())
            add(self.folder/'controller.jsonl',dict(at=i,**self.status))
        self.last=phase
        return a,stage,cue,save or yield_control,yield_control
