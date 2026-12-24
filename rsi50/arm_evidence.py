"""Fresh contact checks after wrist transfer. Only public observations enter the reviewer."""
from collections import deque
import numpy as np
from . import common as c, closed_trial

SIDES=('left','right')
STAGES=('arms','grasp','sleeves','head','finish')
VIEW=c.enum(['R0_wrist','R1_wrist','R0_head','R1_head','overview','unknown'])
SIDE=c.fields(view_a=VIEW,view_b=VIEW,evidence_a=c.TEXT,evidence_b=c.TEXT,
              past_fist=c.BOOL,continuous_wrap=c.BOOL,arm_retains=c.BOOL)
REPORT=c.fields(left=SIDE,right=SIDE,before=dict(type='integer'),moved=dict(type='integer'),
                tool=c.enum(['R0','R1','unknown']),event=c.enum(['unload','release','withdraw','unknown']),
                slack=c.TEXT,unloaded=c.BOOL,settled=c.BOOL,remaining_secure=c.BOOL,
                open_clear=c.BOOL,panel=c.enum(['unknown','located','linked']),panel_evidence=c.TEXT,
                distinct_cuffs=c.BOOL,cuff_evidence=c.TEXT,neck_and_shoulders=c.BOOL,
                neck_evidence=c.TEXT,reason=c.TEXT)
RULES="""Independent paired forearm review. Inspect only the synchronized mosaics in order.
Overview left, R0/R1 wrist cameras above R0/R1 heads. Identify anatomical sides from shoulders.
For EACH arm view A must show continuous material around that arm beyond the fist, view B
must independently substantiate the same enclosure. A sheet over a fist, raised yellow trim
without its blue panel, or a grip supporting a hanging fold is insufficient. Confirm retention
by the arms through actual reduced tension, a single opening or withdrawal, then settlement,
not through continuing robot pull. Identify a pictured before frame already seated on BOTH
arms and a later pictured moved frame showing the perturbation, before NOW. Check continuity
and recoil through NOW. Indicate which tool tested it. Ignore mechanical jitter. Closed denotes
command only. Require separated, disengaged pads on every open tool and secure, non-peeling
contact on each remaining grip. If no grip remains, remaining_secure means no unresolved snag.
Report slack evidence for both sides, not an estimate of force. Independently distinguish the
neck-adjacent central blue panel from sleeves and hem. linked requires actual co-motion on
contact. Confirm distinct cuffs only if each hand is visibly out of its own cuff. Confirm
neck_and_shoulders only for exposed head through actual neck with shoulders, upper arms and
front V correctly dressed. State missing evidence, false, unknown and -1 when unresolved.
Never infer support from travel or commands alone. Units mm in fixed world axes.
FOREARM_INPUT
"""
TOOL=c.enum(['R0','R1','unknown'])
UPPER_REPORT=c.fields(**REPORT['properties'],lower_free=TOOL,upper_ready=TOOL,
                      exchange_site=c.enum(['lower','outer_upper','unknown']),
                      R0_upper_linked=c.BOOL,R1_upper_linked=c.BOOL,exchange_evidence=c.TEXT)
UPPER_RULES="""Review one-tool exchange at the wrists. Past the fist means seated on the
wrist or farther up the arm. Elbow advance, sleeves and full forearm coverage are NOT
required. BOTH loops must stay connected around the wrists with a visible blue return
while one tool is unloaded and the other keeps a secure pinch. Reject slip, bridging,
unsettled motion, hidden or ambiguous support. lower_free identifies ONLY the actually
unloaded tool safe to remove NOW with no loss on either side. This field includes
the lower edge (exchange_site=lower) OR the upper hem OUTSIDE the wrist
(outer_upper), including either R1 or R0. A secure upper grip already between
the wrists is not an exchange candidate. Identify side and location. A closed
tool's upper_linked requires a visibly pinched point on the same continuous upper hem
with blue cloth co-motion under a test, not pad travel alone. upper_ready is ONLY an
open, disengaged tool straddling that same upper hem at a clear closing target
inward of the wrist,
never a cuff, neck or unrelated fold. For each identify the two views supporting the
layer and the opposite undisturbed continuous grip in exchange_evidence. Unknown if
uncertain. Open tool travel may also be a careful approach followed by settling.
""" + RULES
DEEP=dict(deep_left=c.BOOL,deep_right=c.BOOL,balanced=c.BOOL,deep_evidence=c.TEXT)
CENTER=dict(center_a=VIEW,center_b=VIEW,center_linked=c.BOOL,center_clear=c.BOOL,
            R0_anchor=c.BOOL,center_evidence=c.TEXT)
DEEP_RULES="""Separately report deep_left and deep_right. Require the actual connected blue body
carried well along that forearm toward the elbow and retained through settling. Use
stripes, folds and visible lower returns. Tool positions and covered hands alone are
insufficient. balanced means both deep, stable together without a visibly caught or
receding side. Give side-specific view evidence in deep_evidence. Unknown means false.
"""
CENTER_RULES="""This observation includes a possible R1 reposition on the existing upper hem.
The right-of-midline center target is on the LONG yellow upper lip with blue backing.
Do not mistake a neck, cuff, unsupported trim, or far-side fold for that point. Give
two different current views center_a,center_b showing this same target and backing.
Set center_linked only for that continuous blue-backed lip. center_clear requires a
distinct, reachable target with space for fingers, other tool, head and body. R0_anchor
requires the same secure, undisturbed left inside upper purchase. Give actual evidence
in center_evidence. Geometry is a candidate only. If unclear leave permissions unknown.
An additional eligible exchange site is inner_upper ONLY on R1, currently holding
another point farther right on that lip. Require R1_upper_linked, active R1-only
unloading, visible slack outside its pads, two retained arm loops, still secure R0,
settlement and a distinct clear central target. Only then lower_free=R1. Never free R0.
After actual R1 disengagement, report upper_ready=R1 only for open pads straddling the
specified current center from ABOVE in two views after a settled approach. After
closure distinguish actual fresh R1 capture and blue co-motion from contact alone.
"""


RETURN=c.enum(['visible','occluded','exposed','unknown'])
WORKING=dict(left_return=RETURN,right_return=RETURN,prior_wraps=c.BOOL,
             anchor_secure=c.BOOL,no_slip=c.BOOL,working_evidence=c.TEXT)
