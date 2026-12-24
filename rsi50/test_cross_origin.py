"""Only the sealed A023 inspection can refer to a B parent by number."""
from pathlib import Path
import os

import pytest

from . import cross_origin as cross, experience, origin_history, strategy_memory
from .common import read
from .test_exclusion_a import example
from .test_experience import SCOPE


def test_unknown_cross_lane_does_not_resolve_through_local_number(tmp_path, monkeypatch):
    monkeypatch.setenv('PHYRC_ULTRA_AB', '1')
    job, m = example(tmp_path, 'A', 23)
    example(tmp_path, 'A', 22)
    assert cross.parent(job, m) is None
    src = dict(id=22, at=112, run=cross.PARENT, root=cross.ROOT, calibration=20,
               lane='B', parent_lane='B', calibration_lane='B')
    for candidate in (dict(m, source=src), dict(m, run=cross.CHILD, source=src),
                      dict(m, run=cross.CHILD, source=dict(src, lane='A')),
                      dict(m, source=dict(id=22, run=cross.PARENT)),
                      dict(m, source=dict(id=22, lane='B', run='other'))):
        with pytest.raises(ValueError):
            cross.parent(job, candidate)
    # An A child of A023 may still refer to B020 for calibration only.
    assert cross.parent(job, dict(m, source=dict(id=23, run=cross.CHILD, calibration_lane='B'))) is None
    assert cross.parent(job, dict(lane='B', source=dict(src))) is None


def test_unapproved_foreign_source_never_enters_memory(tmp_path, monkeypatch):
    monkeypatch.setenv('PHYRC_ULTRA_AB','1')
    job, m = example(tmp_path, 'A', 3)
    m['source'] = dict(id=1, at=2, lane='B', run='other')
    experience.store(job/'launch.json', m)
    experience.store(job/'verified.json', dict(read(job/'verified.json'),
                     launch=experience.sha(job/'launch.json')))
    with pytest.raises(ValueError):
        experience.case(job, 'A')
    assert strategy_memory.snapshot(tmp_path, 'A', SCOPE)['recent'] == []
    assert experience.snapshot(tmp_path, SCOPE)['book']['cases'] == []


def test_distinct_lane_labels_cannot_be_selected_as_local_slots():
    row = dict(id='A023', start='B022@112', root='B020', restore='unmatched', stage='wrists')
    result = origin_history._summarize([(row, {}, None)], 'A',
        {'22@112':dict(id=22, at=112)}, dict(id=24, source=dict(id=22, at=112)))
    assert result['start'] == 'A022@112' and result['root'] is None
    assert result['routes'][0]['start'] == 'B022@112'
    assert result['families'][0]['root'] == 'B020'
    assert not result['same_slot']


def test_optional_recorded_handoff():
    folder = os.getenv('PHYRC_AB_ARCHIVE')
    if not folder or not (Path(folder)/'runs/000023/operator-origin.json').exists():
        pytest.skip('Set PHYRC_AB_ARCHIVE to check the recorded human handoff')
    home = Path(folder)
    job = home/'runs/000023'
    m = read(job/'launch.json')
    b = home/'parallel/runs/000022'
    assert cross.parent(job, m) == b
    assert experience.case(b, 'B')['kind'] == 'restore_only'
    for key, value in [('at', 111),('lane', 'A'),('run', 'other'),('digest', 'altered')]:
        with pytest.raises(ValueError):
            cross.parent(job, dict(m, source=dict(m['source'], **{key:value})))
    scope = [m[k] for k in ('cp3','image','friction','seed')]
    data = origin_history.build(home, 'A', scope, {}, m)
    assert data['start'] == 'B022@112' and data['root'] == 'B020'
    assert not data['same_slot'] or not any(r['selectable'] for r in data['same_slot'])
