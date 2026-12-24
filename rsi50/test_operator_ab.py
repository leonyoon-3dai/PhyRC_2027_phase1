from .common import read,write,add,compact,sha,astra
from . import ab_operator as operator,review,strategy,layout
from .test_strategy import slot,packet
from .test_series import review_fixture
from types import SimpleNamespace
import pytest

@pytest.mark.parametrize('case',['restore','reset','foreign','prompt','response','no_save','unreviewable'])
def test_single_operator_branch(tmp_path,monkeypatch,case):
    j,m,end,r,v=review_fixture(tmp_path,monkeypatch)
    m.update(lane='A',id=2,strategy='09',experience_sha='x',lessons=[],series=layout.SERIES,operator='ultra')
    end.update(run='sample')
    v.update(valid=True,success=False,raw_points=0)
    r.update(terminal_dressed=False)
    st=strategy.Strategist(j,'A')
    st.bind(m,dict(book=dict(cases=[])))
    write(j/'checkpoints.json',[slot(3),slot(5),slot(9)])
    st.previous=dict(at=4,stage='enter',support='check',test='look for curl',source='operator',advice=None)
    view,_=st.context(9,packet(),[],'review')
    ans=dict(selected_slot='reset' if case=='reset' else '2@5',decision_source='prior_record',goal_delta='stalled',
        goal_evidence='no change',close_run=True,branch_reason='require new direction',next_path='late',physical_test='feed',
        protect='hem',abort_cue='jam',check='moves',effect='ineffective',left_state='held',right_state='approaching',
        bilateral_now=False,segments=[],use_pickup_transport=False)
    assert not operator.check(ans,view,st.offered)
    name='0000009-abcdef'
    folder=j/'operator'/name;dst=folder/'deadbeef'
    dst.mkdir(parents=True)
    (dst/'prompt.txt').write_text('operator'+operator.MARKER+compact(view))
    write(dst/'response.json',ans)
    write(dst/'receipt.json',dict(effort='ultra',model=astra.MODEL,agent_spawns=0,status='verified',
                                  prompt_sha256=sha(dst/'prompt.txt')))
    write(folder/'accepted.json',dict(effort='ultra',attempt=dst.name,sha=sha(dst/'response.json')))
    add(j/'decisions.jsonl',dict(at=9,folder=name,elapsed=12,**ans))
    operator.record(SimpleNamespace(folder=j,strategist=st,last_verified={}),9,ans,folder)
    add(j/'commands.jsonl',dict(step=9,action=None,frame='rgb9',save=case!='no_save'))
    slots={'2@'+str(i):slot(i) for i in (3,5,9)}
    if case=='prompt':(dst/'prompt.txt').write_text('altered')
    if case=='foreign':m['lane']='B'
    if case=='unreviewable':r['reviewable']=False
    if case=='response':write(dst/'response.json',dict(ans,source='new'))
    review.learn(j,m,end,slots,r,v)
    plan=read(review.BASE/'next.json')
    result=read(j/'autonomy.json')
    if case in ('restore','reset'):
        assert plan['path']=='late' and result['status']=='validated'
        assert plan['source']==(slot(5) if case=='restore' else None)
    else:assert result['status']=='invalid_branch' and plan['source'] is None
