"""Detached start, single ownership and morning access without GPUs or model calls."""
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import time

import pytest

from .results import read


@pytest.mark.parametrize("mode", ["overnight", "continuous"])
def test_detached_viewer_after_child_exit(tmp_path, mode):
    base = tmp_path / "base"
    tools = tmp_path / "stubs"
    tools.mkdir()
    for tool in ("nvidia-smi", "docker", "codex", "uv", "ffprobe", "ffmpeg", "curl"):
        binary = tools / tool
        binary.write_text("#!/bin/sh\nexit 0\n")
        binary.chmod(0o700)
    py = base / ".venv/bin/python"
    py.parent.mkdir(parents=True)
    (base / "recovery.json").write_text("{}")
    # Fail preflight before any simulated start. Do not invoke the real CLI.
    py.write_text("#!/bin/sh\nexit 7\n")
    py.chmod(0o700)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = dict(os.environ, HOURS="8", PAIRS="12", BASE=str(base), PORT=str(port), PATH=str(tools)+":"+os.environ["PATH"])
    def run(mode):
        return subprocess.run(["bash", "neckline/start.sh", mode], env=env,
                              cwd=Path(__file__).resolve().parents[1], capture_output=True,
                              timeout=12, text=True)
    try:
        boot = run(mode)
        assert boot.returncode == 0, boot.stderr
        for _ in range(60):
            status = read(base / "rsi/status.json", {})
            if status.get("reason") == "setup_error":
                break
            time.sleep(.1)
        assert status["reason"] == "setup_error"
        if mode == "continuous":
            assert status["limit"] == 0 and status["deadline"] is None
            assert status["status"] == "retrying" and status["retry_at"] > time.time()
        assert not (base / "runs").exists()
        assert "setup_error" in run("status").stdout
        assert run("overnight").returncode != 0
        client = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        client.request("GET", "/gallery.json")
        with client.getresponse() as reply:
            assert reply.status == 200
            assert json.loads(reply.read())["rsi"]["status"] == ("retrying" if mode == "continuous" else "error")
        client.close()
    finally:
        if mode == "continuous":
            assert run("stop").returncode == 0
        assert run("close").returncode == 0
