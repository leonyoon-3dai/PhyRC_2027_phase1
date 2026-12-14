"""Offline V9 inspection of the yellow hem in public 20 Hz RGB-D observations.

Measures projected gaps, in millimetres. Only for a stationary presentation
after the half turn. This cannot certify a swept path or wrist passage.
"""

import argparse
import itertools
import json
from collections import Counter
from pathlib import Path

import h5py
import numpy as np
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from participant.score_first import hands
from participant.score_first import policy as geo
from participant.score_first.check_zip import digest

CAMS = (4, 2, 3, 1)
KEYS = ("rgb", "depth", "depth_valid", "grasp_pose_base", "base_pose_world")
UP = np.array([0.0, 0.0, 1.0])
# Five adjacent 20 mm sections. Sign convention is tied to hands at reset.
CENTERS = np.arange(-140, 141, 20)
REGIONS = {"R1": 60, "center": 0, "R0": -60}
HZ = 20


def row(f, k):
    return {name: f[name][k] for name in KEYS}


def unit(v):
    norm = np.linalg.norm(v)
    if not np.isfinite(norm) or norm < 1e-6:
        raise ValueError("Invalid hand geometry")
    return v / norm


def split(points):
    """Require two separate returns. Retain weak cross-robot support as provisional."""
    if len(points) < 12:
        return None, "too_few"
    # x,y,z in mm, c = public camera index. Connected-component grouping in 3D.
    pts, rev = np.unique(np.rint(points[:, :3] / 4), axis=0, return_inverse=True)
    tree = cKDTree(pts * 4)
    n, lab = connected_components(tree.sparse_distance_matrix(tree, 17.0))
    ids = lab[rev.reshape(-1)]
    chunks = [points[ids == i] for i in range(n)]
    # Reject a third patch, even if it appears in only one view.
    chunks = [p for p in chunks if len(p) >= 2]
    if len(chunks) != 2:
        return None, "inseparable" if len(chunks) < 2 else "third_patch"
    cross = True
    for p in chunks:
        if np.ptp(p[:, 0]) < 12:
            return None, "short_patch"

        # Corresponding surfaces, not just any pair of yellow pixels.
        def agree(a, b):
            if min(len(a), len(b)) < 3:
                return False
            return min(sum(cKDTree(u).query(v)[0] < 12) for u, v in ((a, b), (b, a))) >= 3

        robots = [p[p[:, 3] % 2 == j, :3] for j in [0, 1]]
        if not agree(*robots):
            cross = False
            if not any(agree(p[p[:, 3] == j, :3], p[p[:, 3] == j + 2, :3]) for j in [1, 2]):
                return None, "missing_or_disagreeing_views"
    chunks.sort(key=lambda p: np.median(p[:, 1]))
    if chunks[1][:, 1].min() - chunks[0][:, 1].max() < 18:
        return None, "ambiguous_depth_order"
    return chunks, "pair" if cross else "same_robot"


def anchored(points, j):
    """Keep a single yellow component reaching both public grasp frames."""
    x, y, z = points[:, :3].T
    bound = (np.abs(y) < 195) & (np.abs(z - x * j[1, 2] / j[1, 0]) < 95) & (np.abs(x) < j[1, 0] + 40)
    p = points[bound]
    if not len(p):
        return p
    vox, rev = np.unique(np.rint(p[:, :3] / 4), axis=0, return_inverse=True)
    tree = cKDTree(vox * 4)
    _, lab = connected_components(tree.sparse_distance_matrix(tree, 17))
    both = set.intersection(*[set(lab[ids]) for ids in tree.query_ball_point(j, 35)])
    if len(both) != 1:
        return p[:0]
    return p[lab[rev.reshape(-1)] == both.pop()]


def project(o, c, w):
    """Inverse of the public camera transform. Optical depth, metres."""
    i = (c - 1) % 2
    for pose in [o["base_pose_world"][i]] + ([o["grasp_pose_base"][i]] if c < 3 else []):
        w = (w - pose[:3]) @ geo.rot(pose)
    T = geo.WRIST if c < 3 else geo.HEAD
    x, y, z = ((w - T[:, 3]) @ T[:, :3]).T
    u, v = np.rint(np.stack([x, y]) * geo.FOCAL / np.maximum(z, 0.001) + 127.5).astype(int)
    return u, v, z


