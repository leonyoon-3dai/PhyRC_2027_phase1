"""Exercise real scheduler, evidence, receipts and gallery with CPU-only surrogate lanes."""
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace

from PIL import Image
import pytest

from . import advisor, rsi
from .results import compare, read, write
from .test_pair import score


LANE = r"""
import hashlib, json, sys, time
from pathlib import Path
assert sys.argv[-1] == '--rsi'
lane = Path(sys.argv[1])
lane.mkdir()
settings = (lane.parent / 'plan.json').read_bytes()
def save(name, data):
    tmp = lane / (name + '.tmp')
    tmp.write_text(json.dumps(data))
    tmp.rename(lane / name)
save('progress.json', {'step':1, 'updated':time.time()})
save('max.json', dict(count=1,phase='grasp',action='proceed',note='두 시야 일치',private='hidden'))
(lane/'preview.jpg').write_bytes(b'preview')
(lane/'video.mp4').write_bytes(b'video')
save('events.jsonl', dict(decision=dict(phase='grasp',choice='proceed'),pull_sets=1,
    gain_mm=[2,1],travel_mm=[1,1,15],seed=123456,command='never-share'))
result = json.loads(sys.argv[2])
plan = json.loads(settings)
parent = plan.get("parent")
if parent:
    result.update(parent=parent, objective=plan["objective"])
if result.pop("promote", False):
    body = b"dummy validated trace for scheduler only"
    (lane/"prefix.npz").write_bytes(body)
    result.update(prefix=dict(pair=lane.parent.name, lane=lane.name, step=result["step"],
                              sha256=hashlib.sha256(body).hexdigest()))
    table = dict(first_sleeve=5, second_sleeve=5, left_upper_arm=5, right_upper_arm=5,
                 opposite_shoulder=5, neck=10, front_orientation=10, pickup=5)
    earned = result["items"]
    diag = dict(valid=True, steps=result["step"], first_arm="left", raw_points=result["dressing_points"],
                breakdown={k:v if k in earned else 0 for k,v in table.items()},
                awards=[dict(item=k,points=table[k],step=result["step"] if k in result["added_items"]
                        else parent["step"]) for k in earned])
    save("diagnostic.json", diag)
    result["diagnostic_sha256"]=hashlib.sha256((lane/"diagnostic.json").read_bytes()).hexdigest()
time.sleep(.15)
save('result.json',dict(result, video_sha256=hashlib.sha256(b'video').hexdigest(),
    plan_sha256=hashlib.sha256(settings).hexdigest(),
    strategy=json.loads(settings)['lanes'][lane.name], private='hidden'))
"""


