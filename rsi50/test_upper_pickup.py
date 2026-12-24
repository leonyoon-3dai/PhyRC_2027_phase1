"""No simulator or model. Exercise the production handoff and optional recorded S02 inputs."""
import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest

from . import entry05,upper_pickup as up


def test_scope_and_grasp_option():
    assert up.assigned('runs/000040','B','S02')
    for n,lane,kind in [('000039','B','S02'),('000040','A','S02'),('000041','B','S02'),('000040','B','paired')]:
        assert not up.assigned(n,lane,kind)
    pickup=SimpleNamespace(inner_grip=False)
    up.UpperPickup(pickup)
    assert pickup.inner_grip


def test_pending_automatic_entry_is_withheld(tmp_path,monkeypatch):
    monkeypatch.setenv('PHYRC_ULTRA_AB','1')
    monkeypatch.setattr(entry05,'LANE','B')
    class Driver:
        tick=8
        approach=SimpleNamespace(paused=False, route=[], pickup=SimpleNamespace())
        entry=SimpleNamespace(route='LEFT',phase='presentation')
        turn=True
        support=SimpleNamespace(tests={},current={})
        def __call__(self,o):
            self.tick+=1
            self.previous=self.entry.phase
            return np.full((2,9),.05,dtype=np.float32)
    monkeypatch.setattr(entry05.transfer,'grasp_positions',lambda o,p:np.zeros((2,3)))
    w=entry05.FirstWrist.__new__(entry05.FirstWrist)
    w.driver=Driver()
    w.kind='S02'
    w.folder=tmp_path
    w.monitor=entry05.direction.Monitor()
    w.last=w.limbs=w.pair=w.test_frame=w.test_end=None
    w.upper=up.UpperPickup(w.driver.approach.pickup)
    o={'gripper_close_command':np.ones((2,1))}
    w.driver.entry.phase='presentation'
    a,stage,cue,save,stop=w.step(8,o)
    assert np.any(a) and stage=='align' and save and not stop and 'upper_hem' in cue
    w.driver.entry.phase='trajectory_present'
    a,stage,cue,save,stop=w.step(9,o)
    assert not np.any(a) and save and stop and 'withheld' in cue
    assert not w.status['active'] and not w.right_live


def test_live_context_does_not_grant_support():
    u=up.UpperPickup(SimpleNamespace())
    q=dict(stage='align',step=1)
    u.annotate(q)
    assert 'missing' in q['upper_task']
    q['upper_hem']=dict(at=1,R0=dict(yellow={'cameras':[1,4]},side='left'),
        R1=dict(yellow={'cameras':[2,3]},side='right'),linked_pair=None)
    u.annotate(q)
    assert 'manually' in q['upper_task']
    q['upper_hem'].update(linked_pair={'cameras':[1,2]},rise_both=True,blue_rise_both=None)
    u.annotate(q)
    assert 'without confirmed' in q['upper_task']
    q['upper_hem'].update(blue_rise_both=True)
    u.annotate(q)
    assert 'upward curl' in q['upper_task'] and 'support' not in q
    q['step']=2
    u.annotate(q)
    assert 'missing' in q['upper_task']


def test_recorded_b039_real_s02_commands(tmp_path,monkeypatch):
    archive=Path(os.environ.get('PHYRC_AB_ARCHIVE',''))
    trace=archive/'parallel/B/output/rsi50/dev18207_f8d1d9e67573/result/rgbd.hdf5'
    if not trace.is_file():pytest.skip('Set PHYRC_AB_ARCHIVE to verify real inner-grip commands')
    if importlib.util.find_spec('wrist_control') is None:
        monkeypatch.syspath_prepend(str(archive/'code-v22'))
    import h5py
    monkeypatch.setenv('PHYRC_ULTRA_AB','1')
    monkeypatch.setenv('PHYRC_AB_ROUTE','reference')
    monkeypatch.setattr(entry05,'LANE','B')
    old,new=(entry05.FirstWrist('S02',tmp_path/n,None) for n in ('000039','000040'))
    assert old.identity==new.identity and not old.upper and new.upper
    before,after=(w.driver.approach.pickup for w in (old,new))
    with h5py.File(trace,'r') as f:
        def obs(i):
            return {k:f[k][i] for k in ('rgb','depth','depth_valid','grasp_pose_base',
                    'controller_target','joint_position','base_pose_world')}
        # Identical observation history through the first divergent command.
        for i in range(129):
            o=obs(i)
            a,b=before(o),after(o)
            if i<128:np.testing.assert_array_equal(a,b)
        np.testing.assert_allclose((after.goals-before.goals)*1000,[[0,20,0],[0,-20,0]],atol=.001)
        assert a[0,1]<b[0,1] and a[1,1]>b[1,1]
        np.testing.assert_allclose(a,f['actions'][128],atol=1e-5)
        # Old subsequent frames are sensor fixtures only. They do not predict a new outcome.
        u=new.upper
        u.inspect(149,obs(149),new.driver,'lower','pickup',True)
        assert all(x and len(x['cameras'])==2 for x in u.report['backed_yellow'])
        u.inspect(193,obs(193),new.driver,'close','pickup',True)
        assert u.inspect(220,obs(220),new.driver,'test','pickup',False)==(None,False)
        cue,stop=u.inspect(233,obs(233),new.driver,'test','pickup',False)
        assert 'first lift' in cue and not stop and min(u.report['jaw_rise_mm'])>0
        assert 'support' not in u.report
