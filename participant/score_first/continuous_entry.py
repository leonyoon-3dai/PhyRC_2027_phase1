"""Requalify a single wrist, then work on the two sleeves in the same scene.

The boundary supplies only visible pose data. Fresh observations determine
the change of controller. No checkpoint times or evaluator inputs are used.
"""
import numpy as np

from . import policy, transfer
from .advance_entry import AdvancePractice
from .carry82 import CarryEntry
from .measured_entry import _log
from .reseat_entry import ReseatEntry


VARIANTS = tuple(f"advance-{i:02d}" for i in range(26, 30))
# Original carry7 geometry, then alternate viewpoints and bounded right
# diagnostics for unresolved entries. Last field: one-sided recovery route.
_MODES = (
    ( 7, 5, 9, 360, "advance-22"),
    (-6, 3, 6,  24, "advance-23"),
    ( 4, 4, 7,  32, "advance-24"),
    (-9, 5, 5,  44, "advance-25"),
)


def _mode(variant):
    if variant not in VARIANTS:
        raise ValueError("Expected a continuous left-hand approach profile")
    return _MODES[VARIANTS.index(variant)]


class Crossing(CarryEntry):
    """The original left-only restoration and right crossing, before any draw."""

    def __init__(self, *args, variant, model):
        super().__init__(*args, variant="bridge-carry7", model=model)
        self.turn_deg, self.limit_mm, self.probe_mm, self.patience, _ = _mode(variant)
        # An intermediate three-frame candidate is not a wrist milestone.
        self.bridge_variant = variant
        self.preparing = False

    def _move(self, phase, end, speed=.080, yaw=None, roll=None):
        # The baseline follows the complete frozen path. Alternatives
        # change only the right crossing line, with the lead hand seated.
        if (self.bridge_variant in VARIANTS[1:] and self.active == 1 and self.tested[0]
                and self.route == "RIGHT" and phase in ("trajectory_cross", "trajectory_spread",
                                                         "trajectory_pocket", "trajectory_rise")):
            shift = ((-3, 2, 0), (2, -3, 2), (-1, -4, -2))[VARIANTS.index(self.bridge_variant)-1]
            end = end.copy()
            end[1] += np.array(shift)*.001
        return super()._move(phase, end, speed, yaw, roll)

    def waiting(self):
        return self.phase == "carry_watch" and self.rescanned and self.age >= self.patience


def _qualified(entry, support):
    proof = entry.stages.wrists
    if (not proof or proof["tests"] != support.tests or support.started != support.step
            or proof["hold_intervals"] < 10 or not all(entry.tested) or any(entry.exposed)
            or not support.closed or not support.current["sustained"]
            or not support.current["left"] or not support.current["right"]):
        return False
    a, b = support.tests["left"], support.tests["right"]
    return (0 <= a["start"] < a["end"] <= b["start"] < b["end"] <= support.step-10
            and {a["jaw"], b["jaw"]} == {"R0", "R1"}
            and all(5 <= t["inward_mm"] <= 10 for t in (a, b)))