def probe(o, axes_world, origin, parts):
    """Probe five x stations and nine points per station in the putative mouth.
    This screens for folds across its middle, not the full swept hand volume.
    """
    grid = []
    for a, b in parts:
        x = (a[:, 0].min() + a[:, 0].max() + b[:, 0].min() + b[:, 0].max()) / 4
        start = np.array([x, np.max(a[:, 1]), np.median(a[:, 2])])
        stop = np.array([x, np.min(b[:, 1]), np.median(b[:, 2])])
        grid.extend(start + (stop - start) * np.linspace(0.2, 0.8, 9)[:, None])
    world = (np.array(grid) * 0.001) @ axes_world.T + origin
    clear = np.zeros((2, len(world)), bool)
    hit = np.zeros(len(world), bool)
    for c in CAMS:
        u, v, z = project(o, c, world)
        ok = (u >= 1) & (u < 255) & (v >= 1) & (v < 255) & (z > 0.05) & (z < 3)
        i, j = np.indices((3, 3)).reshape(2, -1) - 1
        idx = (c, v[ok, None] + i, u[ok, None] + j, 0)
        d = o["depth"][idx]
        valid = o["depth_valid"][idx].astype(bool) & np.isfinite(d) & (d > 0.05) & (d < 3)
        clear[c % 2, ok] |= np.all(valid & (d > z[ok, None] + 0.008), axis=1)
        hit[ok] |= valid[:, 4] & (abs(d[:, 4] - z[ok]) < 0.006)
    return {
        "n": len(world),
        "free_one_or_more": int((~hit & clear.any(0)).sum()),
        "free_both": int((~hit & clear.all(0)).sum()),
        "surface": int(hit.sum()),
        "unresolved": int((~hit & ~clear.any(0)).sum()),
    }


def hand(o, c, limbs):
    d = o["depth"][c, ..., 0]
    valid = o["depth_valid"][c, ..., 0].astype(bool) & np.isfinite(d) & (d > 0.05) & (d < 3)
    r, g, b = o["rgb"][c].astype(np.int16).transpose(2, 0, 1)
    pts = geo.cloud(o, c, valid & (r > 165) & (r - g > 3) & (r - b > 1) & (r - b < 40))
    result = []
    for tip, _, elbow in limbs:
        a = unit(tip - elbow)
        x = unit(np.cross(a, UP))
        p = (pts - tip) @ np.stack((x, a, np.cross(x, a)), axis=1) * 1e3
        p = p[(abs(p[:, 0]) < 70) & (abs(p[:, 2]) < 75) & (p[:, 1] > -105) & (p[:, 1] < 40)]
        result.append(p)
    return result


def band_gap(p, q, theta):
    # first band is closer to person, second farther. Positive when first lies above.
    n = np.stack([-np.sin(theta), np.cos(theta)])
    pa = p[:, 1:3] @ n
    pb = q[:, 1:3] @ n
    return pa.min(axis=0) - pb.max(axis=0)


def profile(parts, ang):
    local = np.stack([band_gap(*pq, ang) for pq in parts])
    shared = band_gap(*[np.vstack(u) for u in zip(*parts)], ang)
    return local.min(axis=0), shared


def ribbon_continuity(parts):
    for a, b in itertools.pairwise(parts):
        for p, q in zip(a, b):
            if np.min(cKDTree(p[:, :3]).query(q[:, :3])[0]) > 14:
                return False
            if np.linalg.norm(np.median(p[:, 1:3], 0) - np.median(q[:, 1:3], 0)) > 55:
                return False
    return True


def region(o, axes_world, origin, sections, center, arm_angle):
    """Width of the common visible interval across five 20 mm sections."""
    observations = [sections[k] for k in range(center - 40, center + 41, 20)]
    parts = [pair for pair, _ in observations]
    if any(pair is None for pair in parts):
        return {"status": "incomplete", "sections": [reason for _, reason in observations]}
    if not ribbon_continuity(parts):
        return {"status": "discontinuous"}
    cross = all(reason == "pair" for _, reason in observations)
    local, common = profile(parts, np.array([0.0, arm_angle, np.pi / 2]))

    def axes(values):
        return dict(zip(("horizontal", "forearm", "vertical"), values.round(2).tolist()))

    return {
        "status": "observed" if cross else "provisional",
        "bottleneck": axes(local),
        "common": axes(common),
        "ray_probes": probe(o, axes_world, origin, parts),
    }


