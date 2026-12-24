"""CPU-only strategy review tests and optional archived observation replay."""
import json
import os
from pathlib import Path

import jsonschema
import pytest

from . import live_strategy as ls
from .common import TEXT, fields


def _prior(**changes):
    return dict(dict(at=10, stage='align', effect='ineffective', goal_delta='regressed',
                     goal_evidence='Underside receded with both grips intact.',
                     physical_test='Pull R0 forward 20 mm'), **changes)


def _proposal(**changes):
    return dict(dict(local_opportunity=True,strategy_basis='Keep the left wrap while the far edge is still visible.',
                     upstream_comparison='Reset permits a wider carry but would discard this wrap.',
                     goal_evidence='Far lip stays trapped behind the corner.',
                     physical_test='Unload the high corner to free the underside.',
                     check='The lower lip travels toward the wrist.',
                     abort_cue='Both layers peel away together.',
                     goal_delta='stalled'), **changes)


def _packet(**row):
    return dict(step=20, stage='align', progress_watch=dict(focus='left', left=row))


def test_quiet_progress_or_reset_never_has_retry_budget():
    base = fields(goal_evidence=TEXT)
    fresh = ls.build(dict(step=0, branch_review=dict(restore_mismatch=True)), [], {})
    assert not fresh['required'] and ls.schema(base, fresh) is base
    assert ls.check({}, fresh) is None
    advanced = _prior(goal_delta='advanced', effect='progress')
    packet = dict(_packet(lower_travel_mm=3), seconds=1e8, step=2000000000)
    assert not ls.build(packet, [_prior()] + [advanced]*200, {})['required']


def test_a005_changed_restore_and_regression_trigger_before_next_command():
    packet = _packet(lower_travel_mm=-5.2, jaw_travel_mm=[17.4, 0])
    packet['branch_review'] = dict(origin='2@22', restore_mismatch=True)
    live = ls.build(packet, [_prior()], dict(target='left entry', prediction='edge follows'))
    assert live['required'] and live['origin'] == '2@22'
    assert live['constraint_at'] == 10 and live['hypothesis']['target'] == 'left entry'
    assert 'receded' in ' '.join(live['reason'])
    assert not ls.check(_proposal(), live)
    retry = _proposal(physical_test='Pull R0 forward 5 mm')
    assert 'changed_premise' in ls.check(retry, live)
    retry['changed_premise'] = 'The low fold has now released under gravity.'
    assert not ls.check(retry, live)
    assert not ls.check(dict(close_run=True, selected_slot='reset'), live)


def test_schema_requires_only_fields_available_to_the_live_operator():
    live = ls.build(_packet(), [_prior()], {})
    proposal = _proposal()
    base = fields(**{k: TEXT for k in proposal if k not in (
        'strategy_basis', 'upstream_comparison','local_opportunity')})
    expanded = ls.schema(base, live)
    jsonschema.validate(proposal, expanded)
    assert 'upstream_comparison' not in base['properties']
    assert 'Branch upstream' in ls.check(_proposal(local_opportunity=False),live)
    assert not ls.check(dict(local_opportunity=False,close_run=True,selected_slot='reset'),live)
    missing = _proposal(upstream_comparison='')
    assert 'upstream_comparison' in ls.check(missing, live)
    assert not ls.check(proposal, live)


def test_prior_report_cannot_reintroduce_unverified_axis_measurement():
    history = [_prior(goal_evidence='Yellow edge was 48 mm above left hand. Grip remained.')]
    live = ls.build(_packet(), history, {})
    assert '48 mm' not in live['prior_result'] and 'Grip remained' in live['prior_result']
    assert '48 mm' in history[0]['goal_evidence']


def test_a004_recovery_and_settling_remain_available():
    packet = _packet(lower_travel_mm=8.1, local_recovery=True)
    live = ls.build(packet, [_prior(at=107, goal_delta='advanced', effect='progress'),
                             _prior(at=125), _prior(at=130)], {})
    assert live['last_gain_at'] == 107 and live['opportunity']
    assert not ls.check(_proposal(goal_delta='settling',
        strategy_basis='The underside is still approaching after braking.',
        physical_test='Let the load settle before evaluating recoil.'), live)
    assert not ls.check(_proposal(effect='recovered', goal_delta='retained',
        physical_test='Confirm the reappearing upper lip in the opposite view.'), live)
    assert not ls.check(_proposal(goal_delta='advanced',
        physical_test='Pull R0 forward 20 mm',
        goal_evidence='Same lower edge passes beneath the fingers in both views.'), live)


def test_b008_retention_b009_occlusion_do_not_authorize_support_or_drop_it():
    packet = dict(step=52, stage='wrists', single_support=dict(confirmed={}),
                  progress_watch=dict(focus='right', right=dict(passage='unresolved')))
    for state in ('enveloped', 'held'):
        live = ls.build(packet, [_prior(stage='wrists', left_state=state,
                        goal_delta='retained', effect='uncertain')], {})
        assert live['required'] and live['protect'] == ['left']
        assert 'confirmed' not in live
        assert not ls.check(_proposal(goal_delta='unclear',
            physical_test='Keep the left pinch fixed and reveal the far edge from R1.',
            check='The upper and lower layers separate in the head view.'), live)


@pytest.mark.parametrize('lane,run,tick', [('A', 4, 134), ('A', 5, 20),
                                         ('B', 8, 118), ('B', 9, 38)])
def test_archived_live_decisions(lane, run, tick):
    root = os.getenv('PHYRC_AB_ARCHIVE')
    if not root:
        pytest.skip('Set PHYRC_AB_ARCHIVE for opt-in archived operator replay')
    job = Path(root) / ('parallel' if lane == 'B' else '') / 'runs' / f'{run:06d}'
    decisions = [json.loads(s) for s in (job/'decisions.jsonl').read_text().splitlines()]
    decision = next(row for row in decisions if row['at'] == tick)
    folder = job / 'operator' / decision['folder']
    attempt = json.loads((folder/'accepted.json').read_text())['attempt']
    prompt = (folder / attempt / 'prompt.txt').read_text()
    packet = json.loads(prompt.split('ULTRA_OPERATOR_INPUT\n')[-1])
    live = ls.build(packet, [d for d in decisions if d['at'] < tick], {})
    json.dumps(live, allow_nan=False)
    assert live['required']
    if lane == 'B':
        assert 'left' in live['protect']
    elif run == 4:
        assert live['last_gain_at'] == 107 and live['opportunity']
    else:
        assert live['origin'] == '2@22' and live['constraint_at'] == 10
