"""Offline 18207 elbow response study, separate from wrist training.

Run only on closed, replay-verified public wrist continuations. Each window
contains 80 actual actions. Its endpoints are robust four-frame medians at
5 Hz. Input to the response estimate is observed axial jaw travel in mm.
It estimates conditional hem travel for progressing examples only. It is
neither a success probability nor a policy for commanding a draw.
"""
import numpy as np

from . import advance_time, policy, wrist_recheck
from .upper_entry import _bands


SIDES = ("left", "right")
PARENTS = ("dev18207_c48139b8bb64", "dev18207_6dcac51ade0b")


def measure(obs, arms):
    """Use cuff_window._arms from the public capture reset for both sides."""
    if not arms or not np.all(obs["gripper_close_command"] == 1):
        raise ValueError("Missing arm reference or open grip")
    views = []
    for cam in (1, 2, 3, 4):
        blue, yellow, _ = policy.colors(obs, cam)
        views.append((policy.cloud(obs, cam, blue, 2), policy.cloud(obs, cam, yellow)))
    rows = []
    for i, (tip, basis, length, wrist) in enumerate(arms):
        jaw = policy.world(obs["grasp_pose_base"][i, :3], obs["base_pose_world"][i])
        band = _bands(views, tip, basis, jaw, length, wrist)
        # Both relative depths independently require two calibrated views.
        rim, blue = band["rim"], band["blue"]
        if not band["grip"] or rim is None or blue is None:
            return np.full((2, 5), np.nan)
        rows.append([rim-length, blue-length, *((jaw-tip) @ basis)])
    return np.asarray(rows, dtype=float)*1000


def supported(state, start=False):
    """Use the fresh wrist proof only at the first elbow dispatch."""
    if start:
        return wrist_recheck.supported_start(state)
    dressing = state.get("dressing") or {}
    cuff = dressing.get("cuff_search") or {}
    fresh = [k for k in advance_time.MILESTONES if advance_time._fresh(dressing, k)]
    return advance_time._support(state, dressing, cuff, fresh)


def classify(rows, support):
    """Classify one four-second window. Include endpoints, omit partial windows."""
    rows = np.asarray(rows, dtype=float)
    if rows.shape != (21, 2, 5):
        raise ValueError("Expected two sides at 5 Hz, inclusive")
    if not support or not np.isfinite(rows).all():
        return dict(status="unresolved")
    first, last = rows[:4], rows[-4:]
    if max(np.ptp(endpoint[:, :, 0], axis=0).max() for endpoint in (first, last)) > 20:
        return dict(status="unstable")
    base = np.median(first, axis=0)
    delta = np.median(last, axis=0)-base
    hem, blue, _, axial, _ = delta.T
    # Protect both arms. Reject fold swaps and transient post-baseline regressions.
    if (rows[3:, :, 0]-base[:, 0]).min() < -10 or blue.min() < -10:
        return dict(status="regression")
    travel = np.linalg.norm(delta[:, 2:], axis=1)
    stall = (travel >= 6) & (abs(hem) < 4)
    gained = ((hem >= 15) & (blue >= 4) & (axial >= 6)
              & ((last[:, :, 0]-base[:, 0]).min(axis=0) >= 10))
    status = "progress" if gained.any() else "stall" if stall.any() else "other"
    return dict(status=status, gain=gained.tolist(), stalled=stall.tolist(),
                hem_mm=hem.tolist(), blue_mm=blue.tolist(), axial_mm=axial.tolist())


def windows(parent, run, start, rows, decisions, support):
    """Disjoint action intervals. Shared boundary frames inherit one parent split."""
    if parent not in PARENTS:
        raise ValueError("Unknown calibration parent")
    steps = np.asarray(decisions)
    flags = np.asarray(support)
    if (steps.ndim != 1 or not steps.size or steps[0] != start or not np.all(np.diff(steps) > 0)
            or flags.shape != steps.shape or flags.dtype != bool or not flags[0]
            or steps[-1] != start+4*(len(rows)-1)):
        raise ValueError("Missing verified support stream")
    for i in range(0, len(rows)-20, 20):
        k = start+4*i
        # Also check the decision active at the beginning of the window.
        begin = steps.searchsorted(k, side="right")-1
        end = steps.searchsorted(k+80, side="right")
        valid = flags[begin:end].all() and end-begin >= 2
        yield dict(parent=parent, run=run, first=k, end=k+80,
                   **classify(rows[i:i+21], valid))


def fit(records):
    """Fit one median response per arm, balancing the two parent trajectories.

    Evaluate each source parent using only the other parent. A single example
    cannot establish repeatability. Related continuations never cross folds.
    """
    result = {}
    seen = set()
    for r in records:
        key = r["run"], r["first"]
        if key in seen or r["parent"] not in PARENTS:
            raise ValueError("Repeated interval or ineligible parent")
        seen.add(key)
    for i, side in enumerate(SIDES):
        groups = {}
        for parent in PARENTS:
            pairs = [(r["axial_mm"][i], r["hem_mm"][i]) for r in records
                     if r["parent"] == parent and r["status"] == "progress" and r["gain"][i]]
            groups[parent] = np.asarray(pairs, dtype=float).reshape(-1, 2)
        counts = [len(x) for x in groups.values()]
        result[side] = dict(counts=counts, eligible=False)
        if min(counts) < 2:
            continue
        slopes = [float(np.median(x[:, 1]/x[:, 0])) for x in groups.values()]
        errors = [float(np.mean(abs(x[:, 1]-k*x[:, 0])))
                  for x, k in zip(groups.values(), reversed(slopes))]
        result[side].update(eligible=True, ratio=float(np.median(slopes)), held_parent_mae_mm=errors)
    return result
