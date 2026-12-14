"""Offline measurements for a closed public RGB-D recording, in mm at 20 Hz.

Run as participant.score_first.forearm_review RGBD FIRST LAST --reference K K ...
Choose several unobstructed near-hand reference frames before contact, preferably
from both sides. Review the printed profiles before using the measurements.
The overview anchors the static wearer at reset. Wrist/head IDs are 1/3 (R0)
and 2/4 (R1). Along y increases from the estimated tip toward the elbow. In
each 10 mm reference slice the visible extent gives [y, x, z, rx, rz], with
x toward wearer's right and z upward, perpendicular to the nominal arm.
The offsets x,z are subtracted from individual samples. Extrapolation beyond
the reference range uses the nearest slice. Assumes stationary arms.

Yellow patches pool adjacent 3 mm cell centers within 11 mm. Each camera
with >=3 pixels contributes a separate [xmin,xmax,median y,median z,count].
Overlap lists pairs where each camera sees >=3 points within 12 mm of the
other camera's cloud. This measures local agreement, not a full span.
A pooled width is not independent span support. Folds may touch, lip identity
is unverified, and axial separation may be large. A color mask can include
other trim, shadows or mixed pixels. Check against the continuous video.
Cameras with invalid poses are omitted. Each view reports warm hand-like pixels, neutral wrist-shell pixels at
y=65..110 and the first
contrast-bearing forearm run [start,end) and rays through the central arm.
A missing run does not establish covering. Each ray string covers y=0..110
in 10 mm steps (majority of five rays x=-12..12). B/Y = foreground blue/yellow
at least 12 mm closer than the axis, A = local neutral arm, H = local warm hand,
X = other foreground, T = near target, . = beyond, ? = invalid, - = outside,
~ = mixed. No ray tests unobserved surfaces or establishes garment topology.

--windows lists contiguous measurement windows without filling missing frames.
'patches' counts opposing pooled patches reaching x=+/-10 with rounded median
y>=70, |z|>=18. 'views' additionally requires an overlapping pair per patch,
and in each selected camera no warm or wrist-shell returns, and a contrast
run beginning at y>=110 no later than 20 mm past the more proximal patch.
These descriptive filters do not classify passage, retention or success.
"""
import argparse
import json

import h5py
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from participant.score_first import hands, policy


PUBLIC = ("rgb", "depth", "depth_valid", "base_pose_world", "grasp_pose_base")
SIDES = ("right", "left")


def _read(source, k):
    return {key: source[key][k] for key in PUBLIC}


def _axis(limb):
    tip, wrist, _ = limb
    along = wrist-tip
    length = np.linalg.norm(along)
    along = along/length
    right = np.cross([0., 0., 1.], along)
    right /= np.linalg.norm(right)
    return tip, np.column_stack((right, along, np.cross(along, right))), round(length*1000)


def _labels(rgb):
    r, g, b = rgb.astype(np.int16).transpose(2, 0, 1)
    yellow = ((r > 10) & (g > 9) & (b < .53*r) & (b < .66*g)
              & (abs(r-g) < np.maximum(.25*r, 8)))
    blue = (b > 22) & (b-r > np.maximum(18, b*.46)) & (b-g > np.maximum(14, b*.42))
    warm = (r > 10) & (r > g+3) & (r > b+1) & (r-b < 45)
    return np.select([yellow, blue, warm, np.ptp(rgb, axis=2) < 43], [1, 2, 3, 4], 0)


def _views(obs):
    for cam in range(1, 5):
        robot = (cam-1) % 2
        mount = policy.WRIST if cam < 3 else policy.HEAD
        rotation, origin = mount[:, :3].T, mount[:, 3]
        poses = [obs["base_pose_world"][robot].astype(float)]
        if cam < 3:
            poses.insert(0, obs["grasp_pose_base"][robot].astype(float))
        if any(not np.isfinite(p).all() or abs(np.linalg.norm(p[3:])-1) > .001 for p in poses):
            continue
        for pose in poses:
            rotation = rotation @ policy.rot(pose).T
            origin = policy.world(origin, pose)
        depth = obs["depth"][cam, ..., 0]
        lo, hi = (.03, 3.) if cam < 3 else (.05, 5.)
        valid = obs["depth_valid"][cam, ..., 0].astype(bool) & (depth > lo) & (depth < hi)
        v, u = np.nonzero(valid)
        z = depth[v, u]
        xyz = np.column_stack(((u-127.5)*z/policy.FOCAL, (v-127.5)*z/policy.FOCAL, z))
        world = xyz @ rotation + origin
        rgb = obs["rgb"][cam]
        yield cam, (rotation, origin, world, valid, depth, rgb, _labels(rgb))


