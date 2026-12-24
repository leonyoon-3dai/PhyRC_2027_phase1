"""Closed synthetic evidence, never submit a model call or launch a simulator."""
import pytest
from . import ab_learning as ab, experience as exp
from .test_experience import fixture,SCOPE

def test_isolated_history(tmp_path,monkeypatch):
    monkeypatch.setenv('PHYRC_ULTRA_AB','1')
    old=tmp_path/'history'
    fixture(old)
    ref=exp.snapshot(old,SCOPE)
    home=tmp_path/'new'
    exp.store(home/'reference-book.json',ref)
    monkeypatch.setattr(ab,'reference',lambda d:ref['book'])
    a=exp.freeze(home,home/'runs/000001',SCOPE)
    fixture(home,n=2)
    b=exp.freeze(home,home/'parallel/runs/000001',SCOPE)
    assert a['sha']==b['sha']
    assert [c['id']for c in b['book']['cases']]==['history-A000002']
    next_run=exp.freeze(home,home/'runs/000003',SCOPE)
    assert [c['id']for c in next_run['book']['cases']]==['history-A000002','A000002']
    assert next_run['sha']!=a['sha'] and exp.freeze(home,home/'runs/000001',SCOPE)==a

def trial(i,**kw):
    t=dict(lane='A',slot='a',root='parent',run=str(i),finished=i,relation='applied',result='retained_gain',branch=True)
    t.update(kw);return t

def test_promote_and_revoke():
    contrast=trial(1,relation='comparison',result='no_gain')
    candidate=trial(2)
    reset=trial(3,slot=None,branch=False,root='new')
    second=trial(4,lane='B',slot=None,branch=False,root='new2')
    assert ab.grade([])=='proposal'
    assert ab.grade([candidate,reset,second])=='component'
    assert ab.grade([candidate,contrast,reset])=='matched_branch'
    assert ab.grade([candidate,contrast,reset,dict(second,root='new')])=='matched_branch'
    assert ab.grade([candidate,contrast,reset,dict(second,lane='A')])=='matched_branch'
    assert ab.grade([candidate,contrast,reset,dict(second,result='local_gain')])=='matched_branch'
    assert ab.grade([candidate,dict(contrast,slot='else'),reset,second])=='component'
    assert ab.grade([candidate,dict(contrast,lane='B'),reset,second])=='component'
    promoted=[candidate,contrast,reset,second]
    assert ab.grade(promoted)=='matched_branch'
    assert ab.grade([trial(1,result='no_gain')])=='unresolved'
    validated=dict(candidate,validated_against=contrast['run'])
    assert ab.grade([validated,contrast])=='validated_counterexample'
    assert ab.grade([dict(validated,validated_against='wrong'),contrast,reset,second])=='matched_branch'
    assert ab.grade([dict(validated,result='local_gain'),contrast,reset,second])=='matched_branch'
    assert ab.grade([validated,contrast,reset,dict(second,root='new')])=='validated_counterexample'
    assert ab.grade([validated,contrast,reset,dict(second,lane='A')])=='validated_counterexample'
    assert ab.grade([validated,contrast,reset,dict(second,result='local_gain')])=='validated_counterexample'
    promoted=[validated,contrast,reset,second]
    assert ab.grade(promoted)=='preferred'
    assert ab.grade(promoted+[trial(5,result='no_gain')])!='preferred'
    assert ab.grade(promoted+[trial(5,result='loss')])=='withdrawn'


def reports():
    """Two later Max reports both saw the first proposal in their own snapshots."""
    def report(i):
        c=dict(run='run'+str(i),id=f'B{i:06d}',finished=i,branch=True,kind='candidate',
               scope=SCOPE,trace=f'trace{i}',review=f'review{i}',slot='digest',family='parent',
               events=[],version='v')
        q=dict(stage='wrists',support='left',condition='open',proposal='feed',reject_if='slip',
               recovery='lower',retained='grip',predicted='passage',failure_mode='fold',trials=[])
        return dict(source=c,meta=dict(prior=[],frames=[0,1,2]),report=q,response=str(i))
    proposal=report(1)
    card=ab.catalog([proposal])[0]
    baseline=report(3)
    success=report(4)
    for rec,good in ((baseline,False),(success,True)):
        ev=dict(stage='wrists',at=0,until=1,outcome='observed_gain' if good else 'counterexample',
                goal='advanced' if good else 'stalled',evidence='cloth motion',support_before='left',
                support_after='left',next_stage='wrists')
        rec['source']['events']=[ev,dict(ev,at=1,until=2,next_stage='arms')]
        rec['meta']['prior']=[card]
        rec['report']['trials']=[dict(candidate=card['id'],at=0,relation='applied' if good else 'comparison',
            tool_responded=True,cloth_advanced=good,prior_gain_retained=True,next_stage_verified=good,
            reviewed_gain=good,regression=False,explanation='observed')]
    baseline['nemesis']=dict(verdict='failure_observed',run='run3',trace='trace3',review='review3',target='arms')
    success['nemesis']=dict(verdict='validated_counterexample',run='run4',trace='trace4',target='arms',
                            review='review4',baseline_id='B003',baseline_run='run3')
    return [proposal,baseline,success]


