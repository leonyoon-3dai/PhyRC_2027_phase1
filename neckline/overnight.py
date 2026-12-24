"""Detach one campaign and keep its private results available after the run (Linux)."""
import fcntl
import os
import signal
from pathlib import Path
import subprocess
import sys
import time

from .results import init_gallery, read, write
from .serve import ThreadingHTTPServer, Viewer


def supervise(base, port):
    # Claim the port before rebuilding any assets. Serve during setup and after
    # completion so a morning reconnect never needs a new simulator or a model.
    with ThreadingHTTPServer(("127.0.0.1", port), Viewer) as site:
        from threading import Thread
        site.root = init_gallery(base)
        Thread(target=site.serve_forever, daemon=True).start()
        delay = 60
        while True:
            now = time.time()
            hours = float(os.environ["HOURS"])
            deadline = now + hours * 3600 if hours else None
            state = dict(status="checking", started=now, deadline=deadline, updated=now, reason="", pair="",
                         limit=int(os.environ["PAIRS"]), completed=0, best=None, lesson="서버 준비 중")
            manifest = site.root / "gallery.json"
            def publish():
                write(manifest, dict(read(manifest), rsi=state, updated=time.time()))
                write(base / "rsi/status.json", state)
            publish()
            print(f"Viewer http://127.0.0.1:{port}/", flush=True)
            child = subprocess.Popen(["bash", "neckline/start.sh", "rsi"], start_new_session=True, env=dict(
                os.environ, NECKLINE_SUPERVISED="1", NECKLINE_DEADLINE=str(deadline or ""),
                GIT_TERMINAL_PROMPT="0", HF_HUB_DISABLE_PROGRESS_BARS="1"))
            while child.poll() is None:
                try:
                    child.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    if (base / "STOP").exists() or (deadline is not None and time.time() >= deadline):
                        if read(manifest)["rsi"]["started"] == now:
                            # Only setup uses this group. During RSI the scheduler
                            # cancels its workers and the container it owns itself.
                            try:
                                os.killpg(child.pid, signal.SIGTERM)
                                time.sleep(2)
                                os.killpg(child.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
            if child.returncode:
                current = read(manifest)["rsi"]
                if current.get("status") in ("checking", "running", "analyzing"):
                    state = dict(current, status="error", reason="setup_error", lesson="", updated=time.time())
                    if (deadline is not None and time.time() >= deadline):
                        state.update(status="finished", reason="time_limit")
                    if (base / "STOP").exists():
                        state.update(status="stopped", reason="stop_requested")
                    publish()
            current = read(manifest)["rsi"]
            if (deadline is not None or child.returncode <= 0 or
                    current["reason"] in ("interrupted", "stop_requested") or (base / "STOP").exists()):
                break
            # Continuous runs retry only after the child has exited. Recheck
            # locks, source hashes, free space and model access before resuming.
            state = dict(current, status="retrying", updated=time.time(), retry_at=time.time()+delay)
            publish()
            print("Retry after", delay, "seconds:", state["reason"], flush=True)
            while time.time() < state["retry_at"] and not (base / "STOP").exists():
                time.sleep(2)
            if (base / "STOP").exists():
                state.update(status="stopped", reason="stop_requested", updated=time.time())
                publish()
                break
            delay = min(1800, delay * 2)
        print("Campaign exited", child.returncode, "Viewer remains available for 24h.", flush=True)
        until = time.monotonic() + 86400
        while time.monotonic() < until and not (base / "CLOSE_VIEWER").exists():
            time.sleep(2)
        site.shutdown()


def launch(base, port):
    (base / "rsi").mkdir(mode=0o700, exist_ok=True)
    with (base / "night.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with (base / "start.lock").open("a") as busy:
                fcntl.flock(busy, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Setup, experiment or viewer active. Check status. After exit use start.sh close.")
        (base / "CLOSE_VIEWER").unlink(missing_ok=True)
        log = base / "rsi" / f"night-{time.time_ns()}.log"
        with log.open("xb") as output:
            proc = subprocess.Popen([sys.executable, "-u", "-m", "neckline.overnight", "--supervise"],
                                    stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                                    pass_fds=(lock.fileno(),), start_new_session=True)
        (base / "night.path").write_text(str(log))
    time.sleep(.5)
    if proc.poll() is not None:
        raise SystemExit(f"Supervisor exited. Inspect {log}")
    print(f"Supervisor {proc.pid} / http://127.0.0.1:{port}/ / {log}")
    print("Setup started. Check 'bash neckline/start.sh status' for model and simulator readiness.")


if __name__ == "__main__":
    base, port = Path(os.environ["BASE"]), int(os.environ["PORT"])
    if sys.argv[1:] == ["--supervise"]:
        supervise(base, port)
    else:
        launch(base, port)
