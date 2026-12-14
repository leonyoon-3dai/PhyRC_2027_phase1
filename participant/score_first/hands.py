"""Estimate raised hands at reset using public RGB-D and the two robot masts.

The overview has a known tilt but an unknown horizontal pose. Recover that pose
from visible Stretch masts and public base poses, never from scene metadata.
Cache a successful estimate per episode, before the moving robots obscure it.
"""
import numpy as np
from scipy import ndimage


def _components(mask, points):
    labels, _ = ndimage.label(mask, structure=np.ones((3, 3)))
    for k, box in enumerate(ndimage.find_objects(labels), 1):
        yield points[box][labels[box] == k]


def _warm_patch(rgb, valid):
    r, g, b = rgb.astype(np.int16).transpose(2, 0, 1)
    return valid & (r > 185) & (r-g > 3) & (r-b > 1) & (r-b < 30)


def _hand_pair(rgb, xyz, valid):
    # Small, warm light patches at the ends of two elevated forearms.
    skin = _warm_patch(rgb, valid)
    candidates = []
    for cloud in _components(skin, xyz):
        if not 6 <= len(cloud) <= 55 or np.max(np.ptp(cloud, axis=0)) > .14:
            continue
        center = np.median(cloud, axis=0)
        # A receding forearm extends down and toward the overview camera.
        dx, dy, dz = (xyz - center).transpose(2, 0, 1)
        support = valid & (abs(dx) < .055) & (dy > .07) & (dy < .26) & (dz < -.025) & (dz > -.18)
        if np.count_nonzero(support) >= 15:
            candidates.append(center)
    pairs = []
    for i, a in enumerate(candidates):
        for b in candidates[:i]:
            if .23 < abs(a[0]-b[0]) < .60 and np.max(abs(a[1:]-b[1:])) < .07:
                pairs.append(np.stack([a, b]))
    return pairs[0] if len(pairs) == 1 else None


def _rotations(bases):
    w, x, y, z = bases[:, 3:].T
    return np.array([[1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
                     [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
                     [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]]).transpose(2, 0, 1)


def _alignment(src, dst):
    a, b = src[1]-src[0], dst[1]-dst[0]
    angle = np.arctan2(b[1], b[0]) - np.arctan2(a[1], a[0])
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[c, -s], [s, c]])


def _register(xyz, valid, bases):
    # Dimensions and offsets from the published Stretch 4 mast_link geometry.
    z = xyz[..., 2]
    upright = valid & (z > .68) & (z < 1.46)
    masts = []
    for cloud in _components(upright, xyz):
        if len(cloud) < 50:
            continue
        span = np.ptp(cloud, axis=0)
        if span[2] > .61 and max(span[:2]) < .11:
            masts.append(cloud)
    if len(masts) != 2:
        return None
    # At reset the camera faces the robots, with camera right toward world -X.
    masts.sort(key=lambda m: np.median(m[:, 0]))
    bases = bases[bases[:, 0].argsort()]
    rot = _rotations(bases)
    known = bases[:, :3] + rot @ np.array([-.093, -.0994, 1.08])
    known = known[:, :2]
    seen = np.stack([np.median(m[:, :2], axis=0) for m in masts])
    if np.ptp(known[:, 0]) < .75:
        return None
    # Correct each observed near surface to the mast axis. Work in its own
    # rectangular cross section and account for the measured tilt of the base.
    for _ in range(2):
        turn = _alignment(seen, known)
        if turn[0, 0] < .5:
            return None
        for i, cloud in enumerate(masts):
            axes = turn.T @ rot[i, :2, :2]
            projected = (cloud[:, :2]-seen[i]) @ axes
            projected += np.outer(cloud[:, 2]-1.08-bases[i, 2], rot[i, 2, :2])
            side = np.sign(-seen[i] @ axes)
            edge = np.quantile(projected * side, .99, axis=0)
            seen[i] += axes @ (side * (edge - [.0381, .0204]))
    if abs(np.linalg.norm(seen[1]-seen[0]) - np.linalg.norm(known[1]-known[0])) > .04:
        return None
    turn = _alignment(seen, known)
    return turn, known.mean(axis=0) - turn @ seen.mean(axis=0)