@pytest.mark.parametrize('invalid',[dict(run='other'),dict(trace='other'),dict(review='other'),
                                    dict(verdict='unresolved'),dict(baseline_id='A003'),dict(target='other'),
                                    dict(baseline_run='run1')])
def test_ledger_identity(invalid):
    data=reports()
    assert ab.catalog(data)[0]['class']=='validated_counterexample'
    data[-1]['nemesis'].update(invalid)
    assert ab.catalog(data)[0]['class']=='matched_branch'


def test_ledger_requires_unique_prior_and_visible_trials():
    data=reports()
    data[-1].pop('nemesis')
    assert ab.catalog(data)[0]['class']=='matched_branch'
    data=reports()
    data[1]['report']['trials'].append(dict(data[1]['report']['trials'][0],at=1))
    assert ab.catalog(data)[0]['class']=='matched_branch'
    data=reports()
    data[1]['meta']['prior']=[]
    assert ab.catalog(data)[0]['class']=='component'
    data=reports()
    data[1]['source']['version']='other'
    assert ab.catalog(data)[0]['class']=='matched_branch'
    data=reports()
    data[1].pop('nemesis')
    assert ab.catalog(data)[0]['class']=='matched_branch'
    data=reports()
    data[-1]['meta']['frames']=[0,2]
    assert ab.catalog(data)[0]['class']=='proposal'
    data=reports()
    data[-1]['source']['slot']=None
    assert ab.catalog(data)[0]['class']=='component'
    data=reports()
    data[1]['report']['trials'][0]['relation']='applied'
    card=ab.catalog(data[:2])[0]
    assert card['class']=='unresolved'
    advice=ab.recommendations(dict(catalog=[card]),{'wrists'},'left')[0]
    assert advice['unresolved']=='observed' and 'avoid' not in advice


def test_adjudication_is_read_fresh_and_revocable(tmp_path,monkeypatch):
    import sys,types
    def protect(job):
        v=exp.read(job/'nemesis.json')
        if v.get('broken'):raise ValueError('bad receipt')
        return dict(run=v['run']),v
    monkeypatch.setattr(sys.modules[__package__],'nemesis',types.SimpleNamespace(protect=protect),raising=False)
    rows=reports()
    verdict=rows[-1].pop('nemesis')
    exp.store(exp.directories(tmp_path)['B']/'runs/000003/nemesis.json',rows[1].pop('nemesis'))
    cases=[r['source'] for r in rows]
    for c in cases:
        exp.store(tmp_path/'learning'/ab._id(c)/'accepted.json',{})
    monkeypatch.setattr(ab,'reference',lambda home:dict(scope=SCOPE,cases=[]))
    monkeypatch.setattr(ab,'_verified',lambda folder,c:dict(next(r for r in rows if r['source']==c)))
    job=exp.directories(tmp_path)['B']/'runs/000004'
    exp.store(job/'closed.json',{})
    ledger=job/'nemesis.json'
    def level():
        book=dict(scope=SCOPE,cases=cases[:])
        ab.integrate(tmp_path,book,{})
        return book['catalog'][0]['class']
    before=ab.changes(tmp_path)
    assert level()=='matched_branch'
    exp.store(ledger,verdict)
    assert before!=ab.changes(tmp_path) and level()=='validated_counterexample'
    exp.store(ledger,dict(verdict,broken=True))
    assert level()=='matched_branch'
    exp.store(ledger,dict(verdict,verdict='unresolved'))
    assert level()=='matched_branch'
    ledger.write_text('incomplete')
    assert level()=='matched_branch'
    exp.store(ledger,verdict)
    cases.remove(rows[1]['source'])
    assert level()=='component'

