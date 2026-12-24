from types import SimpleNamespace
from . import center_shift as cs,post_wrap,wrap_continuity

def shifted():
    return dict(step=0,lane='B',wrist_mode='adaptive',closed=[[1],[0]],restore_test={'arm_probe':True},
                wrap_context=dict(pair=True),rear_route=dict(phase='approach',free_tool='R1',direct_center=True,checked_release=True),
                lessons=[dict(working_support=True,seated_close=True,direct_center=True,center_shift=True,
                operator_update='hold R0',post_wrap_only=True,left_priority=True,retain_wrap=True,
                rear_entry=True,exchange_goal='R1',upper_mission='overhead-v28')])

def origin():
    return dict(id=56,at=307,stage='wrists',run=post_wrap._B56[1],frame=cs.B_FRAME,digest=cs.B_DIGEST)

def test_open_b_route_only(tmp_path,monkeypatch):
    a=SimpleNamespace(folder=tmp_path/'parallel'/'runs'/'000057',source=origin())
    p=shifted()
    g=dict(valid=True,high_candidate=True,above_corridor=True,arm_clearance_mm=213,other_axis_mm=239,
           frame='reset',side='right')
    test=dict(slot='56@307',parent_run=a.source['run'],target='forearms',mode='adaptive')
    assert cs.seat_assignment(a.folder,'B',a.source,p['lessons'][0],test)
    assert not cs.seat_assignment(a.folder,'A',a.source,p['lessons'][0],test)
    assert not cs.seat_assignment(a.folder,'B',a.source,dict(p['lessons'][0],direct_release=[57,56,307]),test)
    assert not cs.resume(a,p,g)
    hist=a.folder.parent/'000056'/'rear-route.jsonl'
    hist.parent.mkdir(parents=True)
    for t,phase in [(172,'raise'),(212,'approach'),(307,'approach')]:
        cs.c.add(hist,dict(at=t,phase=phase,tool='R1',next_phase=phase,
                           rear_at=172,high_at=212,invalidated_at=144))
    assert not cs.resume(a,p,g)
    monkeypatch.setattr(cs,'B_ROUTE',cs.c.sha(hist))
    x=cs.resume(a,p,g)
    assert x['parent']=='B056' and not x['load_credit']
    for key in ('high_candidate','above_corridor','valid','other_axis_mm'):
        assert not cs.resume(a,p,dict(g,**{key:False}))
    for change in [dict(lane='A'),dict(closed=[[1],[1]]),dict(step=1),dict(wrist_mode='independent')]:
        assert not cs.resume(a,dict(p,**change),g)
    a.source['at']=355
    assert not cs.resume(a,p,g)

def test_use_new_open_policy_and_do_not_close_early():
    p=shifted()
    wrap_continuity.working_policy(p)
    assert cs.HIGH_PROBE in p['restore_test']['arm_instructions']
    assert p['working_pair']['retained'] and not p['working_pair']['formal_credit']
    p['restore_test']=dict(verified=True)
    wrap_continuity.working_policy(p)
    assert cs.DOWN in p['rear_route']['now']
    target=dict(at=0,shift_target=True,shift_aligned=True,near_target=True)
    p['rear_route']['center_target']=target
    assert cs.check({},p,[(1,'close')])
    target['seated_ready']=True
    assert not cs.check({},p,[(1,'close')])
    target['at']=4
    assert cs.check({},p,[(1,'close')])
