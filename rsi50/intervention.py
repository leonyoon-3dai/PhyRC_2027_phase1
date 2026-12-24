"""Compare executed motion with cloth response at observation boundaries."""
import numpy as np
from .common import fields,BOOL,TEXT,add

RULE="""08 operator update, takes precedence over older lessons. Keep BOTH original hem grips.
After a clear low passage inspect for a reversible small upward test even before visible curl.
If safe, raise the low left corner toward and around the wrist, feeding the opposite corner
with it. No upward push against a blocked hand. Use the observed response to decide the main rise.
When left is held, preserve its enclosure while moving R0. Test bringing that grip UP toward
the left wrist while feeding across toward the right and adjusting fore/aft and roll as needed
to put the same lower lip under the right hand with R1. Check side mapping, not image left/right.
V9.26/28/29 showed large lateral and forward R0 follow and variable height, later a change
of roll. Those were observations, never targets. Watch whether R1 actually moved, the rim
followed and the left stayed enclosed. On recoil, reassess load and both grips before pulling.
A blocked, missed or ineffective response needs a different physical proposal or new evidence
that changes the premise, not merely a new magnitude. Review untried directions and coupling
in executed_motion, invent other options. Progress, settling and recovery remain available."""
DIRECT="""For direct contact use segments freely. On the live paired rise boundary only,
lift_probe=true with use_pickup_transport=true and empty segments asks for a short paired
lift only (about 6/8 mm nominal R0/R1), followed by a fresh review with the driver suspended
during the probe. Set under_clear=true and give clearance_views identifying the underside,
both grips and clearance across views first. You can choose manual coordinated commands
instead, including on a restored branch. For a manual initial lift before wrap, use lift_probe
with under_clear and clearance_views and one small rising segment, then reobserve. Use
wrap_started and wrap_evidence for a continuing curl. If reshaping, recovering, lifting clear
of a threat or changing stage explain the different purpose in changed_premise.
On a prior ineffective mechanism, changed_premise describes specific new evidence if retrying,
otherwise leave empty. Explain the new physical test and what would disprove it."""
RIGHT="""S02 RIGHT supervision. A test signal is NOT permission. On first transfer allow the
grips to settle with use_pickup_transport=true, empty segments, settle_steps>0 and left_state
unconfirmed. This parks the controller without advancing the right approach. Reinspect live
views. Renew the hold if useful. Only after actual opposite-jaw motion AND settling, document
which two views show retained left enclosure in retained_views, motion in motion_and_settling,
mark left_state=held, settle_steps=0 and delegate with empty segments for the live RIGHT
controller. Reassess at changes. Never continue on a slip or questionable retention. Manual
takeover with false and direct commands is available throughout; it ends delegation."""
LANE_NOTE={
 'A':'A006 6@140 was a potential low entry, not a verified wrap. If a late deep sweep failed, compare an earlier safe pocket for an upward initiation test. Check live grips before any lift.',
 'B':'B006 6@1400 was an early left retention report. If later progress is lost, consider testing support-side height, feed and roll from a verified local pocket. Recheck the support after restoring.',
 'C':'Prefer an independent early reset for S02 reproduction through RIGHT when there is no later gain to protect. Preserve a better branch for diagnosis. A restored pose never initializes S02.'
}
ERRORS={'blocked','slipped','ineffective'}
AXES=('forward','left','turn','lift','extend','yaw','pitch','roll','grip')

def schema(base,lift,right):
    extra={'changed_premise':TEXT}
    if lift:extra.update(lift_probe=BOOL,under_clear=BOOL,clearance_views=TEXT,
                         wrap_started=BOOL,wrap_evidence=TEXT)
    if right:extra.update(retained_views=TEXT,motion_and_settling=TEXT,
                         settle_steps=dict(type='integer',minimum=0,maximum=60))
    return fields(**dict(base['properties'],**extra))

