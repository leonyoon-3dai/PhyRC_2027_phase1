from types import SimpleNamespace
from . import nemesis as n
from .common import add

def test_no_claim_from_shared_slot_or_failed_probe():
    k=dict(valid=True,restored=True,interrupted=False,success=True,failed=False,
           solver=True,comparison=dict(observed_match=True,strict=False),distinct=True)
    assert n.verdict(**k)=='observation_matched_success'
    for field,value,result in [('restored',False,'restore_unmatched'),('interrupted',True,'interrupted'),
            ('valid',False,'unconfirmed'),('success',False,'solvability_unconfirmed'),
            ('distinct',False,'solvability_unconfirmed'),('comparison',{},'alternative_success_unmatched')]:
        assert n.verdict(**{**k,field:value})==result

def test_no_recovery_credit_before_probe_and_after_loss():
    d=dict(left_state='held',right_state='held',bilateral_now=True,settled_both=True,at=5)
    claims=[dict(at=5,side=s,verdict='confirmed') for s in ('left','right')]
    assert n.wrist_evidence([d],claims,5)==(set(),[])
    current,gains=n.wrist_evidence([d,dict(d,at=7)],claims+[dict(at=7,side='left',verdict='revoked')],4)
    assert 'both_wrists' in gains[0]['goals'] and current=={'first_wrist'}
    assert n.wrist_evidence([d,dict(d,at=7,effect='slipped')],claims,4)[0]==set()

def test_schedule_requires_confirmed_origin():
    s=dict(id=1,at=679)
    m=dict(run='first',id=3,source=s,test=dict(mode='adaptive',target='first_wrist'))
    r=dict(selected_slot='1@679',research=dict(next_target='both_wrists',expected_trigger='p',
           prediction='x',disproof='d',value='v',next_mode='independent',primary='garment_geometry'))
    slots={'1@679':s,'1@709':dict(s,at=709)}
    t=n.schedule(m,r,'failure_observed',s,slots)
    assert t['mode']=='independent' and t['target']=='first_wrist'
    assert n.schedule(m,r,'restore_unmatched',s,slots)['mode']=='adaptive'
    assert n.schedule(m,r,'failure_observed',None,slots)['mode']=='adaptive'
    r['research']['next_mode']='active_test'
    assert n.schedule(m,r,'failure_observed',s,slots)['mode']=='adaptive'
    r['selected_slot']='1@709'
    assert n.schedule(m,r,'failure_observed',slots['1@709'],slots)['mode']=='active_test'

def test_solver_has_no_baseline_feedback():
    a=SimpleNamespace(rules='',experience={'feedback':True},lessons=['failed'],
                      strategist=SimpleNamespace(cases=[1],archive={1:3},failures={3:9}))
    n.bind(a,dict(mode='independent',target='first_wrist',disproof='secret'))
    assert not (a.lessons or a.experience or a.strategist.archive or a.strategist.cases or a.strategist.failures)
    assert 'secret' not in a.rules and 'first_wrist' in a.rules

def test_action_signature_not_changed_by_neutral_and_decision_splits(tmp_path):
    f=tmp_path/'commands.jsonl'
    add(f,dict(action=[[.2],[.1]]))
    initial=n.actions(tmp_path)
    add(f,dict(action=[[0],[0]]))
    add(f,dict(action=None))
    assert n.actions(tmp_path)==initial
    add(f,dict(action=[[-.1],[.1]]))
    assert n.actions(tmp_path)!=initial

def test_focus_images_before_and_after():
    assert n.points([dict(at=4),dict(at=9,effect='slipped')],[],12)==[4,9,10,8]
