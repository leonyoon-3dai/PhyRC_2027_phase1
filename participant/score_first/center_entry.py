"""Center the hem under the first fist and lift both corners in small strokes.

Measurements are millimetres relative to the left tip. Motion targets are
metres in Entry's wearer frame. Positive y is away from the wearer.
"""
import json

import numpy as np

from . import tip_sections
from .offline_entry import _pocket
from .upper_entry import UpperEntry


def _gap(row):
    """Require an observed strip at the tip and support on both edges."""
    if not row:
        return None
    for band in (row["at_tip20"], row["nearest_40_80"]):
        if not band:
            continue
        (x, y, z), (_, yy, zz) = band["lips_minus_tip_W"]
        if abs(x) > 20 or band.get("edge_minus_tip_x_W", 0) != 0:
            continue
        if not (45 <= yy-y <= 180 and -180 < min(z, zz) and max(z, zz) < 95):
            continue
        adjacent = any(0 < abs(dx-x) <= 21 and max(abs(y-a), abs(yy-b), abs(z-c), abs(zz-d)) < 35
                       for dx, a, c, b, d, _ in row["nearby20"])
        if band["two_robot_fraction"] >= .5 or adjacent:
            return np.array([y, z, yy, zz], float)
    return None


class CenterEntry(UpperEntry):
    """Use the center strategy only before any support test or hand switch."""

    def reset(self):
        super().reset()
        self.done = self.viewed = False
        self.shifts = self.lifts = self.draws = 0
        self.last = self.before_shift = None
        self.heights = []
        self.missing = 0

    def step(self, obs, jaws, support):
        self.tick = support.step
        done = self.done
        action = super().step(obs, jaws, support)
        # A gripper opening can reset Entry mid-episode. Do not send the
        # grippers back into a spent first approach after a hand switch.
        self.done |= done
        return action

    def _align(self, row):
        if self.done:
            return super()._align(row)
        pair = _gap(row)
        # A low pair just short of straddling the tip can guide depth-only
        # translation. It still cannot authorize a lift.
        shiftable = False
        if pair is not None:
            y, z, yy, zz = pair
            shiftable = max(z, zz) < -20 and y < 15 and yy > -15 and abs((y+yy)/2) > 12
        if not shiftable and not _pocket(row)[0]:
            # Keep the original lateral/depth search, without its blind lift.
            if self.adjusted < 4:
                return super()._align(row)
            return self._retry()
        # Wait for the moving cloth to settle before acting on this reading.
        self.last = pair
        self._move("center_check", self.pos)

    def _retry(self):
        if not self.done and (self.tries[0] or self.lifts or self.draws):
            self._change_side()
        else:
            super()._retry()

    def _change_side(self):
        # Reobserve the hands at fixed jaw positions, then change lead once.
        if self.phase != "center_recheck":
            self._move("center_recheck", self.pos)

    def _recover(self):
        outside = min(self.exposed) >= 3
        if self.phase == "center_lower":
            if not outside:
                self._change_side()
            elif np.all(self.pos[:, 2] <= self.tip[:, 2]-[.125, .155]):
                self.done = True
                self._transfer(1)
            return
        if self.phase == "center_view" and self.age < self.timeout and not self._arrived():
            return
        if not self.viewed and (outside or self.age >= 6):
            if self.state[0] in ("rising", "tip"):
                return
            self.viewed = True
            self._move("center_view", self.pos, yaw=np.rad2deg(self.heading)+[7., 0.])
        elif outside:
            end = self.pos.copy()
            end[:, 2] = np.minimum(end[:, 2], self.tip[:, 2]-[.145, .175])
            self._move("center_lower", end, .066)
        else:
            self._change_side()

    def _advance(self, obs, jaws, evidence):
        if self.phase.startswith("center_") and (any(self.tested) or evidence["tests"]
                                                  or evidence["testing_mm"]):
            return self._change_side()
        if self.upper or self.active or self.recovering or any(self.tested):
            self.done = True
        if self.done:
            return super()._advance(obs, jaws, evidence)
        if evidence["tests"] or evidence["testing_mm"]:
            self._change_side()
        elif min(self.seen) >= 2:
            # Both wrists arrived together. Use Entry's two-test path instead
            # of sweeping the second jaw across a hand that is already seated.
            self.done = self.recovering = True
            self._probe(True)
        elif self.state[1] in ("tip", "rising", "wrist"):
            self._change_side()
        elif self.seen[0] >= 2:
            self.done = True
            self._probe(True)
        elif self.seen[0]:
            self._change_side()
        elif self.phase in ("center_recheck", "center_view", "center_lower"):
            self._recover()
        elif self.state[0] == "tip" and self.phase.startswith("center_"):
            # The independent arm measurement now sees a partial passage.
            # Keep the normal draw and require the original wrist tests.
            self._follow()
        elif self.phase.startswith("center_"):
            self._observe_gap(obs, jaws)
        else:
            super()._advance(obs, jaws, evidence)

    def _observe_gap(self, obs, jaws):
        if self.age > self.timeout:
            return self._change_side()
        rows = tip_sections.observe(obs, jaws, self.limbs, self.front)
        pair = _gap(rows and rows["left"])
        if pair is None:
            self.missing += 1
            self.last = None
            if self.missing >= 6:
                self._change_side()
            return
        self.missing = 0
        y, z, yy, zz = pair
        if z > -20 or (self.draws and zz < 0):
            return self._change_side()
        if not self._arrived() or np.linalg.norm(self.goal-self.pos, axis=1).max() > .004:
            # Stop the vertical stroke as soon as the far edge clears the tip.
            if self.phase == "center_rise" and zz >= 5:
                self.goal = self.pos.copy()
            self.last = None
            return
        previous, self.last = self.last, pair
        if previous is None or abs(pair-previous).max() > 16:
            return
        # Sliding can collapse the two bands even while their midpoints
        # appear centered. Require fresh projected clearance before lifting.
        if not self.lifts and abs((y+yy)/2) <= 12:
            if abs((previous[0]+previous[2])/2) > 12:
                return
            if not _pocket(rows["left"])[0]:
                return self._change_side()
        self._target(obs, pair)

    def _room(self, obs):
        # Account for the high corner's remaining lift travel using both its
        # commanded joint height and the fixed-pitch linkage in policy.joints.
        target = obs["controller_target"][self.order, 0]
        base = obs["base_pose_world"][self.order, 2]
        height = self.pos[:, 2]+self.origin[2]-base
        needed = height-.1782205+.295358*np.sin(.22)
        return np.maximum(0., 1.20-.005-np.maximum(target, needed))

    def _target(self, obs, pair):
        y, z, yy, zz = pair
        mid = (y+yy)/2
        end = self.pos.copy()
        # Avoid passing the high gripper across the opposite fist.
        if np.any(end[:, 0] > self.tip[:, 0]-.055):
            return self._change_side()
        if self.before_shift is not None:
            if abs(mid) > 12 and abs(mid) > self.before_shift-5:
                return self._change_side()
            self.before_shift = None
        if self.draws or zz >= 5:
            if not self.lifts or self.draws >= 4 or yy <= -10:
                return self._change_side()
            self.draws += 1
            end[:, 1] -= .019
            phase = "center_wrap"
        elif abs(mid) > 12 and (not self.lifts or zz < -18):
            if self.shifts >= 3 or y > 15 or yy < -15:
                return self._change_side()
            self.shifts += 1
            self.before_shift = abs(mid)
            end[:, 1] -= np.clip(mid*.001, -.024, .024)
            phase = "center_shift"
        else:
            # Recheck depth margins even if Entry._pocket considered the
            # split ready. A visible hand under a raised edge is not support.
            if (self.lifts >= 6 or y > -12 or yy < 10
                    or (not self.lifts and (yy < 15 or zz > -12))
                    or (len(self.heights) >= 2 and zz-self.heights[-2] < 8)):
                return self._change_side()
            room = self._room(obs)
            if room[0] < .010 or (not self.lifts and room[1] < .010):
                return self._change_side()
            self.heights.append(zz)
            self.lifts += 1
            end[:, 2] += np.minimum([.024, .028], room)
            phase = "center_rise"
        self.last = None
        self._move(phase, end, .052)
        print("WristCenter "+json.dumps(dict(step=int(self.tick), phase=phase,
              lips_mm=pair.round(1).tolist(), delta_mm=((end-self.pos)*1000).round(1).tolist())),
              flush=True)
