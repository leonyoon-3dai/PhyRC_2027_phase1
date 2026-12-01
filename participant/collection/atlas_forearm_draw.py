"""Evidence and bounded policy for moving an already draped garment edge toward one elbow."""
import math

import numpy as np

from participant.collection.atlas import CAMERAS
from participant.collection.named_actions import CHANNELS

SIDES=('left_wrist','right_wrist')
EMPTY=dict.fromkeys(SIDES,0.)
PURPOSE='draw_elbowward'
MAX_DECISIONS=12
MAX_DRAWS=8
EXTENDED_STEPS=4
AXES=('base_forward','base_left','lift','arm_extension')
number={'type':'number','minimum':-1,'maximum':1}
flag={'type':'boolean'}
FIELDS={
    'draped_at_wrist':flag,'both_pads_support':flag,'opposite_stable':flag,'neck_clear':flag,
    'tension_lost':flag,'path_clear':flag,'edge_traced_on_limb':flag,'retained_after_settle':flag,'matches_prior_anchor_edge':flag,
    'edge_kind':{'type':'string','enum':['sleeve','hem','other_garment_edge','unknown']},
    'before_fraction':number,'immediate_fraction':number,'settled_fraction':number,
    'working_robot':{'type':'integer','minimum':-1,'maximum':1},
    'draw_axis':{'type':'string','enum':['unknown',*AXES]},
    'draw_sign':{'type':'integer','minimum':-1,'maximum':1},
    'views':{'type':'array','items':{'type':'string','enum':list(CAMERAS)}},'evidence':{'type':'string'},
}
SCHEMA={'type':'object','additionalProperties':False,'properties':FIELDS,'required':list(FIELDS)}
REVIEW=(' Assess forearm_evidence for BOTH wearer sides. The operator sees cloth over both wrists and wants '
        'to test drawing it toward the elbows. Independently locate the wrists (striped arm ends) and elbow bends '
        'and the same physical garment edge/fold boundary against fixed arm stripes in complementary views. '
        'Measure its normalized position on that limb: wrist=0, quarter=0.25, midpoint=0.5, elbow=1; -1 if '
        'unobservable. Name the cameras, anatomical side, edge feature and stripe landmarks. Record before, '
        'immediate and settled fractions. In two-panel reset comparisons use the second for immediate and settled; '
        'with additional comparison panels use the lowest intermediate station. A raised blue silhouette or '
        'different camera angle alone proves no edge movement. A hem may be physically drawn toward an elbow '
        'without establishing hand insertion or its correct sleeve. At the current settled pose, say whether '
        'both pads still carry cloth, the opposite hand remains undisturbed, the garment is draped at each '
        'wrist and there is slack with clearance from neck, face and chair. Set tension_lost for overstretch, '
        'slip or lost support. For each physically safe, straight path along this forearm, name its working '
        'robot (0/1) and one signed robot command (base_forward/left, lift or arm_extension), based on the '
        'current views and orientation. One visibly draped wrist can advance when the other is safely supported '
        'and stationary, even if that opposite wrist is hidden. Occluded cuff lips do not prevent a supported proximal draw on visible '
        'cloth. Unknown motion geometry: working_robot=-1, draw_axis=unknown, draw_sign=0.')
GUIDE=(' The operator requests a physical elbowward draw on the cloth already draped over both wrist regions. '
       'This is an exploratory garment-position test; it does not require proof of fingers inside true cuffs. '
       'If the independent draw_sides includes a side, try purpose=draw_elbowward, using the named working robot, '
       'signed axis and one straight 1–2 step increment up to 0.12. When the prior draw was measured, both '
       'grips and the same garment edge stayed supported through settling, and the controller permits it, '
       'use 3–4 steps for the next increment. Set the numeric gripper channel to exactly 0 on BOTH robots: '
       'zero keeps each already closed jaw closed. All nine channels on the parked robot stay zero. Source_contact '
       'refers to the current physical pad support; a hidden cuff lip does not by itself make it uncertain. '
       'Compare the same edge against the wrist, striped forearm and elbow before/action/neutral2. '
       'When the pad traveled but the edge stayed on the same stripe, inspect where slack or a fold took up '
       'the motion. Continue that line if it visibly takes up slack along the forearm; otherwise select a '
       'changed, independently supported direction. Keep the opposite pad anchored and both grips closed. '
       'If both paths are safe alternate only after the previously drawn side stays supported. Prefer this '
       'physical test over another neutral observation or repeated lip reveal when the cuff is hidden. If only '
       'one draped wrist has a supported clear path, continue that side while the other remains anchored. If the '
       'actor sees a new hazard or cannot confirm the direction, stop and state exactly what blocks the path. '
       'While the same edge keeps advancing toward the elbow through independent settling checks, continue '
       'in the same demonstration. Each newly attained station renews the opportunity to advance. Stop when '
       'the pose becomes unsafe or no meaningful changed test remains; never pad with stationary observations.')


