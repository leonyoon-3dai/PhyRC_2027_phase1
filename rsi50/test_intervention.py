"""Observation and actuation contracts at wrist entry."""
import pytest
import numpy as np
from . import actor, entry05, intervention as m, launch
from .common import lines
from .test_entry05 import stub

def setup(monkeypatch,lane='C'):
    monkeypatch.setenv('PHYRC_WRIST_PLAN','08')
    monkeypatch.setattr(entry05,'LANE',lane)
    return dict(gripper_close_command=np.ones((2,1)))

def test_restore_full_contact_instructions(monkeypatch):
    setup(monkeypatch,'A')
    prompt=entry05.rules(actor.RULES)
    assert 'Both tools stay' in prompt and 'gently lift around wrist' in prompt
    assert 'Preserve slack' in prompt and 'Compare the assigned path' not in prompt
    assert 'Start lifting only' not in entry05.guidance('A')
    assert 'independent left inspection' in prompt
    assert entry05.pick(dict(id=5,at=89),'late')=='paired'
    assert entry05.pick(dict(id=6,at=140),'late') is None
    assert 'settle_steps' not in m.schema(actor.ACT,True,False)['properties']

def test_initial_lift_is_not_a_wrap_or_commitment(tmp_path,monkeypatch):
    obs=setup(monkeypatch,'A')
    w=stub(tmp_path,monkeypatch)
    w.kind='paired'
    w.driver.entry.phase='trajectory_rise'
    assert 'lift_probe' in w.step(8,obs)[2]
    d=dict(close_run=False,use_pickup_transport=True,wrap_started=False,lift_probe=True,
           under_clear=True,clearance_views='two fresh views')
    assert not actor.approved_rise(d)
    assert not m.lift_error(d,True,True)
    assert m.lift_error(d,False,True) and m.lift_error(d,True,False)
    assert m.lift_error(dict(d,under_clear=False),True,True)
    a=w.authorize(d)
    assert np.all(a[:,3]>0) and not a[:,8].any()
    for i in range(9,8+m.LIFT_STEPS):
        candidate,_,event,_,stop=w.step(i,obs)
        assert not event and not stop and np.allclose(candidate,a)
    _,_,event,save,stop=w.step(8+m.LIFT_STEPS,obs)
    assert save and not stop and 'Main rise' in event
    assert w.driver.tick==10
    direct=dict(d,use_pickup_transport=False,segments=[dict(robots=a.tolist(),steps=4)])
    assert not m.lift_error(direct,False,True)
    direct['segments'][0]['steps']=20
    assert m.lift_error(direct,False,True)

def test_c_right_requires_current_test_and_followup(tmp_path,monkeypatch):
    o=setup(monkeypatch)
    w=stub(tmp_path,monkeypatch)
    w.driver.entry.phase='test'
    w.step(8,o)
    w.driver.entry.phase='trajectory_pivot'
    w.driver.entry.route='RIGHT'
    w.driver.support.tests['left']=dict(start=8,end=9,jaw='R1',inward_mm=5.42)
    _,stage,cue,save,stop=w.step(9,o)
    assert 'retention evidence' in cue and w.right_live and not stop and save and stage=='wrists'
    d=dict(use_pickup_transport=True,close_run=False,left_state='held',right_state='approaching',
           settle_steps=0,retained_views='wrist and head',motion_and_settling='R1 and same rim',effect='progress')
    assert m.right_error(d,True)
    assert m.right_error(dict(d,retained_views=''),False)
    assert m.right_error(dict(d,effect='slipped'),False)
    hold=dict(d,settle_steps=3,left_state='unknown')
    assert not m.right_error(hold,True)
    assert not w.authorize(hold).any()
    for i in (10,11):assert not w.step(i,o)[0].any()
    assert 'settling' in w.step(12,o)[2]
    assert not m.right_error(d,False)
    assert not w.step(13,o)[-1]
    w.driver.support.tests['right']=dict(start=13,end=14)
    assert w.step(14,o)[-1]

@pytest.mark.parametrize('lane,start,dist,closed',[('B',8,5,1),('C',1,5,1),('C',8,0,1),('C',8,5,0)])
def test_no_stale_test_or_unprotected_delegation(tmp_path,monkeypatch,lane,start,dist,closed):
    o=setup(monkeypatch,lane)
    w=stub(tmp_path,monkeypatch)
    w.driver.entry.phase='test'
    w.step(8,o)
    w.driver.entry.route='RIGHT'
    w.driver.entry.phase='trajectory_pivot'
    w.driver.support.tests['left']=dict(start=start,end=9,jaw='R1',inward_mm=dist)
    o['gripper_close_command'][0,0]=closed
    assert w.step(9,o)[-1] and not w.right_live

def test_feed_projects_wearer_to_current_robot_and_preserves_original():
    data=dict(wearer=dict(source='reset',base_yaw_W_deg=[90,0]))
    right=[.05]+[0]*8
    d=dict(left_state='held',effect='progress',use_pickup_transport=False,close_run=False,
           r0_feed_W_mm_roll_deg=[4,3,5,-2],segments=[dict(steps=5,robots=[[0]*9,right])])
    seg=m.feed(d,data,True)[0]
    a,b=seg['robots']
    assert b==right and not any(d['segments'][0]['robots'][0]) and a[8]==0
    assert np.allclose([a[0]*154,a[1]*154,a[3]*385,np.rad2deg(a[7]*5.5/4)],[3,-4,5,-2])
    with pytest.raises(ValueError):m.feed(d,data,False)
    with pytest.raises(ValueError):m.feed(dict(d,left_state='unknown'),data,True)
    with pytest.raises(ValueError):m.feed(d,{},True)
    with pytest.raises(ValueError):m.feed(dict(d,r0_feed_W_mm_roll_deg=[300,0,0,0]),data,True)

