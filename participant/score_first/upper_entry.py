"""Short, observed draws after bilateral wrist retention.

All distances are metres in Entry's wearer frame. Yellow hem positions are
limited to the neighborhood of each grasp. The sleeve edges are blue, like
the panel. A visible wrist beyond a blue band guides a motion but does not
establish which opening it passed through. No dressing outcome is inferred.
"""
import numpy as np

from .offline_entry import Entry, NAMES, UP


def _agree(values, tolerance=.045):
    """Median of the largest group with at least two calibrated views."""
    if len(values) < 2:
        return None
    points = np.asarray(values).reshape(len(values), -1)
    distance = np.linalg.norm(points[:, None]-points, axis=2)
    close = distance < tolerance
    best = close[close.sum(axis=1).argmax()]
    if best.sum() < 2:
        return None
    return np.median(np.asarray(values)[best], axis=0)


def _shoulder(points, gray, elbow):
    """Estimate a lateral shoulder surface where striped torso meets upper arm."""
    x, y, z = points.T
    body = ((abs(x) < .13) & (y < elbow[1]-.10) & (y > elbow[1]-.38)
            & (z > elbow[2]-.30) & (z < elbow[2]-.035))
    if body.sum() < 30 or np.ptp(np.percentile(gray[body], [10, 90])) < 65:
        return None
    depth = np.median(y[body])
    arm = ((abs(x-elbow[0]) < .060) & (abs(y-depth) < .055)
           & (z > elbow[2]-.17) & (z < elbow[2]+.035))
    if arm.sum() < 8 or np.ptp(np.percentile(gray[arm], [10, 90])) < 45:
        return None
    return np.median(points[arm & (z >= np.median(z[arm]))], axis=0)


def _bands(views, tip, basis, jaw, length, wrist):
    """Follow the hem and sample two-view blue coverage along the static arm."""
    rims, reach, flank, near_grip = [], [], [], False
    covered = np.zeros((len(views), 16), dtype=bool)
    for cam, (blue, yellow) in enumerate(views):
        distance = np.linalg.norm(yellow-jaw, axis=1)
        near_grip |= bool((distance < .065).sum() >= 4 or
                          (np.linalg.norm(blue-jaw, axis=1) < .065).sum() >= 4)
        x, y, z = ((yellow-tip) @ basis).T
        hem = ((abs(x) < .082) & (abs(z) < .165) & (y >= wrist-.020)
               & (y < length+.35) & (distance < .19))
        if hem.sum() >= 5:
            rims.append(np.median(y[hem]))
        x, y, z = ((blue-tip) @ basis).T
        shell = (np.hypot(x, z) < .090) & (y > wrist) & (y < length+.20)
        if shell.sum() >= 10:
            reach.append(np.percentile(y[shell], 85))
        # Outboard displacement of the observed blue panel at this fist.
        edge = (abs(y) < .075) & (abs(z) < .10) & (abs(x) < .13)
        if edge.sum() >= 8:
            flank.append(np.median(x[edge]))
        # In a single view the fabric must span the forearm laterally in
        # one slice. Fragments at different stations cannot form a band.
        for k in np.unique(np.floor(y[shell]/.035).astype(int)):
            if k*.035 >= max(.110, wrist+.035) and k < covered.shape[1]:
                strip = x[shell & (abs(y-(k+.5)*.035) < .0175)]
                covered[cam, k] = (strip < -.012).sum() >= 3 and (strip > .012).sum() >= 3
    return dict(rim=_agree(rims), blue=_agree(reach, .075), flank=_agree(flank),
                band=bool((covered.sum(axis=0) >= 2).any()), grip=near_grip)


def _exterior(side, reading, length):
    """Possible emergence, requiring two views of the hand AND exposed wrist."""
    if not side or not reading["band"] or not reading["grip"]:
        return False
    # A yellow lip returning to the exposed hand is consistent with loss
    # through the bottom opening. The sleeve edge itself is untrimmed blue.
    if any(p["overlap"] and p["x"][0] <= -8 and p["x"][1] >= 8
           and -15 <= p["yz"][0] <= side["wrist"]+25 for p in side["patches"]):
        return False
    bright = sum(v["warm"] >= 6 and v["shell"] >= 5 for v in side["views"].values())
    rim, blue = reading["rim"], reading["blue"]
    return (bright >= 2 and rim is not None and rim >= length-.045
            and blue is not None and blue >= length-.085)


