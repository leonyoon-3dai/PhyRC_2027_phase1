"""Advisory evidence for bilateral cuff work. No stage, release or action authority."""
from copy import deepcopy
from math import isfinite


OTHER = {"left": "right", "right": "left"}  # Wearer left R0, right R1.
GUIDANCE = {
    "approach": "Compare both hems after each small adjustment. Check the actual opening in two views.",
    "review": "Pause both draws. Preserve depth and recheck uncertain hem or support in two views.",
    "recover": "Pause draws and hold cap depth. Change view or ease a fold within allowed stages. Recover actual loss.",
    "protect": "Stop both draws. Protect the retreating hem and ease the opposite tension.",
    "stall": "Stop repeating. Check clearance, ease diagonal tension or change roll once. Verify cloth follows.",
    "focus": "Hold cap depth. Free the focus fold, align its opening in two views and check that cloth follows.",
    "hold": "Hold cap depth. Verify the focus gain persists with both wrists supported.",
    "trial": "If aligned in two views, consider one short alternating probe. Brake and reassess both sides.",
}


def _number(value):
    return value if type(value) in (float, int) and isfinite(value) else None


def _hem(row):
    """Reject large changes of the visible fold within the 5 Hz window."""
    span = _number(row.get("hem_range_mm"))
    if row.get("hem_range_mm") is None or span is not None and 0 <= span <= 35:
        return _number(row.get("hem_minus_elbow_mm"))


def _motion(row):
    """Separate poor lateral tracking from travel with little axial response."""
    jaw, dx, blue, hem = (_number(row.get(k)) for k in ("jaw_mm", "jaw_dx_mm", "blue_dx_mm", "hem_mm"))
    quiet = hem is not None and abs(hem) < 4
    return (quiet and dx is not None and abs(dx) >= 6 and blue is not None and abs(blue) < 3,
            quiet and jaw is not None and jaw >= 6)


class SideBalance:
    """One instance per dressing. Steps and response timestamps share the 20 Hz clock."""

    def __init__(self):
        self._step = self._packet = None
        self._cap = self._anchor = self._baseline = None
        self._previous = {}
        self._samples = None
        self._motion = {}
        self._since = None
        self._required = 15

    def _diagnose(self, change):
        stall, retreat, motion = {}, {}, {}
        for side, other in OTHER.items():
            row = change.get(side) or {}
            motion[side] = _motion(row)
            lateral, travel = motion[side]
            prev_lateral, prev_travel = self._motion.get(side, (False, False))
            if lateral and prev_lateral:
                stall[side] = "weak lateral cloth response"
            elif travel and prev_travel:
                stall[side] = "jaw travel with little hem change"
            lows = (row.get("low_mm"), row.get("hem_mm"), (change.get(other) or {}).get("other_low_mm"))
            minimum = min((_number(v) for v in lows if _number(v) is not None), default=0)
            if minimum < -10:
                retreat[side] = -minimum
        self._motion = motion
        return stall, retreat

    def observe(self, step, cuff, *, supported=True):
        """Use fresh decision boundaries only. Repeated packet reads never advance a hold."""
        if type(step) is not int or step < 0 or self._step is not None and step < self._step:
            raise ValueError("Expected increasing nonnegative decision steps")
        if step == self._step:
            return deepcopy(self._packet)
        cuff = cuff or {}
        change = (cuff.get("response") or {}).get("since_decision") or {}
        samples = cuff.get("samples")
        # A restarted 5 Hz window can hide a gap between two valid decisions.
        restart = (type(samples) is int and self._samples is not None and samples < self._samples)
        if restart:
            self._motion = {}
        if self._step is None or change.get("start") != self._step or change.get("end") != step:
            change = {}
        stall, retreat = self._diagnose(change)
        hem = {s: _hem(cuff.get(s) or {}) for s in OTHER}
        if "samples" in cuff and (type(samples) is not int or samples < 3):
            hem = dict.fromkeys(OTHER)
        self._samples = samples if type(samples) is int else None
        # An isolated jump between decisions can move the estimator to another fold.
        stable = {s: h for s, h in hem.items() if h is not None
                  and abs(h-self._previous.get(s, h)) <= 35}
        if self._cap is None:
            near = [s for s in stable if stable[s] >= -10]
            if len(near) == 1 or len(near) == 2 and abs(stable["left"]-stable["right"]) >= 5:
                self._cap = max(near, key=stable.get)
                self._anchor = stable[self._cap]
        cap = self._cap
        focus = OTHER.get(cap)
        ready = len(stable) == 2
        if ready and cap and self._baseline is None and not retreat:
            # Never draw the lagging side before a usable pre-switch measurement.
            self._baseline = stable[focus]
        gain = loss = None
        if cap in stable:
            loss = max(0, round(self._anchor-stable[cap], 1))
            if loss > 10:
                retreat[cap] = max(loss, retreat.get(cap, 0))
        if focus in stable and self._baseline is not None:
            gain = round(stable[focus]-self._baseline, 1)

        # Use the worst intermediate sampled hem as well as both endpoint readings.
        floors = {}
        for side in self._previous.keys() & stable.keys():
            row = change.get(side) or {}
            low, delta = _number(row.get("low_mm")), _number(row.get("hem_mm"))
            if not restart and low is not None and delta is not None:
                floors[side] = min(self._previous[side], stable[side]-delta) + min(0, low)
        eligible = (supported is True and ready and not stall and not retreat
                    and gain is not None and gain >= self._required
                    and len(floors) == 2 and loss <= 10)
        if not eligible:
            self._since = None
        elif (self._since is None or round(floors[focus]-self._baseline, 1) < self._required
              or round(self._anchor-floors[cap], 1) > 10):
            self._since = step
        held = 0 if self._since is None else step-self._since

        if retreat:
            phase = "protect"
        elif stall:
            phase = "stall"
        elif supported is not True:
            phase = "recover"
        elif (not ready or self._step is not None and len(floors) != 2
              or not cap and max(stable.values()) >= -10):
            phase = "review"
        elif not cap:
            phase = "approach"
        elif held >= 10:
            phase = "trial"
            self._required = gain + 15  # Never repeat a trial on the same evidence.
            self._since = None
        elif eligible:
            phase = "hold"
        else:
            phase = "focus"
        self._previous = {s: h for s, h in hem.items() if h is not None}
        self._step = step
        self._packet = dict(phase=phase, cap=cap, focus=focus, baseline_mm=self._baseline,
                            gain_mm=gain, retreat_mm=loss, held_steps=held, trial=phase == "trial",
                            stall=stall, retreat=retreat, guidance="Keep both grips closed. "+GUIDANCE[phase])
        return deepcopy(self._packet)
