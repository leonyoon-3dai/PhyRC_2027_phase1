"""R11: follow relative poses using live grippers, cloth and wrist evidence."""
import json

import numpy as np

from . import tip_sections, trajectory_refs
from .offline_entry import NAMES
from .upper_entry import UpperEntry


def opening_shift(row):
    """Return a small translation towards a visible split, in wearer coordinates.

    An off-axis gap is useful only for positioning. It cannot confirm contact
    or authorize a wrist test. Never lower or raise a goal from a missing edge.
    """
    if not row:
        return None
    pairs = []
    direct = row.get("at_tip20")
    if direct and direct["two_robot_fraction"] == 1:
        (_, y, z), (_, yy, zz) = direct["lips_minus_tip_W"]
        pairs.append((0, y, z, yy, zz))
    pairs.extend((x, y, z, yy, zz) for x, y, z, yy, zz, both in row["nearby20"]
                 if both and abs(x) <= 40)
    choices = []
    for x, y, z, yy, zz in pairs:
        if not (y < -5 and yy > 5 and 48 <= yy-y <= 180 and -200 < min(z, zz)
                and max(z, zz) < 0 and np.isfinite([x, y, z, yy, zz]).all()):
            continue
        if not any(0 < abs(dx-x) <= 21 and max(abs(y-a), abs(z-b), abs(yy-c), abs(zz-d)) < 35
                   for dx, a, b, c, d in pairs):
            continue
        choices.append((abs(x), abs(yy+y), x, y, yy))
    if choices:
        _, _, x, y, yy = min(choices)
        return .001*np.clip([-x, -(y+yy)/2, 0], [-14, -12, 0], [14, 12, 0])
    return None


class TrajectoryEntry(UpperEntry):
    """A finite approach per demonstrated path. The live tests remain authoritative."""

    def reset(self):
        super().reset()
        self.attempted = set()
        self.tick = 0
        self.route = None
        self.offset = np.zeros(3)
        self.previous_shift = None

    def step(self, obs, jaws, support):
        self.tick = support.step
        self.protected = bool(support.started is not None or support.tests or support.pending)
        return super().step(obs, jaws, support)

    def _record(self, event):
        i = self.active
        row = dict(step=int(self.tick), phase=self.phase, event=event, side=NAMES[i],
                   robot=int(self.order[i]), path=self.route, point=self.point,
                   jaws_mm=((self.pos-self.tip)*1000).round(1).tolist(),
                   error_mm=((self.goal-self.pos)*1000).round(1).tolist(),
                   yaw_deg=np.rad2deg(self.heading).round(1).tolist(),
                   roll_deg=np.rad2deg(self.angles).round(1).tolist(),
                   span_mm=round(1000*float(np.linalg.norm(self.pos[1]-self.pos[0])), 1),
                   observed=list(self.state), shift_mm=(self.offset*1000).round(1).tolist())
        print("WristTrajectory "+json.dumps(row, allow_nan=False), flush=True)

    def _open(self):
        # Translate left while still clear of the hands. Later recoveries must
        # not restart the pickup or repeat this transition.
        if (self.phase != "present" or self.attempted or self.limbs is None
                or self.protected or not .25 < self.tip[1, 0]-self.tip[0, 0] < .48
                or min((self.pos-self.tip)[:, 1]) < .080
                or any(s in ("wrist", "tip", "rising") for s in self.state)):
            return super()._open()
        self._begin("LEFT")

    def _transfer(self, i):
        if i == 1 and self.tested[0] and not self.tested[1] and "RIGHT" not in self.attempted:
            return self._begin("RIGHT")
        super()._transfer(i)

    def _begin(self, name):
        self.route = name
        self.attempted.add(name)
        self.active = int(name == "RIGHT")
        self.offset.fill(0)
        self.point = 0
        self.followed = 0
        self._target()

    def _target(self):
        label, left, right, yaw, roll = getattr(trajectory_refs, self.route)[self.point]
        end = self.tip+np.asarray([left, right])*.001
        if label not in ("rise", "draw"):
            self.offset.fill(0)
        # A camera correction during right entry must not pull a seated left arm.
        if self.active == 1:
            end[1] += self.offset
        else:
            end += self.offset
        speed = .115 if label in ("present", "spread") else .087
        if label in ("rise", "draw"):
            speed = .071
        self._move("trajectory_"+label, end, speed, yaw, roll)
        self.previous_shift = None
        self.best_error = self._error()
        self.last_gain = self.tick
        self._record("target")

    def _error(self):
        return max(float(np.linalg.norm(self.goal-self.pos, axis=1).max()),
                   .14*float(abs(self._turn()).max()), .14*float(abs(self.roll-self.angles).max()))

    def _act(self, obs):
        action = super()._act(obs)
        if self.phase.startswith("trajectory_"):
            # Track vertical position from the measured jaw rather than relying
            # on a fixed unloaded linkage height. Keep the same lift rate limit.
            for i, robot in enumerate(self.order):
                target = obs["controller_target"][robot, 0]
                dz = np.clip(.18*(self.goal[i, 2]-self.pos[i, 2]), -self.speed/20, self.speed/20)
                action[robot, 3] = (np.clip(target+dz, 0., 1.2)-target)/.077
        return np.clip(action, -1., 1.)

    def _finish_path(self, reason):
        self._record(reason)
        # Only exposed hands allow a second first-hand approach. No retreat
        # through a possible contact, and no repeated template on the same side.
        if (self.route == "LEFT" and min(self.exposed) >= 3 and not self.protected
                and not any(self.tested)):
            return self._begin("OTHER_LEFT")
        if self.state[self.active] in ("tip", "rising"):
            return self._follow()
        if self.state[self.active] == "outside" and self.exposed[self.active] >= 3:
            return self._retry()
        self._move("recheck", self.pos, yaw=np.rad2deg(self.heading)+[6., -6.])

    def _advance(self, obs, jaws, evidence):
        if not self.phase.startswith("trajectory_"):
            return super()._advance(obs, jaws, evidence)
        i = self.active
        if i and (not self.tested[0] or "left" not in evidence["tests"]):
            self._record("lost_left")
            return self._lost(0)
        if self.seen[i] >= 2:
            self._record("test_wrist")
            return self._probe(True)
        # Stop the initial left approach when the other hand is already seated.
        if not i and self.seen[1] >= 2:
            self._record("right_first")
            self.recovering = True
            return super()._transfer(0)
        error = self._error()
        if self.best_error-error >= .003:
            self.best_error, self.last_gain = error, self.tick
        if error > .013:
            if self.age > self.timeout or self.tick-self.last_gain > 20:
                return self._finish_path("stall")
            return
        if self.phase == "trajectory_pocket" and self.state[i] == "outside":
            rows = tip_sections.observe(obs, jaws, self.limbs, self.front)
            shift = opening_shift(rows and rows[NAMES[i]])
            if shift is not None:
                if self.previous_shift is None:
                    self.previous_shift = shift
                    return
                if np.max(abs(shift-self.previous_shift)) <= .006:
                    self.offset = (shift+self.previous_shift)*.5
                    self._record("measured_gap")
        if self.point+1 == len(getattr(trajectory_refs, self.route)):
            return self._finish_path("end")
        self.point += 1
        self._target()
