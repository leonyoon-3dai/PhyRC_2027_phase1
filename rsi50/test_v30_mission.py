"""No simulator or model. Synthetic handoffs and optional read-only owner archives."""
from pathlib import Path
import os

import pytest

from . import ab_launch, common as c, elbow_launch as e, nemesis
from . import post_wrap as p, overhead_policy as policy, upper_strategy, upper_origins
from .test_hitl_lineage import SCOPE, automatic, record, task


def lesson():
    return dict(operator_update='Direct post-wrap instruction',rear_entry=True,retain_wrap=True,
                exchange_goal='R1',left_priority=True,post_wrap_only=True,upper_mission='overhead-v28')


@pytest.mark.parametrize('lane,anchor',[('A',41),('B',53)])
def test_explicit_then_signed_changed_origin(tmp_path,monkeypatch,lane,anchor):
    runs=tmp_path/('parallel' if lane=='B' else '')/'runs'
    job=runs/f'{anchor:06d}'
    src=dict(id=anchor-1,at=12,run=p._PINNED[lane][1],stage='wrists')
    monkeypatch.setattr(p,'_index',lambda j,n:{12:src,22:dict(src,at=22)})
    plan=e.initial(job,lane,at=12)
    assert plan['source']==src and plan['test']['slot']==f'{anchor-1}@12'
    assert plan['operator_update'] and plan['test']['mode']=='adaptive'
    assert e.initial(job,lane)['source']['at']==22
    assert not e.initial(job,lane,at=11)
    assert not e.initial(job,'A' if lane=='B' else 'B')
    assert not e.initial(job.parent/f'{anchor+1:06d}',lane)
    assert nemesis.prepare(job,lane,src,SCOPE,plan,plan['lessons'])==(plan['test'],plan['lessons'])
    book=dict(cases=[],scope=SCOPE)
    after=dict(id=anchor,at=31)
    record(runs,book,lane,anchor,plan['lessons'],task(anchor+1,after),src=src)
    first=automatic(runs,book,lane,anchor+1,after)
    out=e.continue_mission(runs/f'{anchor+1:06d}',lane,task(anchor+1,after),first,after)
    assert out[0]['left_priority'] and out[0]['exchange_lineage']['origin']==anchor
    assert not first[0].get('left_priority')
    assert not {'open','confirmed','held','support','upper_ready','center_recheck'} & set(out[0])
    record(runs,book,lane,anchor+1,out,task(anchor+2,src),src=after)
    second=automatic(runs,book,lane,anchor+2,src)
    out=e.continue_mission(runs/f'{anchor+2:06d}',lane,task(anchor+2,src),second,src)
    assert out[0]['left_priority'] and out[0]['operator_update']==e.objective(lane)
    c.write(job/'launch.json',{})
    assert e.continue_mission(runs/f'{anchor+2:06d}',lane,task(anchor+2,src),second,src)==second


def test_recovery_defaults_and_frozen_isolation(tmp_path,monkeypatch):
    monkeypatch.setattr(c,'HOME',tmp_path)
    monkeypatch.setattr(ab_launch,'PACKAGE',tmp_path/'code-v30')
    monkeypatch.setattr(ab_launch,'dirs',lambda lane:tmp_path)
    src=dict(id=40,at=264)
    monkeypatch.setattr(e,'require',lambda job,source:None)
    monkeypatch.setattr(p,'eligible',lambda job,source:True)
    job=tmp_path/'runs/000042'
    job.mkdir(parents=True)
    live=policy.for_launch(job,'A',dict(mode='adaptive'),[],src)
    repair=dict(source=src,test=dict(mode='adaptive',target='both_wrists'),technical_recovery={'prior':41})
    assert e.plan_for(job,repair,'A',lambda src:src)['test']['target']=='forearms'
    assert repair['test']['target']=='both_wrists'
    assert p.left_priority(dict(lessons=live,lane='A'))
    for mode in ['independent','active_test']:
        assert policy.for_launch(job,'A',dict(mode=mode),[],src)==[]
        assert not p.left_priority(dict(lessons=live,lane='A',test=dict(mode=mode)))
    explicit=[dict(operator_update='different assignment')]
    assert not policy.for_launch(job,'A',dict(mode='adaptive'),explicit,src)[0].get('left_priority')
    monkeypatch.setattr(ab_launch,'PACKAGE',tmp_path/'code-v29')
    assert not policy.for_launch(job,'A',dict(mode='adaptive'),[],src)[0].get('left_priority')


def test_center_retest_comes_only_from_the_exact_linked_slot(tmp_path,monkeypatch):
    from . import axis_audit
    job=tmp_path/'parallel/runs/000054'
    source=dict(id=53,at=20)
    test=task(54,source)
    monkeypatch.setattr(axis_audit,'_index',lambda *a:{20:(source,{'at':20})})
    data=dict(center_exchange=dict(stage='linked'),exchange=dict(repinch=dict(R1=dict(tested=19))))
    monkeypatch.setattr(upper_origins,'_packet',lambda *a:dict(bilateral_check=data))
    out=e.continue_mission(job,'B',test,[lesson()],source)
    assert out[0]['center_recheck'] and 'No inherited' in out[0]['operator_update']
    assert not e._center_was_linked(job,dict(source,at=15))
    data['exchange']['repinch']['R1']['tested']=21
    assert not e._center_was_linked(job,source)
    data['center_exchange']['stage']='pending'
    data['exchange']['repinch']['R1']['tested']=19
    assert not e._center_was_linked(job,source)


def test_protect_left_anchor_and_skip_only_obsolete_diagonal(monkeypatch):
    d=dict(wrap_test='feed',jaw_goal_W_mm=[0,-15,-10,0,0,0,8,8],
           segments=[dict(robots=[[0]*8+[-1],[0]*9])])
    q=dict(lane='B',lessons=[lesson()],upper_test=dict(exchange_goal='R1'),
           elbow_transfer=dict(active=True,phase='diagonal'))
    monkeypatch.setattr(upper_strategy,'_secure',lambda *a:True)
    assert not upper_strategy.exchange_order(d,q)
    assert policy.diagonal_error(d,q)
    q['left_transfer']=dict(mode='center_exchange')
    assert 'R0' in upper_strategy.exchange_order(d,q)
    assert not policy.diagonal_error(d,q)
    assert not upper_strategy.exchange_order(dict(d,close_run=True),q)


@pytest.mark.parametrize('lane,n,t,end',[('A',41,264,272),('B',53,256,257)])
def test_optional_real_owner_checkpoints(lane,n,t,end):
    root=os.getenv('PHYRC_AB_ARCHIVE')
    if not root:pytest.skip('Optional local archive')
    job=Path(root)/('parallel' if lane=='B' else '')/'runs'/f'{n:06d}'
    parent=job.parent/f'{n-1:06d}'
    if not (parent/'closed.json').exists():pytest.skip('Pending archival closure')
    plan=e.initial(job,lane)
    assert plan and plan['source']['at']==t and e.initial(job,lane,t)==plan
    assert e.initial(job,lane,end) is None
    assert not p.eligible(job,dict(plan['source'],digest='tampered'))
    assert p.eligible(job,plan['source'])
    assert not p.eligible(job,dict(plan['source'],parent_lane='B' if lane=='A' else 'A'))
    m=dict(c.read(parent/'launch.json'),id=n,lessons=plan['lessons'],source=plan['source'])
    readings={}
    upper_origins.attach(Path(root),m,{plan['test']['slot']:plan['source']},readings)
    sample=readings['upper_origins']['post_transfer'][plan['test']['slot']]
    assert sample['left'][2] and sample['right'][2]
