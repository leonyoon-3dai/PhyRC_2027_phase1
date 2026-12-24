"""Synthetic archives. No real controller or private files."""
from . import strategy_memory as sm
from . import experience as exp
from .test_experience import SCOPE
from .test_exclusion_a import example
from .test_restore_memory import setup


def reseal(job, **kwargs):
    exp.store(job/'launch.json',dict(exp.read(job/'launch.json'),**kwargs))
    exp.store(job/'verified.json',dict(exp.read(job/'verified.json'),launch=exp.sha(job/'launch.json')))


def test_two_lanes_no_raw_no_open(tmp_path, monkeypatch):
    monkeypatch.setenv('PHYRC_ULTRA_AB','1')
    a,_ = example(tmp_path,'A',1)
    b,_ = example(tmp_path,'B',1)
    pending,_ = example(tmp_path,'A',2)
    (pending/'closed.json').unlink()
    reseal(a,mandate=dict(hypothesis='tension',mechanism='follow',expected='space',
                          falsifier='peel',private='secret'))
    exp.store(a/'end.json',dict(exp.read(a/'end.json'),start=10,end=22,wait=4))
    y = sm.snapshot(tmp_path,'B',SCOPE)
    assert [r['id'] for r in y['recent']] == ['B001','A001']
    row = y['recent'][1]
    assert row['mandate']['mechanism']=='follow' and row['wall_wait_s']==[12,4]
    assert 'verified_target' not in row and 'unknown/recovered' in row['effects']
    assert not any(k in sm.compact(y) for k in ['secret','Do not import','raw_points','prompt.txt'])
    assert sm.snapshot(tmp_path,'A',SCOPE[:-1]+[0])['recent']==[]
    y['recent'][1]['effects'].clear()
    assert sm.snapshot(tmp_path,'A',SCOPE)['recent'][0]['effects']
    (b/'commands.jsonl').write_text('[]')
    assert [r['id'] for r in sm.snapshot(tmp_path,'A',SCOPE)['recent']]==['A001']


def test_negative_only_and_lineage(tmp_path,monkeypatch):
    parent,child,slot = setup(tmp_path,monkeypatch)
    y = sm.snapshot(tmp_path,'B',SCOPE)
    first = y['recent'][0]
    assert first['restore']=='unmatched' and first['start']=='B001@2'
    assert [r['id'] for r in y['preserve']]==['B001']
    exp.store(child/'probe.json',dict(at=0,observed_at=1,baseline='new_local'))
    exp.store(child/'restored.json',dict(parent='d',run='B2'))
    row = sm.snapshot(tmp_path,'B',SCOPE)['recent'][0]
    assert row['restore']=='local' and 'verified_target' not in row
    exp.store(parent/'dispute.json',dict(run=slot['run'],from_step=3,reason='private statement'))
    out = sm.snapshot(tmp_path,'B',SCOPE)
    assert out['disputed'][0]['from_step']==3 and 'private statement' not in sm.compact(out)
    assert [r['id'] for r in out['recent']]==['B002']
    exp.store(parent/'dispute.json',dict(run=slot['run'],from_step=2,reason='disputed'))
    assert not sm.snapshot(tmp_path,'B',SCOPE)['recent']


def test_legacy_audit_and_interruption(tmp_path,monkeypatch):
    monkeypatch.setenv('PHYRC_ULTRA_AB','1')
    job,m = example(tmp_path,'A',1)
    u = job/'ultra/abc/response.json'
    r = dict(target_status='retained',actual_action=True,trigger_observed=True,prediction_result='supported')
    exp.store(u,dict(exp.read(u),research=r))
    exp.store(job/'ultra/accepted.json',dict(exp.read(job/'ultra/accepted.json'),sha=exp.sha(u)))
    exp.store(job/'initial-observation.json',{})
    exp.store(job/'physical-evidence.json',dict(run=m['run'],lane='A',events=[
        dict(at=0,until=1,blocked=[],path_mm=[3,1],cloth_report='blue 10 mm below')]))
    exp.store(job/'nemesis.json',dict(run=m['run'],trace='trace',review=exp.sha(u),audit=r,
        retained=True,applied=True,target='first_wrist',verdict='retained_target',
        effects_sha=exp.sha(job/'physical-evidence.json'),state_sha=exp.sha(job/'initial-observation.json')))
    exp.store(job/'closed.json',dict(exp.read(job/'closed.json'),nemesis=exp.sha(job/'nemesis.json'),review=exp.sha(u)))
    row = sm.snapshot(tmp_path,'A',SCOPE)['recent'][0]
    assert row['verified_target']=='first_wrist' and row['last_measured']['jaw_path_mm']==[3,1]
    assert 'blue 10 mm below' not in sm.compact(row)
    exp.store(job/'interrupted.json',{})
    row = sm.snapshot(tmp_path,'A',SCOPE)['recent'][0]
    assert 'verified_target' not in row and row['prediction']=='untested'
    exp.store(job/'physical-evidence.json',{})
    assert not sm.snapshot(tmp_path,'A',SCOPE)['recent']


def test_prompt_budget_and_both_lanes(tmp_path,monkeypatch):
    monkeypatch.setenv('PHYRC_ULTRA_AB','1')
    for lane in ('A','B'):
        for i in range(1,13):
            job,_ = example(tmp_path,lane,i)
            reseal(job,mandate={k:'a'*400 for k in ('hypothesis','mechanism','expected','falsifier')})
    y=sm.snapshot(tmp_path,'A',SCOPE)
    assert len(sm.compact(y))<=10000
    assert [r['id'] for r in y['recent'][:2]]==['A012','B012']
    assert y['totals']['A']['closed']==y['totals']['B']['closed']==12
