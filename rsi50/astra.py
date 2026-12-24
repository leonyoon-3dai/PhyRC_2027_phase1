"""Isolated model adapter for observation-only single-policy turns."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time
import uuid

from PIL import Image

from participant.collection.codex_actor import _json_loads, STARTUP_NOTICES
from neckline.results import write

MODEL = "gpt-6.3-astra"


def _env():
    # Authenticate through the user's existing ChatGPT login. Don't copy keys,
    # HF/Git credentials, parent agent IDs, or project environment variables.
    return {key: os.environ[key] for key in ("HOME", "PATH", "CODEX_HOME") if key in os.environ} | {
        "LANG": "C.UTF-8"}


def preflight():
    def info(*args):
        result = subprocess.run(["codex", *args], stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=10, cwd="/tmp", env=_env())
        return result.returncode, result.stdout.strip(), result.stderr.strip()

    code, version, _ = info("--version")
    match = re.fullmatch(r"codex-cli (\d+)\.(\d+)\.(\d+)(?:[-+][\w.-]+)?", version)
    if code or not match or tuple(map(int, match.groups())) < (0, 177, 1):
        raise RuntimeError("GPT-6.3 Astra requires Codex CLI 0.177.1 or newer")
    code, out, err = info("login", "status")
    if code or "logged in using chatgpt" not in (out + err).lower():
        raise RuntimeError("Codex ChatGPT login with Max and Ultra access required")
    return version


def _command(effort, pictures, resume=None):
    cmd = ["codex", "exec", "-s", "read-only"]
    if resume:
        if effort != "ultra" or str(uuid.UUID(resume)) != resume:
            raise ValueError("Invalid operator continuation")
        cmd.append("resume")
    cmd += ["--ignore-user-config", "--skip-git-repo-check", "--json",
           "-m", MODEL, "--output-schema", "schema.json",
           "--output-last-message", "response.json"]
    policy = "Use only the supplied observations and return the requested JSON. "
    policy += "Do not invoke any tools or delegate."
    config = {
        "model_reasoning_effort": effort, "forced_login_method": "chatgpt",
        "approval_policy": "never", "web_search": "disabled",
        "agents.enabled": False, "agents.max_threads": 2,
        "developer_instructions": policy, "project_doc_max_bytes": 0,
        "skills.bundled.enabled": False, "skills.include_instructions": False,
        "features.skip_host_skill_discovery": True, "suppress_unstable_features_warning": True,
    }
    for feature in ("shell_tool", "unified_exec", "unified_exec_tty", "shell_snapshot", "shell_snapshot_v2",
                    "plugins", "apps", "hooks", "computer_use", "browser_use", "browser_use_external",
                    "image_generation", "view_image", "code_mode", "code_mode_host", "in_app_browser",
                    "memories", "skill_search", "daemon_auto_start", "step_model_switching",
                    "default_mode_request_user_input", "local_thread_store_compression"):
        config[f"features.{feature}"] = False
    for name, value in config.items():
        cmd.extend(["-c", f"{name}={json.dumps(value)}"])
    for name in pictures:
        cmd.extend(["-i", name])
    if resume:
        cmd.append(resume)
    return [*cmd, "-"]


def _run(cmd, cwd, folder, deadline, stop):
    def remaining():
        if stop is not None and stop.is_set():
            raise InterruptedError("Astra turn cancelled")
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("Astra turn exceeded its deadline")
        return left

    remaining()
    with (folder / "prompt.txt").open("rb") as prompt, (folder / "events.jsonl").open("xb") as log:
        proc = subprocess.Popen(cmd, cwd=cwd, env=_env(), start_new_session=True,
                                stdin=prompt, stdout=log, stderr=subprocess.DEVNULL)
        try:
            while proc.poll() is None:
                try:
                    proc.wait(timeout=min(.25, remaining()))
                except subprocess.TimeoutExpired:
                    pass
            remaining()
            if proc.returncode:
                raise RuntimeError(f"Codex exec exited with code {proc.returncode}")
        except BaseException:
            # Also reap the native process launched by the npm wrapper.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=3)
            raise


def _metadata(block, effort):
    if not isinstance(block, dict):
        return
    for key in ("model", "model_id", "model_slug", "response_model", "modelId", "responseModel"):
        if key in block and block[key] != MODEL:
            raise ValueError("Codex changed the requested model")
    for key in ("effort", "reasoningEffort", "reasoning_effort", "model_reasoning_effort"):
        if key in block and block[key] != effort:
            raise ValueError("Codex changed the requested effort")
    if isinstance(block.get("reasoning"), dict) and block["reasoning"].get("effort", effort) != effort:
        raise ValueError("Codex changed the reasoning effort")


def _events(path, effort):
    if path.stat().st_size > 16 * 1024**2:
        raise ValueError("Oversized Codex event log")
    session = usage = None
    started = False
    spawns = 0
    allowed = {"agent_message", "reasoning"}
    for line in path.read_bytes().splitlines():
        event = _json_loads(line)
        kind, item = event["type"], event.get("item", {})
        for block in (event, item, event.get("metadata"), event.get("response")):
            _metadata(block, effort)
        if kind == "thread.started" and session is None:
            session = str(uuid.UUID(event["thread_id"]))
        elif kind == "turn.started" and session and not started:
            started = True
        elif kind == "turn.completed" and started and usage is None:
            usage = event["usage"]
            if (not isinstance(usage, dict) or any(type(v) is not int or v < 0 for v in usage.values())
                    or not usage.get("input_tokens") or not usage.get("output_tokens")):
                raise ValueError("Missing token evidence")
        elif kind in ("item.started", "item.updated", "item.completed"):
            if not started and item.get("type") == "error" and item.get("message") in STARTUP_NOTICES:
                continue
            if item.get("type") not in allowed:
                raise ValueError("Disallowed tool or error in Codex response")
            if kind == "item.completed" and item.get("tool") == "spawn_agent" and item.get("status") == "completed":
                spawns += 1
        else:
            raise ValueError("Unexpected or failed Codex turn")
    if not usage:
        raise ValueError("No completed Codex turn")
    return session, usage, spawns


def _verify(session, usage, effort, prior=None, receipt=None):
    # Only a previous accepted operator decision in this exact episode may
    # authorize a continuation. Check the entire sequence and bill one turn.
    if prior and (session != prior['session_id'] or effort!='ultra'):
        raise ValueError('Wrong operator thread')
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    traces = list((home / "sessions").rglob(f"rollout-*-{session}.jsonl"))
    if len(traces) != 1 or traces[0].is_symlink():
        raise ValueError("Missing or ambiguous CLI session trace")
    turn, counts, responses = None, {}, set()
    turns, totals, by_turn, response_count = [], {}, {}, {}
    with traces[0].open("rb") as trace:
        for line in trace:
            if b'"turn_context"' not in line[:160] and b'"token_usage_record"' not in line[:160]:
                continue
            entry = json.loads(line)
            payload = entry.get("payload", {})
            if entry["type"] == "turn_context":
                if ((payload.get("model"), payload.get("effort")) != (MODEL, effort)
                        or not payload.get("turn_id")):
                    raise ValueError("Unexpected root turn, model or effort")
                turn = payload["turn_id"]
                if not turns or turns[-1] != turn:
                    if turn in turns:
                        raise ValueError("Reordered operator thread")
                    turns.append(turn)
            elif entry["type"] == "token_usage_record":
                response = payload.get("response_id")
                if (not turn or not response or response in responses or payload.get("turn_id") != turn
                        or payload.get("thread_id") != session or payload.get("model") != MODEL):
                    raise ValueError("Codex response provenance mismatch")
                responses.add(response)
                counts = payload["thread_token_usage"]
                totals[turn] = counts
                by_turn[turn] = payload.get("turn_token_usage", {})
                response_count[turn] = response_count.get(turn, 0) + 1
    if not responses or not turns or turn not in totals or any(counts.get(key) != count for key, count in usage.items()):
        raise ValueError("Codex CLI usage mismatch")
    expected = prior['turn_ids'] if prior else []
    if turns[:-1] != expected or set(totals) != set(turns):
        raise ValueError('Missing or unexpected operator turn')
    previous = prior['thread_usage'] if prior else {}
    if prior and (set(previous)!=set(usage) or any(totals[expected[-1]].get(k)!=v
                                                   for k,v in previous.items())):
        raise ValueError('Inconsistent prior usage')
    delta = {k:v-previous.get(k,0) for k,v in usage.items()}
    if (min(delta.values())<0 or not delta['input_tokens'] or not delta['output_tokens']
        or delta.get('cached_input_tokens',0)>delta['input_tokens']
        or delta.get('reasoning_output_tokens',0)>delta['output_tokens']
        or (prior and any(by_turn[turn].get(k)!=v for k,v in delta.items()))):
        raise ValueError('Inconsistent turn usage')
    if receipt is not None:
        receipt.update(turn_ids=turns,thread_usage=usage,usage=delta)
    return response_count[turn]


def ask(folder: Path, effort: str, prompt: str, schema: dict, images: list[Path],
        timeout: int = 240, stop=None, prior=None) -> dict:
    if effort not in ("max", "ultra") or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Use Max or Ultra with a positive finite timeout")
    if not prompt.strip() or len(prompt.encode()) > 256 * 1024 or len(images) > 16:
        raise ValueError("Invalid prompt or image count")
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    started = time.monotonic()
    receipt = dict(requested_model=MODEL, requested_effort=effort, status="error",
                   prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest())
    try:
        if prior:
            if (effort!='ultra' or folder.parent.parent.name!='operator'
                    or prior['scope']!=str(folder.parent.parent.resolve()) or not prior.get('turn_ids')):
                raise ValueError('Out of scope operator continuation')
            receipt.update(parent_sha=prior['parent_sha'],parent_step=prior['step'])
        if stop is not None and stop.is_set():
            raise InterruptedError("Astra turn cancelled")
        receipt["cli_version"] = preflight()
        (folder / "prompt.txt").write_bytes(prompt.encode())
        with tempfile.TemporaryDirectory(prefix="phyrc-", dir="/tmp") as temp:
            cwd = Path(temp)
            write(cwd / "schema.json", schema)
            pictures = []
            for i, path in enumerate(images):
                name = f"view-{i}.png"
                if path.is_symlink() or not path.is_file():
                    raise ValueError("Expected a camera image file")
                with Image.open(path) as frame:
                    if frame.width * frame.height > 4096**2:
                        raise ValueError("Oversized camera image")
                    pixels = frame.convert("RGB")
                    Image.frombytes("RGB", pixels.size, pixels.tobytes()).save(cwd / name)
                pictures.append(name)
            cmd = _command(effort, pictures, prior['session_id']) if prior else _command(effort, pictures)
            _run(cmd, cwd, folder, started + timeout, stop)
            session, usage, spawns = _events(folder / "events.jsonl", effort)
            receipt.update(session_id=session, agent_spawns=spawns, prompt_bytes=len(prompt.encode()))
            responses = _verify(session, usage, effort, prior, receipt)
            output = cwd / "response.json"
            if output.is_symlink() or output.stat().st_size > 256 * 1024:
                raise ValueError("Invalid response file")
            decision = _json_loads(output.read_bytes())
            if not isinstance(decision, dict):
                raise ValueError("Expected a JSON decision")
            if prior:
                messages = [entry['item']['text'] for entry in map(_json_loads,(folder/'events.jsonl').read_bytes().splitlines())
                            if entry.get('type')=='item.completed' and entry.get('item',{}).get('type')=='agent_message']
                if not messages or _json_loads(messages[-1])!=decision:
                    raise ValueError('Resumed response disagrees with CLI event')
            write(folder / "response.json", decision)
            receipt.update(status="verified", model=MODEL, effort=effort, responses=responses)
            return decision
    except BaseException as exc:
        receipt["error"] = type(exc).__name__
        raise
    finally:
        receipt["wall_s"] = round(time.monotonic() - started, 3)
        write(folder / "receipt.json", receipt)
