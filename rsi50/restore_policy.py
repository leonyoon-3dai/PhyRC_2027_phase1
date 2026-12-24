"""Separate physical restoration, local recovery, wrist evidence and task progress."""
from pathlib import Path
import numpy as np
from .common import TEXT, fields, enum, add, write, read, lines
from .restore_check import RestoreCheck

RULES="""
Compare the saved parent, first fresh scene after neutral settling, previous intervention
and NOW. A saved wrist is not inherited. A colored surface can overhang a closed fold:
trace the actual outer boundary above and below the hand, not arbitrary blue/yellow
patches. Preserve any plausible wrap. Judge each criterion separately.
restore_grips: both_follow only for actual jaw motion with continuous cloth response and
both corners retained. The stationary grip must remain secure. At first use untested.
opening_match compares actual access to the saved scene (comparable, changed, hidden,
lost or not_applicable for a pre-contact stage). Mark changed if the edge turned or
coverage shifted even when the grips still work. Describe both in opening_evidence.
restore_action refers ONLY to the last issued physical probe. untried until tested.
worked requires visibly coupled fabric, actual grip-point motion and a coherent usable
opening or local geometry. Wrist retention and task advancement are independent tests.
Never call jaw travel or newly recovered grip alone an advanced garment milestone.
If the opening changed, preserve that mismatch. You may explicitly establish a new_local
baseline at a different usable opening with its own successful diagnostic probe. This
cannot validate the original state. Give the observed geometry, not a future aim.
Use restore_basis=pending unless worked. If the first scene differed, do not erase it.
Write probe_goal for the NEXT diagnostic movement, distinct from the full dressing goal.
Keep diagnostic motion observable. Inspect one movement (optional neutral settling) before stacking new moves.
Preserve an effective movement and wait if the cloth is settling. If occluded refine
the view, protect, or take a discriminating action. If no useful local test remains,
branch to a demonstrably different earlier configuration. New tests are unrestricted.
Any advice from a failed restore is a diagnostic hypothesis only.
"""
EXTRA=dict(restore_grips=enum(['untested','both_follow','partial','lost','unclear']),
           opening_match=enum(['comparable','changed','hidden','lost','not_applicable']),
           opening_evidence=TEXT,restore_basis=enum(['pending','original','new_local']),
           probe_goal=TEXT)


def moving(segments):
    return any(any(any(r[:8]) for r in s['robots']) for s in segments)


def multiple_moves(segments):
    # A neutral tail lets the fabric settle and is part of the same observation.
    active=(s for s in segments if any(any(row) for row in s['robots']))
    return next(active,None) is not None and next(active,None) is not None


def error(d,p):
    """No motion or state is committed here, including on operator retries."""
    if not p or p.get('verified'):return
    outcome=d['restore_action']
    if not d['opening_evidence'].strip() or not d['restore_check'].strip():
        return 'Describe observed layer access and both grip responses separately.'
    if outcome!='worked' and not d['close_run'] and multiple_moves(d.get('segments',[])):
        return 'Reobserve the physical response to the first segment before adding another movement.'
    if not d['close_run'] and not d['probe_goal'].strip():
        return 'Describe the next local physical test in probe_goal.'
    if outcome=='na':
        return 'This run started from a saved scene. State the restore result.'
    if d['restore_grips']=='arms_retained' and (outcome!='worked' or not p.get('arm_probe')):
        return 'Only use arms_retained on an independent open-arm probe.'
    if p['first_view'] and (outcome!='untried' or d['restore_grips']=='both_follow'):
        return 'No local probe before the first observation. Record the geometry before moving.'
    if (d['opening_match']=='not_applicable' and p.get('contact_stage')):
        return 'This is a hand approach. Report changed, hidden, lost or comparable access.'
    if outcome!='worked':
        if d['restore_basis']!='pending':return 'No restoration credit before a coupled physical probe.'
        return
    if p.get('arm_probe'):
        if not (p['pending'] and p['command_sent'] and p['jaw_motion'] and not p['closed']
                and p.get('fresh_forearms') and d['restore_grips']=='arms_retained'
                and d['effect']!='slipped' and d.get('opening_match') in ('comparable','changed')
                and not d.get('bilateral_now') and not d.get('arms_bearing')):
            return 'Reobserve unloaded forearms in both views after a fresh open-arm physical probe.'
    elif not (p['pending'] and p['command_sent'] and p['jaw_motion'] and p['closed']
            and d['restore_grips']=='both_follow' and d['effect']!='slipped'):
        return 'Require an executed probe, measured jaw travel, both grasps and visible cloth response before worked.'
    if d['opening_match'] in ('hidden','lost'):
        return 'Preserve the grip evidence. Passage or comparable layers are not yet visible.'
    if d['restore_basis']=='original':
        if p['prior_mismatch'] or d['opening_match']=='changed':
            return 'Preserve the mismatch. Test a new local baseline rather than inheriting a saved success.'
    elif d['restore_basis']=='new_local':
        if not p['pending'].get('local'):
            return 'Record the new opening first. Test its physical response with a fresh probe before new_local.'
    else:return 'Choose original or new_local only for a successful physical test.'


