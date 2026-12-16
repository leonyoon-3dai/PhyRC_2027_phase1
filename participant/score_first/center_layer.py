"""Live RGB-D checks at the wrist midpoint. Heights use world up, in mm.

Two mounted views must resolve the same patch. A visible layer need not be
a particular side of the shirt. Clear depth, skin and passage are separate.
"""
from itertools import combinations

import numpy as np
from scipy.spatial import cKDTree

from . import hands, policy, sleeve_views


def _matches(groups, eyes, tolerance):
    """Return camera pairs with reciprocal local support and a useful baseline."""
    out = []
    trees = {i: cKDTree(p) for i, p in groups.items() if len(p) >= 3}
    for i, j in combinations(trees, 2):
        a, b = groups[i], groups[j]
        a, b = a[trees[j].query(a)[0] <= tolerance], b[trees[i].query(b)[0] <= tolerance]
        if min(len(a), len(b)) < 3:
            continue
        center = (np.median(a, axis=0)+np.median(b, axis=0))*.5
        # Two disconnected folds can bracket a median that lies in air.
        if any(np.linalg.norm(p-center, axis=1).min() > tolerance for p in (a, b)):
            continue
        rays = np.array([eyes[i], eyes[j]])-center
        distance = np.linalg.norm(rays, axis=1)
        if min(distance) < 20:
            continue
        angle = np.degrees(np.arccos(np.clip((rays[0] @ rays[1])/np.prod(distance), -1, 1)))
        if angle >= 15:
            out.append((float(angle), center, {i: a, j: b}))
    return out


def _layer(groups, eyes):
    """Choose a jointly seen surface, rejecting mixtures and unsupported upper folds."""
    if not any(len(p) for p in groups.values()):
        return None, None, False
    heights = np.sort(np.concatenate([p[:, 2] for p in groups.values()]))
    layers = []
    for z in reversed(np.split(heights, np.where(np.diff(heights) > 11)[0]+1)):
        if len(z) < 3:
            continue
        local = {i: p[(p[:, 2] >= z[0]) & (p[:, 2] <= z[-1])] for i, p in groups.items()}
        pairs = _matches(local, eyes, 8.)
        if not pairs:
            continue
        best = max(pairs, key=lambda item: item[0])
        angle, center, views = best
        if any(abs(other[2]-center[2]) > 15 for _, other, _ in pairs):
            return None, None, True
        if any(np.ptp(np.percentile(p[:, 2], [10, 90])) > 32 for p in views.values()):
            return None, None, True
        layers.append(best)
    if not layers:
        return None, None, True
    height = layers[0][1][2]
    # A lone deep return may be the lower fold. A higher competing return
    # can hide the center even when cameras agree on material farther below.
    if (height < -65 or np.count_nonzero(heights > height+35) >= 3
            or len(layers) > 2 or len(layers) == 2 and height-layers[1][1][2] < 35):
        return None, None, True
    return layers[0], layers[1] if len(layers) == 2 else None, False


def _empty():
    return dict(upper_mm=None, lower_mm=None, upper_views=[], lower_views=[],
                near_views=[[], []], jaw_delta_mm=[None, None], pair_angle_deg=None,
                ambiguous=True, wrist_skin_views=[], tip_skin_views=[],
                wrist_clear_views=[], wrist_occluded_views=[],
                wrist_skin_confirmed=False, tip_skin_confirmed=False)


