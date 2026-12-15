"""Describe visible cloth around each closed fist from a *public* RGB-D trace.

Use after a run alongside the wrist tests, continuous video and forearm_review.
The shirt has one large opening. At three axial slices, look for cloth near
the surface along the outside of each hand, including the diagonal below it.
Bin 0 points down, 4 outwards, 8 upwards, 12 towards the other hand. Missing
bins stay unresolved. A bin reports the 20th percentile radial clearance in mm
from an estimated ellipse before contact. This is not a contact measurement.
Depth samples require three cloth returns per direction from one camera. Adjacent directions may be different
folds. An arc is descriptive, never a closed loop, passage or success label.

Assumes a static wearer and a clean pre-contact reference for both hands.
Use unique steps with unobstructed views. Inspect calibration and images.
Ranges are inclusive. No simulated mesh, collision or score data are read.
"""
import argparse
import json

import h5py
import numpy as np

from participant.score_first import forearm_review as arm, hands


STATIONS = (.20, .55, .90)
BINS = 16
HALF_WIDTH = 10.0
NEAR_MM = 30.0


def _clouds(views, axis, profile, outward):
    """Return axial location, angular bin, radial gap, label and camera."""
    tip, basis, wrist = axis
    clouds = []
    for cam, (_, _, world, valid, _, _, labels) in views.items():
        x, y, z = ((world-tip) @ basis * 1000).T
        use = (abs(x) < 200) & (abs(z) < 200) & (y >= 0) & (y <= wrist+HALF_WIDTH)
        if not use.any():
            continue
        y = y[use]
        cx, cz, rx, rz = arm._center(profile, y)
        dx, dz = outward*(x[use]-cx), z[use]-cz
        theta = np.arctan2(dz, dx)
        radius = 1/np.hypot(np.cos(theta)/rx, np.sin(theta)/rz)
        gap = np.hypot(dx, dz)-radius
        bins = (np.rint(theta*BINS/(2*np.pi)).astype(int) + BINS//4) % BINS
        clouds.append(np.column_stack((y, bins, gap, labels[valid][use], np.full(len(y), cam))))
    return np.vstack(clouds) if clouds else np.empty((0, 5))


def _slice(points, at):
    y, direction, gap, label, camera = points.T
    local = abs(y-at) < HALF_WIDTH
    cloth = local & ((label == 1) | (label == 2)) & (gap >= -10) & (gap <= 100)
    skin = local & (label == 3) & (abs(gap) <= 15)
    # At least three measurements in a single view and direction. Do not
    # turn a single stray pixel in each of three views into a cloth patch.
    ids = direction.astype(int) + BINS*camera.astype(int)
    supported = np.bincount(ids[cloth], minlength=5*BINS) >= 3
    cloth &= supported[ids]
    close_ids = np.bincount(ids[cloth & (gap <= NEAR_MM)], minlength=5*BINS) >= 3
    values = [None]*BINS
    close = []
    cameras = set()
    for j in range(BINS):
        select = cloth & (direction == j)
        if not select.any():
            continue
        q = float(np.percentile(gap[select], 20))
        values[j] = round(q, 1)
        if q <= NEAR_MM and np.any(close_ids[j::BINS]):
            close.append(j)
            if 2 <= j <= 8:
                cameras.update(int(c) for c in np.flatnonzero(close_ids[j::BINS]))
    # A warm cluster is a warning. Camera colour alone cannot prove exposed skin.
    warm_views = np.flatnonzero(np.bincount(camera[skin].astype(int)) >= 6)
    return dict(at_mm=round(at, 1), radial_mm=values, near=close,
                warm_views=warm_views.tolist(), arc_views=sorted(cameras),
                upper_outer=all(i in close for i in range(4, 9)),
                lower_outer_upper=all(i in close for i in range(2, 9)))


def _hand(cloud, wrist):
    slices = [_slice(cloud, fraction*wrist) for fraction in STATIONS]
    arcs = sum(s["lower_outer_upper"] for s in slices)
    views = sorted(set(c for s in slices for c in s["arc_views"]))
    warm = any(s["warm_views"] for s in slices)
    # A shape cue only. Retain all individual sectors on disagreements.
    outer = all(s["upper_outer"] for s in slices) and len(views) >= 2 and not warm
    return dict(wrist_mm=wrist, slices=slices, arcs=arcs, arc_views=views,
                warm_warning=warm, outer_to_top=outer,
                lower_one=outer and arcs >= 1, lower_two=outer and arcs >= 2)


def measure(views, axes, profiles):
    return {side: _hand(_clouds(views, axis, profile, sign), axis[2])
            for side, axis, profile, sign in zip(arm.SIDES, axes, profiles, (1, -1))}


def review(source, first, last, reference):
    n = min(len(source[key]) for key in arm.PUBLIC)
    if not (0 <= first <= last < n and len(set(reference)) >= 3
            and len(set(reference)) == len(reference) and all(0 <= k < first for k in reference)):
        raise ValueError("Need at least three distinct reference steps before the review range")
    for k in range(min(12, first)):
        limbs = hands.estimate_limbs(arm._read(source, k))
        if limbs is not None:
            break
    else:
        raise ValueError("Unresolved reset overview")
    axes = [arm._axis(limb) for limb in limbs]
    profiles = arm._reference(source, reference, axes)
    for axis, profile in zip(axes, profiles):
        if any(min(abs(profile[:, 0]-s*axis[2])) > 10 for s in STATIONS):
            raise ValueError("Missing pre-contact hand sections")
    yield dict(reference=reference, near_mm=NEAR_MM,
               profiles={s: p.round(1).tolist() for s, p in zip(arm.SIDES, profiles)})
    indices = {field: {s: [] for s in (*arm.SIDES, "both")}
               for field in ("outer_to_top", "lower_one", "lower_two")}
    for k in range(first, last+1):
        pair = measure(dict(arm._views(arm._read(source, k))), axes, profiles)
        for field, rows in indices.items():
            for side in arm.SIDES:
                if pair[side][field]:
                    rows[side].append(k)
            if all(pair[side][field] for side in arm.SIDES):
                rows["both"].append(k)
        yield dict(k=k, **pair)
    yield dict(first=first, last=last, windows={
        field: {s: arm._runs(v) for s, v in rows.items()} for field, rows in indices.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("rgbd")
    parser.add_argument("first", type=int)
    parser.add_argument("last", type=int)
    parser.add_argument("--reference", nargs="+", type=int, required=True)
    args = parser.parse_args()
    with h5py.File(args.rgbd, "r") as source:
        for row in review(source, args.first, args.last, args.reference):
            print(json.dumps(row, separators=(",", ":"), allow_nan=False))


if __name__ == "__main__":
    main()
