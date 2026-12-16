"""Single-sleeve practice from fresh public measurements. The actor selects every action."""
from collections import deque
from math import isfinite

import numpy as np

from . import cuff_window
from .cuff_search import ResponseDressing
from .cuff_window import SIDES, _mm

VARIANTS = ("exit-left", "exit-right")


def _side(variant):
    if variant not in VARIANTS:
        raise ValueError("Unknown sleeve focus")
    return SIDES[VARIANTS.index(variant)]


def briefing(variant):
    side = _side(variant)
    other = SIDES[1-SIDES.index(side)]
    return f"""This 60 s (1200 tick) single-sleeve exercise may gain up to two 30 s extensions
for measurable progress. Use resume.remaining_s. Do not wait for extra time.
This exercise takes precedence over pocket,
alternating pulls, local_probe and later dressing instructions. Work ONLY on the
wearer's {side} fist through its OWN blue sleeve. R0 serves wearer left, R1 right.
Keep the original tested hand as lead, even when working on the other arm.
Keep both jaws closed. Protect the seated {other} arm at its current depth.
Inspect the actual cloth on BOTH forearms in two views. Replay conveys no visual
reports. Never infer elbow passage, support or exit from time or from a search cue.
Use dressing.cuff_search.exit_focus and the allowed stages. If sleeve is enabled,
start working now, even with elbows visibly short. Report short honestly. Never
wait for a 10 mm elbow threshold or for the historical wrist bands to reappear.
Find the distinct {side} blue opening. The fist is fixed. Bring the opening to
the fist with one small coordinated height, lateral or roll adjustment per turn.
Brake drift. Ease diagonal tension just enough to free the fold. Keep both draw
depths while exposing it. If the actual rim aligns and follows, guide it over the
fist in 5–10 mm increments toward the elbow. Recheck both arms after each.
Check response.since_decision and last_probe in mm. Positive hem change is toward
the elbow and positive blue x is wearer right. A blue patch can be a fold.
If the gripper moves but cloth stalls, unload the taut corner first, then try
a different axis or roll to open a fold. If blue follows but misses the fist,
recenter laterally before advancing again. Avoid repeated pivots, idle
holds and forceful pulls. If unclear use review. Recover loss before continuing.
Require two distinct cited views showing fingertips AND wrist outside this same
sleeve with fabric continuing along that arm. Repeat at a new decision. A hand
through the yellow hem, neck, a fold or occlusion cannot count. After confirmation
protect and verify only the {side} exit. No other sleeve, shoulder or releases."""


def _advice(response, side):
    change = (response.get("since_decision") or {}).get(side) or {}
    for key in ("low_mm", "other_low_mm"):
        low = change.get(key)
        if low is not None and low <= -10:
            return "protect", "Stop drawing. Support the retreating arm and undo tension before realigning."
    jaw = change.get("jaw_mm")
    if jaw is not None and jaw < 2:
        return "stall", "Check reach and base drift. Change the small coordinated motion instead of waiting."
    gain = change.get("centering_mm")
    if change.get("weak_blue") or (gain is not None and gain <= -5):
        return "stall", "The blue surface did not follow. Ease diagonal tension and change height or roll."
    if response.get("fist_blue_x_mm", {}).get(side) is None:
        if change and (response["since_decision"]["stage"] == "sleeve"):
            return "stall", "The fist edge remains hidden. Switch from tension to a small local twist or height change."
        return "expose", "Blue near the fist is unresolved. Free the fold locally at fixed depth and inspect."
    return "align", "Align the actual blue rim to the fist. Check both views and both hems before a short draw."


