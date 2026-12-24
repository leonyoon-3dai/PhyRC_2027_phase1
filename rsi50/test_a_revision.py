"""Synthetic A001 closure and physical slot receipts. No external services."""
import pytest
from participant.score_first import wrist_slot as ws
from . import a_revision as ar, strategy, review, runner, ab_operator, experience
from .common import add, astra, compact, read, sha, write


@pytest.fixture
def archive(tmp_path,monkeypatch):
    src=tmp_path/'runs/000001'
    j=tmp_path/'runs/000002'
    src.mkdir(parents=True)
    j.mkdir()
    out=tmp_path/'A/output/rsi50'
    result=out/ar.RUN/'result'
    result.mkdir(parents=True)
    (result/'rgbd.hdf5').write_bytes(b'test trace')
    m=dict(lane='A',series=ar.SERIES,run=ar.RUN,id=1,strategy='09',source=None,
           image=runner.IMAGE,seed=18207,friction=.5,cp3=ws.CP3)
    write(src/'launch.json',m)
    write(src/'end.json',dict(step=1444,run=ar.RUN))
    write(j/'launch.json',dict(m,run='new',id=2))
    slots={}
    with (src/'commands.jsonl').open('w') as f:
        for at in range(1445):
            f.write(compact(dict(step=at,frame=f'{at:064x}',save=True))+'\n')
    for at in [678,679,709,710,1364,1444]:
        frame=f'{at:064x}'
        folder=out/ar.RUN/'slots'/str(at)
        folder.mkdir(parents=True,mode=0o700)
        blob=folder/'slot_wrist.npz'
        blob.write_bytes(b'test slot')
        blob.chmod(0o600)
        receipt=ws._receipt(ar.RUN,at,frame,at/20,(blob.stat().st_size,sha(blob)))
        (folder/'receipt.json').write_bytes(ws._encode(receipt))
        (folder/'receipt.json').chmod(0o600)
        slots[f'1@{at}']=dict(id=1,run=ar.RUN,root=ar.RUN,stage='align',support='check',at=at,
                              digest=sha(folder/'receipt.json'),frame=frame)
    write(src/'checkpoints.json',list(slots.values()))
    (src/'decisions.jsonl').touch()
    v=dict(closed_valid=True,valid=True,run=ar.RUN,launch=sha(src/'launch.json'),
           decisions=sha(src/'decisions.jsonl'),commands=sha(src/'commands.jsonl'),trace=sha(result/'rgbd.hdf5'))
    write(src/'verified.json',v)
    write(src/'closed.json',dict(release=True,trace=v['trace']))
    flag=dict(type='support_misclassification',run=ar.RUN,from_step=1364,allowed=[679,709],reason='disputed')
    for name in ['error','dispute']:write(src/(name+'.json'),flag)
    write(src/'approved-revision.json',dict(type='HITL',selected='1@709',alternate='1@679',
        review_choice='1@709',digest=slots['1@709']['digest'],observation_sha=slots['1@709']['frame']))
    dst=src/'ultra'/('a'*32)
    dst.mkdir(parents=True)
    write(dst.parent/'accepted.json',dict(attempt=dst.name))
    for name in ['receipt.json','prompt.txt','response.json']:(dst/name).write_text('test')
    monkeypatch.setattr(ar,'SEAL',ar.seal(src))
    for mod in (review,runner):
        monkeypatch.setattr(mod,'LANE','A')
        monkeypatch.setattr(mod,'OUT',out)
        monkeypatch.setattr(mod,'RUNS',src.parent)
    monkeypatch.setattr(runner,'job_id',lambda i:src.parent/f'{i:06d}')
    monkeypatch.setattr(runner,'AB',True)
    return src,j,slots,dict(book=dict(scope=ar.scope(m),cases=[]))


def test_two_exact_parent_slots(archive):
    src,j,slots,pinned=archive
    assert not experience.collect(src.parents[1])['cases']
    assert set(strategy.prior_slots(j,'A',pinned))=={'1@679','1@709'}
    assert not strategy.prior_slots(j,'B',pinned)
    assert set(review.catalog(j))=={'1@679','1@709'}
    for key,item in slots.items():
        if key in ('1@679','1@709'):
            assert runner.validated(item)['support']=='check'
        else:
            with pytest.raises(ValueError):runner.validated(item)
    write(j/'launch.json',dict(read(j/'launch.json'),friction=.4))
    assert not strategy.prior_slots(j,'A',pinned)
    assert not review.catalog(j)


@pytest.mark.parametrize('file',['dispute.json','error.json','approved-revision.json','quarantine.json',
                               'verified.json','decisions.jsonl','ultra/accepted.json','closed.json'])
def test_no_fallback_for_missing_or_changed_receipts(archive,file):
    src,j,slots,pinned=archive
    if file in ('dispute.json','error.json'):(src/file).unlink()
    else:write(src/file,{})
    assert not strategy.prior_slots(j,'A',pinned)
    assert not review.catalog(j)
    with pytest.raises(ValueError):runner.validated(slots['1@709'])


def test_bad_slot_isolated_and_trace_revalidated(archive):
    src,j,slots,pinned=archive
    out=runner.OUT/ar.RUN
    (out/'slots/709/slot_wrist.npz').write_bytes(b'different')
    assert set(strategy.prior_slots(j,'A',pinned))=={'1@679'}
    assert set(review.catalog(j))=={'1@679'}
    with pytest.raises(ValueError):runner.validated(slots['1@709'])
    (out/'result/rgbd.hdf5').write_bytes(b'mismatched trace')
    with pytest.raises(ValueError):runner.validated(slots['1@679'])


@pytest.mark.parametrize('key',['1@679','1@709','1@1364'])
def test_closed_branch_rechecks_approval(archive,key):
    src,j,slots,pinned=archive
    m=read(j/'launch.json')
    item=slots[key]
    slots['2@10']=dict(run='new',frame='end')
    end=dict(run='new',step=10)
    decision=dict(close_run=True,selected_slot=key,decision_source='mixed',goal_delta='stalled',
        goal_evidence='fold',next_path='adapt',branch_reason='inspect',physical_test='rotate',
        check='opening',abort_cue='lost',protect='grips')
    name='0000010-abcdef'
    folder=j/'operator'/name
    dst=folder/'deadbeef'
    dst.mkdir(parents=True)
    view=dict(lane='A',job=2,step=10,can_branch=True,checkpoint_groups=[dict(job=1,ticks=[item['at']])])
    (dst/'prompt.txt').write_text(ab_operator.MARKER+compact(view))
    write(dst/'response.json',decision)
    write(dst/'receipt.json',dict(status='verified',effort='ultra',model=astra.MODEL,
          agent_spawns=0,prompt_sha256=sha(dst/'prompt.txt')))
    write(folder/'accepted.json',dict(effort='ultra',attempt=dst.name,sha=sha(dst/'response.json')))
    write(j/'branch-intent.json',dict(lane='A',run='new',at=10,folder=name,selected_slot=key,
                                    digest=item['digest'],frame=item['frame']))
    add(j/'commands.jsonl',dict(step=10,frame='end',action=None,save=True))
    add(j/'decisions.jsonl',dict(decision,at=10,folder=name))
    def choice():
        return strategy.verified_choice(j,m,end,slots,dict(reviewable=True),False,dict(closed_valid=True,valid=True))
    if key=='1@1364':assert choice() is None
    else:assert choice()['selected_slot']==key
    (src/'approved-revision.json').unlink()
    assert choice() is None
