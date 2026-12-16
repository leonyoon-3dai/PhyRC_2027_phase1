"""Bounded practice time from public sleeve observations only, at 20 Hz."""
from collections import deque
from math import isfinite
from statistics import median


def _mm(x):
    return type(x) in (int, float) and isfinite(x)


def _views(ids):
    return {i for i in ids or () if type(i) is int and 0 <= i < 5}


def _geometry(cue, side):
    """The focus gate measures each hem and forearm blue in at least two views."""
    evidence = cue.get("evidence") or {}
    values = []
    for arm in (side, "right" if side == "left" else "left"):
        row = evidence.get(arm) or {}
        h, b = row.get("hem_minus_elbow_mm"), row.get("blue_minus_elbow_mm")
        if len(_views(row.get("views"))) < 2 or not (_mm(h) and _mm(b)):
            return None
        if h < (-100 if arm == side else -145) or b < (-140 if arm == side else -185):
            return None
        values.extend((h, b))
    return tuple(values)


class SleeveTime:
    """Check once before each possible 80-tick final dispatch, up to 120 s."""

    def __init__(self, side):
        if side not in ("left", "right"):
            raise ValueError("Expected a wearer arm")
        self.side = side
        self.until = 1200
        self._rows = deque()
        self._offset = self._first_tip = None
        self._confirmed = self._done = False

    def retarget(self, side):
        """Discard first-arm evidence without replenishing the shared deadline."""
        if side not in ("left", "right") or side == self.side:
            raise ValueError("Expected the opposite arm")
        self.side = side
        self._rows.clear()
        self._offset = self._first_tip = None
        self._confirmed = False

    def _sample(self, step, state):
        side = self.side
        dressing = state.get("dressing") or {}
        cuff = dressing.get("cuff_search") or {}
        cue = cuff.get("exit_focus") or {}
        phase = cue.get("phase")
        evidence = _geometry(cue, side)
        response = cuff.get("response") or {}
        x = (response.get("fist_blue_x_mm") or {}).get(side)
        interval = response.get("since_decision") or {}
        change = interval.get(side) or {}
        gain = change.get("centering_mm")
        last = dressing.get("last") or {}
        start, end = interval.get("start"), interval.get("end")
        visible = dressing.get("visible") or {}
        hand = _views(visible.get(side+"_hand")) & _views(visible.get("cloth"))
        row = dict(step=step, hand=hand, tip=False, geometry=evidence,
                   offset=abs(x) if _mm(x) else None, gain=gain if _mm(gain) else None)
        # The reported view IDs refer to the preceding decision, whose hand
        # visibility was measured then. Require renewed visibility now as well.
        pair = cuff.get("pair") or {}
        if pair.get("protect_first") or pair.get("frozen"):
            return row, "protect"
        if phase == "verify" or side+"_exit" in (dressing.get("confirmed") or {}):
            self._confirmed = True
        if cue.get("side") != side or not evidence or "sleeve" not in dressing.get("allowed", ()):
            return row, "lost_evidence"
        if phase in ("stall", "protect"):
            return row, phase
        if phase not in ("align", "expose"):
            return row, "unverified_interval"
        if not self._rows:
            row["gain"] = None
            return row, None
        previous = self._rows[-1][0]
        if (type(start) is not int or type(end) is not int or last.get("step") != start
                or end-start != step-previous["step"] or not 0 < end-start <= 20):
            return row, "unverified_interval"
        if self._offset is None:
            self._offset = end-step
        if end-step != self._offset:
            return row, "stale_interval"
        lows = [change.get(k) for k in ("low_mm", "other_low_mm")]
        if not all(map(_mm, lows)):
            return row, "unknown_retention"
        if min(lows) <= -10 or _mm(gain) and gain <= -5:
            return row, "regression"
        if change.get("weak_blue") is True:
            return row, "stall"
        report = last.get("report") or {}
        cited = _views(report.get(side+"_views"))
        if (report.get(side+"_exit") == "tip" and len(cited & previous["hand"]) >= 2
                and len(hand) >= 2 and previous["geometry"]):
            row["tip"] = True
            if self._first_tip is None:
                self._first_tip = step
        return row, None

    def _review(self, step):
        if self._confirmed:
            return "exit_confirmed", None
        rows = [r for r, _ in self._rows]
        fault = next((why for _, why in reversed(self._rows) if why), None)
        if fault:
            return fault, None
        if len(rows) < 3 or step-rows[0]["step"] < 20:
            return "short_window", None
        # Veto fold jumps and a cumulative retreat even if individual steps
        # were small. Neither an extended jaw nor a hem advance earns time.
        for series in zip(*(r["geometry"] for r in rows)):
            if max(series)-min(series) > 25 or max(series)-series[-1] > 10:
                return "unstable_geometry", None
        if (self._first_tip is not None and self._first_tip >= step-30
                and rows[-1]["tip"] and rows[-2]["tip"]):
            return "new_visible_tip", None
        offsets = [r["offset"] for r in rows]
        if any(x is None for x in offsets) or any(r["gain"] is None for r in rows[1:]):
            return "unresolved_blue", None
        # The outer medians reject isolated rim jumps. Require an
        # 8 mm net reduction and an actual >=5 mm response in the last second.
        baseline = median(r["offset"] for r in rows if r["step"] <= rows[0]["step"]+10)
        tail = [r for r in rows if r["step"] >= min(step-10, rows[-2]["step"])]
        gain = round(baseline-median(r["offset"] for r in tail), 1)
        if (gain >= 8 and all(baseline-r["offset"] >= 5 for r in tail)
                and offsets[-1]-min(offsets) < 5
                and any(r["gain"] >= 5 for r in rows[1:] if r["step"] >= step-20)):
            return "cuff_centering", gain
        return "no_sustained_progress", gain

    def observe(self, relative_step, state):
        """Return one compact review per eligible horizon. Never modify the packet."""
        step = relative_step
        if (type(step) is not int or not 0 <= step <= self.until
                or self._rows and step < self._rows[-1][0]["step"]):
            raise ValueError("Invalid sleeve practice step")
        if self._done or self._rows and step == self._rows[-1][0]["step"]:
            return None
        self._rows.append(self._sample(step, state))
        while self._rows[0][0]["step"] < step-40:
            self._rows.popleft()
        if step < self.until-80:
            return None
        before = self.until
        reason, gain = self._review(step)
        extended = reason in ("cuff_centering", "new_visible_tip")
        if extended:
            self.until += 600
        self._done = not extended or self.until == 2400
        return dict(step=step, side=self.side, reason=reason, extended=extended,
                    before_s=before//20, after_s=self.until//20,
                    centering_mm=gain, samples=len(self._rows))
