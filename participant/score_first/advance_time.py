"""A 20 Hz practice clock driven only by public advance decision packets.

Evaluate before the last possible 80-tick dispatch. Each gain earns 30 s once,
up to 150 s. The 15 mm gain and 10 mm retreat bounds mirror side balance. Compare
a 6–10 s baseline with the final 2 s, and demand a further 4 mm since 3–5 s ago
to reject old gains followed by a plateau. These are practice heuristics.
"""
from collections import deque
from math import isfinite
from statistics import median


SIDES = ("left", "right")  # Wearer's left R0 and right R1.
MILESTONES = tuple(f"{s}_{k}" for s in SIDES for k in ("exit", "upper", "shoulder"))


def _number(x):
    return type(x) in (int, float) and isfinite(x)


def _fresh(dressing, key):
    """The tracker retains old pairs through occlusion. Require a live repeat."""
    pair = (dressing.get("confirmed") or {}).get(key)
    return (isinstance(pair, list) and len(pair) == 2
            and all(type(r.get("step")) is int and len(set(r.get("views", ())) & set(range(5))) >= 2
                    for r in pair)
            and pair[0]["step"] < pair[1]["step"] == (dressing.get("last") or {}).get("step")
            and pair[1] == (dressing.get("pending") or {}).get(key))


def _support(state, dressing, cuff, fresh):
    """Deep arms can hide the original wrist bands. Require both jaw sites."""
    closed = state.get("gripper_close_command", (True, True))
    if (set(state.get("tests") or {}) != set(SIDES) or state.get("elbow_started") is None
            or not state.get("closed", True) or not dressing
            or not isinstance(closed, (list, tuple)) or len(closed) != 2 or not all(closed)
            or dressing.get("transfer") and dressing["transfer"].get("closed") is None):
        return False
    if all(state.get(key) is True for key in (*SIDES, "sustained")):
        return True
    visible = dressing.get("visible") or {}
    for i, side in enumerate(SIDES):
        sites = set(visible.get("cloth", ())).intersection(
            visible.get(f"R{i}", ()), visible.get(side+"_elbow", ()), range(5))
        row = cuff.get(side) or {}
        band = (cuff.get("samples", 0) >= 3 and _number(row.get("hem_minus_elbow_mm"))
                and _number(row.get("blue_minus_elbow_mm")))
        if len(sites) < 2 or not (band or any(k.startswith(side+"_") for k in fresh)):
            return False
    return True


def _warning(cuff):
    balance = cuff.get("balance") or {}
    change = (cuff.get("response") or {}).get("since_decision") or {}
    if (balance.get("retreat") or balance.get("phase") == "protect"
            or any(_number(v) and v < -10 for s in SIDES
                   for v in ((change.get(s) or {}).get(k) for k in ("low_mm", "other_low_mm", "hem_mm")))):
        return "retreat"
    if balance.get("stall") or balance.get("phase") == "stall":
        return "stall"


def _supported_window(rows):
    """Require at least three supported observations covering one second."""
    return (len(rows) >= 3 and rows[-1][0]-rows[0][0] >= 20 and all(r[1] for r in rows)
            and all(b[0]-a[0] <= 20 for a, b in zip(rows, rows[1:])))


def _medians(rows, span):
    if not _supported_window(rows):
        return {}
    result = {}
    for s in SIDES:
        values = [r[2][s] for r in rows]
        if all(map(_number, values)) and max(values)-min(values) <= span:
            result[s] = median(values)
    return result


class AdvanceTime:
    """Use the advance-relative clock, excluding the initial wrist recheck."""

    def __init__(self):
        self.until = 1800
        self._rows = deque()
        self._first = {}
        self._done = False

    def observe(self, relative_step, state):
        step = relative_step
        if type(step) is not int or not 0 <= step <= self.until or self._rows and step < self._rows[-1][0]:
            raise ValueError("Invalid advance step")
        if self._done or self._rows and step == self._rows[-1][0]:
            return None
        dressing = state.get("dressing") or {}
        cuff = dressing.get("cuff_search") or {}
        fresh = [k for k in MILESTONES if _fresh(dressing, k)]
        for k in MILESTONES:
            if k in (dressing.get("confirmed") or {}):
                self._first.setdefault(k, step if self._rows else -1)
        hem = {s: (cuff.get(s) or {}).get("hem_minus_elbow_mm") for s in SIDES}
        self._rows.append((step, _support(state, dressing, cuff, fresh), hem, _warning(cuff)))
        while self._rows[0][0] < step-200:
            self._rows.popleft()
        if step < self.until-80:
            return None

        recent = [r for r in self._rows if step-r[0] <= 40]
        middle = _medians([r for r in self._rows if 60 <= step-r[0] <= 100], 35)
        base = _medians([r for r in self._rows if step-r[0] >= 120], 35)
        now = _medians(recent, 20)
        gain = {s: round(now[s]-base[s], 1) for s in SIDES if s in now and s in base}
        milestone = next((k for k in fresh if step-100 <= self._first[k]), None)
        warning = next((r[3] for r in reversed(recent) if r[3]), None)
        before = self.until
        if not _supported_window(recent):
            reason = "unverified_support"
        elif warning:
            reason = warning
        elif any(now[s]-ref[s] < -10 for ref in (base, middle) for s in now if s in ref):
            reason = "regression"
        elif milestone:
            reason = milestone
            self.until += 600
        elif len(gain) != 2 or len(middle) != 2:
            reason = "insufficient_stable_hems"
        else:
            # Every recent sample must retain at least 10 mm of the measured gain.
            side = next((s for s in SIDES if gain[s] >= 15 and now[s]-middle[s] >= 4
                         and min(r[2][s] for r in recent)-base[s] >= 10), None)
            reason = f"{side}_hem" if side else "no_sustained_gain"
            if side:
                self.until += 600
        extended = self.until > before
        self._done = not extended or self.until == 3000
        return dict(step=step, before_s=before//20, after_s=self.until//20, extended=extended,
                    reason=reason, gain_mm=gain, recent_samples=len(recent))
