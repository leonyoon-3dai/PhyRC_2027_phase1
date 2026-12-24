"""History and reset tests. No calls, simulation or writes to campaign data."""
from pathlib import Path
import os
import pytest

from . import common as c, hitl_lineage as h, review, nemesis, strategy_director
from .test_hitl_lineage import record, automatic, instruction, task, SCOPE


def test_adaptive_wrap_history_bound_to_the_selected_slot(tmp_path,monkeypatch):
    note=dict(instruction('R1'),retain_wrap=True,parent_wrap_observed={'wrong':'old parent'})
    book=dict(scope=SCOPE,cases=[])
    src=dict(id=36,at=69)
    record(tmp_path,book,'A',37,[note],task(38,src))
    def prior(job,lane,source):
        assert lane=='A' and job.name=='000038' and source==src
        return dict(lane='A',slot='36@69',right=dict(scope='at_checkpoint',at=69))
    monkeypatch.setattr(h,'parent_wrap_observed',prior)
    actual=automatic(tmp_path,book,'A',38,src)
    assert actual[0]['exchange_goal']=='R1' and actual[0]['rear_entry'] and actual[0]['retain_wrap']
    assert actual[0]['parent_wrap_observed']['slot']=='36@69'
    assert not {'support','arms_bearing','lower_free','open_now'} & actual[0].keys()
    record(tmp_path,book,'A',38,actual,task(39),src=src)
    monkeypatch.setattr(h,'parent_wrap_observed',lambda *args: {})
    reset=automatic(tmp_path,book,'A',39)
    assert reset[0]['retain_wrap'] and 'parent_wrap_observed' not in reset[0]
    assert automatic(tmp_path,book,'A',39,test=task(39,mode='independent'),lessons=[])==[]


@pytest.mark.parametrize('lane,idx,at,when,scope',[
    ('A',35,375,263,'earlier_only'),('A',35,263,263,'at_checkpoint'),
    ('B',46,29,29,'at_checkpoint'),('B',46,45,29,'earlier_only')])
def test_archived_current_and_challenged_wraps(lane,idx,at,when,scope):
    base=os.environ.get('PHYRC_AB_ARCHIVE')
    if not base:pytest.skip('Optional local signed observation history')
    runs=(Path(base) if lane=='A' else Path(base)/'parallel')/'runs'
    source=next(s for s in c.read(runs/f'{idx:06d}'/'checkpoints.json') if s['at']==at)
    job=runs/f'{idx+1:06d}'
    result=h.parent_wrap_observed(job,lane,source)
    assert result['slot']==f'{idx}@{at}'
    for side in ('left','right'):
        r=result[side]
        assert r['at']==when and r['scope']==scope
        if scope=='earlier_only':
            assert r['challenge']['verdict']=='revoked' and when<r['challenge']['at']<=at
        else:
            assert 'challenge' not in r
    assert not h.parent_wrap_observed(job,lane,dict(source,digest='wrong'))
    assert not h.parent_wrap_observed(job,lane,dict(source,parent_lane='other'))


def _fixture(route='compact'):
    m=dict(lane='A',id=36,series=h.SERIES,operator='ultra',cp3=review.wrist_slot.CP3,
           source={'id':35,'at':375,'digest':'prior'},run='practice',revision=nemesis.VERSION,
           route=route,test={'mode':'adaptive','target':'forearms'},strategy='09',experience_sha='known')
    verified=dict(run='practice',valid=True,closed_valid=True,raw_points=50,success=True,
                  awards=[],trace='x',report='y')
    research=dict(next_target='full_dress',next_mode='adaptive',expected_trigger='uninterrupted',
                  prediction='exit both cuffs',disproof='lost a return',value='reproduce',
                  actual_action=True,cloth_response='retained',trigger_observed=True,target_status='retained',
                  distinct_mechanism=False,prediction_result='supported',test_evidence='visible',regression='preserved')
    r=dict(reviewable=True,terminal_dressed=True,selected_slot='reset',next_path='late' if route=='compact' else 'early',
           strategy=dict(replace=True),research=research,issues=['improved'],change='grip',
           retain='S02 pickup, supported curl and rise',blocked_by='',avoid_repeating='drag',
           next_experiment='fresh complete reproduction',falsifier='lost a return',counterexample='drag',
           matched_condition='same hem',restore_action_verified=False, observed_progress='both cuffs and neck')
    return m,r,verified