WORKING_RULES="""Separately assess routing continuity for this already seated pair with R1 open.
Inspect the overview and both wrist and both head views across the test. For prior_wraps,
check the earlier evidence including the first frame of this verified wrapped origin.
An already seated pair can persist into the first view with its undersides hidden.
Do not require a new sighting of the fists or two fresh underside views to track it.
anchor_secure requires the same stationary R0 purchase throughout. no_slip requires
no actual peeling, lost purchase, or receding arm loop in any of the five views.
For each side report visible for the seated return, occluded when the existing wrap
persists with hidden underside and no direct evidence of fist or wrist escape in ANY view,
exposed for actual exit or a departing loop and unknown for missing prior seating,
a different layer, conflicting evidence or unresolved slip. Mere absence of evidence
without prior coverage never suffices.
Describe the actual seating, any retreat, and occlusion in working_evidence. A hidden
underside alone need not prevent open_clear, settled or a visually verified upper_ready
on the new grip. For the latter still require a clear two-view backed target straddled
from above. Never infer continuous_wrap, arm_retains or unloaded from occlusion.
These routing observations confer no independent load or later transfer credit.
"""


def _schema(upper,deep,center,working=False):
    properties=dict((UPPER_REPORT if upper else REPORT)['properties'])
    if deep:properties.update(DEEP)
    if center:
        properties.update(CENTER)
        properties['exchange_site']=c.enum(['inner_upper','unknown'])
    if working:properties.update(WORKING)
    return c.fields(**properties)


DIRECT_RULES="""For a released R1, distinguish visible separation from independent arm load.
If the R1 pads have truly disengaged after opening, report event=release and the pictured
before and moved frames even if arm_retains or unloaded is unresolved. Judge both loops,
R0 and settlement separately. Unknown independent load remains false. During overhead
return the current two-view right_local yellow patch with blue backing can identify the
same lip without a continuous cross-wrist depth map. Check connectivity in both images,
actual open straddling, space and secure left anchor. Geometry alone never authorizes contact.
"""


LEFT_RESTORE="""R0 must keep the original left purchase fixed. R1 starts open above the arm.
An isolated high lateral R1 approach toward the wearer's left followed by settling
can test non-carriage. Check actual clearance, both returns and any recoil. This
restoration review grants no permission to pinch and no inherited load credit.
"""
LEFT_LIMIT={'A':0.0,'B':10.0}
LEFT_SITE={'A':'Choose a point LEFT of midline between R0 and midline. Both estimates must have wearer X < 0 mm.',
           'B':'Prefer a point LEFT of midline between R0 and midline. A distinct point near midline can also qualify if both estimates have wearer X < +10 mm.'}
LEFT_CENTER="""R0 is the fixed left anchor. R1 is the moving tool. Shift the target toward the left hand.
{site}
Apply these X bounds at closing only. After closing trace the captured blue-backed
edge through actual travel even if it leaves that range. R1 labels identify a tool.
Identify the long yellow upper lip with connected blue immediately behind it. Exclude the old
right bite, R0's own pinch, unsupported trim, neck, cuff and other folds. The two
center_target coordinates are candidates in wearer axes. Use two different current
views center_a,center_b to verify the same point. Explain the layer and clearance in
center_evidence. center_linked requires that continuous blue-backed lip. center_clear
requires space for the full pads and housing clear of R0, both arms and the head.
R0_anchor requires the original left grip secure and undisturbed. Do not free R0.
For open R1, upper_ready=R1 requires actual separation, an approach from above,
settlement and the same backed edge visibly between both pads at closing depth in
two views. An overhead projection alone is insufficient. After closure require pad
contraction and actual co-motion of this same blue panel under the R1 test before
reporting R1_upper_linked. Unknown or conflicting evidence grants no approval.
"""


def _rules(upper,deep,center,direct=False,working=False,left_lane=None):
    rules=UPPER_RULES if upper else RULES
    if center:
        # Do not send contradictory ordinary outside-only instructions.
        rules=rules[:rules.index('This field includes')]+rules[rules.index('A closed\ntool'): ]
        rules=(LEFT_CENTER.format(site=LEFT_SITE[left_lane]) if left_lane else CENTER_RULES)+rules
    direct_rules=DIRECT_RULES.replace('right_local yellow patch','specified yellow patch') if left_lane else DIRECT_RULES
    return (WORKING_RULES if working else '')+(direct_rules if direct else '')+(DEEP_RULES if deep else '')+rules


def mission(p):
    head=(p.get('lessons') or [None])[0]
    return (p.get('lane') in ('A','B') and isinstance(head,dict)
            and head.get('upper_mission')=='overhead-v28'
            and all(head.get(k) is True for k in ('left_priority','rear_entry','retain_wrap','post_wrap_only'))
            and bool(head.get('operator_update')))


def direct_mode(p):
    return (mission(p) and p['lessons'][0].get('direct_center') is True
            and p.get('wrist_mode','adaptive')=='adaptive')


def working_mode(p):
    return (p.get('lane')=='B' and direct_mode(p)
            and p['lessons'][0].get('working_support') is True)


def center_mode(p):
    return (mission(p) and (p['lane']=='B' or direct_mode(p))
            and (p.get('left_transfer') or {}).get('mode')=='center_exchange')


def left_regrip(p):
    return direct_mode(p) and p['lessons'][0].get('left_regrip') is True


def left_scope(goal,lane):
    limit=(goal or {}).get('left_limit_mm')
    return bool(goal and goal.get('left_regrip') is True and type(limit) in (float,int)
                and lane in LEFT_LIMIT and limit==LEFT_LIMIT[lane])


def left_patch(goal,lane,*,closing=False):
    """Bind the pinch site at closing. After contraction follow the moving material."""
    if not (left_scope(goal,lane) and goal.get('near_target') is True
            and len({k for k in goal.get('cameras') or [] if type(k) is int and 1<=k<=4})>=2):
        return False
    for field in ('target_W_mm','peer_W_mm'):
        xyz=goal.get(field)
        if not (isinstance(xyz,(list,tuple)) and len(xyz)==3 and
                all(type(x) in (int,float) and np.isfinite(x) for x in xyz)):return False
        if closing and not xyz[0]<LEFT_LIMIT[lane]:return False
    return not closing or all(goal.get(k) is True for k in (
        'clear_candidate','shift_target','shift_aligned','straddled','seated_ready'))


