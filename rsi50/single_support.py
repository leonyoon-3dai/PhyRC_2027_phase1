"""Independent review of a new or challenged wrist claim from public observations."""
from collections import deque
from pathlib import Path

import numpy as np

from . import common as c, arm_evidence as ae

SIDES = ('left', 'right')
RULES = """Independent visual review of ONE anatomical wrist. No commands. Inspect only the
ordered fresh frames below. Each mosaic is overview at left, R0/R1 wrists above R0/R1
heads. First trace the requested hand back to its shoulder. Identify which tool is
supporting that side from geometry, not screen position or an assumed robot index.
View A must itself show the SAME opening around that wrist or supported forearm
with the connected lower edge past the fingers and continuous material above.
View B must independently corroborate that loop on the SAME anatomical arm.
Identify the supporting and opposite tools separately. Reject a flat sheet in
front of the hand, an outer fold, or two different edges assembled from opposite sides.
A visible hand, a yellow strip below in one view and blue above in another, occlusion,
or holding a corner do not by themselves demonstrate support. Depth may be absent.
Select a pictured before tick ALREADY showing that wrap and a later pictured moved
tick after a real motion of the OPPOSITE tool. Jaw coordinates are actual, in mm
relative to the first frame in fixed world axes. Distinguish mechanical motion from
jitter. Confirm continuity during that motion and after observed settling through NOW,
the last frame. No required distance or duration. If contradictory, missing, peeling,
or the motion itself only created the apparent wrap, report lost or unverified. Give
brief visual evidence and a specific reason. Use -1/unknown for missing evidence.
"""
TICK = dict(type='integer')
VIEW = c.enum(['R0_wrist','R1_wrist','R0_head','R1_head','overview','unknown'])
SCHEMA = c.fields(side=c.enum(list(SIDES)), verdict=c.enum(['confirmed','unverified','lost']),
                  view_a=VIEW, view_b=VIEW, evidence_a=c.TEXT, evidence_b=c.TEXT,
                  same_loop=c.BOOL, under_and_over_in_a=c.BOOL,
                  supporting=c.enum(['R0','R1','unknown']), opposite=c.enum(['R0','R1','unknown']),
                  before=TICK, moved=TICK, actual_motion=c.BOOL, continuity=c.BOOL,
                  settled_now=c.BOOL, reason=c.TEXT)


def _validate(i, side, positions, report):
    if report['verdict'] != 'confirmed':
        return report['reason'].strip() or 'No independent confirmation.'
    if (report['side'] != side or report['view_a'] == report['view_b']
            or 'unknown' in (report['view_a'], report['view_b'])
            or not all(report[k].strip() for k in ('evidence_a','evidence_b','reason'))
            or not all(report[k] for k in ('same_loop','under_and_over_in_a','actual_motion',
                                           'continuity','settled_now'))):
        return 'Missing two-view evidence, layer continuity, opposite motion or settled support.'
    a,b = report['before'],report['moved']
    if a not in positions or b not in positions or not a < b < i or report['opposite']=='unknown':
        return 'Need distinct pictured wrap, opposite motion and subsequent settling through NOW.'
    if {report['opposite'],report['supporting']} != {'R0','R1'}:
        return 'Unclear which tool supported this wrist and which tested retention.'
    j = int(report['opposite'][1])
    if np.array_equal(positions[a][j],positions[b][j]):
        return 'No observed travel of the specified opposite jaw.'


def _alerts(packet):
    cue = str(packet.get('event','')).lower()
    return {word for word in ('retention evidence changed','retention evidence occluded',
            'grip loss','no longer brackets','peel','slip','support lost','contradict') if word in cue}


def _bracket(section, limb):
    """Check for a measured split behind the fingers along the sloping arm.

    A 30-degree approach gap ceases to describe the normal after a scoop.
    Use only paired lips from one slice. A nearby slice needs both robots.
    """
    if not section or limb is None:
        return False
    arm = limb[1] - limb[0]
    reach = np.linalg.norm(arm) * 1000.
    if not np.isfinite(reach) or not reach:
        return False
    dy, dz = np.linalg.norm(arm[:2])*1000/reach, arm[2]*1000/reach
    pairs = []
    direct = section.get('at_tip20')
    if direct:
        pairs.append([p[1:] for p in direct['lips_minus_tip_W']])
    pairs.extend(((y,z), (y2,z2)) for dx,y,z,y2,z2,dual in section.get('nearby20',[])
                 if abs(dx)==20 and dual)
    for pair in pairs:
        along = [-y*dy + z*dz for y,z in pair]
        normal = [y*dz + z*dy for y,z in pair]
        if min(along)>0 and max(along)>=reach and min(normal)<0<max(normal):
            return True
    return False


