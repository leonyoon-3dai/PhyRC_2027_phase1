"""Closed diagnostic images must be chronological, bounded and free of inherited approvals."""
import pytest
from . import arm_evidence as ae, common as c, closed_trial
from .test_arm_evidence import environment
from .test_upper_exchange import setup, prepare, accept, change

def test_closed_contact_and_load_are_different(environment):
    v,r,calls,sample,frames=environment
    a,p=setup(environment)
    p['rear_route']=dict(phase='loaded',free_tool=None)
    c.write(v.folder/'launch.json',dict(revision='rear-v24'))
    r.update(lower_free='unknown',exchange_site='unknown',R0_upper_linked=True,unloaded=False)
    x=prepare(a,p)
    assert x['R0_upper_linked'] and x['status']=='unverified'
    assert calls[0].startswith(closed_trial.RULES)
    assert ae.REAR_REVIEW not in calls[0]
    assert not v.confirmed and not v.arm.transferred

def test_context_and_live_images_replay(environment):
    v,r,calls,sample,frames=environment
    a,p=setup(environment)
    p['rear_route']=dict(phase='loaded',free_tool=None)
    c.write(v.folder/'launch.json',dict(revision='rear-v24'))
    sample(3,17)
    for k in range(4,24):sample(k,17+k,move=True)
    sample(24,40)
    p.update(step=24)
    r.update(before=3,moved=23)
    assert prepare(a,p)['status']=='confirmed'
    d=change(24,-1,0)
    accept(a,p,d)
    audit=c.read(v.folder/'single-support/0000024-forearms/audit.json')
    assert audit['closed_trial']
    assert len(audit['images'])==16
    assert [x['at'] for x in audit['prior_views']]==[0,1]
    assert audit['frames'][0]['at']==3
    frames[2]['gripper_close_command'][0,0]=False
    with pytest.raises(ValueError,match='support audit'):ae.validate(v.folder,None,d,0)

def test_no_context_across_an_opening(environment):
    v,r,calls,sample,frames=environment
    for k in range(8):sample(k,k,closed=(k!=3,True))
    ctx=closed_trial.context(v,dict(v.arm.ring),0,7)
    assert [z[0] for z in ctx]==[4]

@pytest.mark.parametrize('held',[0,1])
def test_other_tool_stays_passive_during_diagnostic(tmp_path,held):
    import numpy as np
    from . import guided_motion as g
    from .test_guided_motion import setup as fixture
    o,data,d=fixture()
    d['stage']='wrists'
    if held:
        d['jaw_goal_W_mm']=[0,-16,-4,0,0,0,8,4]
    _,s=g.translate(d,data,o,packet=dict(upper_test=dict(exchange_goal='R1')))
    pos=np.zeros((2,3))
    s.start(tmp_path,0,pos,{})
    commands=[]
    for k in range(12):
        if k==2:pos[held,0]-=.0017
        assert not s.assess(k,o,pos,{})
        a=s.command(k,o,pos)
        assert not a[held].any()
        if k==2:assert a[1-held].any()
        commands.append(dict(action=a.tolist()))
        pos+=np.column_stack((a[:,:2]*.0308,a[:,3]*.077))
    assert s.assess(12,o,pos,{})
    s.finish(12,pos,'complete')
    g.validate(tmp_path,[dict(d,at=0)],commands)
    pos[held,0]-=.010
    assert 'drift' in s.assess(12,o,pos,{})
