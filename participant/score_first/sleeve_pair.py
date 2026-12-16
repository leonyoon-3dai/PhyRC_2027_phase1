"""Two independent robot views of one sleeve. The actor chooses every action."""
import numpy as np

from . import cuff_window, sleeve_views
from .cuff_search import ResponseDressing
from .exit_focus import FocusDressing


VARIANTS = ("pair-left", "pair-right", "grip-left", "grip-right")
SIDES = cuff_window.SIDES


def _side(variant):
    if variant not in VARIANTS:
        raise ValueError("Unknown cooperative sleeve exercise")
    return variant.split("-")[1]


def briefing(variant):
    side = _side(variant)
    i = SIDES.index(side)
    other = SIDES[1-i]
    text = f"""Use support_20hz.resume.remaining_s. This one-cuff-at-a-time exercise takes precedence
over alternating, center, shoulder and neckline tasks. Begin with the wearer's
{side} fist through its own blue sleeve. Keep the tested lead. R{i} tends that
rim. R{1-i} protects the {SIDES[1-i]} hand inside the hem and brings a SECOND view
and measured slack to the same cuff. Keep both forearms seated. Use review if
uncertain, recover any retreat before drawing. Without dressing, keep both closed,
recheck both wrists in sequence and hold for ten intervals before elbow.

Read dressing.cuff_search.pair and its geometry in mm. Use R0 cameras 1,3 and
R1 cameras 2,4. First approach locally together. Brake, orient one camera from
each robot toward the assigned wrist from different angles, then approach in
short compensated steps, one pivot or translation at a time. Keep tools apart.
Check framed, clear, grip_views and jaw_mm. Avoid another distant tug. If a
surface hides the mouth, change viewing angle or ease a fold at fixed depth.
Blue points can be a fold. Only when you see the distinct OWN sleeve rim in both
robots' close images, cite those IDs in the focus arm's views and begin check
with RIM-left for the left sleeve or RIM-right for the right sleeve.
Omit when uncertain. Cite the other arm separately.
Use sleeve only when allowed and the rim still identified. Guide it to the fixed
fist with one short coordinated roll or lateral shift. If it follows, try a
5–10 mm axial stroke. Compare both hems and cloth response before repeating.
Protect any confirmed exit. Report through only after seeing the fingertips AND
wrist outside this same sleeve, cloth continuing up the arm, in two cited views
at two decisions. Hem, neck, folds and occlusion do not count.

Only once, if {side}_exit is confirmed, both arms and grips are secure,
no transfer is active and at least 10 s remain, you may request the other
sleeve. Use review with both tools still, both retained, {side}_exit through
and two current hand citations. Begin check with HANDOFF-{other}. Wait for
pair.focus to change. Follow pair.focus, pair.jaw and pair.anchor each turn.
R0 tends left and R1 right. After handoff protect the first exit with R{i},
keep both jaws closed, find the {other} rim afresh with R{1-i}, and confirm
RIM-{other} before working on that sleeve. Keep checking the first exit in
two views at least every 2 s. On protect_first use review. On frozen, stop
the second attempt and protect the first. No further handoff or extra clock."""
    if variant.startswith("pair-"):
        return text+" Keep both grips closed throughout, release none."
    return text+f"""
Only before any handoff, this grip exercise replaces the neckline regrasp rule with ONE conditional
transfer to the assigned sleeve rim. Never release for the center, collar or
opposite sleeve. Leave neckline and center reports literal. Keep both closed
unless R{i} appears in release_options, both elbows visibly past, both seated
and the same rim still clear. Recheck RIM-{side} and both arm citations.
Use regrasp, release R{i}, a single stationary opening of at most 10 ticks.
Hold R{1-i} fixed and closed until verified. After that always release none.
While open, close immediately on uncertainty, retreat, missing support or
close_now. Issue grip +1 with zero motion. Otherwise inspect, and only if
approach is allowed, repeat RIM-{side} and both citations. Use regrasp for one
straight step toward the rim with R{i}, grip 0,
no rotations, <=10 ticks and <=12 mm total, then check. Close at the rim.
Use stationary review with both grips closed for at least 10 ticks. Only for a fresh visible purchase on
that rim cite two pinch_views and begin check with GRASP-{side}. Confirm again
after 0.5 s. A close command or proximity is insufficient. Recheck both
forearms and support before resuming. Do not attempt a second release."""


def _cross(ids):
    return bool({1, 3}.intersection(ids) and {2, 4}.intersection(ids))


