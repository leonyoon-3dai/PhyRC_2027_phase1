"""Prompt-only regression tests; no model calls."""
from copy import deepcopy
import json

from . import ab_operator, adaptive_context as ctx, branch_review, guided_motion
from . import actor, strategy, restore_policy, intervention


def encoded(p):
    before=deepcopy(p)
    result=json.loads(ctx.render(p))
    assert p==before
    return result


def test_unchanged_live_proof_and_retry_metadata():
    p=dict(step=3,job=12,lane='B',can_branch=True,actual={'wearer':{'jaw_W':[1,2,3]}},
           previous={'original_mismatch':'still unknown'},history=[dict(at=1,segments=[2],goal_evidence='low')],
           lessons=[dict(operator_update='HITL above 25 mm',registered_test={'target':'both'})],
           restore_comparison={'current':{'right':{'blue_tip':[0,1,2,[3]]}}},restore_test={'verified':{'at':9}},
           axis_audit=dict(guide='named right along normal',correction={'slot':'1@3'}),
           checkpoint_groups=[dict(job=1,ticks=[3,7])],error='Reobserve the opening',
           initial_proposal=dict(physical_test='reverse',segments=[]))
    assert encoded(p)==p


def test_table_keeps_rows_and_avoids_sparse_schema_conflation():
    rows=[dict(at=i,evidence='unverified',goal='retained',blocked=False) for i in range(8)]
    p=encoded(dict(prior_observations=rows,checkpoint_outcomes=rows,memory=dict(changes=rows)))
    for tab in [p['prior_observations'],p['checkpoint_outcomes'],p['memory']['changes']]:
        assert [dict(zip(tab['columns'],r)) for r in tab['rows']]==rows
    rows[-1]['extra']='HITL'
    assert ctx._table(rows)==rows


def test_same_source_exact_equality_needed():
    m=dict(ref='A003',matched_condition='a',retain='b',counterexample='c',falsifier='d',next_experiment='e')
    row=dict(ref='A003',context='a',keep='b',counter='c',reject_if='d',proposed='e')
    rows=[row,dict(row,proposed='different'),dict(row,operator_update='HITL'),dict(row,ref='B003')]
    p=encoded(dict(lessons=[m],relevant_experience=dict(review_examples=rows)))
    r=p['relevant_experience']['review_examples']
    assert r[0]['same_review_in_lessons'] and r[1:]==rows[1:]
    assert p['lessons']==[m]


def test_branch_validation_uses_same_test_on_retry():
    failure=dict(ref='B3',condition='low',test='pitch R1',mismatch='aperture closed')
    source=dict(slot='1@3',ref='B3',prior_condition='low fold',mismatch='aperture closed')
    p=dict(branch_review=dict(failed_slots=['1@3'],prior_failures={'1@3':failure}),
           relevant_experience=dict(restore_diagnostics=dict(source_failures=[source])))
    d=dict(selected_slot='1@3',retested_slot='1@3',physical_test='pitch R1',prior_constraint='high',
           new_mechanism='moved',evidence_for_change='slack',goal_evidence='static',check='rotation',abort_cue='lost')
    b=encoded(p)
    assert b['branch_review']['prior_failures']['1@3']['test']=='pitch R1'
    assert b['relevant_experience']==p['relevant_experience']
    assert branch_review.check(d,b)==branch_review.check(d,p)
    assert branch_review.check(d,p)


def test_only_known_instructions_shortened():
    p=dict(strategy_review=strategy.MAX_RULES,lift_options=intervention.DIRECT,
           restore_test=dict(instructions=restore_policy.RULES,first_view=True),
           paired_feed=intervention.FEED,branch_review=dict(instructions=branch_review.RULES))
    out=encoded(p)
    assert len(ctx.compact(out))<len(ctx.compact(p))
    assert 'new_local' in out['restore_test']['instructions']
    assert 'retested_slot' in out['branch_review']['instructions']
    assert 'under_clear' in out['lift_options'] and 'closed' in out['paired_feed']
    p['strategy_review']+=' My new constraint'
    assert encoded(p)['strategy_review']==p['strategy_review']


def test_static_preserves_manual_rates_safety_authority_and_other_prompts():
    src=actor.RULES+ab_operator.RULES+guided_motion.RULES+ctx.RULES+'\nCustom user instruction'
    text=ctx.static_rules(src)
    assert len(text)<len(src)
    assert ctx.static_rules(actor.RULES)==actor.RULES
    assert guided_motion.RULES in text and 'Custom user instruction' in text
    for k in ('20 steps/s','grippers clear of body','abort_cue','settled_both','request_review=false',
              'forearms','release','both','No closure by time','current_supervision'):
        assert k in text