def signature(rows):
    """Signed axes per arm. Magnitude and duration cannot fabricate novelty."""
    keys=set()
    for a in rows:
        for j,row in enumerate(a):
            for name,value in zip(AXES,row):
                if value:keys.add(f'R{j}.{name}'+('+' if value>0 else '-'))
    return sorted(keys)

def proposal(d):
    return signature(s['robots'] for s in d['segments'])

def lift_action():
    a=np.zeros((2,9),np.float32)
    a[:,3]=(.02,.025)
    return a

LIFT_STEPS=4 # Pulse duration only. It grants no support or automatic continuation.

def lift_error(d,paired,closed):
    if d['close_run']:return
    if d.get('lift_probe'):
        if not (closed and d['under_clear'] and d['clearance_views'].strip()):
            return 'Need both closures and current underside and clearance evidence for a probe.'
        if d['use_pickup_transport']:
            if not paired:return 'The paired pulse is unavailable. Use a short manual probe or change approach.'
        else:
            segments=d['segments']
            if len(segments)!=1:return 'Use one short lift segment before reviewing the response.'
            s=segments[0]
            heights=np.asarray(s['robots'])[:,3]*77*s['steps']
            if not (0<max(heights)<=8.01):
                return 'Use a small upward pulse (nominal lift travel up to 8 mm) and reobserve.'
    elif (not d['use_pickup_transport'] and d.get('stage') in ('enter','wrists') and
          d.get('left_state') not in ('held','lost') and 'R0.lift+' in proposal(d)
          and not (d.get('wrap_started') and d['wrap_evidence'].strip()) and not d['changed_premise'].strip()):
        return 'Use a small initial probe, verify actual curl for continuation or explain a distinct recovery purpose.'

def right_error(d,first):
    if d['close_run'] or not d['use_pickup_transport']:return
    if d['effect']=='slipped' or 'lost' in (d['left_state'],d['right_state']):
        return 'Loss detected. Take direct control and protect the retained side.'
    if d.get('bilateral_now') or d['right_state']=='held':
        return 'Reassess bilateral retention under direct control before moving further.'
    if d['settle_steps']:
        if d['left_state']=='held':return 'While awaiting confirmation mark left unconfirmed.'
        return
    if (first or d['left_state']!='held' or not d['retained_views'].strip() or
            not d['motion_and_settling'].strip()):
        return 'Settle without advancing or take direct control. RIGHT needs independent retention after actual motion and settling.'

def displacement(before,now):
    if not before:return {}
    out={}
    prev=before.get('wearer') or {}
    cur=now.get('wearer') or {}
    if prev.get('source')==cur.get('source')=='reset':
        out['jaws_W_mm']=(np.array(cur['jaw_W'])-prev['jaw_W']).round(2).tolist()
    for k in ('wrist_yaw_pitch_roll_deg','lift','arm_extension'):
        if k in now and k in before:out[k]=(np.array(now[k])-before[k]).round(2).tolist()
    return out

def geometry(now):
    w=now.get('wearer') or {}
    if w.get('source')!='reset' or 'wrists_right_left_W' not in w:return {}
    jaw=np.asarray(w['jaw_W'])
    delta=np.asarray(w['wrists_right_left_W'])[::-1]-jaw
    return dict(wrist_minus_jaw_W_mm=delta.round(1).tolist(),
        reference='R0 to left, R1 to right, confirm mapping. Preserve clearance. Never target the body.',
        span_mm=round(float(np.linalg.norm(jaw[1]-jaw[0])),1))

