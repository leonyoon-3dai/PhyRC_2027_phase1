"""Practice from a calibrated public observation, with fresh tests in this episode."""
import numpy as np

from . import policy, transfer
from .advance_entry import AdvanceEntry, AdvancePractice
from .continuous_entry import Crossing, ForearmArc
from .measured_entry import _log


VARIANTS = tuple(f"advance-{n}" for n in range(30, 34))
_STALL = 100  # five seconds at 20 Hz


class PanelArc(ForearmArc):
    """Unload one corner after a split, then draw along the visible blue edge."""

    def __init__(self, *args, model, variant):
        super().__init__(*args, model=model, variant="advance-26")
        self.bridge_variant = variant

    def _clear_draw(self):
        super()._clear_draw()
        self.unload = self.feed = self.progress_mm = self.gap_mm = None
        self.progress_step = self.failures = self.line_index = 0

    def _rollback(self, reason, change=None):
        i, _, _, kind, _ = self.pending_draw
        self.failures += 1
        self.feed = None
        if kind == "draw" and reason in ("blue_lag", "other_retreat"):
            # On a failed pull, first return to the measured origin. Remember
            # which corner loaded the panel across the return and inspection.
            self.unload = i
        return super()._rollback(reason, change)

    def _stroke_pair(self, mm, first=False):
        gap = mm[:, 0]-mm[:, 1]
        if first:
            self.progress_step = self.tick
            self.progress_mm = mm.copy()
            self.gap_mm = gap
            return super()._stroke_pair(mm, first=True)

        gain = mm-self.progress_mm
        # Only count simultaneous hem and blue progress on the same arm.
        if gain.min(axis=1).max() >= 2 and gain.min() >= -3:
            self.progress_step = self.tick
            self.progress_mm = mm.copy()
        if self.failures >= 3 or self.tick-self.progress_step >= _STALL:
            self.line_index += 1
            self.unload = 1-self.last_arm if self.last_arm is not None else self.target_arm
            self.feed = None
            _log("PanelChange", step=int(self.tick), failures=self.failures,
                 stalled=int(self.tick-self.progress_step), arm=int(self.unload))
            self.progress_step = self.tick
            self.progress_mm = mm.copy()
            self.failures = 0
        elif self.unload is None and self.feed is None:
            # Several accepted short strokes can still pull the yellow hem
            # ahead of the blue panel. React to the accumulated difference.
            i = int(np.argmax(gap-self.gap_mm))
            if gap[i]-self.gap_mm[i] >= 8 and mm[i, 1] < self.length[i]*1000-130:
                self.unload = i

        if self.unload is not None:
            i = self.unload
            self.unload = None
            self.gap_mm[i] = gap[i]
            end = self.pos.copy()
            # Ease the tension across the jaws and lift away from the fold.
            # ForearmArc caps inward travel by the measured 3-D span.
            end[i] += .001*(-2*self.along[i]+[(1-2*i)*3, 0, 4+2*(self.line_index % 2)])
            self._attempt(mm, end, i, "ease")
            if self.pending_draw is not None:
                self.feed = i
            return
        if self.feed is not None:
            i = self.feed
            self.feed = None
            flank = self.arm[i]["flank"]
            if flank is None or not np.isfinite(flank):
                return self._pivot(i)
            end = self.pos.copy()
            end[i] += .006*self.along[i]
            end[i, 0] += np.clip(-.35*flank, -.004, .004)
            end[i, 2] += .002 if self.line_index % 2 else -.002
            return self._attempt(mm, end, i, "draw")
        return super()._stroke_pair(mm)

    def _response(self, mm):
        followed = self.followed_strokes
        result = super()._response(mm)
        if self.followed_strokes > followed:
            self.failures = 0
        return result


