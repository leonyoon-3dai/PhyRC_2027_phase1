"""Short RGB-D corrections between measured approach, entry and wrist tests."""
import numpy as np

from .measured_entry import MeasuredEntry, _log


VARIANTS = ("bridge", "bridge-soft")


class BridgeEntry(MeasuredEntry):
    """Wearer left stays seated while the opposite corner passes the right tip."""

    def __init__(self, hands, limbs, front, geo, *, variant="bridge", model=None, predictor=None):
        if variant not in VARIANTS or predictor is not None:
            raise ValueError("Expected a bridge profile and optional measured MLP")
        super().__init__(hands, limbs, front, geo, variant="measured", model=model)
        self.profile = self.bridge_variant = variant
        self.soft = variant == "bridge-soft"

    def reset(self):
        super().reset()
        self.glimpse = self.lip = None
        self.views = self.brakes = self.draws = self.adjustments = 0
        self.resume = None
        self.finished = False

    def _bridge(self, reason):
        _log("WristBridge", step=int(self.tick), variant=self.profile, reason=reason,
             phase=self.phase, observed=self.state, left=self.left_held,
             jaw_mm=((self.pos[self.active]-self.tip[self.active])*1000).round(1).tolist(),
             lip_mm=self.lip)

    def _lost(self, i):
        self.resume = None
        self.glimpse = None
        super()._lost(i)

    def step(self, obs, jaws, support):
        # Use the centred upper lip along the anatomical right forearm (mm)
        # for response only. It cannot authorize a test or prove retention.
        sides = getattr(support.depth, "sides", None)
        patches = sides[0]["patches"] if sides and sides[0] else ()
        self.lip = min((int(p["yz"][0]) for p in patches if p["overlap"]
                        and p["x"][0] <= -8 and p["x"][1] >= 8
                        and -50 <= p["yz"][0] and 18 <= p["yz"][1] < 145), default=None)
        return super().step(obs, jaws, support)

    def _act(self, obs):
        a = super()._act(obs)
        if self.phase.startswith("bridge_"):
            # Keep all joints except the moving base and lift stationary.
            # In particular never apply the unloaded inverse linkage at rest.
            i = 0 if self.phase in ("bridge_left", "bridge_view") else 1
            robot = self.order[i]
            a[self.order[1-i], :8] = 0.
            a[robot, 4:8] = 0.
            target = obs["controller_target"][robot, 0]
            dz = np.clip(.18*(self.goal[i, 2]-self.pos[i, 2]), -self.speed/20, self.speed/20)
            a[robot, 3] = (np.clip(target+dz, 0., 1.2)-target)/.077
        return a

    def _finish_path(self, reason):
        if (reason == "end" and self.route == "LEFT" and not self.protected
                and not any(self.tested) and self.state[0] in ("unknown", "tip")):
            self._record(reason)
            self._bridge("first_view")
            return self._move("bridge_left", self.pos, .030,
                              np.rad2deg(self.heading)-[5., 0.])
        return super()._finish_path(reason)

    def _first(self):
        # Seek the last paired-lip pose, never a nominal position derived
        # from a saved start. A single glimpse is not a passed wrist test.
        if self.exposed[0] >= 3:
            return self._retry()
        if self.age < 9:
            return
        if self.glimpse is not None and self.adjustments < 3:
            step, pose = self.glimpse
            delta = pose-self.pos[0]
            distance = np.linalg.norm(delta)
            if self.tick-step <= 64 and .004 < distance < .075:
                self.adjustments += 1
                end = self.pos.copy()
                end[0] += delta*min(1., .012/distance)
                self._bridge("first_recenter")
                return self._move("bridge_left", end, .033)
        self._bridge("first_recheck")
        self._move("recheck", self.pos, yaw=np.rad2deg(self.heading)+[5., 0.])

    def _brake(self):
        # At the last low spread the commanded turn can instead push the
        # jaw forward. Cancel yaw compensation before trying that turn again.
        x, y, z = self.pos[1]-self.tip[1]
        if self.phase == "bridge_brake":
            if self.age < 9:
                return
            if self.start_y-y < .003 and y > .063:
                return self._finish_path("stall")
        if self.brakes >= 4 or not (.018 < x < .100 and -.180 < z < -.120 and y < .140):
            return self._finish_path("stall")
        if y <= .056 and x >= .054:
            self._bridge("spread_restored")
            return self._target()
        self.brakes += 1
        self.start_y = y
        end = self.pos.copy()
        end[1, :2] += np.clip([.066-x, .042-y], [-.008, -.022], [.008, 0.])
        self._bridge("brake_turn")
        self._move("bridge_brake", end, .040 if self.soft else .052)

    def _pause(self, resume):
        self.resume = resume
        self._bridge("shield_left")
        self._move("measured_pause", self.pos)

    def _wait(self):
        if self.left_held and self.seen[1] >= 2:
            self.resume = None
            self._bridge("right_probe")
            return self._probe(True)
        if self.age >= 16:
            # No usable view after the pivots, or a stationary lip. Make
            # one last change of view then hand back to normal recovery.
            self.finished = True
            self.resume = None
            self._bridge("lip_stall" if self.left_held else "left_unresolved")
            return self._move("recheck", self.pos, yaw=np.rad2deg(self.heading)+[0., -5.])
        if not self.left_held:
            # A missing reading is neither release nor permission to start
            # the other approach again. Pivot about the measured left jaw.
            if self.phase == "bridge_view":
                if self.age >= 10:
                    self._move("measured_pause", self.pos)
            elif self.age >= 6 and self.views < 3 and not self.exposed[0]:
                yaw = np.rad2deg(self.heading)
                yaw[0] += (4., -7., 3.)[self.views]
                self.views += 1
                self._bridge("left_view")
                self._move("bridge_view", self.pos, .022, yaw)
            return
        if self.resume == "spread":
            self.resume = None
            return self._brake()
        if self.resume == "rise":
            self.resume = None
            return self._target()
        if self.exposed[1] >= 3:
            self.resume = None
            self._bridge("right_exposed")
            return self._retry()
        if self.state[1] not in ("tip", "rising") or self.lip is None:
            return
        if self.draws and self.lip < self.last_lip+3:
            return
        # Small straight draws replace the long follow from a partial tip.
        # Do not spend more travel when the lip does not follow the jaw.
        end = self.pos.copy()
        end[1] += (.009 if self.soft else .014)*self.along[1]
        if (self.draws >= 8 or end[1, 1]-self.tip[1, 1] < -.145
                or np.linalg.norm(end[1]-end[0]) > .405):
            return
        self.draws += 1
        self.last_lip = self.lip
        self._bridge("short_draw")
        self._move("bridge_draw", end, .027 if self.soft else .038)

    def _advance(self, obs, jaws, evidence):
        if self.route == "LEFT" and self.phase in ("trajectory_pivot", "trajectory_seat"):
            if self.state[0] in ("wrist", "tip"):
                self.glimpse = self.tick, self.pos[0].copy()
        if self.phase == "bridge_left":
            if self.seen[0] >= 2:
                return self._probe(True)
            if self.seen[1] >= 2:
                self.recovering = True
                return self._transfer(0)
            return self._first()
        if self.active == 1 and self.route == "RIGHT" and (
                self.phase.startswith("bridge_") or self.phase == "measured_pause"
                or self.phase in ("trajectory_spread", "trajectory_draw", "trajectory_seat")):
            if not self.tested[0] or "left" not in evidence["tests"]:
                return self._lost(0)
            self.left_held = bool(evidence["left"])
            if self.phase == "bridge_brake":
                if not self.left_held:
                    return self._pause("spread")
                if self.seen[1] >= 2:
                    return self._probe(True)
                return self._brake()
            if (self.phase == "trajectory_spread" and self.point == 11
                    and self.pos[1, 1]-self.tip[1, 1] > .063 and self.seen[1] < 2):
                return self._brake() if self.left_held else self._pause("spread")
            if self.phase == "trajectory_seat" and not self.left_held:
                return self._pause("draw")
            if self.phase == "bridge_draw":
                if (self.left_held and self.seen[1] < 2 and self.age < 12
                        and self.state[1] in ("tip", "rising")
                        and np.linalg.norm(self.goal[1]-self.pos[1]) > .003):
                    return
                self._move("measured_pause", self.pos)
            if self.phase in ("measured_pause", "bridge_view"):
                if (not self.finished and self.resume is None
                        and 13 <= self.point <= 20 and not self.tries[1]):
                    self.resume = "rise" if self.point < 17 else "draw"
                    self._bridge("shield_left")
                if self.resume:
                    return self._wait()
        return super()._advance(obs, jaws, evidence)
