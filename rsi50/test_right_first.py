from . import upper_strategy as u


def start():
    return dict(lane='B',job=42,stage='arms',step=5,closed=[[1],[1]],restore_from=dict(parent_id=34,parent_step=51),
        memory=dict(restore_checked=True),lessons=[dict(operator_update='exchange',right_first=[42,34,51])],
        bilateral_check=dict(arm_retest=True),
        upper_hem=dict(at=5,R0=dict(normal_mm=-68,inward_mm=111),R1=dict(normal_mm=23,inward_mm=-43)))


def test_isolate_request():
    for change in (dict(job=43),dict(lane='A'),dict(restore_from=dict(parent_id=35,parent_step=51)),
                   dict(restore_from=dict(parent_id=34,parent_step=51,parent_lane='A')),
                   dict(lessons=[]),dict(lessons=[dict(operator_update='x',right_first=1)])):
        p=dict(start(),**change)
        assert u.prepare(p,'adaptive')['focus']=='unload' and 'R0 first' in p['upper_test']['next_check']
    for mode in ('independent','active_test'):
        assert not u.prepare(start(),mode)


def test_bilateral_and_exchange_guards_are_preserved():
    p=start()
    p['memory']={}
    assert u.prepare(p,'adaptive')['focus']=='restore' and 'R1 first' in p['upper_test']['next_check']
    p['memory']['restore_checked']=True
    b=p['bilateral_check']
    b['arm_retest']=False
    assert u.prepare(p,'adaptive')['focus']=='present'
    b['arm_retest']=True
    assert u.prepare(p,'adaptive')['focus']=='unload' and 'R1 first' in p['upper_test']['next_check']
    v=b['forearm_preview']=dict(at=5,status='confirmed',lower_free='R0')
    assert u.prepare(p,'adaptive')['focus']=='unload'
    v['lower_free']='R1'
    assert u.prepare(p,'adaptive')['focus']=='exchange' and 'R1' in p['upper_test']['next_check']
    p['closed'][1][0]=0
    assert u.prepare(p,'adaptive')['focus']=='reacquire'
    p['closed'][1][0]=1
    b['exchange']=dict(repinch={'R1':dict(at=4)})
    assert u.prepare(p,'adaptive')['focus']=='test_capture'
    b['exchange']['repinch']['R1']['tested']=5
    v.update(lower_free='unknown',R1_upper_linked=True)
    assert u.prepare(p,'adaptive')['focus']=='unload' and 'R0 first' in p['upper_test']['next_check']
