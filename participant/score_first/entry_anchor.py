"""Hold the seated left corner across interrupted right-hand corrections."""
import numpy as np

from .entry_adaptive import AdaptiveEntry
from .measured_entry import _log


# Existing approach, low brake and fingertip stroke caps (mm), view yaw (deg).
_MOTION = (("right0", 14, 9, -4), ("right1", 12, 8, 4),
           ("right2", 16, 10, -3), ("right3", 13, 7, 3),
           ("slip0", 11, 8, -5), ("slip2", 15, 11, 5))


class AnchorEntry(AdaptiveEntry):
    """Resume the unfinished stroke only after consecutive fresh left views."""

    def __init__(self, *args, variant, model=None):
        if variant not in tuple(f"bridge-anchor{i}" for i in range(len(_MOTION))):
            raise ValueError("Unknown anchor profile")
        base, self.brake_mm, self.stroke_mm, self.turn_deg = _MOTION[int(variant[-1])]
        super().__init__(*args, variant="bridge-"+base, model=model)
        self.bridge_variant = variant

    def reset(self):
        super().reset()
        self.interrupted = None
        self.confirmed = self.hidden = self.breaks = 0
        self.inspected = -1

    def _lost(self, i):
        self.interrupted = None
        self.confirmed = 0
        super()._lost(i)

    def _anchor(self, reason):
        _log("WristAnchor", step=int(self.tick), reason=reason, variant=self.bridge_variant,
             phase=self.phase, brakes=self.brakes, breaks=self.breaks, draws=self.draws,
             lip_mm=self.lip, left=self.left_held)

    def _move(self, phase, end, speed=.080, yaw=None, roll=None):
        if phase == "measured_pause":
            self.confirmed = self.hidden = 0
        if phase in ("bridge_brake", "bridge_draw"):
            speed = min(speed, .038 if phase == "bridge_brake" else .029)
        super()._move(phase, end, speed, yaw, roll)
        if self.phase in ("bridge_brake", "bridge_draw"):
            # Cap the final vector, including any inherited lateral bias.
            limit = self.brake_mm if self.phase == "bridge_brake" else self.stroke_mm
            delta = self.goal[1]-self.pos[1]
            self.goal[1] = self.pos[1]+delta*min(1., .001*limit/max(1e-9, np.linalg.norm(delta)))
            self.goal[0] = self.pos[0]
            if self.phase == "bridge_draw":
                self._anchor("short_draw")

    def _pause(self, resume):
        if resume == "spread" and self.phase == "bridge_brake":
            self.interrupted = self.goal[1].copy(), self.age
            self.breaks += 1
            self._anchor("brake_paused")
        super()._pause(resume)

    def _brake(self):
        if self.interrupted is not None:
            # A short loss of the left reading stops both jaws. It must
            # not consume a new attempt or extend a previous target.
            goal, elapsed = self.interrupted
            self.interrupted = None
            x, y, z = self.pos[1]-self.tip[1]
            if (self.breaks >= 4 or not (.018 < x < .100 and -.180 < z < -.120 and y < .140)
                    or np.linalg.norm(goal-self.pos[1]) > .024):
                self._anchor("spread_recheck")
                return self._move("recheck", self.pos, yaw=np.rad2deg(self.heading)+[0., -4.])
            if y <= .056 and x >= .054:
                return self._target()
            end = self.pos.copy()
            end[1, :2] = goal[:2]
            self._anchor("resume_brake")
            self._move("bridge_brake", end, .038)
            # Only active correction frames count toward the stall check.
            self.age = elapsed
            return
        return super()._brake()

    def _wait(self):
        self.confirmed = self.confirmed+1 if self.left_held else 0
        self.hidden = 0 if self.left_held else self.hidden+1
        # The inherited pivot uses the age of the pause. Require a
        # continuous loss too, so a flickering view does not start a turn.
        if self.phase == "measured_pause" and 0 < self.hidden < 6 and self.age < 16:
            return
        if self.left_held and self.confirmed < 3 and self.age < 16:
            if self.phase == "bridge_view":
                self._move("measured_pause", self.pos)
            return
        if (self.resume == "draw" and self.left_held and self.seen[1] < 2
                and 5 <= self.age < 16 and self.exposed[1] < 3
                and self.draws > 0 and self.inspected != self.draws
                and (self.lip is None or self.lip < self.last_lip+3)):
            # One right-camera pivot per stalled stroke. Retain the last
            # measured lip so the pivot alone cannot grant another draw.
            self.inspected = self.draws
            yaw = np.rad2deg(self.heading)
            yaw[1] += self.turn_deg if self.draws % 2 else -self.turn_deg
            self._anchor("inspect_lip")
            return self._move("bridge_inspect", self.pos, .020, yaw)
        return super()._wait()

    def _advance(self, obs, jaws, evidence):
        if (self.active == 1 and self.route == "RIGHT" and self.tested[0]
                and "left" in evidence["tests"] and not self.tested[1]):
            self.left_held = bool(evidence["left"])
            if self.phase == "bridge_inspect":
                if not self.left_held:
                    return self._pause("draw")
                if self.seen[1] >= 2 or self.exposed[1] >= 3 or self.age >= 8:
                    self._move("measured_pause", self.pos)
                    return self._wait()
                return
            if (self.phase == "trajectory_draw" and self.left_held and self.seen[1] < 2
                    and self.state[1] in ("tip", "rising") and self.lip is not None
                    and not self.finished and not self.tries[1]):
                # Stop the longer template as soon as the tip is bracketed.
                self._anchor("tip_bracketed")
                return self._pause("draw")
        return super()._advance(obs, jaws, evidence)
