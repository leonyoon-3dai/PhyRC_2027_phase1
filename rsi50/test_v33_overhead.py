from types import SimpleNamespace
from . import center_shift as cs, rear_route, post_wrap

def origin():
    return dict(id=42,at=163,stage='wrists',run=post_wrap._A42[1],frame=cs.FRAME,digest=cs.DIGEST)

def packet():
    return dict(step=0,lane='A',wrist_mode='adaptive',closed=[[1],[0]],restore_test={'arm_probe':True},
                lessons=[dict(direct_center=True,center_shift=True)])

def test_transfer_scope_and_clearance(tmp_path,monkeypatch):
    a=SimpleNamespace(folder=tmp_path/'000043',source=origin())
    p=packet()
    assert cs.source(a.source) and not cs.source(dict(a.source,at=117))
    g=dict(valid=True,high_candidate=True,above_corridor=True,arm_clearance_mm=150,other_axis_mm=245,
           frame='reset',side='right')
    assert not cs.resume(a,p,g)
    history=tmp_path/'000042'/'rear-route.jsonl'
    history.parent.mkdir()
    for t,phase in [(76,'raise'),(117,'approach'),(163,'approach')]:
        cs.c.add(history,dict(at=t,next_phase=phase,tool='R1',phase=phase,invalidated_at=None))
    assert not cs.resume(a,p,g)
    monkeypatch.setattr(cs,'ROUTE',cs.c.sha(history))
    r=rear_route.Route()
    r.reset(1)
    r.restored_route=cs.resume(a,p,g)
    assert r.restored_route and not r.restored_route['load_credit']
    for k in ('high_candidate','valid','above_corridor','other_axis_mm','arm_clearance_mm'):
        assert not cs.resume(a,p,dict(g,**{k:False}))
    for edit in [dict(lane='B'),dict(step=1),dict(closed=[[1],[1]]),dict(restore_test={})]:
        assert not cs.resume(a,dict(p,**edit),g)
    r.phase='approach'
    assert r.phase_at(1,g)=='approach'
    assert r.phase_at(2,dict(g,above_corridor=False))=='withdraw' and not r.restored_route
    assert r.phase_at(3,g)=='withdraw'

def test_live_shift_gate():
    p=packet()
    target=dict(at=5,shift_target=True,shift_aligned=True)
    p['rear_route']=dict(center_target=target)
    assert cs.check({},p,[(1,'close')])
    p['step']=5
    assert not cs.check({},p,[(1,'close')])
    target.update(shift_aligned=False)
    assert cs.check({},p,[(1,'close')])
    assert not cs.check({},p,[])
    assert cs.check(dict(effect='slipped',segments=[dict(robots=[[0]*9,[1]*9])]),p,[])


def test_independent_open_restore_reaches_review(tmp_path,monkeypatch):
    from . import arm_evidence as ae
    p=packet()
    p['test']=dict(mode='adaptive')
    src=tmp_path/'single-support'/'0000040-forearms'
    src.mkdir(parents=True)
    cs.c.write(tmp_path/'probe.json',dict(basis='new_local'))
    cs.c.write(src/'audit.json',dict(confirmed=True,report={'tool':'R1'}))
    cs.c.add(tmp_path/'center-shift.jsonl',dict(at=0,route={'parent':'A042'}))
    d=dict(restore_action='worked',restore_grips='arms_retained',at=40)
    checked=[]
    monkeypatch.setattr(ae,'validate_restore',lambda *args:checked.append(args[-1]['at']))
    readings={'rear_route':{'instructions':'test'}}
    cs.review_context(tmp_path,dict(p,lane='B'),[d],readings)
    assert not checked and 'independent_restore_probe' not in readings
    cs.review_context(tmp_path,p,[d],readings)
    assert checked==[40] and readings['independent_restore_probe']['basis']=='new_local'
    assert readings['rear_route']['prior_route']['parent']=='A042'
