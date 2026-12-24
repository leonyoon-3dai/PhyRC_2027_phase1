from .test_v31_route import opening,prepare,environment,gate,_manual,switch,step,ae
from .test_v32_evidence import WORK
from . import wrap_continuity as wc,rear_route as rr,common as c
def test_hidden_underside_release_withdraw_restore_then_center_contact(environment):
 v,r,calls,sample,frames=environment
 a,p,right=opening(environment)
 p['lessons'][0]['working_support']=True
 p['wrap_context']=dict(pair=True,protected=['left','right'],exposed=[])
 launch=c.read(v.folder/'launch.json')
 c.write(v.folder/'launch.json',dict(launch,lessons=p['lessons']))
 r.update(WORK)
 r['left'].update(continuous_wrap=False,past_fist=False,view_b='unknown',evidence_b='')
 p['rear_route']['direct_center']=True
 z=prepare(a,p)
 assert z['status']=='working',z
 assert p['bilateral_check']['last_release']['detached']
 route=rr.Route(); route.reset(1)
 route.describe(p,c.fields());wc.working_policy(p)
 assert p['working_pair']['retained'] and p['rear_route']['checked_release']
 assert 'withdrawal NOW' in p['rear_route']['now']
 assert not gate.check(_manual(1),p)
 assert gate.check(_manual(0),p)
 assert gate.check(_manual(1,left_wrap='outside'),p)
 assert gate.check(_manual(1,effect='slipped'),p)
 assert gate.check(switch(4,1),p)
 assert not v.confirmed and not v.arm.transferred
 old=dict(r)
 for k in list(r):
    if k not in ae.REPORT['properties'] and k not in ae.WORKING:del r[k]
 r.update(before=4,moved=5,event='withdraw')
 for t in (5,6):
    sample(t,12,closed=(True,False))
    right(t,.025)
 step(p,6,'withdraw')
 p['restore_test'].update(command_sent=True,jaw_motion=True,pending=dict(at=4))
 prepare(a,p)
 assert p['restore_test']['fresh_forearms'] and p['restore_test']['working_support']
 d=dict(at=6,restore_action='worked',restore_grips='arms_retained',effect='uncertain')
 assert not v.check(6,d,p,[]) and not v.confirmed
 ae.validate(v.folder,None,d,4,restore=True)
 p.update(restore_test=dict(verified=True),memory=dict(restore_checked=True))
 for t in (7,8,9):
    sample(t,12,closed=(True,False))
    right(t,.025 if t==7 else .041)
 step(p,9,'approach')
 p['rear_route']['center_target'].update(straddled=True,target_source='right_local',peer_W_mm=[15,-271,-76],samples=5)
 r.update(old)
 r.update(before=7,moved=8,event='withdraw',upper_ready='R1')
 assert prepare(a,p)['status']=='working'
 d=dict(switch(9,1),stage='wrists',load_test=False,bilateral_now=False,arms_bearing=False,
      settled_both=False,left_state='enveloped',right_state='enveloped')
 assert not gate.check(d,p),gate.check(d,p)
 assert not v.check(9,d,p,[])
 gate.record(a,d,p)
 ae.validate(v.folder,None,d,4,working_close=True)
 assert not v.arm.repinch[1].get('tested')
