"""End-to-end fake CLI. No model, GPU, real login or real session access."""
import json
import os
import threading
import time

import pytest
from PIL import Image

from .astra import MODEL, ask


CLI = r'''#!/usr/bin/env python3
import json, os, sys, time, uuid
from pathlib import Path

args = sys.argv[1:]
assert not {"HF_TOKEN", "GITHUB_TOKEN", "OPENAI_API_KEY", "CODEX_THREAD_ID"} & os.environ.keys()
home = Path(os.environ["CODEX_HOME"])
mode = (home / "mode").read_text()
if args == ["--version"]:
    print("codex-cli 0.177.0" if mode == "old" else "codex-cli 0.177.1")
    sys.exit()
if args == ["login", "status"]:
    print("Logged in using " + ("API key" if mode == "api" else "ChatGPT"), file=sys.stderr)
    sys.exit()
assert args[0] == "exec" and "--json" in args and "--ignore-user-config" in args
assert args[args.index("-s")+1] == "read-only" and "--ephemeral" not in args
assert 'approval_policy="never"' in args and "features.shell_tool=false" in args
assert args[-1] == "-" and sys.stdin.read() == "Inspect this."
assert {p.name for p in Path.cwd().iterdir()} == {"view-0.png", "schema.json"}
assert args[args.index("-i")+1] == "view-0.png"
assert b"private-metadata" not in Path("view-0.png").read_bytes()
assert json.loads(Path(args[args.index("--output-schema")+1]).read_text()) == {"type":"object"}
if mode == "sleep":
    (home / "pid").write_text(str(os.getpid()))
    time.sleep(30)
model = args[args.index("-m")+1]
effort = json.loads(next(x.split("=")[1] for x in args if x.startswith("model_reasoning_effort=")))
assert ("agents.enabled=" + str(effort == "ultra").lower()) in args
session = str(uuid.uuid4())
counts = dict(input_tokens=10, output_tokens=2)
def emit(kind, **extra):
    print(json.dumps(dict(type=kind, **extra)))
emit("thread.started", thread_id=session)
emit("turn.started")
if mode == "tool":
    emit("item.completed", item={"type":"command_execution"})
if mode == "delegate":
    emit("item.completed", item={"type":"collab_tool_call","tool":"spawn_agent","status":"completed"})
if mode == "wrong_event":
    emit("item.completed", item={"type":"agent_message","reasoning_effort":"low"})
decision = '{"choice":"continue"}'
if mode == "duplicate":
    decision = '{"choice":"continue","choice":"stop"}'
emit("item.completed", item={"type":"agent_message", "text":decision})
emit("turn.completed", usage=counts)
Path(args[args.index("--output-last-message")+1]).write_text(decision)
if mode == "no_trace":
    sys.exit()
path = home / "sessions" / "2026" / "12" / "21" / ("rollout-2026-12-21T00-00-00-"+session+".jsonl")
path.parent.mkdir(parents=True, exist_ok=True)
with path.open("x") as f:
    def record(kind, **extra):
        print(json.dumps(dict(type=kind, payload=extra)), file=f)
    record("turn_context", model=model, effort="xhigh" if mode == "downgrade" else effort, turn_id="one")
    if mode == "delegate":
        record("token_usage_record", model=model, thread_id=session, turn_id="one",
               response_id="first", thread_token_usage=dict(input_tokens=4, output_tokens=1))
    record("token_usage_record", model="other" if mode == "other_model" else model,
           thread_id=session, turn_id="one", response_id="last",
           thread_token_usage={} if mode == "bad_usage" else counts)
'''


@pytest.fixture()
def fake(tmp_path, monkeypatch):
    home = tmp_path / "cli"
    home.mkdir()
    script = home / "codex"
    script.write_text(CLI)
    script.chmod(0o700)
    monkeypatch.setenv("PATH", f"{home}:{os.environ['PATH']}")
    monkeypatch.setenv("CODEX_HOME", str(home))
    monkeypatch.setenv("HF_TOKEN", "sensitive")
    monkeypatch.setenv("OPENAI_API_KEY", "sensitive")
    photo = tmp_path / "sensitive.png"
    Image.new("RGB", (2, 3)).save(photo, exif=b"private-metadata")

    def invoke(mode="ok", effort="max", **kwargs):
        (home / "mode").write_text(mode)
        return ask(tmp_path / "call", effort, "Inspect this.", {"type": "object"}, [photo], **kwargs)
    return invoke


@pytest.mark.parametrize("mode,effort", [("ok", "max"), ("delegate", "ultra")])
def test_verified(fake, tmp_path, mode, effort):
    assert fake(mode, effort) == {"choice": "continue"}
    root = tmp_path / "call"
    raw = (root / "receipt.json").read_text()
    record = json.loads(raw)
    assert record["status"] == "verified" and record["model"] == MODEL
    assert record["effort"] == record["requested_effort"] == effort
    assert record["usage"]["input_tokens"] == 10
    assert record["agent_spawns"] == int(effort == "ultra")
    assert record["responses"] == (2 if effort == "ultra" else 1)
    assert record["cli_version"] == "codex-cli 0.177.1"
    assert "sensitive" not in raw and "Inspect this." not in raw
    assert (root / "events.jsonl").is_file()
    with pytest.raises(FileExistsError):
        fake()


@pytest.mark.parametrize("mode", ["old", "api", "wrong_event", "bad_usage", "other_model",
                                  "downgrade", "delegate", "tool", "no_trace", "duplicate"])
def test_reject(fake, tmp_path, mode):
    with pytest.raises((RuntimeError, ValueError)):
        fake(mode)
    record = json.loads((tmp_path / "call" / "receipt.json").read_text())
    assert record["status"] == "error" and "model" not in record


def test_bad_effort_before_cli(fake, tmp_path):
    with pytest.raises(ValueError):
        fake(effort="high")
    assert not (tmp_path / "call").exists()


@pytest.mark.parametrize("timeout", [True, False])
def test_cancellation_reaps_child(fake, tmp_path, timeout):
    stop = threading.Event()
    pid = tmp_path / "cli" / "pid"
    def cancel():
        limit = time.monotonic() + 3
        while not pid.exists() and time.monotonic() < limit:
            time.sleep(.01)
        stop.set()
    if not timeout:
        thread = threading.Thread(target=cancel)
        thread.start()
    with pytest.raises(TimeoutError if timeout else InterruptedError):
        fake("sleep", timeout=1.5 if timeout else 6, stop=stop)
    if not timeout:
        thread.join()
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid.read_text()), 0)
