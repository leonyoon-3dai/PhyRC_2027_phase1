"""Offline checks for B056 and its local automatic descendants."""
import os
from pathlib import Path
import pytest

from . import common as c, ab_launch, elbow_launch as e, post_wrap as p
from . import overhead_policy as op, strategy_director as director
from .test_hitl_lineage import record, automatic, task, SCOPE
from .test_v31_launch import path
from .test_post_wrap import observed


def test_b056_revalidation_and_followup(tmp_path,monkeypatch):
    job=path(tmp_path,'B',56)
    source=dict(id=53,at=89,run=p._DIRECT_PINS['B'][1],stage='wrists',
                digest=e.WORKING_DIGEST,frame=e.WORKING_FRAME)
    monkeypatch.setattr(c,'HOME',tmp_path)
    monkeypatch.setattr(ab_launch,'PACKAGE',tmp_path/'code-v32')
    monkeypatch.setattr(ab_launch,'dirs',lambda lane:job.parent.parent)
    monkeypatch.setattr(p,'_index',lambda job,n:{89:source})
    plan=e.direct_initial(job,'B')
    assert plan['source']==source
    h=plan['lessons'][0]
    assert h['working_support'] and h['direct_release']==[56,53,89]
    assert e.direct_assignment(job,'B',plan['test'],h,source)
    assert not e.direct_assignment(job,'B',plan['test'],h,dict(source,frame='other'))
    assert not e.direct_initial(job,'A') and not e.direct_initial(job,'B',88)
    assert not e.direct_initial(path(tmp_path,'B',57),'B')
    assert not e.direct_initial(path(tmp_path,'A',56),'A')
    book=dict(scope=SCOPE,cases=[])
    record(job.parent,book,'B',56,[h],task(57,source),src=source)
    m=dict(c.read(job/'launch.json'),test=plan['test'])
    c.write(job/'launch.json',m)
    book['cases'][0]['launch']=c.sha(job/'launch.json')
    c.write(job/'verified.json',dict(c.read(job/'verified.json'),launch=book['cases'][0]['launch']))
    assert op.for_launch(job,'B',plan['test'],[h],source)==[h]
    monkeypatch.setattr(director.strategy_memory,'snapshot',lambda *a:{})
    ctx=director.context(tmp_path,m)
    assert ctx['left_priority']['instruction']==e.WORKING_FOLLOW
    assert 'OPEN R1 DIRECTLY' not in str(ctx)
    for num in (57,58):
        child=path(tmp_path,'B',num)
        child.mkdir()
        test=task(num,source)
        rows=automatic(job.parent,book,'B',num,source)
        rows=op.for_launch(child,'B',test,rows,source)
        assert rows[0]['working_support'] and rows[0]['direct_center']
        assert 'direct_release' not in str(rows) and 'OPEN R1 DIRECTLY' not in str(rows)
        with pytest.raises(ValueError):op.for_launch(child,'B',test,[h],source)
        assert op.for_launch(child,'B',dict(test,mode='independent'),[],source)==[]
        record(job.parent,book,'B',num,rows,task(num+1,source),src=source)
    assert not p.working_support(dict(m,lane='A'))
    assert not p.working_support(dict(m,id=54))
    monkeypatch.setattr(ab_launch,'PACKAGE',tmp_path/'code-v31')
    with pytest.raises(ValueError):op.for_launch(job,'B',plan['test'],[h],source)


def test_occlusion_preserves_only_prior_coverage(tmp_path):
    hidden=dict(observed(),left_wrap='occluded',right_wrap='uncertain')
    out=dict(hidden,right_wrap='outside',right_state='lost',right_exposure_view='overview')
    for t,d in enumerate((hidden,out,hidden,observed(),hidden)):
        c.add(tmp_path/'decisions.jsonl',dict(d,at=t))
    assert p._continuous(tmp_path)=={0,3,4}
    assert not p.observed(hidden)


def test_archive_uses_same_observation_and_physics_as_b054():
    root=os.getenv('PHYRC_AB_ARCHIVE')
    if not root:pytest.skip('Optional archived B054')
    prev=c.read(path(Path(root),'B',54)/'launch.json')
    plan=e.direct_initial(path(Path(root),'B',56),'B')
    assert plan and plan['test']['slot']=='53@89'
    assert all(prev['source'][k]==plan['source'][k] for k in ('frame','at','id','run','digest'))
