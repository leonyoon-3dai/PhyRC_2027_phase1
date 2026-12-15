"""V2 selection, branch grouping, and dataset receipts without real traces."""
import json

import numpy as np
import pytest

from participant.score_first import wrist_study_v2 as study


def listing():
    return dict(runs=[
        dict(id=study.V26, seed=18207, run=study.SOURCES[study.V26]["run"], sim_s=150, valid=True),
        dict(id=study.CAPTURE, seed=18207, run=study.CAPTURE, parent="parent", branch="capture",
             verified=True, verified_sha256=study.VERIFIED, scored=False, replay_steps=1360,
             branch_status="save", steps=2895),
    ])


@pytest.mark.parametrize("row,update", [
    (0, dict(seed=42)), (1, dict(seed=26385)), (1, dict(seed=80131)), (0, dict(seed=92821)),
    (1, dict(parent="other")), (0, dict(run="other")), (1, dict(branch_status="miss")),
    (1, dict(verified=False)), (1, dict(verified_sha256="other")), (1, dict(replay_steps=1380)),
    (1, dict(scored=True)), (0, dict(valid=False)), (1, dict(steps=3000)),
])
def test_reject_other_layout_source_or_lineage(row, update):
    gallery = listing()
    study._gallery(json.dumps(gallery), "parent")
    gallery["runs"][row].update(update)
    with pytest.raises(ValueError):
        study._gallery(json.dumps(gallery), "parent")


def test_approved_spans_stop_before_elbow_and_start_after_replay():
    for name, counts, commands in [(study.V26, [2, 8, 18, 3], 268), (study.CAPTURE, [4, 9, 15, 5], 371)]:
        labels, ends = study.selection(name)
        np.testing.assert_array_equal(np.bincount(list(labels.values())), counts)
        actions = {i for k in labels for i in range(k, ends[k])}
        assert len(actions) == commands == sum(ends[k]-k for k in labels)
        needed = study.frames(name)
        for k in labels:
            assert set(range(k-4, k+1)).issubset(needed)
            assert set(range(k, ends[k]-2, 3)).issubset(needed)
        if name == study.V26:
            assert max(actions) == 1912 and 1254 not in actions
            assert ends[1260] == 1267 and ends[1852] == 1857
        else:
            assert min(actions) >= 1360 and min(needed[12:]) >= 1360
            assert ends[2797] == 2807 and ends[2867] == 2877 and max(actions) == 2894
            assert 2827 not in actions


@pytest.mark.parametrize("name,boundaries", [
    (study.CAPTURE, (1359, 1367)), (study.CAPTURE, (1362, 1370)),
    (study.V26, (1909, 1920)), (study.V26, (1000, 1000)),
])
def test_bad_dispatch_is_rejected(monkeypatch, name, boundaries):
    monkeypatch.setitem(study.REVIEW, name, [("align", boundaries, "synthetic")])
    with pytest.raises(ValueError):
        study.selection(name)


def test_group_mass_and_eligibility():
    counts = np.array([[1, 1], [3, 2], [1, 0]])
    keep, weights = study.prior._group_weights(counts, ["parent", "parent", "other"])
    assert keep.tolist() == [True, False]
    np.testing.assert_allclose(weights[:, 0], [.125, .125, .50])
    assert not weights[:, 1].any()
    plain = study.prior._weights(counts)
    separate = study.prior._group_weights(counts, ["x", "y", "z"])
    for a, b in zip(plain, separate):
        np.testing.assert_array_equal(a, b)


def test_receipt_counts_overlaps_once_per_recording():
    data = dict(run_index=np.array([0, 0, 1]), steps=np.array([10, 13, 10]),
                valid=np.array([[True]*5]*3))
    counts = study.chunk_receipt(data, ["b", "a"])
    assert counts == dict(chunks=3, valid_targets=15, unique_commands=13,
                          run_index=["a", "b"], by_recording=[2, 1])


def test_new_review_keeps_v1_pins_and_source_hash_gate(tmp_path):
    fake = tmp_path/"manifest.json"
    fake.write_text("{}")
    with pytest.raises(ValueError, match="Untrusted"):
        study.reviewed(tmp_path, fake, fake, fake)
    directory = tmp_path/study.CAPTURE/"result"
    directory.mkdir(parents=True)
    (directory/"rgbd.hdf5").write_bytes(b"fake")
    with pytest.raises(ValueError, match="SHA-256"):
        study._extra_trace(tmp_path, study.CAPTURE)