def _profile(points):
    """Estimate slice centers and half-widths from visible neutral/warm surfaces."""
    y = points[:, 1]
    rows = []
    for at in range(-10, 340, 10):
        patch = points[abs(y-at) < 7]
        if len(patch) < 8:
            continue
        low, high = np.percentile(patch[:, [0, 2]], [1, 99], axis=0)
        if np.min(high-low) >= 12:
            rows.append([at, *(low+high)/2, *(high-low)/2])
    profile = np.asarray(rows)
    if len(rows) < 10 or max(min(abs(profile[:, 0]-at)) for at in (20, 80, 150, 210)) > 20:
        raise ValueError("insufficient reference arm coverage, inspect reference frames")
    return profile


def _reference(source, ks, axes):
    arms = [[], []]
    for k in ks:
        for _, (_, _, world, valid, _, rgb, _) in _views(_read(source, k)):
            neutral = np.ptp(rgb[valid], axis=1) < 38
            for arm, (tip, basis, _) in zip(arms, axes):
                p = (world[neutral]-tip) @ basis * 1000
                x, y, z = p.T
                arm.append(p[(abs(x) < 70) & (z > -62) & (z < 35) & (y > -17) & (y < 337)])
    if not arms[0]:
        raise ValueError("no usable reference cameras")
    return [_profile(np.vstack(arm)) for arm in arms]


def _center(profile, y):
    return [np.interp(y, profile[:, 0], col) for col in profile.T[1:]]


def _groups(points):
    _, idx = np.unique(np.rint(points/3), axis=0, return_inverse=True)
    idx = idx.ravel()
    cells = np.column_stack([np.bincount(idx, weights=v) for v in points.T])
    cells /= np.bincount(idx)[:, None]
    i, j = cKDTree(cells).query_pairs(11., output_type="ndarray").T
    graph = coo_matrix((np.ones(len(i), bool), (i, j)), shape=(len(cells),)*2)
    return connected_components(graph, directed=False)[1][idx]


def _overlap(points, cameras):
    views = {c: points[points[:, 3] == c, :3] for c in cameras}
    trees = {c: cKDTree(p) for c, p in views.items()}

    def matched(a, b):
        distances = trees[b].query(views[a], distance_upper_bound=12.)[0]
        return np.isfinite(distances).sum() >= 3

    return [[a, b] for a in cameras for b in cameras
            if a < b and matched(a, b) and matched(b, a)]


def _patches(points):
    if len(points) < 4:
        return []
    groups = _groups(points[:, :3])
    result = []
    for i, count in enumerate(np.bincount(groups)):
        if count < 4:
            continue
        patch = points[groups == i]
        if np.ptp(patch[:, 0]) < 6:
            continue
        cameras = {}
        for cam in range(1, 5):
            q = patch[patch[:, 3] == cam]
            if len(q) >= 3:
                cameras[cam] = np.rint([q[:, 0].min(), q[:, 0].max(),
                                        *np.median(q[:, 1:3], axis=0), len(q)]).astype(int).tolist()
        if cameras:
            result.append(dict(yz=np.rint(np.median(patch[:, 1:3], axis=0)).astype(int).tolist(),
                               x=np.rint([patch[:, 0].min(), patch[:, 0].max()]).astype(int).tolist(),
                               cameras=cameras, overlap=_overlap(patch, cameras)))
    return result


