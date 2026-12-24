"""Nominate a new photographed, closed-jaw retention test. Never certify support."""
from contextlib import contextmanager
import numpy as np


def remember(v, packet):
    """A neutral follow-up decision may no longer carry last_translation."""
    move = packet.get('last_translation') or {}
    if (move.get('at') == packet['step'] and isinstance(move.get('from_step'), int)
            and move['from_step'] < packet['step']):
        v.arm.recheck_move = {k: move.get(k) for k in ('at', 'from_step', 'target_W_mm')}


def _tool(move, commands):
    active = np.any(commands, axis=0)
    if active.sum() == 1:
        return int(active.argmax())
    # A guided hold at a zero target can issue small servo corrections.
    # Disambiguate ONLY with a matching target and measured dominance below.
    if not move:
        return
    targets = np.asarray(move.get('target_W_mm'), dtype=float)
    if targets.shape != (2, 3) or not np.isfinite(targets).all():
        return
    intended = np.any(targets != 0, axis=1)
    if intended.sum() == 1 and active[intended.argmax()]:
        return int(intended.argmax())


def candidate(v, packet):
    """Return the last complete probe and its measured fingerprint, if observable.

    Depth can reset on an intermediate frame. Grip continuity, loss boundaries,
    previous actions and jaw positions are independent of that depth counter.
    Neutral and slowing only nominate a review. Visual settling remains mandatory.
    """
    now = packet['step']
    first = max(v.grip_change or 0, *[v.since.get(s, 0) for s in ('left', 'right')])
    raw = dict(v.arm.ring)
    positions = {t: p for t, p, _ in v.frames if t >= first}
    if len(positions) < 3 or max(positions) != now:
        return
    start = now
    while start in positions and raw.get(start) and not any(raw[start]['travel']):
        start -= 1
    end = start
    if end == now or end not in positions or not raw.get(end):
        return
    move = getattr(v.arm, 'recheck_move', None)
    if move and not (move['from_step'] < end <= move['at'] <= now):
        move = None
    while (start in positions and raw.get(start) and any(raw[start]['travel'])
           and not (move and start == move['from_step'])):
        start -= 1
    if start not in positions:
        return
    if move and start != move['from_step']:
        move = None
    ticks = range(start, now + 1)
    if not all(t in positions and raw.get(t) and raw[t]['closed'] == [True, True]
               and not any(raw[t]['release']) for t in ticks):
        return
    j = _tool(move, [raw[t]['travel'] for t in range(start + 1, end + 1)])
    if j is None:
        return
    # Use the same measured precision as the arm audit. Discard blocked
    # targets, passive drift, full recoil and still-accelerating stops.
    mm = np.round(np.asarray([positions[t] for t in ticks], float) * 1000, 3)
    if mm.shape != (len(ticks), 2, 3) or not np.isfinite(mm).all():
        return
    k = end - start
    delta = mm - mm[0]
    distance = np.linalg.norm(delta, axis=2)
    speed = np.linalg.norm(np.diff(mm, axis=0), axis=2)
    if (min(distance[k, j], distance[-1, j]) <= max(distance[:, 1-j])
            or np.dot(delta[k, j], delta[-1, j]) <= 0
            or speed[-1, j] >= max(speed[:k, j])):
        return
    # Same measured probe, even with a longer passive tail or a new command
    # label, must not renew review. Never key on a depth-reset counter.
    key = (first, j, mm[0].tobytes(), mm[k].tobytes())
    proof = dict(at=now, before=start, moved=end, tool=f'R{j}', neutral_from=end+1,
                 moved_mm=round(float(distance[k, j]), 3),
                 retained_travel_mm=round(float(distance[-1, j]), 3))
    return key, proof


@contextmanager
def pictures(v, proof):
    """Prioritize photographed endpoints within the existing image budget."""
    old = v.boundaries
    try:
        v.boundaries = [*old, proof['before'], proof['moved']]
        yield
    finally:
        v.boundaries = old
