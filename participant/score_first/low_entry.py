"""One low approach after two measured, unsuccessful left lifts.

Targets use metres in the wearer frame. Lip readings are in millimetres.
Only the offline-05 adapter selects this entry factory.
"""
import numpy as np

from . import tip_sections
from .offline_entry import _pocket
from .upper_entry import UpperEntry


def _pair(row, corroborated=False, wrapping=False):
    # A nearby opening outside the estimated tip cannot steer a lift.
    if not row:
        return None
    for band in (row["at_tip20"], row["nearest_40_80"]):
        if not band or (corroborated and band["two_robot_fraction"] < .5):
            continue
        (x, y, z), (_, yy, zz) = band["lips_minus_tip_W"]
        # During a draw the fist may hide just the central strip. Only an
        # observed contiguous span including that x may bridge the change.
        if abs(x) > 10 and not (wrapping and abs(x) <= 20 and band.get("edge_minus_tip_x_W") == 0):
            continue
        if yy-y >= 50 and -200 < min(z, zz) and max(z, zz) < 100:
            return y, z, yy, zz
    return None


def displaced(row, relative):
    pair = _pair(row)
    if pair is None or not _pocket(row)[0]:
        return False
    y, z, yy, zz = pair
    mid = (y+yy)/2
    return bool(y < -8 and yy > 8 and max(z, zz) < -20 and mid > 20
                and 1000*relative[0, 1] < mid-50 and relative[1, 2] > .020)