def _corroboration(side, packet, brackets, earliest):
    if packet.get('multi_view_evidence',{}).get(side):
        return 'forearm depth'
    for tick, sides in reversed(brackets):
        if tick >= earliest and side in sides:
            return f'arm-axis split at {tick}'
    # Secondary path for a hand already engulfed or an obscured fingertip.
    wearer = (packet.get('actual') or {}).get('wearer') or {}
    surface = (wearer.get('hand_surfaces') or {}).get(side) or {}
    center = surface.get('center') or {}
    top, bottom = center.get('above'), center.get('below')
    if (top and bottom and not center.get('bridge') and top[2] and bottom[2]
            and min(top[0],bottom[0])>0 and max(top[0],bottom[0]) >= surface['wrist_at']):
        return 'central upper and lower wrist patches'
    # A close camera can lose the center ray when the hand is inside.
    # Calibrated patches may REFER a case for two-view verification. One
    # distant patch, a bridge, ambiguous folds or a single view cannot.
    hand=(packet.get('wrist_transition') or {}).get(side) or {}
    wrist=hand.get('wrist_mm')
    if wrist and not center.get('bridge'):
        bands=[[p for p in hand.get(k,[]) if p.get('central') and p.get('near')]
               for k in ('upper','lower')]
        if all(len(b)==1 for b in bands):
            u,l=(b[0] for b in bands)
            if (min(u['along_mm'],l['along_mm'])>=wrist and u['normal_mm']>0>l['normal_mm']
                    and u['cameras'] and l['cameras'] and len(set(u['cameras']+l['cameras']))>=2):
                return 'calibrated forearm patches for visual review'


