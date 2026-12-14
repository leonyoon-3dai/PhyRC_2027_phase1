"""V9. Present the hem and optionally guide it over the wrists."""
import numpy as np

UP = np.array([0., 0., 1.])


def neckline(obs, i, axes, ends, colors, cloud):
    """Classify the distant collar, excluding the broad, near pickup band."""
    cam = i+3
    _, yellow, _ = colors(obs, cam)
    x, y, z = (cloud(obs, cam, yellow) @ axes-ends.mean(0)).T
    collar = (x > .33) & (x < .65) & (abs(y) < .13) & (abs(z) < .04)
    apex = x[collar & (abs(y) < .03)]
    edges = [x[collar & (y*sign > .04)] for sign in (-1, 1)]
    if len(apex) < 2 or min(map(len, edges)) < 2:
        return None
    relief = np.array([np.median(edge) for edge in edges]) - np.median(apex)
    if relief.min() > .022:
        return True
    if np.max(abs(relief)) < .012 and np.ptp(x[collar]) < .045:
        return False
    return None


def aperture(points, jaws, front):
    """Require separate yellow clusters on adjacent cross sections of the same band."""
    axis = jaws[1]-jaws[0]
    span = np.linalg.norm(axis)
    if span < .22:
        return None
    axis /= span
    normal = np.cross(front, axis)
    normal /= max(np.linalg.norm(normal), 1e-6)
    rel = points-jaws.mean(0)
    lateral = rel @ axis
    depth = rel @ front
    height = rel @ normal
    # A fold or a far neckline should not count as an opening.
    near = (abs(depth) < .16) & (abs(height) < .19)
    lips = []
    for center in np.linspace(-.24, .24, 7)*span:
        keep = near & (abs(lateral-center) < .039*span)
        section = rel[keep]
        if len(section) < 8:
            lips.clear()
            continue
        # In the tilted opening, the two rims differ both in depth and height.
        h = height[keep]
        order = np.argsort(h)
        split = np.argmax(np.diff(h[order]))+1
        if min(split, len(order)-split) < 3 or h[order[split]]-h[order[split-1]] < .046:
            lips.clear()
            continue
        pair = np.stack([np.median(section[idx], axis=0)
                         for idx in (order[:split], order[split:])])
        if lips and np.linalg.norm(pair-lips[-1], axis=1).max() > .064:
            lips.clear()
        lips.append(pair)
        if len(lips) == 3:
            return np.mean(lips, axis=0)+jaws.mean(0)
    return None


def evidence(obs, geo, jaws, front):
    """Check two calibrated views for the same gap. A missing view stays unknown."""
    estimates = []
    collars = []
    for cam in (3, 4, 1, 2):
        _, yellow, _ = geo.colors(obs, cam)
        pts = geo.cloud(obs, cam, yellow)
        # The neck trim hangs well below both grasped edges. Require
        # matching centres on distinct robots, outside the aperture region.
        rel = pts-jaws.mean(0)
        c = pts[(rel[:, 2] < -.32) & (rel[:, 2] > -.65)
                & (np.linalg.norm(rel[:, :2], axis=1) < .24)]
        if len(c) >= 6:
            collars.append((cam, np.median(c, axis=0)))
        estimate = aperture(pts, jaws, front)
        if estimate is not None:
            estimates.append((cam, estimate))
    neck_down = any(i % 2 != j % 2 and np.linalg.norm(a-b) < .065
                    for i, a in collars for j, b in collars)
    for cam, a in estimates:
        for other, b in estimates:
            if cam % 2 == other % 2:
                continue
            if np.linalg.norm(a-b, axis=1).max() < .038:
                return neck_down, float(np.linalg.norm((a+b)[0]-(a+b)[1])/2)
    return neck_down, None


def reach_speed(action, target):
    """Forward jaw speed from arm travel and wrist pitch at 20 Hz, yaw zero."""
    pitch = target[3]
    sweep = .295358*(np.cos(pitch+.275*action[6])-np.cos(pitch))
    return 20*(.0605*action[4] + sweep)


