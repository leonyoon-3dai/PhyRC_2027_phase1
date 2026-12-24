"""CPU-only tests for rendered operator context and evidence-based reassessment."""
from copy import deepcopy
import json

from . import adaptive_context as ctx, live_strategy as ls


def _plan():
    return dict(decision_sha='assigned',target='both_wrists',parent_run='r4',origin='4@8',
                protect='left loop',next_test='turn R1',falsifier='yellow follows blue')


def _render(packet):
    before=deepcopy(packet)
    parsed=json.loads(ctx.render(packet))
    assert before==packet
    return parsed


def _rows(group):
    if isinstance(group,dict):
        return [dict(zip(group['columns'],r)) for r in group['rows']]
    return group


def test_inspection_preserves_measurements_retry_and_current_origin():
    keep=dict(job=18,lane='B',step=0,can_branch=False,experiment_strategy=_plan(),
              restore_comparison=dict(current=dict(left=[2,4,6])),axis_audit=dict(correction='R1 Y'),
              restore_from='4@8',actual=dict(wearer=[2,7,8]),wrist_transition=dict(left='unconfirmed'),
              wrist_comparison=dict(side='left'),single_support=dict(confirmed={}),
              motion_window=dict(remaining=19),branch_review=dict(origin='4@8'),
              checkpoint_groups=[dict(job=4,ticks=[8,16,21])],error='Look again',
              initial_proposal=dict(physical_test='wait'),lessons=[dict(operator_update='hold R0')])
    rows=[dict(key='4@8',outcome='unresolved'),dict(key='4@16',outcome='observed_gain'),
          dict(key='4@21',outcome='unresolved')]
    packet=dict(keep,checkpoint_outcomes=rows)
    inspection=_render(packet)
    assert {k:inspection[k] for k in keep}==keep
    assert _rows(inspection['checkpoint_outcomes'])==rows[:2]
    for change in [dict(step=2,can_branch=True),dict(can_branch=True),
                   dict(experiment_strategy=dict(origin='4@8'))]:
        assert _rows(_render(dict(packet,**change))['checkpoint_outcomes'])==rows


def test_signed_plan_removes_superseded_proposal_and_preserves_different_origins():
    old=dict(from_run='r4',selected_slot='4@8',next_test='wait',evidence='slight recoil')
    other=dict(old,selected_slot='4@16')
    hand=dict(approved_branch=old,operator_update='preserve the lower fold')
    same=dict(approved_branch=old,registered_test=dict(target='both_wrists',falsifier='separate loss'))
    p=dict(experiment_strategy=_plan(),lessons=[same,dict(approved_branch=other),hand])
    r=_render(p)['lessons']
    assert 'next_test' not in r[0]['approved_branch']
    assert r[0]['approved_branch']['evidence']=='slight recoil'
    assert r[0]['registered_test']==dict(falsifier='separate loss')
    assert r[1:]==p['lessons'][1:]


def test_prior_proof_remains_while_duplicate_live_hypothesis_is_removed():
    proof=dict(physical_test='tilt R0',check='lower lip follows',goal_evidence='grip held',
               change='R0 rotated',segments=[dict(steps=3)],left_state='enveloped',
               restore_check='test uncertain',changed_premise='upper edge now visible')
    history=dict(proof,strategy_basis='past basis',upstream_comparison='older alternative')
    live=dict(required=True,prior_test=proof['physical_test'],prior_result=proof['goal_evidence'],
              hypothesis=dict(target='both_wrists',next_test='other test'),reason=['check motion'])
    same=dict(match='same_slot',mismatch='different jaw position',reject_if='fold too low')
    family=dict(same,match='same_family')
    exp=dict(restore_diagnostics=dict(source_failures=[same,family]))
    packet=dict(experiment_strategy=_plan(),history=[history],strategy_review=live,relevant_experience=exp)
    r=_render(packet)
    assert r['history']==[proof]
    assert r['strategy_review']==dict(required=True,hypothesis=dict(next_test='other test'),reason=['check motion'])
    data=r['relevant_experience']['restore_diagnostics']['source_failures']
    assert data[0]==same and data[1]['mismatch']==family['mismatch']


def _case(current=None,**observed):
    issued=dict(at=10,stage='align',check='upper lip turns',local_opportunity=True,
                strategy_basis='Move 12 mm for a new view')
    last=dict(dict(at=18,stage='wrists',effect='uncertain',goal_delta='retained',
                   physical_test='view from R0',goal_evidence='blue still obscured'),**observed)
    packet=dict(step=25,stage='wrists',progress_watch=dict(focus='right',right=current or {}))
    return ls.build(packet,[issued,last],{})


def test_unresolved_opportunity_needs_new_information_or_specific_alternative():
    live=_case()
    assert live['unanswered_test']==dict(from_step=10,observed_at=18,expected='upper lip turns',
                                       reported='uncertain',reported_goal='retained')
    d=dict(local_opportunity=True,upstream_comparison='Reset costs the existing left loop',
           goal_evidence='lower lip now visible',physical_test='unload R1',
           strategy_basis='reappearing return allows testing load transfer',
           check='lower lip follows',abort_cue='grip starts peeling',goal_delta='retained')
    assert not ls.check(d,live)
    for basis in ('yes','continue locally','Move 8 mm for a new view',d['check'],d['goal_evidence']):
        assert ls.check(dict(d,strategy_basis=basis),live)
    repeat=dict(d,check='upper lip turns')
    assert ls.check(repeat,live)
    assert not ls.check(dict(repeat,changed_premise='R1 now free of the fold'),live)
    assert not ls.check(dict(close_run=True,selected_slot='reset'),live)
    for delta in ('advanced','settling'):
        assert not ls.check(dict(repeat,goal_delta=delta),live)
    assert not ls.check(dict(repeat,effect='recovered'),live)


def test_new_observation_or_support_change_is_free_to_assess():
    for live in (_case(left_state='held'),_case(current=dict(local_recovery=True)),
                 _case(current=dict(lower_travel_mm=1)),_case(goal_delta='advanced'),
                 _case(effect='recovered')):
        assert 'unanswered_test' not in live
