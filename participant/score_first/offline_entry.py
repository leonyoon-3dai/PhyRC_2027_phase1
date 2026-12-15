"""Closed-loop hem entry after presentation, using public robot poses and RGB-D.

All targets are in metres in the hand-centred frame (+right, +away, +up).
Internally rows are anatomical left, right. Robot and camera IDs are recovered
from the presented jaw order. The controller never consumes an episode trace.
"""
import numpy as np

from . import tip_sections


NAMES = ("left", "right")
UP = np.array([0., 0., 1.])


def _pocket(row):
    """Find an observed split under the fist or a nearby one worth translating.

    Offsets are signed toward wearer right even on the left hand. Two strips
    bracketing a hidden centre can guide a search, but cannot fill the hole.
    """
    strips = []
    direct = row["at_tip20"]
    if direct:
        (_, y, z), (_, yy, zz) = direct["lips_minus_tip_W"]
        strips.append((0, y, z, yy, zz, direct["two_robot_fraction"]))
    strips.extend(row["nearby20"])
    window = row["nearest_40_80"]
    if window and window["inclined_gap"] >= 35:
        (x, y, z), (_, yy, zz) = window["lips_minus_tip_W"]
        if abs(x) <= 95:
            strips.append((x, y, z, yy, zz, window["two_robot_fraction"]))

    candidates = []
    for x, y, z, yy, zz, agree in strips:
        gap = yy-y
        if gap < 40 or max(z, zz) > 35 or min(z, zz) < -200:
            continue
        across = y < -8 and yy > 8
        # Avoid lifting a crease whose projections overlap along the arm.
        clear = .5*gap + .866*(z-zz) > 0
        if x == 0 and direct:
            clear = clear and direct["signed_gap_30deg"] > 0
        neighbours = any(0 < abs(a-x) <= 21 and abs(b-y) < 35 and abs(d-yy) < 35
                         for a, b, _, d, _, _ in strips)
        ready = (abs(x) < 11 and across and gap >= 50 and clear and
                 max(z, zz) <= 10 and (agree or neighbours))
        rank = (bool(ready), across and clear, bool(agree or neighbours), -abs(x), gap)
        shift = np.array([-x, -(y+yy)/2, -55-(z+zz)/2])*.001
        candidates.append((rank, shift))
    if candidates:
        rank, shift = max(candidates, key=lambda c: c[0])
        return rank[0], shift
    return False, None


def _arm(side, strict):
    """Separate exposure and partial passage from a missing camera reading."""
    if strict:
        return "wrist"
    if not side:
        return "unknown"
    views = list(side["views"].values())
    exposed = sum(v["warm"] >= 6 for v in views) >= 2
    # A centered pair over the tip can guide a follow motion. For a formal
    # test require both patches past the wrist with two-camera agreement and
    # a visible continuation onto the striped forearm.
    patches = [p for p in side["patches"] if p["x"][0] <= -8 and p["x"][1] >= 8
               and p["yz"][0] >= -50 and abs(p["yz"][1]) < 145]
    partial = rising = False
    for top in patches:
        for bottom in patches:
            if top["yz"][1] < 18 or bottom["yz"][1] > -18 or bottom["yz"][0] < 0:
                continue
            if top["yz"][0] < 0:
                # Far lip has risen beyond the fingers. A short motion back
                # may capture them, but the upper edge is still in front.
                rising |= bool(top["overlap"] and bottom["yz"][0] >= 30)
                continue
            partial = True
            y = [top["yz"][0], bottom["yz"][0]]
            if (min(y) >= max(70, side["wrist"]) and top["overlap"] and bottom["overlap"]
                    and not any(v["warm"] >= 6 for v in views)
                    and any(v["contrast"] and 110 <= v["contrast"][0] <= max(y)+20
                            and not v["shell"] for v in views)):
                return "wrist"
    if exposed:
        return "outside"
    if partial:
        return "tip"
    return "rising" if rising else "unknown"