@pytest.fixture
def offline(tmp_path, monkeypatch):
    calls = []
    config = {"reason": "ok"}
    def command(base, name, key):
        mode = config["reason"]
        item = score(5 if (key == "B") == (name == "n01") else 0)
        item.update(max_decisions=1)
        if mode in ("ok", "stuck", "peer_failed", "replay_failed"):
            from .lineage import POINTS
            parent = read(base / "runs" / name / "plan.json").get("parent")
            old = [] if not parent else read(base / "runs" / parent["pair"] / parent["lane"] / "result.json")["items"]
            cut = parent["step"] if parent else item["pull_at"]
            additions = [[], ["first_sleeve"], ["second_sleeve"], ["neck"],
                         ["opposite_shoulder", "left_upper_arm", "right_upper_arm"], ["front_orientation"]]
            n = int(name[1:])
            new = additions[n] if n < len(additions) and key == ("B" if n == 1 else "A") else []
            if mode in ("stuck", "replay_failed") and parent:
                new = []
            if mode == "replay_failed" and n > 1:
                new = []
            if mode == "replay_failed" and parent:
                item.update(status="blocked", max_decisions=0, reason="grasp_diverged")
            if mode == "peer_failed" and not parent and key == "A":
                item["status"] = "blocked"
            item.update(step=cut+20, branch_at=cut, first_arm="left" if old or new else None,
                        items=old+new, added_items=new, retained=True, promote=bool(new),
                        added_points=sum(POINTS[k] for k in new),
                        dressing_points=sum(POINTS[k] for k in old+new))
        if mode == "blocked":
            item.update(status="blocked", max_decisions=0, pull_sets=0, reason="grasp_diverged")
        if mode == "no_gain":
            item.update(new_sleeve=0, new_first=0)
        return [sys.executable, "-c", LANE, str(base / "runs" / name / key), json.dumps(item)]
    def ask(path, effort, prompt, schema, pictures, **kwargs):
        path.mkdir()
        assert all(v not in prompt for v in ("new_sleeve", "hidden", "never-share", "123456", "raw_points"))
        calls.append(effort)
        if "check" in schema["properties"]:
            reply = dict(check="ready")
        elif effort == "ultra":
            assert len(pictures) == 2 and "coverage_gain_mm" in prompt
            options = schema["properties"]["choice"]["enum"]
            reply = dict(choice=options[0], lesson="이전 결과", hypothesis="다음 가설", cue="slip")
        else:
            assert "Compare cloth movement" in prompt
            reply = dict(action="retry", note="집게 이동 확인")
        write(path / "receipt.json", dict(model=advisor.astra.MODEL, effort=effort, status="verified",
                                          usage=dict(input_tokens=5, output_tokens=4)))
        return reply
    monkeypatch.setattr(advisor.astra, "ask", ask)
    monkeypatch.setattr(advisor.astra, "preflight", lambda: "test")
    monkeypatch.setattr(rsi.pair, "check", lambda *a: {})
    monkeypatch.setattr(rsi.pair, "command", command)
    monkeypatch.setattr(rsi.pair, "gpu", lambda: {"used_mib": 12000, "total_mib": 48000})
    monkeypatch.setattr(rsi.shutil, "disk_usage", lambda p: SimpleNamespace(free=100 * 2**30))
    return calls, config


@pytest.mark.parametrize("mode", ["ok","peer_failed"])
def test_night_progresses_to_opposite_neck_shoulders_and_front(tmp_path, offline, mode):
    calls, config = offline
    config["reason"] = mode
    end = rsi.run(tmp_path, 12, 8, interval=.01)
    assert calls == ["max"] + ["ultra"] * 6
    assert (end["completed"], end["reason"]) == (5, "all_awards")
    assert end["best"] == dict(pair="n05", lane="A", points=45)
    pairs = tmp_path / "runs"
    first, second = (read(pairs / name / "plan.json") for name in ("n01", "n02"))
    assert second["lanes"]["A"] == first["lanes"]["B"]
    assert second["objective"] == dict(stage="opposite", side="right")
    assert second["parent"]["pair"] == "n01" and second["parent"]["lane"] == "B"
    assert second["parent"]["step"] == 3930
    assert [read(pairs / name / "plan.json")["objective"]["stage"] for name in
            ("n03", "n04", "n05")] == ["neck", "shoulders", "front"]
    assert not (pairs / "n06").exists()
    assert second["lesson"] == "이전 결과" and second["cue"] == "slip"
    assert second == read(pairs / "n01/review.json")["next_plan"]
    doc = read(tmp_path / "gallery/gallery.json")
    assert doc["rsi"] == end and doc["pairs"][0]["review"]["lesson"] == "이전 결과"
    assert doc["pairs"][1]["lanes"]["A"]["max"]["count"] == 1
    assert "hidden" not in json.dumps(doc)
    # The following Max decision receives the allowlisted cue, never free review text.
    operator = advisor.Operator(pairs / "n02/A", "A", second["lanes"]["A"])
    assert operator.decide("opposite", {"tick":100, "objective":second["objective"]},
                           ["retry", "stop"], Image.new("RGB",(8,8))) == "retry"
    assert rsi.number(tmp_path) == 6


