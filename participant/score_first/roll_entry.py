"""One measured wrist roll before a first-hand lift, from public sensors.

The first hand is anatomical left. The measured jaw order determines which
robot to turn. The probe cannot certify a hand, wrist or forearm passage.
"""
import json

import numpy as np

from . import tip_sections
from .offline_entry import NAMES, _pocket
from .upper_entry import UpperEntry


def _angles(obs, robot, geo):
    """Joint roll and unsigned elevation of the line joining both fingertips."""
    if "joint_position" not in obs or "fingertip_position_base" not in obs:
        return None
    roll = float(np.rad2deg(obs["joint_position"][robot, 10]))
    a, b = obs["fingertip_position_base"][robot]
    line = geo.rot(obs["base_pose_world"][robot]) @ (a-b)
    if not np.isfinite(roll) or not np.isfinite(line).all() or np.linalg.norm(line) < .001:
        return None
    return roll, float(np.rad2deg(np.arctan2(abs(line[2]), np.linalg.norm(line[:2]))))


def _section(row):
    """Always compare the same central 20 mm strip. No neighboring imputation."""
    direct = row and row["at_tip20"]
    if not direct:
        return None, False
    (_, y, z), (_, yy, zz) = direct["lips_minus_tip_W"]
    pair = np.array([y, z, yy, zz], float)
    if not np.isfinite(pair).all():
        return None, False
    adjacent = any(abs(dx) == 20 and max(abs(a-y), abs(b-z), abs(c-yy), abs(d-zz)) < 35
                   for dx, a, b, c, d, _ in row["nearby20"])
    return pair, bool(direct["two_robot_fraction"] == 1 or adjacent)


def _clear(pair):
    if pair is None:
        return False
    y, z, yy, zz = pair
    return y < -8 and yy > 8 and 50 <= yy-y <= 180 and min(z, zz) > -200 and z < -20