class Entry:
    """Call after Retention.observe on each 20 Hz observation of the same episode."""

    def __init__(self, hands, limbs, front, geo):
        self.geo = geo
        self.front = np.asarray(front, float)
        self.axes = np.column_stack((np.cross(self.front, UP), self.front, UP))
        self.origin = np.mean(hands, axis=0)
        self.limbs = limbs
        tips = hands if limbs is None else limbs[:, 0]
        self.tip = (tips[::-1]-self.origin) @ self.axes
        if limbs is not None:
            arm = (limbs[::-1, 2]-tips[::-1]) @ self.axes
            self.along = arm / np.maximum(np.linalg.norm(arm, axis=1, keepdims=True), 1e-6)
        self.reset()

    def reset(self):
        self.phase = "present"
        self.order = None
        self.age = self.active = self.pulls = 0
        self.tries = [0, 0]
        self.seen = [0, 0]
        self.exposed = [0, 0]
        self.diagnosed = self.recovering = False
        self.tested = [False, False]
        self.followed = self.adjusted = 0

    def _move(self, phase, end, speed=.080, yaw=None, roll=None):
        self.phase, self.age, self.speed = phase, 0, speed
        self.goal = end.copy()
        self.yaw = self.heading.copy() if yaw is None else np.deg2rad(yaw)
        self.roll = self.angles.copy() if roll is None else np.deg2rad(roll)
        distance = np.linalg.norm(self.goal-self.pos, axis=1).max()
        self.timeout = 25 + int(24*max(distance/speed, abs(self._turn()).max()/.46,
                                       np.max(abs(self.roll-self.angles))/.38))

    def _turn(self):
        diff = self.yaw-self.heading
        return np.arctan2(np.sin(diff), np.cos(diff))

    def _arrived(self):
        return (np.linalg.norm(self.goal-self.pos, axis=1).max() < .011
                and abs(self._turn()).max() < .05 and max(abs(self.roll-self.angles)) < .05)

    def _open(self):
        # At approach keep the opposite housing in front of the other arm.
        # Change depth and jaw spacing if the previous lift found a fold.
        n = self.tries[0] % 3
        end = self.tip.copy()
        end[0] += [-.101, .105, -.12]
        width = (.35, .326, .374)[n]
        end[1] = end[0]+[width, .025, .158]
        self._move("open", end, .135, [13., -122.], [85., (-64., -49., -73.)[n]])

    def _low(self):
        i = self.active
        n = self.tries[i] % 3
        end = self.pos.copy()
        end[i] = self.tip[i]+[(2*i-1)*(.101, .088, .111)[n], (-.017, .012, -.044)[n], -.12]
        if i == 0 and not self.recovering:
            end[1, :2] = [end[0, 0]+(.35, .326, .374)[n], self.tip[1, 1]+.109]
            self._move("align", end, .082)
        else:
            # Let the supporting jaw accompany the loaded sideways sweep.
            # A long diagonal closes the opening, even with enough lateral room.
            end[1-i, 0] = end[i, 0]-(2*i-1)*.378
            end[1-i, 1:] = self.tip[1-i, 1:]+[-.175, -.197]
            yaw = [10., -168.] if i else [12., -170.]
            roll = [10., -60.] if i else [72., -20.]
            self._move("align", end, .076, yaw, roll)
        self.followed = self.adjusted = 0

    def _transfer(self, i):
        """Lower the second gripper while still inboard, then pivot and cross."""
        self.active = i
        end = self.pos.copy()
        offset = (.082, .105, .090)[self.tries[i] % 3]
        end[i] = self.tip[i]+[(1-2*i)*offset, .093, -.16]
        end[1-i] = self.tip[1-i]+[(1-2*i)*.022, -.181, -.210]
        yaw = [14., -94.] if i else [-86., -166.]
        yaw[i] += (2*i-1)*(0, -10, 8)[self.tries[i] % 3]
        self._move("lower", end, .095, yaw)

    def _cross(self):
        i = self.active
        end = self.pos.copy()
        end[i] = self.tip[i]+[(2*i-1)*.025, .030, -.16]
        end[1-i, 0] = end[i, 0]-(2*i-1)*.36
        self._move("cross", end, .068)

    def _align(self, row):
        ready, shift = _pocket(row)
        i = self.active
        end = self.pos.copy()
        if not ready and self.adjusted < 4:
            self.adjusted += 1
            if shift is None or self.adjusted == 4:
                # Unload a fold and change the viewing depth on just one side.
                end[i, 1:] += [.026 if self.adjusted % 2 else -.043, -.012]
            else:
                # Both low corners translate together so the pocket follows.
                end += np.clip(shift, [-.024, -.025, -.012], [.024, .025, .015])
            margin = (2*i-1)*(end[i, 0]-self.tip[i, 0])
            end[:, 0] += (2*i-1)*(np.clip(margin, .074, .150)-margin)
            end[i, 2] = np.clip(end[i, 2], self.tip[i, 2]-.157, self.tip[i, 2]-.092)
            self._move("align", end, .058)
            return
        if not ready and shift is not None:
            # An observed off-centre fold calls for different tension. A
            # test lift is useful only when the view is unresolved.
            self._retry()
            return
        # A small exploratory lift can reveal a covered edge. It cannot confer
        # passage or permission to test a wrist.
        end[i, 2] += .048 if ready else .023
        self._move("lift", end, .055)

    def _follow(self):
        i = self.active
        self.followed += 1
        end = self.pos.copy()
        # Follow the *measured* arm from the newly covered fingers. Carry the
        # upper lip with the far corner and keep the lower lip below the wrist.
        end[i] = self.tip[i]+.235*self.along[i]+[(2*i-1)*.083, 0., -.050]
        end[i, 2] = min(end[i, 2], self.tip[i, 2]-.160)
        if i == 0 and not self.recovering:
            end[1] = end[0]+[.344, .225, .19]
            # Keep the high jaw inside the second fist until the low crossing.
            end[1, 0] = min(end[1, 0], self.tip[1, 0]-.090)
        else:
            end[1-i, 0] = end[i, 0]-(2*i-1)*.392
        if self.followed > 1:
            end = self.pos.copy()
            end[i] += .017*self.along[i]
        elif np.linalg.norm(self.pos[i]-end[i]) > .075:
            # Start with a short draw, then check the advancing border
            # again before committing to the longer motion down the arm.
            self.followed = 0
            end = self.pos+.065*(end-self.pos)/np.linalg.norm(end[i]-self.pos[i])
        self._move("follow", end, .067)

    def _retry(self):
        i = self.active
        self.tries[i] += 1
        if i == 0 and not self.recovering:
            self._open()
        else:
            self._transfer(i)

    def _probe(self, formal):
        end = self.pos.copy()
        i = self.active
        end[1-i, 0] += (2*i-1)*.0075
        self._move("test" if formal else "diagnose", end, .019)

    def _lost(self, i):
        """Invalidate earlier tests, preserving the other side when possible."""
        self.tested[i] = False
        if i == 0:
            self.tested[1] = False
            self.diagnosed = False
            if self.active == 1 and self.phase in ("align", "lift", "capture", "follow"):
                # V9.25: finish a lined-up right hand before replacing the left.
                self.recovering = True
                return
            self.recovering = self.state[1] in ("tip", "wrist") or self.active == 1
            if self.recovering:
                self._transfer(0)
            else:
                self.active = 0
                self._open()
        else:
            self.recovering = False
            self._transfer(1)

    def _pull(self):
        # Two short, alternating draws constitute the first V10 move.
        end = self.pos.copy()
        i = 1-self.pulls
        end[i] += .016*self.along[i]
        end[1-i] += .004*self.along[1-i]
        self.pulls += 1
        self._move("elbow", end, .037)

    def _advance(self, obs, jaws, evidence):
        i = self.active
        phase = self.phase
        arrived = self._arrived()
        if phase in ("verify", "elbow", "hold"):
            if phase == "hold":
                return
            if not all(evidence[s] for s in NAMES):
                if phase == "elbow":
                    self._move("verify", self.pos)
                elif self.age >= 24:
                    # Expose an occluded boundary by pivoting about a fixed jaw.
                    delta = 7 if self.heading[0] < .25 else -7
                    self._move("verify", self.pos, yaw=np.rad2deg(self.heading)+[delta, 0])
                return
            if evidence["elbow_allowed"] and evidence["sustained"] and len(evidence["tests"]) == 2:
                if phase == "elbow" and (self.age < 6 or np.max(
                        np.linalg.norm(self.goal-self.pos, axis=1)) > .004):
                    if self.age > self.timeout:
                        self._move("verify", self.pos)
                    return
                if self.pulls < 2:
                    self._pull()
                else:
                    self._move("hold", self.pos)
            return
        if phase == "test":
            name = NAMES[i]
            test = evidence["tests"].get(name)
            if test and self.seen[i] >= 2 and self.age >= 2:
                self.tested[i] = True
                if all(self.tested):
                    self._move("verify", self.pos)
                elif self.recovering and self.seen[1] >= 2:
                    self.active = 1
                    self._probe(True)
                    self.recovering = False
                else:
                    self.recovering = False
                    self._transfer(1)
            elif self.age > 20 or evidence["testing_mm"].get(name, 0.) > 10:
                self._move("recheck", self.pos)
            return
        if phase == "diagnose":
            if self.age >= 12 or abs(self.goal[1, 0]-self.pos[1, 0]) <= .001:
                self._follow()
            return
        if phase in ("align", "lift", "capture", "follow", "recheck"):
            if self.seen[i] >= 2:
                if i == 1 and not self.tested[0]:
                    # The first test was discarded after exposure. Support the
                    # right wrist and put the left hand back through the hem.
                    self.recovering = True
                    self._transfer(0)
                else:
                    self._probe(True)
                return
            if (i == 0 and not self.diagnosed and self.state[0] == "tip" and self.striped
                    and evidence.get("left_probe_mm") and not evidence["tests"]):
                self.diagnosed = True
                self._probe(False)
                return
            if self.state[i] == "tip" and phase in ("align", "lift", "capture"):
                self._follow()
                return

        if not arrived and self.age < self.timeout:
            return
        if not arrived and np.max(np.linalg.norm(self.goal-self.pos, axis=1)) > .045:
            # Do not advance to a lift from a missed position. Back off the
            # loaded jaw, then try a different width or compensated heading.
            if phase != "unload":
                end = self.pos.copy()
                end[i, 1] += .032
                end[i, 2] -= .018
                self._move("unload", end, .053)
                return
        if phase == "open":
            self._low()
        elif phase == "unload":
            self._retry()
        elif phase == "lower":
            if self.pos[i, 2] > self.tip[i, 2]-.118:
                self._retry()
            else:
                self._cross()
        elif phase == "cross":
            self._low()
        elif phase == "align":
            rows = tip_sections.observe(obs, jaws, self.limbs, self.front)
            self._align(rows[NAMES[i]])
        elif phase == "lift":
            # A visible failed lift needs a new approach. Under occlusion seek
            # another angle before deciding whether the hand reached the lips.
            if self.state[i] == "rising":
                end = self.pos.copy()
                end[i, 1] -= .035
                self._move("capture", end, .041)
            elif self.state[i] == "outside":
                self._retry()
            else:
                self._move("recheck", self.pos, yaw=np.rad2deg(self.heading)+[6., -6.])
        elif phase in ("recheck", "follow", "capture"):
            if self.state[i] == "tip" and self.followed < 4:
                self._follow()
            else:
                self._retry()

    def _act(self, obs):
        action = np.zeros((2, 9), np.float32)
        action[:, 8] = 1
        for i, robot in enumerate(self.order):
            a = action[robot]
            b = obs["base_pose_world"][robot]
            target = obs["controller_target"][robot]
            x, y = obs["grasp_pose_base"][robot, :2]
            omega = np.clip(3*self._turn()[i], -.46, .46)
            v = 4.*(self.goal[i]-self.pos[i])
            v *= min(1., self.speed/max(np.linalg.norm(v), 1e-8))
            local = v @ self.axes.T @ self.geo.rot(b)
            local[:2] += omega*np.array([y, -x])
            a[:2] = local[:2]/.616
            a[2] = omega/2.86
            height = self.goal[i, 2]+self.origin[2]-b[2]
            self.geo.joints(a, target, height, reach=.48, pitch=.22, speed=self.speed/1.54)
            a[7] = np.clip((self.roll[i]-target[4])/.275, -.069, .069)
        return np.clip(action, -1., 1.)

    def step(self, obs, jaws, support):
        evidence = support.report()
        positions = (jaws-self.origin) @ self.axes
        if self.order is None:
            self.order = np.argsort(positions[:, 0])
        self.pos = positions[self.order]
        axes = np.stack([self.geo.rot(b)[:, 0] for b in obs["base_pose_world"]]) @ self.axes
        self.heading = np.arctan2(axes[:, 1], axes[:, 0])[self.order]
        self.angles = obs["controller_target"][self.order, 4].astype(float)
        sides = getattr(support.depth, "sides", None)
        self.striped = bool(sides and sides[1] and any(
            v["contrast"] for v in sides[1]["views"].values()))
        self.state = [_arm(sides[1-i] if sides else None, evidence[name])
                      for i, name in enumerate(NAMES)]
        self.age += 1
        report = ["retained" if tested and state == "wrist" else "unknown"
                  for tested, state in zip(self.tested, self.state)]
        for i, state in enumerate(self.state):
            self.seen[i] = self.seen[i]+1 if state == "wrist" else 0
            self.exposed[i] = self.exposed[i]+1 if state == "outside" else 0

        if not np.all(obs["gripper_close_command"]):
            self.reset()
            action = np.zeros((2, 9), np.float32)
            action[:, 8] = 1
            return action
        if self.phase == "present":
            self._open()
        elif self.limbs is not None:
            for i in (0, 1):
                if self.exposed[i] >= 3 and (self.tested[i] or NAMES[i] in evidence["tests"]):
                    self.pulls = 0
                    report[i] = "slipped"
                    self._lost(i)
                    break
            else:
                self._advance(obs, jaws, evidence)
        stage = "thread"
        if self.phase == "test":
            name = NAMES[self.active]
            if name not in evidence["tests"]:
                report[self.active] = "testing"
        if self.phase == "elbow":
            stage = "elbow"
        support.command(dict(lead="left", stage=stage, first_hand=report[0],
                             second_hand=report[1]), evidence)
        return self._act(obs)
