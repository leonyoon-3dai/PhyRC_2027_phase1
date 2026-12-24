from . import upper_strategy as u


def packet():
    upper=dict(at=7,R0=dict(normal_mm=-52,inward_mm=98),R1=dict(normal_mm=52,inward_mm=-12),
               linked_pair={'cameras':[1,2]},rise_both=True,blue_rise_both=True)
    return dict(step=7,upper_hem=upper,closed=[[True],[True]],stage='arms',
                bilateral_check=dict(arm_retest=True,motion=dict(plan='legacy')))


def test_location_is_not_a_grip_or_load():
    p=packet()
    assert u.prepare(p,'adaptive')['focus']=='unload'
    assert p['upper_test']['jaw_then_trim']=={'R0':['low','unknown'],'R1':['outer','unknown']}
    assert 'plan' not in p['bilateral_check']['motion']
    assert 'R0' in p['upper_test']['next_check']
    p['restore_from']={'parent_id':33}
    assert u.prepare(p,'adaptive')['focus']=='restore'


def test_exchange_requires_current_review():
    p=packet()
    v=p['bilateral_check']['forearm_preview']=dict(at=6,status='confirmed',lower_free='R0')
    assert u.prepare(p,'adaptive')['focus']=='unload'
    v['at']=7
    assert u.prepare(p,'adaptive')['focus']=='exchange'
    p['closed'][0][0]=False
    assert u.prepare(p,'adaptive')['focus']=='reacquire'
    p['closed'][0][0]=True
    p['bilateral_check']['exchange']=dict(repinch={'R0':dict(at=7)})
    assert u.prepare(p,'adaptive')['focus']=='test_capture'


def test_unknown_layer_and_proven_pair_are_separate():
    p=packet()
    for k in u.TOOLS:p['upper_hem'][k]=dict(normal_mm=15,inward_mm=40)
    assert u.prepare(p,'adaptive')['focus']=='trace'
    p['bilateral_check']['forearm_preview']=dict(at=7,status='confirmed',R0_upper_linked=True,R1_upper_linked=True)
    p['upper_hem']['blue_rise_both']=None
    assert u.prepare(p,'adaptive')['focus']=='check_lift'
    p['upper_hem']['blue_rise_both']=True
    e=u.prepare(p,'adaptive')
    assert e['focus']=='check_feed'
    assert u.review([p['upper_hem']],[e])['rows'][0][2]=='check_feed'


def test_no_leak_into_solver_or_later_stage():
    p=packet()
    for mode in ('independent','active_test'):assert u.prepare(p,mode) is None
    for stage in ('pickup','sleeves','head','finish'):
        p['stage']=stage
        assert u.prepare(p,'adaptive') is None
    assert 'upper_test' not in p


def test_upper_complete_hands_off_to_cuffs():
    p=packet()
    p['bilateral_check']['upper_complete']=True
    assert u.prepare(p,'adaptive') is None
    assert 'upper_test' not in p