@pytest.mark.parametrize('route,path',[('compact','late'),('reference','early')])
def test_practice_reproduced_from_zero_with_route_and_no_demo(tmp_path,monkeypatch,route,path):
    m,r,v=_fixture(route)
    old=dict(selected_slot='36@77',next_path='late')
    assert not review._reproduction_error(m,r)
    assert review._reproduction_error(m,dict(r,selected_slot='36@77'))
    job=tmp_path/'000036'
    (job/'ultra').mkdir(parents=True)
    for name,row in [('portfolio.json',{}),('initial-observation.json',{}),
                     ('physical-evidence.json',dict(events=[],trace={'usable':True})),
                     ('ultra/accepted.json',dict(sha='accepted'))]:
        c.write(job/name,row)
    monkeypatch.setattr(review,'BASE',tmp_path)
    monkeypatch.setattr(review.strategy,'verified_choice',lambda *a:old)
    monkeypatch.setattr(review.strategy,'applied_summary',lambda *a:{})
    issues=review.learn(job,m,dict(stage='finish',step=400),{'36@77':dict(id=36,at=77)},r,v)
    plan=c.read(tmp_path/'next.json')
    assert plan['source'] is None and plan['path']==path
    assert plan['test']['mode']=='adaptive' and plan['test']['target']=='full_dress'
    assert plan['test']==c.read(job/'nemesis.json')['next_test']
    assert plan['mandate']['origin']=='reset' and plan['mandate']['decision_sha']=='accepted'
    assert plan['lessons'][0]['reproduce_from_zero']['retain']==r['retain']
    assert 'complete' not in issues and not (job/'demonstration.json').exists()
    assert 'raw_points' not in str(plan) and 'approved_branch' not in str(plan)


@pytest.mark.parametrize('section,key,value',[
    (0,'source',None),(0,'cp3','other'),(1,'reviewable',False),(1,'terminal_dressed',False),
    (2,'valid',False),(2,'closed_valid',False),(2,'raw_points',49),(2,'success',False),(2,'run','other')])
def test_no_success_credit_without_independent_and_official_evidence(tmp_path,section,key,value):
    values=_fixture()
    values[section][key]=value
    assert not review._reproduce(tmp_path,*values)


def test_visual_only_never_becomes_a_wrist_or_load_approval(tmp_path,monkeypatch):
    from . import wrap_history
    monkeypatch.setattr(wrap_history,'_verified',lambda *a: (SCOPE,None))
    source=tmp_path/'000037'
    source.mkdir()
    c.add(source/'decisions.jsonl',dict(at=10,left='blue covers left hand',left_state='enveloped',
          left_wrap='covered',left_exposure_view='none',right='cuff exit',right_state='enveloped',
          right_wrap='cuff',right_exposure_view='none',effect='slipped'))
    c.add(source/'decisions.jsonl',dict(at=12,left_state='unknown',left_wrap='occluded',
          right_state='lost',right_wrap='outside',right_exposure_view='overview'))
    m=h.parent_wrap_observed(tmp_path/'000038','A',dict(id=37,at=10))
    assert m['left']['basis']=='visual_only' and m['right']['observed']=='cuff'
    assert 'challenge' not in m['right']
    n=h.parent_wrap_observed(tmp_path/'000038','A',dict(id=37,at=12))
    assert n['right']['challenge']['verdict']=='lost'
    assert n['left']['basis']=='visual_only' and n['left']['scope']=='earlier_only'
    assert 'challenge' not in n['left']
