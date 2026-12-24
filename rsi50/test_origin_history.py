"""Offline checks for retrospective slot retrieval. No network or live traces."""
from copy import deepcopy
import json

from . import experience as exp, origin_history as history
from .test_exclusion_a import example
from .test_experience import SCOPE
from .test_restore_memory import setup


def test_scope_provenance_and_no_active_or_disputed_peer(tmp_path, monkeypatch):
    parent, child, slot = setup(tmp_path, monkeypatch)
    peer, _ = example(tmp_path, 'A', 1)
    pending, _ = example(tmp_path, 'A', 2)
    (pending/'closed.json').unlink()
    m = dict(id=3, lane='B', source=slot, revision='origins-v18')
    def build(scope=SCOPE):
        return history.build(tmp_path, 'B', scope, {'1@2': slot}, m)
    data = build()
    assert data['root'] == 'B001' and data['start'] == 'B001@2'
    assert data['same_slot'][0]['selectable'] == '1@2'
    assert data['same_slot'][0]['outcomes'] == [['B002', 'unmatched', 'wrists']]
    assert data['lanes']['A']['runs'] == 1
    assert data['lanes']['B']['last_gain'] is None
    assert build(SCOPE[:-1]+[0])['lanes']['B']['runs'] == 0
    assert not any(k in json.dumps(data) for k in ('raw_points','Do not import','A002'))
    exp.store(peer/'dispute.json', dict(run='A1', from_step=1, reason='private challenge'))
    assert build()['lanes']['A']['runs'] == 0
    exp.store(child/'interrupted.json', {})
    assert build()['lanes']['B']['runs'] == 1
    (child/'interrupted.json').unlink()
    exp.store(parent/'checkpoints.json', [dict(slot, digest='different')])
    assert build()['same_slot'] == []
    (parent/'commands.jsonl').write_text('{}')
    assert build()['lanes']['B']['runs'] == 0


def _row(i, at, **kw):
    values = dict(id=f'B{i:03d}', start=f'B001@{at}', root='B001',
                  restore='probe_verified', stage='wrists', wall_wait_s=[12, 7],
                  blocked='The right fold failed to turn.', cause_hypothesis='garment_geometry',
                  flags=['stall'], verdict='unconfirmed')
    return dict(values, **kw), {}, None


def test_same_origin_nearby_different_events_and_matched_gain_separate():
    event = dict(at=9, held=['left'], goals=['first_wrist'])
    rows = [_row(1, 0, start='reset', restore='fresh', verified_target='pickup'),
            _row(2, 10), _row(3, 10), _row(4, 500),
            _row(5, 9, restore='local', last_recorded_support_only=event),
            _row(6, 7, restore='unmatched', last_recorded_support_only=event),
            _row(7, 8, blocked='The left upper edge folded over.'),
            _row(8, 6, root='B008', start='reset', restore='fresh'),
            _row(9, 4, verdict='interrupted'), _row(10, 10)]
    before = deepcopy(rows)
    data = history._summarize(rows, 'B', {}, dict(id=10, source=dict(id=2, at=50)))
    assert rows == before
    assert data['root'] == 'B001'
    assert data['lanes']['B']['wall_wait_s'] == [96, 56]
    assert data['lanes']['B']['roots'] == 2
    assert data['lanes']['B']['last_gain'] == dict(event, ref='B005', restore='local')
    assert data['lanes']['B']['last_retained_target'] == dict(ref='B001', target='pickup')
    assert data['same_slot'][0]['start'] == 'B001@10'
    assert data['same_slot'][0]['runs'] == 2 and data['same_slot'][0]['selectable'] is None
    assert len(data['similar_reports']) == 1
    group = data['similar_reports'][0]
    assert group['restore'] == 'probe_verified'
    assert {x[1] for x in group['examples']} == {'B001@10','B001@500'}
    assert 'B009' not in json.dumps(data) and 'B010' not in json.dumps(data)


def test_bounded_even_with_many_repeats_and_no_timing():
    rows = [_row(i, i % 51, wall_wait_s=None, blocked='right lip ' + 'a'*500)
            for i in range(1, 500)]
    data = history._summarize(rows, 'B', {}, dict(id=500, source=dict(id=1, at=30)))
    assert len(history.compact(data)) <= 6000
    assert data['lanes']['B']['runs'] == 499 and data['lanes']['B']['timed'] == 0
    assert 'wall_wait_s' not in data['lanes']['B']
    assert data['same_slot'][0]['start'] == 'B001@30'
    assert json.loads(json.dumps(data, allow_nan=False)) == data
