"""Track two measured lips during the right rise of the soft bridge."""
import numpy as np

from .bridge_profiles import TWIN
from .entry_stages import StagedEntry
from .measured_entry import MeasuredPolicy, _log


# Lateral and forward bias during rise (mm), wrist roll change (degrees),
# rise rate (m/s), upper-lip clearance and subsequent stroke length (mm).
# 0 centres inward, 1 leaves more forward slack, 2 spreads and counter-rolls,
# 3 stays close to the original roll with shorter, higher-clearance strokes.
_ROWS = ((-5, 3, 4, .062, 38, 13), (-2, 8, 7, .058, 44, 11),
         (4, 4, -5, .064, 40, 12), (-7, 1, -2, .055, 48, 10))


def lips(side):
    """Corroborated yellow patches in mm along the observed right hand.

    The leading lip can still be below the fingertip on approach. Keep a
    separate lower patch under the arm. Neither observation proves support.
    """
    patches = [p for p in (side or {}).get("patches", ()) if p["overlap"]]
    for top in patches:
        x, xx = top["x"]
        y, z = top["yz"]
        if not (-65 <= y <= 120 and -110 <= z <= 125 and x <= 3 and xx >= -3 and xx-x >= 16):
            continue
        for low in patches:
            a, b = low["yz"]
            if (low["x"][0] <= -8 and low["x"][1] >= 8 and max(55, y+22) <= a <= 230
                    and -170 <= b <= -18 and b <= z-10):
                return np.array([.5*(x+xx), y, z, a, b])
    return None


