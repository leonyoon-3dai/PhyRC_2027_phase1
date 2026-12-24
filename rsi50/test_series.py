"""Offline tests for the review handoff. These use temporary manifests only."""
import json
import pytest
from . import review
from .common import read,write

def review_fixture(tmp_path,monkeypatch):
    root=tmp_path/'instance'
    job=root/'runs'/'000002'
    job.mkdir(parents=True)
    monkeypatch.setattr(review,'BASE',root)
    monkeypatch.setattr(review,'RUNS',job.parent)
    launch=dict(source=None,run='sample')
    answer={key:'sample' for key in review.REVIEW['required']}
    answer.update(issues=['steady'],selected_slot='reset',next_path='adapt',change='hem',
                  terminal_dressed=True,reviewable=True,restore_action_verified=False)
    verified=dict(run='sample',closed_valid=True,raw_points=50,success=True,trace='trace',report='report')
    return job,launch,dict(stage='finish',step=9),answer,verified

@pytest.mark.parametrize('case',['valid','parent','incomplete','not_dressed','partial','no_success','corrupt'])
def test_collection_requires_all_evidence(tmp_path,monkeypatch,case):
    job,m,end,answer,v=review_fixture(tmp_path,monkeypatch)
    if case=='parent':m['source']=dict(digest='digest')
    if case=='incomplete':v['closed_valid']=False
    if case=='not_dressed':answer['terminal_dressed']=False
    if case=='partial':v['raw_points']=40
    if case=='no_success':v['success']=False
    if case=='corrupt':answer['reviewable']=False
    issues=review.learn(job,m,end,{},answer,v)
    assert ('complete' in issues)==(case=='valid')
    assert (job/'demonstration.json').exists()==(case=='valid')
    assert read(review.BASE/'next.json')['source'] is None

def test_cross_lane_lesson_and_own_branch(tmp_path,monkeypatch):
    job,m,end,answer,v=review_fixture(tmp_path,monkeypatch)
    peer=review.BASE/'parallel/runs/000002'
    peer.mkdir(parents=True)
    write(peer/'lesson.json',dict(stage='enter',retain='earlier approach'))
    answer.update(selected_slot='2@4',next_path='early',terminal_dressed=False)
    item=dict(id=2,at=4,run=m['run'])
    review.learn(job,m,end,{'2@4':item},answer,v)
    plan=read(review.BASE/'next.json')
    assert plan['source']==item and plan['path']=='early'
    assert plan['lessons'][1]['retain']=='earlier approach'
    assert 'unpaired' in plan['lessons'][1]['context']

@pytest.mark.parametrize('probe,matched,approved,expected',[
    (False,True,True,False),(True,False,True,False),(True,True,False,False),(True,True,True,True)])
def test_restoration_requires_observed_action_and_review(tmp_path,monkeypatch,probe,matched,approved,expected):
    job,m,end,answer,v=review_fixture(tmp_path,monkeypatch)
    m['source']=dict(digest='parent')
    answer.update(restore_action_verified=approved,terminal_dressed=False)
    if probe:write(job/'probe.json',dict(at=1,observed_at=3))
    (job/'decisions.jsonl').write_text(json.dumps(dict(at=3 if matched else 2,restore_action='worked'))+'\n')
    issues=review.learn(job,m,end,{},answer,v)
    assert ('verified' in issues)==expected
    assert (job/'restored.json').exists()==expected
