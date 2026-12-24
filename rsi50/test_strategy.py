"""Isolated tests for live strategy decisions, provenance and validated handoff."""
import pytest
from .common import astra,read,add,write,sha,compact,lines
from . import strategy as st,review,supervisor,launch,transition
from .test_series import review_fixture

def packet():
    return dict(step=9,lane='A',stage='enter',image_steps=[9],memory=dict(held_at_last_decision='check'),
        initial_proposal={'note':'secret Max proposal'},score=30,lessons=['operator order'],
        executed_motion=dict(last_sent=['R0.forward+'],same_scope=True,blocked=[],actual={'jaws_W_mm':[[1,2,0],[1,0,0]]},
            simultaneous=False,not_commanded_here=['R0.lift+','joint motion']))

def slot(k,job=2):
    return dict(id=job,run='sample',at=k,stage='enter',support='check',frame='rgb'+str(k),digest='digest'+str(k))

def answer(key='2@5'):
    a=dict.fromkeys(st.mandate(supervisor.ADVICE)['required'],'observable garment test')
    a.update(direction='branch',goal_delta='stalled',selected_slot=key,next_path='late',change='entry',source='prior_record')
    return a

@pytest.mark.parametrize('goal,expected',[('retained',True),('stalled',True),('regressed',True),
                                          ('unclear',True),('advanced',False),('settling',False)])
def test_local_progress_does_not_imply_garment_gain(goal,expected):
    d=dict(close_run=False,effect='progress',goal_delta=goal,restore_action='na',goal_evidence='change in lower lip')
    assert bool(st.proposal_review(d,packet()))==expected
    assert st.proposal_review(dict(d,close_run=True),packet())
    assert st.proposal_review(dict(d,goal_delta='advanced',goal_evidence=' '),packet())

@pytest.mark.parametrize('side,axis',[('left','R0.lift+'),('right','R1.lift+')])
def test_review_missed_intervention_without_delegation(tmp_path,side,axis):
    t=st.Strategist(tmp_path,'A')
    q=packet()
    q['executed_motion']['not_commanded_here']=[axis]
    low={side:dict(below=True,high_mm=-80)}
    q['entrance']=dict(current=low,prior=low)
    assert 'withholding' in t.audit(q,[])
    assert t.audit(q,[]) is None
    q['entrance']=dict(current={},prior=low)
    assert not t.audit(q,[])
    q['executed_motion']['not_commanded_here']=[]
    q['entrance']=dict(current=low,prior={})
    assert 'reinspection' in t.audit(q,[])
    q['memory']['held_at_last_decision']=side
    q['executed_motion']['not_commanded_here']=[axis]
    assert 'support-side' in t.audit(q,[])
    assert t.audit(q,[dict(goal_delta='regressed')])

def test_privacy_and_eligible_keys(tmp_path):
    j=tmp_path/'000002';j.mkdir()
    prior=tmp_path/'000001';prior.mkdir()
    write(prior/'launch.json',dict(id=1,run='sample',lane='A'))
    write(prior/'closed.json',{})
    write(prior/'checkpoints.json',[slot(1,1),slot(3,1)])
    base=dict(id='A000001',run='sample',kind='candidate',eligible_after=2)
    pinned=dict(book=dict(cases=[base,dict(base,id='B000001')],cards=[dict(origin='HITL',id='retention')]))
    t=st.Strategist(j,'A')
    t.bind(dict(id=2,run='sample',lane='A',source={'id':1},lessons=[dict(objective='operator')]),pinned)
    assert t.origin['assigned_by_operator'] and t.origin['inherited_operator_cards']==['retention']
    write(j/'checkpoints.json',[slot(2),slot(4),slot(9),dict(slot(7),run='mismatch')])
    assert set(t.available(9))=={'1@3'}
    write(j/'probe.json',dict(observed_at=3))
    assert set(t.available(9))=={'1@3','2@4'}
    t.timeline=[dict(stage='enter',support='check',goal='stalled',at=i) for i in range(1,8)]
    q=packet()
    view,_=t.context(9,q,[],'check')
    assert view['prior_observations'][0]['at']==1
    assert not any(key in compact(view) for key in ('secret Max','operator order','score','initial_proposal'))
    assert t.offered=={'1@3','2@4'}
    assert st.strategy_error(answer('2@4'),t.offered,False)
    assert st.strategy_error(answer('1@1'),t.offered,True)
    assert st.strategy_error(dict(answer('2@4'),abort_cue=''),t.offered,True)
    assert not st.strategy_error(answer('reset'),t.offered,True)
    write(prior/'quarantine.json',{})
    assert not st.prior_slots(j,'A',pinned)

def test_reject_repeated_mechanism_without_changed_evidence():
    d=dict(close_run=False,use_pickup_transport=False)
    seg=[dict(robots=[[.01]+[0]*8,[0]*9])]
    verdict=dict(direction='change')
    assert st.change_error(d,seg,packet()['executed_motion'],verdict)
    assert not st.change_error(dict(d,changed_premise='new visible lower lip'),seg,packet()['executed_motion'],verdict)

@pytest.mark.parametrize('case',['valid','reset','digest','prompt','terminal','no_save','lane','unreviewable',
                                  'pre_probe','response','malformed','fallback'])
