import numpy as np
import pytest

from participant.score_first import elbow_study as study


def draw():
    x = np.zeros((21, 2, 5))
    x[4:, 1, [0, 1, 3]] = [20, 11, 30]
    return x


def test_follow_requires_progress_and_observed_motion():
    x = draw()
    r = study.classify(x, True)
    assert r["status"] == "progress" and r["gain"] == [False, True]
    x[4:, 1, 3] = 0
    assert study.classify(x, True)["status"] == "other"
    x[4:, 1, [0, 3]] = [0, 20]
    assert study.classify(x, True)["status"] == "stall"


def test_regression_missing_evidence_and_transient_gain():
    x = draw()
    assert study.classify(x, False)["status"] == "unresolved"
    x[8, 0, 0] = -11
    assert study.classify(x, True)["status"] == "regression"
    x[8, 0, 0] = np.nan
    assert study.classify(x, True)["status"] == "unresolved"
    x = draw()
    x[-1, 1, 0] = 5
    assert study.classify(x, True)["status"] == "other"
    x[-1, 1, 0] = -1
    assert study.classify(x, True)["status"] == "unstable"


def test_disjoint_windows_with_earlier_decision_at_boundary():
    rows = np.concatenate([draw(), draw()[1:]])
    args = (study.PARENTS[0], "a", 24, rows, [24, 97, 147, 184])
    records = list(study.windows(*args, [True, False, True, True]))
    assert [r["first"] for r in records] == [24, 104]
    assert all(r["status"] == "unresolved" for r in records)
    with pytest.raises(ValueError, match="support stream"):
        list(study.windows(*args, [False, True, True, True]))
    with pytest.raises(ValueError, match="Unknown"):
        list(study.windows("unapproved", *args[1:], [True]*4))


def test_parent_balancing_and_missing_examples():
    rows = []
    for k, parent in enumerate(study.PARENTS):
        for j in range(2+k):
            x = draw()
            x[4:, 1, 3] = 20*(1+k)
            rows.append(dict(parent=parent, run=str(k), first=j*80, **study.classify(x, True)))
    result = study.fit(rows)
    assert result["right"]["ratio"] == pytest.approx(.75)
    assert result["right"]["held_parent_mae_mm"] == [10., 20.]
    assert not result["left"]["eligible"]
    assert not study.fit(rows[:3])["right"]["eligible"]
    with pytest.raises(ValueError, match="Repeated"):
        study.fit(rows+rows)
