"""Public geometry, pre-command gate and cross-lane isolation."""
import numpy as np
import pytest
from participant.score_first import facing
from . import actor,direction,scoop

def sector(dot,x=0):
    return facing.Section(np.array([[.10,-.01],[.10,.02]]),np.array([dot,np.sqrt(1-dot**2)]),
                          -.01,.02,x-.009,x+.009)

def observation(*parts):
    return direction.describe(parts,np.zeros(3),np.array([1.,0.]))

def decision(**kw):
    d=dict(stage='align',advance_to_hand=True,target_hand='left',use_pickup_transport=False,
           close_run=False,bilateral_now=False,mouth='toward',edge_evidence='R0 and R1 blue inside',
           both_views=True,path_clear=True)
    d.update(kw)
    return d

def monitor(*parts):
    m=direction.Monitor()
    m.front=np.array([0.,1.,0.])
    m.sides=dict(left=observation(*parts),right=observation(None))
    return m

def test_sign_and_location():
    assert observation(None)['face']=='unknown'
    assert observation(sector(.25))['face']=='oblique'
    assert observation(sector(-.88))['face']=='toward'
    assert observation(sector(.85),sector(-.93,.02))['face']=='mixed'
    far=observation(sector(.99,.17))
    assert far['outward_only'] and far['face']=='unknown'
    assert far['nearest'][0]['dx']==170

def test_two_robot_and_path_checks():
    for part in (sector(.88),sector(.12)):
        assert monitor(part).reason(decision())
    assert monitor(sector(.95),sector(-1,.02)).reason(decision())
    for m in (monitor(None),monitor(sector(-1))):
        assert not m.reason(decision())
        assert m.reason(decision(target_hand='none'))
        assert m.reason(decision(mouth='unknown'))
        assert m.reason(decision(edge_evidence=''))
        assert m.reason(decision(both_views=False))
        assert m.reason(decision(path_clear=False))

def test_straight_push_and_recovery():
    m=monitor(sector(.9))
    a=np.zeros((2,9))
    d=decision(advance_to_hand=False,mouth='away')
    assert m.motion(d,a,np.array([[0,-.05,0]]*2))
    assert m.motion(d,a,np.array([[0,0,.03]]*2))
    a[:,7]=.0001
    assert m.motion(d,a,np.array([[0,-.05,0]]*2))
    for v in ([[0,0,.03],[0,0,-.03]],[[0,.05,0]]*2,[[.04,0,0]]*2,[[0,0,0]]*2):
        assert not m.motion(d,a,np.array(v))
    assert not m.reason(decision(advance_to_hand=False,stage='enter',mouth='away'))
    assert not m.reason(decision(close_run=True))
    assert not m.reason(decision(advance_to_hand=False,bilateral_now=True,left_state='held',
                                 right_state='held',stage='arms'),True,True)

def test_evidence_changes_interrupt_approach(monkeypatch):
    m=direction.Monitor()
    pair=np.array([[.0,0.,0.],[.4,0.,0.]])
    limbs=np.stack([pair,pair+[0,.1,0],pair+[0,.2,0]],axis=1)
    jaw=pair
    def tick(i,part):
        monkeypatch.setattr(facing,'sections',lambda *a,**kw:[part])
        m.observe(i,{},jaw,limbs,pair)
    tick(0,sector(-.99,-.2))
    assert m.changed and not m.reason(decision())
    tick(1,None)
    assert not m.changed and m.last['left']['face']=='toward' and m.sides['left']['face']=='unknown'
    tick(2,sector(.99,-.2))
    assert m.changed and m.reason(decision()) and m.last['left']['at']==2
    tick(3,sector(.99,-.2))
    assert not m.changed and m.last['left']['at']==3

def test_lane_and_schema(monkeypatch):
    monkeypatch.setenv('PHYRC_A_PLAN','04')
    monkeypatch.setenv('PHYRC_LANE','A')
    assert direction.enabled() and scoop.adaptive() and not scoop.enabled()
    assert 'advance_to_hand' in direction.schema(actor.ACT)['required']
    monkeypatch.setenv('PHYRC_LANE','B')
    monkeypatch.setenv('PHYRC_B_PLAN','03')
    assert not direction.enabled() and scoop.enabled()
    assert 'advance_to_hand' not in actor.ACT['required']
