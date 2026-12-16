"""Current public RGB-D observations for cooperating near one wrist.

R0 uses 1/3, R1 uses 2/4 (wrist/head). Offsets are relative to the static
wrist estimate. Axes are wearer right, along the forearm toward the elbow,
and upward normal to it. All distances are mm. Blue depth returns can be
panel folds. Even two views cannot establish grasp, sleeve identity or exit.
"""
import numpy as np

from . import hands, policy


def _frame(reference, side):
    limbs = hands.estimate_limbs(reference)
    if limbs is None or not np.isfinite(limbs).all():
        return None
    tip, wrist, elbow = limbs[1 if side == "left" else 0]
    along = elbow-tip
    across = np.cross([0., 0., 1.], along)
    if np.linalg.norm(across) < 1e-6:
        return None
    across /= np.linalg.norm(across)
    along /= np.linalg.norm(along)
    return wrist, np.column_stack((across, along, np.cross(along, across)))


def _lens(cam, bases, grasps):
    robot = (cam-1) % 2
    mount = policy.WRIST if cam < 3 else policy.HEAD
    rotation, eye = mount[:, :3], mount[:, 3]
    if cam < 3:
        rotation = policy.rot(grasps[robot]) @ rotation
        eye = policy.world(eye, grasps[robot])
    return policy.rot(bases[robot]) @ rotation, policy.world(eye, bases[robot])


def _aim(wrist, basis, lens, depth, valid, lo, hi):
    rotation, eye = lens
    point = (wrist-eye) @ rotation
    z = point[2]
    # Positive dz is behind the estimated wrist, negative is foreground.
    row = dict(dir=np.round(rotation[:, 2] @ basis, 2).tolist(),
               uv=None, z_mm=round(z*1000), dz_mm=None)
    if not lo < z < hi:
        return row, False, False
    u, v = np.rint(127.5+policy.FOCAL*point[:2]/z).astype(int)
    row["uv"] = [int(u), int(v)]
    if not (6 <= u < 250 and 6 <= v < 250):
        return row, False, False
    radius = int(np.clip(policy.FOCAL*.012/z, 2, 6))
    window = np.s_[v-radius:v+radius+1, u-radius:u+radius+1]
    values = depth[window][valid[window]]
    if len(values)*2 <= valid[window].size:
        return row, True, False
    delta = (values-z)*1000
    row["dz_mm"] = round(float(np.median(delta)), 1)
    clear = np.count_nonzero(abs(delta) <= 45)*2 > valid[window].size
    return row, True, bool(clear)


def _patch(centers):
    """Select one pair of corroborating local blue patches, never extrapolate."""
    options = []
    for i, a in centers.items():
        for j, b in centers.items():
            if i < j and np.linalg.norm(a-b) <= 25:
                mid = (a+b)/2
                options.append((np.linalg.norm(mid), i, j, mid))
    if not options:
        return [], None
    _, i, j, point = min(options)
    return [i, j], point.round(1).tolist()


def measure(obs, reference, side):
    """Return per-camera geometry or None when the reference or poses are lost.

    A clear ray means most local pixels are within 45 mm of expected optical
    depth. It does not distinguish bare skin from foreground fabric nearby.
    grip_views counts blue or yellow near a jaw, pinch_views only blue
    within 30 mm of this jaw and outside that radius of the other jaw.
    near_blue_mm uses the fourth closest blue return in the best single view.
    """
    if side not in ("left", "right"):
        raise ValueError("Expected a wearer side")
    if not isinstance(obs, dict) or not isinstance(reference, dict):
        return None
    for key, shape in (("rgb", (5, 256, 256, 3)), ("depth", (5, 256, 256, 1)),
                       ("depth_valid", (5, 256, 256, 1))):
        if np.shape(obs.get(key)) != shape:
            return None
    bases, grasps = (np.asarray(obs.get(k), float) for k in ("base_pose_world", "grasp_pose_base"))
    if any(p.shape != (2, 7) or not np.isfinite(p).all()
           or np.any(abs(np.linalg.norm(p[:, 3:], axis=1)-1) > .001) for p in (bases, grasps)):
        return None
    target = _frame(reference, side)
    if target is None:
        return None
    wrist, basis = target
    jaws = np.array([policy.world(g[:3], b) for g, b in zip(grasps, bases)])
    offsets = (jaws-wrist) @ basis * 1000
    jaw_mm = np.linalg.norm(offsets, axis=1).round(1).tolist()
    cameras, framed, clear, blue_views = [], [], [], []
    grip, pinch, near, centers = [[], []], [[], []], [None, None], {}
    for cam in (1, 2, 3, 4):
        lo, hi = (.03, 3.) if cam < 3 else (.05, 5.)
        depth = obs["depth"][cam, ..., 0]
        valid = obs["depth_valid"][cam, ..., 0] & (depth > lo) & (depth < hi)
        aim, inside, visible = _aim(wrist, basis, _lens(cam, bases, grasps), depth, valid, lo, hi)
        cameras.append(aim)
        if inside:
            framed.append(cam)
        if visible:
            clear.append(cam)
        blue, yellow, _ = policy.colors(obs, cam)
        cloth = (blue | yellow) & valid
        pts = policy.cloud(obs, cam, cloth)
        is_blue = blue[cloth]
        patch = (pts[is_blue]-wrist) @ basis * 1000
        distance = np.linalg.norm(patch, axis=1)
        if np.count_nonzero(distance < 90) >= 6:
            blue_views.append(cam)
            points = patch[np.argpartition(distance, 5)[:6]]
            center = np.median(points, axis=0)
            # Do not join disjoint folds by averaging their nearest returns.
            if np.linalg.norm(points-center, axis=1).max() <= 20:
                centers[cam] = center
        distances = [np.linalg.norm(pts-jaw, axis=1)*1000 for jaw in jaws]
        for i, d in enumerate(distances):
            if np.count_nonzero(d < 65) >= 6:
                grip[i].append(cam)
            if len(patch) >= 4:
                fourth = np.partition(d[is_blue], 3)[3]
                if np.count_nonzero(is_blue & (d < 30) & (distances[1-i] >= 30)) >= 4:
                    pinch[i].append(cam)
                if near[i] is None or fourth < near[i]:
                    near[i] = round(float(fourth), 1)
    pair, blue_mm = _patch(centers)
    return dict(jaw_mm=jaw_mm, offset_mm=offsets.round(1).tolist(),
                gap_mm=round(float(np.linalg.norm(jaws[0]-jaws[1]))*1000, 1),
                base_mm=round(float(np.linalg.norm(bases[0, :2]-bases[1, :2]))*1000, 1),
                grip_views=grip, pinch_views=pinch, near_blue_mm=near,
                blue_views=blue_views, blue_pair=pair, blue_mm=blue_mm,
                framed=framed, clear=clear, cameras=cameras)
