from types import SimpleNamespace
import pytest
from . import common as c, ab_launch as ab, overhead_policy as o

def deploy(tmp_path,monkeypatch):
    monkeypatch.setattr(c,'HOME',tmp_path)
    monkeypatch.setattr(ab,'PACKAGE',tmp_path/'code-v28')
    monkeypatch.setattr(ab,'dirs',lambda lane:tmp_path/lane)
    j=tmp_path/'B'/'runs'/'000053'
    j.mkdir(parents=True)
    return j

def test_adaptive_reset(tmp_path,monkeypatch):
    job=deploy(tmp_path,monkeypatch)
    for mode in ['active','independent']:
        assert o.for_launch(job,'B',dict(mode=mode),[],None)==[]
        assert not (job/'overhead-assignment.json').exists()
    with pytest.raises(ValueError):
        o.for_launch(job,'B',dict(mode='adaptive'),[],dict(parent_lane='A',origin_label='A036@83'))
    lessons=o.for_launch(job,'B',dict(mode='adaptive'),[],None)
    assert lessons[0]['upper_mission']==o.MISSION and lessons[0]['rear_entry']
    assert o.for_launch(job,'B',dict(mode='adaptive'),lessons,None)==lessons
    assert c.read(job/'overhead-assignment.json')['source_lane']=='B'

def test_objective_each_step(tmp_path,monkeypatch):
    job=deploy(tmp_path,monkeypatch)
    a=SimpleNamespace(folder=job,wrist_mode='adaptive')
    p=dict(lessons=o.for_launch(job,'B',dict(mode='adaptive'),[],None),step=0,helper_available=True)
    o.prepare(a,p)
    assert p['overhead_strategy']['focus']=='preserve_approach'
    p.update(helper_available=False,step=15,upper_test=dict(jaw_then_trim={k:['inner_upper']*2 for k in o.TOOLS}))
    o.prepare(a,p)
    d=dict(wrap_test='lift',segments=[dict(robots=[[0,0,0,.04,0,0,0,0,0],[0]*9])])
    assert p['overhead_strategy']['focus']=='paired_upper' and o.check(d,p)
    d['segments'][0]['robots'][1][3]=.05
    assert not o.check(d,p)
    o.record(a,p,d)
    assert c.lines(job/'overhead-strategy.jsonl')[0]['tools']==['R0','R1']
    p['upper_test']['jaw_then_trim']['R0']=['low','outer']
    p.update(step=35,wrap_context=dict(pair=True))
    o.prepare(a,p)
    assert p['overhead_strategy']['focus']=='change_purchase' and o.check(d,p)
    assert not o.check(dict(d,changed_premise='view shows backing'),p)
    p['wrap_context']['exposed']=['left']
    o.prepare(a,p)
    assert p['overhead_strategy']['focus']=='recover_exposed'

def test_neutral_only(tmp_path,monkeypatch):
    job=deploy(tmp_path,monkeypatch)
    a=SimpleNamespace(folder=job,wrist_mode='adaptive')
    neutral=dict(wrap_test='settle',segments=[dict(robots=[[0]*9,[0]*9])])
    p=dict(lessons=o.for_launch(job,'B',dict(mode='adaptive'),[],None),wrap_context=dict(prior_test='settle'))
    for last in ('feed','lift','unload','capture'):
        p.update(history=[dict(wrap_test=last),neutral])
        assert o.closed_tail(a,p)==(last in ('lift','feed'))
    p.update(history=[dict(wrap_test='feed'),neutral])
    neutral['segments'][0]['robots'][1][8]=1
    assert not o.closed_tail(a,p)