def test_persistent_parent_no_gain_and_repeated_first_do_not_stop(tmp_path, offline):
    _, config = offline
    config["reason"] = "stuck"
    one = rsi.run(tmp_path, 1, 8, interval=.01)
    assert one["reason"] == "pair_limit" and one["best"]["points"] == 5
    pending = read(tmp_path / "rsi/leader.json")["next_plan"]
    next_run = rsi.run(tmp_path, 4, 8, interval=.01)
    assert next_run["reason"] == "pair_limit" and next_run["completed"] == 4
    assert next_run["best"] == one["best"]
    trial = tmp_path / "runs"
    assert read(trial / "n02/plan.json") == pending
    assert read(trial / "n03/plan.json")["parent"] == pending["parent"]
    assert read(trial / "n04/plan.json")["objective"]["stage"] == "shoulders"
    assert read(trial / "n05/plan.json")["objective"]["stage"] == "opposite"
    assert read(trial / "n05/summary.json")["decision"] == "no_gain"
    with pytest.raises(ValueError):
        rsi.restart(tmp_path, "another-capture")


def test_no_stop_on_double_failed_parent_after_success(tmp_path, offline):
    _, config = offline
    config["reason"] = "replay_failed"
    # After two rejected branches reacquire from the original starting pose.
    end = rsi.run(tmp_path, 4, 8, interval=.01)
    assert end["completed"] == 4 and end["reason"] == "pair_limit"
    assert not read(tmp_path / "runs/n04/plan.json").get("parent")
    assert end["best"]["points"] >= 5


def test_followup_comparison_never_counts_the_replay():
    a = dict(score(), parent=dict(step=4000), objective=dict(stage="neck", side="both"),
             step=4200, retained=True, first_arm="right", branch_at=4000,
             items=["first_sleeve", "second_sleeve", "neck"], added_items=["neck"],
             added_points=10, dressing_points=20)
    b = dict(a, items=["first_sleeve", "second_sleeve"], added_items=[], added_points=0,
             dressing_points=10)
    assert compare(dict(A=a, B=b))["decision"] == "A"
    assert compare(dict(A=a, B=dict(b, added_points=5)))["decision"] == "unverified"
    assert compare(dict(A=a, B=dict(b, retained=False)))["decision"] == "diverged"
    assert compare(dict(A=a, B=dict(b, first_arm="left")))["decision"] == "diverged"
    assert compare(dict(A=a, B=dict(b, parent=dict(step=4100))))["decision"] == "unverified"


@pytest.mark.parametrize("kind,expected,count", [("blocked","prefix_blocked",2),("no_gain","pair_limit",3)])
def test_limits_with_no_gain(tmp_path, offline, kind, expected, count):
    calls, config = offline
    config["reason"] = kind
    (tmp_path / "runs/n05").mkdir(parents=True)
    state = rsi.run(tmp_path, 3, 8, interval=.01)
    assert state["completed"] == count and not state["best"] and state["reason"] == expected
    assert calls.count("ultra") == count + 1
    assert (tmp_path / "runs/n06/plan.json").is_file()
    assert not list((tmp_path / "runs/n05").iterdir())


def test_plan_validation_and_finite_search():
    first = advisor.first_plan()
    settings = list(first["lanes"].values())
    history = [first]
    while choices := advisor.recommendations(history, None):
        for pair in choices.values():
            advisor.validate_plan(dict(lanes=pair, cue="edge"))
            assert pair["B"] not in settings
        new = next(iter(choices.values()))
        history.append(dict(lanes=new))
        settings.append(new["B"])
    assert len(settings) == 36
    first["lanes"]["B"]["lift"] = 6
    with pytest.raises(ValueError):
        advisor.validate_plan(first)
    assert compare(dict(A=dict(score(), plan_sha256="p1"), B=dict(score(), plan_sha256="p2")))["decision"] == "unverified"


@pytest.mark.parametrize("cause", ["time_limit", "low_disk", "stop_requested"])
def test_no_early_actions(tmp_path, offline, cause, monkeypatch):
    if cause == "low_disk":
        monkeypatch.setattr(rsi.shutil, "disk_usage", lambda p: SimpleNamespace(free=31*2**30))
    if cause == "stop_requested":
        (tmp_path / "STOP").touch()
    deadline = time.time() + (-1 if cause == "time_limit" else 5000)
    state = rsi.run(tmp_path, 1, 1, budget=rsi.Budget(tmp_path, deadline))
    assert state["reason"] == cause and not offline[0] and not (tmp_path / "runs").exists()


