"""CPU-only geometry and optional replay of A001 public camera observations."""
import json
import os

import pytest

from . import hem_watch


def _section(gap=100., z=0, offset=0, dual=True):
    return {'jaw_minus_tip_W': [0, 200 + offset, z],
            'at_tip20': dict(signed_gap_30deg=gap, two_robot_fraction=float(dual),
                             lips_minus_tip_W=[[0, 160 + offset, 40 + z], [0, 260 + offset, -40 + z]]),
            'nearby20': [[dx, 160 + offset, 40 + z, 260 + offset, -40 + z, int(dual)]
                         for dx in (-20, 20)]}


@pytest.fixture
def watch(monkeypatch):
    monkeypatch.setattr(hem_watch, '_read', lambda obs, jaw, limbs: obs)
    return hem_watch.Watch()


def test_reference_survives_stages_and_rearms_only_on_recovery(watch):
    first = dict(left=_section())
    assert not watch.observe(0, first, None, None, 'check', None)
    assert watch.reference() == 0
    assert 'observable' in watch.observe(1, {}, None, None, 'align', 'check')
    assert not watch.observe(22, {}, None, None, 'enter', None)
    assert not watch.observe(23, dict(left=_section(dual=False)), None, None, 'enter', None)
    assert watch.reference() == 0
    assert not watch.observe(24, first, None, None, 'enter', None)
    assert watch.reference() == 24
    assert 'collapsed' in watch.observe(25, dict(left=_section(5)), None, None, 'wrists', None)
    json.dumps(watch.packet(), allow_nan=False)


def test_low_scoop_and_transient_blind_tip(watch):
    assert not watch.observe(0, dict(right=_section()), None, None, 'align', None)
    lower = _section(z=-65, offset=-90)
    assert not watch.observe(1, dict(right=lower), None, None, 'enter', None)
    lower['at_tip20'] = None
    assert not watch.observe(2, dict(right=lower), None, None, 'enter', None)
    assert not watch.observe(3, {}, None, None, 'wrists', 'right')
    assert not watch.observe(4, {}, None, None, 'arms', 'both')
    assert watch.reference() == 0


def test_no_reference_in_blind_or_single_view_start(watch):
    assert not watch.observe(0, {}, None, None, 'check', None)
    assert not watch.observe(1, dict(left=_section(dual=False)), None, None, 'enter', None)
    assert not watch.observe(2, {}, None, None, 'enter', None)
    assert watch.reference() is None


def test_a001_opening_replay():
    trace = os.environ.get('PHYRC_A001_RGBD')
    if not trace:
        pytest.skip('Set PHYRC_A001_RGBD to the archived A001 trace for CPU replay')
    import h5py
    from participant.score_first import hands, policy, transfer
    from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS

    with h5py.File(trace, 'r') as f:
        def read(i):
            return {k: f[k][i] for k in RGBD_FIELDS}

        limbs = hands.estimate_limbs(read(0))
        w = hem_watch.Watch()
        alerts = []
        for i in range(709, 777):
            o = read(i)
            stage = 'check' if i == 709 else 'align' if i < 776 else 'enter'
            cue = w.observe(i - 709, o, transfer.grasp_positions(o, policy), limbs, stage, None)
            if i == 709:
                assert w.reference() == 0
            if cue:
                alerts.append((i, w.reference(), cue))
        assert len(alerts) == 1
        tick, local_ref, message = alerts[0]
        assert 737 <= tick <= 743 and 709 <= local_ref + 709 < tick
        assert 'left' in message and w.reference() == local_ref
        json.dumps(w.packet(), allow_nan=False)