def _observed_hands(obs):
    try:
        def overview(key):
            return np.asarray(obs[key][0] if key in obs else obs["overview_"+key])
        rgb = overview("rgb")
        depth = overview("depth").reshape(256, 256)
        valid = overview("depth_valid").reshape(256, 256).astype(bool)
        bases = np.asarray(obs["base_pose_world"], float).reshape(2, 7)
    except (KeyError, IndexError, ValueError, TypeError):
        return None
    if (rgb.shape != (256, 256, 3) or not np.isfinite(bases).all()
            or not np.allclose(np.linalg.norm(bases[:, 3:], axis=1), 1, atol=.001)):
        return None
    valid &= (depth > .05) & (depth < 10) & np.isfinite(depth)
    if not valid.any():
        return None
    # Static FOV, height and inclination from config/policy_interface.json.
    v, u = np.indices(depth.shape)
    optical_z = np.where(valid, depth, 0)
    scale = optical_z / (128 / np.tan(np.deg2rad(30)))
    down = (v-127.5) * scale
    c, s = np.array([2.35, 1.25]) / np.hypot(2.35, 1.25)
    xyz = np.stack([(127.5-u)*scale, s*down-c*optical_z, 2.25-s*optical_z-c*down], axis=-1)
    registration = _register(xyz, valid, bases)
    if registration is None:
        return None
    hands = _hand_pair(rgb, xyz, valid & (xyz[..., 2] > .65) & (xyz[..., 2] < 1.5))
    if hands is None:
        return None
    turn, offset = registration
    return hands, turn, offset, xyz, valid, rgb


def estimate_hands(obs):
    """Return two visible hand surface targets in metres sorted by world X.

    Accept packed live public observations or one public HDF5 observation row.
    Return None on invalid depth, ambiguous hand pairing or poor registration.
    The surface targets do not establish wrist entry or garment contact.
    """
    scene = _observed_hands(obs)
    if scene is None:
        return None
    hands, turn, offset, *_ = scene
    hands[:, :2] = hands[:, :2] @ turn.T + offset
    return hands[hands[:, 0].argsort()]


def estimate_limbs(obs):
    """Approximate tip, wrist and elbow surface anchors in wearer's right, left order.

    Fit the visible receding forearm at reset and extend its axis across the
    warm hand patch. The overview alone cannot establish insertion.
    """
    scene = _observed_hands(obs)
    if scene is None:
        return None
    hands, turn, offset, xyz, valid, rgb = scene
    skin = _warm_patch(rgb, valid)
    limbs = []
    for center in hands:
        dx, dy, dz = (xyz-center).transpose(2, 0, 1)
        support = valid & (abs(dx) < .055) & (dy > .075) & (dy < .32)
        arm = xyz[support & (dz < -.025) & (dz > -.24)]
        # Reject disconnected background at a different depth from the arm.
        arm = arm[np.abs((arm-center) @ [0., .6, .8]) < .052]
        if len(arm) < 12:
            return None
        elbow = np.median(arm[arm[:, 1] >= np.quantile(arm[:, 1], .85)], axis=0)
        along = elbow-center
        if np.linalg.norm(along) < .15:
            return None
        along /= np.linalg.norm(along)
        patch = xyz[skin & (dx*dx+dy*dy+dz*dz < .07**2)]
        if len(patch) < 6:
            return None
        lo, hi = np.quantile((patch-center) @ along, [.05, .95])
        # Allow one overview pixel at each end for the foreshortened fist.
        limbs.append([center+(lo-.015)*along, center+(hi+.015)*along, elbow])
    limbs = np.array(limbs)
    # The overview looks at the back of the wearer. Its reconstructed
    # horizontal coordinate increases toward camera left, regardless of yaw.
    limbs = limbs[limbs[:, 0, 0].argsort()]
    limbs[:, :, :2] = limbs[:, :, :2] @ turn.T + offset
    return limbs
