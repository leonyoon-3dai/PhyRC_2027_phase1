"""Offline campaign decisions. Fake observations are never counted by a production verifier."""
import json
import shutil

import pytest

from participant.score_first import bridge_selection as select, approach_host, measured_trial
from participant.score_first import approach_sim as sim, wrist_slot, wrist_verify
from test_score_bridge_capture import PublicPractice, FakeEnv, wrists, elbows, pilot, practice


def outcome(index, stages):
    soft = index in (1, 2)
    return dict(run=f"approach-{index:012x}", variant="bridge-soft" if soft else "bridge",
                parent="dev18207_"+str(index % 2)*12, ordinal=29+int(soft), code="a"*40,
                zip_sha256=str(soft+1)*64, finished_kst=f"2026-12-15T09:00:0{index}+09:00",
                milestones=dict.fromkeys(sim.MILESTONES[:stages], "b"*64))


@pytest.mark.parametrize("results,stage,chosen", [
    ([0, 2], "entry", []), ([1, 2], "wrists", [0, 1]), ([2, 2], "elbows", [0, 1]),
    ([2, 0, 2], "elbows", [0, 2]), ([2, 0, 1, 0], "entry", []),
    ([0, 2, 2, 1], "elbows", [1, 2]), ([1, 0, 1, 1], "wrists", [2, 3]),
])
def test_recent_distinct_outcomes(results, stage, chosen):
    rows = [outcome(i, n) for i, n in enumerate(results)]
    data = select._decision(rows)
    assert data["stage"] == stage and data["eligible"] == bool(chosen)
    assert data["selected"] == [rows[i]["run"] for i in chosen]


def test_independence_and_wrist_prerequisite():
    a, b = outcome(0, 2), outcome(1, 2)
    for bad in ([a, a], [b, a], [a, dict(b, run=a["run"])], [a, dict(a, run=b["run"])],
                [a, dict(b, code="0"*40)], [a, dict(b, zip_sha256=a["zip_sha256"])]):
        with pytest.raises(ValueError):
            select._decision(bad)
    del b["milestones"]["wrists"]
    assert select._decision([a, b])["stage"] == "entry"


def test_offline_closed_pair_and_independent_seal(tmp_path, practice, monkeypatch, capsys):
    _, original, _, meta, prepare = practice
    prepare()
    for field in ("rgb", "depth", "depth_valid"):
        monkeypatch.setitem(wrist_verify.RGBD_FIELDS, field, pilot.RGBD_FIELDS[field])
    cases = []
    for i in (0, 1):
        row = outcome(i, 2)
        run = tmp_path/row["run"]
        run.mkdir()
        shutil.copyfile(original/"reference.npz", run/"reference.npz")
        plan = measured_trial.Comparison(row["ordinal"], "mlp", row["variant"], row["code"])
        parent = dict(parent=row["parent"], parent_step=90, parent_launch_sha256="b"*64,
                      receipt_sha256=meta["receipt_sha256"], reference_sha256=meta["reference_sha256"])
        monkeypatch.setitem(measured_trial.PARENTS, f"r{12+i}", parent)
        launch = dict(**plan.metadata(), **parent, run=run.name, kind="before-entry", cp3=wrist_slot.CP3,
                      purpose="development-approach", image=plan.image, image_id="cpu", steps=1200,
                      zip_sha256=row["zip_sha256"], started_kst="2026-12-15T08:00:00+09:00",
                      command=approach_host._command(run.name), launcher_sha256=select.digest(select.Path(approach_host.__file__)),
                      files={k: select.digest(v) for k, v in approach_host.RUNNERS.items()})
        (run/"launch.json").write_text(json.dumps(launch))
        agent = PublicPractice(plan.variant, {20: dict(wrists=wrists()), 56: dict(elbows=elbows())})
        sim.run_trial(FakeEnv(), run/"result", agent, wrist_slot, pilot)
        event = dict(event="boundary", steps=1200)
        (run/"sim.log").write_text(capsys.readouterr().out+"WristEvidence "+json.dumps(event)+"\n")
        report = wrist_verify._read(run/"result/completion.json")
        trial = dict(**report, **measured_trial.evidence(run), complete=True, finished_kst=row["finished_kst"],
                     wall_s=3600, completion_sha256=select.digest(run/"result/completion.json"),
                     trace_sha256=select.digest(run/"result/rgbd.hdf5"))
        (run/"trial.json").write_text(json.dumps(trial))
        verified = dict(run=run.name, ordinal=plan.ordinal, model="mlp", variant=plan.variant, steps=1200,
                        zip_sha256=row["zip_sha256"], verified=True, practice=True, wrist={"1200": event},
                        corrections={}, milestones=sim.verify_milestones(run, wrist_slot, pilot))
        cases.append((run, verified))
    root = tmp_path/"selection"
    with pytest.raises(ValueError):
        select.promote([(run, dict(verified, milestones={}))]*2, root)
    assert not root.exists()
    result = select.promote(cases, root)
    assert result["stage"] == "elbows"
    with pytest.raises(FileExistsError):
        select.promote(cases, root)
    (run/"launch.json").write_bytes((run/"launch.json").read_bytes()+b" ")
    with pytest.raises(ValueError):
        select.promote(cases, tmp_path/"altered")
    for source, _ in cases:
        shutil.rmtree(source)
    assert select.verify_selection(root, result["selection_sha256"]) == result
    with pytest.raises(ValueError):
        select.verify_selection(root, "0"*64)
    path = root/run.name/"boundary.npz"
    path.chmod(0o640)
    path.write_bytes(b"changed")
    path.chmod(0o440)
    with pytest.raises(ValueError):
        select.verify_selection(root, result["selection_sha256"])