def center_error(r,goal,kind,*,lane=None):
    if (not r or not all(r.get(k) is True for k in ('center_linked','center_clear','R0_anchor'))
        or not (r.get('center_evidence') or '').strip()
        or r.get('center_a')==r.get('center_b')
        or any(r.get(k) not in VIEW['enum'] or r[k]=='unknown' for k in ('center_a','center_b'))):
        return 'Require independent two-view backed center, safe clearance and secure R0.'
    if (goal or {}).get('left_regrip') is True:
        if kind!='close' or not left_patch(goal,lane,closing=True):
            return 'Keep R0 fixed. Require a shifted two-view backed edge within left_limit_mm at pad depth.'
    if (not goal or not goal.get('clear_candidate') or len(set(goal.get('cameras') or []) & {1,2,3,4})<2
            or not goal.get('target_W_mm')):
        return 'No current distinct two-view central right target with assembly clearance.'
    if kind=='open' and (not goal.get('old_inner') or goal.get('near_target') or goal.get('anchor_motion')):
        return 'R1 needs a distinct old inside grip to exchange. Keep both closed.'
    if kind=='close' and not (goal.get('near_target') and goal.get('straddled')):
        return 'Do not close before R1 pads straddle this live right-of-midline point.'


EXCHANGE="""The pair previously proved is reason to test, never inherited permission.
No elbow milestone required. Preserve the other pinch. Test the lower grip first
or the outside upper grip if needed (lower_free includes outer_upper) by gently
giving slack with THAT jaw, then neutral until settled. Both wrist returns and blue
panel must remain connected. With independent confirmed lower_free and your own
agreement, declare current arms_bearing, load_test, settled_both and bilateral_now
with both held. Save and open only that jaw in isolation, then neutral. Inspect actual
separation and recoil. Leave the other jaw fixed. Move the free jaw clear, approach
the same upper hem inside the wrist with visible clearance, settle. With fresh upper_ready save and
close it alone. Verify pad contraction. Test the new pinch gently, settle and check
upper_linked. Only then consider exchanging the other lower grip by a new unload.
Never open both. If disputed, keep the other grip fixed, use wrists with no held or
load claim for a safe diagnostic, reveal a better view or branch. No repeated static
inspection. A confirmed review alone never grants a grip change."""

def switches(d,closed):
    return [(j,'close' if row[8]>.5 else 'open') for seg in d.get('segments',[])
            for j,row in enumerate(seg['robots']) if (row[8]>.5 and not closed[j])
            or (row[8]<-.5 and closed[j])]

def completed(d,r,closed):
    # Leave this local experiment after independent confirmation of a
    # completed transfer or a genuine later task. A stage name cannot suffice.
    return (d['stage'] in ('grasp','sleeves','head','finish') and all(closed)
            and not switches(d,closed) and (
                (r['R0_upper_linked'] and r['R1_upper_linked'] and r['lower_free']=='unknown')
                or (r['panel']=='linked' and r['panel_evidence'].strip())
                or (r['distinct_cuffs'] and r['cuff_evidence'].strip())))

def center_action(d,closed,r,goal,i,*,lane=None):
    actions=set(switches(d,closed))
    if not actions:return
    if len(actions)!=1 or not closed[0] or any(any(x['robots'][0]) for x in d['segments']):
        return 'Keep R0 closed and fixed. R1 changes alone.'
    j,kind=next(iter(actions))
    if (j!=1 or not goal or goal.get('at')!=i or any(d['segments'][-1]['robots'][1])
        or d['segments'][-1].get('steps',0)<=0 or d.get('lift_probe') or d.get('jaw_goal_W_mm')):
        return 'Only isolated R1 at a current center target. Include a separate neutral settling tail.'
    if kind=='open' and r.get('exchange_site')!='inner_upper':
        return 'No independently relieved inner R1.'
    return center_error(r,goal,kind,lane=lane)


def anchor_error(rows):
    if any(not all(x['closed']) or any(x['release']) or x['travel'][0]
           for t,x in rows.items() if t>min(rows)):
        return 'Need a separate R1-only unloading with R0 protected.'


def unclaimed(d):
    return (d.get('stage')=='wrists' and d.get('effect')!='slipped'
            and not any(d.get(k) for k in ('arms_bearing','settled_both','bilateral_now','load_test'))
            and all(d.get(k+'_state') not in ('held','lost') and d.get(k+'_wrap')!='outside' for k in SIDES))


def exchange_error(d,r,closed,*,working=False):
    actions=set(switches(d,closed))
    if not actions:return
    if working and (actions!={(1,'close')} or list(closed)!=[True,False] or
                    not unclaimed(d) or not (r or {}).get('working_support')):
        return 'Working coverage permits only isolated R1 recapture without a support claim.'
    if (len(actions)!=1 or not d.get('save') or not (working or claim(d)) or d.get('use_pickup_transport')
            or any(d.get('r0_feed_W_mm_roll_deg',[]))):
        return 'Require one isolated, saved and independently supported grip change.'
    j,kind=next(iter(actions))
    if (not closed[1-j] or any(any(row[:8]) or (row[8]>.5 if kind=='open' else row[8]<-.5)
            for seg in d['segments'] for row in seg['robots'])):
        return 'Keep the opposite grip closed. Change only one grip without motion.'
    if not r or not r.get('exchange_evidence','').strip():
        return 'No independent exchange evidence. Protect the grips.'
    tool=f'R{j}'
    if kind=='open':
        site=r.get('exchange_site')
        if site=='inner_upper':
            if (tool!='R1' or r.get('lower_free')!='R1' or r.get('event')!='unload'
                    or r.get('tool')!='R1' or not r.get('R1_upper_linked')
                    or not r.get('R0_anchor') or not r.get('center_clear') or not r.get('center_linked')):
                return 'Only independently unloaded R1 may leave the inside upper lip for center.'
            return
        if (r.get('lower_free')!=tool or r['event']!='unload' or r['tool']!=tool
                or site not in ('lower','outer_upper')
                or r[tool+'_upper_linked']!=(site=='outer_upper')):
            return 'Test the lower or outside upper grip first. Require fresh lower_free with compatible exchange_site.'
    elif (r.get('upper_ready')!=tool or not r['open_clear']
          or r['tool']!=tool or r['event']!='withdraw'):
        return 'Require visible separation and independent upper_ready at the new pinch point.'

