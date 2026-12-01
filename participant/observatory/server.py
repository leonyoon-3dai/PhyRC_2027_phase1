"""Read-only, authenticated relay of the display surface. Run from the repository."""
import asyncio
from collections import deque
import hmac
import json
from pathlib import Path
import re
import time
import sqlite3
import subprocess
import sys

from aiohttp import web

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from participant.ops.atlas_media import replay
from participant.observatory.host_metrics import snapshot as host_snapshot

OUT = ROOT / "output"
UI = Path(__file__).resolve().parent
ARCHIVE = ROOT / "docs/gallery/pilot45"
KEY = (Path.home() / ".config/phyrc/origin-key").read_text().strip()
if len(KEY) < 32:
    raise ValueError("Create a random origin key first")
DATA = {"sampled_at": None, "gpu": None, "host": None, "lanes": {}}
WINDOW = {}
RUNS = {}
REPLAY_LOCK = asyncio.Lock()
REPLAY_JOBS = {}


async def sample(app):
    metrics = OUT / "atlas-performance"
    metrics.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(metrics / "samples.sqlite3")
    db.execute("CREATE TABLE IF NOT EXISTS samples (utc INTEGER PRIMARY KEY, gpu INTEGER, vram_mib INTEGER, lanes TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS host_samples (utc INTEGER PRIMARY KEY, host TEXT NOT NULL)")
    last_save = 0
    previous_cpu = None
    while True:
        now = time.time()
        try:
            state = json.loads((OUT / "atlas-live/state.json").read_text())
        except (OSError, ValueError):
            state = {}
        lanes = {}
        for lane in state.get("lanes", []):
            rid, step = lane.get("run_id"), lane.get("step")
            if not rid or not isinstance(step, int):
                continue
            side = lane["lane"]
            if RUNS.get(side) != rid:
                WINDOW[side] = deque()
                RUNS[side] = rid
            points = WINDOW[side]
            points.append((now, step))
            while len(points) > 1 and points[1][0] < now - 300:
                points.popleft()
            duration = now - points[0][0]
            lanes[side] = {"run_id": rid, "rate": round((step - points[0][1]) * 60 / duration, 2)
                           if duration >= 30 and lane.get("started_at") else None,
                           "window_s": round(duration)}
        gpu = None
        try:
            p = await asyncio.create_subprocess_exec(
                "nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits", stdout=asyncio.subprocess.PIPE)
            stdout, _ = await asyncio.wait_for(p.communicate(), 8)
            if p.returncode == 0:
                name, busy, used, total = stdout.decode().splitlines()[0].split(", ")
                gpu = dict(name=name, utilization=int(busy), used_mib=int(used), total_mib=int(total))
        except (OSError, ValueError, asyncio.TimeoutError, IndexError):
            pass
        host, previous_cpu = await asyncio.to_thread(host_snapshot, ROOT, previous_cpu)
        DATA.update(sampled_at=now, gpu=gpu, host=host, lanes=lanes)
        if now - last_save >= 30:
            with db:
                db.execute("INSERT OR REPLACE INTO samples VALUES (?,?,?,?)",
                           (int(now), gpu and gpu["utilization"], gpu and gpu["used_mib"], json.dumps(lanes)))
                db.execute("INSERT OR REPLACE INTO host_samples (utc,host) VALUES (?,?)",
                           (int(now), json.dumps(host, allow_nan=False)))
            last_save = now
        await asyncio.sleep(5)


async def lifecycle(app):
    task = asyncio.create_task(sample(app))
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


async def replay_file(run, step):
    path = OUT / 'atlas-replay' / run / f'{step}.mp4'
    if path.is_file():
        return path
    key = run, step
    async def render():
        try:
            async with REPLAY_LOCK:
                return await asyncio.to_thread(replay, OUT, run, step)
        except KeyError:
            raise web.HTTPNotFound() from None
        except (OSError, ValueError, subprocess.SubprocessError):
            raise web.HTTPServiceUnavailable(headers={'Retry-After': '2'}) from None
        finally:
            REPLAY_JOBS.pop(key, None)
    if key not in REPLAY_JOBS:
        if len(REPLAY_JOBS) >= 4:
            raise web.HTTPServiceUnavailable(headers={'Retry-After': '2'})
        REPLAY_JOBS[key] = asyncio.create_task(render())
    return await asyncio.shield(REPLAY_JOBS[key])


async def get(request):
    if not hmac.compare_digest(request.headers.get("X-PhyRC-Origin-Key", ""), KEY):
        raise web.HTTPNotFound()
    route = request.path
    hdr = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    if route in ("/gallery", "/gallery/"):
        raise web.HTTPFound("https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/")
    if route == "/live/performance.json":
        return web.json_response(DATA, headers=hdr)
    if route in ("/", "/index.html", "/mobile.html", "/app.js", "/groups.js", "/style.css"):
        path = UI / (route[1:] or "index.html")
    elif re.fullmatch(r"/live/(state\.json|(left|right)\.(jpg|mp4))", route):
        path = OUT / "atlas-live" / Path(route).name
    elif re.fullmatch(r"/live/runs/atlas-demo[0-9]{4,}-a[0-9]{2,}\.(mp4|gif)", route):
        path = OUT / "atlas-live/runs" / Path(route).name
    elif match := re.fullmatch(r"/live/replay/(atlas-demo[0-9]{4,}-a[0-9]{2,})/(0|[1-9][0-9]{0,5})\.mp4", route):
        path = await replay_file(match[1], int(match[2]))
    elif re.fullmatch(r"/pilot45-media/[1-9][0-9]?\.(mp4|gif|json)", route):
        path = OUT / "pilot45-media" / Path(route).name
    elif route in ("/pilot45", "/pilot45/"):
        path = ARCHIVE / "index.html"
    elif re.fullmatch(r"/pilot45/[\w.-]+\.(html|js|json|css)", route):
        path = ARCHIVE / Path(route).name
    else:
        raise web.HTTPNotFound()
    if not path.is_file() or path.is_symlink():
        raise web.HTTPNotFound()
    return web.FileResponse(path, headers=hdr)


app = web.Application()
app.cleanup_ctx.append(lifecycle)
app.router.add_get("/{path:.*}", get)
if __name__ == "__main__":
    web.run_app(app, host="127.0.0.1", port=8775, access_log=None)
