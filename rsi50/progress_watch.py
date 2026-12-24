"""Decision-time motion comparisons in the wearer's measured hand axes."""
import numpy as np


def _measure(w, side, j):
    sec = (w.get('tip_sections') or {}).get(side) or {}
    surfaces = (w.get('hand_surfaces') or {}).get(side) or {}
    tips, wrists = w.get('tips_right_left_W'), w.get('wrists_right_left_W')
    if w.get('source')!='reset' or not (sec or surfaces) or tips is None or wrists is None:
        return None
    tip = np.asarray(tips[j],float)
    arm = np.asarray(wrists[j],float)-tip
    length = np.linalg.norm(arm)
    if not np.isfinite(length) or not length:
        return None
    axis = arm/length
    direct = sec.get('at_tip20') or {}
    window = sec.get('nearest_40_80') or {}
    jaw = w.get('jaw_W')
    out = dict(wrist_mm=round(float(length),1),
               jaw_axis_mm=None if jaw is None else ((np.asarray(jaw)-tip)@axis).round(1).tolist(),
               passage='unresolved')
    # Keep evidence when a tool hides the central section. Local patches
    # are not interchangeable with direct two-lip measurements.
    patches = {name:v[1:] for name in ('yellow_mid','blue_tip')
               if (v:=surfaces.get(name))}
    if patches:
        out['samples_along_normal_cameras'] = patches
    if not direct or not direct['two_robot_fraction']:
        return out
    low,high = sorted(direct['lips_minus_tip_W'], key=lambda p:p[2])
    x,y = [round(float(np.dot(p,axis)),1) for p in (low,high)]
    normal = np.cross(axis,np.cross([0.,0.,1.],axis))
    bracket = np.dot(low,normal)<0<np.dot(high,normal)
    trial = min(x,y)>0 and bracket
    aligned = (window and window['two_robot_fraction']==1 and not window['edge_minus_tip_x_W'])
    inclined = window['inclined_gap'] if aligned else None
    out.update(lower_axis_mm=x, upper_axis_mm=y, gap30_mm=direct['signed_gap_30deg'],
               centered_gap_mm=inclined,
               local_open=bool(inclined and inclined>0 and direct['signed_gap_30deg']>0 and
                               low[2]<0<high[2] and np.linalg.norm(high)<=length),
               passage='past tip, verify same loop' if trial else
                       'both ahead' if max(x,y)<0 else 'split or fold, verify layers')
    return out


class _History:
    def __init__(self):
        self.last = self.best = self.opening = self.last_visible = None
        self.setback = self.returning = self.repeat = False

    def update(self,i,now):
        previous = self.last
        self.last = now
        now = dict(now,at=i)
        if previous and now['jaw_axis_mm'] is not None and previous['jaw_axis_mm'] is not None:
            now['jaw_travel_mm'] = np.round(np.subtract(
                now['jaw_axis_mm'],previous['jaw_axis_mm']),1).tolist()
        x = now.get('lower_axis_mm')
        if x is not None:
            before = previous and previous.get('lower_axis_mm')
            if before is not None:
                now['lower_travel_mm'] = round(x-before,1)
            # Retain the comparison across occlusion, but never infer a
            # single-action displacement through a gap in visibility.
            new_best = self.best is None or x>self.best['lower_axis_mm']
            narrower = self.opening and (not now['local_open'] or
                       now['centered_gap_mm'] < self.opening['centered_gap_mm'])
            if new_best:
                self.best = dict(at=i,lower_axis_mm=x)
            if (new_best and not narrower) or now['passage'].startswith('past tip'):
                self.setback = self.returning = self.repeat = False
            elif self.last_visible is not None and x<self.last_visible:
                if self.returning:
                    self.repeat = True
                self.setback = True
                self.returning = False
            elif self.last_visible is not None and x>self.last_visible and self.setback:
                self.returning = True
            self.last_visible = x
            if now['local_open']:
                # Do not replace a useful opening with a nearer but tighter fold.
                if not self.opening or (x>=self.opening['lower_axis_mm'] and
                        now['centered_gap_mm']>=self.opening['centered_gap_mm']):
                    self.opening = {k:now[k] for k in ('at','lower_axis_mm','centered_gap_mm')}
            now['vs_best_mm'] = round(x-self.best['lower_axis_mm'],1)
        elif not self.best and 'samples_along_normal_cameras' not in now:
            return None
        now.update(furthest=self.best, best_opening=self.opening,
                   repeated_retreat=self.repeat, local_recovery=self.returning)
        return now


class Watch:
    def __init__(self):
        self.hands = {k:_History() for k in ('right','left')}
        self.at = self.result = None

    def observe(self, packet):
        i = packet.get('step')
        if i is not None and i==self.at:
            return self.result
        result = dict(detailed_review=False,branch_review=False,reason='',focus=None,best_at=None)
        if i is None or packet.get('stage') not in ('check','align','enter','wrists'):
            return result
        w = (packet.get('actual') or {}).get('wearer') or {}
        held = (packet.get('single_support') or {}).get('confirmed') or {}
        ranked = []
        for j,side in enumerate(('right','left')):
            if side in held:
                self.hands[side].last = None
                continue
            data = _measure(w,side,j)
            if data is None:
                self.hands[side].last = None
                continue
            row = self.hands[side].update(i,data)
            if not row:
                continue
            result[side] = row
            detail = side in packet.get('unresolved_opening',[])
            reason = 'Recheck occluded or receding lips.' if detail else ''
            if row['repeated_retreat']:
                reason = 'Recovery reversed below the earlier best. Compare a distinct mechanism or an earlier branch.'
            elif 'lower_axis_mm' not in row:
                reason = 'No current paired lip measurement. Reacquire the same fold.'
            elif row['local_recovery']:
                reason = 'Compare local recovery against prior depth AND usable opening.'
            elif row.get('lower_travel_mm',0)<0:
                reason = 'Lower edge receded. Compare actual jaw travel and settling.'
            elif row['passage']!='both ahead':
                reason = 'Check physical passage, opposite motion and settling before claiming support.'
            ranked.append((row['repeated_retreat'], bool(reason), detail, side, reason))
        if ranked:
            branch,detail,_,side,reason = max(ranked)
            row = result[side]
            result.update(focus=side,reason=reason,detailed_review=detail,branch_review=branch,
                          best_at=(row['best_opening'] or row['furthest'] or {}).get('at'))
        self.at,self.result = i,result
        return result
