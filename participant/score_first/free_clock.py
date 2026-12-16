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