class TwinEntry(StagedEntry):
    """The ordinary first test, opposite-jaw probes and elbow gates remain authoritative."""

    def __init__(self, hands, limbs, front, geo, *, variant, model=None, predictor=None):
        if variant not in TWIN:
            raise ValueError("Unknown twin bridge variant")
        self.setting = _ROWS[TWIN.index(variant)]
        super().__init__(hands, limbs, front, geo, variant="bridge-soft", model=model, predictor=predictor)
        self.bridge_variant = variant

    def reset(self):
        super().reset()
        self.rim = self.previous_rim = self.stroke = None
        self.tracking = self.paused = self.finished_twin = False
        self.holds = self.inspections = self.strokes = self.stalls = 0

    def _note(self, reason):
        _log("WristTwin", step=int(self.tick), reason=reason, variant=self.bridge_variant,
             phase=self.phase, left=self.left_held, strokes=self.strokes,
             lips_mm=None if self.rim is None else self.rim.tolist())

    def step(self, obs, jaws, support):
        sides = getattr(support.depth, "sides", None)
        self.previous_rim, self.rim = self.rim, lips(sides[0]) if sides and self.active == 1 else None
        return super().step(obs, jaws, support)

    def _steady(self):
        return (self.rim is not None and self.previous_rim is not None
                and max(abs(self.rim-self.previous_rim)) <= 18)

    def _move(self, phase, end, speed=.080, yaw=None, roll=None):
        # Correct the rise before the normal long draw. Keep the phase so
        # the same MLP can still intervene on the approaching jaw alone.
        if (phase == "trajectory_rise" and self.route == "RIGHT" and self.active == 1
                and self.tested == [True, False] and self.left_held and not self.finished_twin
                and not self.seen[1] and self._steady()
                and -.130 < self.pos[1, 2]-self.tip[1, 2] < .005):
            dx, dy, angle, rate, _, _ = self.setting
            self.tracking = True
            end = end.copy()
            end[0] = self.pos[0]+np.clip(end[0]-self.pos[0], -.005, .005)
            end[0, 1] = self.pos[0, 1]
            end[1, 0] += .001*np.clip(dx-.6*self.rim[0], -9, 6)
            end[1, 1] += .001*dy
            roll = np.rad2deg(self.angles) if roll is None else np.array(roll, float)
            roll[1] = np.clip(roll[1]+angle, -45., -15.)
            speed = min(speed, rate)
            self._note("center_rise")
        super()._move(phase, end, speed, yaw, roll)

    def _end_twin(self):
        self.tracking = self.paused = False
        self.finished_twin = True
        self.stroke = None

    def _lost(self, i):
        if self.tracking:
            self._end_twin()
        super()._lost(i)

    def _pause_twin(self, reason):
        self._note(reason)
        self.paused = True
        self.holds += 1
        self.clear_frames = 0
        self._move("measured_pause", self.pos)

    def _finish_path(self, reason):
        if self.tracking:
            return self._recover()
        return super()._finish_path(reason)

    def _recover(self):
        self._note("recheck")
        self._end_twin()
        # Do not replay the same rise. Return to normal visual recovery.
        self._move("recheck", self.pos, .025, np.rad2deg(self.heading)+[0., -4.])

    def _inspect_twin(self):
        if self.phase == "bridge_twin" and not self.left_held:
            return self._pause_twin("left_hidden")
        clear = self.left_held and self._steady()
        if clear and self.stroke is not None:
            change = self.rim-self.stroke[1]
            clear = change[3] >= -10 and change[4] <= 12
        self.clear_frames = self.clear_frames+1 if clear else 0
        if self.clear_frames >= 3 and (self.phase == "measured_pause" or self.age >= 6):
            if self.holds >= 5:
                return self._recover()
            self.paused = False
            if self.stroke is not None:
                return self._stroke_twin()
            return self._target()
        if self.phase == "measured_pause" and self.age >= 4:
            if self.inspections >= 3:
                return self._recover()
            self.inspections += 1
            yaw = np.rad2deg(self.heading)
            i = int(self.left_held)
            yaw[i] += 4. if self.inspections % 2 else -6.
            self._note("left_view" if not i else "right_view")
            self._move("bridge_view" if not i else "bridge_twin", self.pos, .021, yaw)
        elif self.phase != "measured_pause" and self.age >= 9:
            self._move("measured_pause", self.pos)

    def _stroke_twin(self):
        # A short upward stroke while the upper edge is still low. Once
        # clear, carry it back along the arm without lifting the lower lip.
        _, _, turn, _, clearance, length = self.setting
        x, y, z, _, _ = self.rim
        end = self.pos.copy()
        roll = np.rad2deg(self.angles)
        delta = np.array([np.clip(-.6*x, -5, 5), -length, 0.], float)
        if z < clearance and y < 20:
            delta[1:] = [-5., np.clip(clearance-z, 3, 12)]
        elif y >= 20:
            delta = length*self.along[1]
            delta[0] = np.clip(-.6*x, -4, 4)
        if self.stalls and self.paused_stroke == self.strokes:
            # One change of angle and reduced stroke after a real stall.
            roll[1] = np.clip(roll[1]-turn, -45., -12.)
            delta *= .75
        end[1] += .001*delta
        end[1, 2] = min(end[1, 2], self.tip[1, 2]+.035)
        if (self.strokes >= 11 or end[1, 1]-self.tip[1, 1] < -.145
                or np.linalg.norm(end[1]-end[0]) > .405):
            return self._recover()
        self.strokes += 1
        self.stroke = self.pos[1].copy(), self.rim.copy()
        super()._move("trajectory_draw", end, .038, roll=roll)
        self._note("lift" if delta[2] > 0 else "draw")

    def _advance(self, obs, jaws, evidence):
        if not self.tracking:
            if (not self.finished_twin and self.phase == "trajectory_rise"
                    and self.route == "RIGHT" and self.active == 1 and self.tested[0]
                    and "left" in evidence["tests"] and not evidence["left"] and self._steady()):
                self.tracking = True
                self.left_held = False
                return self._pause_twin("left_hidden")
            return super()._advance(obs, jaws, evidence)
        if not self.tested[0] or "left" not in evidence["tests"]:
            return self._lost(0)
        self.left_held = bool(evidence["left"])
        if self.left_held and self.seen[1] >= 2:
            self._note("probe")
            self._end_twin()
            return self._probe(True)
        if self.paused:
            return self._inspect_twin()
        if not self.left_held or not self._steady():
            return self._pause_twin("left_hidden" if not self.left_held else "split_lost")
        if self.stroke is None:
            if self.point < 16 or (self.rim[2] < 12 and self._error() > .013):
                return super()._advance(obs, jaws, evidence)
            return self._stroke_twin()
        start, before = self.stroke
        shift = self.rim-before
        if shift[3] < -10 or shift[4] > 12:
            return self._pause_twin("lower_retreat")
        if self.age < 12 and np.linalg.norm(self.goal[1]-self.pos[1]) > .003:
            return
        if (np.linalg.norm(self.pos[1]-start) < .004 or
                max(shift[1], shift[2], abs(before[0])-abs(self.rim[0])) < 3):
            self.stalls += 1
            if self.stalls >= 2:
                return self._recover()
            self.paused_stroke = self.strokes
            return self._pause_twin("stall")
        self._stroke_twin()

    def _act(self, obs):
        action = super()._act(obs)
        if self.tracking and self.stroke is not None and not self.paused:
            action[self.order[0], :8] = 0.
        return action


class TwinPolicy(MeasuredPolicy):
    def __init__(self, *, variant, model):
        if variant not in TWIN or model is None:
            raise ValueError("Expected a twin bridge variant and wrist MLP")
        super().__init__(variant="bridge-soft", model=model)
        self.variant = variant

    def entry_factory(self, *args):
        entry = TwinEntry(*args, variant=self.variant, model=self.model)
        entry.evidence = self.evidence
        return entry