class LowEntry(UpperEntry):
    """Change the first left approach, retaining wrist tests and upper-arm control."""

    def reset(self):
        super().reset()
        self.misses = 0
        self.retired = self.eligible = False
        self.lift_start = None

    def step(self, obs, jaws, support):
        # Entry resets on a gripper opening. Only a fresh episode may retry
        # the one-shot path after a release.
        retired = self.retired
        action = super().step(obs, jaws, support)
        self.retired |= retired
        return action

    def _align(self, row):
        if self.eligible and self.misses >= 2 and displaced(row, self.pos-self.tip):
            self.retired, self.eligible = True, False
            self.viewed = False
            self.lifts = self.draws = self.unresolved = self.confirm = self.missing = 0
            self.start_z = None
            # Drop vertically. Neither housing traverses a fist at hand height.
            end = self.pos.copy()
            end[:, 2] = np.minimum(end[:, 2], self.tip[:, 2] - [.145, .195])
            self._move("low_drop", end, .075)
            return
        super()._align(row)
        if self.phase == "lift" and self.eligible and _pocket(row)[0]:
            self.lift_start = self.pos[0, 2]

    def _retry(self):
        # Failed alignment, timeouts and occlusions do not count as failed lifts.
        if (self.eligible and self.phase == "lift" and self.lift_start is not None
                and self._arrived() and self.exposed[0] >= 2
                and self.pos[0, 2]-self.lift_start >= .025):
            self.misses += 1
        self.lift_start = None
        super()._retry()

    def _advance(self, obs, jaws, evidence):
        if self.upper:
            return super()._advance(obs, jaws, evidence)
        protected = (self.active != 0 or self.recovering or any(self.tested)
                     or evidence["tests"] or evidence["testing_mm"] or evidence["right"]
                     or self.state[1] in ("wrist", "tip", "rising"))
        if self.phase.startswith("low_"):
            if protected or (self.phase in ("low_drop", "low_set", "low_unload", "low_view")
                             and self.state[0] in ("tip", "rising")):
                self._stop()
            elif self.seen[0] >= 2:
                # The same independently measured wrist and real opposite-jaw
                # travel are needed as in Entry. A yellow crossing never counts.
                self._probe(True)
            elif self.seen[0]:
                self._stop()
            elif self.phase in ("low_check", "low_view", "low_unload"):
                self._recheck()
            else:
                self._advance_low(obs, jaws)
            return
        if protected or evidence["left"] or any(self.seen) or self.phase in ("test", "diagnose"):
            self.retired = True
        self.eligible = not self.retired and self.state == ["outside", "outside"]
        super()._advance(obs, jaws, evidence)

    def _stop(self):
        if self.phase != "low_check":
            self._move("low_check", self.pos)

    def _recheck(self):
        # A single fixed-jaw pivot can expose an ambiguous edge. Positive
        # hand contact, wrist support or a pending test takes priority.
        clear = min(self.exposed) >= 3
        if self.phase == "low_unload":
            if not clear:
                self._stop()
            elif np.all(self.pos[:, 2] <= self.tip[:, 2]-[.125, .155]):
                # Entry handles the right-first case, returning to the left
                # before formal tests. Never repeat the low left sequence.
                self._transfer(1)
            return
        if self.phase == "low_view" and not self._arrived() and self.age < self.timeout:
            return
        if not self.viewed and (clear or self.age >= 6):
            if self.state[0] in ("tip", "rising"):
                return
            self.viewed = True
            self._move("low_view", self.pos, yaw=np.rad2deg(self.heading)+[6., 0.])
        elif clear:
            end = self.pos.copy()
            end[:, 2] = np.minimum(end[:, 2], self.tip[:, 2]-[.145, .175])
            self._move("low_unload", end, .065)
        elif self.phase == "low_view":
            self._stop()

    def _advance_low(self, obs, jaws):
        if self.age > self.timeout:
            self._stop()
            return
        if self.phase == "low_drop":
            if not self._arrived():
                return
            if np.any(self.pos[:, 2] > self.tip[:, 2]-[.125, .165]):
                self._stop()
                return
            # Only after both corners are low: active jaw away from wearer,
            # opposite jaw toward wearer. Stay outside the left fist.
            end = self.tip + [[-.075, .025, -.135], [-.105, -.125, -.195]]
            self._move("low_set", end, .068, [5., -175.], [61., -47.])
            return

        # Recheck the lips in flight. Never coast through a sustained loss of
        # the split or a rise of the edge that should remain under the fingers.
        moving = not self._arrived() or np.linalg.norm(self.goal-self.pos, axis=1).max() > .004
        if moving and self.phase == "low_set":
            return
        rows = tip_sections.observe(obs, jaws, self.limbs, self.front)
        pair = _pair(rows and rows["left"], corroborated=True, wrapping=self.draws > 0)
        if moving:
            self.confirm = 0
            self.missing = self.missing+1 if pair is None else 0
            if self.missing >= 5:
                self._stop()
            elif pair is not None:
                y, z, yy, zz = pair
                if y >= -15 or z >= -25 or (self.draws and zz < 0):
                    self._stop()
                elif self.phase == "low_lift" and zz >= 5:
                    self.goal = self.pos.copy()
            return
        # Each bounded segment settles within 4 mm before two fresh readings.
        self.unresolved += 1
        if self.unresolved > 8:
            self._stop()
            return
        if pair is None:
            self.confirm = 0
            return
        y, z, yy, zz = pair
        if y >= -15 or z >= -25:
            self._stop()
            return
        if not self.draws and yy <= 8:
            self._stop()
            return
        if self.start_z is None:
            if yy <= 15 or zz >= -10:
                self._stop()
                return
            self.start_z = zz
        if self.draws and zz < 0:
            self._stop()
            return
        # Observe a rise on the far side before pulling toward the wrist.
        if not self.draws and zz < 5:
            if self.lifts >= 6 or (self.lifts >= 2 and zz < self.start_z+8):
                self._stop()
                return
            phase = "low_lift"
        elif yy > -10:
            phase = "low_draw"
        else:
            phase = "low_follow"
        if self.confirm and self.next_phase != phase:
            self.confirm = 0
        self.next_phase = phase
        self.confirm += 1
        if self.confirm < 2:
            return
        self.confirm = self.unresolved = self.missing = 0
        end = self.pos.copy()
        if phase == "low_lift":
            self.lifts += 1
            end[0, 2] = min(self.tip[0, 2]+.025, end[0, 2]+.032)
        else:
            if self.draws >= 7 or (phase == "low_follow" and self.state[0] == "outside"):
                self._stop()
                return
            self.draws += 1
            if phase == "low_draw":
                end[0, 1] -= .028
            else:
                # Both bands now behind the fingertip. A short axial draw
                # remains conditional on the next observed pair.
                end[0] += .020*self.along[0]
        self._move(phase, end, .050)
