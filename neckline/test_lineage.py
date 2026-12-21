"""CPU-only closed-run branch tests using CP3's scorer and the recorder's HDF5 schema."""
from pathlib import Path
import runpy

import h5py
import numpy as np
import pytest

from participant.score_first import sleeve_score, wrist_verify
from participant.table_pickup_pilot.eval_isaac import rgbd_file
from . import lineage
from .advisor import first_plan
from .results import read, sha, write


FIRST, END = lineage.ROOT + 12, lineage.ROOT + 55


@pytest.fixture(scope="module")
def trace(tmp_path_factory):
    path = tmp_path_factory.mktemp("trace") / "rgbd.hdf5"
    with rgbd_file(path, END) as f:
        f.attrs.update(complete=True, branch=True, capacity=END, n_obs=END+1, n_actions=END,
                       private_note="never-export")
        f["simulation_time_s"][:] = np.arange(END+1)/20
        f["actions"][:, 0, 2] = np.linspace(-.5, .5, END, dtype=np.float32)
        f["previous_action"][1:] = f["actions"][:]
        f["base_pose_world"][:, 0, 0] = np.arange(END+1)/10000
        f["grasp_pose_base"][:, 1, 2] = np.arange(END+1)/20000
        f["gripper_close_command"][:FIRST] = True
        wrist_verify._trace(f, END, END)
    return path


@pytest.fixture(scope="module")
def reports(tmp_path_factory, trace):
    root = Path(__file__).resolve().parents[1]
    if not (root / sleeve_score.SCORER).is_file():
        pytest.skip("Sparse checkout omits CP3 scorer")
    trial = runpy.run_path(str(root / "tests/test_score_sleeve_score.py"))["trial"]

    def score(events, boundary):
        run, _ = trial(tmp_path_factory.mktemp("episode"), duration=END-100,
                       events={FIRST+k: v for k, v in events.items()}, pickup=True)
        meta = read(run / "launch.json")["meta"]
        diag = dict(steps=END, advance_at=boundary, replay_steps=lineage.ROOT, target=None,
                    status="complete", trace_sha256=sha(trace))
        report, samples = sleeve_score._episode(run, meta, diag)
        awards = sleeve_score._replay(samples, report, diag, sleeve_score._official(run))
        # Latched points can reach the maximum without simultaneous dressing success.
        assert report["result"]["success"] is False
        return sleeve_score._summarize(diag, report["result"], awards)

    full = {0: ["left.through"], 1: ["right.shoulder"], 2: ["right.through"],
            3: ["left.upper"], 4: ["right.upper"], 37: ["left.through", "right.through"]}
    full.update({i: ["neck"] for i in range(10, 21)})
    return dict(first=score({0: ["left.through"], 23: ["left.through"]}, FIRST-1),
                full=score(full, FIRST),
                early=score({-14: ["left.through"]}, FIRST-1),
                late=score({0: ["left.wrist"], 1: ["left.through"]}, FIRST),
                switched=score({0: ["right.through"], 2: ["left.through"]}, FIRST))


def close(base, trace, diag, *, parent=None, pull=FIRST-1):
    lane = base / "runs" / ("n02/B" if parent else "n01/A")
    lane.mkdir(parents=True)
    plan = dict(first_plan(), lesson="never-export")
    rsi = dict(strategy=plan["lanes"][lane.name])
    if parent:
        rsi.update(parent=parent, objective=dict(stage="opposite", side="right"))
        plan.update(parent=parent, objective=rsi["objective"])
    write(lane.parent / "plan.json", plan)
    write(lane / "diagnostic.json", diag)
    rsi.update(plan_sha256=sha(lane.parent / "plan.json"))
    result = dict(verified=True, step=diag["steps"], pull_at=pull, **rsi,
                  diagnostic_sha256=sha(lane / "diagnostic.json"))
    lineage.annotate(lane, result, diag, trace, {"rsi": rsi})
    write(lane / "result.json", result)
    return read(lane / "result.json")