@pytest.mark.parametrize("bad", ["effort", "invalid_answer"])
def test_no_fallback_or_unsafe_output(tmp_path, monkeypatch, bad):
    calls = []
    def fake(path, effort, *args, **kwargs):
        path.mkdir()
        calls.append(effort)
        write(path/"receipt.json", dict(status="verified", usage={"input_tokens":10},
              model=advisor.astra.MODEL, effort="high" if bad == "effort" else effort))
        return dict(action="proceed" if bad == "effort" else "exec", note="check")
    monkeypatch.setattr(advisor.astra, "ask", fake)
    event = SimpleNamespace(is_set=lambda: False, wait=lambda _: False)
    with pytest.raises(advisor.ModelError):
        advisor.request(tmp_path, "max", "try", advisor.schema(action=["proceed","stop"], note=None), [], event, 20)
    assert calls == ["max", "max"] and not (tmp_path/"accepted.json").exists()


def test_stop_reaps_workers(tmp_path, monkeypatch):
    def guard():
        if (tmp_path / "runs/n01/A/busy").exists():
            raise rsi.Halt("stop_requested")
    monkeypatch.setattr(rsi.pair, "command", lambda b,n,k: [sys.executable, "-c",
        "import time, pathlib; p=pathlib.Path(%r); p.mkdir(); (p/'busy').touch(); time.sleep(60)"
        % str(b/"runs"/n/k)])
    with pytest.raises(rsi.Halt):
        rsi.pair.run(tmp_path, "n01", {}, interval=.02, guard=guard, plan=advisor.first_plan())
    assert read(tmp_path/"runs/n01/pair.json")["lanes"] == {"A":"interrupted","B":"interrupted"}


@pytest.mark.parametrize("mode,stop_after", [("ok", 6), ("blocked", 13)])
def test_continuous_until_stop_and_resume(tmp_path, offline, monkeypatch, mode, stop_after):
    _, config = offline
    config["reason"] = mode
    review = advisor.review
    marker = tmp_path / "STOP"

    def stop_after_review(folder, *args, **kwargs):
        outcome = review(folder, *args, **kwargs)
        if int(folder.name[1:]) >= stop_after:
            marker.touch()
        return outcome

    monkeypatch.setattr(advisor, "review", stop_after_review)
    state = rsi.run(tmp_path, 0, 0, interval=.01)
    assert state["deadline"] is None and state["limit"] == 0
    assert state["completed"] == stop_after and state["reason"] == "stop_requested"
    if mode == "ok":
        assert state["best"]["points"] == 45
        assert read(tmp_path / "runs/n06/plan.json")["parent"]["pair"] == "n04"
    pending = read(tmp_path / "rsi/continuous.json")["next_plan"]
    marker.unlink()
    state = rsi.run(tmp_path, 0, 0, interval=.01)
    assert state["completed"] == stop_after + 1 and state["reason"] == "stop_requested"
    assert read(tmp_path / f"runs/n{stop_after+1:02d}/plan.json") == pending


def test_continuous_repeat_after_grid(tmp_path, monkeypatch):
    history = [advisor.first_plan()]
    while choices := advisor.recommendations(history, None):
        history.append(dict(lanes=next(iter(choices.values()))))
    monkeypatch.setattr(advisor, "evidence", lambda _: ({}, []))

    def decision(path, effort, instruction, spec, *args):
        assert "reproducibility" in instruction
        return dict(choice=spec["properties"]["choice"]["enum"][0],
                    lesson="재현 확인", hypothesis="다음 비교", cue="edge")

    monkeypatch.setattr(advisor, "request", decision)
    _, plan = advisor.review(tmp_path, history * 3, None, None, continuous=True)
    advisor.validate_plan(plan)
    assert plan["lanes"]["A"] == history[-1]["lanes"]["B"]
    assert len(read(tmp_path / "ultra/evidence.json")["history"]) == 48