class RollEntry(UpperEntry):
    """Keep Entry through alignment. Spend the roll attempt once per episode."""

    def reset(self):
        super().reset()
        self.spent = self.eligible = self.hold_right = False
        self.views = self.realignments = 0
        self.retreated = self.followed_partial = False
        self.contact = [False, False]

    def step(self, obs, jaws, support):
        self.tick = support.step
        spent = self.spent
        action = super().step(obs, jaws, support)
        # Entry also resets on gripper opening. Only a fresh episode may retry.
        self.spent |= spent
        return action

    def _align(self, row):
        if not self.eligible:
            return super()._align(row)
        pair, agreed = _section(row)
        if not agreed or not _clear(pair) or pair[3] >= -15 or not _pocket(row)[0]:
            return super()._align(row)
        self.spent, self.eligible = True, False
        self.anchor = self.pos.copy()
        self.original = np.rad2deg(self.angles)
        self.start_tilt = self.reading[1]
        self.start_heading = self.heading.copy()
        self.lift_at = None
        self.turns = 0
        self._turn_once()
        self._log("start", pair, agreed)

    def _turn_once(self):
        self.turns += 1
        desired = self.original.copy()
        desired[0] += (np.copysign(61., desired[0])-desired[0])*self.turns/3
        self._move("roll_set", self.anchor, roll=desired)
        self.missing = 0

    def _move(self, phase, end, speed=.080, yaw=None, roll=None):
        if self.hold_right:
            # Entry's recovery moves both corners. Keep the newly supported
            # side fixed until two fresh wrist observations permit a test.
            end = end.copy()
            end[1] = self.pos[1]
            yaw = np.rad2deg(self.heading) if yaw is None else np.array(yaw, float)
            roll = np.rad2deg(self.angles) if roll is None else np.array(roll, float)
            yaw[1] = np.rad2deg(self.heading[1])
            roll[1] = np.rad2deg(self.angles[1])
        super()._move(phase, end, speed, yaw, roll)

    def _act(self, obs):
        if self.phase not in ("roll_set", "roll_check", "roll_blocked"):
            action = super()._act(obs)
            if self.phase in ("roll_view", "roll_retreat"):
                # Base-only yaw about the measured grasp, or one short
                # outboard withdrawal. Neither arm nor wrist is actuated.
                active = self.order[self.camera]
                action[self.order[1-self.camera], :8] = 0
                action[active, 3:8] = 0
                if self.phase == "roll_retreat":
                    action[active, 2] = 0
            if self.hold_right:
                action[self.order[1], :8] = 0
            return action
        # Do not re-solve the linkage from a loaded grasp. Leave the original
        # lift, reach, pitch, yaw and base targets alone during the rotation.
        action = np.zeros((2, 9), np.float32)
        action[:, 8] = 1
        if self.phase == "roll_set":
            action[self.order[0], 7] = np.clip((self.roll[0]-self.angles[0])/.275, -.069, .069)
        return action

    def _log(self, event, pair=None, agreed=False):
        actual, tilt = self.reading or (None, None)
        dz = far = gain = None
        if self.lift_at is not None:
            dz = round(float((self.pos[0, 2]-self.lift_at[0, 2])*1000), 2)
            if pair is not None:
                far = round(float(pair[3]-self.start_far), 2)
                if agreed and dz >= 5:
                    gain = round(far/dz, 3)
        record = dict(step=int(self.tick), phase=self.phase, event=event, side=NAMES[0],
                      robot=int(self.order[0]), target_deg=round(float(np.rad2deg(self.roll[0])), 2),
                      controller_deg=round(float(np.rad2deg(self.angles[0])), 2),
                      measured_deg=None if actual is None else round(actual, 2),
                      tilt_deg=None if tilt is None else round(tilt, 2),
                      delta_mm=((self.pos-self.anchor)*1000).round(2).tolist(),
                      lips_mm=None if pair is None else pair.round(1).tolist(), agreed=agreed,
                      lift_mm=dz, far_dz_mm=far, coupling=gain)
        if self.phase in ("roll_view", "roll_retreat"):
            record.update(camera_robot=int(self.order[self.camera]), view=self.views,
                          yaw_deg=round(float(np.rad2deg(self.yaw[self.camera])), 2))
        print("WristRoll "+json.dumps(record, allow_nan=False), flush=True)

    def _stop(self, event, pair=None, agreed=False):
        self._log(event, pair, agreed)
        if self.hold_right:
            self.hold_right = self.recovering = False
        self.stopped = self.tick
        self._move("roll_check", self.pos)

    def _retry(self):
        if self.hold_right:
            # A miss may change lateral reach and depth once. The roll and
            # the two inspection views cannot be rearmed by this handoff.
            self.tries[0] += 1
            return self._stop("recovery_miss")
        super()._retry()

    def _inspect(self, evidence):
        # The two camera moves share an episode budget. Each ends in at most
        # 16 ticks (0.8 s at 20 Hz), also when the base does not respond.
        available = [i for i in (0, 1) if not self.contact[i]
                     and NAMES[i] not in evidence["tests"] and not self.tested[i]
                     and (i or not evidence.get("left_probe_mm"))
                     and np.linalg.norm(self.pos[i]-self.tip, axis=1).min() >= .085]
        if self.phase in ("roll_view", "roll_retreat"):
            camera = self.camera
            moving = (abs(self._turn()[camera]) > .022 if self.phase == "roll_view" else
                      self.pos[0, 0] > self.goal[0, 0]+.003)
            drift = np.linalg.norm(self.pos-self.view_start, axis=1)
            if (drift[1-camera] > .006 or drift[camera] > (
                    .006 if self.phase == "roll_view" else .014)):
                self.views = 2
                self.retreated = True
                self._move("roll_blocked", self.pos)
                return self._log("view_drift")
            if camera in available and moving and self.age < 16:
                return
            if self.age >= 16 and moving:
                self._log("view_timeout")
        if self.views < 2 and available:
            self.camera = available[self.views % len(available)]
            yaw = np.rad2deg(self.heading)
            yaw[self.camera] = np.rad2deg(self.start_heading[self.camera]) + (6 if not self.views else -6)
            self.views += 1
            self.view_start = self.pos.copy()
            self._move("roll_view", self.pos, .025, yaw=yaw)
            return self._log("inspect")
        # Never cross an unseen hand. Only back the already low, outboard
        # corner farther away and only when neither side shows contact.
        x, _, z = self.pos[0]-self.tip[0]
        if (not self.retreated and len(available) == 2 and x < -.055 and z < -.045):
            self.retreated = True
            self.camera = 0
            self.view_start = self.pos.copy()
            end = self.pos.copy()
            end[0, 0] -= .012
            self._move("roll_retreat", end, .025)
            return self._log("withdraw")
        if self.phase != "roll_blocked":
            # Inspection failed. No crossing, no invented wrist test. A new
            # observation may still release the interlock on any later tick.
            self._move("roll_blocked", self.pos)
            self._log("no_safe_path")

    def _recheck(self, obs, jaws, evidence):
        self.reading = _angles(obs, self.order[0], self.geo)
        elapsed = self.tick-self.stopped
        if evidence["testing_mm"] or evidence["tests"] or any(self.tested):
            if self.phase != "roll_blocked":
                self._move("roll_blocked", self.pos)
                self._log("existing_test")
            return
        if self.seen[0] >= 2 and (self.seen[1] >= 2 or self.state[1] == "outside"):
            self.recovering = self.seen[1] >= 2
            return self._probe(True)
        if self.state[1] == "outside" and self.state[0] in ("tip", "rising"):
            self._move("lift", self.pos)
            return super()._advance(obs, jaws, evidence)
        if elapsed >= 3 and min(self.exposed) >= 3 and not evidence.get("left_probe_mm"):
            return self._retry()
        if elapsed < 6:
            return
        outside = (self.realignments < 2 and self.exposed[0] >= 3
                   and not evidence.get("left_probe_mm"))
        partial = not self.followed_partial and self.state[0] in ("tip", "rising")
        if (self.seen[1] >= 3 and self.pos[0, 0] < self.tip[0, 0]-.055
                and (outside or partial)):
            self.hold_right = self.recovering = self.diagnosed = True
            self.recovery_start = self.tick
            self._log("recover_left")
            if outside:
                self.realignments += 1
                # Already outside the left fist. Skip the inboard crossing.
                return self._low()
            # Fresh partial passage may still rescue the attempt after a
            # failed inspection. Do not spend another alignment on it.
            self.followed_partial = True
            self._move("lift", self.pos)
            return super()._advance(obs, jaws, evidence)
        self._inspect(evidence)

    def _advance(self, obs, jaws, evidence):
        if self.phase.startswith("roll_") or self.hold_right:
            for i, state in enumerate(self.state):
                if state in ("tip", "rising", "wrist"):
                    self.contact[i] = True
                elif self.exposed[i] >= 3:
                    self.contact[i] = False
        if self.phase in ("roll_check", "roll_view", "roll_retreat", "roll_blocked"):
            return self._recheck(obs, jaws, evidence)
        if self.hold_right:
            self.reading = _angles(obs, self.order[0], self.geo)
            if (self.state[1] != "wrist" or self.state[0] == "unknown"
                    or evidence["tests"] or evidence["testing_mm"]):
                return self._stop("recovery_interrupted")
            if self.seen[0] >= 2:
                self.hold_right = False
                return self._probe(True)
            if self.seen[0]:
                return self._stop("left_observed")
            if (self.tick-self.recovery_start >= 100
                    or (self.age >= self.timeout and not self._arrived())):
                self.tries[0] += 1
                return self._stop("recovery_timeout")
            return super()._advance(obs, jaws, evidence)
        protected = (self.upper or self.active != 0 or self.recovering or any(self.tested)
                     or evidence["tests"] or evidence["testing_mm"])
        if self.phase in ("roll_set", "roll_lift"):
            self.reading = _angles(obs, self.order[0], self.geo)
            if protected or self.state != ["outside", "outside"] or evidence.get("left_probe_mm"):
                return self._stop("contact_or_unknown")
            if self.reading is None:
                return self._stop("no_angle")
            return self._measure(obs, jaws)

        if protected or any(self.seen) or self.phase in ("test", "diagnose"):
            self.spent = True
        self.eligible = False
        if (self.phase == "align" and not self.spent and self._arrived()
                and min(self.exposed) >= 3 and not evidence.get("left_probe_mm")):
            self.reading = _angles(obs, self.order[0], self.geo)
            if self.reading is not None:
                actual, tilt = self.reading
                target = np.rad2deg(self.angles[0])
                x, _, z = self.pos[0]-self.tip[0]
                self.eligible = (77 <= abs(target) <= 88 and abs(actual-target) <= 4
                                 and tilt >= 70 and x < -.055 and z < -.085)
        return super()._advance(obs, jaws, evidence)

    def _measure(self, obs, jaws):
        turning = self.phase == "roll_set"
        actual, tilt = self.reading
        desired = np.rad2deg(self.roll[0])
        if self.age > (18 if turning else self.timeout):
            return self._stop("timeout")
        if turning:
            turn = self.heading-self.start_heading
            if (np.linalg.norm(self.pos-self.anchor, axis=1).max() > .006
                    or abs(np.arctan2(np.sin(turn), np.cos(turn))).max() > .035):
                return self._stop("drift")
            if abs(actual-desired) > 3 or abs(np.rad2deg(self.angles[0])-desired) > .05:
                return
        else:
            dz = self.pos[0, 2]-self.lift_at[0, 2]
            if (np.linalg.norm(self.pos[1]-self.lift_at[1]) > .012
                    or np.linalg.norm(self.pos[0, :2]-self.lift_at[0, :2]) > .006
                    or abs(actual-desired) > 4):
                return self._stop("drift")
            if not self._arrived() and (self.sampled or dz < .020):
                return

        rows = tip_sections.observe(obs, jaws, self.limbs, self.front)
        row = rows and rows["left"]
        pair, agreed = _section(row)
        if pair is not None and not _clear(pair):
            return self._stop("edge_moved", pair, agreed)
        if not agreed:
            self.missing += 1
            if self.missing >= 3:
                return self._stop("unresolved", pair, agreed)
            return
        self.missing = 0
        if turning:
            self._log("turned", pair, agreed)
            if pair[3] >= -10:
                return self._stop("edge_high", pair, agreed)
            if self.turns < 3:
                return self._turn_once()
            if self.start_tilt-tilt < 8 or not _pocket(row)[0]:
                return self._stop("no_opening", pair, agreed)
            # Exactly Entry's first lift and speed, from the new measured pose.
            self.lift_at = self.pos.copy()
            self.start_far = pair[3]
            self.sampled = self.extended = False
            end = self.pos.copy()
            end[0, 2] += .048
            self._move("roll_lift", end, .055)
            return self._log("lift", pair, agreed)

        if pair[3] >= 0:
            return self._stop("crossing", pair, agreed)
        if dz < .020 or pair[3]-self.start_far < .4*dz*1000:
            return self._stop("weak_lift", pair, agreed)
        if not self._arrived():
            self.sampled = True
            return self._log("partial", pair, agreed)
        if self.extended or pair[3] < -24:
            return self._stop("limit", pair, agreed)
        # At most one short continuation. A crossing still needs fresh arm
        # evidence before Entry may follow, test, or move to the other hand.
        self.extended = True
        end = self.pos.copy()
        end[0, 2] += .024
        self._move("roll_lift", end, .055)
        self._log("continue", pair, agreed)
