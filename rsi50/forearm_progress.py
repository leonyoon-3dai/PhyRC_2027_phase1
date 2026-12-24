"""Whole forearm RGB-D evidence. No motion, support vote or opening authority."""
from __future__ import annotations
import math
import numpy as np
from participant.score_first import policy

GUIDE = """Estimated mm from each wrist towards the elbow. Keep evidence beyond the wrist
neighborhood. Yellow is a multi-camera central patch per edge. A null means ambiguous or
unseen. Blue front and first visible striped section use the same arm axis in head views
3 and 4, not the nearest blue point to the wrist. change compares adjacent frames, cumulative_change compares anchor. Preserve earlier gains without counting them as new.
A camera change, fold or occlusion can change any sample. Confirm the SAME connected
panel, stripe landmarks and retention after unloading in images. Progress is not support.
Preserve depth on the leading arm. Loss of a near-hand sample alone proves no retreat.
When both wrists are seated, test actual unloading with both jaws closed and settle.
Use fresh independent arm review before any isolated release. If the data disagree,
change the observation or physical test without repeating the same wrist check."""
SIDES=('right','left')


def _edge(hand,name):
    # Do not pick the farthest of competing folds, nor filter by wrist radius.
    candidates=[x for x in hand.get(name,[]) if x.get('central') and x.get('overlap')
                and len(set(x.get('cameras',())))>=2 and isinstance(x.get('depth_mm'),(int,float))
                and math.isfinite(x['depth_mm'])]
    return float(candidates[0]['depth_mm']) if len(candidates)==1 else None


def _span(mask):
    seg=np.flatnonzero(np.diff(np.r_[False,mask,False].astype(int))).reshape(-1,2)
    return [(int(a),int(b)) for a,b in seg]


def _profile(points,labels,intensity,length):
    # Axial samples in 10 mm cells. Keep local surface returns around this arm.
    # A remote wrinkle beyond a gap cannot extend a connected front.
    x,d,z=points.T
    radius=np.hypot(x,z)
    keep=(abs(x)<25)&(d>=0)&(d<length)
    bins=np.floor(d/10).astype(int)
    n=int(math.ceil(length/10))
    cloth=keep&(radius<=75)&(labels==1)
    support=np.bincount(bins[cloth],minlength=n)>=4
    runs=[(a,b) for a,b in _span(support) if a<=1 and b-a>=2]
    blue=min(length,runs[0][1]*10) if runs else None
    # Match alternating dark/light/dark or light/dark/light along the forearm.
    # Restrict neutral points to the arm surface. A single gray object cannot
    # establish exposed striping. Keep ambiguity when a stripe is hidden.
    use=keep&(radius<=53)&(radius>=12)&(labels==0)
    neutral=bins[use]; light=intensity[use]
    med={int(i):float(np.median(light[neutral==i])) for i in np.unique(neutral)
         if np.count_nonzero(neutral==i)>=3}
    striped=None
    for a,b in _span(np.array([i in med for i in range(n)])):
        if b-a<4:continue
        changes=np.diff([med[i] for i in range(a,b)])
        jumps=np.flatnonzero(abs(changes)>45)
        match=next((int(k) for k,l in zip(jumps,jumps[1:])
                    if l-k<=3 and changes[k]*changes[l]<0),None)
        if match is not None:
            striped=10*max(a,a+match-1)
            break
    return dict(blue_front_mm=blue,stripe_start_mm=striped)


def _pixels(obs):
    for cam in (3,4):
        robot=cam-3
        pose=obs['base_pose_world'][robot]
        if not np.isfinite(pose).all() or abs(np.linalg.norm(pose[3:])-1)>.001:continue
        depth=obs['depth'][cam,...,0]
        valid=(obs['depth_valid'][cam,...,0]>0)&np.isfinite(depth)&(depth>.05)&(depth<3.)
        blue,yellow,_=policy.colors(obs,cam)
        rgb=obs['rgb'][cam].astype(np.int16)
        visible=valid&((np.ptp(rgb,axis=-1)<28)|blue)&~yellow
        if not visible.any():continue
        yield str(cam),policy.cloud(obs,cam,visible),blue[visible],rgb[visible].mean(-1)


