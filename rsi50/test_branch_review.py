"""CPU-only tests of branch comparison, memory scope and proposal review."""
from types import SimpleNamespace
from . import branch_review as br, strategy
from .common import fields, TEXT
from .layout import SERIES


def event(at,evidence,outcome='unresolved',support='left',after='left'):
    return dict(at=at,until=at+1,stage='wrists',support_before=support,
                support_after=after,outcome=outcome,evidence=evidence,
                intent='probe fold',observed='jaw travelled')


def test_keep_different_earlier_states_and_separate_subsequent_effects():
    events=[event(1,'Support persisted on settling',support='check'),
            event(2,'Right hem not verified'),
            event(3,'Higher lip remains below the fingers'),
            event(4,'Blue rose above right hand','counterexample'),
            event(5,'Blue stays above the hand'),
            event(6,'Blue descended below tip, yellow above','observed_gain'),
            event(7,'Yellow above','observed_gain'),
            event(8,'unavailable','counterexample')]
    cases=[dict(id='B000001',events=events)]
    rows=br.comparisons(cases,{f'1@{i}' for i in range(2,8)},'wrists')
    selected={r['key']:r for r in rows}
    assert {'1@2','1@3','1@5','1@6','1@7'}<=selected.keys()
    assert '1@8' not in selected
    assert selected['1@2']['at_save']=='Support persisted on settling'
    assert selected['1@2']['cloth_effect']=='Right hem not verified'
    assert selected['1@6']['at_save']=='Blue stays above the hand'
    assert selected['1@6']['until']==7
    assert not br.comparisons(cases,{'1@2'},'head')


def fault():
    return dict(id='B000002',kind='restore_only',restore_diagnostic=dict(
        parent_id=1,parent_at=30,prior_condition='apparent yellow opening',
        mismatch='upper layer hidden',first_test='yaw right by 4 degrees',first_effect='no upper crossing'))


def state():
    return SimpleNamespace(failures=br.failures([fault()],'B'),offered={'1@30','1@5'},
                           manifest=dict(source={'id':1,'at':5}),previous={},
                           first_test='roll left',timeline=[])


def packet(st):
    return dict(branch_review=br.packet(st,dict(stage='wrists',memory={})))


def answer(**kw):
    return {**dict(physical_test='unload span before lifting',contact_differs=False,
            prior_constraint='fixed tension',new_mechanism='reduce span',
            evidence_for_change='lower fold remains low after lifting',
            goal_delta='stalled',goal_evidence='both layers low',check='Independent underside travel',
            abort_cue='fold retreats',selected_slot='none'),**kw}


def test_failed_restore_only_recalled_in_scope():
    row=fault()
    assert not br.failures([row],'A')
    assert not br.failures([dict(row,id='history-B000002')],'B')
    assert not br.failures([dict(row,kind='candidate')],'B')
    st=state()
    assert packet(st)['branch_review']['failed_slots']==['1@30']
    st.offered.clear()
    assert not packet(st)['branch_review']['failed_slots']


def test_retry_requires_contrary_evidence_or_different_causal_test():
    p=packet(state())
    schema=br.schema(fields(choice=TEXT),p)
    assert 'new_mechanism' in schema['required']
    assert not br.check(answer(selected_slot='1@5'),p)
    d=answer(selected_slot='1@30',close_run=True)
    assert br.check(d,p)
    d['retested_slot']='1@30'
    assert not br.check(d,p)
    d['physical_test']='Yaw right by 2 degrees'
    assert br.check(d,p)
    d.update(contact_differs=True,evidence_for_change='lower fold unrolled on fresh view')
    assert not br.check(d,p)
    d['evidence_for_change']=''
    assert br.check(d,p)


def test_stall_tracks_physical_goal_across_axes():
    st=state()
    st.failures={}
    st.timeline=[dict(stage='wrists',at=5,goal='stalled',test='unload span before lifting',
                      evidence='upper unchanged',actuation=['roll']),
                 dict(stage='wrists',at=9,goal='retained',actuation=['pitch'])]
    p=packet(st)
    assert p['branch_review']['reopen']
    assert br.check(answer(),p)
    assert br.check(answer(new_mechanism=''),p)
    assert not br.check(answer(physical_test='change fold with differential pitch'),p)
    assert not br.check(answer(goal_delta='settling'),p)
    assert not br.check(answer(goal_delta='advanced'),p)
    assert not br.check(answer(close_run=True),p)
    st.timeline.append(dict(stage='wrists',at=10,goal='advanced'))
    p=packet(st)
    assert not p['branch_review']['reopen']
    assert br.schema(fields(x=TEXT),p)==fields(x=TEXT)


def test_reopen_different_restore_even_without_prior_stalls():
    st=state()
    st.previous=dict(restore_action='different',restore_check='lower fold hidden')
    p=packet(st)
    assert p['branch_review']['restore_mismatch']
    assert '1@5' in p['branch_review']['failed_slots']
    assert br.check(answer(selected_slot='1@5',close_run=True),p)


def test_strategy_context_only_ab(tmp_path):
    st=strategy.Strategist(tmp_path,'B')
    st.bind(dict(lane='B',source=None,lessons=[],series=SERIES,id=9),dict(book=dict(cases=[fault()])))
    p=dict(step=0,stage='wrists',image_steps=[],memory={})
    view,_=st.context(0,p,[],'test')
    assert 'branch_review' in view and not view['branch_review']['failed_slots']
    assert not view['can_branch']
    st.manifest.pop('series')
    view,_=st.context(0,p,[],'test')
    assert 'branch_review' not in view


def test_related_origin_and_distinct_failed_tests():
    older=fault()
    latest=fault()
    latest['id']='B000003'
    latest['restore_diagnostic']['first_test']='pitch upward'
    st=state()
    st.failures=br.failures([older,latest],'B')
    st.offered.add('1@31')
    st.cases=[dict(id='B000001',events=[event(30,'blue descended below yellow')])]
    p=packet(st)
    r=p['branch_review']
    assert r['related_intervals']['1@31']['failed_slot']=='1@30'
    assert r['prior_failures']['1@30']['earlier'][0]['ref']=='B000002'
    assert br.check(answer(selected_slot='1@31',physical_test='yaw right by 2 degrees'),p)
    assert not br.check(answer(selected_slot='1@31'),p)
    assert not br.failures([older],'B',{'1@30':dict(run='other',digest='invalid')})


def test_moving_during_declared_settling_requires_distinct_evidence():
    st=state()
    st.timeline=[dict(at=7,stage='wrists',goal='stalled',test='roll left',mechanism='reduce span')]
    p=packet(st)
    d=answer(goal_delta='settling',segments=[dict(robots=[[1],[0]])])
    assert br.check(d,p)
    d['segments']=[dict(robots=[[0],[0]])]
    assert not br.check(d,p)


def test_sign_and_arm_change_are_not_just_scalar_edits():
    assert br._words('R1 roll +5°')!=br._words('R1 roll −5°')
    assert br._words('R1 roll +5°')!=br._words('R0 roll +5°')
    assert br._words('R1 roll +5°')==br._words('R1 roll +3°')