class EndpointEntry(PanelArc):
    """Correct a stalled opposite jaw using its measured wearer-frame displacement."""

    def reset(self):
        super().reset()
        self.wrist_progress = self.mode = 0
        self.test_count = 0

    def _act(self, obs):
        if self.phase != "test" or self.probe_start is None:
            # Includes the existing bounded arm unwind on test_return.
            return super()._act(obs)
        action = AdvanceEntry._act(self, obs)
        i = 1-self.active
        j = self.order[i]
        target = float(obs["controller_target"][j, 1])
        if self.load is None:
            self.load = (target,)
            if self.reach_origin is None:
                self.reach_origin = obs["controller_target"][:, 1].copy()

        sign = 2*self.active-1
        travel = sign*(self.pos[i, 0]-self.probe_start[i, 0])
        # Nominal endpoint stays at 7.5 mm. Make up a measured shortfall
        # progressively, even when the loaded arm target has stopped changing.
        lag = min(.006, self.age*.00085)-travel
        if self.age < 2 or lag < .0005:
            return action
        c, s = np.cos(self.heading[i]), np.sin(self.heading[i])
        inward = sign*np.array([c, -s])
        remaining = max(0., .0075-travel)
        speed = min(.038 if self.mode % 2 else .032, remaining*6)
        action[j, :2] = speed*inward/.616
        if abs(c) > .4:
            center = self.reach_origin[j]
            delta = np.sign(inward[0])*min(.0016, .45*remaining, .60*lag)
            goal = np.clip(target+delta, max(0., center-.017), min(.52, center+.017))
            action[j, 4] = (goal-target)/.0605
        if self.age in (4, 12, 17):
            _log("EndpointLoad", step=int(self.tick), jaw=int(j), mode=self.mode,
                 travel_mm=round(float(travel*1000), 2), reach_mm=round((target-self.load[0])*1000, 2))
        return action

    def _relax_edge(self, obs, evidence):
        self.mode += 1
        self.wrist_progress = self.tick
        self.probe_failures = 0
        self.load = None
        mm = self._read(obs)
        i = self.active if self.phase == "test_return" else int(evidence["left"])
        if not self._retained(mm):
            return self._pivot(i)
        if self.envelope is None:
            self.envelope = self.pos.copy()
        j = 1-i if self.mode % 2 else i
        end = self.pos.copy()
        end[j] += .001*(-3*self.along[j]+[(1-2*j)*3, 0, 4])
        if np.linalg.norm(end[j]-self.envelope[j]) > .022:
            end[j] = self.envelope[j]
        if np.linalg.norm(end[1]-end[0]) > .44:
            return self._pivot(j)
        self.moving = (j,)
        self.reason = "unload_lower_edge"
        self.adjustment = i, j, self.pos.copy(), mm.copy(), self.lips[i]
        _log("EdgeRelief", step=int(self.tick), mode=self.mode, jaw=int(self.order[j]))
        # Existing lower-edge response checks undo retreat or a lost view.
        self._move("align_lower", end, .022)

    def _recheck(self, obs, evidence):
        count = len(evidence["tests"])
        if count > self.test_count:
            self.wrist_progress = self.tick
            self.probe_failures = 0
        self.test_count = count
        if self.phase == "test":
            name = ("left", "right")[self.active]
            if name not in evidence["tests"]:
                travel = evidence["testing_mm"].get(name, 0.)
                if self.age < 18 and abs(travel) <= 10:
                    return
                self.probe_failures += 1
                self.obstructions += 1
                self.reason = "test_unresolved"
                return self._move("test_return", self.probe_start, .022)
        if self.phase == "test_return" and self.age < 12:
            return
        if (self.phase in ("test_return", "recheck_hands", "advance_view", "verify")
                and (self.probe_failures >= 3 or self.tick-self.wrist_progress >= _STALL)
                and not (count == 2 and evidence["left"] and evidence["right"])):
            return self._relax_edge(obs, evidence)
        super()._recheck(obs, evidence)


class FinalPractice(AdvancePractice):
    """A fresh calibration and one uninterrupted observation clock per practice."""

    def __init__(self, *, model, variant):
        if variant not in VARIANTS:
            raise ValueError("Unknown final practice profile")
        super().__init__(model=model, variant="advance-00")
        self.variant = variant

    def _new_entry(self, *args, recheck=False):
        if self.variant == "advance-32":
            self.geometry = args
            entry = Crossing(*args, variant="advance-26", model=self.model)
        elif self.variant == "advance-30":
            entry = EndpointEntry(*args, variant=self.variant, model=self.model)
        else:
            from .regrasp_entry import RegraspEntry
            entry = RegraspEntry(*args, variant=self.variant, model=self.model, recheck=True)
        entry.evidence = self.evidence
        return entry

    def __call__(self, obs):
        old = self.entry
        if not isinstance(old, Crossing):
            return super().__call__(obs)
        self.support.observe(obs, self.tick)
        action = old.step(obs, transfer.grasp_positions(obs, policy), self.support)
        if self.support.started is not None or old.waiting():
            nxt = PanelArc(*self.geometry, variant=self.variant, model=self.model)
            nxt.evidence = self.evidence
            action = nxt.join(old, self.support, obs)
            self.entry = nxt
            _log("ContinuousJoin", step=int(self.tick), variant=self.variant,
                 qualified=bool(not nxt.retesting), reason=nxt.reason)
        self.tick += 1
        return self._report(np.asarray(action, np.float32))
