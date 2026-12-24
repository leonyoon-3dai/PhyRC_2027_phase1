"""Full diagnostic cycles. No inference, simulator or live service calls."""
from types import SimpleNamespace
import numpy as np
import pytest
from . import restore_policy as rp, common as c
from .restore_check import _snapshot,_change,RestoreCheck


def trial(tmp_path,monkeypatch):
    original=RestoreCheck(tmp_path,None)
    original.log=tmp_path/'restore-comparison.jsonl'
    original.parent=_snapshot(710,sense(0))
    monkeypatch.setattr(rp,'RestoreCheck',lambda *args:original)
    return rp.RestorePolicy(tmp_path,dict(stage='wrists'),None)

def sense(j):
    return dict(wearer=dict(source='reset',jaw_W=[[j,0,0],[10,0,0]],
        tips_right_left_W=[[0,0,0],[20,10,0]],wrists_right_left_W=[[0,10,0],[30,10,0]]))

def decision(i,match='comparable',status='untried',basis='pending'):
    return dict(at=i,restore_action=status,restore_basis=basis,opening_match=match,
       opening_evidence='visible upper layer',probe_goal='does corner follow?',goal_evidence='blocked',
       goal_delta='stalled',restore_check='grips match',restore_grips='untested' if not i else 'both_follow',
       intent='check left coupling',effect='initial' if not i else 'uncertain',close_run=False)
MOVE=np.zeros((2,9)); MOVE[0,1]=.04
SEGMENTS=[dict(robots=MOVE.tolist(),steps=1)]
def cycle(r,d,mm):
    packet=dict(closed=[[1],[1]])
    r.observe(d['at'],sense(mm),packet)
    assert not rp.error(d,packet['restore_test'])
    r.record(d['at'],d,'check',SEGMENTS)
    r.executed(MOVE)
    return packet

def test_geometry_changed_recovery_does_not_validate_original(tmp_path,monkeypatch):
    r=trial(tmp_path,monkeypatch)
    ds=[decision(0,'changed'),decision(1,'changed','different'),decision(2,'changed','worked','new_local')]
    first=cycle(r,ds[0],0)
    second=cycle(r,ds[1],2)
    assert second['restore_test']['pending']['at']==0
    assert not (tmp_path/'probe.json').exists()
    pkt=cycle(r,ds[2],4)
    assert pkt['restore_test']['first_observation']['opening']=='changed'
    assert rp.error(dict(ds[2],restore_basis='original'),pkt['restore_test'])
    assert r.verified['baseline']=='new_local' and r.verified['original_mismatch']['at']==0
    assert [x['probe']['at'] if x['probe'] else None for x in c.lines(tmp_path/'restore-tests.jsonl')]==[None,0,1]
    assert pkt['restore_comparison']['vs_previous']['wristward_mm']=={'left':[2.,0.],'right':[0.,0.]}
    commands=[dict(step=i,action=MOVE.tolist()) for i in range(3)]
    rp.validate(tmp_path,ds,commands)
    # A stopped, never accepted decision may leave a last observation at the terminal boundary.
    r.observe(3,sense(6),{})
    commands.append(dict(step=3,action=None))
    rp.validate(tmp_path,ds,commands)
    commands[1]['action']=np.zeros((2,9)).tolist()
    with pytest.raises(ValueError):rp.validate(tmp_path,ds,commands)

def test_restored_probe_independent_from_wrist_and_goal(tmp_path,monkeypatch):
    r=trial(tmp_path,monkeypatch)
    d0=decision(0)
    p=cycle(r,d0,0)
    assert rp.error(dict(d0,restore_grips='both_follow'),p['restore_test'])
    d1=decision(1,'comparable','worked','original')
    pkt=cycle(r,d1,5)
    assert r.verified['baseline']=='original'
    assert c.lines(tmp_path/'restore-tests.jsonl')[-1]['goal']=='stalled'
    for change in [dict(restore_grips='unclear'),dict(opening_match='hidden'),dict(restore_basis='pending'),
                   dict(restore_basis='new_local'),dict(effect='slipped')]:
        assert rp.error(dict(d1,**change),pkt['restore_test'])
    for flag in ('command_sent','closed','jaw_motion'):
        assert rp.error(d1,dict(pkt['restore_test'],**{flag:False}))
    rp.validate(tmp_path,[d0,d1],[dict(action=MOVE.tolist())])

def test_blocked_command_cannot_validate_passive_drift(tmp_path,monkeypatch):
    r=trial(tmp_path,monkeypatch)
    pkt=dict(closed=[[1],[1]])
    r.observe(0,sense(0),pkt)
    r.record(0,decision(0),'check',SEGMENTS)
    r.executed(np.zeros((2,9)))
    r.observe(1,sense(3),pkt)
    d=decision(1,'comparable','worked','original')
    assert rp.error(d,pkt['restore_test'])
    assert not r.verified

def test_no_wrist_motion_from_lateral_feed():
    change=_change(_snapshot(2,sense(18)),_snapshot(1,sense(0)))
    assert change['wristward_mm']['right'][0]==0

def test_neutral_settling_is_not_an_extra_intervention():
    rest=dict(robots=np.zeros((2,9)).tolist(),steps=9)
    assert not rp.multiple_moves(SEGMENTS+[rest])
    assert rp.multiple_moves(SEGMENTS+[rest]+SEGMENTS)