def _contrast(y, red):
    bins = (y//5).astype(int)
    count = np.bincount(bins)
    mean = np.bincount(bins, weights=red)/np.maximum(count, 1)
    seen = np.flatnonzero(count >= 3)
    for run in np.split(seen, np.flatnonzero(np.diff(seen) > 2)+1):
        if len(run) >= 6 and np.ptp(mean[run]) > 30:
            return [int(run[0]*5), int(run[-1]*5+5)]
    return None


def _rays(view, axis, profile, visible):
    rotation, origin, _, valid, depth, _, labels = view
    tip, basis, _ = axis
    y = np.tile(np.arange(0, 111, 10), 5)
    x, z, _, _ = _center(profile, y)
    x += np.repeat(np.arange(-12, 13, 6), 12)
    optical = (np.column_stack((x, y, z)) @ basis.T/1000+tip-origin) @ rotation.T
    dist = optical[:, 2]
    u, v = np.rint(optical[:, :2].T/np.maximum(dist, .005)*policy.FOCAL+127.5).astype(int)
    inside = (dist > .03) & (u >= 0) & (v >= 0) & (u < 256) & (v < 256)
    u, v = np.clip(u, 0, 255), np.clip(v, 0, 255)
    diff = dist-depth[v, u]
    surface = visible[v, u]
    code = np.select([~inside, ~valid[v, u], diff < -.012, surface == 4, surface == 3,
                      diff <= .012, labels[v, u] == 2, labels[v, u] == 1],
                     ["-", "?", ".", "A", "H", "T", "B", "Y"], "X")
    return "".join(next((v for v in row if row.count(v) >= 3), "~")
                   for row in code.reshape(5, -1).T.tolist())


def _side(views, axis, profile):
    tip, basis, wrist = axis
    yellow, seen = [], {}
    for cam, view in views.items():
        _, _, world, valid, _, rgb, labels = view
        x, y, z = ((world-tip) @ basis * 1000).T
        near = (abs(x) < 113) & (y >= -130) & (y <= 340) & (abs(z) < 280)
        x, y, z = x[near], y[near], z[near]
        cx, cz, rx, rz = _center(profile, y)
        x -= cx
        z -= cz
        lab = labels[valid][near]
        red = rgb[..., 0][valid][near]
        band = (abs(x) < 25) & (abs(z) < 255) & (lab == 1)
        yellow.append(np.column_stack((x[band], y[band], z[band], np.full(band.sum(), cam))))
        radius = (x/rx)**2 + (z/rz)**2
        arm = (radius >= .38) & (radius < 1.8) & (y >= 55) & (y < 310) & (lab == 4)
        skin = (radius < 1.95) & (y >= -18) & (y < 64) & (lab == 3)
        surface = np.zeros_like(labels)
        indices = np.flatnonzero(valid)[near]
        surface.flat[indices[arm]] = 4
        surface.flat[indices[skin]] = 3
        seen[cam] = dict(warm=int(skin.sum()), shell=int((arm & (y >= 65) & (y < 110)).sum()),
                         contrast=_contrast(y[arm], red[arm]), rays=_rays(view, axis, profile, surface))
    return dict(wrist=wrist, patches=_patches(np.vstack(yellow)) if yellow else [], views=seen)


def _window_samples(side, cameras=()):
    patches = [p for p in side["patches"] if p["x"][0] <= -10 and p["x"][1] >= 10
               and p["yz"][0] >= 70 and (not cameras or p["overlap"])]
    for upper in patches:
        for lower in patches:
            if upper["yz"][1] < 18 or lower["yz"][1] > -18:
                continue
            if any(c not in upper["cameras"] and c not in lower["cameras"] for c in cameras):
                continue
            limit = max(upper["yz"][0], lower["yz"][0])+20
            seen = side["views"]
            if all(c in seen and not seen[c]["warm"] and not seen[c]["shell"]
                   and seen[c]["contrast"] and 110 <= seen[c]["contrast"][0] <= limit
                   for c in cameras):
                return True
    return False


def _runs(indices):
    if not indices:
        return []
    return [[int(run[0]), int(run[-1])] for run in np.split(indices, np.where(np.diff(indices) > 1)[0]+1)]


def review(source, first, last, reference, cameras, windows=False):
    n = min(len(source[key]) for key in PUBLIC)
    if not (0 <= first <= last < n and reference and all(0 <= k < first for k in reference)):
        raise ValueError("expected reference frames before FIRST and 0 <= FIRST <= LAST < record length")
    for k in range(min(12, n)):
        limbs = hands.estimate_limbs(_read(source, k))
        if limbs is not None:
            break
    else:
        raise ValueError("unresolved reset overview")
    axes = [_axis(limb) for limb in limbs]
    profiles = _reference(source, reference, axes)
    yield dict(reference=reference, profiles={s: a.round(1).tolist() for s, a in zip(SIDES, profiles)},
               camera_pairs=cameras)
    samples = {name: {s: [] for s in (*SIDES, "both")} for name in ("patches", "views")}
    for k in range(first, last+1):
        views = dict(_views(_read(source, k)))
        row = {s: _side(views, a, p) for s, a, p in zip(SIDES, axes, profiles)}
        if not windows:
            yield dict(k=k, **row)
        for name, selected in samples.items():
            for s in SIDES:
                if _window_samples(row[s], cameras[s] if name == "views" else ()):
                    selected[s].append(k)
            if all(selected[s] and selected[s][-1] == k for s in SIDES):
                selected["both"].append(k)
    yield dict(first=first, last=last, windows={
        name: {s: _runs(ks) for s, ks in selected.items()} for name, selected in samples.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("rgbd")
    parser.add_argument("first", type=int)
    parser.add_argument("last", type=int)
    parser.add_argument("--reference", nargs="+", type=int, required=True)
    parser.add_argument("--windows", action="store_true", help="suppress per-frame detail")
    for side, pair in zip(SIDES, ([2, 4], [1, 3])):
        parser.add_argument("--"+side, nargs=2, type=int, choices=range(1, 5), default=pair)
    args = parser.parse_args()
    cameras = {s: getattr(args, s) for s in SIDES}
    if any(a == b for a, b in cameras.values()):
        parser.error("select two different cameras for each side")
    with h5py.File(args.rgbd, "r") as source:
        for row in review(source, args.first, args.last, args.reference, cameras, args.windows):
            print(json.dumps(row, separators=(",", ":"), allow_nan=False))


if __name__ == "__main__":
    main()