def supported(side,panel_views):
    views=set(side.get('views') or ())
    return (len(views)>=2 and views<=panel_views and bool((side.get('evidence') or '').strip())
            and side.get('both_pads_support') is True and side.get('opposite_stable') is True
            and side.get('neck_clear') is True and side.get('tension_lost') is False)


def assess(evidence,panel_views,*,comparison):
    positions=EMPTY.copy()
    clear=[]
    if not evidence:
        return positions,clear
    for side in SIDES:
        item=evidence.get(side,{})
        if not supported(item,panel_views):
            continue
        if (item.get('draped_at_wrist') and item.get('path_clear') and item.get('working_robot') in (0,1)
                and item.get('draw_axis') in AXES and item.get('draw_sign') in (-1,1)):
            clear.append(side)
        if (not item.get('edge_traced_on_limb') or not item.get('retained_after_settle')
                or item.get('edge_kind') not in ('hem','sleeve','other_garment_edge')):
            continue
        boundaries=('before_fraction','immediate_fraction','settled_fraction') if comparison else ('settled_fraction',)
        station=min(item.get(k,-1) for k in boundaries)
        if 0<=station<=1:
            positions[side]=math.floor(station*100+1e-8)/100
    return positions,clear


def validate(action,steps,side,cue,previous_side,closed_grips,extended):
    clear=cue.get('draw_sides') or ()
    if side not in clear or not cue.get('verified_support') or closed_grips is None or list(closed_grips)!=[True,True]:
        raise ValueError('Elbowward draw needs the active wrist visibly draped, a stationary supported opposite side, both grips closed, a safe direction and neck clearance')
    if previous_side==side and len(set(clear))==2:
        raise ValueError('Alternate the anatomical side after its prior supported draw settled')
    evidence=cue['forearm_evidence'][side]
    robot=evidence['working_robot']
    axis=CHANNELS.index(evidence['draw_axis'])
    limit=EXTENDED_STEPS if extended else 2
    if (len(np.flatnonzero(action))!=1 or not 1<=steps<=limit or not 0<float(action[robot,axis])*evidence['draw_sign']<=.1200001):
        raise ValueError(f'Use only robot_{robot} {evidence["draw_axis"]} sign {evidence["draw_sign"]} for 1–{limit} steps, magnitude at most 0.12; both grippers and all opposite control channels stay zero')


def progress(review,decision,action,displacement,baseline,start,settled_step,prior):
    side=decision.get('side')
    if decision.get('purpose')!=PURPOSE or side not in SIDES or not review.get('verified_support'):
        return None,None
    p=review['forearm_evidence'][side]
    station=review['forearm_positions'][side]
    before=p['before_fraction']
    if not (0<=before<=1 and station>baseline[side] and min(station,p['immediate_fraction'])>before+1e-6
            and measured(action,displacement)):
        return None,None
    if min(station,p['immediate_fraction'])>=before+.02-1e-8:
        return 'single_draw',None
    if (prior and p.get('matches_prior_anchor_edge') and prior['edge_kind']==p['edge_kind']
            and abs(before-prior['last_fraction'])<=.005 and prior['last_step']<=start):
        track=dict(prior,last_fraction=station,last_step=settled_step,draws=prior['draws']+1)
        if min(station,p['immediate_fraction'])>=max(prior['anchor_fraction'],baseline[side])+.02-1e-8:
            return 'cumulative',track
    elif abs(before-baseline[side])<=.01+1e-8:
        track=dict(anchor_step=start,anchor_fraction=before,last_fraction=station,last_step=settled_step,
                   edge_kind=p['edge_kind'],draws=1)
    else:
        track=None
    return None,track


def measured(action,displacement):
    travel=working_travel(action,displacement)
    return travel is not None and travel>=.0002


def working_travel(action,displacement):
    moving=np.argwhere(action!=0)
    if moving.shape!=(1,2):
        return None
    robot,axis=moving[0]
    field='base_pose_world' if axis in (0,1) else 'grasp_pose_base'
    return float(np.linalg.norm(np.asarray(displacement[field])[robot])) if field in displacement else None


def renew(summary,review,side,decision_count,settled_step):
    """Reopen the physical/decision windows only at an independently measured, retained new station."""
    positions=review.get('earned_forearm_positions') or {}
    best=summary['progress_positions']
    if (not review.get('branch_advance') or not review.get('forearm_advance') or not review.get('verified_support')
            or side not in SIDES or positions.get(side,0)<=best[side]
            or any(positions.get(s,0)<best[s] for s in SIDES)):
        return
    summary['progress_positions']=dict(positions)
    summary['decision_limit']=max(summary['decision_limit'],decision_count+MAX_DECISIONS)
    summary['draw_limit']=max(summary['draw_limit'],summary['applied']+MAX_DRAWS)
    summary['extensions']+=1
    summary['last_extension_step']=settled_step