class FocusDressing(ResponseDressing):
    """A fresh bilateral search cue cannot grant elbow, exit or transfer evidence."""

    def __init__(self, progress, variant):
        self.focus = _side(variant)
        super().__init__(progress.reference)
        self.strategy = variant
        self.progress = progress
        self._recent = deque(maxlen=3)

    def observe(self, obs, step):
        self.target = None
        if not super().observe(obs, step):
            self._recent.clear()
            self._frame = None
            return False
        # Discard the plateau policy's side choice. Only this exercise's
        # assigned side can become a target, at a fresh decision boundary.
        self.target = None
        report = self.window.report()
        if not report["samples"]:
            self._recent.clear()
        elif self.window.sampled_hem is not None:
            self._recent.append((step, report))
        return True

    def allowed(self):
        stages = ["review", "recover"]
        if self.target:
            return stages + ["elbow", "sleeve"]
        if self.focus+"_exit" not in self.confirmed:
            stages.append("elbow")
        return stages

    def releases(self, views):
        return []

    def _limits(self, side):
        return (-100, -140) if side == self.focus else (-145, -185)

    def _cue(self, views):
        if not self._frame or self.transfer is not None:
            return None
        obs, step = self._frame
        p = self.progress
        if not (p.closed and p.step == step and p.started is not None and p.started < step
                and set(p.tests) == set(SIDES) and len(self._recent) == 3 and self.window.report()["samples"] >= 3
                and self._recent[-1][0]-self._recent[0][0] == 8
                and 0 <= step-self._recent[-1][0] < 4):
            return None
        # A boundary may lie between the 5 Hz samples. Recheck both hem and
        # forearm blue at that exact observation, including when fist blue is hidden.
        if self.window.sampled_hem is None:
            exact = cuff_window._measure(obs, self.window._arms)
            if exact is None:
                return None
        else:
            exact = None
        evidence = {}
        for i, side in enumerate(SIDES):
            seen = set(views.get("cloth", ())).intersection(
                views.get(f"R{i}", ()), views.get(side+"_elbow", ()), range(5))
            if len(seen) < 2 or not np.isfinite(self._current[i, 0]):
                return None
            row = {"views": sorted(seen)}
            # Search while the hem is still short. The supporting arm may
            # trail the focus arm. These bounds authorize no claim of passage.
            limits = self._limits(side)
            for j, key in enumerate(("hem_minus_elbow_mm", "blue_minus_elbow_mm")):
                values = [r[side][key] for _, r in self._recent]
                if exact is not None:
                    values.append(exact[i, j])
                if (any(v is None or not isfinite(v) for v in values)
                        or min(values) < limits[j] or max(values)-min(values) > 35):
                    return None
                row[key] = _mm(values[-1])
            evidence[side] = row
        return evidence

    def packet(self, views):
        packet = super().packet(views)
        cuff = packet["cuff_search"]
        cue = self._cue(views)
        self.target = None
        if self.focus+"_exit" in self.confirmed:
            phase, action = "verify", "Protect the confirmed exit. Recheck that same cuff without further draw."
        elif cue is None:
            phase, action = "inspect", "Recheck both seated arms and grips. Ease a fold or recover lost support."
        else:
            self.target = self.focus
            phase, action = _advice(cuff["response"], self.focus)
        packet["allowed"] = self.allowed()
        cuff.update(target=self.target, side=self.target, reason=phase,
                    exit_focus=dict(side=self.focus, phase=phase, evidence=cue, guidance=action))
        return packet

    def _exit_evidence(self, side, step, ids, views, eligible, seen, elbow, exit_):
        recent = self.last_probe is not None and self.last_probe[0] == side and 0 <= step-self.last_probe[1] <= 40
        paired = seen and len(ids.intersection(views[side+"_hand"])) >= 2
        return (side == self.focus and paired and exit_ == "through"
                and (recent or side+"_exit" in self.confirmed), exit_ in ("inside", "tip"))

    def command(self, choice, obs, step, views):
        if self._frame is None or step != self._frame[1] or self.progress.step != step:
            raise ValueError("Stale sleeve decision")
        if choice["lead"] != self.progress.lead:
            raise ValueError("Preserve the tested hand as lead")
        if choice["dressing"]["release"] != "none" or any(
                np.float32(row[8]) < -.5 for segment in choice["segments"] for row in segment["action"]):
            raise ValueError("Keep both grips closed")
        if choice["stage"] == "sleeve" and (not self.target or self._cue(views) is None):
            raise ValueError("Unavailable sleeve search")
        super().command(choice, obs, step, views)
        # Close this decision's permission even if the other elbow was also reported past.
        self.target = None


class FreePreparation(FocusDressing):
    """Symmetric pre-release seating check, never a sleeve or elbow credit."""

    def __init__(self, progress, variant):
        if variant not in ("free-left", "free-right", "band-left", "band-right", "lift-left", "lift-right"):
            raise ValueError("Unknown release preparation")
        super().__init__(progress, "exit-"+variant[5:])

    def _limits(self, side):
        # Both forearms need stable cloth in two views. Once the original
        # grip is gone we localize the target again from scratch.
        return -120, -170
