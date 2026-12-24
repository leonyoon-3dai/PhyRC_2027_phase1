"""Closed-only independent contact checks. No simulator or model access."""
from pathlib import Path
from types import SimpleNamespace
import json
import os
import h5py
import pytest

from . import arm_evidence as ae,bilateral as gate,repinch_diagnostic as diag
from .test_arm_evidence import environment
from .test_upper_exchange import change,setup
from .test_forearm_preview import prepare


def contact(p):
    p.update(event='observed',stage='wrists')
    p['actual']['wrist_view']=[dict(cloth_px_within63mm=500)]*2
    p['upper_hem']=dict(at=p['step'],R0=dict(normal_mm=58.,yellow=dict(normal_mm=60.,cameras=[1,3])))


def probe(t=2):
    return dict(stage='wrists',bilateral_now=False,arms_bearing=False,arm_response='uncertain',
                effect='progress',segments=[dict(steps=4,robots=[[0]*9,[.04]+[0]*8]),
                dict(steps=6,robots=[[0]*9,[0]*9])])


def arranged(env):
    v,r,_,_,_=env
    a,p=setup(env)
    v.arm.repinch[0]=dict(at=0,before_mm=100)
    v.arm.transferred=True
    r.update(tool='unknown',event='unknown',unloaded=False,lower_free='unknown',
             exchange_site='unknown',R0_upper_linked=True)
    contact(p)
    return a,p


@pytest.mark.parametrize('interrupted',[False,True])
def test_separate_isolated_probe_then_independent_opposite_unload(environment,interrupted):
    v,r,calls,sample,frames=environment
    a,p=arranged(environment)
    assert prepare(a,p)['status']=='unverified'
    assert v.arm.repinch[0]['diagnostic'] and 'tested' not in v.arm.repinch[0]
    assert not gate.check(probe(),p)
    assert gate.check(change(2,0,-1),p)
    assert gate.check(dict(probe(),arms_bearing=True,bilateral_now=True),p)
    assert not (v.folder/'single-support.jsonl').exists()
    sample(3,17)
    sample(4,17)
    for k in (3,4):
        frames[k]['jaws'][1,0]=.006
        v.frames[k][1][1,0]=.006
    dict(v.arm.ring)[3]['travel']=[False,True]
    frames[3]['previous_action'][1,0]=.04
    if interrupted:
        # A pause for the neutral tail grants no second movement.
        diag.update(v.arm,dict(p,step=3,upper_hem=dict(p['upper_hem'],at=3)),dict(status='pending'),None)
        assert not v.arm.repinch[0].get('diagnostic')
    p['step']=4
    contact(p)
    r.update(before=2,moved=3,tool='R1',event='unload',unloaded=True,lower_free='R1',
             exchange_site='outer_upper',R1_upper_linked=True)
    assert prepare(a,p)['status']=='confirmed'
    assert v.arm.repinch[0]['tested']==4
    opening=change(4,0,-1)
    assert not gate.check(opening,p) and not v.check(4,opening,p,[])
    ae.validate(v.folder,None,opening,0)
    assert len(calls)==2


def test_opposite_diagnostic_is_symmetric(environment):
    v,r,_,_,_=environment
    a,p=arranged(environment)
    prepare(a,p)
    b=p['bilateral_check']
    p['upper_hem']['R1']=p['upper_hem'].pop('R0')
    b['exchange']['repinch']={'R1':dict(at=0,before_mm=100)}
    v.arm.repinch={1:b['exchange']['repinch']['R1']}
    view=dict(b['forearm_preview'],R1_upper_linked=True,moved_tools=['R1'])
    dict(v.arm.ring)[1]['travel']=[False,True]
    diag.update(v.arm,p,view,None)
    assert v.arm.repinch[1]['diagnostic']
    d=probe()
    d['segments'][0]['robots'].reverse()
    assert not gate.check(d,p)
    assert gate.check(change(2,-1,0),p)


@pytest.mark.parametrize('bad',['unsettled','lost','nolink','single_view','incomplete','slip',
                                'mixed','uncontracted','missing_contact','restore','stale'])
def test_no_closed_partner_motion_without_current_contact(environment,bad):
    v,r,_,_,_=environment
    a,p=arranged(environment)
    if bad=='unsettled':r['settled']=False
    if bad=='lost':r['remaining_secure']=False
    if bad=='nolink':r['R0_upper_linked']=False
    if bad=='single_view':p['upper_hem']['R0']['yellow']['cameras']=[3]
    if bad=='incomplete':r['exchange_evidence']=' '
    if bad=='slip':p['event']='possible grip loss'
    if bad=='mixed':dict(v.arm.ring)[1]['travel'][1]=True
    if bad=='uncontracted':p['actual']['finger_origin_spacing'][0]=120.
    if bad=='missing_contact':p['actual']['wrist_view']=[]
    if bad=='restore':p.update(restore_from={'parent_id':35},memory={'restore_checked':False})
    if bad=='stale':p['upper_hem']['at']=1
    prepare(a,p)
    assert not v.arm.repinch[0].get('diagnostic') and gate.check(probe(),p)
    assert not gate.check(dict(probe(),close_run=True,segments=[]),p)


