"""Signed hem orientation from the public RGB-D cameras during wrist approach."""
import os
import numpy as np
from participant.score_first import facing, policy
from .common import BOOL, TEXT, enum, fields

def enabled():
    return os.environ.get('PHYRC_LANE','A')=='A' and os.environ.get('PHYRC_A_PLAN')=='04'

ROUTE="""A plan 04. Preserve the parallel turn and dual hem pickup. If restored after the turn, do not
replay it. Check both grips, corner order, slack and attached blue panels through a short productive
pivot with jaw travel compensated. Spread the bases in clear space, inspecting the fold as it forms.
Choose the best local entrance for one hand. Read the two FREE yellow edges relative to the attached
blue panels, along wrist to fingertip, in independent robot views. Normal dot wrist-to-tip is negative
for an opening facing the wrist. A positive signed gap, straddle or V up alone cannot show direction.
Rim sectors are in mm relative to the tip. A sector far sideways can guide unfolding, never prove
an opening at the hand. Missing direction means unknown. Use both views for independent confirmation.
If the mouth faces away, keep clear or withdraw. Stop forward and common height corrections. Turn
the free lips toward the hand in free space by changing compensated wrist pitch or roll, relative
height, feed or the pivot path. Observe the response of the attached blue panels and retain slack.
If the same winding persists change the cause, including an earlier pivot or transport branch.
Save a useful aligned opening. Require its direction, visible width along neighboring sections, clear
path and a lower lip that can pass below the tip with the upper fabric above before committing.
For any direct motion toward a hand set advance_to_hand=true, name target_hand and report mouth,
both_views, edge_evidence (identify the same blue-to-yellow connections from each robot) and
path_clear. If orientation cannot be resolved change view, shape or alignment while clear. Keep
advance_to_hand=false for free-space pivot, reshaping, lateral alignment, withdrawal or later arm work.
After passage use actual retention evidence. Keep the first wrist supported while introducing the other,
then continue full dressing. Never infer wrist support from this test. Use the observed effect of
each action. No time or attempt limits. Max directs motion, Ultra checks strategy and recovery."""

REVIEW="""Evaluate the parallel turn, pivot, signed free-edge orientation, clearance and each wrist
independently. A002 approached an outward fold despite a height split.
A002 2@832 was before spreading. Do not default to 2@1053 or 2@1062. Hand-facing direction
was unconfirmed there and outward sectors were visible before and afterwards. Separate unknown and outward
from a verified opening. Reuse a useful verified state before the failed mechanism. If the same winding
persists, vary how it forms or branch earlier than the spread. An incoherent restore calls for an
earlier sound state or reset. Avoid retrying a failed state without a changed cause. Carry a successful
branch policy into a fresh reset for demonstration collection. Plan from the current evidence."""

def schema(base):
    return fields(**base['properties'], target_hand=enum(['left','right','none']),
                  advance_to_hand=BOOL, mouth=enum(['toward','away','oblique','unknown']),
                  both_views=BOOL, edge_evidence=TEXT, path_clear=BOOL)

def describe(parts,tip,ray):
    # Use the anatomical wrist axis for direction. The clearance in each
    # Section is the separate 30-degree diagnostic in facing.py.
    nearby=[]
    sectors=[]
    for s in parts:
        if s is None:continue
        dot=float(s.normal@ray)
        kind='toward' if dot<=-.70 else 'away' if dot>=.70 else 'oblique'
        dx=(s.left+s.right)/2-tip[0]
        row=dict(dx=round(float(dx)*1000,1),dot=round(dot,3),face=kind,
                 gap30=round(float(s.high-s.low)*1000,1),
                 edges_front_up=np.round((s.edges-tip[1:])*1000,1).tolist())
        sectors.append(row)
        if abs(dx)<=.040:nearby.append(row)
    kinds={s['face'] for s in nearby}
    if 'away' in kinds and 'toward' in kinds:state='mixed'
    elif 'away' in kinds:state='away'
    elif 'toward' in kinds:state='toward'
    else:state='oblique' if nearby else 'unknown'
    return dict(face=state,at_tip=nearby,nearest=sorted(sectors,key=lambda s:abs(s['dx']))[:1],
                resolved=len(sectors),outward_only=any(s['face']=='away' for s in sectors)
                    and not any(s['face']=='toward' for s in sectors))