GUIDE="""After paired wrist confirmation, keep BOTH pinches. When safely seated, test a
gentle reduction of span or ease axial tension with the opposite grip protected, then
settle. Prioritize this over another unchanged inspection. Check both returns, slack,
panel and recoil. Reduced jaw span is a reason for a review, never a load measurement.
forearm_preview is an independent observation. Only confirmed at THIS step can support a
claim, and only if you agree. If unresolved, preserve both grips, address the specific
obstruction or acquire a genuinely different view. Do not repeat an identical test. Claim
arms_bearing and both held, settled_both, bilateral_now, load_test together only when BOTH
arms visibly retain through the test. A separate fresh review checks physical support by
arms instead of two supporting tools. After opening, inspect separation and recoil. For
unresolved evidence stay at wrists with no held claim, use one clearance-safe manual
diagnostic then settle, or branch. Never release a second grip or advance on stale support.
Regrasp one tool at a time in isolation, save, verify actual closure, then investigate
contact by a small controlled probe. Use grasp for central investigation, sleeves after panel linkage,
head after two distinct cuff exits, finish only when neck, shoulders and upper arms are dressed."""
RESTORE="""This is a fresh open-arm diagnostic. Keep the grip configuration unchanged.
Use a small safe manual withdrawal of a free tool or ease tension with the remaining grip,
then settle. Never imply two closed grasps. Only after fresh_forearms confirmation use
restore_grips=arms_retained with worked. That observation grants no held or load claim.
Reconfirm arm retention at a later decision. No current evidence means protect or branch."""

REAR_REVIEW="""Current open-tool retention test. No prior verdict is supplied or inherited.
When exactly one jaw is already open, test whether the shirt STAYS on both arms without
that jaw carrying it. A real withdrawal to the rear or side, rise, or clear re-approach
of that free tool followed by settlement can test this. Use event=withdraw for this case.
For moved choose the pictured end of the free tool's motion before the neutral tail.
Do not look for a second release or a new sag if the opened jaw is already disengaged.
unloaded requires visible non-carriage by that tool, stationary secure opposite pinch,
continuous blue returns on both arms through the test, and current settled retention.
If prior_views are present they precede frames, in chronological order from this same
run. Use them to trace the same returns across the maneuver and challenge recoil or
occlusion. before and moved MUST come from frames. Require fresh views NOW corroborating
both loops. Reject unresolved current enclosure, a pad still supporting cloth, or a
taut sheet held only by the opposite grip. Neither earlier coverage nor a command to open
is enough. Judge clear pad separation and any new closing target separately from support.
"""
REAR_PROBE="""One open tool. Keep the other fixed and secure. Make a single manual, observable
clearance-safe withdrawal with the open tool, then neutral until settled. Do not open or
close. Recheck visible independent retention of BOTH returns through actual travel.
Only fresh_forearms permits restore_grips=arms_retained with worked. No held, opening
or arm load claim on the restoration decision. Recheck before any later exchange."""
HIGH_LEFT_PROBE="""Keep R0 securely closed and still. Confirm actual open R1 separation, both
returns and the overhead corridor. While clear, align open R1 toward the left above the
arm in one manual motion and settle in neutral. Do not descend or change grips on this
test. Require fresh_forearms before worked with arms_retained. No load or hold claim."""


def rear_error(rows,r):
    """The secure tool must not furnish a second, unobserved intervention."""
    closed=rows[max(rows)]['closed']
    if all(closed):return
    if sum(closed)!=1:return 'Keep one continuous secure grip.'
    j=closed.index(False)
    if (r['event'] not in ('release','withdraw') or r['tool']!=f'R{j}' or
            any(not row['closed'][1-j] or row['travel'][1-j] or row['release'][1-j]
                for t,row in rows.items() if t>min(rows)) or
            any(rows[max(rows)]['release']) or
            any(any(row['travel']) or (r['event']!='release' and any(row['release']))
                for t,row in rows.items() if t>r['moved'])):
        return 'Need isolated free-tool travel or release with secure opposite pinch, then neutral settlement.'


def release_visible(rows,r):
    # Permission to withdraw the empty tool only. This cannot confirm load,
    # approve closing or change the outcome of error()/review().
    a,b=r['before'],r['moved']
    if (r['event']!='release' or r['tool']!='R1' or a not in rows or b not in rows
            or not a<b<max(rows) or _test(rows,a,b,1)!='release' or rear_error(rows,r)
            or not all(r.get(k) for k in ('open_clear','settled','remaining_secure','R0_anchor'))
            or not r.get('reason','').strip() or not r.get('exchange_evidence','').strip()
            or any(any(x['travel']) for t,x in rows.items() if t>min(rows))):
        return False
    for side in SIDES:
        q=r[side]
        if (not q['continuous_wrap'] or not q['past_fist'] or q['view_a']==q['view_b']
                or 'unknown' in (q['view_a'],q['view_b'])
                or not q['evidence_a'].strip() or not q['evidence_b'].strip()):return False
    return True


def working_visible(rows,r,*,restore=False):
    # Public visual continuity only. No changes to the independent load check.
    a,b=r['before'],r['moved']
    if (r['tool']!='R1' or r['event'] not in ('release','withdraw') or a not in rows or b not in rows
            or not a<b<max(rows) or rows[max(rows)]['closed']!=[True,False]
            or _test(rows,a,b,1)!=r['event'] or rear_error(rows,r)
            or not all(r.get(k) for k in ('open_clear','settled','remaining_secure','prior_wraps','anchor_secure','no_slip'))
            or not r.get('working_evidence','').strip() or not r['reason'].strip()
            or not restore and not r.get('R0_anchor')):return False
    if restore and (r['event']!='withdraw' or a!=min(rows)):return False
    if r['event']=='release':
        if any(any(x['travel']) for t,x in rows.items() if t>min(rows)):return False
    elif any(x['closed']!=[True,False] or (t>min(rows) and any(x['release'])) for t,x in rows.items()):
        return False
    return all(r.get(side+'_return') in ('visible','occluded') for side in SIDES)