def test_diagnostic_limits_and_revocation(environment):
    v,r,_,sample,_=environment
    a,p=arranged(environment)
    prepare(a,p)
    for key in ('load_test','settled_both','bilateral_now','arms_bearing','use_pickup_transport','lift_probe'):
        assert gate.check(dict(probe(),**{key:True}),p)
    d=probe()
    d['segments'][0]['robots'][0][2]=.01
    assert gate.check(d,p)
    d=probe()
    d['segments'].pop()
    assert gate.check(d,p)
    d=probe()
    d['segments'][1]['robots'][1][8]=-1.
    assert gate.check(d,p)
    for goal in ([0,0,0,-5,0,0,5,0],[1,0,0,-5,0,0,5,6],[0,0,0,-5,0,0,5,6]*2):
        assert gate.check(dict(probe(),segments=[],jaw_goal_W_mm=goal),p)
    sample(3,17)
    p['step']=3
    contact(p)
    p['memory']['near_cloth']=[False,True]
    prepare(a,p)
    assert not v.arm.repinch[0].get('diagnostic') and gate.check(probe(),p)


def test_closed_restore_can_test_both_before_own_recheck(environment):
    v,r,_,_,_=environment
    a,p=arranged(environment)
    v.arm.repinch.clear()
    v.arm.transferred=False
    v.arm.origin=None
    v.confirmed.clear()
    p.update(restore_from=dict(parent_id=35,parent_step=299),
             lessons=[dict(operator_update='new test',recheck_repinch='R0')],
             memory=dict(restore_checked=False))
    prepare(a,p)
    assert not v.arm.repinch and not gate.check(probe(),p)
    assert p['bilateral_check']['recheck_repinch']=='R0'
    p['memory']['restore_checked']=True
    v.arm.origin=2
    prepare(a,p)
    assert v.arm.repinch[0]==dict(at=2,restored=True,before_mm=None)
    assert gate.check(probe(),p) and gate.check(change(2,0,-1),p)
    move=probe()
    move['segments'][0]['robots'].reverse()
    assert not gate.check(move,p)


def test_opposite_report_alone_cannot_promote(environment):
    v,r,_,_,_=environment
    a,p=arranged(environment)
    prepare(a,p)
    view=dict(p['bilateral_check']['forearm_preview'],moved_tools=['R1'],status='confirmed',
              tool='R1',event='unload',unloaded=True)
    dict(v.arm.ring)[1]['travel']=[False,True]
    for row in (dict(at=0,before_mm=100),dict(at=0,before_mm=100,diagnostic=True,diagnostic_at=1)):
        v.arm.repinch[0]=row
        diag.update(v.arm,p,view,None)
        assert 'tested' not in row


def test_a035_contact_replay_and_actual_rejected_goals():
    home=os.getenv('PHYRC_AB_ARCHIVE')
    if not home:pytest.skip('No local replay')
    job=Path(home)/'runs/000035'
    if not (job/'verified.json').exists():pytest.skip('No closed A035')
    launch=json.loads((job/'launch.json').read_text())
    trace=Path(home)/'A/output/rsi50'/launch['run']/'result/rgbd.hdf5'
    if not trace.is_file():pytest.skip('No public trace')
    expected={299,316,347,375}
    accepted=[]
    with h5py.File(trace,'r') as f:
        for now in (299,316,327,347,362,375,387,394):
            paths=list(job.glob(f'operator/{now:07}-*/*/prompt.txt'))
            p=json.loads(paths[0].read_text().split('\nULTRA_OPERATOR_INPUT\n')[-1])
            b=p['bilateral_check']
            v=b['forearm_preview']
            review=json.loads((job/f'forearm-preview/{now:07}/audit.json').read_text())
            assert not review['confirmed'] and v['status']=='unverified'
            keys=('gripper_close_command','fingertip_origin_distance','previous_action')
            arm=SimpleNamespace(ring=[(t,ae.sensors({k:f[k][t] for k in keys}))
                           for t in range(v['before'],now+1)],
                           repinch={0:b['exchange']['repinch']['R0']})
            diag.update(arm,p,v,None)
            assert bool(arm.repinch[0].get('diagnostic'))==(now in expected)
            assert 'tested' not in arm.repinch[0] and gate.check(change(now,0,-1),p)
            for file in paths:
                raw=json.loads((file.parent/'response.json').read_text())
                goal=raw.get('jaw_goal_W_mm')
                if goal and not any(goal[:3]) and any(goal[3:6]):
                    assert not gate.check(raw,p)
                    accepted.append(now)
    assert sorted(accepted)==[299,347,375]
