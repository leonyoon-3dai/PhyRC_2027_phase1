"""A single observed, reversible R1 release experiment in the CP3 development simulation.

No arm-load credit. The approved source is already an archived physical save.
The open jaw must subsequently separate and its withdrawal must be revalidated.
"""
import numpy as np
from . import common as c

START={'A':(42,41,27),'B':(54,53,89)}
CUE=('HITL immediate R1 exchange. First check NOW in wrist and head images that both hands '
     'are still wrapped and R0 securely pinches its left lip with backing. If so, open R1 NOW '
     'as the first action. R0 stays completely still. No pre-unload, extra feed, load test, '
     'or pre-visible center required. Use release_observation=clear and give current evidence in '
     'release_evidence. Save, wrists, both enveloped, covered, no held/settled_both/bilateral/'
     'arms_bearing/load_test claim. restore_action untried, restore_grips untested, basis pending. '
     'wrap_test unload. Exactly one step R1 grip -1 only, all other values zero, then one all-zero '
     'settling segment. No jaw_goal, no lift or helper. The verified parent is the pre-open save. '
     'If real loss, uncertain anchor, a damaged fold or an unsafe release is visible, name it and '
     'protect the grips. Missing center visibility ALONE is expected. After separation reacquire '
     'a distinct blue-backed central right upper lip from ABOVE; no lower route or arm contact.')
NOTICE=('For this first CP3 simulation decision only, direct_open supersedes general instructions '
        'to keep both closed, wait for an independent test, verify the restore before release or '
        'require a known target before opening. Only the isolated R1 opening is authorized. '
        'No support, restore or progress credit from the opening. All other constraints stand.')

def matches(lane,job,head,source):
    spec=START.get(lane)
    if lane=='B' and str(job)=='56' and isinstance(head,dict) and head.get('working_support') is True:
        spec=(56,53,89)
    return bool(spec and isinstance(head,dict) and head.get('direct_center') is True
        and head.get('direct_release')==list(spec) and str(job)==str(spec[0])
        and source.get('parent_id')==spec[1] and source.get('parent_step')==spec[2]
        and source.get('parent_lane',lane)==lane and source.get('stage')=='wrists'
        and head.get('exchange_goal')=='R1' and head.get('post_wrap_only') is True
        and head.get('left_priority') is True and head.get('retain_wrap') is True
        and head.get('rear_entry') is True and head.get('upper_mission')=='overhead-v28')

def offer(p,schema):
    if (p.get('step')!=0 or p.get('wrist_mode')!='adaptive' or p.get('helper_available')
        or p.get('history') or not (p.get('restore_test') or {}).get('first_view')
        or (p.get('left_transfer') or {}).get('mode')!='center_exchange'
        or not matches(p.get('lane'),p.get('job'),(p.get('lessons') or [{}])[0],p.get('restore_from') or {})):
        return schema
    u=p.get('upper_hem') or {}
    anchor=u.get('R0') or {}
    patch=anchor.get('yellow') or {}
    spacing=(p.get('actual') or {}).get('finger_origin_spacing') or []
    r=p.get('rear_route') or {}
    if (p.get('closed')!=[[1],[1]] or u.get('at')!=0 or anchor.get('side')!='left'
        or not patch.get('cameras') or (patch.get('inward_mm') or 0)<=0
        or (p.get('wrap_context') or {}).get('exposed')
        or (p.get('memory') or {}).get('near_cloth',[True])[0] is False
        or len(spacing)!=2 or not all(x>0 for x in spacing)
        or not p.get('bilateral_check') or r.get('phase')!='loaded' or r.get('free_tool')):
        return schema
    p['direct_open']=dict(allowed=True,at=0,tool='R1',instruction=CUE)
    for name,field in (('rear_route','order'),('upper_test','next_check'),('left_transfer','advice'),
                       ('elbow_transfer','advice'),('overhead_strategy','priority'),
                       ('wrap_context','policy'),('bilateral_check','policy')):
        if name in p:p[name][field]='Follow direct_open for the first action only.'
    if 'overhead_strategy' in p:p['overhead_strategy']['instruction']=NOTICE
    if 'center_exchange' in p['bilateral_check']:
        p['bilateral_check']['center_exchange']['advice']='Acquire a new central target after R1 separation.'
    return c.fields(**schema['properties'],release_observation=c.enum(
            ['clear','left_insecure','exposed','slipping','unsafe','uncertain_wrap']),release_evidence=c.TEXT)

def isolated(d):
    seg=d.get('segments') or []
    return (len(seg)==2 and seg[0].get('steps')==1 and seg[1].get('steps',0)>0
            and seg[0].get('robots')==[[0]*9,[0]*8+[-1]] and seg[1].get('robots')==[[0]*9,[0]*9]
            and not d.get('jaw_goal_W_mm') and not d.get('use_pickup_transport')
            and not d.get('lift_probe') and not any(d.get('r0_feed_W_mm_roll_deg') or [])
            and d.get('save') and d.get('stage')=='wrists' and d.get('wrap_test')=='unload'
            and d.get('restore_action')=='untried' and d.get('restore_grips')=='untested'
            and d.get('restore_basis')=='pending' and d.get('release_observation')=='clear'
            and (d.get('release_evidence') or '').strip()!='' and d.get('effect')!='slipped'
            and not any(d.get(k) for k in ('settled_both','arms_bearing','load_test','bilateral_now','close_run'))
            and all(d.get(s+'_state')=='enveloped' and d.get(s+'_wrap')=='covered' and
                    d.get(s+'_exposure_view')=='none' and (d.get(s) or '').strip() for s in ('left','right')))

def check(d,p,bilateral_check):
    if p.get('direct_open',{}).get('allowed') and p.get('step')==0:
        if isolated(d):return
        if d.get('release_observation')=='clear':
            return 'Use the precise saved isolated R1 opening and neutral tail in direct_open. Do not claim support.'
        if not (d.get('release_evidence') or '').strip():
            return 'Identify the current visual reason to protect the grips.'
    return bilateral_check(d,p)

def record(a,d,p):
    a.direct_at=None
    if p.get('direct_open',{}).get('allowed') and p.get('step')==0 and isolated(d):
        a.direct_at=0
        c.write(a.folder/'direct-release.json',dict(at=0,tool='R1',lane=p['lane'],parent=p['restore_from'],
             evidence=d['release_evidence'],mode='probe_only',authority='no support claim'))

def permits(a,i,action,o):
    return (i==0 and getattr(a,'direct_at',None)==0 and np.asarray(o['gripper_close_command']).all()
            and np.array_equal(action,[[0]*9,[0]*8+[-1]]))

def audit(job,launch,d,f):
    if d.get('at')!=0 or d.get('release_observation')!='clear':return False
    src=launch['source']
    m=dict(parent_id=src['id'],parent_step=src['at'],stage=src['stage'],
           parent_lane=src.get('parent_lane',launch['lane']))
    log=c.read(job/'direct-release.json')
    if not ((launch['test']['mode']=='adaptive') and isolated(d) and
            matches(launch['lane'],launch['id'],launch['lessons'][0],m) and
            log['tool']=='R1' and log['at']==0 and log['evidence']==d['release_evidence']
            and np.all(f['gripper_close_command'][0])):
        raise ValueError('Invalid direct R1 trial')
    return True
