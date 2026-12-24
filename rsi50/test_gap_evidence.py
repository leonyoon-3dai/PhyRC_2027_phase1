"""CPU-only evidence tests. The optional replay reads archived public sections."""
import json
import os
from pathlib import Path

import pytest

from .gap_evidence import GapEvidence


def _slice(gap=75, travel=0):
    y = 140 + travel
    lips = [[0, y, 30], [0, y+100, -30]]
    return dict(
        jaw='R0', jaw_minus_tip_W=[-110, y+25, 0],
        at_tip20=None if gap is None else dict(
            signed_gap_30deg=gap, two_robot_fraction=1, lips_minus_tip_W=lips),
        nearby20=[[x, y, 30, y+100, -30, 1] for x in (-40, -20, 20, 40)],
        nearest_40_80=dict(signed_gap_30deg=55, inclined_gap=65, span=40,
                           two_robot_fraction=1, edge_minus_tip_x_W=0,
                           lips_minus_tip_W=lips))


def test_only_initially_visible_tips_and_independent_evidence():
    both = dict(left=_slice(), right=_slice(46))
    assert GapEvidence(None).observe(both) == {}
    a = _slice()
    a['at_tip20']['two_robot_fraction'] = 0
    assert GapEvidence(dict(left=a, right=_slice(-2))).observe(both) == {}
    w = GapEvidence(both)
    observed = w.observe(dict(left=_slice(None, -38), right=_slice(-1)))
    assert observed['left']['status'] == 'occluded'
    assert observed['left']['band_drift_mm'] == 0
    assert observed['right']['status'] == 'lost'
    assert w.observe(both)['left']['status'] == 'visible'
    assert all(r['status'] == 'unknown' for r in w.observe(None).values())


@pytest.mark.parametrize('fault', [
    'off_tip', 'one_robot', 'single_flank', 'outer_only', 'different_jaw',
    'slip', 'wrong_fold', 'bad_depth', 'reversed_lips', 'conflicting_projection'])
def test_missing_tip_needs_compatible_correlated_bands(fault):
    w = GapEvidence(dict(left=_slice()))
    a = _slice(None)
    window = a['nearest_40_80']
    if fault == 'off_tip':
        window['edge_minus_tip_x_W'] = 1
    elif fault == 'one_robot':
        window['two_robot_fraction'] = .5
    elif fault == 'single_flank':
        for row in a['nearby20'][:2]:
            row[-1] = 0
    elif fault == 'outer_only':
        a['nearby20'] = a['nearby20'][::3]
    elif fault == 'different_jaw':
        a['jaw'] = 'R1'
    elif fault == 'slip':
        a['nearby20'][1][1] += 40
    elif fault == 'wrong_fold':
        window['lips_minus_tip_W'][0][1] -= 90
    elif fault == 'bad_depth':
        window['inclined_gap'] = float('nan')
    elif fault == 'reversed_lips':
        window['lips_minus_tip_W'].reverse()
    elif fault == 'conflicting_projection':
        window['signed_gap_30deg'] = -3
    result = w.observe(dict(left=a))
    assert result['left']['status'] == 'unknown'
    json.dumps(result, allow_nan=False)


def test_no_occlusion_override_of_current_measurement():
    w = GapEvidence(dict(left=_slice()))
    a = _slice(0)
    assert w.observe(dict(left=a))['left']['status'] == 'lost'
    a['at_tip20']['two_robot_fraction'] = 0
    assert w.observe(dict(left=a))['left']['status'] == 'unknown'
    a = _slice(float('nan'))
    result = w.observe(dict(left=a))
    assert result['left']['status'] == 'unknown'
    json.dumps(result, allow_nan=False)
    a = _slice(4)
    a['nearest_40_80'].update(signed_gap_30deg=2, inclined_gap=5)
    assert w.observe(dict(left=a))['left']['status'] == 'lost'
    a = _slice()
    a['at_tip20']['lips_minus_tip_W'][0][1] = float('nan')
    assert w.observe(dict(left=a))['left']['status'] == 'unknown'
    assert w.observe(dict(left=dict(_slice(), jaw='R1')))['left']['status'] == 'unknown'


def test_missing_tip_cannot_move_its_own_reference():
    w = GapEvidence(dict(left=_slice()))
    a = _slice(None)
    a['jaw_minus_tip_W'][1] += 14
    assert w.observe(dict(left=a))['left']['status'] == 'occluded'
    a['jaw_minus_tip_W'][1] += 14
    assert w.observe(dict(left=a))['left']['status'] == 'unknown'


@pytest.mark.parametrize('change', ['missing', 'shifted', 'other_fold', 'swapped'])
def test_first_return_cannot_resume_on_an_unmatched_fold(change):
    w = GapEvidence(dict(left=_slice()))
    assert w.observe(dict(left=_slice(None)))['left']['status'] == 'occluded'
    a = _slice()
    if change == 'missing':
        a['nearby20'] = []
    elif change == 'shifted':
        for row in a['nearby20']:
            row[1] += 25
            row[3] += 25
    elif change == 'other_fold':
        # Same gap and same adjacent split but a different central band pair.
        for lip in a['at_tip20']['lips_minus_tip_W']:
            lip[1] += 25
    elif change == 'swapped':
        a['jaw'] = 'R1'
    assert w.observe(dict(left=a))['left']['status'] == 'unknown'
    assert w.observe(dict(left=a))['left']['status'] == 'unknown'
    recovered = w.observe(dict(left=_slice(travel=-10)))['left']
    assert recovered['status'] == 'visible' and recovered['tip_drift_mm'] == 0


def test_confirmed_collapse_on_return_precedes_neighbor_check():
    w = GapEvidence(dict(left=_slice()))
    assert w.observe(dict(left=_slice(None)))['left']['status'] == 'occluded'
    a = _slice(0)
    a['nearby20'] = []
    assert w.observe(dict(left=a))['left']['status'] == 'lost'


def test_a004_operator_section_replay():
    root = os.getenv('PHYRC_A004_OPERATOR')
    if not root:
        pytest.skip('Set PHYRC_A004_OPERATOR to the archived A004 operator directory')

    def at(tick):
        record = next(Path(root).glob(f'{tick:07d}-*/*/prompt.txt'))
        body = record.read_text().split('"tip_sections":', 1)[1]
        return json.JSONDecoder().raw_decode(body.lstrip())[0]

    for start, end, status, follow in [(13, 17, 'occluded', (33, 'unknown')),
                                       (33, 44, 'occluded', (47, 'visible')),
                                       (47, 54, 'unknown', None)]:
        w = GapEvidence(at(start))
        row = w.observe(at(end))['left']
        assert row['status'] == status
        assert row['gap_mm'] is None
        json.dumps(row, allow_nan=False)
        if follow:
            # Saved decision boundaries, not consecutive stationary ticks.
            tick, expected = follow
            assert w.observe(at(tick))['left']['status'] == expected
