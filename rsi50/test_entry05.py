"""First-wrist controller selection and handoff. No archive, simulator or model calls."""
from types import SimpleNamespace
import numpy as np
import pytest

from . import actor,entry05,scoop
from .common import lines

def test_explicit_route_and_lane(monkeypatch):
    source=dict(id=2,at=832)
    monkeypatch.setattr(entry05,'LANE','A')
    monkeypatch.delenv('PHYRC_WRIST_PLAN',raising=False)
    assert entry05.pick(source,'late') is None
    monkeypatch.setenv('PHYRC_WRIST_PLAN','05')
    assert scoop.adaptive()
    assert entry05.pick(source,'late')=='parallel'
    assert entry05.pick(dict(id=2,at=787),'late') is None
    assert entry05.pick(source,'early') is None
    assert entry05.pick(None,'early') is None
    monkeypatch.setattr(entry05,'LANE','B')
    assert entry05.pick(None,'early')=='S02'
    assert entry05.pick(None,'late') is None
    assert entry05.pick(source,'early') is None

def test_control_prompt_is_scoped():
    control=entry05.rules(actor.RULES)
    assert 'A restoration or manual takeover disables' not in control
    assert 'A restoration or manual takeover disables' in actor.RULES
    assert 'Do not demand a static opening' in entry05.guidance('A')
    assert 'Require independent evidence' in control
    assert 'No limit on decisions' in control

class Observed:
    def __init__(self):
        self.approach=SimpleNamespace(paused=False,route=[])
        self.turn=True
        self.entry=SimpleNamespace(phase='trajectory_under',route='LEFT')
        self.support=SimpleNamespace(tests={},current={})
        self.previous='presentation'
        self.tick=8
    def __call__(self,o):
        self.tick+=1
        self.previous=self.entry.phase
        return np.zeros((2,9),dtype=np.float32)

def stub(tmp_path,monkeypatch):
    monkeypatch.setattr(entry05.transfer,'grasp_positions',lambda o,p:np.zeros((2,3)))
    w=entry05.FirstWrist.__new__(entry05.FirstWrist)
    w.driver=Observed()
    w.kind='S02'
    w.folder=tmp_path
    w.last=None
    w.monitor=entry05.direction.Monitor()
    w.limbs=w.pair=None
    w.recovery_seen=False
    return w

def test_no_static_direction_requirement_and_live_handoff(tmp_path,monkeypatch):
    w=stub(tmp_path,monkeypatch)
    o={'gripper_close_command':np.ones((2,1))}
    _,stage,_,save,stop=w.step(8,o)
    assert stage=='enter' and save and not stop
    w.driver.entry.phase='test'
    assert not w.step(9,o)[-1]
    w.driver.support.tests['left']=dict(start=9,end=10)
    _,_,cue,save,stop=w.step(10,o)
    assert stop and save and 'retention evidence' in cue
    assert not lines(tmp_path/'controller.jsonl')[-1]['active']
    assert w.test_frame==9

def test_no_right_takeover_or_grip_loss_without_inspection(tmp_path,monkeypatch):
    w=stub(tmp_path,monkeypatch)
    with pytest.raises(ValueError):w.step(0,{})
    o={'gripper_close_command':np.array([[1],[0]])}
    assert w.step(8,o)[-1]
    w.driver.entry.route='RIGHT'
    o['gripper_close_command'][:]=1
    assert w.step(9,o)[-1]

def test_historical_hand_test_is_not_auto_support(tmp_path,monkeypatch):
    w=stub(tmp_path,monkeypatch)
    w.driver.support.tests['left']=dict(start=2,end=8)
    o={'gripper_close_command':np.ones((2,1))}
    result=w.step(8,o)
    assert result[-1] and 'support' not in w.status
    assert actor.support_result(dict(left_state='unknown',right_state='unknown',bilateral_now=False,effect='uncertain'),8)=='check'

def test_paired_only_after_spread(monkeypatch):
    monkeypatch.setattr(entry05,'LANE','A')
    origin=dict(id=5,at=89)
    monkeypatch.setenv('PHYRC_WRIST_PLAN','05')
    assert entry05.pick(origin,'late') is None
    monkeypatch.setenv('PHYRC_WRIST_PLAN','06')
    assert scoop.adaptive() and entry05.pick(origin,'late')=='paired'
    assert entry05.pick(dict(id=5,at=155),'late') is None
    assert entry05.pick(origin,'early') is None
    assert entry05.pick(None,'late') is None
    assert entry05.pick(dict(id=2,at=832),'late')=='parallel'
    monkeypatch.setattr(entry05,'LANE','B')
    assert entry05.pick(origin,'late') is None
    monkeypatch.setenv('PHYRC_WRIST_PLAN','05')
    assert entry05.pick(None,'early')=='S02'

def test_paired_probe_and_rise_require_inspection(tmp_path,monkeypatch):
    w=stub(tmp_path,monkeypatch)
    w.kind='paired'
    w.driver.tick=0
    o={'gripper_close_command':np.ones((2,1))}
    for i,phase in enumerate(('paired_probe','paired_lower','trajectory_under',
                              'trajectory_pocket','trajectory_rise','trajectory_rise')):
        w.driver.entry.phase=phase
        _,stage,cue,save,stop=w.step(i,o)
        assert stage==('align' if i<2 else 'enter')
        assert bool(cue)==(i in (0,1,2,4))
        assert save==(i in (1,2,3,4))
        assert not stop
        if i==4:assert 'Pending rise' in cue
    assert not actor.approved_rise({'wrap_evidence':'unresolved'})
    assert not actor.approved_rise({'wrap_started':True,'wrap_evidence':' '})
    assert actor.approved_rise({'wrap_started':True,'wrap_evidence':'test only'})
    assert 'wrap_started' not in actor.ACT['properties']
