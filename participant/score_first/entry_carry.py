"""Continue a promising two-arm entry without inferring a wrist or elbow pass.

Even profiles follow the original entry and inspect an occluded wrist after
the opposite-jaw test. Odd profiles requalify the left hand first. Their
short right forearm diagnostic never runs concurrently with a wrist test.
"""
import numpy as np

from . import trajectory_refs
from .bridge_profiles import CARRY, TWIN
from .entry_twin import TwinEntry, TwinPolicy
from .measured_entry import _log


# Rise profile, first viewing pivot (degrees), lateral limit and diagnostic
# length (mm). Both members of each pair use the same rise and wrist MLP.
_ROWS = ((1, 5, 4, 7), (1, -6, 3, 6), (0, 4, 5, 8), (1, 7, 5, 9))


def _profile(variant):
    if variant not in CARRY:
        raise ValueError("Unknown carry profile")
    pair, restored = divmod(CARRY.index(variant), 2)
    return _ROWS[pair], bool(restored)


def _lower(side):
    """Return the centre of a measured lower lip, even with one view.

    This weaker cue only selects a small adjustment. The ordinary strict
    stereo overlap, span and visibility checks still control wrist credit.
    """
    if not side:
        return None
    for patch in side["patches"]:
        y, z = patch["yz"]
        if y < max(side["wrist"], 70) or not -145 <= z <= -18:
            continue
        for x, xx, _, _, count in patch.get("cameras", {}).values():
            if count >= 6 and x <= -6 and xx >= 6:
                return .5*(x+xx)
    return None