def _difference(now,then):
    if not then:return {}
    diff={}
    for key in ('upper_mm','lower_mm','blue_front_mm','stripe_start_mm'):
        if key in ('upper_mm','lower_mm'):
            a,b=now[key],then[key]
            if a is not None and b is not None:diff[key]=round(a-b,1)
        else:
            # Never splice a front in one camera onto a different viewpoint.
            ds=[v[key]-then['views'][k][key] for k,v in now['views'].items()
                if k in then['views'] and v[key] is not None and then['views'][k][key] is not None]
            if ds and min(ds)*max(ds)>=0:diff[key]=round(float(np.median(ds)),1)
    return diff


def _change(diff):
    # One-cell resolution only describes visual evidence. Never sets a phase.
    directions={int(np.sign(v)) for v in diff.values() if abs(v)>=10}
    if len(directions)>1:return 'mixed'
    if not any(k in diff for k in ('upper_mm','lower_mm')) or 'blue_front_mm' not in diff:
        return 'unclear'
    if not directions:return 'stable'
    if abs(diff['blue_front_mm'])<10 or not any(abs(diff.get(k,0))>=10 for k in ('upper_mm','lower_mm')):
        return 'unclear'
    return 'advance_candidate' if diff['blue_front_mm']>0 else 'retreat_candidate'


class Observer:
    def __init__(self):
        self.anchor=self.last=None

    def observe(self,packet,obs,limbs):
        if packet.get('stage') not in ('check','enter','wrists','arms','grasp','sleeves','head','finish'):
            return
        if limbs is None or np.shape(limbs)!=(2,3,3) or not np.isfinite(limbs).all():return
        step=packet['step']
        if self.last and step==self.last['at']:return self.last
        if self.last and step<self.last['at']:self.anchor=self.last=None
        actual=packet['actual']
        if (actual.get('wearer') or {}).get('source')!='reset':return
        clouds=list(_pixels(obs))
        result=dict(at=step,guide=GUIDE,anchor_at=self.anchor['at'] if self.anchor else step,
                    previous_at=self.last['at'] if self.last else None)
        for j,side in enumerate(SIDES):
            _,wrist,elbow=limbs[j]
            axis=elbow-wrist
            length=np.linalg.norm(axis)
            if length<.05:return
            axis=axis/length
            across=np.cross([0,0,1],axis)
            if np.linalg.norm(across)<.01:return
            across/=np.linalg.norm(across)
            basis=np.column_stack((across,axis,np.cross(axis,across)))
            views={k:_profile((p-wrist)@basis*1000,labels,grey,int(round(1000*length)))
                   for k,p,labels,grey in clouds}
            hand=(packet.get('wrist_transition') or {}).get(side) or {}
            rolls=actual.get('wrist_yaw_pitch_roll_deg')
            roll=rolls[1-j][2] if np.shape(rolls)==(2,3) else None
            if roll is not None and not math.isfinite(roll):roll=None
            row=dict(length_mm=round(float(1000*length),1),upper_mm=_edge(hand,'upper'),
                     lower_mm=_edge(hand,'lower'),views=views,roll_deg=roll,
                     outward_limit=bool(roll is not None and roll<=-65))
            for key in ('blue_front_mm','stripe_start_mm'):
                vals=[v[key] for v in views.values() if v[key] is not None]
                row[key]=round(float(np.median(vals)),1) if vals else None
            row['delta_mm']=_difference(row,self.last and self.last[side])
            row['cumulative_mm']=_difference(row,self.anchor and self.anchor[side])
            row['change']=_change(row['delta_mm'])
            row['cumulative_change']=_change(row['cumulative_mm'])
            result[side]=row
        if not self.anchor and any(result[s]['upper_mm'] is not None and result[s]['blue_front_mm'] is not None
                                   for s in SIDES):
            self.anchor=result
        self.last=result
        return result


def review(rows):
    """Summarize a bounded, chronological sample for the independent reviewer."""
    def compact(row):
        return dict(at=row['at'],**{s:[row[s][key] for key in (
            'upper_mm','lower_mm','blue_front_mm','stripe_start_mm','change')] for s in SIDES})
    return dict(guide='Per side: upper/lower yellow depth, visible blue front, exposed stripe start '
                      'in mm from wrist along forearm, and change vs immediately previous observation. '
                      'Use images to separate visible coverage, load and sleeve passage. Null is unknown. '
                      'Check for real arm unloading, asymmetric feed and role change before blaming the cloth.',
                observations=[compact(row) for row in rows])