def test_failed_mechanism_by_sent_axes_and_evidence(tmp_path):
    ledger=m.Ledger(tmp_path)
    scope=('enter','check')
    a=m.lift_action()
    ledger.previous=(scope,5)
    ledger.push(a,None)
    packet=ledger.packet(scope,{},dict())
    d=dict(use_pickup_transport=False,close_run=False,effect='ineffective',changed_premise='',
           segments=[dict(steps=3,robots=(a*.5).tolist())],observed='rim recoiled')
    assert ledger.repeat(d,packet) and packet['simultaneous']
    assert ledger.repeat(dict(d,use_pickup_transport=True,lift_probe=True),packet)
    assert not ledger.repeat(dict(d,effect='progress'),packet)
    assert not ledger.repeat(dict(d,changed_premise='new layer is visible'),packet)
    assert not ledger.repeat(d,ledger.packet(('wrists','left'),{},{}))
    ledger.record(9,d,scope,packet)
    assert lines(tmp_path/'interventions.jsonl')[0]['sent']==['R0.lift+','R1.lift+']
    ledger.push(np.zeros((2,9)),'guard')
    assert not ledger.packet(scope,{},dict())['last_sent']

@pytest.mark.parametrize('lane',list('ABC'))
def test_watcher_launch_selects_ready_release(tmp_path,monkeypatch,lane):
    (tmp_path/'code-08').mkdir()
    (tmp_path/'code-08/READY').touch()
    monkeypatch.setattr(launch,'instance',lambda l:tmp_path)
    class Dummy:
        pid=1
        def __init__(self,cmd,**kw):
            assert kw['env']['PHYRC_LANE']==lane and kw['env']['PHYRC_WRIST_PLAN']=='08'
            assert kw['cwd']==tmp_path/'code-08'
    monkeypatch.setattr(launch.subprocess,'Popen',Dummy)
    assert launch.launch('runner',lane)==1

def test_repeated_reseat_uses_matching_failed_observations(tmp_path,monkeypatch):
    o=setup(monkeypatch)
    o['rgb']=np.zeros((5,2,2,3),np.uint8)
    w=stub(tmp_path,monkeypatch)
    def recovery(i,route,observed):
        w.driver.entry.phase='trajectory_seat'
        w.driver.entry.route=route
        w.driver.entry.state=observed
        w.step(i,o)
        w.driver.entry.phase='recovery_view'
        return w.step(i+1,o)
    tip=['tip','outside']
    assert not recovery(8,'LEFT',tip)[2]
    assert not recovery(10,'OTHER_LEFT',tip)[2]
    assert not recovery(12,'LEFT',['wrist','outside'])[2]
    _,_,cue,save,stop=recovery(14,'LEFT',tip)
    assert 'redesign' in cue and save and not stop
    assert w.revisit[0]==9 and w.revisit[2]==15
    assert w.status['recovery_comparison']==9

def test_confirmed_probe_allows_same_boundary_feed(tmp_path):
    from .supervisor import Evidence
    e=Evidence(tmp_path)
    d=dict(left_state='held',effect='progress',restore_action='worked',restore_check='R1 moved and layers followed',
           stage='wrists',observed='retained left',protect='same rim',change='probe succeeded',
           use_pickup_transport=False,close_run=False,r0_feed_W_mm_roll_deg=[6,12,12,0],
           segments=[dict(steps=10,robots=[[0]*9,[.06]+[0]*8])])
    assert not e.ready_for_feed(15,d,True,True)
    e.probe=dict(at=0,intent='probe',expect='same layer')
    assert not e.ready_for_feed(0,d,True,True)
    assert not e.ready_for_feed(15,d,True,False)
    assert not e.ready_for_feed(15,dict(d,restore_action='different'),True,True)
    assert e.ready_for_feed(15,d,True,True)
    assert not e.rechecked and not (tmp_path/'probe.json').exists()
    with pytest.raises(ValueError):m.feed(dict(d,left_state='unknown'),{},True)
    e.record(15,d,'left',True,True)
    assert e.rechecked and (tmp_path/'probe.json').exists()
    assert e.ready_for_feed(16,d,True,False)

def test_recheck_release_has_own_handoff(tmp_path,monkeypatch):
    from . import transition
    assert transition.target(tmp_path/'code-07')=='08'
    assert transition.target(tmp_path/'code-08')=='08.1'
    for x in ('code-08','code-08.1'):
        (tmp_path/x).mkdir()
        (tmp_path/x/'READY').touch()
    monkeypatch.setattr(launch,'instance',lambda l:tmp_path)
    class Dummy:
        pid=3
        def __init__(self,cmd,**kw):
            assert kw['cwd']==tmp_path/'code-08.1' and kw['env']['PHYRC_WRIST_PLAN']=='08'
    monkeypatch.setattr(launch.subprocess,'Popen',Dummy)
    assert launch.launch('runner','B')==3
