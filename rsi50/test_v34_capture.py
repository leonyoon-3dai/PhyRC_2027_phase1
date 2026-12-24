"""Offline public spacing and two-camera evidence. No actor or service calls."""
from types import SimpleNamespace

import pytest

from . import seated_capture as sc


def tick(arm,t,gaps,z=0,cloth=0,link=False):
    for k,g in enumerate(gaps,t-len(gaps)+1):
        arm.ring[k]=dict(closed=[True,True],release=[False,False],gap_mm=[65,g],
                         travel=[False,k==4])
    row=dict(at=0,before_mm=188.8)
    if link:row['tested']=t
    v=dict(at=t,before=3,motion_end=4,moved_tools=['R1'],settled=True,status='unverified',
           R1_upper_linked=True,center_linked=True,remaining_secure=True,R0_anchor=True,
           center_a='R1_wrist',center_b='R0_head',center_evidence='blue',exchange_evidence='upper')
    return dict(step=t,lane='B',job=57,wrist_mode='adaptive',closed=[[1],[1]],
        lessons=[dict(direct_center=True,working_support=True,seated_close=True)],
        actual=dict(wearer=dict(source='reset',jaw_W=[[-100,-80,0],[20,-90,z]])),
        upper_hem=dict(at=t,previous_at=3,R1={},right_candidates=[dict(cameras=[2,3],
            right_W_mm=[20,-90,cloth],peer_W_mm=[21,-89,cloth])]),
        bilateral_check=dict(exchange=dict(repinch=dict(R1=row)),forearm_preview=v,
            center_exchange=dict(stage='linked' if link else 'test_capture',near_target=True)))


def probe():
    return dict(stage='wrists',wrap_test='capture',segments=[
        dict(robots=[[0]*9,[0,0,0,.1]+[0]*5],steps=5),
        dict(robots=[[0]*9,[0]*9],steps=8)])


def test_neutral_until_spacing_settles():
    arm=SimpleNamespace(ring={})
    p=tick(arm,3,[49.494,48.978,48.578])
    sc.prepare(p,arm)
    assert p['seated_capture']['phase']=='settle'
    assert sc.check(probe(),p)
    assert not sc.check(dict(probe(),segments=probe()['segments'][1:]),p)
    assert not sc.check(dict(close_run=True),p)
    p=tick(arm,8,[47.196,47.191,47.188])
    sc.prepare(p,arm)
    assert not sc.check(probe(),p)
    d=probe()
    d['segments'][0]['robots'][0][0]=.1
    assert sc.check(d,p)


@pytest.mark.parametrize('cloth,link,phase',[(0,True,'branch'),(18,False,'change'),(18,True,'linked')])
def test_tested_alone_never_justifies_feed(cloth,link,phase):
    arm=SimpleNamespace(ring={})
    sc.prepare(tick(arm,3,[57]*3),arm)
    p=tick(arm,7,[57]*4,z=18,cloth=cloth,link=link)
    sc.prepare(p,arm)
    assert p['seated_capture']['phase']==phase
    assert bool(sc.check(probe(),p))==(phase!='linked')
    assert not sc.check(dict(close_run=True),p)
    assert ('tested' in p['bilateral_check']['exchange']['repinch']['R1'])==link
    if phase=='change':
        assert not sc.check(dict(probe(),changed_premise='Expose the missing view.'),p)


def test_inapplicable_and_unresolved():
    arm=SimpleNamespace(ring={})
    p=tick(arm,3,[57]*3)
    for opt in (dict(lane='A'),dict(job=56),dict(job=58),dict(wrist_mode='independent'),
                dict(lessons=[]),dict(closed=[[1],[0]])):
        q=dict(p,**opt)
        sc.prepare(q,arm)
        assert 'seated_capture' not in q
    sc.prepare(p,arm)
    for t in (7,11):
        q=tick(arm,t,[57]*4)
        q['upper_hem']['right_candidates']=[]
        arm.ring[t-3]['travel'][1]=True
        q['bilateral_check']['forearm_preview'].update(before=t-4,motion_end=t-3)
        sc.prepare(q,arm)
        assert q['seated_capture']['phase']==('change' if t==7 else 'branch')