class Monitor:
    def __init__(self):
        self.front=None
        self.sides={}
        self.last={}
        self.changed=False

    def observe(self,i,obs,jaw,limbs,pair):
        self.changed=False
        self.sides={}
        self.front=None
        if limbs is None or pair is None:return
        front=np.cross(pair[1]-pair[0],facing.UP)
        if not np.linalg.norm(front):return
        self.front=front/np.linalg.norm(front)
        axes=np.column_stack((np.cross(self.front,facing.UP),self.front,facing.UP))
        parts=list(facing.sections(obs,policy,jaw,self.front,short=True))
        for side,(tip,wrist,_) in zip(('right','left'),limbs):
            ray=((tip-wrist)@axes)[1:]
            if not np.linalg.norm(ray):continue
            view=describe(parts,(tip-jaw.mean(0))@axes,ray/np.linalg.norm(ray))
            self.sides[side]=view
            if view['face'] in ('away','toward','mixed'):
                if self.last.get(side,{}).get('face')!=view['face']:
                    self.changed=True
                self.last[side]=dict(at=i,face=view['face'],sectors=view['at_tip'])

    def packet(self):
        return dict(current=self.sides,last_resolved=self.last)

    def reason(self,d,common_advance=False,common_lift=False):
        if d['close_run'] or d['use_pickup_transport']:return
        side=d['target_hand']
        if side=='none':
            views=list(self.sides.values())
        else:
            views=[self.sides.get(side,{})]
        # Passage and retention are judged separately. Guard the other hand
        # even when a prior hand has passed and is already bearing the shirt.
        entering=d['advance_to_hand']
        if not entering and d['bilateral_now'] and d['left_state']==d['right_state']=='held':
            return
        if not entering and not self.sides:return
        outward=d['mouth']=='away' or any(v.get('face') in ('away','mixed') for v in views)
        off_axis=any(v.get('outward_only') for v in views)
        if common_lift and (outward or off_axis):
            return 'Height alone cannot turn the outward fold. Change its winding, feed or relative tool pose while clear.'
        if not entering and not common_advance:return
        if side=='none' or not d['advance_to_hand']:
            return 'Direct approach needs a named hand and advance_to_hand. Keep clear for unfolding.'
        if outward:
            return 'Conflicting or outward free edges at the selected tip. Withdraw or reorient before advancing.'
        if (d['mouth']!='toward' or not d['both_views'] or not d['edge_evidence'].strip()
                or not d['path_clear']):
            return 'Need two-view blue-to-free-edge direction and a clear path. Inspect or reshape away from the hand.'
        if views[0].get('face')=='oblique':
            return 'Oblique local opening. Turn the free edges toward the hand before a direct approach.'

    def motion(self,d,action,velocity):
        if self.front is None or not self.sides:return
        # A compensated pivot can cause small residual jaw translation. Separate
        # a common forward push from the differential motion of reshaping.
        mean=velocity.mean(0)
        differential=np.linalg.norm(velocity[0]-velocity[1])/2
        forward=-float(mean@self.front)
        # Give genuine tool reshaping room for residual jaw motion, without
        # exempting a forward push paired with a negligible roll command.
        rotation=np.max(np.abs(action[:,[2,5,6,7]])*[2.86,5.5,5.5,5.5])
        residual=differential+.015*rotation+1e-5
        advance=forward>residual
        lift=abs(mean[2])>residual and np.linalg.norm(mean[:2])<1e-5
        if advance or lift:return self.reason(d,advance,lift)