def _review_key(packet,j):
    """Only evidence changes can nominate another review. Never grant a claim."""
    route=packet['rear_route']
    upper=packet.get('upper_hem') or {}
    spot=upper.get(f'R{j}') or {}
    yellow=spot.get('yellow') or {}
    def positive(obj,k):
        value=obj.get(k)
        return None if value is None else value>0
    target=route.get('center_target') or {}
    return (j,route.get('phase'),spot.get('side'),target.get('near_target'),target.get('straddled'),
            target.get('target_source'),tuple(target.get('cameras') or ()),
            target.get('clear_candidate'),
            *(positive(obj,k) for obj in (spot,yellow) for k in ('inward_mm','normal_mm')),
            tuple(yellow.get('cameras') or []),tuple((upper.get('linked_pair') or {}).get('cameras') or []),
            tuple(tuple(sorted((p.get('cameras') or []))) for side in SIDES
                  for p in ((packet.get('wrist_transition') or {}).get(side) or {}).get('lower',[])
                  if p.get('central') and p.get('overlap')))

def sensors(obs):
    gap=np.asarray(obs.get('fingertip_origin_distance',[]),float).ravel()
    cmd=np.asarray(obs.get('previous_action',[]),float)
    closed=np.asarray(obs.get('gripper_close_command',[]),bool).ravel()
    if gap.shape!=(2,) or cmd.shape!=(2,9) or closed.shape!=(2,):return
    if not np.isfinite(gap).all() or not np.isfinite(cmd).all():return
    return dict(closed=closed.tolist(),gap_mm=(gap*1000).round(3).tolist(),
                travel=np.any(cmd[:,:8]!=0,axis=1).tolist(),release=(cmd[:,8]<-.5).tolist())

def frame(t,pos,obs):
    return dict(at=t,jaw_mm=(np.asarray(pos,float)*1000).round(3).tolist(),**obs)

def _test(rows,a,b,j):
    # Require actual commanded travel or measured pad separation. A passive drift
    # with zero action cannot count. The reviewer also checks slack and continuity.
    r=rows[a]; z=rows[b]; now=rows[max(rows)]
    path=[x for t,x in rows.items() if a<t<=b]
    if any(x['closed']!=z['closed'] for t,x in rows.items() if t>b):return
    if r['closed']!=z['closed']:
        if (r['closed'][j] and not z['closed'][j] and r['closed'][1-j]==z['closed'][1-j]
            and any(x['release'][j] for x in path)
            and min(z['gap_mm'][j],now['gap_mm'][j])>r['gap_mm'][j]):return 'release'
        return
    if (any(x['closed']!=r['closed'] for x in path) or
        not any(x['travel'][j] for x in path) or r['jaw_mm'][j]==z['jaw_mm'][j]):return
    return 'unload' if r['closed'][j] else 'withdraw'

def error(rows,r,*,restore=False):
    a,b=r['before'],r['moved']
    if (a not in rows or b not in rows or not a<b<max(rows) or r['tool']=='unknown'
            or _test(rows,a,b,int(r['tool'][1]))!=r['event']):
        return 'Need a pictured support, actual commanded load change and later settled observation.'
    closed=rows[max(rows)]['closed']
    if restore and (all(closed) or r['event']=='release' or a!=min(rows)
                    or any(x['closed']!=closed for x in rows.values())):
        return 'Recheck unchanged open-arm geometry through a complete fresh probe.'
    if not all(closed) and not r['open_clear']:return 'Open pads must visibly disengage.'
    for s in SIDES:
        q=r[s]
        if (q['view_a']==q['view_b'] or 'unknown' in (q['view_a'],q['view_b'])
            or not all(q[k] for k in ('past_fist','continuous_wrap','arm_retains'))
            or not all(q[k].strip() for k in ('evidence_a','evidence_b'))):
            return 'Need two coherent views of retained support beyond the '+s+' fist.'
    if not (r['unloaded'] and r['settled'] and r['remaining_secure'] and r['slack'].strip() and r['reason'].strip()):
        return 'Unloading, remaining grip, or settlement unverified.'

def phase(d,r):
    stage=d['stage']
    if stage in ('grasp','sleeves','head','finish') and not d.get('center_target','').strip():
        return 'Identify the central target or explicitly state uncertainty.'
    cuffs=r['distinct_cuffs'] and r['cuff_evidence'].strip()
    if stage=='sleeves' and not (cuffs or (r['panel']=='linked' and r['panel_evidence'].strip())):
        return 'Investigate panel linkage or new cuff evidence in grasp first.'
    if stage in ('head','finish') and not cuffs:return 'Two distinct cuff exits still unverified.'
    if stage=='finish' and not (r['neck_and_shoulders'] and r['neck_evidence'].strip()):
        return 'Final head and shoulder evidence incomplete.'

def claim(d):
    return (d.get('bilateral_now') and d.get('settled_both') and d.get('load_test')
            and d.get('arms_bearing') and d.get('arm_response','').strip()
            and all(d.get(s+'_state')=='held' and d.get(s,'').strip() for s in SIDES)
            and d.get('effect')!='slipped')

