"""Live yellow sections at each estimated wearer tip, independent of rim rank.

Keys are anatomical right and left. jaw_outside is positive when that side's
measured jaw lies farther outward than the tip. jaw_minus_tip_W uses the
same jaw and a signed rightward x on BOTH sides. All vector offsets are in W
(mm, +right, +away from wearer, +up). at_tip20 uses a 20 mm slice centered on
the tip's x. nearest_40_80 uses adjacent 20 mm jaw-grid slices whose combined
center is closer laterally to this tip. edge_minus_tip_x_W is zero within
their nominal span, otherwise the signed offset to its nearer edge.
nearby20 lists independently resolved neighboring slices at W x offsets
-40, -20, +20, +40 mm as [dx, away1, up1, away2, up2, both_robots].
Offsets are relative to the same tip. No interpolation across missing slices.

Lips use nominal slice/window x and observed band medians, wearer-facing or
high first. Gaps are signed inner-edge separations, not distances between
medians. Negative gaps expose overlapping projections. two_robot_fraction
is the fraction of slices corroborated on both bands by both robots. Null
means unresolved, including slice centers within 35 mm of either jaw or
outside the jaws. A split can be a fold. No depth or insertion test here.
"""
import numpy as np

from participant.score_first import guide, rim_observation as rim


def _reading(window, tip):
    return dict(lips_minus_tip_W=rim._mm(window["lips"]-tip),
                signed_gap_30deg=rim._mm(window["gap"]),
                two_robot_fraction=round(float(window["support"]), 2))


def _nearest(runs, tip, other):
    best = None
    for start, run in runs:
        for size in (2, 3, 4):
            for offset in range(len(run)+1-size):
                i = start+offset
                x = .020*(i+(size-1)*.5)
                dx = x-tip[0]
                if abs(dx) > abs(x-other[0]):
                    continue
                # Prefer a span covering the tip, then the closest center.
                rank = (abs(dx) > .010*size, abs(dx), -size)
                if best is None or rank < best[0]:
                    best = rank, dx, i, run[offset:offset+size]
    if best is None:
        return None
    _, dx, i, sections = best
    window = rim._window(i, sections)
    half = window["span"]*.5
    return dict(_reading(window, tip), span=round(2000*half),
                edge_minus_tip_x_W=rim._mm(dx-np.clip(dx, -half, half)),
                incline_deg=round(np.rad2deg(window["angle"])),
                inclined_gap=rim._mm(window["tilted"]))


def observe(obs, jaws, limbs, front):
    """Return both jaw margins even if neither band is resolved."""
    if (limbs is None or not np.isfinite(limbs[:, 0]).all() or not np.isfinite(jaws).all()
            or not np.isfinite(front).all()):
        return None
    axes = np.column_stack((np.cross(front, guide.UP), front, guide.UP))
    origin = jaws.mean(0)
    tips = (limbs[:, 0]-origin) @ axes
    ends = (jaws-origin) @ axes
    half = abs(ends[1, 0])
    p = rim._samples(obs, origin, axes, ends)
    runs = [] if p is None else list(rim._sections(p, half))
    result = {}
    for side, tip in enumerate(tips):
        sign = 1-2*side
        jaw = int(np.argmax(sign*ends[:, 0]))
        direct, nearby = None, []
        if p is not None:
            for offset in (-40, -20, 0, 20, 40):
                x = tip[0]+offset/1000
                if abs(x) > half-.035:
                    continue
                section = guide._rim_section(p[abs(p[:, 0]-x) < .010], rim.NORMALS)
                if section is None:
                    continue
                if offset == 0:
                    direct = _reading(rim._window(x/.020, [section]), tip)
                else:
                    mid, _, agree = section
                    yz = np.rint((mid-tip[1:])*1000).astype(int).ravel().tolist()
                    nearby.append([offset, *yz, int(agree)])
        result[guide.SIDES[side]] = dict(
            jaw=f"R{jaw}", jaw_outside=rim._mm(sign*(ends[jaw, 0]-tip[0])),
            jaw_minus_tip_W=rim._mm(ends[jaw]-tip),
            at_tip20=direct, nearby20=nearby, nearest_40_80=_nearest(runs, tip, tips[1-side]))
    return result
