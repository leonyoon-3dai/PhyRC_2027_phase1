"""One fresh upper-edge trial. Public RGB-D only, no inherited contact evidence."""
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from participant.score_first import policy, transfer


def assigned(folder, lane, kind):
    # Explicit one-shot assignment. Other resets and all restored branches retain their policy.
    return lane == 'B' and kind == 'S02' and Path(folder).name == '000040'


def _patches(obs, axes, centers):
    """Yellow trim with adjacent blue in two independent robot views, in table mm.

    Only compare points near this jaw's live target. A fold can still hide the second layer.
    """
    views = {}
    for cam in (1,2,3,4):
        blue, yellow, _ = policy.colors(obs, cam)
        views[cam] = (policy.cloud(obs, cam, yellow) @ axes, policy.cloud(obs, cam, blue) @ axes)
    out = []
    for j, center in enumerate(centers):
        patches = {}
        for cam, (yellow, blue) in views.items():
            y = (yellow-center)*1000.
            # Local sampling window, not a command or a claim about contacts.
            y = y[(abs(y[:,:2]) < [40,25]).all(1) & (abs(y[:,2]) < 65)]
            if len(y)<3 or not len(blue):continue
            dist = cKDTree((blue-center)*1000.).query(y, k=3)[0][:,-1]
            patches[cam] = y[dist<45]
        pairs = []
        for ca in (1+j,3+j):
            for cb in (2-j,4-j):
                a,b = patches.get(ca,()),patches.get(cb,())
                if min(len(a),len(b))<3:continue
                a2 = a[cKDTree(b).query(a)[0]<12]
                b2 = b[cKDTree(a).query(b)[0]<12]
                if min(len(a2),len(b2))<3:continue
                pos = (np.median(a2,axis=0)+np.median(b2,axis=0))/2
                if any(np.linalg.norm(v-pos,axis=1).min()>12 for v in (a2,b2)):continue
                pairs.append((min(len(a2),len(b2)),pos,[ca,cb]))
        if not pairs:
            out.append(None)
            continue
        _,p,cams = max(pairs,key=lambda k:k[0])
        if any(abs(q[2]-p[2])>12 for _,q,_ in pairs):
            out.append(None)
            continue
        out.append(dict(cameras=cams,offset_mm=p.round(1).tolist(),
                        yellow_height_mm=round(float(center[2]*1000+p[2]),1)))
    return out


class UpperPickup:
    """Change the actual corner purchase. End delegation before the automatic wrist sweep."""
    def __init__(self, pickup):
        # S02's verified Pickup.refine measures each wrist corner before applying this
        # offset to BOTH live base targets. Its own retries, load guards and hold tests stay.
        pickup.inner_grip = True
        self.report = dict(first_inset_mm=[20,20], method='inset then inspect; upper layer unverified')
        self.closed = None
        self.sampled = False

    def _read(self,i,o,pickup,phase):
        g = transfer.grasp_positions(o,policy) @ pickup.axes
        centers = pickup.goals if phase in ('lower','close') else g
        patches = _patches(o,pickup.axes,centers)
        self.report = dict(at=i,phase=phase,retries=pickup.retry.tolist(),
                           jaw_minus_target_mm=((g-pickup.goals)*1000).round(1).tolist(),
                           backed_yellow=patches,relative_to='live goal' if centers is pickup.goals else 'jaw')
        if phase=='close':
            self.closed = (g.copy(),patches)
        elif self.closed and phase=='test':
            before,reference = self.closed
            self.report['jaw_rise_mm'] = ((g-before)[:,2]*1000).round(1).tolist()
            self.report['yellow_rise_mm'] = [round(b['yellow_height_mm']-a['yellow_height_mm'],1)
                if a and b else None for a,b in zip(reference,patches)]
        return patches

    def inspect(self,i,o,driver,phase,stage,changed):
        """Return a cue and whether the pending command must be permanently withheld."""
        h = driver.approach
        pickup = h.pickup
        if not i:
            return ('B040. Delegate live S02 with both first purchases shifted 20 mm inboard from '
                    'fresh corner fixes. Inspect the backed upper yellow trim before descent.',False)
        if stage=='pickup':
            if changed and phase=='refine':
                self.closed,self.sampled = None,False
            if changed and phase in ('lower','close'):
                targets = self._read(i,o,pickup,phase)
                if not all(targets):
                    return ('One or both yellow patches lack two-view blue backing. Inspect before '
                            'proceeding. Change the viewpoint or retarget if the purchase is ambiguous.',False)
                if phase=='lower':
                    return ('Review both inset targets before descent. Yellow over blue is a candidate '
                            'only. Override to change the pinch if the edge is folded or off target.',False)
            if phase=='test' and self.closed and not self.sampled:
                jaw = transfer.grasp_positions(o,policy) @ pickup.axes
                # Trigger on measured travel (the V9.13 trial lift), never on the S02 clock.
                if max(jaw[:,2]-self.closed[0][:,2])>=.020:
                    self.sampled=True
                    self._read(i,o,pickup,phase)
                    return ('Inspect first lift. Compare jaw and yellow rise on each side with blue '
                            'and the lower line. If the lower line follows too, both layers may be '
                            'caught. Replan from the table before transport when needed.',False)
        if changed and phase=='slacken':
            return ('Check V orientation, grip order, supported width and blue response before '
                    'the moving turn. Do not pull the upper edge flat or drag the lower lip.',False)
        # Stop before any automatic hand approach, including a skipped presentation or fallback.
        if phase in ('present_hem','presentation') and changed:
            return ('Turn complete. Inspect upper_hem on each jaw before the coordinated roll. '
                    'Only delegate the free-space presentation if both grips follow and clearance holds.',False)
        if stage in ('align','enter','wrists') and phase not in ('presentation','present_hem'):
            return ('Automatic wrist approach withheld. Ultra now controls both tools. Reconstruct '
                    'the upper edge after the turn from both views before entry. Bring the lower lip '
                    'below the fists, then test upward curl. No inherited support.',True)
        return None,False

    def annotate(self,packet):
        """Interpret the live operator's upper_hem observation, never grant support or release."""
        stage=packet.get('stage')
        if stage not in ('pickup','carry','align','enter','wrists'):return
        if stage=='pickup':
            packet['upper_task']='Compare backed yellow offsets in table axes. Confirm differential lift against lower trim; same-layer capture is unresolved.'
            return
        if stage=='carry':
            packet['upper_task']='Preserve slack through rotation. Re-identify both upper purchases after the ends swap.'
            return
        row=packet.get('upper_hem') or {}
        sides=[row.get(k) or {} for k in ('R0','R1')]
        if row.get('at')!=packet.get('step') or not all(s.get('yellow') for s in sides):
            cue='Trace the missing trim and adjacent blue from a second view in free space. Preserve loaded grips. Do not advance blindly.'
        elif {s.get('side') for s in sides}!={'left','right'} or not row.get('linked_pair'):
            cue='Verify a shared upper path manually across views. Adjust roll or slack in free space. Distinguish a missing depth link from actual loss.'
        elif row.get('rise_both') is True and row.get('blue_rise_both') is not True:
            cue='Jaw rise without confirmed blue follow. Check folds or peel before further ascent. Change tension or view.'
        else:
            cue='Check each jaw against the upper path and the lower return beneath the fingers. Probe an upward curl with slack, protect any first wrist and confirm both independently.'
        packet['upper_task']=cue+' No release authority. A linked pair is neither a target nor proof of a grasp.'