def test_goals():
    ev=dict(stage='wrists',at=0,until=2,outcome='observed_gain',goal='advanced',evidence='cloth motion',
            support_before='left',support_after='both',next_stage='wrists')
    t=dict(at=0,relation='applied',tool_responded=True,cloth_advanced=True,prior_gain_retained=True,
           next_stage_verified=True,reviewed_gain=True,regression=False)
    follow=dict(ev,at=2,until=3,next_stage='arms')
    c=dict(events=[ev,follow],kind='candidate')
    assert ab.trial_outcome(c,ev,t)=='retained_gain'
    assert ab.trial_outcome(dict(c,events=[ev]),ev,t)=='local_gain'
    assert ab.trial_outcome(c,dict(ev,goal='stalled'),t)=='unclear'
    assert ab.trial_outcome(c,dict(ev,support_after='left',support_before='both'),t)=='unclear'
    assert ab.trial_outcome(c,dict(ev,outcome='interrupted'),t)=='untested'
    assert ab.trial_outcome(c,ev,dict(t,regression=True))=='loss'
    assert ab.trial_outcome(c,ev,dict(t,relation='mismatch'))=='untested'
    assert ab.trial_outcome(c,ev,dict(t,reviewed_gain=False))=='unclear'

def test_new_episodes_only(tmp_path,monkeypatch):
    import sys,types
    costs=[]
    def record(job):
        costs.append(job)
        raise OSError('optional statistics unavailable')
    monkeypatch.setattr(sys.modules[__package__],'nemesis',types.SimpleNamespace(refresh_costs=record),raising=False)
    monkeypatch.setenv('PHYRC_ULTRA_AB','1')
    home=tmp_path/'private'
    j=fixture(home,n=2)
    book=exp.snapshot(home,SCOPE)
    book['book']['catalog']=[]
    book['sha']=exp.digest(book['book'])
    exp.store(j/'experience.json',book)
    launch=exp.read(j/'launch.json')
    launch['experience_sha']=exp.sha(j/'experience.json')
    exp.store(j/'launch.json',launch)
    v=exp.read(j/'verified.json')
    v['launch']=exp.sha(j/'launch.json')
    exp.store(j/'verified.json',v)
    c=exp.case(j,'A')
    assert ab.candidates([dict(c,historical=True)])==[]
    assert ab.candidates([dict(c,kind='restore_only')])==[]
    assert ab.candidates([c])==[c]
    analysis=dict(failure_mode='fold',retained='left',proposal='feed',condition='open',stage='wrists',
                  support='left',predicted='rim follows',reject_if='slip',recovery='lower',trials=[])
    def offline(folder,effort,prompt,*args,**kwargs):
        assert effort=='max' and 'raw_points' not in prompt
        assert 'Lack of progress remains unresolved' in prompt
        folder.mkdir(parents=True)
        (folder/'prompt.txt').write_text(prompt)
        exp.store(folder/'receipt.json',dict(status='verified',model=ab.astra.MODEL,effort=effort,
                  agent_spawns=0,prompt_sha256=exp.sha(folder/'prompt.txt')))
        exp.store(folder/'response.json',analysis)
        return analysis
    monkeypatch.setattr(ab,'screenshots',lambda *a:[])
    monkeypatch.setattr(ab.astra,'ask',offline)
    ab.analyze(home,c,ab.Stopped(home))
    assert costs==[j]
    def failed(*a,**k):
        raise RuntimeError('no capacity')
    monkeypatch.setattr(ab.astra,'ask',failed)
    with pytest.raises(RuntimeError,match='no capacity'):ab.analyze(home,c,ab.Stopped(home))
    assert costs==[j,j]
    dst=home/'learning'/ab._id(c)
    record=ab._verified(dst,c)
    cards=ab.catalog([record])
    assert cards[0]['class']=='proposal'
    views=dict(catalog=cards)
    assert ab.recommendations(views,{'wrists'},'left')[0]['keep']=='feed'
    assert not ab.recommendations(views,{'wrists'},'unverified')
    assert not ab.recommendations(views,{'wrists'},'right')
    acc=exp.read(dst/'accepted.json')
    # Existing sealed Max receipts remain usable under their original exact policy.
    path=dst/acc['attempt']
    (path/'prompt.txt').write_text(ab.LEGACY_POLICY+ab.compact(record['meta']))
    receipt=exp.read(path/'receipt.json')
    exp.store(path/'receipt.json',dict(receipt,prompt_sha256=exp.sha(path/'prompt.txt')))
    assert ab._verified(dst,c)==record
    (dst/acc['attempt']/'response.json').write_text('{}')
    with pytest.raises(ValueError):ab._verified(dst,c)
