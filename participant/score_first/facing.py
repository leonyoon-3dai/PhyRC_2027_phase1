"""Public RGB-D test for a hem opening facing the wearer, in metres."""
from typing import NamedTuple

import numpy as np
from scipy.spatial import cKDTree

UP = np.array([0., 0., 1.])
ANGLE = np.deg2rad(30.)
RAY = np.array([np.cos(ANGLE), np.sin(ANGLE)])  # wrist -> tip, in (front, up)
ACROSS = np.array([-RAY[1], RAY[0]])
THETA = np.deg2rad(np.arange(0, 180, 15))
NORMALS = np.stack((-np.sin(THETA), np.cos(THETA)))


class Section(NamedTuple):
    edges: np.ndarray  # lower, upper free edges in (front, up)
    normal: np.ndarray  # signed by blue-to-yellow direction on both lips
    low: float
    high: float
    left: float
    right: float


def _lip(p, body):
    """Return the free edge and blue-to-yellow direction of one visible band."""
    if len(p) < 6:
        return None
    if np.max(np.diff(np.sort(p[:, 1:3], axis=0), axis=0)) > .017:
        return None
    # The wrist and head of the same robot are a single source.
    a, b = (p[p[:, 3] == i, :3] for i in (0, 1))
    if min(len(a), len(b)) < 3:
        return None
    matched = [v[cKDTree(u).query(v)[0] < .012, 0] for u, v in ((a, b), (b, a))]
    if min(map(len, matched)) < 3:
        return None
    left, right = max(x.min() for x in matched), min(x.max() for x in matched)
    if right-left < .008:
        return None

    d, idx = body.query(p[:, :3])
    lo, hi = np.quantile(d, [.2, .8])
    near, far = d <= lo, d >= hi
    if d.min() > .010 or np.median(d[near]) > .014 or np.median(d[far]) < .018:
        return None
    edge = np.median(p[far, 1:3], axis=0)
    root = np.median(p[near, 1:3], axis=0)
    if np.linalg.norm(edge-root) < .014 or len(np.unique(idx[near])) < 3:
        return None
    blue = np.median(body.data[idx[near], 1:3], axis=0)
    return edge, edge-blue, left, right


def _section(p, body):
    """Resolve the two lips independently of the proposed entry direction."""
    if len(p) < 12:
        return None
    proj = p[:, 1:3] @ NORMALS
    steps = np.diff(np.sort(proj, axis=0), axis=0)
    k, d = np.unravel_index(steps.argmax(), steps.shape)
    if steps[k, d] < .016:
        return None
    order = proj[:, d].argsort()
    pair = [p[order[:k+1]], p[order[k+1:]]]
    lips = [_lip(a, body) for a in pair]
    if any(lip is None for lip in lips):
        return None

    # Use actual height order, including a far lip above the near one.
    # Depth order becomes unstable for an almost vertical opening.
    edges, outward, left, right = map(np.array, zip(*lips))
    if edges[0, 1] > edges[1, 1]:
        edges = edges[::-1]
        pair.reverse()
    dy, dz = edges[1]-edges[0]
    if np.hypot(dy, dz) < .016:
        return None
    normal = np.array([-dz, dy])/np.hypot(dy, dz)
    if outward.sum(axis=0) @ normal < 0:
        normal = -normal
    if min(outward @ normal) < .008:
        return None
    lower, upper = pair
    low = (lower[:, 1:3] @ ACROSS).max()
    high = (upper[:, 1:3] @ ACROSS).min()
    return Section(edges, normal, low, high, left.max(), right.min())


def sections(obs, geo, jaws, front, short=False):
    """Yield each 20 mm slice, including away-facing and overlapping cases.

    Missing support yields None. For resolved slices high-low is signed
    clearance, and normal @ RAY is negative for a mouth facing the arm.
    """
    axes = np.column_stack((np.cross(front, UP), front, UP))
    origin = jaws.mean(0)
    ends = (jaws-origin) @ axes
    half = abs(ends[1, 0])
    if not np.isfinite(ends).all() or half < (.090 if short else .105):
        return
    blue, yellow = [], []
    for cam in (1, 2, 3, 4):
        for mask, parts in zip(geo.colors(obs, cam)[:2], (blue, yellow)):
            p = (geo.cloud(obs, cam, mask)-origin) @ axes
            x, y, z = p.T
            # Follow the line between the jaws as one end is lifted or led.
            t = x/ends[1, 0]
            p = p[(abs(x) < half+.035) & (abs(y-t*ends[1, 1]) < .225)
                  & (abs(z-t*ends[1, 2]) < .170)]
            parts.append(np.column_stack((p, np.full(len(p), cam % 2))))
    p = np.vstack(yellow)
    body = cKDTree(np.vstack(blue)[:, :3])
    if body.n < 3 or any(np.sum(np.linalg.norm(p[:, :3]-e, axis=1) < .038) < 5 for e in ends):
        return

    bins = np.floor(p[:, 0]/.020+.5)
    n = int((half-.035)/.020)
    for i in range(-n, n+1):
        yield _section(p[bins == i], body)


def slot(obs, geo, jaws, front, short=False):
    """Select a straight 30 degree approach, subject to a separate path check.

    Both robots must resolve both yellow lips in every consecutive section.
    gap and tilted coincide because the entry ray is fixed. No wrist verdict.
    """
    return select(sections(obs, geo, jaws, front, short), jaws, front)


def select(parts, jaws, front):
    """Share the signed sections between live selection and offline counts."""
    axes = np.column_stack((np.cross(front, UP), front, UP))
    run = []
    result = best = None
    for sec in parts:
        if sec is None or sec.normal @ RAY > -.70 or sec.high-sec.low < .016:
            run.clear()
            continue
        if run and np.linalg.norm(sec.edges-run[-1].edges, axis=1).max() > .035:
            run.clear()
        run.append(sec)
        low, high = sec.low, sec.high
        for count, prev in enumerate(reversed(run[-6:]), 1):
            low, high = max(low, prev.low), min(high, prev.high)
            span, gap = sec.right-prev.left, high-low
            if gap < .016:
                break
            x = (prev.left+sec.right)/2
            rank = (round(gap, 4), round(span, 4), -abs(x))
            if span < .080 or (best is not None and rank <= best):
                continue
            # Center on the free edges along the ray and in the intersection
            # of the signed clear intervals across the entire lateral span.
            yz = np.mean([item.edges for item in run[-count:]], axis=(0, 1))
            yz += ACROSS*((low+high)/2-yz @ ACROSS)
            center = np.array([x, *yz])
            best = rank
            result = dict(center=jaws.mean(0)+axes @ center, angle=float(ANGLE),
                          tilted=float(gap), gap=float(gap), span=float(span),
                          support=1., cross=True)
    return result
