"""Central yellow observations from hand_evidence's jaw-linked hand coordinates.

above/below are [along, normal, central cameras, spanning cameras], in mm
from the estimated fingertip, with the same +/-20 mm normal cut as the
nearest yellow readings. Compare along with wrist_at. A central patch
reaches within 8 mm of the estimated axis laterally. Only spanning cameras
also see that patch extend to both +/-16 mm in one 20 mm thick slice
perpendicular to the arm. A null reading or empty list means unresolved.

bridge is true only for an observed local path of yellow through the middle
between the reported patches, pooling all cameras. This can be a single
fold or touching surfaces. Null does not imply separate rims. The axis is a
surface estimate, so these measurements establish neither clearance nor entry.
"""
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree


def _parts(points):
    """Components of occupied 3 mm cells with <=12 mm between cell means."""
    if not len(points):
        return
    _, labels = np.unique(np.rint(points/3), axis=0, return_inverse=True)
    labels = labels.ravel()
    count = np.bincount(labels)
    cells = np.column_stack([np.bincount(labels, weights=v) / count for v in points.T])
    i, j = cKDTree(cells).query_pairs(12, output_type="ndarray").T
    graph = coo_matrix((np.ones(len(i), bool), (i, j)), shape=(len(cells),)*2)
    n, groups = connected_components(graph, directed=False)
    for k in range(n):
        yield cells[groups == k]


def _close(points, center):
    return np.linalg.norm(points-center, axis=1) <= 12


def _spans(points, center):
    # Test each camera separately. Opposite fragments must not be stitched
    # across an occlusion or across widely separated positions along the arm.
    if not len(points) or points[:, 0].min() > -16 or points[:, 0].max() < 16:
        return False
    for patch in _parts(points[abs(points[:, 1]-center[1]) <= 10]):
        x = patch[:, 0]
        if (x.min() <= -16 and x.max() >= 16 and np.sum(x < -8) >= 3
                and np.sum(x > 8) >= 3 and np.sum((abs(x) <= 8) & _close(patch, center)) >= 3):
            return True
    return False


def _stripe(views, sign, length):
    parts = {cam: p[sign*p[:, 2] > 20] for cam, p in views.items()}
    best, reading = None, None
    for points in parts.values():
        middle = points[abs(points[:, 0]) <= 8]
        if len(middle) < 3:
            continue
        for patch in _parts(middle):
            if len(patch) < 3:
                continue
            # Report a supported local patch near its median, without
            # averaging different folds or weighting dense wrist pixels twice.
            median = np.median(patch[:, 1:], axis=0)
            center = patch[np.linalg.norm(patch[:, 1:]-median, axis=1).argmin()]
            cams, spans = [], []
            for cam, p in parts.items():
                near = p[_close(p, center)]
                if len(near) < 6 or np.sum(abs(near[:, 0]) <= 8) < 3:
                    continue
                cams.append(cam)
                if _spans(p, center):
                    spans.append(cam)
            if not cams:
                continue
            _, y, z = center
            rank = (-len(spans), -len(cams), np.hypot(y-np.clip(y, 0, length), z))
            if best is None or rank < best:
                best = rank
                reading = [round(float(y)), round(float(z)), cams, spans]
    return reading


def observe(yellow, length):
    """Take per-camera [right, along, normal] yellow arrays and hand length in m."""
    length = float(length)*1000
    views = {}
    for cam, points in sorted(yellow.items()):
        p = np.asarray(points, float)*1000
        x, y, z = p.T
        near = np.hypot(y-np.clip(y, 0, length), z) < 150
        views[int(cam)] = p[near & (abs(x) <= 26)]
    above = _stripe(views, 1, length)
    below = _stripe(views, -1, length)
    bridge = None
    if above and below:
        for part in _parts(np.vstack(list(views.values()))):
            if (np.sum(abs(part[:, 2]) <= 20) >= 3 and
                    all(_close(part, [0, *reading[:2]]).any() for reading in (above, below))):
                bridge = True
                break
    return dict(above=above, below=below, bridge=bridge)