def frame(o, limbs, step):
    jaws = np.stack([geo.world(g[:3], p) for g, p in zip(o["grasp_pose_base"], o["base_pose_world"])])
    origin = jaws.mean(0)
    # Horizontal axes point toward R1 and out from the wearer. Coordinates
    # in this frame are in mm, with the origin halfway between the jaws.
    y = unit(np.cross(limbs[1, 0] - limbs[0, 0], UP))
    axes_world = np.stack([np.cross(y, UP), y, UP], 1)
    j = (jaws - origin) @ axes_world * 1e3
    r = {
        "t": step / HZ,
        "jaws": j.round(1).tolist(),
        "tip": ((limbs[:, 0] - origin) @ axes_world * 1e3).round(1).tolist(),
    }
    if not np.all(np.isfinite(j)) or j[1, 0] < 110 or abs(j[1, 1]) > 50:
        return dict(r, error="jaws not in supported orientation")
    skin = [hand(o, c, limbs) for c in CAMS]
    r["visible_hand_mm"] = []
    for a in zip(*skin):
        p = np.vstack(a)
        r["visible_hand_mm"].append(np.ptp(p[:, [0, 2]], 0).round(1).tolist() if len(p) > 20 else None)
    P = []
    for c in CAMS:
        d = o["depth"][c, ..., 0]
        mask = geo.colors(o, c)[1] & (d > 0.05) & (d < 3)
        p = (geo.cloud(o, c, mask) - origin) @ axes_world * 1e3
        P.append(np.column_stack([p, np.full(len(p), c)]))
    p = anchored(np.vstack(P), j)
    if not len(p):
        return dict(r, error="no unique yellow component supported at both jaws")

    sections = {x: split(p[(p[:, 0] >= x - 10) & (p[:, 0] < x + 10)]) for x in CENTERS}
    vectors = (limbs[:, 0] - limbs[:, 2]) @ axes_world
    arm = np.arctan2(vectors[:, 2], vectors[:, 1])
    r["forearm_deg"] = np.rad2deg(arm).round(2).tolist()
    angles = {"R1": arm[0], "R0": arm[1], "center": np.mean(arm)}
    r["regions"] = {
        name: region(o, axes_world, origin, sections, x, angles[name]) for name, x in REGIONS.items()
    }
    return r


def summarize(frames):
    result = {}
    for name in REGIONS:
        windows = [f.get("regions", {}).get(name, {"status": "unknown"}) for f in frames]
        counts = Counter(w["status"] for w in windows)
        result[name] = {"counts": dict(counts)}
        for kind in ("observed", "provisional"):
            measured = [w for w in windows if w["status"] == kind]
            if not measured:
                continue
            result[name][kind] = {
                "median_common_mm": {
                    k: round(float(np.median([w["common"][k] for w in measured])), 2)
                    for k in ("horizontal", "forearm", "vertical")
                },
                "median_free_both_of_45": float(
                    np.median([w["ray_probes"]["free_both"] for w in measured])
                ),
            }
    return result


def inspect(trace, start=1080, stop=1200):
    with h5py.File(trace, "r") as f:
        clock = f["simulation_time_s"][:]
        if (
            not 0 <= start <= stop < len(clock)
            or any(len(f[k]) != len(clock) for k in KEYS)
            or not np.allclose(np.diff(clock), 1 / HZ, atol=1e-7, rtol=0)
        ):
            raise ValueError("Expected synchronized public observations at 20 Hz")
        for k in range(min(12, len(clock))):
            limbs = hands.estimate_limbs(row(f, k))
            if limbs is not None:
                break
        if limbs is None:
            raise ValueError("Hand and forearm geometry unavailable at reset")
        frames = [frame(row(f, k), limbs, k) for k in range(start, stop + 1)]
    return {
        "diagnostic": "projected-hem-v1",
        "public_trace_sha256": digest(trace),
        "reader_sha256": digest(Path(__file__)),
        "hz": HZ,
        "start_step": start,
        "end_step": stop,
        "limbs_m": limbs.tolist(),
        "summary": summarize(frames),
        "frames": frames,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--start", type=int, default=1080, help="First observation step, inclusive")
    parser.add_argument("--stop", type=int, default=1200, help="Last observation step, inclusive")
    args = parser.parse_args()
    result = inspect(args.trace, args.start, args.stop)
    data = json.dumps(result, allow_nan=False)
    with args.out.open("x") as file:
        file.write(data + "\n")
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
