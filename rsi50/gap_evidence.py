"""Evidence about the original projected openings during a guided stroke.

Only the tip slice can report a visible opening. An occluded tip warrants a
stationary recheck. Neither status establishes depth clearance or support.
"""
import math
from numbers import Real


def _number(x):
    if isinstance(x, Real) and not isinstance(x, bool) and math.isfinite(x):
        return float(x)


def _vector(p, n):
    return isinstance(p, (list, tuple)) and len(p) == n and all(
        _number(x) is not None for x in p)


def _ordered(y1, z1, y2, z2):
    # Median order along the 30-degree normal, never an inner-edge gap.
    return .5 * (y2-y1) + math.sqrt(.75) * (z1-z2) > 0


def _valid_lips(lips):
    return (isinstance(lips, (list, tuple)) and len(lips) == 2
            and all(_vector(p, 3) for p in lips)
            and _ordered(*lips[0][1:], *lips[1][1:]))


def _direct(section):
    tip = section.get('at_tip20')
    if isinstance(tip, dict) and _number(tip.get('two_robot_fraction')) == 1:
        gap = _number(tip.get('signed_gap_30deg'))
        if gap is not None and gap > 0 and 'lips_minus_tip_W' in tip:
            lips = tip['lips_minus_tip_W']
            if not _valid_lips(lips) or any(p[0] != 0 for p in lips):
                return None
        return gap


def _bands(section):
    """Two-robot median pairs relative to this jaw, keyed by tip offset in mm."""
    jaw = section.get('jaw_minus_tip_W')
    rows = section.get('nearby20')
    if not _vector(jaw, 3) or not isinstance(rows, (list, tuple)):
        return {}
    bands = {}
    for row in rows:
        if not _vector(row, 6) or row[-1] != 1:
            continue
        x, y1, z1, y2, z2, _ = row
        if x not in (-40, -20, 20, 40) or x in bands:
            return {}
        if not _ordered(y1, z1, y2, z2):
            return {}
        bands[int(x)] = tuple((x-jaw[0], y-jaw[1], z-jaw[2])
                              for y, z in ((y1, z1), (y2, z2)))
    return bands


def _reference(section):
    jaw = section.get('jaw_minus_tip_W')
    lips = section['at_tip20'].get('lips_minus_tip_W')
    central = None
    if _vector(jaw, 3) and _valid_lips(lips):
        central = tuple(tuple(a-b for a, b in zip(p, jaw)) for p in lips)
    return section.get('jaw'), _bands(section), central


def _compatible(section, reference, probe, evidence):
    """Match adjacent bands to the previous view and to the current probe."""
    jaw, before, _ = reference
    if jaw not in ('R0', 'R1') or section.get('jaw') != jaw:
        return False
    now = _bands(section)
    common = sorted(before.keys() & now.keys())
    # A match has to stay within one 20 mm slice of its last observed
    # jaw-relative position, including simultaneous vertical and depth drift.
    shifts = {x: max(map(math.dist, before[x], now[x])) for x in common}
    evidence['adjacent_x_mm'] = common
    if not common or not min(common) < 0 < max(common):
        return False
    evidence['band_drift_mm'] = round(max(shifts.values()), 1)
    if max(shifts.values()) > 20:
        return False
    # A different nearby fold on the jaw grid cannot substitute for a
    # matching tip-grid neighbor. Use rim_observation._sections' 53 mm
    # continuity bound for medians within one slice.
    lips = probe.get('lips_minus_tip_W')
    if not _valid_lips(lips):
        return False
    _, away, up = section['jaw_minus_tip_W']
    offsets = [(y-away, z-up) for _, y, z in lips]
    for x in common:
        if abs(x) != 20 or any(abs(p[0]-x) > 20 for p in lips):
            continue
        if all(math.dist(p, q[1:]) <= 53 for p, q in zip(offsets, now[x])):
            return True
    return False


class GapEvidence:
    def __init__(self, start_sections):
        self.start = {}
        self.reference = {}
        self.occluded = set()
        for side in ('left', 'right'):
            section = (start_sections or {}).get(side)
            if isinstance(section, dict):
                gap = _direct(section)
                if gap is not None and gap > 0:
                    self.start[side] = gap
                    self.reference[side] = _reference(section)

    def observe(self, sections):
        return {side: self._read(side, (sections or {}).get(side))
                for side in self.start}

    def _read(self, side, section):
        section = section if isinstance(section, dict) else {}
        gap = _direct(section)
        start = self.start[side]
        row = dict(start_mm=start, gap_mm=gap)
        window = section.get('nearest_40_80')
        window = window if isinstance(window, dict) else {}
        centered = (_number(window.get('two_robot_fraction')) == 1
                    and _number(window.get('edge_minus_tip_x_W')) == 0)
        split = _number(window.get('signed_gap_30deg'))
        incline = _number(window.get('inclined_gap'))
        if centered:
            row.update(window_mm=split, inclined_mm=incline)

        if gap is not None:
            if gap <= 0:
                return dict(row, status='lost', reason='tip projection closed')
            if section.get('jaw') != self.reference[side][0]:
                return dict(row, status='unknown', reason='jaw assignment changed')
            # Mirror hem_watch's collapse signal only when the window also
            # resolves a collapse. Missing data alone never establishes loss.
            if (gap < .5*start and centered and incline is not None and
                    split is not None and max(split, incline) < .65*start):
                return dict(row, status='lost', reason='tip and window narrowed')
            current = _reference(section)
            if side in self.occluded:
                # A new positive slice may belong to a different fold. Keep
                # the pre-occlusion reference until the same bands reappear.
                previous = self.reference[side]
                if (not previous[2] or not current[2] or
                        not _compatible(section, previous, section['at_tip20'], row)):
                    return dict(row, status='unknown', reason='return lacks matching neighbors')
                shift = max(map(math.dist, previous[2], current[2]))
                row['tip_drift_mm'] = round(shift, 1)
                if shift > 20:
                    return dict(row, status='unknown', reason='return may be a different fold')
                self.occluded.remove(side)
            self.reference[side] = current
            return dict(row, status='visible', reason='two-robot tip gap')
        if 'at_tip20' not in section or section['at_tip20'] is not None:
            return dict(row, status='unknown', reason='uncorroborated tip')
        if not (centered and split is not None and split > 0
                and incline is not None and incline > 0):
            return dict(row, status='unknown', reason='no confirmed window across tip')
        if not _compatible(section, self.reference[side], window, row):
            return dict(row, status='unknown', reason='adjacent lips not matched')
        self.occluded.add(side)
        return dict(row, status='occluded', reason='tip missing, nearby lips consistent')