class CarryEntry(TwinEntry):
    def __init__(self, *args, variant, model=None, predictor=None):
        row, self.restored = _profile(variant)
        base, self.turn_deg, self.limit_mm, self.probe_mm = row
        super().__init__(*args, variant=TWIN[base], model=model, predictor=predictor)
        self.bridge_variant = variant

    def reset(self):
        super().reset()
        if self.limbs is not None:
            self.wrist = np.linalg.norm(self.limbs[::-1, 1]-self.limbs[::-1, 0], axis=1)
            self.length = np.linalg.norm(self.limbs[::-1, 2]-self.limbs[::-1, 0], axis=1)
        self.rejoin = self.restored
        self.left_run = self.left_looks = 0
        self._clear_carry()

    def _clear_carry(self):
        self.pivots = self.probes = self.fresh = 0
        self.home = self.previous = self.origin_probe = None
        self.centered = self.blocked = self.late = self.rescanned = False
        self.recent_lips = []
        self.watch_views = self.nudges = self.failed_nudges = 0
        self.watch_samples = []
        self.watch_tests = self.failed_cloth = None
        self.travel_mm = np.zeros(2)

    def _lost(self, i):
        self._clear_carry()
        self.rejoin = False
        super()._lost(i)

    def _event_carry(self, reason, **extra):
        _log("WristCarry", step=int(self.tick), variant=self.bridge_variant, reason=reason,
             phase=self.phase, observed=self.state, pivots=self.pivots, probes=self.probes, **extra)

    def step(self, obs, jaws, support):
        sides = getattr(support.depth, "sides", None)
        self.right_side = sides[0] if sides else None
        return super().step(obs, jaws, support)

    def _open(self):
        if self.phase == "present" and self.rejoin and self.limbs is not None:
            self._event_carry("inspect_left")
            return self._move("carry_left", self.pos)
        return super()._open()

    def _left(self, obs, jaws, evidence):
        # Only a new physical opposite-jaw test and uninterrupted fresh
        # readings can start the right crossing from this posture.
        passed = evidence["tests"].get("left")
        self.left_run = self.left_run+1 if evidence["left"] else 0
        if not passed and self.left_run >= 2 and self.phase != "test":
            self._event_carry("new_left_test")
            self.left_run = 0
            return self._probe(True)
        if passed and self.left_run >= 11 and self.tick-passed["end"] >= 10:
            if self.phase != "test":
                return self._move("test", self.pos)
            if self.age >= 2:
                return super()._advance(obs, jaws, evidence)
        if self.age < (32 if self.phase == "test" else 14):
            return
        if self.left_looks >= 3 or self.exposed[0] >= 3:
            self.rejoin = False
            self._event_carry("left_recovery")
            return self._move("recheck", self.pos)
        yaw = np.rad2deg(self.heading)
        yaw[0] += (4, -7, 3)[self.left_looks]
        self.left_looks += 1
        self._event_carry("left_view")
        self._move("carry_left", self.pos, .021, yaw)

    def _begin(self, name):
        if name != "RIGHT" or not self.rejoin:
            return super()._begin(name)
        self.rejoin = False
        # Match BOTH tools to a low crossing waypoint in the measured
        # wearer frame. Do not rewind a seated left hand to RIGHT[0].
        targets = np.array([row[1:3] for row in trajectory_refs.RIGHT[:8]])*.001
        distances = np.linalg.norm(targets+self.tip-self.pos, axis=2).max(axis=1)
        self.active = 1
        if distances.min() > .065:
            self._event_carry("crossing_unresolved")
            return self._move("recheck", self.pos)
        self.route = name
        self.attempted.add(name)
        self.point = int(distances.argmin())
        self._event_carry("crossing", point=self.point)
        self._target()

    def _cloth(self, obs, evidence):
        if (not evidence["left"] or any(self.exposed) or self.lip is None or not self.right_side
                or self.lip < max(70, self.right_side["wrist"]) or _lower(self.right_side) is None):
            return None
        views = self.right_side["views"]
        if any(c not in views or views[c]["warm"] or views[c]["shell"]
               or not views[c]["contrast"] for c in (self.order[1]+1, self.order[1]+3)):
            return None
        arms = self._measure_arms(obs, self.pos)
        if any(not a["grip"] or a["rim"] is None or a["blue"] is None for a in arms):
            return None
        values = np.array([[a["rim"], a["blue"]] for a in arms])*1000
        if np.isfinite(values).all() and np.all(values > self.wrist[:, None]*1000):
            return values
        return None

    def _scan(self, evidence):
        if self.home is None:
            self.home = np.rad2deg(self.heading)
        if self.pivots < 3:
            i = int(evidence["left"])
            yaw = np.rad2deg(self.heading)
            direction = -1 if self.rescanned else 1
            yaw[i] = self.home[i]+direction*(1, -1, 0)[self.pivots]*self.turn_deg
            self.pivots += 1
            self.scan_arm = i
            self._event_carry("view", arm=i, yaw_deg=round(float(yaw[i]), 1))
            return self._move("carry_view", self.pos, .023, yaw)
        x = _lower(self.right_side)
        if (not self.centered and evidence["left"] and self.fresh >= 2 and x is not None
                and abs(x) >= 1 and not self.blocked):
            self.centered = True
            end = self.pos.copy()
            end[1, 0] -= .001*np.clip(x, -self.limit_mm, self.limit_mm)
            self._event_carry("recenter", lower_mm=float(x))
            return self._move("carry_center", end, .016)
        if "right" in evidence["tests"]:
            return self._watch_view(evidence)
        self._event_carry("protect")
        self._move("carry_watch", self.pos)

    def _watch_view(self, evidence):
        """Reinspect about one fixed grasp. Never latch a motionless hold."""
        if self.home is None:
            self.home = np.rad2deg(self.heading)
        k = self.watch_views
        hidden = int(evidence["left"] or not evidence["right"])
        i = hidden if k % 2 == 0 else 1-hidden
        yaw = np.rad2deg(self.heading)
        angle = np.sign(self.turn_deg)*(4., -7., 9., -3., 6., -9.)[(k//2) % 6]
        yaw[i] = self.home[i]+angle
        if abs(np.angle(np.exp(1j*(np.deg2rad(yaw[i])-self.heading[i])))) < np.deg2rad(2.):
            yaw[i] = self.home[i]-angle
        self.watch_views += 1
        self.scan_arm = i
        self.watch_samples.clear()
        self._event_carry("reinspect", arm=i, yaw_deg=round(float(yaw[i]), 1))
        self._move("carry_watch", self.pos, .020, yaw)

    def _watch_cloth(self, obs, evidence):
        # Require both physical tests and the same two-view cloth evidence
        # as an entry candidate. Neither this cue nor jaw travel is a wrist pass.
        tests = evidence["tests"]
        if (set(tests) != {"left", "right"} or evidence["testing_mm"] or any(self.exposed)
                or tests["left"]["end"] > tests["right"]["start"]
                or tests["left"]["jaw"] == tests["right"]["jaw"]
                or any(not 5 <= t["inward_mm"] <= 10 for t in tests.values())):
            return None
        arms = self._measure_arms(obs, self.pos)
        if any(not a["grip"] or a["rim"] is None or a["blue"] is None
               or not (evidence[name] or a.get("band"))
               for name, a in zip(("left", "right"), arms)):
            return None
        values = np.array([[a["rim"], a["blue"]] for a in arms])*1000
        if np.isfinite(values).all() and (values-self.wrist[:, None]*1000).min() >= 5:
            return values

    def _watch(self, obs, evidence):
        if not self.watch_views or self.age >= 12:
            return self._watch_view(evidence)
        cloth = self._watch_cloth(obs, evidence)
        if cloth is None or self.watch_tests != evidence["tests"]:
            self.watch_samples.clear()
            self.watch_tests = {k: v.copy() for k, v in evidence["tests"].items()}
        if cloth is None:
            return
        self.watch_samples.append(cloth)
        self.watch_samples = self.watch_samples[-3:]
        if self.age < 6 or len(self.watch_samples) < 3 or np.ptp(self.watch_samples, axis=0).max() > 3:
            return
        before = np.median(self.watch_samples, axis=0)
        if self.failed_nudges >= 2:
            # A changed heading alone cannot unlock the same failed pull.
            if abs(before-self.failed_cloth).max() < 6:
                return
            self.failed_nudges = 0
        deficit = self.length*1000-before.mean(axis=1)
        i = int(np.argmax(deficit))
        mm = (4., 3., 5.)[self.nudges % 3]
        if self.travel_mm[i]+mm > 15 or deficit[i] < mm:
            return
        direction = self.along[i].copy()
        if self.failed_nudges:
            # Change the line of approach on the only permitted retry.
            direction[0] += (2*i-1)*.25
            direction /= np.linalg.norm(direction)
        end = self.pos.copy()
        end[i] += direction*mm*.001
        if np.linalg.norm(end[0]-end[1]) > .405:
            return
        self.nudge_arm = i
        self.nudge_start = self.pos.copy(), before, mm
        self.nudges += 1
        self._event_carry("nudge", arm=i, mm=mm, cloth_mm=before.round(1).tolist())
        self._move("carry_nudge", end, .018)

    def _nudge_response(self, obs, evidence):
        i = self.nudge_arm
        start, before, mm = self.nudge_start
        cloth = self._watch_cloth(obs, evidence)
        change = None if cloth is None else cloth-before
        travel = float((self.pos[i]-start[i]) @ self.along[i])*1000
        reason = None
        if change is None or self.watch_tests != evidence["tests"]:
            reason = "lost_view"
        elif change.min() < -2 or change.max() > 10 or travel > mm+1:
            reason = "retreat" if change.min() < -2 else "jump"
        elif self.age < 11 and (self.age < 6 or np.linalg.norm(self.goal[i]-self.pos[i]) > .001):
            return
        elif travel < .55*mm or change[i].mean() < .8 or change[i].max() < 1.2:
            reason = "stall"
        self._event_carry("nudge_result", arm=i, outcome=reason or "followed", travel_mm=round(travel, 1),
                          change_mm=None if change is None else change.round(1).tolist())
        if reason:
            self.failed_nudges += 1
            self.failed_cloth = before
            end = self.pos.copy()
            end[i] = start[i]
            return self._move("carry_undo", end, .020)
        self.travel_mm[i] += mm
        self.failed_nudges = 0
        self._watch_view(evidence)

    def _diagnose(self, cloth):
        end = self.pos.copy()
        end[1] += self.along[1]*self.probe_mm*.001
        if np.linalg.norm(end[1]-end[0]) > .405:
            self.blocked = True
            self._event_carry("span_limit")
            return self._move("carry_wait", self.pos)
        self.origin_probe = self.pos.copy(), cloth.copy()
        self.probes += 1
        self._event_carry("diagnostic", mm=self.probe_mm, cloth_mm=cloth.round(1).tolist())
        self._move("carry_probe", end, .022)

    def _response_carry(self, cloth):
        start, before = self.origin_probe
        distance = np.linalg.norm(self.pos[1]-start[1])*1000
        change = None if cloth is None else cloth-before
        reason = None
        if change is None or np.min(change) < -6 or distance > 10:
            reason = "lost_view" if change is None else "retreat"
        elif self.age < 14 and np.linalg.norm(self.goal[1]-self.pos[1]) > .0015:
            return
        elif distance < 4 or max(change[1]) < 2 or min(change[1]) < -2:
            reason = "stall"
        self._event_carry(reason or "response", travel_mm=round(float(distance), 1),
                          change_mm=None if change is None else change.round(1).tolist())
        self.fresh = 0
        if reason:
            self.blocked = True
            # Undo only the short diagnostic, with no motion on R0.
            end = self.pos.copy()
            end[1] += (start[1]-end[1])*min(1., 10/max(distance, .01))
            return self._move("carry_return", end, .020)
        self._move("carry_wait", self.pos)

    def _interrupted(self, obs, evidence):
        # A late interruption can precede the first right travel test. Wait
        # for five fresh, nearly stationary readings of an already advanced
        # lip. An active test, an advancing lip or a missing view takes priority.
        if (self.late or self.tracking or self.seen[1] or self.age < 6 or
                self.phase not in ("follow", "recheck", "measured_pause", "bridge_view")):
            self.recent_lips.clear()
            return False
        cloth = self._cloth(obs, evidence)
        if cloth is None or np.min(cloth-self.wrist[:, None]*1000) < 10:
            self.recent_lips.clear()
            return False
        self.recent_lips.append(np.r_[self.lip, cloth.ravel()])
        self.recent_lips = self.recent_lips[-5:]
        if len(self.recent_lips) < 5 or np.max(np.ptp(self.recent_lips, axis=0)) > 3:
            return False
        self.late = True
        self._event_carry("interrupted_crossing")
        self._diagnose(cloth)
        return True

    def _advance(self, obs, jaws, evidence):
        if self.phase == "carry_nudge":
            return self._nudge_response(obs, evidence)
        if self.phase == "carry_undo":
            i = self.nudge_arm
            if self.age < 12 and np.linalg.norm(self.goal[i]-self.pos[i]) > .0006:
                return
            if set(evidence["tests"]) != {"left", "right"}:
                return self._move("recheck", self.pos)
            return self._watch_view(evidence)
        if self.rejoin and self.phase in ("carry_left", "test"):
            return self._left(obs, jaws, evidence)
        if (self.upper or self.active != 1 or not self.tested[0] or self.stages.wrists
                or "left" not in evidence["tests"]):
            return super()._advance(obs, jaws, evidence)
        tested = "right" in evidence["tests"]
        if not tested and not self.phase.startswith("carry_"):
            if self.restored and self._interrupted(obs, evidence):
                return
            return super()._advance(obs, jaws, evidence)
        # Never count an obscured frame. A diagnostic without an existing
        # right test must give way to a new opposite-jaw test on real sight.
        if evidence["left"] and evidence["right"]:
            if self.phase.startswith("carry_"):
                if not tested:
                    if self.seen[1] >= 2:
                        return self._probe(True)
                    return self._move("carry_wait", self.pos)
                self._event_carry("fresh_views")
                self._move("verify" if self.tested[1] else "test", self.pos)
                return
            return super()._advance(obs, jaws, evidence)
        if self.phase == "carry_return":
            if self.age >= 14 or np.linalg.norm(self.goal[1]-self.pos[1]) < .0015:
                self._move("carry_wait", self.pos)
            return
        if tested and (self.phase == "carry_watch" or self.watch_views):
            return self._watch(obs, evidence) if self.phase == "carry_watch" else self._watch_view(evidence)
        cloth = self._cloth(obs, evidence)
        self.fresh = (self.fresh+1 if cloth is not None and self.previous is not None
                      and abs(cloth-self.previous).max() <= 6 else int(cloth is not None))
        self.previous = cloth
        if self.phase == "carry_probe":
            return self._response_carry(cloth)
        if self.phase in ("carry_view", "carry_center") and self.age < 12:
            return
        if self.restored and not self.blocked and self.probes < 2 and self.fresh >= 3:
            return self._diagnose(cloth)
        if self.phase == "carry_watch":
            if self.age >= 18 and not self.rescanned:
                self.rescanned = True
                self.pivots = 0
                self.home = None
                return self._scan(evidence)
            if self.age == 18 and self.rescanned:
                self._event_carry("fresh_recheck")
                return self._move("recheck", self.pos)
            return
        if self.restored and not self.pivots and self.fresh and self.fresh < 3:
            return self._move("carry_wait", self.pos)
        self._scan(evidence)

    def _act(self, obs):
        action = super()._act(obs)
        if self.rejoin and self.phase == "test" and "left" in self.evidence.previous:
            action[:, :8] = 0.
            return action
        if self.rejoin and self.phase == "test":
            i = 1
        elif self.phase == "carry_left":
            i = 0
        elif self.phase == "carry_view" or (self.phase == "carry_watch" and self.watch_views):
            i = self.scan_arm
        elif self.phase in ("carry_nudge", "carry_undo"):
            i = self.nudge_arm
        elif self.phase in ("carry_center", "carry_probe", "carry_return"):
            i = 1
        elif self.phase in ("carry_watch", "carry_wait") or (
                self.phase in ("test", "verify") and "right" in self.evidence.previous):
            action[:, :8] = 0.
            return action
        else:
            return action
        # Keep a loaded linkage and the opposite grasp fixed. The ordinary
        # base velocity includes compensation about the observed jaw.
        robot = self.order[i]
        action[self.order[1-i], :8] = 0.
        action[robot, 4:8] = 0.
        target = obs["controller_target"][robot, 0]
        dz = np.clip(.20*(self.goal[i, 2]-self.pos[i, 2]), -self.speed/20, self.speed/20)
        action[robot, 3] = (np.clip(target+dz, 0., 1.2)-target)/.077
        return np.clip(action, -1., 1.)


class CarryPolicy(TwinPolicy):
    def __init__(self, *, variant, model):
        row, _ = _profile(variant)
        super().__init__(variant=TWIN[row[0]], model=model)
        self.variant = variant

    def entry_factory(self, *args):
        entry = CarryEntry(*args, variant=self.variant, model=self.model)
        entry.evidence = self.evidence
        return entry
