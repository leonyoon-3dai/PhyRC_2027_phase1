"""Offline public observations. No actor, simulator or model calls."""
from pathlib import Path
import json
import os

import pytest
from . import paired_lift,upper_hem,upper_strategy as us

BOTH=('R0.lift+','R1.lift+')
FEED=('R0.forward+','R1.forward+')


def packet(obs,t,jaws=(0,0),blue=(0,0),sent=(),axis=(0,0),landmarks=((0,0),(0,0)),**changes):
    bc=dict(current={},arm_retest=True,exchange=dict(repinch={}))
    p=dict(step=t,stage='wrists',job=36,lane='A',closed=[[1],[1]],bilateral_check=bc,
           lessons=[dict(operator_update='R1 first',retain_wrap=True,rear_entry=True,exchange_goal='R1')],
           upper_hem=dict(at=t),history=[],wrap_context=dict(pair=True,exposed=[]),
           forearm_progress=dict(at=t),executed_motion=dict(last_sent=list(sent)))
    obs.last=p['upper_hem']
    obs.jaws=[[0,0,z] for z in jaws]
    obs.neutral=not sent
    obs.blue={}
    for j,(tool,side) in enumerate(zip(paired_lift.TOOLS,paired_lift.SIDES)):
        obs.blue[j]={(k,0,0):blue[j] for k in (1,3)} if blue[j] is not None else {}
        p['upper_hem'][tool]=dict(side=side,normal_mm=50,inward_mm=45,along_mm=65+axis[j],
            yellow=dict(normal_mm=48,inward_mm=44,cameras=[1,3]))
        b,s=landmarks[j]
        p['forearm_progress'][side]=dict(views={'3':dict(blue_front_mm=80+b,
                                                        stripe_start_mm=100+s if s is not None else None)})
    p.update(changes)
    return p


def read(obs,p):
    event=us.prepare(p,'adaptive',obs)
    assert event.get('paired_lift')==p['upper_test'].get('paired_lift')
    json.dumps(event,allow_nan=False)
    return event


def phase(obs,*args,**kwargs):
    return read(obs,packet(obs,*args,**kwargs))['paired_lift']['phase']


def raised():
    obs=upper_hem.Observer()
    assert phase(obs,1)=='probe'
    assert phase(obs,20,(15,13),(14,11),BOTH)=='settle_lift'
    assert phase(obs,21,(15,12),(13,10))=='feed'
    return obs


def test_lift_retained_through_quiet_and_elbow_feed_without_opening_authority():
    obs=raised()
    assert phase(obs,311,(14,12),(12,10))=='feed'
    assert phase(obs,333,(14,12),(None,None),FEED,(25,31),((20,20),(30,30)))=='settle_feed'
    p=packet(obs,355,(14,12),(None,None),(),(26,30),((20,20),(20,30)))
    event=read(obs,p)
    pair=event['paired_lift']
    assert event['focus']=='check_feed' and pair['phase']=='retained_feed'
    assert pair['lift_at']==20 and pair['feed_from']==21
    assert pair['blue_stripe_mm']==[[20,20],[20,30]]
    assert not us._secure(p,p['bilateral_check'],'R1')
    assert us.exchange_order(dict(segments=[dict(robots=[[0]*8+[-1],[0]*9])]),p)
    assert us.review([p['upper_hem']],[event])['last_paired_lift_observation']['at']==355


def test_independent_settled_but_no_unload_does_not_block_closed_exploration():
    o=upper_hem.Observer()
    v=dict(status='unverified',at=1,settled=True,R0_upper_linked=True,R1_upper_linked=True,unloaded=False)
    p=packet(o,1)
    p['bilateral_check']['forearm_preview']=v
    assert read(o,p)['paired_lift']['phase']=='lift'
    p=packet(o,14,(11,13),(11,10),BOTH)
    p['bilateral_check']['forearm_preview']=dict(v,at=14)
    assert read(o,p)['paired_lift']['phase']=='feed'
    assert not us._secure(p,p['bilateral_check'],'R1')


@pytest.mark.parametrize('jaws,blue,sent',[
    ((.3,.5),(.5,.6),BOTH),((12,13),(11,10),()),((13,11),(10,12),('R0.lift+',)),
    ((14,11),(11,None),BOTH),((11,13),(.2,.5),BOTH)])
def test_false_rise_flags_cannot_establish_lift(jaws,blue,sent):
    o=upper_hem.Observer()
    phase(o,1)
    p=packet(o,8,jaws,blue,sent)
    p['upper_hem'].update(rise_both=True,blue_rise_both=True)
    assert read(o,p)['paired_lift']['phase'] not in ('settle_lift','feed')
    assert phase(o,20,jaws,blue)!='feed'


