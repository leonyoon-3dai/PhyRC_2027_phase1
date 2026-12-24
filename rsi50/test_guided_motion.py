import numpy as np
import pytest
from . import guided_motion as g,adaptive_context as ac

def setup():
    o=dict(base_pose_world=np.tile([0.,0.,0.,1.,0.,0.,0.],(2,1)),
           gripper_close_command=np.ones((2,1)))
    actual=dict(wearer=dict(source='reset',base_yaw_W_deg=[0.,0.]))
    raw=dict(jaw_goal_W_mm=[0,0,0,0,-16,-4,8,4],segments=[],use_pickup_transport=False,
             close_run=False,effect='progress')
    return o,actual,raw

@pytest.mark.parametrize('changes',[dict(lift_probe=True),dict(segments=[1]),dict(effect='slipped'),
            dict(jaw_goal_W_mm=[0,0,0,0,90,-4,8,4]),dict(jaw_goal_W_mm=[1]),
            dict(jaw_goal_W_mm=[0,0,0,0,10,0,3.2,5]),dict(close_run=True),dict(use_pickup_transport=True)])
def test_ineligible_translation(changes):
    o,actual,raw=setup()
    with pytest.raises(ValueError):g.translate(dict(raw,**changes),actual,o)

def test_paired_and_stabilize(tmp_path):
    o,data,d=setup()
    resolved,s=g.translate(d,data,o)
    assert not d['segments'] and len(resolved['segments'])==2
    pos=np.zeros((2,3))
    s.start(tmp_path,0,pos,{})
    commands=[]
    for k in range(12):
        if k==2:pos[0,0]-=.0054
        assert not s.assess(k,o,pos,{})
        a=s.command(k,o,pos)
        commands.append(dict(action=a.tolist()))
        if k==2:assert a[0,0]>0
        if k>=8:assert not a.any()
        pos+=np.column_stack((a[:,:2]*.0308,a[:,3]*.077))
    assert -.0054<pos[0,0]<0 and np.allclose(pos[1],[0,-.016,-.004])
    assert s.assess(12,o,pos,{})
    s.finish(12,pos,'complete')
    g.validate(tmp_path,[dict(d,at=0)],commands)
    commands[8]['action'][1][1]=.02
    with pytest.raises(ValueError):g.validate(tmp_path,[dict(d,at=0)],commands)

def test_stops_on_occlusion_or_unplanned_drift(tmp_path):
    o,data,d=setup()
    _,s=g.translate(d,data,o)
    sec={'left':dict(at_tip20=dict(two_robot_fraction=1,signed_gap_30deg=35))}
    p=np.zeros((2,3))
    s.start(tmp_path,0,p,sec)
    assert 'gap lost' in s.assess(1,o,p,{})
    p[0,0]=.012
    assert 'drift' in s.assess(1,o,p,sec)
    o['gripper_close_command'][0]=0
    assert 'closure' in s.assess(1,o,p,sec)

def test_quiet_vs_stalled_packet_preserves_live_and_branch_catalog():
    q=dict(step=9,history=[dict(at=0),dict(at=7)],actual={'visible':1},
           branch_review={},checkpoint_groups=[1,2,3],checkpoint_outcomes=[dict(key=str(i)) for i in range(8)])
    b=ac.reduce_packet(dict(q))
    assert len(b['checkpoint_outcomes'])==2 and b['history']==[dict(at=7)]
    b=ac.reduce_packet(dict(q,progress_watch=dict(branch_review=True,reason='peel',best_at=7)))
    assert b['branch_review']['reopen'] and b['actual']==q['actual'] and b['checkpoint_groups']==q['checkpoint_groups']