def targets(axes, origin, hands, flip, guided=False, span_limit=None, middle=False):
    """Continuous waypoints around the aisle centre. Distances are in metres."""
    forward, across, _ = axes.T
    center = hands.mean(0)
    lateral = hands[1]-hands[0]
    lateral[2] = 0.
    lateral /= np.linalg.norm(lateral)
    front = np.cross(lateral, UP)
    # Register the aisle from the initial robot pair; the hands can be offset.
    aisle = center + ((origin.mean(0)[1]-center@across)*across)
    side = np.array([-1., 1.])
    reach = .48
    bearing = np.arctan2(forward[1], forward[0])
    splay = -side*np.pi/2 + np.arctan2(.08742, reach)
    height = .065
    slack = .010 if middle else 0.

    def pose(phi, pos, width, tilt, reserve=0.):
        if span_limit is not None:
            span = span_limit-reserve
            if middle:
                # Keep room to inspect a short hem when adding the height
                # split. Never widen to reach the preferred viewing width.
                visible = min(.20, .97*span)
                cap = .5*np.sqrt(span**2-visible**2)
                tilt = np.clip(tilt, -cap, cap)
            width = min(width, np.sqrt(span**2-(2*tilt)**2))
        line = np.cos(phi)*across-np.sin(phi)*forward
        return (pos+np.outer(side, width*.5*line+tilt*UP), bearing+phi+splay)

    # Open the two base headings before narrowing the grip spacing.
    # Retreat while turning inward. Otherwise the bases swing beyond
    # the jaws into the near table edges before clearing the corners.
    ready = aisle + .64*forward + height*UP
    yield 'face_in', 96 if guided else 115, *pose(0., ready, .46, 0.), reach
    pivot = ready
    yield 'slacken', 38 if guided else 57, *pose(0., pivot, .35, .022, slack), reach
    if flip:
        # A half turn about gravity swaps the supported ends. Bend the centre
        # path away from the near mast and keep the far base in the aisle.
        for n in range(1, 201):
            phi = np.pi*n/200
            pos = pivot + .36*np.sin(phi)**6*forward + .45*np.sin(2*phi)*across
            # Start reshaping during the last 81 turn waypoints. The
            # turn path and the time allocated to it stay unchanged.
            phase = 'turn_roll' if guided and n >= 120 else 'turn'
            yield phase, 1, *pose(phi, pos, .35, .022, slack), reach
    yaw = np.arctan2(front@across, front@forward)
    phi = yaw + (np.pi if flip else 0.)
    if guided:
        # Both wrists have room to roll before the first hand comes near.
        approach = center + .18*front + .055*UP
        yield 'present_hem', 95, *pose(phi, approach, .385, -.045 if flip else .045), reach
        return
    approach = center + .36*front + .035*UP
    yield 'present_hem', 85, *pose(phi, approach, .355, -.05 if flip else .05), reach
    # Reduce lateral tension after the roll, retaining the same height split
    # and stand-off to let the folded side of the hem relax.
    yield 'inspect', 42, *pose(phi, approach, .320, -.065 if flip else .065), reach


