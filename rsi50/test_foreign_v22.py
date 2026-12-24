"""B037 has one fixed A parent, even if B029 is present in local history."""
import os
from pathlib import Path
import pytest
from . import cross_origin as x, nemesis, origin_history, publish


def assigned(**extra):
    return dict(extra, lane='A', parent_lane='A', id=29, at=430, root=x.ROOT,
                run=x.A029, origin_label=x.A029_LABEL)


def test_only_designated_import():
    slot = assigned()
    assert x.imported_source(slot, 'B')
    assert nemesis.origin(slot) == 'A029@430'
    assert nemesis.origin(dict(id=29, at=430)) == '29@430'
    assert not x.imported_source(slot, 'A')
    for key, value in [('at', 429), ('lane', 'B'), ('parent_lane', 'B'), ('id', 28),
                       ('root', 'other'), ('run', x.A028), ('origin_label', 'B029@430')]:
        with pytest.raises(ValueError):
            x.imported_source(dict(slot, **{key:value}), 'B')
    with pytest.raises(ValueError):
        nemesis.origin(dict(slot, run='local'))
    with pytest.raises(ValueError):
        x.a028_source(Path('.'), slot)
    history = origin_history._summarize([], 'B', {}, dict(id=37, source=slot), imported=True)
    assert history['start'] == 'A029@430' and history['root'] == 'B020'
    assert not history['same_slot']


@pytest.fixture
def archive():
    folder = os.getenv('PHYRC_AB_ARCHIVE')
    if not folder or not (Path(folder)/'runs/000029/closed.json').exists():
        pytest.skip('Set PHYRC_AB_ARCHIVE to check the sealed A029 recording')
    return Path(folder)


def test_real_parent_and_synthetic_child(archive, monkeypatch):
    a = archive/'runs/000029'
    b = archive/'parallel/runs/000037'
    slot = next(v for v in x.read(a/'checkpoints.json') if v['at'] == 430)
    src = assigned(**slot)
    assert x.a029_source(archive, src) == (a, slot)
    for key, value in [('frame', 'altered'), ('support', 'both'), ('digest', 'altered'),
                       ('trace', '/other'), ('root_trace', '/wrong')]:
        with pytest.raises(ValueError):
            x.a029_source(archive, dict(src, **{key:value}))
    parent = x.read(a/'launch.json')
    launch = dict(series=x.SERIES, lane='B', id=37, run='synthetic', revision='forearm-v22',
                  source=src, **{k:parent[k] for k in ('cp3', 'image', 'seed', 'friction', 'route')})
    # The synthetic child exists in memory only, including when reading a live archive.
    original = x.read
    monkeypatch.setattr(x, 'read', lambda p: launch if p == b/'launch.json' else original(p))
    assert x.parent(b, launch) == a
    row = dict(parent=29, at=430)
    publish.display_parent(b, launch, row)
    assert row['parent_lane'] == 'A'
    for key, value in [('id', 34), ('revision', 'passage-v21'), ('route', 'compact'), ('seed', 1)]:
        with monkeypatch.context() as patch:
            patch.setitem(launch, key, value)
            with pytest.raises(ValueError):
                x.parent(b, launch)
    with pytest.raises(ValueError):
        x.parent(b.parent/'000038', launch)
    old = b.parent/'000034'
    assert x.parent(old, x.read(old/'launch.json')) == archive/'runs/000028'


def test_physical_receipt_in_recipient_lane(archive, monkeypatch):
    out = archive/'parallel/B/output/rsi50'
    if not (out/x.A029/'slots/430/slot_wrist.npz').is_file():
        pytest.skip('The B copy of the slot has not been installed')
    from . import runner as r
    for name, value in dict(AB=True, LANE='B', HOME=archive, OUT=out).items():
        monkeypatch.setattr(r, name, value)
    slot = next(v for v in x.read(archive/'runs/000029/checkpoints.json') if v['at'] == 430)
    src = assigned(**slot)
    restored = r.validated(src)
    assert restored['trace'] == str(out/x.A029/'result/rgbd.hdf5')
    assert restored['root_trace'] == str(out/x.ROOT/'result/rgbd.hdf5')
    assert restored['support'] == slot['support'] == 'right'
    monkeypatch.setattr(r, 'sha', lambda p: 'tampered' if str(p) == restored['root_trace'] else x.sha(p))
    with pytest.raises(ValueError, match='Imported root'):
        r.validated(src)
