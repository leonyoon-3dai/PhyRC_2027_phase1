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


def test_night_returns_to_same_candidate_and_confirms(tmp_path, offline):
    calls, _ = offline
    end = rsi.run(tmp_path, 12, 8, interval=.01)
    assert calls == ["max", "ultra", "ultra", "ultra"]
    assert (end["completed"], end["reason"]) == (2, "goal_repeated")
    assert end["best"] == dict(pair="n01", lane="B", points=5)
    pairs = tmp_path / "runs"
    first, second = (read(pairs / name / "plan.json") for name in ("n01", "n02"))
    assert second["lanes"]["A"] == first["lanes"]["B"]
    assert second["lanes"]["B"] not in first["lanes"].values()
    assert second["lesson"] == "이전 결과" and second["cue"] == "slip"
    assert second == read(pairs / "n01/review.json")["next_plan"]
    doc = read(tmp_path / "gallery/gallery.json")
    assert doc["rsi"] == end and doc["pairs"][0]["review"]["lesson"] == "이전 결과"
    assert doc["pairs"][1]["lanes"]["A"]["max"]["count"] == 1
    assert "hidden" not in json.dumps(doc)
    # The following Max decision receives the allowlisted cue, never free review text.
    operator = advisor.Operator(pairs / "n02/A", "A", second["lanes"]["A"])
    assert operator.decide("pull", {"tick":100}, ["retry", "stop"], Image.new("RGB",(8,8))) == "retry"
    assert rsi.number(tmp_path) == 3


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
