"""Single-frame RGB-D measurements around the wearer's estimated hand axes.

Each of right and left contains warm_px in public image order (0 overview,
1 R0 wrist, 2 R1 wrist, 3 R0 head, 4 R1 head). Each pair counts warm pixels
in the tip half and wrist half of the hand. Null denotes an unavailable view,
zero means no supported warm patch there. Neither implies a hidden hand is
inside the garment. Counts depend on camera distance and viewing angle.

All surface readings are [right, along, normal, [camera IDs]] in mm FROM THE
TIP, including blue_wrist. Right is horizontal toward the wearer's right,
along points tip to wrist (wrist_at mm), normal is up perpendicular to along.
Yellow samples linked to a jaw in the same image, within 45 mm laterally and
150 mm of the hand segment, are grouped by normal above +20 mm, mid within
+/-20 mm and below -20 mm. The same fold can occupy multiple bins.
Blue samples are nearest the tip or wrist within 95 mm. Null means unresolved.
Each listed camera saw six or more such samples within 12 mm of the reported
point. No grip, gap or passage is inferred.
"""
import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

from participant.score_first import arm_center, hands, policy, wrist


def _overview(obs, mask, reference):
    # The overview is fixed for the episode. Only its mast registration
    # comes from reset. Reconstruct the current warm pixels from live depth.
    scene = hands._observed_hands(reference)
    if scene is None:
        return None
    _, turn, offset, *_ = scene
    v, u = np.nonzero(mask)
    z = obs["depth"][0, v, u, 0]
    scale = z / (128 / np.tan(np.deg2rad(30)))
    down = (v-127.5)*scale
    c, s = np.array([2.35, 1.25]) / np.hypot(2.35, 1.25)
    xy = np.column_stack(((127.5-u)*scale, s*down-c*z))
    return np.column_stack((xy @ turn.T + offset, 2.25-s*z-c*down))


def _views(obs, jaws, reference):
    for cam, (lo, hi) in enumerate(((.05, 10.), (.03, 3.), (.03, 3.), (.05, 5.), (.05, 5.))):
        depth = obs["depth"][cam, ..., 0]
        valid = obs["depth_valid"][cam, ..., 0].astype(bool) & (depth > lo) & (depth < hi)
        if not valid.any():
            yield None
            continue
        warm = hands._warm_patch(obs["rgb"][cam], valid)
        if cam == 0:
            # This distant camera has too few pixels for local cloth support.
            points = _overview(obs, warm, reference)
            yield None if points is None else (warm, points, None, None)
            continue
        robot = (cam-1) % 2
        poses = [obs["base_pose_world"][robot]]
        if cam < 3:
            poses.append(obs["grasp_pose_base"][robot])
        if any(not np.isfinite(p).all() or abs(np.linalg.norm(p[3:])-1) > .001 for p in poses):
            yield None
            continue
        blue, yellow, _ = policy.colors(obs, cam)
        band = policy.cloud(obs, cam, valid & yellow)
        # A pixel linked to both jaws in the same image counts just once.
        anchored = np.vstack([wrist._anchored(band, jaw) for jaw in jaws])
        anchored = np.unique(anchored.round(6), axis=0)
        yield warm, policy.cloud(obs, cam, warm), anchored, policy.cloud(obs, cam, valid & blue)


def _counts(mask, hand, length):
    # Only count connected warm patches near the estimated hand. This
    # rejects isolated mixed-colour pixels at the edge of a yellow stripe.
    x, y, z = hand.T
    near = (abs(x) < .050) & (abs(z) < .050) & (y > -.015) & (y < length+.010)
    region = mask.copy()
    region[mask] = near
    labels, _ = ndimage.label(region, structure=np.ones((3, 3)))
    ids = labels[region]
    along = y[near][np.bincount(ids)[ids] >= 6]
    tip = int(np.sum(along < length/2))
    return [tip, len(along)-tip]


def _nearest(views, start, end, radius):
    """Nearest measured sample with six local returns from one camera."""
    candidates = {}
    nearest, best = None, radius
    for cam, points in views.items():
        delta = points.copy()
        delta[:, 1] -= np.clip(delta[:, 1], start, end)
        distance = np.linalg.norm(delta, axis=1)
        near = distance < radius
        local = points[near]
        if len(local) < 6:
            continue
        candidates[cam] = local
        distance = distance[near]
        # Check only points which could improve the current measurement.
        idx, = np.nonzero(distance < best)
        if not len(idx):
            continue
        d, _ = cKDTree(local).query(local[idx], k=[6])
        idx = idx[d[:, 0] <= .012]
        if len(idx):
            i = idx[distance[idx].argmin()]
            nearest, best = local[i], distance[i]
    if nearest is None:
        return None
    support = [cam for cam, p in candidates.items()
               if np.sum(np.linalg.norm(p-nearest, axis=1) <= .012) >= 6]
    return [*np.rint(nearest*1000).astype(int).tolist(), support]


def _hand(views, limb, front):
    tip, joint, _ = limb
    length = np.linalg.norm(joint-tip)
    if length < .01:
        return None
    along = (joint-tip)/length
    right = np.cross([0., 0., 1.], along)
    if right @ np.cross(front, [0., 0., 1.]) < .1:
        return None
    right /= np.linalg.norm(right)
    axes = np.column_stack((right, along, np.cross(along, right)))
    counts, yellow, blue = [], {}, {}
    for cam, view in enumerate(views):
        if view is None:
            counts.append(None)
            continue
        mask, warm, band, panel = view
        counts.append(_counts(mask, (warm-tip) @ axes, length))
        if cam:
            p = (band-tip) @ axes
            yellow[cam] = p[abs(p[:, 0]) < .045]
            blue[cam] = (panel-tip) @ axes

    def stripe(select):
        parts = {cam: p[select(p[:, 2])] for cam, p in yellow.items()}
        return _nearest(parts, 0., length, .15)

    return dict(warm_px=counts, wrist_at=round(1000*length), center=arm_center.observe(yellow, length),
                yellow_above=stripe(lambda z: z > .020), yellow_mid=stripe(lambda z: abs(z) <= .020),
                yellow_below=stripe(lambda z: z < -.020), blue_tip=_nearest(blue, 0., 0., .095),
                blue_wrist=_nearest(blue, length, length, .095))


def observe(obs, jaws, limbs, front, *, initial=None):
    """Use public inputs only. Supply the reset frame for overview registration."""
    jaws, limbs, front = (np.asarray(v, float) for v in (jaws, limbs, front))
    if (jaws.shape != (2, 3) or limbs.shape != (2, 3, 3) or front.shape != (3,)
            or not all(np.isfinite(v).all() for v in (jaws, limbs, front))):
        return {}
    views = list(_views(obs, jaws, obs if initial is None else initial))
    return {side: _hand(views, limb, front) for side, limb in zip(("right", "left"), limbs)}