def test_authenticated_branch_or_safe_fallback(tmp_path,monkeypatch,case):
    j,m,end,r,v=review_fixture(tmp_path,monkeypatch)
    m.update(lane='A',id=2,strategy='09',experience_sha='x',lessons=[])
    end.update(run='sample')
    v.update(valid=True,success=False,raw_points=0)
    r.update(terminal_dressed=False)
    t=st.Strategist(j,'A')
    t.bind(m,dict(book=dict(cases=[])))
    write(j/'checkpoints.json',[slot(3),slot(5),slot(9)])
    t.previous=dict(at=4,stage='enter',support='check',test='look for curl',source='operator',advice=None)
    view,_=t.context(9,packet(),[],'review')
    assert view['can_branch'] and t.offered=={'2@3','2@5'}
    ans=answer('reset' if case=='reset' else '2@5')
    name='0000009-abcdef'
    folder=j/'consult'/name
    dst=folder/'deadbeef'
    dst.mkdir(parents=True)
    (dst/'prompt.txt').write_text('review\nSTRATEGY_INPUT\n'+compact(view))
    write(dst/'response.json',ans)
    write(dst/'receipt.json',dict(effort='ultra',model=astra.MODEL,agent_spawns=0,status='verified',
                                  prompt_sha256=sha(dst/'prompt.txt')))
    write(folder/'accepted.json',dict(effort='ultra',attempt=dst.name,sha=sha(dst/'response.json')))
    add(j/'consult.jsonl',dict(at=9,folder=name,reason='review',**ans))
    with pytest.raises(st.Branch):t.decide(9,ans,name,view)
    assert not (j/'decisions.jsonl').exists()
    assert lines(j/'goal.jsonl')[-1]['observer']=='ultra'
    assert lines(j/'goal.jsonl')[-1]['source']=='operator'
    add(j/'commands.jsonl',dict(step=9,action=None,frame='rgb9',save=case!='no_save'))
    slots={'2@'+str(i):slot(i) for i in (3,5,9)}
    if case=='digest':slots['2@5']['digest']='tamper';r['selected_slot']='2@5'
    if case=='prompt':(dst/'prompt.txt').write_text('altered')
    if case=='terminal':del slots['2@9']
    if case=='lane':m['lane']='B'
    if case=='unreviewable':r['reviewable']=False
    if case=='pre_probe':m['source']=dict(digest='older')
    if case=='response':write(dst/'response.json',dict(ans,source='new'))
    if case=='malformed':(j/'branch-intent.json').write_text('{')
    if case=='fallback':slots['2@5']['digest']='bad';r['selected_slot']='2@3'
    review.learn(j,m,end,slots,r,v)
    plan=read(review.BASE/'next.json')
    result=read(j/'autonomy.json')
    if case in ('valid','reset'):
        assert plan['path']=='late' and result['status']=='validated'
        assert plan['lessons'][0]['approved_branch']['source']=='prior_record'
        assert plan['source']==(slot(5) if case=='valid' else None)
    else:
        assert result['rejection'] and result['status']=='invalid_branch'
        assert plan['source']==(slot(3) if case=='fallback' else None)

def test_next_release_preserves_wrist_plan(tmp_path,monkeypatch):
    for name in ['code-08','code-08.1','code-09']:
        (tmp_path/name).mkdir()
        (tmp_path/name/'READY').touch()
    for name in ['code-08','code-08.1']:assert transition.target(tmp_path/name)=='09'
    monkeypatch.setattr(launch,'instance',lambda l:tmp_path)
    class Dummy:
        pid=7
        def __init__(self,cmd,**kw):
            assert kw['cwd']==tmp_path/'code-09' and kw['env']['PHYRC_WRIST_PLAN']=='08'
            assert kw['env']['PHYRC_STRATEGY']=='09'
    monkeypatch.setattr(launch.subprocess,'Popen',Dummy)
    for lane in 'ABC':assert launch.launch('runner',lane)==7

def test_past_results_only_for_offered_points(tmp_path):
    t=st.Strategist(tmp_path,'A')
    row=dict(stage='enter',outcome='counterexample',support_before='check',support_after='check',
             observed='closed fold',at=5,until=8)
    t.cases=[dict(id='A000001',events=[row,dict(row,at=6,observed='not eligible')])]
    t.offered={'1@5'}
    evidence=t.comparisons('enter')
    assert len(evidence)==1 and evidence[0]['observed']=='closed fold'
    assert not t.comparisons('head')

def test_observed_gain_with_origin_and_sent_motion(tmp_path):
    t=st.Strategist(tmp_path,'A')
    d=dict(physical_test='test retention',decision_source='operator',effect='progress',
           goal_evidence='inner lip moves',goal_delta='advanced')
    t.observe(3,d,packet())
    t.observe(9,dict(d,decision_source='new',goal_delta='retained'),packet())
    item=st.applied_summary(tmp_path)['evidence'][0]
    assert item['goal']=='retained' and item['source']=='operator' and item['observer']=='max'
    assert item['actuation']==['R0.forward+'] and item['measured'][0]==[1,2,0]
