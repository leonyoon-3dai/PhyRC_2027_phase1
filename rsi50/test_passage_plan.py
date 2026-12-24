"""Offline comparison of signed strategy assignments and public physical responses."""
import os
from pathlib import Path

import pytest

from . import common as c, passage_plan as pp, strategy_director as director
from . import origin_history, origin_choice, review, nemesis
from .test_strategy_director import accepted, roots
from .test_transfer_portfolio import answer


def proposal(key='reset'):
    a=answer(key)
    a['origin_review']['passage_change']=dict(
        shared_constraint=True,delivery='Roll delivered while opposite grip steady. Blue did not follow.',
        comparison='The same covered hand and fixed panel as at B031 remain unresolved.',
        retire='Repeated lateral span adjustment',
        first_intervention='Feed both pinches along the elbow axes with support-side slack',
        execution_check='Compare both jaw axes, clearance and grip coupling after settling.',
        observable_difference='The central panel advances over a stripe with both margins.',
        fallback='Change right free suspension before left rise if both layers stay together.')
    c.jsonschema.validate(a['origin_review'],origin_choice.SCHEMA)
    return a


def event(**kw):
    return dict(dict(stage='wrists',at=5,until=10,nonzero_steps=3,path_mm=[4,2],
        effect='uncertain',goal='retained',sent=['R1.left+'],
        test='Move R1 outward 6 mm',cloth_report='Blue stays near the same stripes.'),**kw)


def test_qualitative_current_evidence():
    assert pp._effects([event()])[0]['signal']=='panel follow unresolved'
    assert pp._effects([event(cloth_report='Yellow and blue stayed coupled.')])[0]['signal']=='possible coupled layers'
    assert not pp._effects([event(nonzero_steps=0),event(goal='settling'),event(path_mm=None)])
    assert not pp._effects([event(),event(goal='advanced',effect='progress')])
    assert pp._effects([event(blocked=['drift'])])[0]['delivery']=='interrupted'


def test_physical_revision_across_distinct_slots():
    history=dict(passage=dict(change_required=True,same_root_jobs=[28,29],current=[],
                        earlier=[dict(last=pp._effects([event()])[0])]))
    ctx=dict(origin_history=history)
    a=proposal('29@10')
    a['strategy']['replace']=False
    assert 'replace=true' in pp.check(a,ctx)
    a['strategy']['replace']=True
    assert not pp.check(a,ctx)
    change=a['origin_review']['passage_change']
    change['first_intervention']='Move R1 outward 17 mm'
    assert 'already unresolved' in pp.check(a,ctx)
    change['shared_constraint']=False
    assert not pp.check(a,ctx)
    a['strategy']['replace']=False
    a['research']=dict(next_mode='independent')
    assert not pp.check(a,ctx)
    a['research']=dict(next_mode='adaptive')
    change['execution_check']=change['observable_difference']
    assert 'tool travel' in pp.check(a,ctx)


def test_imported_origin_does_not_alias_local_slot():
    trials=[(dict(id='A028',root='B020',verdict='interrupted'),{},None)]
    launch=dict(id=34,lane='B',run='B034',source=dict(id=28,parent_lane='A',at=234))
    v=origin_history._summarize(trials,'B',{},launch,imported=True)
    assert v['start']=='A028@234' and v['root']=='B020'
    assert v['lanes']['A']['runs']==0


def test_handover_once_then_signed_change(tmp_path,monkeypatch):
    prev,job,m=roots(tmp_path)
    m.update(revision='transfer-v20',route='reference',package='old',test=dict(mode='adaptive'))
    c.write(prev/'launch.json',m)
    accepted(prev/'ultra',dict.fromkeys(['observed_progress','blocked_by','retain','avoid_repeating',
        'next_experiment','falsifier','why_this_start','restore_evidence'],'prior'))
    monkeypatch.setattr(c,'HOME',tmp_path)
    monkeypatch.setattr(nemesis,'VERSION','passage-v21')
    monkeypatch.setattr(nemesis,'protect',lambda _:(m,{}))
    monkeypatch.setattr(review,'catalog',lambda _: {})
    monkeypatch.setattr(director.wrist_learning,'reference_images',lambda *a:[])
    def ask(folder,effort,prompt,schema,images,state):
        a=proposal()
        c.jsonschema.validate(a,schema)
        accepted(folder,a)
        return a
    monkeypatch.setattr(c,'ask',ask)
    external=dict(lessons=[dict(operator_update='test designated paired origin')])
    assert director.bootstrap(job,prev,external) is external
    plan=director.bootstrap(job,prev,dict(test=m['test']))
    assignment=director.validated_mandate(job,plan,plan['test'],None)
    assert assignment['passage_change']['first_intervention'].startswith('Feed both')
    c.write(prev/'launch.json',dict(m,revision='passage-v21'))
    assert director.bootstrap(job,prev,plan) is plan
    plan['mandate']['passage_change']['first_intervention']='wrong action'
    with pytest.raises(ValueError):
        director.validated_mandate(job,plan,plan['test'],None)


@pytest.mark.parametrize('lane,number',[('A',28),('B',29),('B',31),('B',32)])
def test_archived_reassessment(monkeypatch,lane,number):
    archive=os.getenv('PHYRC_AB_ARCHIVE')
    if not archive:pytest.skip('Supply PHYRC_AB_ARCHIVE to inspect signed public logs')
    home=Path(archive)
    base=home/('parallel' if lane=='B' else '')/'runs'
    job=base/f'{number:06d}'
    launch=c.read(job/'launch.json')
    slots={f"{s['id']}@{s['at']}":s for s in c.read(job/'checkpoints.json')}
    monkeypatch.setattr(c,'HOME',home)
    r=dict(run=number,probe=c.read(job/'probe.json'))
    origin_choice.attach(r,launch,slots)
    plan=r['origin_history']['passage']
    assert plan['change_required'] and plan['current']
    assert number in plan['same_root_jobs']
    assert any(row['scope'] in ('local','unmatched') for row in plan['earlier'])
    a=proposal()
    a['strategy']['replace']=False
    assert pp.check(a,r)
    a['strategy']['replace']=True
    assert not pp.check(a,r)


@pytest.mark.parametrize('lane,tick,job_id',[('A',408,29),('B',234,34)])
def test_designated_origins(tmp_path,monkeypatch,lane,tick,job_id):
    from . import cross_origin
    archive=os.getenv('PHYRC_AB_ARCHIVE')
    if not archive:pytest.skip('Supply PHYRC_AB_ARCHIVE for the designated starts')
    home=Path(archive)
    parent=home/'runs/000028'
    src=next(s for s in c.read(parent/'checkpoints.json') if s['at']==tick)
    if lane=='B':
        src=dict(src,lane='A',parent_lane='A',origin_label='A028@234')
        assert cross_origin.imported_source(src,lane)
        if (parent/'closed.json').exists():
            assert cross_origin.a028_source(home,src)[0]==parent
    monkeypatch.setattr(c,'LANE',lane)
    prev=home/('parallel' if lane=='B' else '')/'runs'/f'{job_id-1:06d}'
    req=dict(source=src,lessons=[dict(operator_update='assigned test')])
    assert director.bootstrap(tmp_path,prev,req) is req
    assert nemesis.origin(src)==('28@408' if lane=='A' else 'A028@234')
    family=[(dict(id='A028',root='B020',verdict='interrupted'),{},None)]
    m=dict(lane=lane,source=src,id=job_id,run='test')
    h=origin_history._summarize(family,lane,{},m,imported=lane=='B')
    assert h['start']==f'A028@{tick}' and h['root']=='B020'
