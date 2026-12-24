"""Synthetic disputed support. No production directories, services or model calls."""
import pytest
from . import experience as exp, ab_learning as ab
from .test_experience import SCOPE, fixture


def example(home,lane,n):
    job=fixture(home,lane,n=n)
    exp.store(job/'experience.json',exp.snapshot(home/'empty',SCOPE))
    m=dict(exp.read(job/'launch.json'),series=exp.SERIES,experience_sha=exp.sha(job/'experience.json'))
    exp.store(job/'launch.json',m)
    exp.store(job/'verified.json',dict(exp.read(job/'verified.json'),launch=exp.sha(job/'launch.json')))
    return job,m


@pytest.mark.parametrize('lane,n',[('A',1),('B',8)])
def test_disputed_evidence_is_removed(tmp_path,monkeypatch,lane,n):
    monkeypatch.setenv('PHYRC_ULTRA_AB','1')
    home=tmp_path/'new'
    key=f'{lane}{n:06d}'
    job,m=example(home,lane,n)
    peer='B' if lane=='A' else 'A'
    example(home,peer,4)
    history=tmp_path/'history'
    fixture(history,lane,n=n)
    ref=exp.snapshot(history,SCOPE)
    exp.store(home/'reference-book.json',ref)
    monkeypatch.setattr(ab,'reference',lambda home:ref['book'])
    current=exp.case(job,lane)
    folder=home/'learning'/ab._id(current)
    exp.store(folder/'accepted.json',{})
    def analysis(folder,c):
        return dict(source=c,meta=dict(prior=[],frames=[]),response='mock',
                    report=dict(stage='wrists',support='left',proposal='disputed proposal',
                    condition='when',predicted='then',reject_if='reject',recovery='recover',
                    retained='held',failure_mode='fold',trials=[]))
    monkeypatch.setattr(ab,'_verified',analysis)
    before=exp.snapshot(home,SCOPE)
    assert 'disputed proposal' in str(exp.retrieve(before,'wrists','left'))
    assert exp.dispute_step(job,m) is None
    prior=ab.changes(home)
    flag=dict(run=m['run'],from_step=2,reason='support misclassification',extra=True)
    exp.store(job/'dispute.json',flag)
    assert exp.dispute_step(job,m)==2 and prior!=ab.changes(home)
    assert exp.case(job,lane)==current  # original closure still intact
    after=exp.snapshot(home,SCOPE)
    assert after['excluded'][key]=='disputed' and after['sha']!=before['sha']
    assert {c['id'] for c in after['book']['cases']}=={'history-'+key,peer+'000004'}
    assert not after['book']['catalog']
    for view in [exp.retrieve(after,'wrists','left'),exp.review_context(after,{'wrists'}),
                 exp.discoveries(after),ab.candidates(after['book']['cases'])]:
        assert 'disputed proposal' not in str(view)
        assert "'"+key+"'" not in str(view)
    with pytest.raises(ValueError,match='disputed'):
        ab.analyze(home,current,ab.Stopped(home))
    # Matching historical labels must not make stale direct branches eligible.
    lesson=dict(current['observations'],stage='wrists',method='support')
    stale=dict(approved_branch=dict(from_run=m['run'],retain='disputed support'))
    correction=dict(operator_update='Check contact from other views before accepting support')
    assert exp.screen_legacy([lesson,stale,correction],after,lane)==[correction]
    exp.store(job/'error.json',flag)
    with pytest.raises(ValueError,match='quarantine'):exp.case(job,lane)
    assert exp.snapshot(home,SCOPE)['excluded'][key]=='disputed'


@pytest.mark.parametrize('invalid',[dict(from_step=-1),dict(from_step=True),dict(from_step='0'),
                                    dict(run='wrong'),dict(reason='')])
def test_malformed_notice_is_not_permission(tmp_path,invalid):
    job,m=example(tmp_path,'A',1)
    notice=dict(run=m['run'],from_step=1364,reason='bad classification')
    exp.store(job/'dispute.json',notice)
    assert exp.dispute_step(job,m)==1364
    exp.store(job/'dispute.json',dict(notice,**invalid))
    assert exp.dispute_step(job,m)==0
    assert exp.collect(tmp_path)['excluded']=={'A000001':'disputed'}
    assert exp.dispute_step(job,dict(m,series='unrelated')) is None
