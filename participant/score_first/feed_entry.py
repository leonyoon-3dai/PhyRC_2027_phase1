"""Move the opposite corner first, then translate the low hem under a chosen fist.

Distances are metres in the wearer frame (+right, away, up). Camera sections
are millimetres relative to a fingertip. The first motion may be on either
side. Retention still requires the two independent left-then-right tests.
"""
import json

import numpy as np

from . import tip_sections
from .offline_entry import NAMES
from .upper_entry import UpperEntry


def _section(row):
    """Central measurements and the number of corroborating adjacent strips."""
    direct = row and row["at_tip20"]
    if not direct:
        return None
    (_, y, z), (_, yy, zz) = direct["lips_minus_tip_W"]
    p = np.array([y, z, yy, zz], float)
    gap = float(direct["signed_gap_30deg"])
    if not np.isfinite(p).all() or not np.isfinite(gap):
        return None
    neighbors = sum(1 for dx, a, b, c, d, both in row["nearby20"] if both and abs(dx) == 20
                    and max(abs(y-a), abs(z-b), abs(yy-c), abs(zz-d)) < 35)
    return p, gap, direct["two_robot_fraction"] == 1, neighbors


def _opening(row):
    reading = _section(row)
    if reading is None:
        return False
    (y, z, yy, zz), gap, agree, neighbors = reading
    return bool(agree and neighbors and gap > 0 and y < -10 and yy > 10
                and 50 <= yy-y <= 180 and -200 < min(z, zz) and max(z, zz) < -15)


def _rank(row):
    """An inward strip may guide a search but cannot authorize a lift."""
    if _opening(row):
        return 3
    reading = _section(row)
    if reading and reading[2] and reading[0][1::2].max() < -15:
        return 2
    if row and sum(1 for _, y, z, yy, zz, both in row["nearby20"]
                   if both and yy-y >= 50 and max(z, zz) < -15) >= 2:
        return 1
    return 0