def measure(obs, arms, target_index):
    """Use cuff_window._arms from the same scene and a current public observation.

    near_views reports blue surface returns near one jaw, never a grip.
    jaw_delta_mm gives the world XYZ offset to a common candidate for each jaw.
    """
    if target_index not in (0, 1):
        raise ValueError("Expected wearer left (0) or right (1)")
    out = _empty()
    if arms is None or len(arms) != 2 or not isinstance(obs, dict):
        return out
    for key, shape in (("rgb", (5, 256, 256, 3)), ("depth", (5, 256, 256, 1)),
                       ("depth_valid", (5, 256, 256, 1)), ("base_pose_world", (2, 7)),
                       ("grasp_pose_base", (2, 7))):
        if np.shape(obs.get(key)) != shape:
            return out
    bases, grasps = (np.asarray(obs[k], float) for k in ("base_pose_world", "grasp_pose_base"))
    if any(not np.isfinite(p).all() or abs(np.linalg.norm(p[3:])-1) > .001 for p in (*bases, *grasps)):
        return out
    wrists = np.array([tip+basis[:, 1]*distance for tip, basis, _, distance in arms])
    origin = wrists.mean(axis=0)
    across = wrists[0]-wrists[1]
    across[2] = 0.
    span = np.linalg.norm(across)
    if not .18 < span < .75 or not np.isfinite(wrists).all():
        return out
    across /= span
    up = np.array([0., 0., 1.])
    frame = np.column_stack((across, np.cross(up, across), up))
    wrist = wrists[target_index]
    tip, basis, _, _ = arms[target_index]
    jaws = np.array([policy.world(g[:3], b) for g, b in zip(grasps, bases)])
    eyes, cloth, at_tip, at_wrist = {}, {}, {}, {}
    for cam in (1, 2, 3, 4):
        depth = obs["depth"][cam, ..., 0]
        lo, hi = (.03, 3.) if cam < 3 else (.05, 5.)
        valid = obs["depth_valid"][cam, ..., 0].astype(bool) & (depth > lo) & (depth < hi)
        lens = sleeve_views._lens(cam, bases, grasps)
        eyes[cam] = (lens[1]-origin)*1000
        ray, _, clear = sleeve_views._aim(wrist, basis, lens, depth, valid, lo, hi)
        if clear:
            out["wrist_clear_views"].append(cam)
        elif ray["dz_mm"] is not None and ray["dz_mm"] < -45:
            out["wrist_occluded_views"].append(cam)
        blue = policy.colors(obs, cam)[0].astype(bool, copy=False) & valid
        warm = hands._warm_patch(obs["rgb"][cam], valid)
        mask = blue | warm
        points = policy.cloud(obs, cam, mask)
        shirt = (points[blue[mask]]-origin)*1000
        x, y, z = (shirt @ frame).T
        cloth[cam] = shirt[(abs(x) <= 24) & (abs(y) <= 10) & (z >= -300) & (z <= 180)]
        skin = points[warm[mask]]
        along = (skin-wrist) @ basis[:, 1]
        for key, center, groups, axial in (
                ("tip", tip, at_tip, along < -.025),
                ("wrist", wrist, at_wrist, abs(along) <= .022)):
            near = axial & (np.linalg.norm(skin-center, axis=1) <= .045)
            if near.sum() >= 3:
                out[key+"_skin_views"].append(cam)
                if key == "tip" or clear:
                    groups[cam] = (skin[near]-origin)*1000
    out["tip_skin_confirmed"] = bool(_matches(at_tip, eyes, 10.))
    out["wrist_skin_confirmed"] = bool(_matches(at_wrist, eyes, 10.))
    top, low, ambiguous = _layer(cloth, eyes)
    if top is None:
        return out
    angle, center, views = top
    out.update(upper_mm=round(float(center[2]), 1), upper_views=sorted(views),
               pair_angle_deg=round(angle, 1), ambiguous=ambiguous)
    if low is not None:
        out.update(lower_mm=round(float(low[1][2]), 1), lower_views=sorted(low[2]))
    local = (jaws-origin)*1000
    out["jaw_delta_mm"] = (center-local).round(1).tolist()
    for cam, pts in views.items():
        distance = np.linalg.norm(pts[:, None]-local, axis=2)
        for i in (0, 1):
            if np.count_nonzero((distance[:, i] <= 35) & (distance[:, 1-i] > 35)) >= 3:
                out["near_views"][i].append(cam)
    return out
