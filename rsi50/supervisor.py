"""Per-lane evidence for Max and in-run Ultra. No scorer or simulator state."""
from collections import deque
from participant.score_first import policy, guide, tip_sections
from .common import *
from . import scoop

ADVICE=fields(retain=TEXT,conflict=TEXT,alternative=TEXT,expected=TEXT,abort_cue=TEXT,
              fallback=TEXT,change=enum(CHANGE))
BRIEF="""Supervise a CP3 development T-shirt dressing episode using only supplied public observations.
Give Max short, concrete English advice, no deliberation transcript. Images are ordered, last NOW,
overview left, R0/R1 wrist cameras top right and head cameras below. W mm positive wearer right,
away, up. Countercheck jaw displacement vs commanded direction and same cloth layer motion.
Treat the other lane as an unmatched example, never copy actions. Preserve both grips on the same
hem. Open locally at ONE hand, put lower border under fingertips and upper over, retain one wrist
as the opposite grip moves, then support the second. A closed fold, two yellow lines above fingers
or depth alone is insufficient. If stalled diagnose which mechanical link failed, propose a
materially different physically plausible correction with a falsifier, or name a better earlier
branch if the state cannot be recovered. No time/count budgets. No forced menu of actions.
Allow ongoing progress and settling. After bilateral retention, advance up forearms, then consider
central regrasp and guide two distinct sleeves, neck over head and front without losing support.
If executed_motion is present compare commands actually sent with displacement and rim response.
If stuck, inspect unused degrees of freedom. Distinguish an initiation lift from committed rise,
a slipping wrist from a moving support jaw, an unexecuted command from a failed cloth tactic.
Consider lifting and feeding the supporting corner together with the other grip. Inspect BOTH views.
Give fallback and stop cue for the proposed motion only. Max owns commands. No tools.
"""

def tip_state(section):
    direct=(section or {}).get('at_tip20')
    if not direct:return 'hidden'
    low,high=sorted(int(x[2]) for x in direct['lips_minus_tip_W'])
    return 'above' if low>0 else 'below' if high<0 else 'straddle'

def proximity(obs,jaw,limbs):
    if limbs is None:return {}
    right,left=limbs[:,0]
    if np.linalg.norm(jaw.mean(0)-(right+left)/2)>.48:return {}
    front=np.cross(left-right,guide.UP)
    length=np.linalg.norm(front)
    if not length:return {}
    sections=tip_sections.observe(obs,jaw,limbs,front/length) or {}
    return {name:tip_state(sections.get(name)) for name in ('left','right')}

def support_result(d,step):
    # Held is a current visual test, not a historic latch. Subsequent arm load
    # may replace wrist contact once the shirt is farther up both forearms.
    sides=[s for s in ('left','right') if d[s+'_state']=='held']
    if step and d['bilateral_now'] and len(sides)==2:
        return 'arms' if d['arms_bearing'] else 'both'
    if step and len(sides)==1:return sides[0]
    if d['effect']=='slipped' or any(d[s+'_state']=='lost' for s in ('left','right')):return 'lost'
    return 'check'

def peer_state():
    # Never import another environment's actions, checkpoints or inferred support.
    peers=[]
    for lane,other in directories(HOME).items():
        if lane==LANE:continue
        try:
            live=read(other/'now.json',{})
            if (not live or live.get('state') in ('stopped','fault','storage') or
                    (lane in ('A','B') and live.get('id',0)<2)):continue
            job=other/'runs'/f"{live['id']:06d}"
            if (job/'quarantine.json').exists() or (job/'error.json').exists():continue
            record=read(job/'progress.json',{})
            peers.append(dict(lane=lane,id=live['id'],unmatched=True,stage=live.get('stage'),
                              path=live.get('path'),progress=record))
        except (OSError,ValueError,TypeError,KeyError):
            continue
    return peers or None

def preconsult(history,stage):
    """An unresolved mechanical obstacle is already known before the next proposal."""
    if not history:return False
    prior=history[-1]
    return prior.get('stage')==stage and prior.get('effect') in ('ineffective','blocked','slipped')

