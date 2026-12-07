"""Authenticated display relay and immutable owner visual observations."""
import asyncio
from collections import deque
from datetime import datetime, timezone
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
from participant.ops.atlas_media import replay, replay_cache_prefix
from participant.ops import atlas_visual_feedback as visual_feedback
from participant.ops import atlas_draw_counts as draw_counts
from participant.observatory.host_metrics import snapshot as host_snapshot
from participant.observatory.control_context import ConversationFeed, lane_context, read as read_context

OUT = ROOT / "output"
UI = Path(__file__).resolve().parent
ARCHIVE = ROOT / "docs/gallery/pilot45"
KEY = None
DATA = {"sampled_at": None, "gpu": None, "host": None, "lanes": {}}
WINDOW = {}
RUNS = {}
ACTIVITY_CLOCKS = {}
CONVERSATION = ConversationFeed()
REPLAY_LOCK = asyncio.Lock()
REPLAY_JOBS = {}


def activity_clocks(state):
    """Prefer the worker's phase start, and track phases for workers already running."""
    now = datetime.now(timezone.utc).isoformat()
    contexts = state.get('control_context', {}).get('lanes', {})
    for lane in state.get('lanes', []):
        side, run = lane.get('lane'), lane.get('run_id')
        activity = lane.get('activity') or lane.get('status')
        if not side or not run or not activity:
            continue
        phase = 'replaying_prefix' if activity.startswith('원본 행동 재생 ') else activity
        motion_label = contexts.get(side, {}).get('status_label') if phase == 'executing_action' else None
        key = run, phase, motion_label
        prior_key, prior_since = ACTIVITY_CLOCKS.get(side, (None, None))
        if motion_label and prior_key and prior_key[:2] == key[:2]:
            since = prior_since if prior_key == key else now
        else:
            since = lane.get('activity_since') or (prior_since if prior_key == key else lane.get('updated_at')) or now
        lane['activity_since'] = since
        ACTIVITY_CLOCKS[side] = key, since
    state['activity_sampled_at'] = now
    return state


def control_context(state):
    approval = read_context(OUT/'atlas/defer-launch',{})
    lanes = {lane['lane']: lane_context(OUT,lane,approval) for lane in state.get('lanes', []) if lane.get('lane') in ('left','right')}
    return dict(goal=next((row['goal'] for row in lanes.values() if row.get('goal')), None),
                lanes=lanes, conversation=CONVERSATION.current())


def restore_hold_active():
    hold = read_context(OUT / 'atlas/defer-launch', {})
    return hold.get('reason') == 'clean_restore_waiting_for_owner'


async def sample(app):
    metrics = OUT / "atlas-performance"
    db = None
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
        if now - last_save >= 30 and not restore_hold_active():
            if db is None:
                metrics.mkdir(parents=True, exist_ok=True)
                db = sqlite3.connect(metrics / "samples.sqlite3")
                db.execute("CREATE TABLE IF NOT EXISTS samples (utc INTEGER PRIMARY KEY, gpu INTEGER, vram_mib INTEGER, lanes TEXT)")
                db.execute("CREATE TABLE IF NOT EXISTS host_samples (utc INTEGER PRIMARY KEY, host TEXT NOT NULL)")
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


