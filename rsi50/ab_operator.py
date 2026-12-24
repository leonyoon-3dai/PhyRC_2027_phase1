"""One Ultra decision per observation, including contact assessment and optional branching."""
import os
import numpy as np
from .common import TEXT,BOOL,enum,fields,add,read,write
from . import strategy

MARKER='\nULTRA_OPERATOR_INPUT\n'
RULES="""
You are the sole Ultra operator of both arms in this environment. No second live adviser.
Use request_review=false. You may change strategy and branch immediately on observed evidence.
Use the assigned closed-loop helper through the common pickup, carry and successful local
approach while safe and effective. It does NOT replay recorded actions. For restored runs
start from the actual views. Track the SAME cloth under motion. Protect genuine progress,
allow settling, change the physical cause on stagnation. A visible hand, motion of a jaw,
nominal time or a previous test is not proof of capture. A missing depth band may be occlusion.
Follow the current assignment over all old suggestions. Use new methods whenever appropriate.
Compare last_confirmed_views, earlier_reference_images, parent context if present, then image_steps;
NOW is last. Left/right labels mean wearer's anatomy. Brief factual fields only.
If bilateral_now, require fresh multiview wrapping of the same hem at both wrists, actual
opposite jaw motion and retention through settling. Explain both sides in left and right.
Set settled_both only when these conditions hold. Check for peeling before moving on.
After verified transfer to arm support, use the arm_transfer checks in bilateral_check.
Only a new independent forearm test may replace wrist/tool evidence. If unresolved, use
wrists stage without a held claim to reobserve or perform a safe manual diagnostic.
For a branch, set close_run=true, helper false, segments empty, selected_slot to an offered
local job@tick or reset, branch_reason to the failed premise and why the earlier state is
better, physical_test to the new method, protect to retained gain, check to expected effect,
abort_cue to its falsifier. Never branch on first observation. For terminal closure without
a suggested branch use selected_slot='none'. When continuing use 'none', empty branch_reason.
next_path late=compact carry with rotation then spread, early=S02 reference, adapt=local default
and your free-form test. No fixed duration, retry count or restricted hypothesis list.
If incomplete progress or a guard interrupts a segment, distinguish unapplied vs ineffective.
Use changed_premise when revisiting a mechanism. If an earlier approach offers a real
advantage choose it before wasting further movement. Protect existing support and branch
before further damage when no credible local recovery remains.
"""

def schema(base):
    return fields(**base['properties'],selected_slot=TEXT,branch_reason=TEXT,abort_cue=TEXT,
                  next_path=enum(['late','early','adapt']),settled_both=BOOL)

def wrist_context(actor,packet,base,shots):
    from . import wrist_learning, post_wrap
    if post_wrap.enabled(getattr(getattr(actor,'strategist',None),'manifest',None)):
        packet['post_wrap_only']=post_wrap.RULES
    return wrist_learning.live(actor,packet,base,shots)

def advice(d):
    return dict(direction='branch' if d['selected_slot']!='none' else
                'change' if d['changed_premise'].strip() else 'continue',
         source=d['decision_source'],goal_delta=d['goal_delta'],goal_evidence=d['goal_evidence'],
         next_path=d['next_path'],selected_slot=d['selected_slot'],why_here_or_branch=d['branch_reason'],
         challenged_assumption=d['branch_reason'],alternative=d['physical_test'],untried_method=d['physical_test'],
         expected=d['check'],abort_cue=d['abort_cue'],retain=d['protect'])

def check(d,packet,options):
    if packet.get('post_wrap_only') and d.get('selected_slot')=='reset':
        return 'Choose a listed post-wrap save or none. No reset or earlier entry.'
    if packet.get('wrist_comparison') and not all((d.get(k) or '').strip()
            for k in ('seat_evidence','opposite_transfer')):
        return 'Describe both seating and opposite passage separately. State uncertainty where occluded.'
    if d['close_run'] and not packet['can_branch']:return 'No closure on initial observation.'
    if d['selected_slot']!='none':
        if not d['close_run'] or d['segments'] or d['use_pickup_transport']:
            return 'A branch must terminate before movement. Disable delegation, set close_run, empty segments.'
        return strategy.strategy_error(advice(d),options,packet['can_branch'])
    if d['close_run']:return
    if d['goal_delta']=='advanced' and not d['goal_evidence'].strip():
        return 'Identify demonstrated garment progress or report uncertainty.'
    if d['bilateral_now'] and (not d['settled_both'] or not all(d[s].strip() for s in ('left','right')) or
            not (packet['retention']['both_opposite_motions'] or packet['retention']['advanced_load']
                 or packet.get('bilateral_check',{}).get('independent_pair')
                 or packet.get('bilateral_check',{}).get('continued_pair')
                 or (d['arms_bearing'] and packet.get('bilateral_check',{}).get('arm_retest')))):
        return 'No current evidence of both retained after motion and settling. Reassess, independently probe, or protect.'
    if d['arms_bearing'] and not d['bilateral_now']:return 'Arm load requires current bilateral evidence.'
    if d['stage'] in ('arms','grasp','sleeves','head','finish') and not d['bilateral_now']:
        return 'Re-establish bilateral retention before advancing to arms. Keep stage at wrists or earlier.'

def record(a,i,d,dst):
    st=a.strategist
    q=advice(d)
    add(a.folder/'strategy.jsonl',dict(at=i,folder=dst.name,**q))
    if q['direction']=='branch':
        k=q['selected_slot']
        s=st.options.get(k)
        write(a.folder/'branch-intent.json',dict(lane=st.lane,run=st.manifest['run'],at=i,
            folder=dst.name,selected_slot=k,digest=s and s['digest'],frame=s and s['frame']))
    if d['effect']=='slipped' or 'lost' in (d['left_state'],d['right_state']):
        a.retained.clear()
        a.bore=False
    if d['bilateral_now'] and d['arms_bearing']:a.bore=True
    elif not d['bilateral_now']:a.bore=False
    for hand in ('left','right'):
        if d[hand+'_state']=='held' and d['effect']!='slipped':
            a.last_verified[hand]=i
        if d[hand+'_state']=='lost':a.last_verified.pop(hand,None)

def observe(a,i,o,jaw):
    # Track continuous depth-supported intervals and measured opposite-jaw travel.
    # The legacy sustained-duration bit is for comparison only. Confirm visually at decisions.
    tracking=a.retained
    for hand,other in (('left',1),('right',0)):
        if not a.status.get(hand) or not np.all(o['gripper_close_command']):
            tracking.pop(hand,None)
            continue
        if hand not in tracking:
            tracking[hand]=dict(start=i,origin=jaw[other].copy(),travel=0.)
        s=tracking[hand]
        s['travel']=max(s['travel'],float(np.linalg.norm(jaw[other]-s['origin']))*1000)

def observations(a):
    evidence={side:dict(since=rec['start'],opposite_mm=round(rec['travel'],2)) for side,rec in a.retained.items()}
    # Sensor-resolution check only. A movement of any size cannot itself certify retention.
    paired=all(evidence.get(side,{}).get('opposite_mm',0)>0 for side in ('left','right'))
    return dict(measured=evidence,both_opposite_motions=paired,advanced_load=a.bore)
