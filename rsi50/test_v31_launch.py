"""Offline checks for the two first-observation HITL assignments."""
from copy import deepcopy
import os
from pathlib import Path

import pytest

from . import ab_launch, common as c, elbow_launch as e, post_wrap as p
from . import overhead_policy as policy, strategy_director as director
from .test_hitl_lineage import SCOPE, automatic, record, task


def path(root,lane,child):
    return root/('parallel' if lane=='B' else '')/'runs'/f'{child:06d}'


@pytest.mark.parametrize('lane',['A','B'])
def test_exact_direct_and_signed_continuation(tmp_path,monkeypatch,lane):
    child,parent,t=e.DIRECT[lane]
    job=path(tmp_path,lane,child)
    root=job.parent
    src=dict(id=parent,run=p._DIRECT_PINS[lane][1],at=t,digest='slot',stage='wrists')
    later=dict(id=child,run=f'parent-{child}',at=18,digest='future',stage='wrists')
    monkeypatch.setattr(p,'_index',lambda job,n:{t:src,t+1:dict(src,at=t+1)} if n==parent else {18:later})
    monkeypatch.setattr(c,'HOME',tmp_path)
    monkeypatch.setattr(ab_launch,'PACKAGE',tmp_path/'code-v31')
    monkeypatch.setattr(ab_launch,'dirs',lambda lane:root.parent)
    plan=e.direct_initial(job,lane)
    assert plan==e.direct_initial(job,lane,t) and plan['source']==src
    assert not e.direct_initial(job,lane,t+1)
    assert not e.direct_initial(job,'B' if lane=='A' else 'A',t)
    assert not e.direct_initial(path(tmp_path,lane,child+1),lane,t)
    assert not e.direct_initial(job,lane,float(t))
    head=plan['lessons'][0]
    assert head['direct_center'] and head['direct_release']==[child,parent,t]
    assert p.left_priority(dict(plan,lane=lane)) and 'OPEN R1 DIRECTLY' in head['operator_update']
    assert 'Do not wait for a target' in head['operator_update']
    assert e.direct_assignment(job,lane,plan['test'],head,src)
    assert not e.direct_assignment(job,lane,plan['test'],head,dict(src,parent_lane='C'))
    assert not e.direct_assignment(job,lane,dict(plan['test'],mode='active_test'),head,src)
    assert not e.direct_assignment(job,lane,dict(plan['test'],slot='reset'),head,src)
    book=dict(cases=[],scope=SCOPE)
    record(root,book,lane,child,plan['lessons'],task(child+1,later),src=src)
    launch=c.read(job/'launch.json')
    launch.update(test=plan['test'])
    c.write(job/'launch.json',launch)
    book['cases'][0]['launch']=c.sha(job/'launch.json')
    c.write(job/'verified.json',dict(c.read(job/'verified.json'),launch=book['cases'][0]['launch']))
    original=deepcopy(plan['lessons'])
    assert policy.for_launch(job,lane,plan['test'],plan['lessons'],src)==original
    assert plan['lessons']==original
    monkeypatch.setattr(director.strategy_memory,'snapshot',lambda *a:{})
    assert director.context(tmp_path,launch)['left_priority']['instruction']==e.DIRECT_FOLLOW
    for i,chosen in ((child+1,later),(child+2,src)):
        nxt=path(tmp_path,lane,i)
        test=task(i,chosen)
        with pytest.raises(ValueError):
            policy.for_launch(nxt,lane,test,plan['lessons'],chosen)
        auto=automatic(root,book,lane,i,chosen)
        record(root,book,lane,i,auto,task(i+1,src),src=chosen)
        out=policy.for_launch(nxt,lane,test,auto,chosen)
        assert out[0]['direct_center'] and out[0]['left_priority']
        assert out[0]['operator_update']==e.DIRECT_FOLLOW
        assert 'direct_release' not in str(out) and 'OPEN R1 DIRECTLY' not in str(out)
        explicit=[dict(operator_update='new specific request',exchange_goal='R0')]
        assert policy.for_launch(nxt,lane,test,explicit,chosen)==explicit
        assert not policy.for_launch(nxt,lane,dict(test,mode='independent'),[],chosen)
    c.write(job/'launch.json',{})
    assert not e.continue_mission(nxt,lane,test,auto,chosen)[0].get('direct_center')


@pytest.mark.parametrize('lane',['A','B'])
def test_owner_pinned_archives(lane):
    root=os.getenv('PHYRC_AB_ARCHIVE')
    if not root:pytest.skip('Optional local archive')
    child,parent,t=e.DIRECT[lane]
    job=path(Path(root),lane,child)
    origin=path(Path(root),lane,parent)
    if not (origin/'interrupted.json').is_file():pytest.skip('No v30 archive')
    assert p._stopped(origin,c.read(origin/'launch.json'))
    if not (origin/'closed.json').is_file():
        assert e.direct_initial(job,lane) is None
        pytest.skip('Pending independent review')
    plan=e.direct_initial(job,lane)
    assert plan and plan['source']['at']==t and plan['test']['slot']==f'{parent}@{t}'
    assert not p.eligible(job,dict(plan['source'],digest='changed'))
    assert not e.direct_initial(job,lane,p._DIRECT_PINS[lane][2])
