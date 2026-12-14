"""Host observations of yellow band pairs from live public RGB-D.

Use the same 20 mm slices and signed clearances as guide.slot. Keep adjacent
windows, blocked probes and short fragments visible to the operator. None of
these measurements establish a free path, lip identity or wrist retention.
"""
import numpy as np

from participant.score_first import guide, policy

ANGLES = np.deg2rad([0, 15, 30, 40, 50, 60, 65, 90])
NORMALS = np.stack((-np.sin(ANGLES), np.cos(ANGLES)))


def _samples(obs, origin, axes, ends):
    """Yellow samples between two supported jaws in the local wearer axes."""
    half = abs(ends[1, 0])
    if half < .090:
        return
    clouds = []
    for cam in (1, 2, 3, 4):
        yellow = policy.colors(obs, cam)[1]
        points = (policy.cloud(obs, cam, yellow)-origin) @ axes
        # Head and wrist on the same robot are one source of evidence.
        clouds.append(np.column_stack((points, np.full(len(points), cam % 2))))
    p = np.vstack(clouds)
    x, y, z = p[:, :3].T
    t = x/ends[1, 0]
    p = p[(abs(x) < half+.035) & (abs(y-t*ends[1, 1]) < .205)
          & (abs(z-t*ends[1, 2]) < .155)]
    if any(np.sum(np.linalg.norm(p[:, :3]-end, axis=1) < .038) < 5 for end in ends):
        return
    return guide.rim_samples(p)


def _runs(obs, origin, axes, ends):
    """Contiguous resolved slices between two yellow-supported jaws."""
    p = _samples(obs, origin, axes, ends)
    if p is not None:
        yield from _sections(p, abs(ends[1, 0]))


def _sections(p, half):
    bins = np.floor(p[:, 0]/.020+.5)
    n = int((half-.035)/.020)
    run = []
    for i in range(-n, n+1):
        section = guide._rim_section(p[bins == i], NORMALS)
        if run and (section is None or np.linalg.norm(section[0]-run[-1][0], axis=1).max() > .053):
            yield i-len(run), run
            run = []
        if section is not None:
            run.append(section)
    if run:
        yield n+1-len(run), run


def _window(start, parts):
    """Intersect the signed intervals across all slices before measuring."""
    mid, bounds, agree = map(np.asarray, zip(*parts))
    high, low = bounds[:, 0].min(0), bounds[:, 1].max(0)
    gaps = high-low
    k = 1+np.argmax(gaps[1:-1]-.012*abs(ANGLES[1:-1]-ANGLES[2]))
    x = .020*(start+(len(parts)-1)*.5)
    # Mean of the two band medians per slice. Recenter the probe on the
    # limiting inner edges, as they can be far from the mean band positions.
    lips = np.column_stack((np.full(2, x), mid.mean(0)))
    center = lips.mean(0)
    normal = NORMALS[:, k]
    center[1:] += normal*((high[k]+low[k])*.5-center[1:] @ normal)
    return dict(center=center, lips=lips, span=.020*len(parts), support=agree.mean(),
                angle=ANGLES[k], gap=gaps[2], tilted=gaps[k])


def _windows(obs, jaws, front, axes):
    origin = jaws.mean(0)
    for start, run in _runs(obs, origin, axes, (jaws-origin) @ axes):
        # Include all hand-width windows. Also show local 40 mm pairs to
        # expose folds and pinches. A lone slice is only a visible fragment.
        widths = (len(run),) if len(run) < 4 else (4, 5, 6, 2)
        for width in widths:
            for offset in range(len(run)-width+1):
                w = _window(start+offset, run[offset:offset+width])
                probe = dict(center=origin+axes @ w["center"], angle=w["angle"])
                w["clear"] = guide.clear_probe(obs, policy, probe, front)
                w["geometry"] = bool(guide.viable(w))
                yield w


def _priority(w, tips):
    # A clear and supported 80 mm pocket can disappear in a broader fit.
    # Break sub-mm ties by proximity to either tip, avoiding a bias toward
    # the first (leftmost) few slices of a uniformly open band.
    return (w["geometry"] and w["clear"], w["geometry"], w["span"] >= .080,
            w["support"] >= .60, round(w["tilted"], 3), round(w["gap"], 3),
            w["support"], -np.linalg.norm(tips-w["center"], axis=1).min(), w["span"])


def _mm(value):
    return np.round(1000*np.asarray(value), 1).tolist()


def observe(obs, jaws, limbs, front):
    """At most four distinct windows ordered from wearer left to right.

    Use the nearest estimated fingertip for both lip offsets and the wrist
    on that same side. Lip coordinates are band midpoints (wearer-facing
    or high first), not tracked points. An empty list means unresolved.
    """
    if (limbs is None or not np.isfinite(limbs).all() or not np.isfinite(jaws).all()
            or not np.isfinite(front).all()):
        return {"windows": []}
    axes = np.column_stack((np.cross(front, guide.UP), front, guide.UP))
    anchors = (limbs-jaws.mean(0)) @ axes
    selected = []
    options = _windows(obs, jaws, front, axes)
    for w in sorted(options, key=lambda w: _priority(w, anchors[:, 0]), reverse=True):
        if all(abs(w["center"][0]-a["center"][0]) >= .019 for a in selected):
            selected.append(w)
            if len(selected) == 4:
                break
    rows = []
    for w in sorted(selected, key=lambda item: item["center"][0]):
        center = w["center"]
        side = np.linalg.norm(anchors[:, 0]-center, axis=1).argmin()
        tip, wrist = anchors[side, :2]
        rows.append(dict(nearest_tip=guide.SIDES[side], center_minus_tip_W=_mm(center-tip),
                         center_minus_wrist_W=_mm(center-wrist), lips_minus_tip_W=_mm(w["lips"]-tip),
                         span=round(1000*w["span"]), signed_gap_30deg=_mm(w["gap"]),
                         incline_deg=round(np.rad2deg(w["angle"])), inclined_gap=_mm(w["tilted"]),
                         two_robot_fraction=round(float(w["support"]), 2),
                         depth_probe_clear=w["clear"], geometry_ok=w["geometry"]))
    return {"windows": rows}