class FeedEntry(UpperEntry):
    """One search per side before returning to the ordinary wrist controller."""

    def reset(self):
        super().reset()
        self.spent = self.fixed_right = self.switched = self.retreated = False
        self.sides_tried = []
        self.views = self.returns = self.feeds = self.rises = self.draws = 0
        self.contact = [False, False]

    def step(self, obs, jaws, support):
        self.tick = support.step
        self.prior = bool(support.tests or support.pending or support.started is not None)
        spent = self.spent
        action = super().step(obs, jaws, support)
        self.spent |= spent
        return action

    def _log(self, event, row=None):
        reading = _section(row)
        record = dict(step=int(self.tick), phase=self.phase, event=event, side=NAMES[self.active],
                      robot=int(self.order[self.active]), width_mm=round(1000*float(self._span()), 1),
                      jaws_mm=((self.pos-self.tip)*1000).round(1).tolist(),
                      delta_mm=((self.goal-self.pos)*1000).round(1).tolist(),
                      lips_mm=reading[0].round(1).tolist() if reading else None,
                      gap_mm=reading[1] if reading else None, agreed=bool(reading and reading[2]),
                      neighbors=reading[3] if reading else 0, feeds=self.feeds,
                      rises=self.rises, draws=self.draws)
        print("WristFeed "+json.dumps(record, allow_nan=False), flush=True)

    def _span(self):
        return np.linalg.norm(self.pos[1]-self.pos[0])

    def _open(self):
        if self.spent or self.limbs is None or self.phase != "present":
            return super()._open()
        self.spent = True
        offsets = self.pos-self.tip
        self.width = self.tip[1, 0]-self.tip[0, 0]
        self.cap = min(.47, max(self._span(), self.width))
        self.began = self.tick
        if self.prior or self.state != ["outside", "outside"]:
            return self._check()
        if (min(offsets[:, 1]) < .080 or not .25 < self.width < .53
                or max(abs(offsets[:, 0])) > .080):
            return super()._open()
        # If both strips are hidden by jaws, try the already lower corner.
        self.active = int(np.argmin(offsets[:, 2]))
        self._lower()

    def _lower(self):
        self.feeds = self.rises = self.draws = self.extra = 0
        self.began = self.tick
        end = self.pos.copy()
        end[:, 2] = np.minimum(end[:, 2], self.tip[:, 2]-.155)
        self._go("feed_lower", end, .095)

    def _go(self, phase, end, speed=.062, row=None):
        self._move(phase, end, speed)
        self.best = np.linalg.norm(end-self.pos, axis=1).max()
        self.progress = self.tick
        self.missing = 0
        self.previous = None
        self._log(phase, row)

    def _act(self, obs):
        if self.phase in ("feed_check", "feed_blocked"):
            action = np.zeros((2, 9), np.float32)
            action[:, 8] = 1
            return action
        action = super()._act(obs)
        if self.fixed_right:
            action[self.order[1], :8] = 0
        if self.phase in ("feed_view", "feed_retreat"):
            action[self.order[1-self.camera], :8] = 0
            action[:, 3:8] = 0
        return action

    def _move(self, phase, end, speed=.080, yaw=None, roll=None):
        if self.fixed_right:
            end = end.copy()
            end[1] = self.pos[1]
            yaw = np.rad2deg(self.heading) if yaw is None else np.array(yaw, float)
            roll = np.rad2deg(self.angles) if roll is None else np.array(roll, float)
            yaw[1] = np.rad2deg(self.heading[1])
            roll[1] = np.rad2deg(self.angles[1])
        super()._move(phase, end, speed, yaw, roll)

    def _choose(self, rows):
        if not self.sides_tried:
            rank = [_rank(rows and rows[name]) for name in NAMES]
            if rank[0] != rank[1]:
                self.active = int(rank[1] > rank[0])
        i = self.active
        self.sides_tried.append(i)
        # Shorten the projected span before the corners separate in depth.
        # No new roll, pitch or yaw waypoint is introduced by the feed.
        self.spacing = min(self.width, .94*self.cap)
        end = self.pos.copy()
        end[1-i, 0] += (2*i-1)*np.clip(self.pos[1, 0]-self.pos[0, 0]-self.spacing, .012, .030)
        self._go("feed_yield", end, row=rows and rows[NAMES[i]])

    def _stage(self):
        i = self.active
        end = self.pos.copy()
        end[i] = self.tip[i]+[0., .08*self.width, -.130]
        end[1-i] = self.tip[1-i]+[0., -.20*self.width, -.155]
        end[1-i, 0] = end[i, 0]-(2*i-1)*self.spacing
        self._go("feed_stage", end, .082)

    def _feed(self, row):
        i = self.active
        sign = 2*i-1
        end = self.pos.copy()
        margin = sign*(end[i, 0]-self.tip[i, 0])
        if self.feeds >= 6 or margin >= .112:
            return self._change("no_gap")
        # Pause the active jaw and let the other one catch up if the hem
        # stretches. Do not treat commanded base travel as cloth progress.
        excess = self._span()-self.cap
        if excess > .008:
            if self.extra >= 2:
                return self._change("span")
            self.extra += 1
            end[1-i, 0] += sign*min(.022, excess+.006)
            return self._go("feed_ease", end, row=row)
        self.feeds += 1
        end[:, 0] += sign*min(.020, .120-margin)
        self._go("feed_slide", end, row=row)

    def _lift(self, row, pair):
        i = self.active
        end = self.pos.copy()
        y, z, yy, zz = pair
        if y > -10 or z > -20 or (self.draws and zz < 0):
            return self._change("near_edge")
        if zz >= 5 or self.draws:
            if self.draws >= 4 or yy <= -15:
                return self._change("draw_limit")
            self.draws += 1
            end[i, 1] -= .024
            phase = "feed_draw"
        else:
            if (self.rises >= 6 or yy < 8 or (self.rises >= 2 and zz < self.initial_far+8)
                    or self.pos[i, 2] >= self.tip[i, 2]+.045):
                return self._change("weak_rise")
            if not self.rises:
                self.initial_far = zz
            self.rises += 1
            end[i, 2] += .032
            phase = "feed_lift"
        # Keep the passive jaw low. Let it accompany only the extra diagonal
        # length created by a rise. Never authorize unlimited widening.
        d = end[1]-end[0]
        slack = (self.cap+.012)**2-d[1:]@d[1:]
        if slack <= 0 or d[0]-np.sqrt(slack) > .022:
            return self._change("span")
        end[1-i, 0] += (2*i-1)*max(0., d[0]-np.sqrt(slack))
        self._go(phase, end, .055, row)

    def _read(self, row):
        reading = _section(row)
        i = self.active
        margin = (2*i-1)*(self.pos[i, 0]-self.tip[i, 0])
        if (not self.rises and not self.draws
                and (margin < .055 or self._span() > self.cap+.008 or not _opening(row))):
            return self._feed(row)
        if reading is None or not (reading[2] or reading[3]):
            self.previous = None
            self.missing += 1
            if self.missing >= 4:
                return self._change("unresolved")
            return
        pair = reading[0]
        prev = self.previous if self.previous is not None and self.measured == self.tick-1 else None
        self.previous, self.measured = pair, self.tick
        if prev is None or abs(pair-prev).max() > 18:
            self.missing += 1
            if self.missing >= 5:
                return self._change("unstable")
            return
        self._lift(row, pair)

    def _change(self, reason):
        self._log(reason)
        if min(self.exposed) < 3 or self.fixed_right:
            return self._check()
        if len(self.sides_tried) == 1 and not self.switched:
            self.switched = True
            self.active = 1-self.sides_tried[0]
            return self._lower()
        self.active = 0
        super()._open()

    def _retry(self):
        if self.fixed_right:
            self.tries[0] += 1
            return self._check()
        super()._retry()

    def _check(self):
        if self.fixed_right:
            self.fixed_right = self.recovering = False
        self._move("feed_check", self.pos)
        self._log("check")

    def _inspect_feed(self):
        if self.phase == "feed_blocked":
            return
        if self.phase == "feed_retreat":
            if (not any(self.contact) and self.age < 14
                    and np.linalg.norm(self.goal[self.camera]-self.pos[self.camera]) > .003):
                return
            self._move("feed_blocked", self.pos)
            return self._log("unresolved_contact")
        if self.phase == "feed_view":
            if (not self.contact[self.camera] and self.age < 16
                    and abs(self._turn()[self.camera]) > .022
                    and np.linalg.norm(self.pos-self.goal, axis=1).max() <= .006):
                return
            return self._check()
        if self.age < 6:
            return
        available = [i for i in (0, 1) if not self.contact[i]
                     and np.linalg.norm(self.pos[i]-self.tip, axis=1).min() > .085]
        if self.views >= 2 or not available:
            i = self.active
            x, _, z = self.pos[i]-self.tip[i]
            if (not self.retreated and len(available) == 2 and not any(self.contact)
                    and (2*i-1)*x > .055 and z < -.055):
                self.retreated = True
                self.camera = i
                end = self.pos.copy()
                end[i, 0] += (2*i-1)*.010
                return self._go("feed_retreat", end, .025)
            self._move("feed_blocked", self.pos)
            return self._log("unresolved_contact")
        self.camera = available[self.views % len(available)]
        yaw = np.rad2deg(self.heading)
        yaw[self.camera] += 6 if not self.views else -9
        self.views += 1
        self._move("feed_view", self.pos, .025, yaw=yaw)
        self._log("inspect")

    def _recover_left(self):
        self.active = 0
        self.fixed_right = self.recovering = self.diagnosed = True
        self.returns += 1
        self.began = self.tick
        end = self.pos.copy()
        end[0, 2] = min(end[0, 2], self.tip[0, 2]-.160)
        self._go("feed_return", end, .055)

    def _advance(self, obs, jaws, evidence):
        if not self.phase.startswith("feed_") and not self.fixed_right:
            return super()._advance(obs, jaws, evidence)
        for i, state in enumerate(self.state):
            if state in ("wrist", "tip", "rising") or (i == 0 and evidence.get("left_probe_mm")):
                self.contact[i] = True
            elif self.exposed[i] >= 3:
                self.contact[i] = False
        checking = self.phase in ("feed_check", "feed_view", "feed_retreat", "feed_blocked")
        if self.prior or evidence["tests"] or evidence["testing_mm"] or any(self.tested):
            if self.phase != "feed_check":
                self._check()
            return
        # A right-first crossing is provisional. Re-test both sides, in the
        # ordinary left-then-right order, only after fresh wrist evidence.
        if self.seen[0] >= 2 and (self.seen[1] >= 2 or self.exposed[1] >= 3):
            self.fixed_right = False
            self.recovering = self.seen[1] >= 2
            self.active = 0
            return self._probe(True)
        if self.fixed_right and (self.state[1] != "wrist" or self.state[0] == "unknown"
                                 or self.tick-self.began >= 160):
            return self._check()
        if self.fixed_right and self.seen[0]:
            return self._check()
        if self.fixed_right and self.phase.startswith("feed_") and self.state[0] in ("tip", "rising"):
            self._move("lift", self.pos)
            return super()._advance(obs, jaws, evidence)
        if self.fixed_right and not self.phase.startswith("feed_"):
            if self.age >= self.timeout and not self._arrived():
                return self._check()
            return super()._advance(obs, jaws, evidence)
        if not self.fixed_right:
            if (self.seen[1] >= 3 and self.exposed[0] >= 3 and self.returns < 2
                    and not evidence.get("left_probe_mm")):
                return self._recover_left()
            if checking and min(self.exposed) >= 3 and not evidence.get("left_probe_mm"):
                return self._change("clear")
            if self.state[self.active] in ("tip", "rising") and self.exposed[1-self.active] >= 3:
                if self.draws < 4:
                    if self.phase == "feed_draw" and not self._arrived() and self.age < self.timeout:
                        return
                    self.draws += 1
                    end = self.pos.copy()
                    end[self.active] += .017*self.along[self.active]
                    return self._go("feed_draw", end, .042)
            if (checking or self.state != ["outside", "outside"] or evidence.get("left_probe_mm")):
                if not checking:
                    return self._check()
                return self._inspect_feed()

        error = np.linalg.norm(self.goal-self.pos, axis=1).max()
        if self.best-error >= .003:
            self.progress, self.best = self.tick, error
        if self.age > self.timeout or self.tick-self.began > 300 or self.tick-self.progress > 16:
            return self._change("stall")
        if error > .005:
            # A short-lived opening can pass the fingertip between two
            # lateral endpoints. Brake on the first real pair and measure
            # again at rest. Only the next observation can authorize lift.
            i = self.active
            if self.phase == "feed_slide" and (2*i-1)*(self.pos[i, 0]-self.tip[i, 0]) >= .055:
                rows = tip_sections.observe(obs, jaws, self.limbs, self.front)
                row = rows and rows[NAMES[i]]
                if _opening(row):
                    self._go("feed_brake", self.pos, row=row)
                    self.previous, self.measured = _section(row)[0], self.tick
            return
        if self.phase == "feed_return":
            if self.pos[0, 2] > self.tip[0, 2]-.145:
                return self._check()
            # Move left under the visible, exposed fist, preserving the
            # opposite grasp. The standard left recovery handles the rest.
            end = self.pos.copy()
            end[0] = self.tip[0]+[-.075, .030, -.160]
            return self._go("feed_cross", end)
        if self.phase == "feed_cross":
            return self._low()
        if self.phase == "feed_yield":
            return self._stage()
        rows = tip_sections.observe(obs, jaws, self.limbs, self.front)
        if self.phase == "feed_lower":
            if np.any(self.pos[:, 2] > self.tip[:, 2]-.145):
                return self._change("low_clearance")
            return self._choose(rows)
        self._read(rows and rows[NAMES[self.active]])
