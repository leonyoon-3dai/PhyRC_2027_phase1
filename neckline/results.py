"""Create the gallery's allow-listed view of a paired run. No raw logs leave a lane."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import time

SITE = Path(__file__).parent / "site"
BASE = Path("/data/phyrc-neckline")
LANES = "AB"
CHECKPOINTS = ("pre_release_mm", "post_release_mm")


def pair_name(value):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}", value):
        raise ValueError("Use a new pair ID, e.g. n01")
    return value


def read(path, default=None):
    if not path.exists() and default is not None:
        return default
    if path.is_symlink():
        raise ValueError(f"Refuse symlink {path.name}")
    return json.loads(path.read_bytes())


def write(path, record):
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.write_text(json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    os.replace(temp, path)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def compare(lanes):
    """Adjudicate after both runs. Never send this result back to a controller."""
    if set(lanes) != set(LANES):
        return {"decision": "waiting"}
    a, b = (lanes[k] for k in LANES)
    if a.get("plan_sha256") != b.get("plan_sha256"):
        return {"decision": "unverified"}
    if a.get("parent") or b.get("parent"):
        from .lineage import POINTS
        if not a.get("parent") or a["parent"] != b.get("parent") or a["objective"] != b["objective"]:
            return {"decision": "unverified"}
        for r in (a, b):
            if r.get("verified") is not True:
                return {"decision": "incomplete"}
            if r.get("retained") is not True:
                return {"decision": "diverged"}
            if (r.get("branch_at") != r["parent"]["step"] or r.get("step", 0) <= r["branch_at"]
                    or r.get("status") != "done"):
                return {"decision": "incomplete"}
            if (not set(r["added_items"]) <= set(r["items"]) <= POINTS.keys()
                    or r["added_points"] != sum(POINTS[k] for k in set(r["added_items"]))
                    or r["dressing_points"] != sum(POINTS[k] for k in set(r["items"]))):
                return {"decision": "unverified"}
        if (a["first_arm"] != b["first_arm"] or
                set(a["items"])-set(a["added_items"]) != set(b["items"])-set(b["added_items"])):
            return {"decision": "diverged"}
        left, right = a["added_points"], b["added_points"]
        return {"decision": ("tie" if left else "no_gain") if left == right else
                            ("A" if left > right else "B")}
    for r in (a, b):
        if r.get("status") != "done" or r.get("verified") is not True:
            return {"decision": "incomplete"}
        if type(r.get("pull_at")) is not int or not r.get("pull_sets"):
            return {"decision": "unmeasured"}
        if r.get("before_sleeve") != 0:
            return {"decision": "prior"}
        if (type(r.get("advance_at")) is not int or r["advance_at"] < 3692 or
                r["pull_at"] < r["advance_at"] or
                r.get("new_first") not in (0, 5) or r.get("new_sleeve") not in (0, 5, 10)
                or r["new_first"] != min(5, r["new_sleeve"])):
            return {"decision": "unverified"}
    gaps = []
    for phase in CHECKPOINTS:
        for hand in ("left", "right"):
            for region in ("rim_mm", "blue_mm"):
                try:
                    x, y = (r[phase][hand][region] for r in (a, b))
                    if not all(type(v) in (float, int) and math.isfinite(v) for v in (x, y)):
                        raise ValueError()
                except (KeyError, TypeError, ValueError):
                    return {"decision": "unmeasured"}
                gaps.append(abs(x - y))
    gap = max(gaps)
    if gap > 30:
        decision = "mismatch"
    elif a["new_sleeve"] == b["new_sleeve"]:
        decision = "tie" if a["new_sleeve"] else "no_gain"
    else:
        decision = "A" if a["new_sleeve"] > b["new_sleeve"] else "B"
    return {"decision": decision, "max_delta_mm": round(gap, 2)}


def init_gallery(base):
    """Only serve an isolated copy, never the repo, simulation logs or HF cache."""
    target = base / "gallery"
    target.mkdir(exist_ok=True)
    for asset in ("index.html", "gallery.css", "gallery.js", "reference.jpg"):
        shutil.copyfile(SITE / asset, target / asset)
    if not (target / "gallery.json").exists():
        write(target / "gallery.json", {"live": True, "pairs": []})
    return target


def safe_code(value):
    return value if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", value) else ""


def snapshot(folder, target, state, *, final=False, reviewed=False):
    """Copy closed MP4s once. Live previews are never promoted to the public site."""
    pair = pair_name(folder.name)
    out = target / "media" / pair
    out.mkdir(parents=True, exist_ok=True)
    row = {"id": pair, "started": state["started"], "mode": state["mode"],
           "lanes": {}, "decision": "waiting"}
    if state.get("finished"):
        row["finished"] = state["finished"]
    if (folder / "plan.json").exists():
        plan = read(folder / "plan.json")
        row["plan"] = {"lanes": {k: {x: plan["lanes"][k][x] for x in ("angle", "offset", "lift")}
                                 for k in LANES}}
        if plan.get("parent"):
            row["plan"]["parent"] = {k: plan["parent"][k] for k in ("pair", "lane", "step")}
            row["plan"]["objective"] = {k: plan["objective"][k] for k in ("stage", "side")}
        if not reviewed:
            row["plan"].update(hypothesis=plan["hypothesis"], lesson=plan["lesson"])
    finished = {}
    for label in LANES:
        lane = folder / label
        progress = read(lane / "progress.json", {})
        lifecycle = state["lanes"][label]
        result = read(lane / "result.json", {}) if lifecycle == "closed" else {}
        if result:
            finished[label] = result
        data = {**progress, **result}
        status = result.get("status", "error") if lifecycle == "closed" else lifecycle
        view = {"status": status, "stage": safe_code(data.get("stage")),
                "reason": safe_code(data.get("reason")), "step": int(data.get("step") or 0)}
        if not reviewed and (lane / "max.json").is_file():
            live = read(lane / "max.json")
            view["max"] = {k: live[k] for k in ("phase", "action", "count", "note")}
        if state.get(f"start_{label}"):
            view["started"] = state[f"start_{label}"]
        if status == "running" and time.time() - (progress.get("updated") or state["started"]) > 600:
            view["stale"] = True
        if not reviewed and (lane / "preview.jpg").is_file():
            preview = out / f"{label}.jpg"
            if not preview.exists() or preview.stat().st_mtime_ns != (lane / "preview.jpg").stat().st_mtime_ns:
                tmp = preview.with_suffix(".tmp")
                shutil.copy2(lane / "preview.jpg", tmp)
                os.replace(tmp, preview)
            view["preview"] = preview.relative_to(target).as_posix()
        if result.get("verified") is True:
            for key in ("new_first", "new_sleeve", "advance_at", "pull_at", "pull_sets", "before_sleeve"):
                if type(result.get(key)) in (int, float):
                    view[key] = result[key]
            if "items" in result:
                from .lineage import POINTS
                if type(result.get("cp3_success")) is bool:
                    view["cp3_success"] = result["cp3_success"]
                for key in ("dressing_points", "added_points", "branch_at", "retained", "first_arm"):
                    view[key] = result[key]
                for key in ("items", "added_items"):
                    view[key] = [item for item in result[key] if item in POINTS]
            video = lane / "video.mp4"
            dest = out / f"{label}.mp4"
            if video.is_symlink() or not video.is_file():
                raise ValueError(f"{label}: expected a verified video")
            if reviewed or not dest.exists():
                temp = dest.with_suffix(".tmp")
                shutil.copyfile(video, temp)
                if sha(temp) != result.get("video_sha256"):
                    temp.unlink()
                    raise ValueError(f"{label}: video digest mismatch")
                os.replace(temp, dest)
            view["video"] = dest.relative_to(target).as_posix()
        row["lanes"][label] = view
    if final:
        row.update(compare(finished) if len(finished) == 2 else {"decision": "incomplete"})
    return row


def update(target, row, *, live=True):
    manifest = target / "gallery.json"
    doc = read(manifest)
    if not live and any(p["id"] == row["id"] for p in doc["pairs"]):
        raise ValueError("Pair already published")
    doc["pairs"] = sorted([p for p in doc["pairs"] if p["id"] != row["id"]] + [row],
                          key=lambda p: p["started"])
    doc.update(live=live, updated=time.time())
    write(manifest, doc)


def export(base, name):
    folder = base / "runs" / pair_name(name)
    state = read(folder / "pair.json")
    if state.get("finished") is None or any(v != "closed" for v in state["lanes"].values()):
        raise ValueError("Review both closed lanes first")
    destination = SITE / "media" / name
    if destination.exists():
        raise FileExistsError(destination)
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp)
        row = snapshot(folder, target, state, final=True, reviewed=True)
        if any("video" not in lane for lane in row["lanes"].values()):
            raise ValueError("Two verified videos required")
        destination.parent.mkdir(exist_ok=True)
        shutil.copytree(target / "media" / name, destination)
        update(SITE, row, live=False)
    print("Staged locally for review. No push performed.", destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stage one reviewed pair for the repository gallery")
    parser.add_argument("--base", type=Path, default=BASE)
    parser.add_argument("--reviewed-pair", required=True, type=pair_name)
    args = parser.parse_args()
    export(args.base.resolve(), args.reviewed_pair)