class Ledger:
    """Record post-guard commands only. A command is distinct from an achieved motion."""
    def __init__(self,folder):
        self.path=folder/'interventions.jsonl'
        self.sent=set()
        self.together=False
        self.rejected=[]
        self.seen={}
        self.previous=None
        self.responses=[]

    def push(self,a,reason):
        if reason:self.rejected.append(reason)
        self.sent.update(signature([a]))
        if np.any(a[0,:8]) and np.any(a[1,:8]):self.together=True

    def packet(self,scope,prior,data):
        same=bool(self.previous and self.previous[0]==scope)
        observed=self.seen.get(scope,set())|(self.sent if same else set())
        options=['R0.lift+','R1.lift+','R0.roll+','R0.roll-','R0.pitch+','R0.pitch-','joint motion']
        return dict(last_sent=sorted(self.sent),same_scope=same,simultaneous=self.together,
            blocked=self.rejected[-1:],actual=displacement(prior,data),geometry=geometry(data),
            not_commanded_here=[k for k in options if k not in observed and (k!='joint motion' or not (same and self.together))],
            recent=[r for r in self.responses if r['scope']==scope][-3:])

    def repeat(self,d,packet):
        if (d['close_run'] or d['effect'] not in ERRORS or d['changed_premise'].strip()):return False
        if d['use_pickup_transport'] and not d.get('lift_probe'):return False
        axes=signature([lift_action()]) if d['use_pickup_transport'] else proposal(d)
        if not axes:return False
        return ((packet['same_scope'] and axes==packet['last_sent']) or any(r['sent']==axes and r['effect'] in ERRORS
            for r in packet['recent']))

    def record(self,i,d,scope,packet):
        if self.previous:
            old,at=self.previous
            row=dict(at=at,until=i,stage=old[0],support=old[1],sent=packet['last_sent'],
                simultaneous=self.together,actual=packet['actual'],blocked=packet['blocked'],
                effect=d['effect'],observed=d['observed'],new_premise=d['changed_premise'])
            add(self.path,row)
            used=self.seen.setdefault(old,set())
            used.update(self.sent)
            if self.together:used.add('joint motion')
            self.responses.append(dict(sent=row['sent'],effect=row['effect'],scope=old))
        self.previous=scope,i
        self.sent.clear()
        self.together=False
        self.rejected.clear()

FEED="""An optional coordinated contact tool is available. r0_feed_W_mm_roll_deg=[right,
away,up,roll_deg] requests total R0 translation in wearer W and relative roll over ONE segment
while executing R1 from that segment. For this tool supply an all-zero R0 row and normal R1
commands, both grips closed, left_state=held with fresh retention evidence, use_pickup_transport=false.
Start with gentle feed up toward the left wrist and sideways with R1 if the far lip lags.
The tool maps XY to the local base axes at this boundary, Z to lift and roll to the wrist.
Roll can displace the grip. Recheck actual displacement, clearance, slack and retention before
another stroke. Supply [0,0,0,0] to use normal direct commands, assess a restore or close."""

def feed_schema(base):
    return fields(**base['properties'],r0_feed_W_mm_roll_deg=dict(type='array',minItems=4,maxItems=4,
                  items=dict(type='number')))

def feed(d,data,closed):
    """Transform an explicitly selected simultaneous stroke. Keep the raw Max receipt intact."""
    v=d.get('r0_feed_W_mm_roll_deg')
    if not v or not any(v) or d['close_run']:return d['segments']
    if (not closed or d['use_pickup_transport'] or d['left_state']!='held' or d['effect']=='slipped'
        or len(d['segments'])!=1 or any(d['segments'][0]['robots'][0])):
        raise ValueError('Feed requires both grips, verified left retention and one segment with a blank R0 row.')
    w=data.get('wearer') or {}
    if w.get('source')!='reset' or 'base_yaw_W_deg' not in w:
        raise ValueError('No stable wearer reference for feed. Use normal direct control.')
    seg=d['segments'][0]
    seconds=seg['steps']/20
    angle=np.deg2rad(w['base_yaw_W_deg'][0])
    c,s=np.cos(angle),np.sin(angle)
    x,y,z,roll=v
    command=np.array([(c*x+s*y)/616,(-s*x+c*y)/616,0,z/1540,0,0,0,np.deg2rad(roll)/5.5,0])/seconds
    if not np.isfinite(command).all() or max(abs(command))>1 or np.linalg.norm(v[:3])/seconds>160:
        raise ValueError('Lower feed velocity for contact. Recheck joint travel and clearance.')
    return [dict(steps=seg['steps'],robots=[command.tolist(),seg['robots'][1]])]
