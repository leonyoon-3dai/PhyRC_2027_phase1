"""Bilateral public RGB-D yellow patches at operator boundaries only.

Use the same public forearm calibration and patches as the 20 Hz depth
monitor. Never rank a pair by which edge is further down the arm. No support,
contact, load, grasp or action decisions are made here.
"""
import math
from numbers import Real

from participant.score_first import forearm_review


GUIDE = (
    'Each hand: estimated fingertip=0, along_mm increases toward elbow, depth_mm=along_mm'
    ' minus wrist_mm. normal_mm is perpendicular up. Upper/lower are yellow patch candidates,'
    ' middle is unresolved. central reaches the axis neighborhood in one camera. near uses'
    ' the hand neighborhood. overlap lists agreeing camera pairs (1/3 R0, 2/4 R1).'
    ' skew_mm=lower minus upper ALONG the arm, never aperture. delta_mm compares sole'
    ' near-central samples since previous_at with unchanged camera evidence. Even matching'
    ' samples may switch folds. Verify in images before inferring motion. Null means unresolved.'
    ' No force, passage or support follows. Legacy left_probe_mm=[upper along,lower along,wrist]'
    ' selects the first qualifying ordered pair and may differ.'
)
SIDES = ('right', 'left')
EDGES = ('upper', 'lower')


def _number(v):
    return isinstance(v, Real) and not isinstance(v, bool) and math.isfinite(v)


def _empty(wrist=None):
    return dict(wrist_mm=wrist, upper=[], lower=[], middle=[], skew_mm=None,
                delta_mm=dict(upper=None, lower=None))


def _point(along, normal, wrist, cameras, overlap, central):
    # Same local radius as hand_evidence. Retain distant patches in the
    # output, but never subtract distant trim as a prospective wrist edge.
    distance = math.hypot(max(0, -along, along-wrist), normal)
    return dict(along_mm=float(along), depth_mm=round(float(along-wrist), 1),
                normal_mm=float(normal), cameras=sorted(int(c) for c in cameras),
                overlap=sorted([int(a), int(b)] for a, b in overlap),
                central=bool(central), near=distance < 150)


def _unique(hand, edge):
    options = [p for p in hand[edge] if p['near'] and p['central']]
    return options[0] if len(options) == 1 else None


def _measure(surface, previous):
    wrist = surface['wrist']
    hand = _empty(int(wrist))
    for patch in surface['patches']:
        y, z = patch['yz']
        cameras = patch['cameras']
        # Never join two fragments on different cameras to infer a central
        # span. A single view is retained and explicitly has no overlap.
        central = any(c[0] <= 8 and c[1] >= -8 and c[4] >= 6 for c in cameras.values())
        edge = 'upper' if z >= 18 else 'lower' if z <= -18 else 'middle'
        hand[edge].append(_point(y, z, wrist, cameras, patch['overlap'], central))
    for edge in (*EDGES, 'middle'):
        hand[edge].sort(key=lambda p: (p['along_mm'], p['normal_mm'], p['cameras']))
    upper, lower = (_unique(hand, k) for k in EDGES)
    if upper and lower:
        hand['skew_mm'] = round(lower['along_mm']-upper['along_mm'], 1)
    if previous and previous['wrist_mm'] == wrist:
        for edge in EDGES:
            before, now = _unique(previous, edge), _unique(hand, edge)
            if (before and now and before['cameras'] == now['cameras']
                    and before['overlap'] == now['overlap']):
                hand['delta_mm'][edge] = round(now['along_mm']-before['along_mm'], 1)
    return hand


def _fallback(actual):
    """Only selected central samples exist before calibration. No pairing."""
    wearer = (actual or {}).get('wearer') or {}
    result = {side: _empty() for side in SIDES}
    if wearer.get('source') != 'reset':
        return result
    for side in SIDES:
        surface = (wearer.get('hand_surfaces') or {}).get(side) or {}
        wrist = surface.get('wrist_at')
        if not _number(wrist) or wrist <= 0:
            continue
        hand = result[side] = _empty(float(wrist))
        for edge, name in zip(EDGES, ('above', 'below')):
            part = (surface.get('center') or {}).get(name)
            if not isinstance(part, (list, tuple)) or len(part) < 3:
                continue
            y, z, cams = part[:3]
            if (_number(y) and _number(z) and isinstance(cams, list) and cams
                    and all(type(c) is int and 1 <= c <= 4 for c in cams)):
                hand[edge].append(_point(y, z, wrist, cams, [], True))
    return result


class Observer:
    """Run-local comparison, including held wrists, with no inherited history."""
    def __init__(self):
        self.last = None

    def observe(self, step, obs, depth, actual=None):
        previous = self.last
        if previous and previous['at'] == step:
            return previous
        if previous and step < previous['at']:
            previous = None
        source = 'forearm'
        try:
            axes = getattr(depth, '_axes', None)
            profiles = getattr(depth, '_profiles', None)
            if axes is None or profiles is None or len(axes) != 2 or len(profiles) != 2:
                source = 'uncalibrated'
                hands = _fallback(actual)
            else:
                views = dict(forearm_review._views(obs))
                prior = previous if previous and previous['source'] == source else {}
                hands = {s: _measure(forearm_review._side(views, axis, profile), prior.get(s))
                         for s, axis, profile in zip(SIDES, axes, profiles)}
        except (ValueError, KeyError, AttributeError, TypeError, IndexError, ArithmeticError):
            # Missing optional evidence must not grant a hold or make the
            # live movement guards depend on a diagnostic measurement.
            source, hands = 'unavailable', {s: _empty() for s in SIDES}
        self.last = dict(at=step, previous_at=previous['at'] if previous else None,
                         source=source, guide=GUIDE, **hands)
        return self.last