def test_camera_disagreement_occlusion_and_snag():
    o=upper_hem.Observer()
    phase(o,1)
    p=packet(o,15,(15,15),(14,12),BOTH)
    o.blue[1][3,0,0]=-1
    assert read(o,p)['paired_lift']['phase']=='resolve'
    o=raised()
    p=packet(o,45,(15,12),(14,11))
    p['upper_hem']['R1']['yellow']=None
    assert read(o,p)['paired_lift']['phase']=='resolve'
    assert phase(o,70,(14,12),(12,10))=='feed'
    p=packet(o,75,(15,12),(13,12),FEED,(19,24),((20,20),(0,0)))
    out=read(o,p)['paired_lift']
    assert out['phase']=='catch' and out['inspect']==['right']
    assert phase(o,80,(15,12),(13,12),(),(19,24),((20,None),(10,20)))=='resolve'
    p=packet(o,90,(15,12),(13,12),(),(19,24),((20,20),(10,20)))
    p['forearm_progress']['left']['views']['4']=p['forearm_progress']['left']['views'].pop('3')
    assert read(o,p)['paired_lift']['phase']=='resolve'


@pytest.mark.parametrize('change',[
    dict(closed=[[0],[1]]),dict(history=[dict(effect='slipped')]),dict(history=[dict(left_state='lost')]),
    dict(wrap_context=dict(pair=False,exposed=['right'])),dict(memory=dict(near_cloth=[True,False])),
    dict(restore_from=dict(parent_id=16)),dict(history=[dict(segments=[dict(robots=[[0]*8+[-1],[0]*9])])])])
def test_reset_on_loss_restore_or_grip_change(change):
    o=raised()
    assert not read(o,packet(o,36,(15,15),(14,14),**change)).get('paired_lift')
    assert o.paired_lift is None
    assert phase(o,38,(16,16),(15,15))=='probe'


def test_no_leak_across_jobs_disabled_policy_or_untested_grips():
    o=raised()
    assert phase(o,42,(15,12),(13,10),job=37)=='probe'
    p=packet(o,46)
    p['bilateral_check']['exchange']['repinch']={'R0':dict(at=43)}
    assert read(o,p)['focus']=='test_capture' and not o.paired_lift
    p=packet(o,50)
    p['upper_hem']['R1']['inward_mm']=-45
    assert read(o,p)['focus']=='unload'
    assert 'R1 first' in p['upper_test']['next_check']
    p=packet(o,51,lessons=[])
    assert 'paired_lift' not in read(o,p)
    assert us.prepare(packet(o,52),'independent',o) is None
    assert us.prepare(packet(o,53,stage='sleeves'),'adaptive',o) is None


def test_b046_single_command_paired_drift_archive():
    root=os.getenv('PHYRC_AB_ARCHIVE')
    if not root:pytest.skip('Optional public observation archive')
    job=Path(root)/'parallel/runs/000046'
    if not (job/'closed.json').exists():pytest.skip('Requires closed B046')
    d=next(x for x in map(json.loads,(job/'decisions.jsonl').read_text().splitlines()) if x['at']==124)
    folder=job/'operator'/d['folder']
    data=(folder/json.loads((folder/'accepted.json').read_text())['attempt']/'prompt.txt').read_text()
    p=json.loads(data.split('ULTRA_OPERATOR_INPUT\n')[-1])
    u=p['upper_hem']
    assert u['rise_both'] and u['blue_rise_both']
    assert paired_lift._commands(p)=={'R0'}
    assert u['R1']['rise_mm']==2.6
    obs=upper_hem.Observer()
    phase(obs,107)
    assert phase(obs,124,tuple(u[k]['rise_mm'] for k in us.TOOLS),
                 tuple(u[k]['blue_rise_mm'] for k in us.TOOLS),p['executed_motion']['last_sent'])!='feed'


def test_one_side_recoil_despite_positive_total_gain():
    o=raised()
    assert phase(o,22,(15,12),(12,10),FEED,(40,40),((40,40),(40,40)))=='settle_feed'
    assert phase(o,23,(15,12),(12,10),(),(40,40),((40,40),(40,40)))=='retained_feed'
    p=packet(o,24,(15,12),(12,10),(),(40,40),((40,40),(40,40)))
    assert read(o,p)['paired_lift']['retained_at']==23
    p=packet(o,30,(15,12),(12,10),(),(40,40),((40,40),(20,20)))
    clue=read(o,p)['paired_lift']
    assert clue['phase']=='catch' and clue['inspect']==['right']
    assert clue['retained_at']==23 and clue['blue_stripe_mm'][1]==[20,20]
