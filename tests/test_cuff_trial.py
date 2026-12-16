"""The early sleeve path is a policy choice, never a scoring signal."""
import hashlib

import pytest

from participant.score_first import advance_package, advance_trial as trial
from test_advance_trial import CODE, closed, fake_source, reserve, setup


@pytest.mark.parametrize("variant,source", [("advance-14", "r80"), ("advance-21", "r82"),
                                              ("advance-22", "r80"), ("advance-25", "r82")])
def test_cuff_candidate_is_bound_to_practice_loader_and_separate_cp3_result(
        setup, tmp_path, monkeypatch, variant, source):
    if source == "r80":
        fake_source(setup.peer, source, monkeypatch)
    setup.archive = tmp_path / "cuff.zip"
    advance_package.build(setup.archive, setup.weights, variant, practice=True)
    run = reserve(setup, key=source, variant=variant)
    launch = trial._read(run / "launch.json")
    trial._dispatch(setup.root, run, launch)
    files = launch["files"].copy()
    assert "bundle/wrist_control/cuff_entry.py" in files
    files["bundle/policy.py"] = hashlib.sha256(advance_package.loader(variant, practice=False).encode()).hexdigest()
    with pytest.raises(ValueError):
        trial.validate(dict(launch, files=files))
    missing = launch["files"].copy()
    del missing["bundle/wrist_control/cuff_entry.py"]
    with pytest.raises(ValueError):
        trial.validate(dict(launch, files=missing))
    closed(run, tmp_path, monkeypatch, accepted=True, elbows=False)
    evidence = trial.verify(run, setup.archive, setup.weights, CODE)
    score = evidence["diagnostic"]
    # Synthetic CP3 events at reset and later are separate. No elbow
    # milestone or public movement can manufacture the second event.
    assert evidence["practice"] and not evidence["milestones"]
    assert not score["leaderboard_eligible"] and score["valid"]
    assert score["initial_sleeve_points"] == score["continuation_sleeve_points"] == 5
