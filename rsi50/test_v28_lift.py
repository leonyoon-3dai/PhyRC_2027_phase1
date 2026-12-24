"""The overhead assignment changes questions only, including on a fresh restore."""
import json
import os
from pathlib import Path

import pytest
from . import paired_lift as lift,upper_strategy as us,upper_hem
from .test_upper_v27_lift import packet,BOTH,FEED,read


def mission(obs,*args,**kwargs):
    p=packet(obs,*args,**kwargs)
    p['lessons'][0]['upper_mission']=lift.MISSION
    return p


def context(obs,t,z,blue,sent=(),pending=False):
    p=mission(obs,t,z,blue,sent,restore_from=dict(parent_lane='A',parent_id=36,parent_step=83),
              memory=dict(restore_checked=not pending),lane='B',job=50)
    p['actual']=dict(wearer=dict(source='reset',tips_right_left_W=[[0,0,13],[0,0,21.3]]))
    return p


def test_restore_probes_pair_without_inheriting_a_hold():
    o=upper_hem.Observer()
    p=context(o,0,(45.8,-8.1),(0,0),pending=True)
    p['wrap_context']['pair']=False
    e=read(o,p)
    assert e['upper_mission']==lift.MISSION and e['focus']=='check_lift'
    assert e['paired_lift']['jaw_minus_tip_z_mm']==[24.5,-21.1]
    assert 'R0 and R1 together' in p['upper_test']['next_check']
    assert not us._secure(p,p['bilateral_check'],'R1')
    assert us.exchange_order(dict(segments=[dict(robots=[[0]*8+[-1],[0]*9])]),p)
    p=context(o,15,(57,8),(9,13),BOTH,True)
    assert read(o,p)['paired_lift']['phase']=='settle_lift'
    p=context(o,18,(57,8),(9,13))
    assert read(o,p)['focus']=='check_lift'
    assert 'lower right' in p['upper_test']['next_check']
    p=context(o,27,(63,21),(15,25),BOTH)
    assert read(o,p)['focus']=='settle_lift'
    e=read(o,context(o,34,(63,21),(15,25)))
    assert e['focus']=='check_feed' and e['paired_lift']['since']==0


def test_pending_restore_never_proposes_feed_or_inherits_motion():
    o=upper_hem.Observer()
    read(o,context(o,0,(45,13),(0,0),pending=True))
    p=context(o,10,(57,28),(12,14),BOTH,True)
    p['bilateral_check']['forearm_preview']=dict(at=10,settled=True,status='unverified')
    assert read(o,p)['focus']=='settle_lift'
    assert 'before elbow feed' in p['upper_test']['next_check']
    p=context(o,12,(57,28),(12,14),pending=True)
    p['history']=[dict(restore_action='failed')]
    assert not read(o,p).get('paired_lift')
    assert o.paired_lift is None


def test_counterproductive_drift_not_repeated_as_a_fresh_lift_or_feed():
    o=upper_hem.Observer()
    read(o,mission(o,1))
    p=mission(o,10,(.2,.1),(.3,.2),BOTH)
    assert read(o,p)['paired_lift']['shortfall']=='no effective paired rise'
    assert 'Do not repeat' in p['upper_test']['next_check']
    assert read(o,mission(o,12,(.2,.1),(.3,.2)))['focus']=='resolve'
    assert read(o,mission(o,21,(14,14),(10,13),BOTH))['focus']=='settle_lift'
    assert read(o,mission(o,30,(14,14),(10,13)))['focus']=='check_feed'
    p=mission(o,31,(14,14),(10,13),FEED,(1,.5))
    assert read(o,p)['paired_lift']['shortfall']=='no effective elbowward travel'


def test_new_catch_after_positive_retained_feed_is_relative_to_same_front():
    o=upper_hem.Observer()
    read(o,mission(o,1))
    read(o,mission(o,5,(10,12),(10,13),BOTH))
    read(o,mission(o,12,(10,12),(10,13)))
    read(o,mission(o,21,(10,12),(10,13),FEED,(28,28),((20,20),(20,20))))
    assert read(o,mission(o,25,(10,12),(10,13),(),(28,28),((20,20),(20,20))))['paired_lift']['phase']=='retained_feed'
    p=mission(o,35,(10,12),(10,13),FEED,(55,55),((20,20),(40,40)))
    row=read(o,p)['paired_lift']
    assert row['phase']=='catch' and row['inspect']==['left']
    assert 'relative slack' in p['upper_test']['next_check']


def test_nonconcurrent_side_pulls_do_not_accumulate_into_paired_rise():
    o=upper_hem.Observer()
    read(o,mission(o,1))
    read(o,mission(o,5,(10,0),(9,0),('R0.lift+',)))
    read(o,mission(o,10,(10,12),(9,11),('R1.lift+',)))
    assert read(o,mission(o,13,(10,12),(9,11)))['focus']=='resolve'


def test_guard_and_mode_separation():
    o=upper_hem.Observer()
    p=mission(o,1)
    for mode in ('independent','active_test'):assert us.prepare(p,mode,o) is None
    p['bilateral_check']['exchange']['repinch']={'R0':dict(at=1)}
    assert read(o,p)['focus']=='test_capture'
    p=mission(o,3)
    p['wrap_context']['exposed']=['left']
    assert read(o,p)['focus']=='recover'
    p=mission(o,4)
    p['bilateral_check']['forearm_preview']=dict(at=4,status='confirmed',tool='R1',lower_free='R1',
        exchange_site='outer_upper',event='unload',R1_upper_linked=True)
    assert read(o,p)['focus']=='trace'
    p=mission(o,6,closed=[[1],[0]])
    assert read(o,p)['focus']=='reacquire'


def test_archived_a036_at_83_first_probe():
    root=os.getenv('PHYRC_AB_ARCHIVE')
    if not root:pytest.skip('Optional closed archive')
    d=Path(root)/'runs/000036'
    if not (d/'closed.json').exists():pytest.skip('Requires closed A036')
    f=next((d/'operator').glob('0000083-*/*/prompt.txt'))
    old=json.loads(f.read_text().split('ULTRA_OPERATOR_INPUT\n')[-1])
    o=upper_hem.Observer()
    p=context(o,0,[x[2] for x in old['actual']['wearer']['jaw_W']],(0,0),pending=True)
    p['actual']=old['actual']
    p['upper_hem']=o.last=dict(old['upper_hem'],at=0,previous_at=None)
    p['wrap_context']['pair']=False
    row=read(o,p)
    assert row['focus']=='check_lift'
    assert row['paired_lift']['below_tip']==['right']
    assert row['paired_lift']['jaw_minus_tip_z_mm']==[24.5,-21.1]
    assert not p['bilateral_check'].get('independent_pair')


def test_occluded_left_arm_preserves_local_trim_travel_without_credit():
    o=upper_hem.Observer()
    def scene(t,rise,advance,sent=()):
        p=mission(o,t,(rise,rise),(rise,rise),sent,(advance,advance),((0,None),(advance,advance)))
        for k in lift.TOOLS:p['upper_hem'][k]['yellow']['along_mm']=60+advance
        return p
    read(o,scene(1,0,0))
    read(o,scene(13,14,0,BOTH))
    read(o,scene(24,14,0))
    p=scene(35,14,18,FEED)
    out=read(o,p)['paired_lift']
    assert out['phase']=='resolve' and out['local_follow_only']==['left']
    assert out['local_trim_axis_mm']==[18,18] and 'retained_at' not in out
    assert 'alternate view' in p['upper_test']['next_check']
