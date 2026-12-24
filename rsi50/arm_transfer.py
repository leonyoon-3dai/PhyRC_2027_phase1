"""Advisory public observations only. Never authorize a stage, grip or motion."""
import math
from numbers import Real

import numpy as np

from . import transfer_lessons


def _get(v, i):
    if isinstance(v, (list, tuple, np.ndarray)) and getattr(v, 'ndim', 1) and 0 <= i < len(v):
        value = v[i]
        return value.item() if isinstance(value, np.generic) else value


def _number(x):
    return isinstance(x, Real) and not isinstance(x, bool) and math.isfinite(x)


def _vec(v):
    return isinstance(v, (list, tuple, np.ndarray)) and getattr(v, "ndim", 1) == 1 and len(v) == 3 and all(map(_number, v))


def _axis(w, i):
    a = _get(w.get('wrists_right_left_W'), i)
    b = _get(w.get('elbows_right_left_W'), i)
    if _vec(a) and _vec(b):
        d = [float(y)-float(x) for x,y in zip(a,b)]
        norm = math.hypot(*d)
        if norm:
            return [x/norm for x in d]


def _travel(goal, measured, axis):
    def project(v):
        if axis and _vec(v):
            return sum(x*y for x,y in zip(axis,v))
    return _compare(project(goal), project(measured))


def _compare(target, actual):
    error = target-actual if _number(target) and _number(actual) else None
    return [round(float(x), 1) if _number(x) else None for x in (target, actual, error)]


def _manual_extension(last, j, end):
    # Nominal full manual stroke only. A clipped or delegated action may
    # have sent a different command, so don't reconstruct its goal.
    jaw = last.get('jaw_goal_W_mm')
    feed = last.get('r0_feed_W_mm_roll_deg')
    if ((jaw is not None and np.size(jaw)) or (feed is not None and np.any(feed))
            or last.get('use_pickup_transport') or not _number(last.get('at'))):
        return None
    total = 0
    until = last['at']
    for s in last.get('segments') or []:
        v = _get(_get(s.get('robots'),j),4)
        if not _number(v) or not _number(s.get('steps')):
            return None
        total += s['steps']*v*1210/20
        until += s['steps']
    if until == end and until > last['at']:
        return total


def _mapping(w):
    sections = w.get('tip_sections') or {}
    ids = [(sections.get(s) or {}).get('jaw') for s in ('right','left')]
    jaws = w.get('jaw_W')
    if all(_vec(_get(jaws,i)) for i in (0,1)):
        if jaws[0][0] == jaws[1][0]:
            return None
        right = int(jaws[1][0] > jaws[0][0])
        if any(j and j != f'R{i}' for j,i in zip(ids,(right,1-right))):
            return None
        return right,1-right
    if ids in (['R0','R1'], ['R1','R0']):
        return tuple(int(j[1]) for j in ids)


def _samples(packet, w, side):
    h = (packet.get('wrist_transition') or {}).get(side) or {}
    rim = []
    for name in ('upper','lower'):
        patches = h.get(name) or []
        near = [p for p in patches if p.get('central') and p.get('near')]
        depth = near[0].get('depth_mm') if len(near) == 1 else None
        rim.append([round(float(depth),1) if _number(depth) else None, len(near),len(patches)])
    surface = (w.get('hand_surfaces') or {}).get(side) or {}
    blue = surface.get('blue_wrist')
    wrist = surface.get('wrist_at')
    panel = None
    if all(_number(x) for x in (wrist,_get(blue,1),_get(blue,2))):
        panel = [round(float(blue[1])-float(wrist),1), round(float(blue[2]),1)]
    out = dict(yellow=rim, blue=panel)
    # A section can leave the hand radius while remaining on the forearm.
    # Preserve competing patches. Do not silently promote a distant lip.
    far = {}
    for edge in ('upper','lower'):
        samples = [[p['depth_mm'],p.get('normal_mm'),p.get('cameras',[])]
                   for p in h.get(edge,[]) if p.get('central') and p.get('near') is False
                   and _number(p.get('depth_mm')) and p['depth_mm']>0]
        if samples:far[edge] = samples
    if far:out['far_rim'] = far
    return out


def roll_stops(packet):
    """Negative roll is exhausted at the observed wrist stop. Never infer jaw
    assignment from the lane or assume that a stale parent pose persists."""
    actual = packet.get('actual') or {}
    pair = actual.get('wrist_yaw_pitch_roll_deg')
    stops = set()
    mapping = _mapping(actual.get('wearer') or {})
    progress = packet.get('forearm_progress') or {}
    if mapping:
        for side,j in zip(('right','left'),mapping):
            if not _number(_get(_get(pair,j),2)) and (progress.get(side) or {}).get('outward_limit') is True:
                stops.add(j)
    for j in range(2):
        roll = _get(_get(pair,j),2)
        if _number(roll) and roll <= -65:stops.add(j)
    return sorted(stops)


