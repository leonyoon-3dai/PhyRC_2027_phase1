"""Bilateral public observation checks. Optional replay never opens live runs."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from . import adaptive_context, wrist_observer as wo


def _patch(along, normal, cameras=(1, 3), overlap=True, span=(-15, 15)):
    return dict(yz=[along, normal], x=list(span),
                cameras={c: [*span, along, normal, 8] for c in cameras},
                overlap=[list(cameras)] if len(cameras) == 2 and overlap else [])


def _surface(*patches):
    return dict(wrist=74, patches=list(patches))


@pytest.fixture
def depth(monkeypatch):
    monkeypatch.setattr(wo.forearm_review, '_views', lambda obs: {'data': obs})
    monkeypatch.setattr(wo.forearm_review, '_side',
                        lambda views, side, profile: views['data'][side])
    return SimpleNamespace(_axes=('right', 'left'), _profiles=(None, None))


def test_same_rule_for_both_sides_including_negative_skew_and_no_depth_ordering(depth):
    high, low = _patch(142, 35), _patch(-12, -25, (4,))
    obs = dict(left=_surface(high, low), right=_surface(low, high))
    packet = wo.Observer().observe(0, obs, depth)
    assert packet['source'] == 'forearm' and packet['left'] == packet['right']
    hand = packet['left']
    assert hand['upper'][0]['depth_mm'] == 68
    assert hand['lower'][0]['depth_mm'] == -86 and hand['skew_mm'] == -154
    assert hand['upper'][0]['overlap'] == [[1, 3]]
    assert hand['lower'][0]['overlap'] == []
    assert 'support' not in hand


def test_no_pair_selection_by_order_and_no_span_stitching(depth):
    high, low = _patch(100, 20), _patch(90, -26)
    other, middle = _patch(183, -68), _patch(101, 5)
    w = wo.Observer()
    packet = w.observe(12, dict(left=_surface(high, low, other, middle),
                                right=_surface(other, middle, high, low)), depth)
    assert packet['left'] == packet['right']
    assert packet['left']['skew_mm'] is None
    assert len(packet['left']['lower']) == 2 and packet['left']['middle']
    far = _patch(310, -46)
    split = _patch(190, -22, overlap=False)
    split['cameras'][1][:2] = [-24, -13]
    split['cameras'][3][:2] = [14, 22]
    hand = w.observe(16, dict(left=_surface(high, far, split), right=_surface()), depth)['left']
    assert not hand['lower'][0]['central'] and not hand['lower'][1]['near']
    assert hand['skew_mm'] is None and hand['delta_mm']['lower'] is None


def test_only_consecutive_matching_evidence_compared_and_fresh_history_per_actor(depth):
    w = wo.Observer()
    def view(y, cameras=(1, 3), overlap=True):
        return dict(left=_surface(_patch(100, 25), _patch(y, -46, cameras, overlap)),
                    right=_surface())

    first = w.observe(0, view(190), depth)
    assert first['previous_at'] is None
    second = w.observe(21, view(166), depth)
    assert second['previous_at'] == 0
    assert second['left']['delta_mm'] == dict(upper=0, lower=-24)
    assert w.observe(21, view(172), depth) == second
    assert wo.Observer().observe(21, view(166), depth)['previous_at'] is None
    assert w.observe(25, view(170, overlap=False), depth)['left']['delta_mm']['lower'] is None
    assert w.observe(26, view(168, (3,)), depth)['left']['delta_mm']['lower'] is None
    assert w.observe(27, {}, depth)['source'] == 'unavailable'
    assert w.observe(28, view(166, (3,)), depth)['left']['delta_mm']['lower'] is None
    assert w.observe(0, view(190), depth) == first


def test_partial_telemetry_is_diagnostic_only_and_survives_prompt_rendering():
    w = wo.Observer()
    assert not w.observe(0, None, None)['left']['upper']
    center = dict(above=[110, 34, [3]], below=[191, -25, [1]])
    actual = dict(wearer=dict(source='reset', hand_surfaces=dict(
        left=dict(center=center, wrist_at=74), right=dict(wrist_at=float('nan')))))
    result = w.observe(3, None, None, actual)
    assert result['source'] == 'uncalibrated'
    assert result['left']['upper'][0]['depth_mm'] == 36
    assert result['left']['skew_mm'] is None and not result['right']['lower']
    packet = dict(step=3, single_support=dict(confirmed=dict(left=1)), wrist_transition=result)
    assert json.loads(adaptive_context.render(packet))['wrist_transition'] == result


def test_closed_a006_a010_decision_replay():
    base = os.getenv('PHYRC_AB_ARCHIVE')
    if not base:
        pytest.skip('Use PHYRC_AB_ARCHIVE for opt-in replay of closed A006 and A010.')
    import h5py
    import numpy as np
    from participant.score_first import forearm_live, hands

    fw = wo.forearm_review
    def trace(run_id):
        job = Path(base)/'runs'/f'{run_id:06d}'
        launch = json.loads((job/'launch.json').read_text())
        assert (job/'closed.json').is_file() and launch['lane'] == 'A'
        return h5py.File(Path(base)/'A/output/rsi50'/launch['run']/'result/rgbd.hdf5', 'r')

    with trace(6) as root:
        axes = [fw._axis(limb) for limb in hands.estimate_limbs(fw._read(root, 0))]
        samples = [forearm_live._reference_points(dict(fw._views(fw._read(root, k))), axes)
                   for k in range(855, 926, 10)]
        profiles = [fw._profile(np.vstack([s[i] for s in samples])) for i in (0, 1)]
        depth = SimpleNamespace(_axes=axes, _profiles=profiles)
        result = wo.Observer().observe(1440, fw._read(root, 1440), depth)
        assert result['left']['skew_mm'] == 109
        assert len(result['left']['lower']) == 2
    with trace(10) as trace10:
        w = wo.Observer()
        a = w.observe(82, fw._read(trace10, 82), depth)
        b = w.observe(140, fw._read(trace10, 140), depth)
        assert a['left']['skew_mm'] == 93 and b['left']['skew_mm'] == 82
        assert b['left']['delta_mm'] == dict(upper=1, lower=-10)
        assert not a['right']['upper'] and a['right']['middle']
        assert len(b['right']['lower']) == 2 and b['right']['skew_mm'] is None
        json.dumps(b, allow_nan=False)
