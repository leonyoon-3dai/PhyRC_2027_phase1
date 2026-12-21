"""Closed-run CP3 credit and immutable action prefixes for later experiments.

No scorer runs during control. load_prefix returns only public poses and actions.
An award at observation t follows exactly t actions, never t+1.
"""
from __future__ import annotations

import os
import re

import h5py
import numpy as np

from .results import LANES, pair_name, read, sha

POINTS = {"first_sleeve": 5, "second_sleeve": 5, "opposite_shoulder": 5,
          "left_upper_arm": 5, "right_upper_arm": 5, "neck": 10, "front_orientation": 10}
TOTAL = sum(POINTS.values())
STAGES = ("opposite", "neck", "shoulders", "front")
POSES = {"base_pose_world": ("float32", (2, 7)), "grasp_pose_base": ("float32", (2, 7)),
         "gripper_close_command": ("bool", (2, 1))}
ROOT = 3692


def validate_parent(parent):
    if (not isinstance(parent, dict) or set(parent) != {"pair", "lane", "step", "sha256"}
            or parent["lane"] not in tuple(LANES) or type(parent["step"]) is not int
            or not ROOT <= parent["step"] <= 20000
            or not re.fullmatch("[a-f0-9]{64}", parent["sha256"])):
        raise ValueError("Invalid action prefix")
    pair_name(parent["pair"])


def validate_objective(obj):
    if (not isinstance(obj, dict) or set(obj) != {"stage", "side"} or obj["stage"] not in STAGES
            or obj["side"] not in ("left", "right", "both")
            or (obj["stage"] == "opposite" and obj["side"] == "both")
            or (obj["stage"] in ("neck", "front") and obj["side"] != "both")):
        raise ValueError("Unknown continuation target")


def objective(items, first_arm, attempts=0):
    """Prefer the next missing milestone. Try shoulder seating after two stalled pairs."""
    other = {"left": "right", "right": "left"}[first_arm]
    missing = {side for side in ("left", "right") if side + "_upper_arm" not in items}
    if "opposite_shoulder" not in items:
        missing.add(other)
    need_second, need_neck = "second_sleeve" not in items, "neck" not in items
    if missing and (attempts % 3 == 2 or not (need_second or need_neck)):
        return dict(stage="shoulders", side=next(iter(missing)) if len(missing) == 1 else "both")
    if need_second:
        return dict(stage="opposite", side=other)
    if need_neck:
        return dict(stage="neck", side="both")
    if "front_orientation" not in items:
        return dict(stage="front", side="both")
    return None


def _fields(diag, step):
    """Reconcile each latched award and its time against the official breakdown."""
    awards = {}
    for a in diag["awards"]:
        key = a["item"]
        if (key in awards or key not in (*POINTS, "pickup") or a["points"] != POINTS.get(key, 5)
                or type(a["step"]) is not int or not 0 <= a["step"] <= step):
            raise ValueError("Invalid or repeated milestone")
        awards[key] = a["step"]
    expected = {k: value if k in awards else 0 for k, value in dict(POINTS, pickup=5).items()}
    if (diag.get("valid") is not True or diag["steps"] != step or diag["breakdown"] != expected
            or diag["raw_points"] != sum(expected.values())):
        raise ValueError("CP3 item total mismatch")
    arm = diag["first_arm"]
    if (("first_sleeve" in awards and arm not in ("left", "right"))
            or ("first_sleeve" not in awards and (arm is not None or "second_sleeve" in awards
                                                   or "opposite_shoulder" in awards))
            or ("front_orientation" in awards and "neck" not in awards)):
        raise ValueError("Unexpected CP3 milestone order")
    return {k: awards[k] for k in POINTS if k in awards}


