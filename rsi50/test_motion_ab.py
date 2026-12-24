"""CPU checks for the A/B transport and handoff. No environment or model calls."""
import numpy as np
import pytest

from . import actor, entry05
from .test_entry05 import stub


@pytest.fixture
def ab(monkeypatch):
    monkeypatch.setenv('PHYRC_ULTRA_AB','1')
    monkeypatch.delenv('PHYRC_AB_ROUTE',raising=False)
    monkeypatch.setattr(entry05,'LANE','A')
    return monkeypatch


def test_reset_identity_and_cross_check(ab):
    for lane,expected in (('A','compact'),('B','reference')):
        ab.setattr(entry05,'LANE',lane)
        assert entry05.pick(None,'early')=='S02'
        assert entry05.pick(dict(id=5,at=89),'late') is None
        assert entry05.ab_route(lane)==expected
        assert expected in entry05.guidance(lane)
        assert "Max" not in entry05.guidance(lane)+entry05.contract()+entry05.mission(lane)
    ab.setenv('PHYRC_AB_ROUTE','compact')
    assert 'short turn' in entry05.guidance('B')
    ab.setenv('PHYRC_AB_ROUTE','reference')
    assert 'original S02' in entry05.guidance('A')
    ab.setattr(entry05,'LANE','C')
    with pytest.raises(ValueError):entry05.pick(None,'early')


@pytest.mark.parametrize('lane',('A','B'))
@pytest.mark.parametrize('delayed',(False,True))
def test_shifted_test_and_guarded_spread(ab,tmp_path,lane,delayed):
    ab.setattr(entry05,'LANE',lane)
    w=stub(tmp_path,ab)
    p=w.driver
    o={'gripper_close_command':np.ones((2,1))}
    p.entry.state=['wrist','outside']
    p.entry.tested=[False,False]
    p.entry.phase='test'
    assert not w.step(8,o)[-1]
    p.support.tests['left']=dict(start=8,end=9,jaw='R1',inward_mm=5.27)
    i=9
    if delayed:
        p.entry.state[0]='unknown'
        _,_,_,save,stop=w.step(i,o)
        assert save and not stop and w.await_left and not w.right_live
        i+=1
        p.entry.state[0]='tip'
        assert not w.step(i,o)[-1]
        i+=1
    p.entry.phase='trajectory_pivot'
    p.entry.route='RIGHT'
    p.entry.tested[0]=True
    p.entry.state[0]='wrist'
    _,stage,why,save,stop=w.step(i,o)
    assert stage=='wrists' and save and why and not stop
    assert w.test_end==9 and w.test_frame==8 and w.right_live and not w.await_left
    p.entry.phase='trajectory_cross'
    p.entry.state[0]='tip'
    assert not w.step(i+1,o)[-1] and w.right_live
    p.entry.phase='trajectory_spread'
    p.entry.state[0]='wrist'
    _,_,why,save,stop=w.step(i+2,o)
    assert save and not stop and "before RIGHT spread" in why
    p.entry.phase='lower'
    _,_,why,save,stop=w.step(i+3,o)
    assert save and stop and 'withheld' in why and not w.right_live


@pytest.mark.parametrize('loss', ('grip','slip','changed_test','revoked'))
def test_test_does_not_survive_loss(ab,tmp_path,loss):
    w=stub(tmp_path,ab)
    p=w.driver
    o={'gripper_close_command':np.ones((2,1))}
    p.entry.phase='test'
    p.entry.state=['unknown','outside']
    w.step(8,o)
    p.support.tests['left']=dict(start=8,end=9,jaw='R1',inward_mm=9.43)
    assert not w.step(9,o)[-1]
    if loss=='grip':o['gripper_close_command'][0]=0
    if loss=='slip':p.entry.state[0]='outside'
    if loss=='changed_test':p.support.tests['left']['start']=7
    if loss=='revoked':p.support.tests.clear()
    assert w.step(10,o)[-1] and not w.right_live


def test_compensated_turn_geometry(ab):
    pytest.importorskip('wrist_control')
    from .parallel05 import CompactPivot,policy
    # Ideal kinematics solely to check the path and command limits. This does
    # not model cloth, gravity, contact or the sensor response of a real run.
    tips=np.array([[-.188,.003,.004],[.188,-.003,-.004]])
    pivot=CompactPivot(np.eye(3),tips)
    base=np.zeros((2,7))
    yaw=np.deg2rad([67.,67.])
    base[:,3]=np.cos(yaw/2)
    base[:,6]=np.sin(yaw/2)
    grasp=np.tile([.596,-.087,1.27,1.,0.,0.,0.],(2,1))
    start=np.array([[-.175,1.245,.115],[-.624,1.434,.121]])
    for k in range(2):
        base[k,:3]=start[k]-policy.rot(base[k])@grasp[k,:3]
    q=np.tile([1.,.135,0.,.105,0.],(2,1))
    o=dict(controller_target=q,base_pose_world=base,grasp_pose_base=grasp,
           gripper_close_command=np.ones((2,1),bool))
    legs=[]
    for _ in range(650):
        g=actor.jaws(o)
        a=pivot.step(o,g)
        if a is None:break
        if not legs or legs[-1]!=pivot.leg:legs.append(pivot.leg)
        assert not actor.guard(o,a,None,True,True,False)
        assert np.all(a[:,8]==1)
        if pivot.leg in ('carry_space','carry_arc'):
            assert np.min(g[:,1])>.21
        for k,b in enumerate(base):
            b[:3]+=policy.rot(b)[:,:2]@a[k,:2]*(.616*.05)
            yaw[k]+=a[k,2]*2.86*.05
            b[3],b[6]=np.cos(yaw[k]/2),np.sin(yaw[k]/2)
            old=q[k].copy()
            q[k]+=a[k,3:8]*np.array([.077,.0605,.275,.275,.275])
            grasp[k,0]+=q[k,1]-old[1]+.295358*(np.cos(q[k,3])-np.cos(old[3]))
            grasp[k,2]+=q[k,0]-old[0]-.295358*(np.sin(q[k,3])-np.sin(old[3]))
    else:pytest.fail('reference did not converge under ideal tracking')
    assert legs==['carry_space','carry_arc','parallel_spread','paired_probe','paired_lower','parallel_pocket']
    assert np.allclose(g-tips,[[-.115,.167,-.095],[-.129,.189,-.004]],atol=.009)
