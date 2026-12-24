"""Local progress checks inside ONE approved translation. No support/branch authority."""
import math
import numpy as np
from .gap_evidence import GapEvidence
from .common import add
from . import motion_anchor


def _tip(sections, side):
    return ((sections or {}).get(side) or {}).get('at_tip20') or {}


def _pair(sections, side):
    d=_tip(sections,side)
    if d.get('two_robot_fraction')!=1 or not (d.get('signed_gap_30deg') or 0)>0:
        return None
    lips=np.asarray(d.get('lips_minus_tip_W',[]),float)
    if lips.shape!=(2,3) or not np.isfinite(lips).all():return None
    return lips[np.argsort(lips[:,2])]


def hand_axis(w, side):
    j=int(side=='left')
    if w.get('source')!='reset':return
    tips,wrists=w.get('tips_right_left_W'),w.get('wrists_right_left_W')
    if tips is None or wrists is None:return
    axis=np.asarray(wrists[j],float)-np.asarray(tips[j],float)
    length=np.linalg.norm(axis)
    if axis.shape==(3,) and length>0 and math.isfinite(length):
        return axis/length


def offer(packet,sections):
    """A trial gate can shorten an authorized stroke. It can never extend one."""
    watch=packet.get('progress_watch') or {}
    memory=packet.get('memory') or {}
    current=(packet.get('actual') or {}).get('wearer') or {}
    prior=packet.get('history') or []
    restore=packet.get('restore_test') or {}
    verified=not restore or bool(restore.get('verified'))
    side=None
    if (verified and not packet.get('unresolved_opening') and not packet.get('recheck_near_clearance')
        and not watch.get('branch_review') and packet.get('stage') in ('align','enter','wrists')
        and memory.get('near_cloth')==[True,True] and memory.get('held_at_last_decision') not in ('lost','both','arms')):
        for key in dict.fromkeys((watch.get('focus'),'left','right')):
            if not key or key==memory.get('held_at_last_decision'):continue
            pair=_pair(sections,key)
            axis=hand_axis(current,key)
            if pair is not None and axis is not None and np.max(pair@axis)<0 and _pair(current.get('tip_sections'),key) is not None:
                side=key
                break
    if side:
        advice='Aim up to next geometric event. Prefer full travel with an internal cloth check while approaching this tip.'
    elif not verified:
        advice='One informative physical probe. Let it reach a measurable change. If still different, reveal the hidden grip or open a new local route.'
    elif watch.get('branch_review') or packet.get('unresolved_opening') or packet.get('recheck_near_clearance'):
        advice='Protect or reshape first. No unchecked continuation or insertion.'
    else:
        advice='Use the safe span to the next evidence change. Combine predictable free motion. Avoid arbitrary holds.'
    if prior and prior[-1].get('restore_action')=='different' and prior[-1].get('restore_grips') in ('partial','unclear'):
        advice+=' Do not repeat the same ambiguous grip check. Change what can be observed, or choose a different origin.'
    if (packet.get('branch_review') or {}).get('reopen'):
        advice+=' Fill prior_constraint, new_mechanism, evidence_for_change, goal_evidence, physical_test, check and abort_cue with distinct evidence and predictions.'
    multiple=bool(motion_anchor.stable(packet))
    if multiple:
        advice+=' Stable wrist reference. Combine compatible corner moves to the next real contact or uncertainty. Recheck automatically between legs.'
    packet['motion_window']=dict(check_lower_lip=side,waypoints=multiple,plan=advice)
    return side


class Window:
    def __init__(self, sections, side=None, axis=None, check=None):
        self.gap=GapEvidence(sections)
        self.side,self.axis,self.check=side,axis,check
        self.before=_pair(sections,side) if side else None
        self.initial=sections or {}
        self.pausing=False
        self.idle=0
        self.passed=False
        self.previous=None
        self.record=None
        self.rechecks=0

    def examine(self,k,sections,grip,protected):
        """Missing center plus corroborated neighbors buys only a stationary view."""
        rows=self.gap.observe(sections)
        self.record=dict(gaps=rows)
        for side,row in rows.items():
            if row['status'] in ('unknown','lost'):
                return f"{side} visible gap lost or unverified: {row['reason']}"
        missing=[s for s,r in rows.items() if r['status']=='occluded']
        if self.check and (grip!=[True,True] or self.before is None or self.axis is None):
            return 'internal check lacks original layer or grip evidence'
        if missing or self.pausing:
            if protected or grip!=[True,True]:
                return 'recheck with Ultra: possible support or uncertain grip'
            if missing:
                sample=[(s,rows[s].get('window_mm'),rows[s].get('inclined_mm'),
                        rows[s].get('band_drift_mm')) for s in sorted(missing)]
                if self.pausing and self.previous==sample:
                    return 'unchanged alternate view: reacquire the central lips'
                if not self.pausing:self.rechecks+=1
                self.previous=sample
                self.pausing=True
                self.idle+=1
                return
            # The tip itself must reappear in both views with the same ordering.
            for s,row in rows.items():
                a,b=_pair(self.initial,s),_pair(sections,s)
                if (a is None or b is None or row['gap_mm']<.5*row['start_mm']
                    or (a[:,2]<0).tolist()!=(b[:,2]<0).tolist()
                    or self.initial[s].get('jaw')!=sections[s].get('jaw')):
                    return 'reacquired opening changed: inspect before moving'
            self.pausing=False
            self.record['reacquired']=True

    def progress(self,k,sections,along,length):
        if not self.check or self.pausing:return
        pair=_pair(sections,self.side)
        if pair is None:return 'no confirmed lip pair for internal check'
        before=self.before@self.axis
        now=pair@self.axis
        if np.max(now)>=0:return 'tip plane reached: inspect contact before continuing'
        if (self.before[0,2]<0<self.before[1,2] and not pair[0,2]<0<pair[1,2]):
            return 'upper or lower margin lost its bracket'
        if k-self.idle<self.check:return
        gap=_tip(sections,self.side)['signed_gap_30deg']
        origin=self.gap.start[self.side]
        delta=now-before
        self.record['progress']=dict(side=self.side,lower_mm=round(float(delta[0]),3),
            upper_mm=round(float(delta[1]),3),gap_mm=gap,initial_gap_mm=origin,
            along_jaws_mm=along.round(3).tolist())
        if (not np.all(along[length>0]>0) or round(float(delta[0]),3)<=0 or delta[1]<0
            or gap<.65*origin):
            return 'trial did not carry both lips wristward with useful opening'
        self.passed=True

    def log(self,job,start,k,action):
        add(job/'continuity.jsonl',dict(at=start+k,owner=start,checking=self.check,
            hold=self.pausing,continued=self.passed,active=bool(action.any()),
            evidence=self.record or {}))
