from types import SimpleNamespace
import pytest
from . import elbow_launch as gate,post_wrap,overhead_policy as op

def test_validation_and_no_preentry(monkeypatch,tmp_path):
    s=dict(id=37,at=72)
    rejected=dict(id=21,at=887)
    monkeypatch.setattr(post_wrap,'eligible',lambda j,x:x==s)
    monkeypatch.setattr(post_wrap,'fallback',lambda j,lane,exclude:s)
    src=dict(source=s,test=dict(mode='adaptive'))
    assert gate.checked(tmp_path,src,'A',lambda x:x) is src
    assert gate.checked(tmp_path,dict(source=None),'A',lambda x:x)['source']==s
    for mode in ['active_test','independent']:
        assert gate.checked(tmp_path,dict(source=rejected,test=dict(mode=mode)),'A',lambda x:x) is None
    assert gate.checked(tmp_path,dict(source=rejected,lessons=[dict(operator_update='direct')]),'A',lambda x:x) is None
    with pytest.raises(ValueError):gate.require(tmp_path,rejected)
    def invalid(s):raise ValueError('slot no longer valid')
    assert gate.checked(tmp_path,src,'A',invalid) is None

def test_diagonal_goals():
    q=dict(focus='elbow_transfer',prior_test=None)
    p=dict(elbow_transfer=dict(phase='diagonal',active=True),overhead_strategy=q)
    d=dict(wrap_test='feed',jaw_goal_W_mm=[0,-25,0,0,-25,0,7,5])
    assert op.check(d,p)
    assert op.check(dict(d,changed_premise='new obstruction at fist'),p) is None
    d.update(jaw_goal_W_mm=[0,-25,-19,0,-25,-21,7,5])
    assert not op.check(d,p)
    p['elbow_transfer']['phase']='ease_height'
    d.update(jaw_goal_W_mm=[0,4,-20,0,0,-25,7,5])
    assert op.check(d,p)
    d.update(jaw_goal_W_mm=[0,0,-20,0,0,-25,7,5])
    assert not op.check(d,p)
    assert not op.check(dict(d,close_run=True),p)

def test_no_backtrack_in_empty_review():
    from . import nemesis as n
    audit=dict(next_target='forearms',expected_trigger='slip',prediction='a',disproof='b',value='c')
    m=dict(run='a',policy={'post_wrap.py':'x'},test={'mode':'adaptive'})
    assert n.schedule(m,dict(research=audit),'unconfirmed',None,{})['slot']=='pending'