class RestorePolicy:
    def __init__(self,folder,source,initial):
        self.folder=Path(folder)
        self.tracker=RestoreCheck(folder,source,initial)
        self.arm_stage=source['stage'] in ('arms','grasp','sleeves','head','finish','wrists')
        self.contact=source['stage'] not in ('init','pickup','carry')
        self.first=self.last=self.pending=self.verified=None
        self.mismatch=None
        self.sent=False
        self.current=None

    def observe(self,i,actual,packet):
        result=self.tracker.observe(i,actual)
        packet['restore_comparison']=result if not self.verified else dict(
            guide=result['guide'],vs_previous=result['vs_previous'])
        if self.verified:
            packet['restore_test']=dict(verified=self.verified,prior_mismatch=self.mismatch)
            return
        axes=result['current']['axes']
        points=result['current']['jaws']
        self.current=(axes,points)
        moved=bool(self.pending and self.pending['axes']==axes and points is not None and
                   self.pending['jaws'] is not None and not np.array_equal(points,self.pending['jaws']))
        self.status=dict(first_view=i==0,first_observation=self.first,prior_mismatch=self.mismatch,
                         contact_stage=self.contact,pending=self.pending,previous_result=self.last,
                         command_sent=self.sent,jaw_motion=moved,closed=bool(np.all(packet['closed'])),
                         instructions=RULES)
        if self.arm_stage and not self.status['closed']:
            self.status.update(arm_probe=True,fresh_forearms=False)
        packet['restore_test']=self.status

    def schema(self,base):
        if self.verified:return base
        extra=EXTRA
        if self.status.get('arm_probe'):
            extra=dict(EXTRA,restore_grips=enum(['untested','partial','lost','unclear','arms_retained']))
        return fields(**base['properties'],**extra)

    def executed(self,action):
        if self.pending and not self.verified and np.any(np.asarray(action)[:,:8]):
            self.sent=True

    def record(self,i,d,support,segments):
        if self.verified:return
        s=self.status
        reject=error(d,s)
        if reject:raise ValueError(reject)
        observation=dict(at=i,grips=d['restore_grips'],opening=d['opening_match'],
                         geometry=d['opening_evidence'],physical_result=d['restore_action'],
                         observed=d['restore_check'],basis=d['restore_basis'])
        if self.first is None:self.first=observation
        if self.mismatch is None and (d['opening_match'] in ('changed','lost') or
              d['restore_action'] in ('different','failed') or d['restore_grips']=='lost'):
            self.mismatch=observation
        self.last=observation
        row=dict(**observation,probe=self.pending,submitted=self.sent,jaw_motion=s['jaw_motion'],
                 support=support,goal=d['goal_delta'],task_evidence=d['goal_evidence'])
        if d['restore_action']=='worked':
            self.verified=dict(**self.pending,observed_at=i,evidence=d['restore_check'],
                               basis=d['restore_basis'],baseline=d['restore_basis'],
                               original_mismatch=self.mismatch,opening=d['opening_match'])
            write(self.folder/'probe.json',self.verified)
        elif not d['close_run'] and (moving(segments) or d.get('use_pickup_transport')):
            self.pending=dict(at=i,intent=d['intent'],expect=d['probe_goal'],
                              axes=self.current[0],jaws=self.current[1],local=bool(self.mismatch))
            self.sent=False
            row['next_probe']=self.pending
        add(self.folder/'restore-tests.jsonl',row)


def validate(job,decisions,commands):
    """Tie the initial mismatch and successful recheck to accepted actions and observations."""
    trace=lines(job/'restore-tests.jsonl')
    comparisons=lines(job/'restore-comparison.jsonl')
    if (len(comparisons)==len(decisions)+1 and commands and commands[-1]['action'] is None and
            comparisons[-1]['current']['at']==commands[-1]['step']):
        comparisons=comparisons[:-1]
    if len(comparisons)!=len(decisions) or not trace:
        raise ValueError('Incomplete restore evidence')
    confirmed=None
    for i,d in enumerate(decisions):
        cur=comparisons[i]['current']
        if cur['at']!=d['at']:raise ValueError('Restore comparison order')
        if confirmed:continue
        if i>=len(trace):raise ValueError('Missing physical probe record')
        rec=trace[i]
        for key,name in [('at','at'),('restore_grips','grips'),('opening_match','opening'),
                         ('restore_basis','basis'),('restore_action','physical_result'),
                         ('opening_evidence','geometry'),('restore_check','observed'),('goal_delta','goal')]:
            if d[key]!=rec[name]:raise ValueError('Restore test mismatch')
        if d['restore_action']!='worked':continue
        p=read(job/'probe.json')
        origin=next((k for k in range(i) if decisions[k]['at']==p['at']),None)
        if origin is None:raise ValueError('No accepted restore probe')
        start=comparisons[origin]['current']
        sent=any(x['action'] is not None and any(any(a[:8]) for a in x['action'])
                 for x in commands[p['at']:d['at']])
        if rec['grips']=='arms_retained':
            from .arm_evidence import validate_restore
            validate_restore(job,p,d)
        elif rec['grips']!='both_follow':raise ValueError('Unsupported restore basis')
        if not (sent and rec['submitted'] and rec['jaw_motion'] and
                p['observed_at']==d['at'] and p['at']==rec['probe']['at'] and
                p['baseline']==d['restore_basis'] and p['evidence']==d['restore_check'] and
                p['expect']==decisions[origin]['probe_goal'] and p['jaws']==start['jaws'] and
                start['axes']==cur['axes'] and start['jaws']!=cur['jaws']):
            raise ValueError('Unverified physical restore response')
        confirmed=p
    if not confirmed and (job/'probe.json').exists():raise ValueError('Unexpected restore claim')
