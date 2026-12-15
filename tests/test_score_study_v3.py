import hashlib
import json

import pytest

from participant.score_first import confirmation, wrist_study_v3 as study


def test_selection():
    name = "v9-28-18207"
    labels, ends = study.selection(name, [("align", range(700, 734), "align under fist")])
    assert len(labels) == 33 and ends[732] == 733
    for bad in ([700, 699], [1636, 1637], [500, 501], [720, 720]):
        with pytest.raises(ValueError):
            study.selection(name, [("align", bad, "evidence")])
    with pytest.raises(ValueError):
        study.check_review(b"{}", b"{}")


def test_sources(monkeypatch):
    gallery = []
    review = {k: {} for k in ["SOURCES", "GUIDE", "PROOF", "REVIEW", "EXTRACTS"]}
    for name, (limit, _) in study.ADDITIONS.items():
        gallery.append(dict(id=name, run=name, seed=18207, valid=True, sim_s=150))
        for values in review.values():
            values[name] = {}
        review["SOURCES"][name] = dict(run=name, steps=3000, wrist_end=limit)
        tests = {side: dict(jaw=jaw, inward_mm=7, start=700, end=710)
                 for side, jaw in (("left", "R1"), ("right", "R0"))}
        review["PROOF"][name] = dict(tests=tests, intervals=10)

    def check():
        data = json.dumps(review).encode()
        monkeypatch.setattr(study, "REVIEW_SHA256", hashlib.sha256(data).hexdigest())
        return study.check_review(data, json.dumps(dict(runs=gallery)))

    assert check() == review
    for seed in [42, 26385, 80131, 92821]:
        gallery[1]["seed"] = seed
        with pytest.raises(ValueError):
            check()
    gallery[1]["seed"] = 18207
    tests["right"]["inward_mm"] = 4
    with pytest.raises(ValueError):
        check()


def test_original_confirmation(monkeypatch):
    def result(path):
        name, start, raw, new = map(int, path.name.split("-"))
        return (dict(run=str(name), raw_points=raw, continuation_raw_points=new,
                     continuation_sleeve_points=new, samples_sha256=str(name)), start, start+3)

    monkeypatch.setattr(confirmation, "_result", result)
    for runs in ([], ["1-1-10-10"], ["1-1-5-5", "2-7-5-5"], ["1-1-10-10", "2-2-10-10"],
                 ["1-1-10-10", "1-6-10-10"], ["1-1-10-0", "2-7-10-5"]):
        assert not confirmation.evaluate(runs)["ready_for_full_policy_validation"]
    status = confirmation.evaluate(["2-9-10-5", "1-1-10-5"])
    assert status["confirmed_by"] == ["1", "2"] and not status["automatic_submission"]