class Verifier:
    def __init__(self, folder, *, paired=False):
        self.folder = Path(folder)
        self.enabled = c.LANE == 'A' or (paired and c.LANE == 'B')
        self.depth = {}
        self.confirmed = {}
        self.last = {}
        self.cache = {}
        self.previews = {}
        self.tools = {}
        self.screened = {}
        self.unresolved_tests = {}
        self.since = {}
        self.prev = {}
        self.arm = ae.Evidence()
        self.grip_change = None
        self.grip = None
        # Match the operator camera ring. Storage and image budgets are not support criteria.
        self.frames = deque(maxlen=80)
        self.boundaries = deque(maxlen=16)
        self.limbs = self.sections = None
        self.brackets = deque(maxlen=self.frames.maxlen)

    def observe(self, i, obs, jaws, stage):
        if not self.enabled:
            return
        pos = np.array(jaws, dtype=float, copy=True)
        closed = np.asarray(obs.get('gripper_close_command',[]),dtype=bool).ravel().tolist()
        if self.frames and self.frames[-1][0] == i:
            return
        if self.frames and i != self.frames[-1][0]+1:
            self.frames.clear()
            self.screened.clear()
            self.unresolved_tests.clear()
            self.brackets.clear()
            self.confirmed.clear()
            self.tools.clear()
            self.boundaries.clear()
            self.since.clear()
            self.last.clear()
            self.depth.clear()
            self.prev.clear()
            self.grip = self.grip_change = None
            self.arm = ae.Evidence()
        self.arm.observe(i,obs)
        if self.grip is not None and self.grip != closed:
            self.grip_change = i
        self.grip = closed
        sides = set()
        if self.limbs is not None and self.sections:
            for j, side in enumerate(('right','left')):
                if _bracket(self.sections.get(side),self.limbs[j]):
                    sides.add(side)
        self.brackets.append((i,sides))
        self.frames.append((i,pos,np.array(obs['rgb'],copy=True)))
        self.cache.clear()
        self.previews.clear()

    def packet(self):
        return dict(confirmed=dict(self.confirmed), last=dict(self.last),
                    rule='Only independently confirmed views may anchor support. '
                         'If uncertain report unknown or enveloped. Protect plausible progress.')

    def _frames(self, side, packet):
        # Preserve action boundaries and the end of each jaw's clearest motion for settling.
        rows = [r for r in self.frames if r[0] >= self.since.get(side,0)]
        if len(rows) <= 16:
            return rows
        ticks = [r[0] for r in rows]
        chosen = {ticks[0],ticks[-1],ticks[-2]}
        velocity = np.linalg.norm(np.diff([r[1] for r in rows],axis=0),axis=2)
        for v in velocity.T:
            k = int(np.argmax(v))
            end = int(np.argmax(v[:-1]-v[1:]))+1
            chosen.update((ticks[k],ticks[k+1],ticks[end]))
        refs = [*reversed(self.boundaries),*reversed(packet.get('image_steps',[]))]
        for k in refs:
            if len(chosen) >= 16:
                break
            if k in ticks:
                chosen.add(k)
        while len(chosen)<16:
            chosen.add(max(ticks,key=lambda k:min(abs(k-x) for x in chosen)))
        return [r for r in rows if r[0] in chosen]

    def preview(self,i,side,packet):
        # One independent report per side per observation. The control
        # proposal must still match it and pass all normal validation.
        if side not in self.previews:
            self.previews[side]=self._review(i,side,packet)
        return self.previews[side]

    def _review(self,i,side,packet):
        rows = self._frames(side,packet)
        if len(rows)<3 or rows[-1][0] != i:
            return 'Fresh evidence of wrap, motion and settling is incomplete.',None
        geometry = _corroboration(side, packet, self.brackets,
                                  max(rows[0][0], self.grip_change or 0))
        if not geometry:
            return ('No measured split behind the fingers or upper and lower wrist patches. '
                    'Occlusion is possible. Protect candidate support and regain a clear view.'),None
        positions = {t:(p-rows[0][1])*1000 for t,p,_ in rows}
        if not all(np.isfinite(p).all() for p in positions.values()) or not any(
                np.any(p) for t,p in positions.items() if t<i):
            return 'No measured jaw movement before a later settling observation.',None
        folder = self.folder/'single-support'/f'{i:07d}-{side}'
        folder.mkdir(parents=True,exist_ok=True)
        images = [c.photo(folder/f'{t}.png',rgb) for t,_,rgb in rows]
        view = dict(side=side,now=i,frames=[dict(at=t,R0_R1_mm=p.tolist()) for t,p in positions.items()])
        rule=RULES
        if packet.get('wrap_context'):
            rule+='\nUse lost only when the anatomical wrist is directly visible outside the displaced bottom hem. Identify the view and exposure. Use unverified for occlusion or missing evidence.\n'
        prompt = rule+'\nSINGLE_WRIST_INPUT\n'+c.compact(view)
        report = c.ask(folder,'ultra',prompt,SCHEMA,images,'consult')
        error = _validate(i,side,positions,report)
        if not error and not _corroboration(side, packet, self.brackets,report['before']):
            error = 'No independent geometric evidence during the pictured retention test.'
        c.write(folder/'audit.json',dict(**view,images={f.name:c.sha(f) for f in images},
                accepted=c.read(folder/'accepted.json',{}),report=report,geometry=geometry,confirmed=not error))
        return error,report

    def _challenge(self,side,d,packet):
        # A protected stop never carries an old wrist confirmation across the
        # interrupted transfer, even when depth returns in the closing frames.
        if (packet.get('last_translation') or {}).get('transfer_stop'):return True
        at = self.confirmed[side]
        if self.grip_change is not None and self.grip_change>at:
            return True
        if self.depth.get(side) and not packet.get('multi_view_evidence',{}).get(side):
            return True
        if (d.get('effect')=='slipped' or d.get('effect')=='uncertain' and self.prev.get('effect')!='uncertain'
                or d.get('restore_action') in ('different','failed') and
                self.prev.get('restore_action')!=d.get('restore_action')):
            return True
        if any(d.get(s+'_state')=='lost' and self.prev.get(s)!='lost' for s in SIDES):
            return True
        # Persistent occlusion alone must not create a new consultation at each tick.
        if _alerts(packet) - self.prev.get('alerts',set()):
            return True
        changes = [r for r in packet.get('memory',{}).get('changes',[])
                   if r.get('side')==side]
        return any(r['at']>at and (r.get('was')=='straddle' and r.get('now') in ('above','below')
                   or j and changes[j-1].get('depth') and not r.get('depth'))
                   for j,r in enumerate(changes))

    def check(self,i,d,packet,shots):
        """Last proposal guard. Reuse a verdict only at this observation or while unchallenged."""
        if not self.enabled:
            return
        # Deliberately exclude operator descriptions, restored shots and inherited references.
        states = {s:d.get(s+'_state','unknown') for s in SIDES}
        proposed = {s for s in SIDES if states[s]=='held'}
        if d.get('bilateral_now') and len(proposed)!=2:
            return 'Bilateral support requires two independently verified wrists.'
        accepted = {}
        arm=bool(d.get('arms_bearing'))
        pending=(packet.get('restore_from') and not packet.get('memory',{}).get('restore_checked'))
        restored=d.get('restore_action')=='worked' and d.get('restore_grips')=='arms_retained'
        if restored:
            if proposed or arm or not (packet.get('restore_test') or {}).get('fresh_forearms'):
                return 'Recheck the restored arms again after the physical test. No inherited support.'
        if arm:
            if (pending or self.arm.origin is None or not ae.claim(d)
                    or d.get('stage') not in ('wrists',*ae.STAGES)):
                return 'Need a prior paired origin and a new settled load check on both arms.'
            reason,r=self.arm.review(self,i,self.arm.origin)
            if reason:return reason+' Protect it without a held claim or branch.'
            issue=ae.phase(d,r)
            if issue:return issue
            from . import front_feed
            issue=front_feed.independent_error(d,packet,r,self.grip)
            if issue:return issue
            if self.arm.upper:
                issue=ae.exchange_error(d,r,self.grip)
                if issue:return issue
            self.arm.accept_preview(self,i)
            # Mere upper coupling does not establish elbow progress.
            lift=(packet.get('upper_test') or {}).get('paired_lift') or {}
            moved=(not packet.get('wrap_context') or lift.get('phase')=='retained_feed'
                   or r.get('panel')=='linked' and r.get('panel_evidence','').strip()
                   or r.get('distinct_cuffs') and r.get('cuff_evidence','').strip())
            if self.arm.upper and ((moved and ae.completed(d,r,self.grip)) or
                                   front_feed.transition(d,packet,r,self.grip)):
                self.arm.advanced=True
            for side in SIDES:
                rec=dict(at=i,side=side,verdict='confirmed',reason=r['reason'],basis='forearms',folder=f'{i:07d}-forearms')
                c.add(self.folder/'single-support.jsonl',rec)
                self.last[side]=rec
                accepted[side]=i
            self.arm.transferred=True
        elif proposed and (self.arm.transferred or (packet.get('restore_test') or {}).get('arm_probe')):
            return 'Recheck independent arm support first. Do not reuse closed-jaw evidence.'
        for side in SIDES:
            if arm or side not in proposed:
                continue
            if side in self.confirmed and not self._challenge(side,d,packet) and side not in self.cache and side not in self.previews:
                accepted[side] = self.confirmed[side]
                continue
            if side not in self.cache:
                error,report = self.preview(i,side,packet)
                self.cache[side] = error
                record = dict(at=i,side=side,verdict='unverified' if error else 'confirmed',
                              reason=error or report['reason'])
                if report:
                    record['folder']=f'{i:07d}-{side}'
                    if report['verdict']=='lost':
                        record['verdict']='lost'
                        self.since[side]=i
                c.add(self.folder/'single-support.jsonl',record)
                self.last[side]=record
            if self.cache[side]:
                self.confirmed.pop(side,None)
                return (f'{side} support not verified. {self.cache[side]} '
                        'Do not claim held or bilateral at this observation. Reassess the fold, '
                        'preserve possible support and choose a safe test or recovery.')
            accepted[side] = i
        if not arm and d.get('bilateral_now'):
            tools=[self.previews[s][1]['supporting'] if s in self.previews else self.tools.get(s) for s in SIDES]
            if set(tools)!={'R0','R1'}:
                return 'Conflicting tool identities across both retention tests. Recheck which tool supports each side.'
            if not pending and self.arm.origin is None:self.arm.origin=i
        if restored:
            self.arm.origin=packet['restore_test']['pending']['at']
            self.arm.transferred=True
            if self.arm.rear:
                # Save a local visual baseline only. No held claim or inherited
                # opening permission, even when the probe was independently accepted.
                self.arm.remember(self,'restored')
                self.arm.screened_motion=i
        if d.get('effect')=='slipped' or 'lost' in states.values():
            # Never use a retention test preceding a loss.
            self.arm.origin=i if self.arm.transferred else None
            self.arm.clear_route()
        self.tools={} if arm else {s:self.previews[s][1]['supporting'] if s in self.previews else self.tools.get(s) for s in accepted}
        for side in SIDES:
            if states[side]=='lost' or (side in self.confirmed and side not in proposed):
                self.since[side]=i
                if self.last.get(side,{}).get('verdict')=='confirmed':
                    revoked = dict(at=i,side=side,verdict='revoked',reason='Operator now reports '+states[side])
                    c.add(self.folder/'single-support.jsonl',revoked)
                    self.last[side]=revoked
        self.confirmed=accepted
        self.prev=dict(states,effect=d.get('effect'),restore_action=d.get('restore_action'),alerts=_alerts(packet))
        self.depth={s:bool(packet.get('multi_view_evidence',{}).get(s)) for s in SIDES}
        self.boundaries.append(i)