class Opening:
    def __init__(self, geo, pickup, hands, guide=None):
        self.geo = geo
        self.guide = guide
        self.middle = getattr(guide, "middle", None) is not None
        self.path = iter(targets(pickup.axes, pickup.origin, hands, pickup.neck_up,
                                 guide is not None, getattr(guide, "span_limit", None), self.middle))
        self.flip = pickup.neck_up
        if self.guide and self.flip:
            # R0 +1.30 rad, R1 -1.10 rad on the two opposing axes.
            self.guide.roll, self.guide.twist = 1.20, .10
        self.front = np.cross(hands[1]-hands[0], UP)
        self.front /= np.linalg.norm(self.front)
        self.remaining = self.seen = self.age = 0
        self.unresolved = 0
        self.label = None
        self.finished = False

    def __call__(self, obs, tick, jaws):
        action = np.zeros((2, 9), np.float32)
        base = obs['base_pose_world']
        rotations = np.stack([self.geo.rot(b) for b in base])
        headings = np.arctan2(rotations[:, 1, 0], rotations[:, 0, 0])
        if self.label is None:
            self.goal, self.yaw, self.reach = jaws.copy(), headings, .60
        if not self.remaining and not self.finished:
            item = next(self.path, None)
            if item is None:
                self.finished = True
            else:
                label, self.remaining, self.end, self.angles, self.extension = item
                if (label == "present_hem" and getattr(self.guide, "diagonal", None)
                        and self.guide.limbs is not None):
                    # Rotate both pinch axes while approaching, before the
                    # height split. The controller is still outside the hands.
                    g = self.guide
                    g.stage = 1
                    self.end, g.roll, g.twist, _ = g.diagonal.target(
                        g.stage, g.limbs, self.front, self.flip, g.span_limit)
                if label != self.label:
                    print(f"Transfer step={tick} phase={label}", flush=True)
                    self.label = label
        if self.guide and (self.finished or self.guide.started):
            self.guide.update(self, obs, tick, jaws)
        velocity = np.zeros_like(jaws)
        omega = np.zeros(2)
        # Keep tracking the same waypoint if a robot falls behind.
        error = np.linalg.norm(self.goal-jaws, axis=1).max()
        if self.remaining and error < .055:
            velocity = (self.end-self.goal)*20/self.remaining
            delta = self.angles-self.yaw
            omega = np.arctan2(np.sin(delta), np.cos(delta))*20/self.remaining
            self.goal += velocity/20
            self.yaw = self.yaw + omega/20
            self.reach += (self.extension-self.reach)/self.remaining
            self.remaining -= 1
        for i, rot in enumerate(rotations):
            diff = self.yaw[i]-headings[i]
            turn = omega[i]+3*np.arctan2(np.sin(diff), np.cos(diff))
            action[i, 2] = np.clip(turn/2.86, -.22, .22)
            v = (velocity[i]+3.4*(self.goal[i]-jaws[i])) @ rot
            x, y = obs['grasp_pose_base'][i, :2]
            v[:2] += 2.86*action[i, 2]*np.array([y, -x])
            self.geo.joints(action[i], obs['controller_target'][i], self.goal[i, 2]-base[i, 2],
                            reach=self.reach, pitch=.22, speed=.075)
            if self.middle:
                # Both arms retract during face_in. As their axes come to
                # oppose each other, uncompensated travel stretches the hem.
                v[0] -= reach_speed(action[i], obs['controller_target'][i])
            action[i, :2] = np.clip(v[:2]/.616, -1., 1.)
            if (self.label in ('turn_roll', 'present_hem', 'inspect', 'level_hem')
                    or (self.guide and self.guide.started)):
                # The jaw axes oppose one another. The supported rolls in
                # guided mode differ from the original hem-only policy.
                roll = (2*i-1) * (1. if self.flip else -1.) * .96
                if self.guide:
                    roll = (1-2*i) * (1. if self.flip else -1.) * self.guide.roll + self.guide.twist
                cap = .065 if self.guide else .04
                action[i, 7] = np.clip((roll-obs['controller_target'][i, 4])/.275, -cap, cap)
        if self.finished and not self.guide:
            self.age += 1
            # Measured ordering is necessary, but does not by itself establish
            # which layer faces down. Keep the independent visual check separate.
            order = np.cross(self.front, jaws[1]-jaws[0])[2]
            aligned = order < -.27 if self.flip else order > .27
            down, gap = (evidence(obs, self.geo, jaws, self.front)
                         if aligned and error < .025 else (False, None))
            # A visible gap with an occluded collar is a reason to hold.
            self.unresolved = (self.unresolved+1 if aligned and error < .025 and gap is None else 0)
            self.seen = self.seen+1 if down and gap is not None else 0
            if self.age % 40 == 1 or self.seen == 10 or self.age == 24:
                print(f"Hem step={tick} swapped={order < 0} aligned={aligned} "
                      f"neck_below={down} gap_m={gap} consecutive={self.seen}", flush=True)
            # Reserve 40 steps for height correction and 20 for a second look.
            # Stay in level_hem after the move so it can only trigger once.
            if self.label == 'inspect' and self.unresolved == 24 and tick + 60 <= 1200:
                self.end = self.goal.copy()
                self.end[:, 2] = self.goal[:, 2].mean()
                self.label, self.remaining, self.finished = 'level_hem', 40, False
                self.seen = self.age = self.unresolved = 0
                print(f"Transfer step={tick+1} phase=level_hem", flush=True)
        return action