class Evidence:
    def __init__(self,folder):
        self.folder=folder
        self.sides={}
        self.visible_bands={}
        self.plan03=scoop.adaptive()
        self.grip=None
        self.previous=None
        self.frames={}
        self.events=deque(maxlen=12)
        self.held=None
        self.last_good={}
        self.avoid={}
        self.advice=None
        self.consulted_near=False
        self.probe=None
        self.rechecked=False

    def observe(self,i,obs,jaw,limbs,status,prior,sections=None):
        sides=(proximity(obs,jaw,limbs) if sections is None else
               {name:tip_state(sections.get(name)) for name in ('left','right')} if sections else {})
        grip=[bool(policy.follows(obs,j)) for j in range(2)]
        alert=None
        self.depth_only=None
        old_sides=self.sides
        crossed=bool(sides and not self.sides)
        for side,now in sides.items():
            before=self.sides.get(side,'hidden')
            depth=bool(status.get(side))
            previous_visible=self.visible_bands.get(side)
            newly_split=now=='straddle' and (not self.plan03 or previous_visible!='straddle')
            if now!='hidden':self.visible_bands[side]=now
            if self.plan03 and self.visible_bands.get(side)=='straddle' and now=='hidden' and self.held in (side,'both'):
                alert='retention evidence occluded at '+side+' wrist; protect support'
            if now!=before or depth!=bool(prior.get(side)):
                event=dict(at=i,side=side,was=before,now=now,depth=depth)
                add(self.folder/'changes.jsonl',event)
                self.events.append(event)
                # Save the last occurrence for each side/change even if it
                # vanishes between two model decisions.
                if self.previous:
                    k,rgb=self.previous
                    self.frames[(side,now)]=(k,rgb,i,obs['rgb'])
                if self.held in (side,'both') and prior.get(side) and not depth:
                    alert='retention evidence changed at '+side+' wrist; recheck both'
                elif self.plan03 and previous_visible=='straddle' and now in ('above','below'):
                    alert='rim no longer brackets '+side+' tip; inspect fold or passage'
                elif not alert and (newly_split or (depth and not prior.get(side))):
                    alert='new opening or depth cue at '+side+'; check actual layers'
        if self.grip is not None:
            for j,seen in enumerate(grip):
                if self.grip[j] and not seen and obs['gripper_close_command'][j,0] and obs['fingertip_origin_distance'][j,0]<.047:
                    alert=f'possible grip loss R{j}; verify cloth and closure'
        if crossed and not self.consulted_near:alert='approaching fingertips; inspect prior to contact'
        # A lost depth indication alone may permit only neutral observations.
        # Any visible lip change or grip concern goes to immediate review.
        if (self.held=='both' and sides==old_sides and set(sides)=={'left','right'}
                and grip==self.grip==[True,True] and alert):
            changed=[s for s in sides if bool(prior.get(s))!=bool(status.get(s))]
            if len(changed)==1 and prior.get(changed[0]) and alert==(
                    'retention evidence changed at '+changed[0]+' wrist; recheck both'):
                self.depth_only=dict(side=changed[0],at=i,event=alert)
        self.sides,self.grip,self.previous=sides,grip,(i,obs['rgb'])
        return alert

    def packet(self):
        return dict(held_at_last_decision=self.held,near_cloth=self.grip,tip_bands=self.sides,
                    changes=list(self.events),useful=self.last_good,unsuccessful=list(self.avoid.values())[-8:],
                    latest_ultra=self.advice,restore_probe=self.probe,restore_checked=self.rechecked)

    def confirms_probe(self,i,d,actual):
        """Use fresh evidence for validation without mutating state on a rejected proposal."""
        return bool(self.probe is not None and i>self.probe['at'] and actual and d['restore_action']=='worked')

    def ready_for_feed(self,i,d,restoring,actual):
        return bool(i and (not restoring or self.rechecked or self.confirms_probe(i,d,actual)))

    def record(self,i,d,support,restoring,actual):
        previous=self.held
        self.held=support
        state=dict(at=i,stage=d['stage'],support=support,observed=d['observed'],effect=d['effect'],
                   protect=d['protect'],change=d['change'])
        if support in ('left','right','both','arms') and support!=previous:
            self.last_good[support]=state
        if d['effect'] in ('blocked','slipped','ineffective'):
            self.avoid[d['stage'],d['effect']]=state
        if restoring and not self.rechecked:
            if self.confirms_probe(i,d,actual):
                self.rechecked=True
                write(self.folder/'probe.json',dict(**self.probe,observed_at=i,evidence=d['restore_check']))
            elif not d['close_run'] and any(np.any(np.array(s['robots'])) for s in d['segments']):
                self.probe=dict(at=i,intent=d['intent'],expect=d['check'])
        self.frames.clear()
        write(self.folder/'progress.json',state)
