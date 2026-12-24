"""Offline synthetic A/B parent and restored attempts."""
import pytest
from . import experience as e, ab_learning as ab
from .test_experience import fixture, SCOPE
from .test_exclusion_a import example


def setup(home,monkeypatch):
    monkeypatch.setenv('PHYRC_ULTRA_AB','1')
    p,m=example(home,'B',1)
    src=dict(id=1,run=m['run'],root=m['run'],digest='d',stage='wrists',at=2,frame='rgb')
    e.store(p/'checkpoints.json',[src])
    pin=e.snapshot(home,SCOPE)
    pin['book']['catalog']=[]
    pin['sha']=e.digest(pin['book'])
    j=fixture(home,'B',n=2,source=src)
    e.store(j/'experience.json',pin)
    e.store(j/'launch.json',dict(e.read(j/'launch.json'),series=e.SERIES,experience_sha=e.sha(j/'experience.json')))
    e.store(j/'verified.json',dict(e.read(j/'verified.json'),launch=e.sha(j/'launch.json')))
    return p,j,src


def test_restore_only_is_scoped_negative_evidence(tmp_path,monkeypatch):
    p,j,s=setup(tmp_path,monkeypatch)
    pin=e.snapshot(tmp_path,SCOPE)
    book=pin['book']
    x=book['cases'][-1]
    assert x['kind']=='restore_only' and not x['events']
    assert x['eligible_after'] is x['support'] is x['slot'] is None
    d=x['restore_diagnostic']
    assert d['parent_run']==s['run'] and d['parent_at']==2 and d['first_at']==0
    assert d['first_axes']==['R0.forward+'] and d['first_effect']=='motion1'
    assert x not in ab.candidates(book['cases'])
    book['catalog']=[dict(origin='Max after B000001',id='max-parent',stage=['wrists'],cause='no response',
                          counter='slipped',keep='unverified move',support=['left'])]
    pin['sha']=e.digest(book)
    r=e.retrieve(pin,'wrists','left',restoring=True,lane='B',source=s)
    assert [c['id'] for c in r['cards']]==['restore.recheck']
    assert not r['observed_examples'] and not r['review_examples']
    info=r['restore_diagnostics']
    assert info['source_failures'][0]['match']=='same_slot'
    assert info['max_diagnostics'][0]['cause']=='no response'
    assert 'B2 avoid_repeating' in str(r) and 'B2 falsifier' in str(r)
    for view in [r,e.review_context(pin,{'wrists'},lane='B',source=s),e.discoveries(pin)]:
        assert 'B2 next_experiment' not in str(view) and 'unverified move' not in str(view)
    assert not e.restore_diagnostics(pin,'A',s)
    assert not e.restore_diagnostics(pin,'B',dict(s,root='other'))
    assert not e.restore_diagnostics(pin,'B',s,{'pickup'})
    sibling=e.restore_diagnostics(pin,'B',dict(s,at=1,digest='d2'))
    assert sibling['source_failures'][0]['match']=='same_parent'
    lesson=dict(approved_branch=dict(from_run=x['run'],next_test='test only',retain='false grip'))
    hitl=dict(operator_update='inspect fold')
    out=e.screen_legacy([lesson,hitl],pin,'B')
    assert out[1]==hitl and 'false grip' not in str(out)
    assert 'Untested hypothesis' in str(out) and 'test only' in str(out)


def test_invalid_parent_slot_and_unreviewed_child(tmp_path,monkeypatch):
    p,j,s=setup(tmp_path,monkeypatch)
    e.store(p/'checkpoints.json',[dict(s,frame='wrong')])
    with pytest.raises(ValueError,match='restore lineage'):e.case(j,'B')
    e.store(p/'checkpoints.json',[s])
    (j/'ultra/abc/response.json').write_text('{}')
    pin=e.snapshot(tmp_path,SCOPE)
    assert 'B000002' in pin['excluded']
    assert not e.restore_diagnostics(pin,'B',s)


def test_new_local_is_never_matched_to_parent(tmp_path,monkeypatch):
    p,j,s=setup(tmp_path,monkeypatch)
    e.store(j/'probe.json',dict(at=0,observed_at=1,baseline='new_local'))
    e.store(j/'restored.json',dict(parent='d',run='B2'))
    x=e.case(j,'B')
    assert x['slot'] is None and x['from_slot']=='d' and x['eligible_after']==1
    assert [z['at'] for z in x['events']]==[1,2]
    assert ab.context(j,x)['baseline'].startswith('new_local')
    e.store(j/'probe.json',dict(at=0,observed_at=1))
    assert e.case(j,'B')['slot']=='d'
