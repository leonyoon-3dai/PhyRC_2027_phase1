import pytest

from participant.score_first import package, series
from zipfile import ZipFile


def result(sleeve=False, blocked=False):
    return dict(pickup=True, lift_s=36., max_tilt_deg=2., sleeve=sleeve,
                points=10 if sleeve else 5,
                phases=['carry'] if blocked else ['guide', 'draw', 'lead', 'lower'])


def test_stop_when_sleeve_reached_and_try_fresh_starts():
    rows = {(42, 2): result(), (42, 3): result()}
    assert series.choose(rows) == (42, 4)
    rows[42, 4] = result(True)
    assert series.choose(rows) == (18207, 4)
    rows[18207, 4] = result(True)
    assert series.choose(rows) == (26385, 4)
    rows[26385, 4] = result(blocked=True)
    assert series.choose(rows) is None


def test_no_replay_of_failed_shared_prefix():
    rows = {(42, 2): result(), (42, 3): result(blocked=True)}
    assert series.choose(rows) == (18207, 2)
    rows[18207, 2] = result(blocked=True)
    rows[26385, 2] = result()
    assert series.choose(rows) is None


def test_no_repeat_or_validation_leakage():
    rows = {(42, 2): result(), (42, 3): result()}
    jobs = []
    while (job := series.choose(rows)) is not None:
        assert job not in rows
        assert job[0] in (42, 18207, 26385)
        jobs.append(job)
        rows[job] = result()
    assert jobs[:4] == [(42, 4), (42, 5), (18207, 3), (26385, 3)]
    assert len(jobs) == 8


def test_resume_does_not_relaunch(tmp_path, monkeypatch):
    directory = tmp_path/'direct-v4'
    output = series.pilot.SECONDARY/'output/score-first/dev18207_fedcba987654'
    (tmp_path/'direct-v4-s18207.log').write_text(f'{output}\n{{}}\n')
    monkeypatch.setattr(series.subprocess, 'run', lambda *a, **k: pytest.fail("duplicate"))
    assert series.run_one(tmp_path, directory, 18207) == output


def test_variant_integrity(tmp_path):
    directory = tmp_path/'v4'
    archive = directory.with_suffix('.zip')
    expected = package.package(archive, entry='lead-r1')
    with ZipFile(archive) as z:
        z.extractall(directory)
    assert series.fingerprint(directory)['zip_sha256'] == expected
    (directory/'entry.txt').write_text('early-r1')
    with pytest.raises(ValueError):
        series.fingerprint(directory)