async def replay_file(run, step, *, balanced=False):
    prefix = replay_cache_prefix(run, balanced=balanced)
    path = OUT / 'atlas-replay' / run / f'{prefix}{step}.mp4'
    if path.is_file():
        return path
    key = run, step, prefix
    async def render():
        try:
            async with REPLAY_LOCK:
                return await asyncio.to_thread(replay, OUT, run, step, balanced=balanced)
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
    if not KEY or not hmac.compare_digest(request.headers.get("X-PhyRC-Origin-Key", ""), KEY):
        raise web.HTTPNotFound()
    route = request.path
    hdr = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    if route in ("/gallery", "/gallery/"):
        raise web.HTTPFound("https://phyrc-dressing-observatory.jovial-hero-3705.chatgpt.site/gallery/")
    if route == "/live/state.json":
        try:
            state = await asyncio.to_thread(draw_counts.live_state, OUT)
        except FileNotFoundError:
            raise web.HTTPNotFound() from None
        state['control_context'] = await asyncio.to_thread(control_context, state)
        return web.json_response(activity_clocks(state), headers=hdr)
    if route == "/live/performance.json":
        return web.json_response(DATA, headers=hdr)
    if route in ("/", "/index.html", "/mobile.html", "/closeout-20261202.html", "/app.js", "/groups.js", "/style.css", "/visual-feedback.js", "/visual-feedback.css"):
        path = UI / (route[1:] or "index.html")
    elif re.fullmatch(r"/live/(left|right)\.(jpg|mp4)", route):
        path = OUT / "atlas-live" / Path(route).name
    elif match := re.fullmatch(r"/live/frames/(atlas-demo[0-9]{4,}-a[0-9]{2,})/(original|prefix|suffix)/(0|[1-9][0-9]{0,5})\.jpg", route):
        try:
            path = visual_feedback.frame_path(OUT, match[1], int(match[3]), match[2])
        except (ValueError, FileNotFoundError):
            raise web.HTTPNotFound() from None
    elif re.fullmatch(r"/live/runs/atlas-demo[0-9]{4,}-a[0-9]{2,}\.(mp4|gif)", route):
        path = OUT / "atlas-live/runs" / Path(route).name
    elif match := re.fullmatch(r"/live/replay/(atlas-demo[0-9]{4,}-a[0-9]{2,})/(0|[1-9][0-9]{0,5})\.mp4", route):
        path = await replay_file(match[1], int(match[2]), balanced=request.query.get('layout') == 'balanced')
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


async def save_observation(request):
    if not KEY or not hmac.compare_digest(request.headers.get("X-PhyRC-Origin-Key", ""), KEY):
        raise web.HTTPNotFound()
    if request.headers.get("X-PhyRC-Request-Kind") != "visual-feedback":
        raise web.HTTPForbidden()
    if restore_hold_active():
        raise web.HTTPServiceUnavailable(headers={'Retry-After': '15'})
    if request.content_type != "application/json":
        raise web.HTTPUnsupportedMediaType()
    try:
        value = await request.json()
    except (UnicodeError, ValueError):
        raise web.HTTPBadRequest() from None
    fields = {"run_id", "step", "phase", "side", "observation", "expected_frame_sha256"}
    if (not isinstance(value, dict) or set(value) != fields or type(value["step"]) is not int
            or not 0 <= value["step"] <= 999999 or value["phase"] not in ("original", "prefix", "suffix")
            or value["side"] not in ("left_wrist", "right_wrist", "both", "unspecified")
            or not isinstance(value["run_id"], str) or not isinstance(value["observation"], str)
            or not isinstance(value["expected_frame_sha256"], str)
            or not re.fullmatch("[0-9a-f]{64}", value["expected_frame_sha256"])):
        raise web.HTTPBadRequest()
    if not value["observation"].strip() or len(value["observation"]) > 2000:
        raise web.HTTPBadRequest()
    try:
        result = await asyncio.to_thread(visual_feedback.record, OUT, **value)
    except visual_feedback.FrameMismatch:
        raise web.HTTPConflict() from None
    except FileNotFoundError:
        raise web.HTTPNotFound() from None
    except (ValueError, TypeError):
        raise web.HTTPBadRequest() from None
    keys = ("id", "run_id", "step", "phase", "frame_sha256")
    return web.json_response({k:result[k] for k in keys}, status=201, headers={"Cache-Control":"private, no-store"})


app = web.Application(client_max_size=16384)
app.cleanup_ctx.append(lifecycle)
app.router.add_post("/api/visual-feedback", save_observation)
app.router.add_get("/{path:.*}", get)
if __name__ == "__main__":
    KEY = (Path.home() / ".config/phyrc/origin-key").read_text().strip()
    if len(KEY) < 32:
        raise ValueError("Create a random origin key first")
    web.run_app(app, host="127.0.0.1", port=8775, access_log=None)
