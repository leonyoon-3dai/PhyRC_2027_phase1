"""Plan 03 checks without a live simulator, publisher or model."""
import numpy as np
import pytest
from . import scoop,supervisor,actor

def bands(low,high,gap):
    return dict(wearer=dict(tip_sections=dict(left=dict(at_tip20=dict(
        lips_minus_tip_W=[[0,255,low],[0,292,high]],signed_gap_30deg=gap,two_robot_fraction=1.0)))))

def test_separation_is_not_clearance():
    r=scoop.assessment(bands(69,81,-14),bands(65,84,-23))
    assert r['wider_but_worse_direction']==['left']
    assert not r['current']['left']['aligned']
    assert scoop.new_strategy_needed(dict(effect='ineffective',request_review=False,restore_action='worked'),r,None)
    assert scoop.openings(bands(-12,43,41))['left']['aligned']
    assert not scoop.openings(bands(-12,43,-1))['left']['aligned']
    assert scoop.openings(dict(wearer=None))=={}

@pytest.mark.parametrize('lane,enabled',[('A',False),('B',True)])
def test_visibility_change(tmp_path,monkeypatch,lane,enabled):
    # This test isolates the old plan, even when invoked by an 05/06 worker.
    monkeypatch.delenv('PHYRC_A_PLAN',raising=False)
    monkeypatch.delenv('PHYRC_WRIST_PLAN',raising=False)
    monkeypatch.setenv('PHYRC_B_PLAN','03')
    monkeypatch.setenv('PHYRC_LANE',lane)
    e=supervisor.Evidence(tmp_path)
    assert e.plan03==enabled
    e.consulted_near=True
    monkeypatch.setattr(supervisor.policy,'follows',lambda obs,j:True)
    monkeypatch.setattr(supervisor,'proximity',lambda obs,*args:dict(left=obs['view']))
    def observe(i,view,depth=False,before=False):
        return e.observe(i,{'view':view,'rgb':None},None,None,{'left':depth},{'left':before})
    assert observe(1,'straddle')
    assert not observe(2,'hidden')
    assert bool(observe(3,'straddle'))!=enabled
    assert observe(4,'straddle',True)
    e.held='left'
    assert observe(5,'hidden',False,True)
    if enabled:assert observe(6,'above')
    assert observe(7,'straddle')

def test_distinct_reference_clock(monkeypatch):
    called=[]
    monkeypatch.setattr(actor,'frames',lambda f,k:dict(simulation_time_s=f['simulation_time_s'][k]))
    monkeypatch.setattr(actor.wrist_recheck,'_calibrate',lambda c,i,x:called.append((i,x)))
    initial=dict(simulation_time_s=1.525,rgb='original')
    f={'simulation_time_s':1.50833+np.arange(36)/20}
    actor.calibrate_branch(None,initial,f,[1,11,21])
    assert called[0][0]==dict(rgb='original') and initial['simulation_time_s']==1.525
    f['simulation_time_s'][11]+=.02
    with pytest.raises(ValueError):actor.calibrate_branch(None,initial,f,[1,11,21])