class UpperEntry(Entry):
    """Keep the original wrist controller through its first authorized pull."""

    def reset(self):
        super().reset()
        self._clear_upper()

    def _clear_upper(self):
        self.upper = False
        self.surface = [None, None]
        self.exit_frames = [0, 0]
        self.advanced = [0, 0]
        self.motion = self.arm = None
        self.looks = self.since_view = self.stalled = 0
        self.repositions = 0
        self.lead = 1

    def _lost(self, i):
        self._clear_upper()
        super()._lost(i)

    def _find_shoulders(self, obs):
        """Use two views before the upper arms disappear behind moving fabric."""
        shoulders = [[], []]
        for cam in (1, 2, 3, 4):
            rgb, depth = obs["rgb"][cam], obs["depth"][cam, ..., 0]
            neutral = (obs["depth_valid"][cam, ..., 0].astype(bool) & (depth > .05)
                       & (depth < 3.) & (np.ptp(rgb, axis=2) < 42))
            points = (self.geo.cloud(obs, cam, neutral, 4)-self.origin) @ self.axes
            gray = rgb[..., 0][neutral][::4]
            for i in (0, 1):
                p = _shoulder(points, gray, self.elbows[i])
                if p is not None:
                    shoulders[i].append(p)
        for i in (0, 1):
            if self.surface[i] is None:
                self.surface[i] = _agree(shoulders[i], .065)

    def _measure_arms(self, obs, jaws):
        views = []
        for cam in (1, 2, 3, 4):
            blue, yellow, _ = self.geo.colors(obs, cam)
            views.append(tuple((self.geo.cloud(obs, cam, mask, stride)-self.origin) @ self.axes
                               for mask, stride in ((blue, 2), (yellow, 1))))
        readings = []
        for i, axis in enumerate(self.along):
            across = np.cross(UP, axis)
            across /= max(np.linalg.norm(across), 1e-7)
            basis = np.column_stack((across, axis, np.cross(axis, across)))
            readings.append(_bands(views, self.tip[i], basis, jaws[i], self.length[i],
                                   self.wrist[i]))
        return readings

    def step(self, obs, jaws, support):
        if self.limbs is not None and any(p is None for p in self.surface):
            self.elbows = (self.limbs[::-1, 2]-self.origin) @ self.axes
            if support.step % 20 == 0:
                self._find_shoulders(obs)
        # Retention sets started only on the first elbow command, after two
        # measured opposite-jaw tests and ten post-test intervals.
        authorized = (support.started is not None and all(self.tested)
                      and all(name in support.tests for name in NAMES))
        if self.phase == "elbow" and authorized and not self.upper:
            self.upper = True
            self.center_yaw = np.rad2deg(self.heading)
            self.length = np.linalg.norm(self.elbows-self.tip, axis=1)
            self.wrist = np.linalg.norm(self.limbs[::-1, 1]-self.limbs[::-1, 0], axis=1)
        if self.upper and not authorized:
            self._clear_upper()
            self._move("verify", (jaws[self.order]-self.origin) @ self.axes)
        if self.upper:
            sides = getattr(support.depth, "sides", None)
            self.since_view += 1
            # Recheck exposed hands immediately. A missing view cannot clear
            # the inherited three-frame slip detector.
            if self.arm is None or self.since_view >= 3 or any(self.exposed):
                self.arm = self._measure_arms(obs, (jaws[self.order]-self.origin) @ self.axes)
                self.since_view = 0
                for i, data in enumerate(self.arm):
                    reached = (data["rim"] is not None and data["rim"] >= self.length[i]-.045
                               and data["blue"] is not None and data["blue"] >= self.length[i]-.085)
                    self.advanced[i] = self.advanced[i]+1 if reached else 0
                    side = sides[1-i] if sides else None
                    emerged = _exterior(side, data, self.length[i])
                    self.exit_frames[i] = self.exit_frames[i]+1 if emerged else 0
                    if emerged and self.advanced[i] >= 2:
                        self.exposed[i] = 0
        return super().step(obs, jaws, support)

    def _inspect(self):
        """Pivot the camera about the measured jaw without pulling on a hidden arm."""
        self.motion = None
        yaw = np.rad2deg(self.heading)
        i = self.looks % 2
        yaw[i] = self.center_yaw[i] + (7 if self.looks % 4 < 2 else -7)
        self.looks += 1
        self._move("arm_view", self.pos, .035, yaw=yaw)

    def _relieve(self, i):
        end = self.pos.copy()
        end[i] -= .009*self.along[i]
        roll = np.rad2deg(self.angles)
        roll[i] += -5 if roll[i] > 0 else 5
        self.stalled = 0
        self.motion = None
        self._move("ease_arm", end, .031, roll=roll)

    def _draw(self):
        # Alternate pulls. An observed edge near both elbows permits a
        # lateral threading attempt. The supporting hand travels much less.
        i = self.lead
        threaded = [n >= 3 for n in self.exit_frames]
        if any(threaded):
            i = 1-threaded.index(True) if not all(threaded) else i
        end = self.pos.copy()
        phase = "forearm_draw"
        advance = .018*self.along[i]
        station = (self.pos[i]-self.tip[i]) @ self.along[i]
        if self.advanced[i] >= 2:
            phase = "sleeve_search"
            # Bring the outer blue material closer to the fist.
            offset = self.arm[i]["flank"]
            shoulder = self.surface[i]
            if shoulder is not None:
                target = shoulder + [(2*i-1)*.070, .048, -.035]
                if threaded[1-i]:
                    phase = "shoulder_reach"
                    # Raise the outer corner before taking it behind the
                    # estimated shoulder. Never approach the head centreline.
                    target[2] = shoulder[2]+.063
                    if self.pos[i, 2] > shoulder[2]+.040:
                        target[1] = shoulder[1]-.034
                diff = target-self.pos[i]
                if np.linalg.norm(diff) < .018:
                    self._relieve(i)
                    self.lead = 1-i
                    return
                advance = .016*diff/np.linalg.norm(diff)
            if phase == "sleeve_search" and offset is not None:
                advance[0] += np.clip(-offset*.2, -.006, .006)
        # Neither elapsed time nor jaw travel establishes cloth passage.
        # Bound even a fresh measured stroke to the vicinity of the last
        # observed hem and keep the tools outboard near the torso.
        rim = self.arm[i]["rim"]
        limit = self.length[i]+(.095 if self.surface[i] is None or self.advanced[i] < 2 else .34)
        if station >= limit or (rim is not None and station > rim+.145):
            self.lead = 1-i
            self.repositions += 1
            if self.repositions % 3:
                self._inspect()
            else:
                self._relieve(i)
            return
        if station > self.length[i]-.020:
            advance[0] += (2*i-1)*np.clip(
                abs(self.elbows[i, 0])+.044-abs(self.pos[i, 0]), 0., .006)
        end[i] += advance*min(1., .020/max(np.linalg.norm(advance), 1e-6))
        other = 1-i
        lag = (self.pos[other]-self.tip[other]) @ self.along[other]
        if not threaded[other] and lag < self.length[other]+.085:
            end[1-i] += .004*self.along[1-i]
        spread = np.linalg.norm(end[i]-end[other])
        limit = max(.47, np.linalg.norm(self.pos[1]-self.pos[0]))
        if spread > limit:
            end[i] = end[other]+(end[i]-end[other])*limit/spread
        self.motion = i, self.pos[i].copy(), rim
        self.lead = 1-i
        self._move(phase, end, .043)

    def _advance(self, obs, jaws, evidence):
        if not self.upper:
            return super()._advance(obs, jaws, evidence)
        # A strict wrist reading may disappear as the hem goes beyond the
        # forearm reference. Require current cloth measurements to continue.
        visible = all(evidence[name] or (r["grip"] and r["rim"] is not None
                      and r["blue"] is not None and r["rim"] > self.wrist[i])
                      for i, (name, r) in enumerate(zip(NAMES, self.arm)))
        if self.phase == "arm_view" and self.age < 12 and not self._arrived():
            return
        if not visible:
            self._inspect()
            return
        if self.age < 5:
            return
        if self.motion is not None:
            i, start, previous = self.motion
            if np.linalg.norm(self.goal[i]-self.pos[i]) > .005 and self.age < 16:
                return
            moved = np.linalg.norm(self.pos[i]-start)
            now = self.arm[i]["rim"]
            stagnant = previous is not None and now is not None and now <= previous+.002
            self.stalled = self.stalled+1 if stagnant else 0
            if moved < .006 or self.stalled >= 2:
                self._relieve(i)
                return
        elif self.phase in ("elbow", "ease_arm") and not self._arrived() and self.age < 15:
            return
        self._draw()