class Evidence:
    def __init__(self):
        self.ring=deque(maxlen=80)
        self.origin=None
        self.transferred=False
        self.cache=None
        self.screen=None
        self.screened_motion=None
        self.preview_folder=None
        self.upper=False
        self.advanced=False
        self.detached=None
        self.repinch={}
        self.rear=False
        self.deep=False
        self.center=None
        self.left_lane=None
        self.center_once=False
        self.working=False
        self.working_clear=False
        self.direct=False
        self.direct_at=None
        self.release_review=None
        self.release_clear=False
        self.restore_screened=None
        self.prior_views={}
        self.view_key=None

    def clear_route(self):
        self.prior_views.clear()
        self.view_key=None

    def remember(self,v,label):
        """Retain a few local camera landmarks beyond the short sensor ring.
        These are visual context only, never valid endpoints of a fresh test."""
        if not self.rear or not v.frames or not self.ring:return
        t,pos,rgb=v.frames[-1]
        at,data=self.ring[-1]
        if (at==t and data and sum(data['closed'])==1
                and not any(data['travel']) and not any(data['release'])):
            # Keep the last neutral observation of each leg. A passive view
            # before the actual withdrawal must not displace its result.
            self.prior_views[label]=(frame(t,pos,data),rgb)

    def observe(self,i,obs):
        self.working_clear=False
        self.ring.append((i,sensors(obs)))
        if self.rear:
            data=self.ring[-1][1]
            if (not data or sum(data['closed'])!=1 or
                    any(data['travel'][j] or data['release'][j] for j in (0,1) if data['closed'][j])):
                self.clear_route()
        self.cache=None
        self.screen=None
        self.preview_folder=None

    def preview(self,v,packet):
        """Screen a newly delivered relief followed by a neutral view, before a claim.

        No visual claim or support memory is updated here. A settled-looking
        trajectory only nominates a test. The reviewer must see actual unloading.
        """
        now=packet['step']
        if self.screen and self.screen['at']==now:return self.screen
        raw=dict(self.ring)
        rows={t:frame(t,p,raw[t]) for t,p,_ in v.frames
              if self.origin is not None and t>=self.origin and raw.get(t)}
        def result(status,reason,**extra):
            self.screen=dict(at=now,status=status,reason=reason,**extra)
            return self.screen
        pending='Keep both grips. Need measured easing and a later neutral view of the panels and both returns.'
        if self.upper:pending='Protect the remaining grips. Need actual easing, release or a free approach, then settle.'
        if (len(rows)<3 or max(rows)!=now or len(rows)!=now-min(rows)+1
                or not (any(rows[now]['closed']) if self.upper else all(rows[now]['closed']))):
            return result('pending',pending)
        moving=[t for t,x in rows.items() if t>min(rows) and
                (any(x['travel']) or (self.upper and any(x['release'])))]
        if not moving or moving[-1]==now:
            return result('pending',pending)
        end=moving[-1]
        start=end-1
        while start>min(rows) and (any(rows[start]['travel']) or
                (self.upper and any(rows[start]['release']))):start-=1
        opening=self.upper and any(rows[end]['release'])
        if opening:
            # The first actual pad separation may lag the isolated command.
            # Require a subsequent neutral observation in either case.
            opened=[j for j in (0,1) if rows[start]['closed'][j] and not rows[now]['closed'][j]]
            if len(opened)!=1:return result('pending',pending)
            j=opened[0]
            k=next((t for t in range(end,now) if not rows[t]['closed'][j]
                    and rows[t]['gap_mm'][j]>rows[start]['gap_mm'][j]),None)
            if k is None:return result('pending',pending)
            end=k
        release=(opening and self.direct and self.direct_at==start and not self.detached
                 and rows[now]['closed']==[True,False])
        if release:
            # A changing pad gap or changed views may resolve a delayed separation.
            # One explicit settlement check can resolve visible recoil. Do not
            # re-review another identical neutral observation on wording alone.
            key=(_review_key(packet,1),round(rows[now]['gap_mm'][1]),
                 bool(((packet.get('history') or [{}])[-1]).get('request_review')))
            if self.release_review is None:self.release_review=set()
            if key in self.release_review:return result('unchanged','No new separation or return evidence. Protect R0 and branch if unresolved.')
        elif (self.screened_motion is not None and end<=self.screened_motion):
            return result('unchanged','No new delivered test. No previous load verdict carries over.')
        if (not self.upper and not all(all(rows[t]['closed']) for t in range(start,now+1))):
            return result('pending',pending)
        before=np.asarray(rows[start]['jaw_mm'])
        moved=np.asarray(rows[end]['jaw_mm'])
        after=np.asarray(rows[now]['jaw_mm'])
        if not all(np.isfinite(x).all() for x in (before,moved,after)):
            return result('pending',pending)
        active=[j for j in (0,1) if _test(rows,start,end,j) in
                (('unload','release','withdraw') if self.upper else ('unload',))]
        if not active:return result('pending',pending)
        if self.rear and not all(rows[now]['closed']) and not opening:
            j=rows[now]['closed'].index(False)
            route=packet['rear_route']
            if (not route.get('review_ready') or route.get('free_tool')!=f'R{j}'
                    or route.get('phase') not in ('approach','return')):
                return result('pending','Finish the clear withdrawal, lift and return. Keep the other '
                              'grip fixed. No support credit or closing from transit views.')
            if self.direct and j==1:
                goal=route.get('center_target') or {}
                if self.left_lane and not left_patch(goal,self.left_lane,closing=True):
                    return result('pending',LEFT_SITE[self.left_lane]+' Need a backed upper lip at pad depth in two views.')
                if not all(goal.get(k) for k in ('clear_candidate','near_target','straddled')):
                    return result('pending','Use the clear overhead R1 approach. Need a live two-view backed center between the pads before review.')
            key=_review_key(packet,j)
            previous=(packet.get('history') or [{}])[-1]
            if self.view_key==key and not previous.get('request_review'):
                return result('unchanged','No distinct upper-edge or return view. Change the sightline '
                              'or contact. Request review after a new deliberate observation test.')
            self.view_key=key
        # Compare span and measured wearer-axis relief, not intended motion,
        # assistant wording, elapsed time or scheduled segment count.
        def span(p):return np.linalg.norm(p[0]-p[1])
        width=span(before)
        narrower=max(span(moved),span(after))<width
        delta=((packet.get('executed_motion') or {}).get('actual') or {}).get('jaws_W_mm')
        history=packet.get('history') or []
        at=history[-1].get('at') if history else None
        eased=(at==start and delta is not None and np.shape(delta)==(2,3)
               and any(delta[j][1]>0 for j in active))
        # A single closed-jaw lift or roll can unload a lower fold without
        # narrowing the global span. Only the independent images decide.
        if not (narrower or eased or self.upper):return result('pending',pending)
        self.screened_motion=end
        if release:self.release_review.add(key)
        reason,report=self.review(v,now,self.origin,screen_start=start)
        if not report:return result('pending',reason or pending)
        extra={k:report[k] for k in UPPER_REPORT['properties'] if k not in REPORT['properties']} if self.upper else {}
        if self.deep:
            extra.update({k:report[k] for k in (*DEEP,*CENTER,'panel','panel_evidence','distinct_cuffs',
                'cuff_evidence','neck_and_shoulders','neck_evidence') if k in report})
        if 'prior_wraps' in report:
            extra.update({k:report[k] for k in WORKING},working_support=self.working_clear)
        if release:extra['post_open_clear']=self.release_clear
        if self.upper:
            extra.update({k:report[k] for k in ('event','tool','open_clear')})
            extra['moved_tools']=[f'R{j}' for j in active]
        status='confirmed' if not reason else 'working' if self.working_clear else 'unverified'
        return result(status,reason or report['reason'],
                      before=start,motion_end=end,span_change_mm=round(float(span(after)-width),2),
                      observed=report['reason'],slack=report['slack'],settled=report['settled'],
                      unloaded=report['unloaded'],remaining_secure=report['remaining_secure'],**extra)

    def accept_preview(self,v,i):
        """Only accepted arm claims enter the ordinary trace-bound audit path."""
        if self.preview_folder is None:return
        if not self.screen or self.screen['at']!=i or self.screen['status']!='confirmed':
            raise ValueError('No fresh forearm review for this observation')
        dest=v.folder/'single-support'/f'{i:07d}-forearms'
        dest.parent.mkdir(parents=True,exist_ok=True)
        self.preview_folder.rename(dest)
        self.preview_folder=None

    def review(self,v,i,start,*,restore=False,screen_start=None):
        if self.cache and self.cache[:3]==(i,start,restore):return self.cache[3:]
        if self.upper and not restore and self.screen:
            return self.screen['reason'],None
        if not restore and not self.transferred and self.screen and self.screen['status']=='unchanged':
            return self.screen['reason'],None
        raw=dict(self.ring)
        first=start if screen_start is None else max(start,screen_start)
        if (not restore and not self.transferred and screen_start is None
                and self.screened_motion is not None):
            # If a new alert suppresses preview, a direct claim still needs
            # a fresh perturbation, never another review of the same motion.
            first=max(first,self.screened_motion)
        rows={t:frame(t,pos,raw[t]) for t,pos,_ in v.frames if t>=first and raw.get(t)}
        if (len(rows)<3 or max(rows)!=i or (restore and min(rows)!=start)
            or len(rows)!=i-min(rows)+1):
            return 'Need a continuous local view before motion, motion and settling.',None
        if self.rear and restore:
            closed=rows[i]['closed']
            if sum(closed)!=1 or any(r['closed']!=closed for r in rows.values()):
                return 'Need one unchanged open tool and one retained pinch.',None
            j=closed.index(False)
            if (any(r['travel'][1-j] or any(r['release']) for t,r in rows.items() if t>start)
                    or any(rows[i]['travel'])):
                return 'Restore with the free tool only. Need a neutral observation after travel.',None
            moved=max((t for t,r in rows.items() if t>start and r['travel'][j]),default=None)
            if moved is None or moved==self.restore_screened:
                return 'No distinct free-tool restore probe. Reassess the missing evidence or branch.',None
        ticks=list(rows)
        # Include action boundaries, grip changes and the end of the latest
        # observable test before sampling the remaining image budget.
        prior={x['at']:(x,rgb) for x,rgb in self.prior_views.values()
               if self.rear and not restore and start<=x['at']<ticks[0]
               and x['closed']==rows[i]['closed'] and sum(x['closed'])==1}
        closed_probe=(self.rear and self.upper and not restore and
                      all(all(row['closed']) for row in rows.values()))
        if closed_probe:
            prior={t:(frame(t,pos,raw[t]),rgb)
                   for t,pos,rgb in closed_trial.context(v,raw,start,ticks[0])}
        limit=16-len(prior)
        chosen={ticks[0],i-1,i}
        for a,b in reversed(list(zip(ticks,ticks[1:]))):
            if rows[a]['closed']!=rows[b]['closed'] or rows[a]['travel']!=rows[b]['travel']:
                if len(chosen|{a,b})<=limit:chosen.update((a,b))
        while len(chosen)<min(limit,len(ticks)):
            chosen.add(max(ticks,key=lambda k:min(abs(k-x) for x in chosen)))
        selected={k:rows[k] for k in sorted(chosen)}
        if not any(_test(selected,a,b,j) for a in selected for b in selected if a<b<i for j in (0,1)):
            return 'No observed test followed by a later view. Ease tension or withdraw safely, then settle.',None
        folder=(v.folder/'single-support'/f'{i:07d}-forearms' if screen_start is None
                else v.folder/'forearm-preview'/f'{i:07d}')
        folder.mkdir(parents=True,exist_ok=True)
        images=[c.photo(folder/f'{t}.png',prior[t][1]) for t in sorted(prior)]
        images.extend(c.photo(folder/f'{t}.png',rgb) for t,_,rgb in v.frames if t in selected)
        view=dict(now=i,frames=list(selected.values()))
        upper=self.upper and not restore
        deep=self.deep and not restore
        center=deep and upper and self.center is not None and self.rear
        direct=center and self.direct
        working=bool(self.working and self.direct and self.rear and rows[i]['closed']==[True,False])
        left=self.left_lane if direct else None
        rules,schema=_rules(upper,deep,center,direct,working,left),_schema(upper,deep,center,working)
        if restore and self.left_lane:rules=LEFT_RESTORE+rules
        if deep:view['deep_review']=True
        if center:
            self.center['anchor_motion']=bool(anchor_error(rows))
            view['center_target']=self.center
            if direct:view['direct_center']=True
        if working:view['working_review']=True
        if self.rear:
            view['prior_views']=[prior[t][0] for t in sorted(prior)]
            if closed_probe:
                view['closed_trial']=True
                rules=closed_trial.RULES+rules
            else:rules=REAR_REVIEW+rules
        r=c.ask(folder,'ultra',rules+c.compact(view),schema,images,'consult')
        reason=error(selected,r,restore=restore) or error(rows,r,restore=restore)
        if self.rear and not reason:reason=rear_error(rows,r)
        self.working_clear=bool(working and working_visible(selected,r,restore=restore)
                                and working_visible(rows,r,restore=restore))
        if working and (not r['no_slip'] or not r['anchor_secure'] or any(
                r[s+'_return']=='exposed' for s in SIDES)):
            reason='Visible loss, unstable anchor or slip. Protect remaining coverage.'
        self.release_clear=bool(direct and ((self.working_clear and r['event']=='release') if working
                                else (release_visible(selected,r) and release_visible(rows,r))))
        if self.rear and restore and r['settled']:self.restore_screened=moved
        c.write(folder/'audit.json',dict(**view,accepted=c.read(folder/'accepted.json',{}),
                images={p.name:c.sha(p) for p in images},restore=restore,confirmed=not reason,report=r,
                **(dict(working_support=self.working_clear) if working else {})))
        if screen_start is not None:self.preview_folder=folder
        self.cache=(i,start,restore,reason,r)
        return reason,r