def _source(base, parent):
    validate_parent(parent)
    lane = base / "runs" / parent["pair"] / parent["lane"]
    if lane.resolve() != lane:
        raise ValueError("Linked parent directory")
    r = read(lane / "result.json")
    path = lane / "prefix.npz"
    if (r.get("verified") is not True or r.get("prefix") != parent or r.get("retained") is not True
            or path.is_symlink() or sha(path) != parent["sha256"]
            or sha(lane / "diagnostic.json") != r["diagnostic_sha256"]
            or sha(lane.parent / "plan.json") != r["plan_sha256"]):
        raise ValueError("Parent provenance mismatch")
    if read(lane.parent / "plan.json")["lanes"][lane.name] != r["strategy"]:
        raise ValueError("Changed parent strategy")
    diag = read(lane / "diagnostic.json")
    items = _fields(diag, r["step"])
    if ("first_sleeve" not in items or sorted(items) != sorted(r["items"]) or diag["first_arm"] != r["first_arm"]
            or max(ROOT, max(items.values())) != parent["step"]
            or sum(POINTS[k] for k in items) != r["dressing_points"]):
        raise ValueError("Wrong parent award or handoff step")
    return path, r


def _check(data, step):
    if set(data) != {*POSES, "actions"}:
        raise ValueError("Unexpected prefix fields")
    for key, (dtype, shape) in dict(POSES, actions=("float32", (2, 9))).items():
        a = data[key]
        if (a.shape != (step + (key != "actions"), *shape) or a.dtype != dtype
                or not np.isfinite(a).all() or (key == "actions" and np.any(abs(a) > 1))):
            raise ValueError(f"Invalid prefix field {key}")
    return data


def load_prefix(base, parent):
    """No scores, original imagery, hidden state, or legal actions beyond the handoff."""
    validate_parent(parent)
    lane = base / "runs" / parent["pair"] / parent["lane"]
    path = lane / "prefix.npz"
    if lane.resolve() != lane or path.is_symlink() or sha(path) != parent["sha256"]:
        raise ValueError("Parent prefix mismatch")
    with np.load(path, allow_pickle=False) as f:
        return _check({key: f[key] for key in f.files}, parent["step"])


def annotate(folder, result, diag, trace_path, launch):
    """Run after worker.verify has reconciled the trace and recomputed CP3."""
    if result["verified"] is not True:
        raise ValueError("Only verified trials can establish a branch")
    n = result["step"]
    parent = (launch.get("rsi") or {}).get("parent")
    if n == 0 and diag["valid"] is False and not diag["awards"]:
        result.update(first_arm=None, items=[], added_items=[], dressing_points=0, added_points=0,
                      retained=False, branch_at=parent["step"] if parent else None)
        return
    awards = _fields(diag, n)
    retained = True
    if parent:
        _, prior = _source(folder.parents[2], parent)
        at = parent["step"]
        before = {k for k, t in awards.items() if t <= at}
        retained = (n >= at and before == set(prior["items"])
                    and diag["first_arm"] == prior["first_arm"])
    else:
        at = result.get("pull_at")
    added = [k for k, t in awards.items() if retained and at is not None and t > at]
    result.update(first_arm=diag["first_arm"], items=list(awards), added_items=added,
                  dressing_points=sum(POINTS[k] for k in awards),
                  added_points=sum(POINTS[k] for k in added), retained=retained, branch_at=at)
    # A successful lane is a seed even when its peer could not be compared.
    # Earlier milestones are never labelled as gains from the new intervention.
    if (not retained or "first_sleeve" not in awards or n < ROOT
            or (parent and not added) or not launch.get("rsi")):
        return
    cut = max(ROOT, max(awards.values()))
    with h5py.File(trace_path, "r") as trace:
        data = {k: trace[k][:cut+1] for k in POSES}
        data["actions"] = trace["actions"][:cut]
    path = folder / "prefix.npz"
    tmp = folder / ".prefix.tmp"
    with tmp.open("xb") as fp:
        np.savez_compressed(fp, **_check(data, cut))
    os.replace(tmp, path)
    result["prefix"] = dict(pair=folder.parent.name, lane=folder.name, step=cut, sha256=sha(path))


def candidate(base, parent):
    """Trusted offline selection. Keep scores in the scheduler only."""
    _, result = _source(base, parent)
    return dict(pair=parent["pair"], lane=parent["lane"], points=result["dressing_points"],
                setting=result["strategy"], items=result["items"], first_arm=result["first_arm"],
                parent=parent)