class PairDressing(FocusDressing):
    """Visual assertions come from cited actor reports, never from a blue patch."""

    def __init__(self, progress, variant):
        side = _side(variant)
        super().__init__(progress, "exit-"+side)
        self.strategy = variant
        self.initial = side
        self.handoff_step = getattr(progress, "pair_handoff", None)
        self.request = None
        # A reset cannot restore visual evidence or permit a second switch.
        self.frozen = self.protect_first = self.handoff_step is not None
        if self.frozen:
            self.focus = SIDES[1-SIDES.index(side)]
        self.i = SIDES.index(self.focus)
        self.jaw = f"R{self.i}"
        self.can_trade = variant.startswith("grip-")
        self.scan = None
        self.closing = False
        self.failed = False

    def observe(self, obs, step):
        self.scan = None
        if self.failed or not super().observe(obs, step):
            return False
        if self.transfer is not None and not np.all(obs["gripper_close_command"]):
            # Keep entry history. A planned opening resets CuffWindow and
            # locks all advance stages until support is measured again.
            self._forget("rim", "purchase")
            self.last_probe = None
        if self.transfer is not None and self.transfer["closed"] is not None:
            if not self.window.report()["samples"]:
                self._forget("purchase")
        return True

    def allowed(self):
        if self.protect_first or self.frozen:
            return ["review", "recover"]
        if self.transfer is not None:
            return ["review", "recover"] + (["regrasp"] if self.transfer["closed"] is None else [])
        stages = super().allowed()
        if self.scan and self.scan["release"]:
            stages.append("regrasp")
        return stages

    def releases(self, views):
        if self.handoff_step is None and self.scan and self.scan["release"] and self.transfer is None:
            return [self.jaw]
        return []

    def _paired(self, key):
        return key in self.confirmed and self.confirmed[key][-1] == self.pending.get(key)

    def _tested(self):
        p = self.progress
        if not p.closed or p.started is None or set(p.tests) != set(SIDES):
            return False
        tests = list(p.tests.values())
        return ({t.get("jaw") for t in tests} == {"R0", "R1"}
                and all(0 <= t.get("start", -1) < t.get("end", -1) <= p.started-10
                        and 5 <= t.get("inward_mm", 0) <= 10 for t in tests))

    def _geometry(self, views, cue, response):
        obs, step = self._frame
        g = sleeve_views.measure(obs, self.progress.reference, self.focus)
        data = dict(geometry=g, release=False, approach=False, close_now=False,
                    arm_support=False, rim_views=[], anchor_views=[], pinch_views=[], distance_mm=None)
        t = self.transfer
        if t is not None:
            data["close_now"] = t["closed"] is None
        if not g:
            return data
        i = self.i
        rim = set(g["blue_views"]).intersection(g["framed"], g["clear"], views["cloth"])
        anchor = set(g["grip_views"][1-i]).intersection(views[f"R{1-i}"], views["cloth"])
        pinch = set(g["pinch_views"][i]).intersection(views[self.jaw], views["cloth"])
        data.update(rim_views=sorted(rim), anchor_views=sorted(anchor), pinch_views=sorted(pinch))
        if g["blue_mm"] is None:
            return data
        distance = float(np.linalg.norm(np.subtract(g["offset_mm"][i], g["blue_mm"])))
        if not np.isfinite(distance):
            return data
        data["distance_mm"] = round(distance, 1)
        local = (_cross(rim) and len(anchor) >= 2 and g["gap_mm"] >= 140
                 and g["base_mm"] >= 550 and distance <= 100)
        if t is not None:
            if t["opened"] is not None and local:
                # CuffWindow correctly resets during an opening. Measure
                # both current hems directly, without synthesizing closure.
                rows = cuff_window._measure(obs, self.window._arms)
                drift = np.linalg.norm(np.subtract(g["offset_mm"][1-i], t["anchor_mm"]))
                stable = (drift <= 12 and rows is not None and np.isfinite(rows[:, :2]).all()
                          and np.all(rows[:, 0] >= np.asarray(t["hem_mm"])-10)
                          and np.all(rows[:, 1] >= -90))
                if t["closed"] is None:
                    approach = bool(stable and not self.progress.closed and not self.closing
                                    and step-t["start"] <= 60 and 20 < distance <= t["distance_mm"]+2)
                    data.update(approach=approach, close_now=not approach)
                else:
                    data["arm_support"] = bool(stable and self.progress.closed and len(pinch) >= 2
                        and len(self._recent) == 3 and self._recent[0][0] >= t["closed"]
                        and self._recent[-1][0]-self._recent[0][0] == 8
                        and step-self._recent[-1][0] < 4
                        and all(len(set(views[s+"_elbow"]).intersection(views["cloth"])) >= 2 for s in SIDES))
            return data
        change = (response.get("since_decision") or {}).get(self.focus) or {}
        data["release"] = bool(
            self.can_trade and self.handoff_step is None and not getattr(self.progress, "sleeve_trade_used", False)
            and getattr(self.progress, "pair_until", 0)-step >= 120
            and local and cue and self._tested() and self.focus+"_exit" not in self.confirmed
            and self._paired("rim") and step-self.pending["rim"]["step"] <= 40
            and self.confirmed["rim"][1]["step"]-self.confirmed["rim"][0]["step"] <= 40
            and all(self._paired(s+"_elbow") and cue[s]["hem_minus_elbow_mm"] >= -10
                    and cue[s]["blue_minus_elbow_mm"] >= -75 for s in SIDES)
            and all(change.get(k) is not None and change[k] > -10 for k in ("low_mm", "other_low_mm")))
        return data

    def _exit_evidence(self, side, step, ids, views, eligible, seen, elbow, exit_):
        if self.handoff_step is not None and side == self.initial:
            # A new sighting may refresh a previously established exit,
            # never recreate a contradicted or missing one.
            visible = seen and len(ids.intersection(views[side+"_hand"])) >= 2
            return (visible and exit_ == "through" and side+"_exit" in self.confirmed,
                    exit_ in ("tip", "inside"))
        return super()._exit_evidence(side, step, ids, views, eligible, seen, elbow, exit_)

    def _handoff(self, views):
        if self._frame is None or self.failed or self.transfer is not None:
            return
        obs, step = self._frame
        key = self.initial+"_exit"
        if self.request is not None and self.request < step and self.handoff_step is None:
            age = step-self.request
            self.request = None
            self._response()  # Populate current bilateral measurements for the exact boundary.
            if (age <= 40 and getattr(self.progress, "pair_until", 0)-step >= 200
                    and self._tested() and self._paired(key) and self._cue(views)
                    and len(set(views[self.initial+"_hand"]).intersection(views["cloth"])) >= 2):
                g = sleeve_views.measure(obs, self.progress.reference, self.initial)
                if g and all(len(set(g["grip_views"][i]).intersection(views[f"R{i}"])) >= 2
                             for i in (0, 1)):
                    self.handoff_step = self.progress.pair_handoff = step
                    self.i = 1-self.i
                    self.focus, self.jaw = SIDES[self.i], f"R{self.i}"
                    self.target = self.last_probe = self._previous = self._completed = None
                    self._low.fill(np.nan)
                    self._forget("rim", "purchase", self.focus+"_exit")
        if self.handoff_step is not None:
            self.frozen |= key not in self.confirmed
            self.protect_first = (self.frozen or not self._tested()
                                  or not self._paired(key) or step-self.pending[key]["step"] > 40)

    def packet(self, views):
        self._handoff(views)
        packet = super().packet(views)
        if not self._frame:
            return packet
        cuff = packet["cuff_search"]
        focus = cuff["exit_focus"]
        self._cue_at_release = focus["evidence"]
        self.scan = data = self._geometry(views, focus["evidence"], cuff["response"])
        if self.protect_first:
            phase = "protect_first"
        elif self.transfer is not None:
            phase = "close" if data["close_now"] else "approach" if data["approach"] else "verify_grip"
        elif focus["phase"] == "verify":
            phase = "verify_exit"
        elif not self.target or not _cross(data["rim_views"]):
            phase = "two_views"
        elif "rim" not in self.pending or self.progress.step-self.pending["rim"]["step"] > 40:
            phase = "identify_rim"
        else:
            phase = "transfer_ready" if data["release"] else "cooperate"
        if phase not in ("cooperate", "transfer_ready"):
            self.target = None
        guide = {
            "protect_first": "Stop the second draw. Secure and recheck the first exit and both arms.",
            "two_views": "Approach locally with one camera from each robot. Expose this cuff and retain both hems.",
            "identify_rim": "Distinguish the sleeve edge from a fold in both local views before any sleeve draw.",
            "cooperate": "The opposite grip frees a fold. Bring the assigned rim to the fist. Recheck both arms.",
            "transfer_ready": "A transfer is optional. Open only for a clearly seen route to this same rim.",
            "approach": "One straight approach toward the observed cuff. Close immediately if unsure.",
            "close": "Close the released jaw first, with both tools still.",
            "verify_grip": "Hold closed. Check actual purchase twice and both forearms before resuming.",
            "verify_exit": "Protect this exit. Confirm the same wrist with two views."
        }[phase]
        cuff.update(target=self.target, side=self.target, pair=dict(data, phase=phase,
                    initial=self.initial, focus=self.focus, jaw=self.jaw, anchor=f"R{1-self.i}",
                    handoff_step=self.handoff_step, protect_first=self.protect_first,
                    frozen=self.frozen, guidance=guide))
        packet.update(allowed=self.allowed(), release_options=self.releases(views))
        return packet

    def _transfer_motion(self, choice, opening, identified):
        segments = choice["segments"]
        if len(segments) != 1 or segments[0]["steps"] > 10:
            raise ValueError("Single short transfer decision required")
        rows = np.asarray(segments[0]["action"], np.float32)
        row, other = rows[self.i], rows[1-self.i]
        if np.any(other[:8]) or other[8] < -.5:
            raise ValueError("Keep opposite support fixed and closed")
        if opening:
            if np.any(row[:8]) or row[8] >= -.5:
                raise ValueError("Open only at rest")
        elif row[8] > .5:
            if np.any(row[:8]):
                raise ValueError("Close first without moving")
        else:
            travel = (.616*np.linalg.norm(row[:2])+1.54*abs(row[3])+1.21*abs(row[4]))
            if (not self.scan["approach"] or not identified or choice["stage"] != "regrasp"
                    or row[8] < -.5 or np.any(row[[2, 5, 6, 7]])
                    or travel*segments[0]["steps"]/20 > .012):
                raise ValueError("Close first or take one guarded straight approach")

    def command(self, choice, obs, step, views):
        if (not self.scan or not self._frame or step != self._frame[1]
                or self.progress.step != step or choice["lead"] != self.progress.lead):
            raise ValueError("Stale cooperative decision or changed lead")
        report = choice["dressing"]
        seated = choice["first_hand"] == choice["second_hand"] == "retained"
        rim = set(report[self.focus+"_views"]).intersection(self.scan["rim_views"])
        anchor = set(report[SIDES[1-self.i]+"_views"]).intersection(self.scan["anchor_views"])
        identified = (seated and choice["check"].split()[:1] == ["RIM-"+self.focus]
                      and _cross(rim) and len(anchor) >= 2)
        opening = report["release"] != "none" or any(
            np.float32(row[8]) < -.5 for s in choice["segments"] for row in s["action"])
        t = self.transfer
        if opening:
            if (not identified or not self.releases(views) or not self._tested()
                    or choice["stage"] != "regrasp" or report["release"] != self.jaw
                    or any(report[s+"_elbow"] != "past" or report[s+"_exit"] == "through"
                           or len(set(report[s+"_views"]).intersection(views[s+"_elbow"])) < 2
                           for s in SIDES)):
                raise ValueError("Unverified sleeve transfer")
            self._transfer_motion(choice, True, identified)
        elif t is not None and t["closed"] is None:
            self._transfer_motion(choice, False, identified)
        elif t is not None and step-t["closed"] < 10 and any(
                np.any(np.asarray(seg["action"])[:, :8]) for seg in choice["segments"]):
            raise ValueError("Hold both jaws still after reclosing")
        if opening or t is not None:
            # Use the ordinary one-jaw transfer tracker and the same
            # measured 5 mm opening and 5 mm reclosing as Dressing.
            ResponseDressing.command(self, choice, obs, step, views)
            if opening:
                cue = self._cue_at_release
                self.transfer.update(anchor_mm=self.scan["geometry"]["offset_mm"][1-self.i],
                                     distance_mm=self.scan["distance_mm"],
                                     hem_mm=[cue[s]["hem_minus_elbow_mm"] for s in SIDES])
                self.progress.sleeve_trade_used = True
            elif self.transfer is None:
                # The close command returned without measured widening.
                # A failed release must not preserve the old entitlement.
                self.progress._clear()
                self.failed = True
            elif t["closed"] is not None:
                ids = set(report[self.focus+"_views"]).intersection(self.scan["pinch_views"])
                purchase = (seated and choice["check"].split()[:1] == ["GRASP-"+self.focus]
                            and self.scan["arm_support"] and len(ids) >= 2 and len(anchor) >= 2
                            and self.scan["distance_mm"] is not None and self.scan["distance_mm"] <= 40)
                self._mark("purchase", step, ids, purchase)
                if self._paired("purchase") and step-t["closed"] >= 10:
                    self.transfer = None
                    self._forget("rim")
            elif t["opened"] is not None and self.scan["approach"]:
                t["distance_mm"] = min(t["distance_mm"], self.scan["distance_mm"])
            if not opening and choice["segments"][0]["action"][self.i][8] > .5:
                self.closing = True
            self.target = None
        else:
            super().command(choice, obs, step, views)
            self._mark("rim", step, rim, identified)
            other = SIDES[1-self.i]
            if (self.handoff_step is None and not self.failed and seated and self._tested()
                    and choice["stage"] == "review" and self._paired(self.initial+"_exit")
                    and choice["check"].split()[:1] == ["HANDOFF-"+other]
                    and getattr(self.progress, "pair_until", 0)-step >= 200
                    and not any(np.any(np.asarray(s["action"])[:, :8]) for s in choice["segments"])):
                self.request = step
            if self.handoff_step is not None and self.initial+"_exit" not in self.confirmed:
                self.frozen = self.protect_first = True
        self.scan = None