def require(ok):
    if not ok:raise ValueError('Missing or inconsistent forearm support audit')


def validate_restore(job,p,d):
    at=d['at']
    audit=c.read(job/'single-support'/f'{at:07d}-forearms'/'audit.json')
    rows={x['at']:x for x in audit['frames']}
    working=(audit.get('working_support') is True and audit.get('working_review') is True
             and working_mode(c.read(job/'launch.json',{})) and working_visible(rows,audit['report'],restore=True))
    require(audit['restore'] and (audit['confirmed'] or working) and audit['now']==p['observed_at']==at
            and audit['frames'][0]['at']==p['at'] and d['effect']!='slipped'
            and d['opening_match'] in ('comparable','changed') and not d.get('bilateral_now')
            and not d.get('arms_bearing') and all(d.get(s+'_state')!='held' for s in SIDES)
            and (working or not error(rows,audit['report'],restore=True)))


def validate(job,f,d,start,*,restore=False,working_close=False):
    """Bind the independent report to actual public fields and images in the trace."""
    from PIL import Image
    from . import actor
    i=d['at']
    folder=(job/'forearm-preview'/f'{i:07d}' if working_close else job/'single-support'/f'{i:07d}-forearms')
    audit=c.read(folder/'audit.json')
    accepted=c.read(folder/'accepted.json')
    dst=folder/accepted['attempt']
    rec=c.read(dst/'receipt.json')
    report=c.read(dst/'response.json')
    upper='lower_free' in report
    launch=c.read(job/'launch.json',{})
    deep=audit.get('deep_review') is True
    center='center_target' in audit
    if deep:require(not restore and mission(launch) and (launch.get('test') or {}).get('mode')=='adaptive')
    direct=audit.get('direct_center') is True
    if direct:require(center and direct_mode(launch))
    if center:require(deep and upper and (launch['lane']=='B' or direct) and 'prior_views' in audit)
    left=left_regrip(launch)
    if center:
        require((audit['center_target'].get('left_regrip') is True)==left)
        if left:require(direct and left_scope(audit['center_target'],launch['lane']))
    working=audit.get('working_review') is True
    if working:
        require(working_mode(launch) and (launch.get('test') or {}).get('mode')=='adaptive'
                and 'prior_views' in audit and (direct or restore))
    use_working=working and audit.get('working_support') is True and (working_close or restore)
    if working_close:require(not restore and use_working and direct and unclaimed(d))
    c.jsonschema.validate(report,_schema(upper,deep,center,working))
    require(rec['status']=='verified' and rec['model']==c.astra.MODEL and rec['agent_spawns']==0
            and rec['effort']==accepted['effort']=='ultra' and audit['accepted']==accepted
            and c.sha(dst/'prompt.txt')==rec['prompt_sha256'] and c.sha(dst/'response.json')==accepted['sha']
            and (audit['confirmed'] or use_working) and audit['report']==report and audit['now']==i and audit['restore']==restore)
    view=dict(now=i,frames=audit['frames'])
    rear='prior_views' in audit
    revision=launch.get('revision')
    if deep:view['deep_review']=True
    if center:view['center_target']=audit['center_target']
    if direct:view['direct_center']=True
    if working:view['working_review']=True
    if rear:
        require(revision=='rear-v24')
        view['prior_views']=audit['prior_views']
    closed_probe=audit.get('closed_trial') is True
    prefix=REAR_REVIEW if rear else ''
    if closed_probe:
        require(rear and upper and not restore and all(all(r['closed']) for r in audit['frames']))
        view['closed_trial']=True
        prefix=closed_trial.RULES
    if restore and left:prefix+=LEFT_RESTORE
    require((dst/'prompt.txt').read_text()==prefix+
            _rules(upper,deep,center,direct,working,launch['lane'] if left and direct else None)+c.compact(view))
    selected={r['at']:r for r in audit['frames']}
    require(3<=len(selected)==len(audit['frames'])<=16 and list(selected)==sorted(selected)
            and start is not None and min(selected)>=start and max(selected)==i
            and (not restore or start==min(selected)))
    rows={}
    for t in range(min(selected),i+1):
        obs=actor.frames(f,t)
        row=frame(t,actor.jaws(obs),sensors(obs))
        rows[t]=row
        if t not in selected:continue
        path=folder/f'{t}.png'
        require(selected[t]==row and c.sha(path)==audit['images'][path.name])
        with Image.open(path) as png:require(np.array_equal(np.asarray(png),c.canvas(obs['rgb'])))
    if use_working:
        require(working_visible(selected,report,restore=restore) and working_visible(rows,report,restore=restore))
        if working_close:require(set(switches(d,rows[i]['closed']))=={(1,'close')})
    if not use_working or audit['confirmed']:
        require(not error(selected,report,restore=restore) and not error(rows,report,restore=restore))
    if rear:
        require(not rear_error(rows,report))
        earlier=audit['prior_views']
        require(len(earlier)+len(selected)<=16 and (not restore or not earlier))
        if closed_probe and earlier:
            for t in range(earlier[0]['at'],min(selected)):
                state=sensors(actor.frames(f,t))
                require(state and all(state['closed']) and not any(state['release']))
        prev=start-1
        for item in earlier:
            t=item['at']
            require(prev<t<min(selected) and item['closed']==rows[i]['closed'] and sum(item['closed'])==(2 if closed_probe else 1))
            obs=actor.frames(f,t)
            path=folder/f'{t}.png'
            require(frame(t,actor.jaws(obs),sensors(obs))==item and c.sha(path)==audit['images'][path.name])
            with Image.open(path) as png:require(np.array_equal(np.asarray(png),c.canvas(obs['rgb'])))
            prev=t
    if not restore and not working_close:require(claim(d) and not phase(d,report))
    if upper:
        inspect=dict(report,working_support=True) if working_close else report
        if left and switches(d,rows[i]['closed']):require(center and direct)
        require(not exchange_error(d,inspect,rows[i]['closed'],working=working_close))
    if center:
        goal=audit['center_target']
        require(goal.get('at')==i and goal.get('anchor_motion')==bool(anchor_error(rows)))
        require(not center_action(d,rows[i]['closed'],report,goal,i,lane=launch['lane']))
        if (1,'open') in switches(d,rows[i]['closed']):require(not anchor_error(rows))
    if revision in ('upper-v23','rear-v24'):
        closed=rows[i]['closed']
        require(all(closed[1-j] for j,_ in switches(d,closed)) and len(set(switches(d,closed)))<=1)
