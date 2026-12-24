from types import SimpleNamespace
import pytest
from . import left_transfer as lt


def packet(lane='A'):
    h=dict(operator_update='HITL',upper_mission='overhead-v28',retain_wrap=True,
           post_wrap_only=True,left_priority=True,rear_entry=True,exchange_goal='R1')
    return dict(step=24,stage='wrists',lane=lane,lessons=[h],closed=[[1],[1]],
                wrap_context={'pair':True},upper_test=dict(focus='paired_lift'),
                overhead_strategy=dict(focus='elbow_transfer'),
                rear_route=dict(phase='loaded'),
                bilateral_check={'exchange':{'repinch':{}}},
                elbow_transfer=dict(phase='diagonal',advice='both forward'),
                forearm_progress=dict(at=24,left=dict(blue_front_mm=100,length_mm=250,
                    delta_mm=dict(blue_front_mm=0,upper_mm=15)),
                    right=dict(blue_front_mm=160,length_mm=285,
                    delta_mm=dict(blue_front_mm=10,upper_mm=12))),
                history=[dict(wrap_test='feed')])


@pytest.mark.parametrize('lane,mode',[('A','left_feed'),('B','center_exchange')])
def test_fresh_restore_does_not_inherit_support(tmp_path,lane,mode):
    a=SimpleNamespace(folder=tmp_path,wrist_mode='adaptive')
    p=packet(lane)
    p.update(restore_from={'parent_step':256},memory={'restore_checked':False})
    lt.begin(a,p)
    ev={}
    lt.prepare(a,p,ev)
    assert ev['focus']==p['upper_test']['focus']==p['overhead_strategy']['focus']==mode
    assert 'First verify' in p['upper_test']['next_check']
    assert p['elbow_transfer']['phase']==mode
    assert not p['front_feed']['active']
    assert p['left_transfer']['response']==dict(left='landmark_only',right='advance_candidate')
    assert p['left_transfer']['fractions']['left']['blue_front_mm']==.4
    assert not p['bilateral_check'].get('independent_pair')
    lt.record(a,p,dict(wrap_test='feed'))
    assert (tmp_path/'left-decisions.jsonl').exists()


def test_scope_and_regrip(tmp_path):
    a=SimpleNamespace(folder=tmp_path,wrist_mode='independent')
    p=packet('B')
    lt.begin(a,p)
    assert 'left_transfer' not in p
    a.wrist_mode='adaptive'
    p['lessons'][0]['left_priority']=False
    lt.begin(a,p)
    assert 'left_transfer' not in p
    p['lessons'][0]['left_priority']=True
    lt.begin(a,p)
    p['bilateral_check']['center_exchange']=dict(stage='linked')
    lt.prepare(a,p,None)
    assert p['left_transfer']['mode']=='left_feed'
    d=dict(wrap_test='feed',stage='wrists',jaw_goal_W_mm=[0,0,0,0,-20,-8,10,7])
    assert 'Right-only' in lt.check(d,p)
    assert lt.check(dict(d,changed_premise='relieve opposing fold'),p) is None


def test_disagreement_and_occlusion_are_not_success():
    assert lt.response(dict(delta_mm=dict(blue_front_mm=20,lower_mm=-10)))=='mixed'
    assert lt.response(dict(delta_mm=dict(blue_front_mm=20)))=='unresolved'
    assert lt.response(dict(delta_mm=dict(blue_front_mm=-10,stripe_start_mm=-10)))=='retreat_candidate'
    assert lt.response({})=='unresolved'