def roll_error(packet,d):
    """Challenge a move into a known stop. A preceding positive roll may
    provide travel. Never suppress a new direction, retreat or branch."""
    if d.get('close_run') or d.get('use_pickup_transport'):return
    for j in roll_stops(packet):
        feed = _get(d.get('r0_feed_W_mm_roll_deg'),3) if j==0 else None
        requests = [feed] + [_get(_get(s.get('robots'),j),7) for s in d.get('segments',[])]
        first = next((v for v in requests if _number(v) and v),0)
        if first < 0:
            return (f'R{j} already at negative roll stop. Remove the ineffective negative roll, '
                    'keep other safe components or change the contact. Recheck actual travel.')


def context(packet, history, lane):
    phase = packet.get('stage')
    if phase not in ('wrists','arms','grasp','sleeves','head','finish') and not (
            phase in ('check','align','enter') and transfer_lessons.route(packet,lane)):
        return {}
    w = (packet.get('actual') or {}).get('wearer') or {}
    if w.get('source') != 'reset':
        return {}
    closed = [_get(_get(packet.get('closed'), i),0) for i in (0,1)]
    closed = [bool(x) if x in (0,1) else None for x in closed]
    prior_open = any(_number(v) and v < -.5 for d in reversed(history or [])
                     if d.get('stage') in ('wrists','arms','grasp','sleeves','head','finish')
                     for seg in d.get('segments') or [] for row in seg.get('robots', ())
                     for v in [_get(row,8)])
    last = (history or [{}])[-1]
    start = last.get('at')
    end = packet.get('step')
    motion = (packet.get('executed_motion') or {}).get('actual') or {}
    track = packet.get('last_translation') or {}
    # The last guarded waypoint can be shorter than the entire decision.
    guided = (track.get('event') == 'observed' and track.get('at') == end and
              _number(start) and _number(end) and _number(track.get('from_step'))
              and start <= track['from_step'] < end)
    if guided:
        start = track['from_step']
    measured = track.get('actual_W_mm') if guided else motion.get('jaws_W_mm')
    goals = track.get('target_W_mm') if guided else None
    mapping = _mapping(w)
    out = dict(from_step=int(start) if _number(start) else None, open_requested_before=prior_open,
               guide='mm. Current lateral jaw assignment, check for crossing. elbow (+toward elbow) and '
                     'X (+W right), extension = [nominal goal,actual,goal-actual], tool only. Yellow upper/lower = '
                     '[unique central near depth from wrist,near central count,total]. Blue wrist = '
                     '[depth from wrist,normal up]. Separate samples, no tracked fold, load or support proof.')
    for i,side in enumerate(('right','left')):
        row = out[side] = _samples(packet,w,side)
        if not mapping:
            continue
        j = mapping[i]
        g, m = _get(goals,j), _get(measured,j)
        row.update(jaw=f'R{j}', elbow=_travel(g,m,_axis(w,i)), X=_compare(_get(g,0),_get(m,0)))
        # Extension is a joint measurement over the full decision interval.
        ext = _get(motion.get('arm_extension'),j)
        if _number(ext) and start == last.get('at'):
            row['extension'] = _compare(_manual_extension(last,j,end) if not guided else None,ext)
    # Finger origin spacing measures pad travel, not contact or force.
    spacing = packet['actual'].get('finger_origin_spacing')
    delta = (packet.get('last_motion') or {}).get('spacing_change')
    if all(_number(_get(spacing,j)) for j in (0,1)):
        out['finger_origin_mm_R0_R1'] = [_get(spacing,j) for j in (0,1)]
        if all(_number(_get(delta,j)) for j in (0,1)):
            out['spacing_delta_since_decision_mm'] = [_get(delta,j) for j in (0,1)]
    out['plan'] = transfer_lessons.plan(packet,history,lane,closed,prior_open,out)
    if any('far_rim' in out[s] for s in ('left','right')):
        out['far_guide']='far_rim = central beyond hand radius [depth from wrist, normal, cameras]. Verify fold continuity.'
    if packet.get('forearm_progress'):
        out['progress_rule']=('Compare forearm_progress.change and stripes to the last motion. Use '
                              'cumulative_change to protect gains, never as evidence a repeated move works. '
                              'blue is resampled nearest wrist. A missing lower edge is inconclusive. '
                              'No opening without independent unloading proof.')
    stops = roll_stops(packet)
    if stops:out['no_negative_roll']=[f'R{j}' for j in stops]
    return out
