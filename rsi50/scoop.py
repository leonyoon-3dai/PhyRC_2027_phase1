"""B plan 03. Judge the entrance along the approach and retain each hand independently."""
import os
from . import direction, entry05

def enabled():
    return os.environ.get('PHYRC_LANE')=='B' and os.environ.get('PHYRC_B_PLAN')=='03'

def adaptive():
    return enabled() or direction.enabled() or entry05.enabled()

ROUTE="""B plan 03. Use the live geometry rather than replaying commands. The superseded B early face-in turn
left a narrow folded hem. Treat historical intent as context only. A restored carry checkpoint has NO
helper. If restored before the turn, recheck same hem corners, V orientation, table clearance and both
jaws. Start with a short productive free-space carry probe that preserves supported span, then verify
that BOTH corners and their attached blue fabric follow. If coherent, use coordinated longer moves in
clear space. Carry and rotate the shirt with nearly parallel bases in free space towards the wearer,
compensating jaw swing. Preserve corner order. Leave room for the bases and masts. Spread the BASES
by pivoting inward around the held corners after turning. Avoid tightening the hem. Seek a clear view
and independent tool motion, not a prescribed angle. Avoid opposing extreme rolls. If already at the
hands or farther, work from that actual pose. Do not repeat transport.
B's distinguishing motion: asymmetric underhand entry. Choose the accessible hand. Prefer wearer left
if equivalent. Identify which jaw actually controls that side. Shift the opening laterally to that hand.
The leading tool goes lower, making a scoop. Use differential pitch and height and let the opposite tool
feed slack and support the upper fabric. Keep both grips. Move the LOWER edge below the tip while
maintaining upper fabric above. Advance the underside along the hand, then sweep upward gently around
the wrist. Never drive a closed fold into the hand. Save the usable mouth, the first retained wrist and
each later useful state. Keep the first wrist while bringing the bottom edge under the other fingers.
Two yellow borders both high, another section inboard or only a larger vertical split do not demonstrate
an opening. Check signed clearance along the actual approach, coverage across neighboring slices,
forward distance and the same blue fabric in multiple views. A 30-degree reading is a diagnostic, not
a target. A gap far in front is still pre-contact. Name counterevidence explicitly. Never infer insertion
from an occluded view. If signal drops transiently in free space while motion is coherent, use neighboring
evidence. Recheck on contact, slip, changed layers or threatened support. No time/count cutoffs.
If the same fold persists despite verified motion, change the cause (feed direction, entry side,
asymmetric lift or an earlier carry) instead of reversing the last tweak in a loop. Retain productive
settling. Request Ultra at a strategy change, inability to verify, persistent same fold or slip. Max
owns each physical command. Continue downstream until complete dressing when possible.
"""
REVIEW="""Assess actual parallel turn, base spread and underhand scoop separately. Distinguish same-side
jaws and actual lip coverage from a height difference. The old early turn and the folded 50.05/51.05s
positions from B002 and descendants B003/004 are counterexamples, not the default recovery. Reuse the
most useful verified local checkpoint before the failed mechanism. For an unusable B002 28.25s restore
use its earlier lift checkpoint 2@433 if appropriate or reset. Avoid another identical restoration with
no relevant change. Prefer late transport for this line. Explore a different free-form strategy if the
evidence warrants it. Transfer a successful practice policy to a normal reset to collect a demonstration.
"""
def openings(actual):
    """Only summarize measurements at the anatomical tips. Missing sections stay unknown."""
    wearer=actual.get('wearer') or {}
    sections=wearer.get('tip_sections') or {}
    result={}
    for hand,sec in sections.items():
        direct=sec.get('at_tip20') if sec else None
        if not direct:continue
        lips=direct['lips_minus_tip_W']
        low,high=sorted(float(p[2]) for p in lips)
        signed=float(direct['signed_gap_30deg'])
        result[hand]=dict(low_mm=low,high_mm=high,ahead_mm=[float(p[1]) for p in lips],
            signed_mm=signed,dual_view=bool(direct['two_robot_fraction']),
            above=low>0,below=high<0,aligned=low<0<high and signed>0)
    return result

def assessment(previous,current):
    before=openings(previous or {})
    after=openings(current)
    caution=[]
    for side,cur in after.items():
        prev=before.get(side)
        if not prev:continue
        increased=cur['high_mm']-cur['low_mm']>prev['high_mm']-prev['low_mm']
        if increased and cur['signed_mm']<prev['signed_mm'] and not cur['aligned']:
            caution.append(side)
    return dict(prior=before,current=after,wider_but_worse_direction=caution)

def new_strategy_needed(d,info,previous):
    """A local failed probe may be handled by Max. Escalate on structural failure."""
    if d['request_review'] or d['effect'] in ('slipped','blocked'):return True
    if d['effect']!='ineffective':return False
    if d['restore_action'] in ('different','failed') or info['wider_but_worse_direction']:return True
    if not info['current']:return True
    for side,cur in info['current'].items():
        old=info['prior'].get(side)
        if old and old['aligned'] and not cur['aligned']:return True
        if old and ((cur['above'] and old['above']) or (cur['below'] and old['below'])):
            if cur['signed_mm']<=old['signed_mm']:return True
    return bool(previous and previous['effect'] in ('ineffective','blocked') and
                previous['stage']==d['stage'])