class ForearmArc(ReseatEntry):
    """Advance one side at a time with both jaws closed, keeping the lead side seated."""

    def __init__(self, *args, variant, model):
        super().__init__(*args, variant=_mode(variant)[-1], model=model, recheck=True)
        self.bridge_variant = variant
        self.plan = self.plan._replace(first=1, assist=0)

    def _clear_draw(self):
        super()._clear_draw()
        self.brake = None
        self.retreat_frames = 0

    def _attempt(self, mm, end, i, kind, first=False):
        # Constrain the entire 3-D span, not just the horizontal jaw gap.
        # A transient dip below 270 mm never commands further closure.
        vector = self.pos[1-i]-self.pos[i]
        span = np.linalg.norm(vector)
        inward = vector/max(span, 1e-8)
        delta = end[i]-self.pos[i]
        budget = min(.004, .12*max(0., span-.270))
        delta -= inward*max(0., float(delta @ inward)-budget)
        end = self.pos.copy()
        end[i] += delta
        super()._attempt(mm, end, i, kind, first)
        self.retreat_frames = 0
        if self.pending_draw is not None and kind in ("draw", "ease") and (
                self.misses[i] or self.brake is not None or span < .290
                or self.best_blue[i]-mm[i, 1] > 3):
            # Pivot around the moving jaw only. Alternate the inspection
            # angle on a second miss rather than stretching the panel.
            side = (1-2*i)*(-1 if self.misses[i] % 2 else 1)
            self.yaw[i] += np.deg2rad(side*2.5)

    def _stroke_pair(self, mm, first=False):
        # The lagging side is determined from both colours, in mm.
        need = (self.length[:, None]*1000-mm-[90, 130]).max(axis=1)
        gain = mm-self.start_mm
        loss = self.best_blue-mm[:, 1]
        span_mm = 1000*np.linalg.norm(self.pos[1]-self.pos[0])
        if not first:
            if max(need) <= 0:
                return super()._stroke_pair(mm)
            # The blue edge at the selected wrist must be visible and
            # stalled for 0.6 s before the inherited single-side alignment.
            t = self.target_arm
            if ((need[t] <= 32 or self.misses[t] >= 2 or span_mm <= 290)
                    and self._plateau(mm) is not None):
                return super()._stroke_pair(mm)
        i = int(np.argmax(need))
        if not first and min(need) > 0 and self.last_arm is not None:
            i = 1-self.last_arm
        # Hem-only progress on the leading right side accompanied by left
        # retreat is the pattern that preceded the late V9.29 reversal.
        differential = gain[:, 0]-gain[:, 1]
        if not first:
            if self.brake is not None:
                i = 1-self.brake
            elif need[0] > 0 and (loss[0] > 3 or
                                 (differential[1] > 10 and (loss[1] > 2 or span_mm < 300))):
                i = 0
            elif need[1] > 0 and loss[1] > 3:
                i = 1
        if need[i] <= 0 < need[1-i]:
            i = 1-i
        misses = self.misses[i]
        cautious = (misses > 0 or self.brake is not None or span_mm < 290
                    or loss[i] > 3 or differential[i] > 14)
        end = self.pos.copy()
        if misses % 3 == 2:
            # Relieve the loaded edge after two failures. Do not release.
            end[i] += .001*(-3*self.along[i]+np.array([(2*i-1)*3, 0, 4]))
            return self._attempt(mm, end, i, "ease", first)
        delta = self.along[i]*(6 if cautious else 11)
        flank = self.arm[i]["flank"]
        if flank is not None and np.isfinite(flank):
            delta[0] += np.clip(-180*flank, -2, 2)
        if not cautious:
            # Narrow by a few millimetres at a time only while both
            # markers follow. Taper this approaching the observed bend.
            delta[0] += (1-2*i)*min(3., max(0., (span_mm-280)/18))
        else:
            delta[0] += (2*i-1)*2
            delta[2] += 4 if not misses % 2 else -2
        end[i] += .001*delta
        return self._attempt(mm, end, i, "draw", first)

    def _rollback(self, reason, change=None):
        if self.pending_draw is not None and self.pending_draw[3] == "draw":
            self.brake = self.pending_draw[0]
        return super()._rollback(reason, change)

    def _response(self, mm):
        i, _, old, kind, _ = self.pending_draw
        if kind == "draw":
            change = mm-old
            behind = change[1-i, 1] < -2
            split = change[i, 0] >= 4 and change[i, 1] <= 0
            self.retreat_frames = self.retreat_frames+1 if behind or split else 0
            if self.retreat_frames >= 2:
                return self._rollback("other_retreat" if behind else "blue_lag", change)
            # A successful recovery may release the leading jaw for the
            # next alternating draw. A failed one sets a new brake below.
            if change[i].min() >= 1 and change[1-i].min() >= -2:
                self.brake = None
        return super()._response(mm)

    def join(self, entry, support, obs):
        # Carry over only the state observed during THIS uninterrupted
        # episode. No second observe(), command() or test count at the join.
        if entry.tick != support.step or entry.evidence is not self.evidence:
            raise ValueError("Unrelated support stream")
        for key in ("order", "pos", "heading", "angles", "seen", "tested", "exposed",
                    "tick", "stages", "active", "surface", "elbows"):
            setattr(self, key, getattr(entry, key))
        self.home_heading = np.rad2deg(self.heading)
        mm = self._read(obs)
        if _qualified(entry, support) and self._retained(mm):
            self.start_mm = mm.copy()
            self.best_blue = mm[:, 1].copy()
            self.gain_mm = [[0., 0.], [0., 0.]]
            self._stroke_pair(mm, first=True)
        else:
            self.reason = "recover_lower_edge"
            self._stop("recheck_hands")
        return self._act(obs)


class ContinuousPractice(AdvancePractice):
    """Single-clock left-hand calibration, tested crossing and arm recovery."""

    def __init__(self, *, model, variant):
        _mode(variant)
        super().__init__(model=model, variant="advance-00")
        self.variant = variant

    def _new_entry(self, *args, recheck=False):
        self.geometry = args
        entry = Crossing(*args, variant=self.variant, model=self.model)
        entry.evidence = self.evidence
        return entry

    def __call__(self, obs):
        if self.entry is None:
            raise ValueError("Practice reset not accepted")
        self.support.observe(obs, self.tick)
        old = self.entry
        action = old.step(obs, transfer.grasp_positions(obs, policy), self.support)
        if isinstance(old, Crossing) and (self.support.started is not None or old.waiting()):
            nxt = ForearmArc(*self.geometry, variant=self.variant, model=self.model)
            nxt.evidence = self.evidence
            action = nxt.join(old, self.support, obs)
            self.entry = nxt
            _log("ContinuousJoin", step=int(self.tick), variant=self.variant,
                 qualified=bool(not nxt.retesting), reason=nxt.reason)
        self.tick += 1
        return self._report(np.asarray(action, np.float32))