def test_real_cp3_quality_points_and_exact_action_cut(tmp_path, reports, trace):
    first = close(tmp_path, trace, reports["first"])
    assert first["added_items"] == ["first_sleeve"] and first["added_points"] == 5
    prior = first["prefix"]
    assert prior["step"] == FIRST and lineage.candidate(tmp_path, prior)["first_arm"] == "left"
    full = reports["full"]
    assert full["raw_points"] == 50 and full["breakdown"]["pickup"] == 5
    assert lineage._fields(full, END) == dict(
        first_sleeve=FIRST, opposite_shoulder=FIRST+1, second_sleeve=FIRST+2,
        left_upper_arm=FIRST+3, right_upper_arm=FIRST+4, neck=FIRST+10, front_orientation=FIRST+20)
    # A continuation can make progress during repositioning before its next pull.
    child = close(tmp_path, trace, full, parent=prior, pull=FIRST+6)
    assert child["branch_at"] == FIRST and child["retained"] is True
    assert child["added_points"] == 40 and child["dressing_points"] == lineage.TOTAL == 45
    assert set(child["added_items"]) == set(lineage.POINTS) - {"first_sleeve"}
    assert lineage.candidate(tmp_path, child["prefix"])["points"] == 45
    for parent, cut in ((prior, FIRST), (child["prefix"], FIRST+20)):
        assert parent["step"] == cut
        data = lineage.load_prefix(tmp_path, parent)
        assert set(data) == {"actions", "base_pose_world", "grasp_pose_base", "gripper_close_command"}
        with h5py.File(trace) as source:
            for key, values in data.items():
                np.testing.assert_array_equal(values, source[key][:cut + (key != "actions")])
        path = tmp_path / "runs" / parent["pair"] / parent["lane"] / "prefix.npz"
        assert sha(path) == parent["sha256"] and b"never-export" not in path.read_bytes()


@pytest.mark.parametrize("pull", [None, FIRST, FIRST+1])
def test_earlier_success_is_exposed_but_never_credited_to_pull(tmp_path, reports, trace, pull):
    result = close(tmp_path, trace, reports["first"], pull=pull)
    assert result["added_points"] == 0 and result["added_items"] == []
    assert lineage.candidate(tmp_path, result["prefix"])["points"] == 5


def test_award_during_fixed_replay_keeps_the_entire_baseline(tmp_path, reports, trace):
    result = close(tmp_path, trace, reports["early"])
    assert result["added_points"] == 0 and result["prefix"]["step"] == lineage.ROOT
    assert len(lineage.load_prefix(tmp_path, result["prefix"])["actions"]) == lineage.ROOT


def test_zero_step_rejection_and_corrupt_diagnostic(tmp_path, trace, reports):
    prior = close(tmp_path, trace, reports["first"])["prefix"]
    child = close(tmp_path, trace, dict(steps=0, valid=False, awards=[]), parent=prior, pull=None)
    assert not child["retained"] and not child["added_items"] and "prefix" not in child
    diag = reports["first"]
    for corrupt in (dict(diag, raw_points=0), dict(diag, awards=diag["awards"]*2)):
        with pytest.raises(ValueError):
            lineage._fields(corrupt, END)


@pytest.mark.parametrize("case,retained", [("late", False), ("switched", False), ("first", True)])
def test_missed_exit_wrong_side_and_repeated_exit(tmp_path, reports, trace, case, retained):
    prior = close(tmp_path, trace, reports["first"])["prefix"]
    child = close(tmp_path, trace, reports[case], parent=prior, pull=FIRST+2)
    assert child["retained"] is retained
    assert not child["added_items"] and child["added_points"] == 0
    assert "prefix" not in child and not (tmp_path / "runs/n02/B/prefix.npz").exists()


@pytest.mark.parametrize("member", ["A/prefix.npz", "A/diagnostic.json", "plan.json", "A/result.json"])
def test_refuse_changed_parent(tmp_path, reports, trace, member):
    parent = close(tmp_path, trace, reports["first"])["prefix"]
    path = tmp_path / "runs/n01" / member
    if member.endswith("result.json"):
        write(path, dict(read(path), first_arm="right"))
    else:
        path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError):
        lineage.candidate(tmp_path, parent)
    if member.endswith(".npz"):
        with pytest.raises(ValueError):
            lineage.load_prefix(tmp_path, parent)


def test_no_private_fields_even_if_rehashed(tmp_path, reports, trace):
    parent = close(tmp_path, trace, reports["first"])["prefix"]
    data = lineage.load_prefix(tmp_path, parent)
    path = tmp_path / "runs/n01/A/prefix.npz"
    np.savez(path, **data, raw_points=np.array([5]))
    with pytest.raises(ValueError):
        lineage.load_prefix(tmp_path, dict(parent, sha256=sha(path)))


@pytest.mark.parametrize("first,other", [("left", "right"), ("right", "left")])
def test_objective_follows_the_wearer_and_the_remaining_awards(first, other):
    items = {"first_sleeve"}
    assert lineage.objective(items, first) == dict(stage="opposite", side=other)
    assert lineage.objective(items, first, 2) == dict(stage="shoulders", side="both")
    items.update({"second_sleeve", first + "_upper_arm"})
    assert lineage.objective(items, first) == dict(stage="neck", side="both")
    items.update({"neck", other + "_upper_arm"})
    assert lineage.objective(items, first) == dict(stage="shoulders", side=other)
    items.add("opposite_shoulder")
    assert lineage.objective(items, first) == dict(stage="front", side="both")
    items.add("front_orientation")
    assert lineage.objective(items, first) is None
