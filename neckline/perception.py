"""Geometry from the public mounted cameras. No state, scorer or material IDs."""
from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from participant.score_first import cuff_window, policy, sleeve_views
from participant.score_first.arm_center import _parts
from participant.score_first.center_layer import _matches
from participant.score_first.regrasp_entry import _clearance
from participant.score_first.upper_entry import _bands

SIDES = ("left", "right")  # Wearer's hands, in robot order.
UP = np.array([0., 0., 1.])


@dataclass
class Scene:
    arms: list
    limbs: np.ndarray
    center: np.ndarray
    across: np.ndarray
    chest: np.ndarray

    @classmethod
    def from_reset(cls, reference):
        arms = cuff_window._arms(reference)
        if arms is None:
            raise ValueError("Missing public bare hand calibration")
        limbs = np.array([[p, p+b[:, 1]*w, p+b[:, 1]*length] for p, b, length, w in arms])
        wrists = limbs[:, 1]
        across = wrists[0]-wrists[1]
        across[2] = 0
        span = np.linalg.norm(across)
        if not .18 < span < .75:
            raise ValueError("Ambiguous wrist calibration")
        across /= span
        chest = np.cross(UP, across)
        inward = (limbs[:, 2]-wrists) @ chest
        if inward.mean() < 0:
            chest *= -1
            inward *= -1
        if inward.min() < .03:
            raise ValueError("Ambiguous chest direction")
        return cls(arms, limbs, wrists.mean(0), across, chest)


def _views(obs):
    for cam in range(1, 5):
        blue, yellow, _ = policy.colors(obs, cam)
        yield policy.cloud(obs, cam, blue), policy.cloud(obs, cam, yellow)


def _mm(value):
    return None if value is None else round(float(value*1000), 1)


def coverage(scene, views):
    """Two-view arm measurements in mm relative to each elbow, independent of jaw position."""
    rows, support = {}, {}
    for name, (tip, basis, length, wrist) in zip(SIDES, scene.arms):
        band = _bands(views, tip, basis, tip+length*basis[:, 1], length, wrist)
        rows[name] = {k+"_mm": _mm(None if band[k] is None else band[k]-length)
                      for k in ("rim", "blue")}
        # Yellow can be hidden when releasing. A two-view band across the
        # forearm can corroborate continued support but cannot unlock release.
        support[name] = bool(band["blue"] is not None and band["blue"] >= wrist+.010
                             and (band["band"] or band["rim"] is not None
                                  and band["rim"] >= wrist))
    return rows, support


def _arcs(scene, views):
    """Use the full trim components so clipping a long hem cannot create a neckline."""
    yellow = np.vstack([y for _, y in views])
    local = yellow-scene.center
    # Group in millimetres, after a generous workspace crop only.
    for part in _parts(local[np.linalg.norm(local, axis=1) < .65]*1000):
        if len(part) < 10:
            continue
        across = part @ scene.across
        # A compact curved arc between the arms, apart from the long hem.
        if not (30 <= np.ptp(across) <= 245 and abs(np.median(across)) < 70
                and min(across) < -5 and max(across) > 5):
            continue
        if (np.percentile(part @ scene.chest, 80) > 25 or np.ptp(part[:, 2]) > 220
                or np.linalg.norm(np.median(part, axis=0)) > 375):
            continue
        # Reject a straight isolated strip even if it is near the midline.
        centered = part-np.mean(part, axis=0)
        if np.linalg.svd(centered, compute_uv=False)[1]/np.sqrt(len(part)) < 5:
            continue
        yield scene.center+part/1000


def target(scene, views, eyes, previous=None, offset_mm=0):
    """Jointly observed central trim AND immediately adjacent blue cloth.

    An arc is a neckline hypothesis. Require a separate rim near each elbow
    at the controller gate. Refuse competing arcs and disconnected folds.
    The signed preference (positive toward the wearer's left) only ranks
    observed patches on acquisition. It never moves a point off the cloth.
    """
    candidates = []
    eyes_mm = {k: v*1000 for k, v in eyes.items()}
    for arc in _arcs(scene, views):
        tree = cKDTree(arc)
        yellow, blue = {}, {}
        for i, (panel, trim) in enumerate(views, 1):
            yellow[i] = trim[tree.query(trim)[0] <= .006]*1000
            dist = tree.query(panel)[0]
            blue[i] = panel[(dist >= .003) & (dist <= .026)]*1000
        matches = []
        # A median over a V or an entire ring lies in empty space. Match
        # reciprocal camera patches in short transverse slices instead.
        for offset in (0., 22., -22., 44., -44.):
            strips = {i: pts[abs((pts-scene.center*1000) @ scene.across-offset) < 15]
                      for i, pts in yellow.items()}
            for _, rim, sources in _matches(strips, eyes_mm, 12.):
                nearby = {i: blue[i][np.linalg.norm(blue[i]-rim, axis=1) < 27] for i in sources}
                for angle, patch, seen in _matches(nearby, eyes_mm, 9.):
                    pt = patch/1000
                    if (_clearance(pt[None], scene.limbs)[0] < .065
                            or tree.query(pt)[0] > .028):
                        continue
                    score = (np.linalg.norm(pt-previous) if previous is not None else
                             abs((pt-scene.center) @ scene.across-offset_mm/1000)-.0001*angle)
                    matches.append((score, pt, sorted(seen)))
        if matches:
            candidates.append(min(matches, key=lambda x: x[0]))
    if len(candidates) != 1:
        return None, []
    _, point, cameras = candidates[0]
    if previous is not None and np.linalg.norm(point-previous) > .025:
        return None, []
    return point, cameras


def observe(scene, obs, seek=False, previous=None, offset_mm=0):
    views = list(_views(obs))
    bases, grips = (obs[key].astype(float) for key in ("base_pose_world", "grasp_pose_base"))
    jaws = np.array([policy.world(g[:3], b) for g, b in zip(grips, bases)])
    rows, support = coverage(scene, views)
    near = [b[np.linalg.norm(b-jaws[0], axis=1) < .028] for b, _ in views]
    cloth = [sum(np.count_nonzero(np.linalg.norm(np.vstack((b, y))-jaw, axis=1) < .063)
                 >= 6 for b, y in views) for jaw in jaws]
    point, cameras = None, []
    if seek and all(support.values()):
        eyes = {i: sleeve_views._lens(i, bases, grips)[1] for i in range(1, 5)}
        point, cameras = target(scene, views, eyes, previous, offset_mm)
    return jaws, rows, support, near, cloth, point, cameras
