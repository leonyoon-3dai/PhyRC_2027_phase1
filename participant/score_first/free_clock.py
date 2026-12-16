"""Time earned after independent, simultaneous-release sleeve regrasp."""
from collections import deque
from math import isfinite
from statistics import median


class FreeClock:
    """One 60 s practice, with at most two distinct 30 s extensions."""

    def __init__(self, side):
        if side not in ("left", "right"):
            raise ValueError("Unknown target wrist")
        self.side = side
        self.until = 1200
        self.last = -1
        self._done = False
        self._rows = deque()
        self._tip_seen = False

    def observe(self, step, state):
        if type(step) is not int or not self.last < step <= self.until:
            raise ValueError("Expected increasing sleeve time")
        self.last = step
        if self._done:
            return None
        packet = state["free_sleeve"]
        if packet.get("side") != self.side:
            raise ValueError("Wrong side on release")
        p = packet.get("progress") or {}
        ready = (packet.get("phase") == "thread" and packet.get("grasped") == [True, True]
                 and packet.get("closed") == [True, True] and not packet.get("exit_confirmed")
                 and not packet.get("stalls") and not p.get("regression"))
        if not ready:
            self._rows.clear()
        else:
            offset = p.get("alignment_mm")
            if type(offset) not in (int, float) or not isfinite(offset) or offset < 0:
                offset = None
            new_tip = bool(p.get("new_tip")) and not self._tip_seen
            self._tip_seen |= new_tip
            self._rows.append((step, offset, new_tip, bool(p.get("tip_views"))))
            while self._rows and self._rows[0][0] < step-60:
                self._rows.popleft()
        if step < self.until-80:
            return None
        before = self.until
        rows = list(self._rows)
        gain = None
        reason = "no_sustained_progress"
        if (len(rows) >= 2 and any(r[2] for r in rows if step-r[0] <= 30)
                and all(r[3] for r in rows[-2:])):
            reason = "new_visible_tip"
        elif (len(rows) >= 3 and rows[0][0] <= step-20
              and all(r[1] is not None for r in rows)):
            base = median(r[1] for r in rows if r[0] <= rows[0][0]+10)
            end = [r[1] for r in rows[-2:]]
            gain = round(base-median(end), 2)
            if gain >= 8 and base-max(end) >= 5 and end[1] <= end[0] and rows[0][1]-end[1] >= 8:
                reason = "cuff_centering"
        extend = reason != "no_sustained_progress"
        if extend:
            self.until += 600
        self._done = not extend or self.until >= 2400
        self._rows.clear()
        return dict(step=step, reason=reason, extended=extend, before_s=before//20,
                    after_s=self.until//20, gain_mm=gain)

BAND = ("band-left", "band-right", "lift-left", "lift-right")


def valid_duration(variant, ticks):
    """The verified trace must also reproduce every decision of the public clock."""
    return ticks in (1200, 1800, 2400) or variant in BAND and ticks in (600, 900)


def _median(rows, key):
    xs = [r[key] for r in rows if type(r[key]) in (int, float) and isfinite(r[key])]
    return median(xs) if len(xs) >= 3 else None


def _change(a, b, key):
    start, end = _median(a, key), _median(b, key)
    if start is not None and end is not None:
        return round(end-start, 2)


def movement(step, packet):
    """Keep public state from a decision, without actor text or evaluation data."""
    arm = (packet.get("arms") or {}).get(packet["side"]) or {}
    p = packet["progress"]
    band = packet.get("band") or {}
    return dict(step=step, phase=packet["phase"], rim=arm.get("rim_mm"),
                blue=arm.get("blue_mm"), offset=p.get("alignment_mm"),
                tip=bool(p.get("tip_views") or p.get("new_tip") or packet.get("exit_reports")
                         or packet.get("exit_confirmed")),
                retry=bool(packet["phase"] == "reassess" or band.get("switch")),
                active=packet.get("grasped") == [True, True],
                shift=p.get("blue_shift_mm"), motion=p.get("jaw_motion_mm"),
                clear=len((packet.get("geometry") or {}).get("clear", [])) >= 2)


def plateau(rows):
    """Check 12 s of failed attempts. Give recent real gains their own veto."""
    last = rows[-1]["step"]
    recent = [r for r in rows if last-r["step"] <= 240]
    if (len(recent) < 12 or last-recent[0]["step"] < 200
            or any(r["tip"] for r in recent)):
        return None
    if not any(r["active"] for r in recent):
        # A long failed search may still have just acquired its first grasp.
        if len({r["phase"] for r in recent[-5:]}) == 1 and recent[-1]["phase"] in (
                "recover", "reassess", "choose", "choose_second"):
            return dict(reason="no_grip_after_search", samples=len(recent))
        return None
    if (sum(r["active"] for r in recent) < 10 or not all(r["active"] for r in recent[-4:])
            or not any(r["retry"] for r in recent)):
        return None
    head, tail = recent[:4], recent[-4:]
    if sum(r["clear"] for r in head) <= 1 and sum(r["clear"] for r in tail) >= 3:
        return None
    for block in (recent[-8:-4], head):
        center = _change(block, tail, "offset")
        hem = _change(block, tail, "rim")
        cloth = _change(block, tail, "blue")
        if ((center is not None and center <= -4)
                or (hem is not None and cloth is not None and hem >= 8 and cloth >= 5)):
            return None
    # Missing depth alone cannot signal failure. Require repeated ineffective
    # pulls, or consistently measured lack of alignment improvement.
    misses = sum((r["motion"] or 0) >= 2 and r["shift"] is not None and r["shift"] < 2
                 for r in recent)
    if center is None and misses < 5:
        return None
    return dict(reason="stalled_after_reassessment", samples=len(recent),
                center_change_mm=center, hem_gain_mm=hem, blue_gain_mm=cloth,
                weak_responses=misses)


class BandClock(FreeClock):
    """End only the new practice at 30 or 45 s if two checks find no progress."""

    def __init__(self, side):
        super().__init__(side)
        self.history = deque()
        self.cut = 600
        self.seen_exit = False

    def observe(self, step, state):
        review = super().observe(step, state)
        if self._done or self.cut > 900:
            return review
        packet = state["free_sleeve"]
        self.seen_exit |= bool(packet.get("exit_confirmed") or packet.get("exit_reports"))
        self.history.append(movement(step, packet))
        while self.history[0]["step"] < step-300:
            self.history.popleft()
        if step < self.cut-80:
            return review
        boundary = self.cut
        self.cut += 300
        current = plateau(self.history)
        previous = [r for r in self.history if r["step"] <= step-40]
        if self.seen_exit or not current or not previous or not plateau(previous):
            return review
        self.until = boundary
        self._done = True
        return dict(step=step, extended=False, before_s=60, after_s=boundary//20,
                    gain_mm=None, **current)
