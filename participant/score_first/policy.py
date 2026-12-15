"""Two Stretch robots, closed-loop CP3 hem pickup. Only public observations."""
import numpy as np

# Static mount calibration from the published Stretch 4 USD and policy_interface.json.
# Optical XYZ -> base for the head, -> grasp frame for the wrist.
HEAD = np.array([[0, -.5735762, .8191522, .0856386],
                 [-1, 0, 0, 0], [0, -.8191522, -.5735762, 1.562118]])
WRIST = np.array([[0, -.2095256, .9778032, -.233938],
                  [-1, 0, 0, 0], [0, -.9778032, -.2095256, .057]])
FOCAL = 128 / np.tan(np.deg2rad(35))


def rot(pose):
    w, x, y, z = pose[3:]
    return np.array([[1-2*(y*y+z*z), 2*(x*y-w*z), 2*(x*z+w*y)],
                     [2*(x*y+w*z), 1-2*(x*x+z*z), 2*(y*z-w*x)],
                     [2*(x*z-w*y), 2*(y*z+w*x), 1-2*(x*x+y*y)]])


def world(p, pose):
    return p @ rot(pose).T + pose[:3]


def colors(obs, cam):
    r, g, b = obs["rgb"][cam].astype(np.int16).transpose(2, 0, 1)
    z = obs["depth"][cam, ..., 0]
    valid = obs["depth_valid"][cam, ..., 0] & np.isfinite(z) & (z > 0)
    blue = valid & (b > 105) & (b-r > 40) & (b-g > 38)
    yellow = valid & (r > 150) & (g > 130) & (b < 135) & (r-b > 65) & (g-b > 55)
    grey = valid & (r > 155) & (abs(r-b) < 16) & (abs(r-g) < 16)
    return blue, yellow, grey


def cloud(obs, cam, mask, stride=1):
    v, u = np.nonzero(mask)
    v, u = v[::stride], u[::stride]
    z = obs["depth"][cam, v, u, 0]
    xyz = np.stack(((u-127.5)*z/FOCAL, (v-127.5)*z/FOCAL, z), axis=1)
    tf = WRIST if cam < 3 else HEAD
    p = xyz @ tf[:, :3].T + tf[:, 3]
    i = (cam-1) % 2
    if cam < 3:
        p = world(p, obs["grasp_pose_base"][i])
    return world(p, obs["base_pose_world"][i])


def find_hem(obs, i, axes):
    """Use the near yellow band on the blue body. Require both ends in frame."""
    cam = i+3
    blue, yellow, grey = colors(obs, cam)
    if blue.sum() < 400 or yellow.sum() < 32:
        return None
    body = cloud(obs, cam, blue, 5) @ axes
    band = cloud(obs, cam, yellow) @ axes
    center = np.median(body, axis=0)
    near = (band[:, 0] < center[0]-.08) & (abs(band[:, 2]-center[2]) < .06)
    if near.sum() < 30:
        return None
    cols = np.nonzero(yellow)[1][near]
    if np.percentile(cols, 1) <= 2 or np.percentile(cols, 99) >= 253:
        return None
    hem = band[near]
    lo, hi = np.percentile(hem[:, 1], [1, 99])
    if not .37 < hi-lo < .68:
        return None
    top = cloud(obs, cam, grey, 6) @ axes
    top = top[(abs(top[:, 1]-center[1]) < .7) & (abs(top[:, 0]-center[0]) < .58)
              & (abs(top[:, 2]-center[2]) < .055)]
    if len(top) < 40:
        return None
    height = np.median(top[:, 2])
    # Aim the jaw midpoint just outside each corner, one finger over the band.
    corners = []
    for edge, sign in ((lo, -1), (hi, 1)):
        samples = hem[abs(hem[:, 1]-edge) < .07, 0]
        # A percentile can fall in a gap between disconnected patches.
        if not len(samples):
            return None
        corners.append([np.median(samples), edge+sign*.014, height])
    ends = np.array(corners)
    return ends if np.isfinite(ends).all() else None


def wrist_corner(obs, i, axes, guess):
    blue, yellow, _ = colors(obs, i+1)
    if yellow.sum() < 20 or blue.sum() < 100:
        return None
    pts = cloud(obs, i+1, yellow, 2) @ axes
    pts = pts[(abs(pts[:, 0]-guess[0]) < .09) & (abs(pts[:, 1]-guess[1]) < .18)
              & (abs(pts[:, 2]-guess[2]) < .08)]
    if len(pts) < 15:
        return None
    side = np.percentile(pts[:, 1], 2 if i == 0 else 98)
    end = pts[abs(pts[:, 1]-side) < .055]
    if len(end) < 8:
        return None
    return np.array([np.median(end[:, 0]), side+(.014 if i else -.014)])


def follows(obs, i):
    """Is there visible cloth still near the fingertips after the test lift?"""
    blue, yellow, _ = colors(obs, i+1)
    pts = cloud(obs, i+1, blue | yellow, 3)
    jaw = world(obs['grasp_pose_base'][i, :3], obs['base_pose_world'][i])
    return (np.linalg.norm(pts-jaw, axis=1) < .063).sum() >= 25


def drive(delta):
    # Acceleration-limited braking, then proportional control for final approach.
    distance = np.abs(delta)
    return np.sign(delta) * np.minimum(3.4*distance, np.sqrt(1.65*distance)) / .616


PITCH = .96
REACH = .60


def joints(action, target, height, reach=REACH, pitch=PITCH, yaw=0., speed=.22):
    # Inverse of the published gripper-center linkage, metres and radians.
    lift = height - .1782205 + .295358*np.sin(pitch)
    arm = reach - .1709 - .295358*np.cos(pitch)*np.cos(yaw) - .08742*np.sin(yaw)
    desired = [np.clip(lift, 0., 1.20), np.clip(arm, 0., .52), yaw, pitch, 0.]
    action[3:8] = np.clip((desired-target[:5])/[.077, .0605, .275, .275, .275],
                          -speed, speed)


class Pickup:
    def __init__(self, neckline=None, outer_grip=False, inner_grip=False, upper=None, middle=None):
        self.neckline = neckline
        if outer_grip and inner_grip:
            raise ValueError("Choose one corner adjustment")
        self.outer_grip = outer_grip
        self.inner_grip = inner_grip
        self.upper = upper
        self.planner = middle
        self.reset()

    def reset(self):
        self.middle = self.planner
        if self.middle is not None:
            self.middle.reset()
        if self.upper is not None:
            self.upper.reset()
        self.neck_up = None
        self.axes = None
        self.phase = 'scan'
        self.age = 0
        self.goals = None
        self.retry = np.zeros(2, dtype=int)
        self.approach_clear = False
        self.held = np.zeros(2, dtype=bool)
        self.confirm = np.zeros(2, dtype=int)
        self.contact = np.zeros(2, dtype=bool)
        self.fine = np.zeros(2, dtype=bool)
        self.t = 0

    def enter(self, phase):
        print(f"Pickup step={self.t} phase={phase} held={self.held.tolist()}", flush=True)
        self.age = 0
        self.phase = phase

    def __call__(self, obs):
        a = np.zeros((2, 9), dtype=np.float32)
        base = obs['base_pose_world'].astype(float)
        grips = obs['grasp_pose_base']
        target = obs['controller_target']
        if self.axes is None:
            forward = rot(base[0])[:, 0]
            forward[2] = 0.
            forward /= np.linalg.norm(forward)
            up = np.array([0., 0., 1.])
            self.axes = np.column_stack((forward, np.cross(up, forward), up))
            self.origin = base[:, :3] @ self.axes
        b = base[:, :3] @ self.axes
        jaw = np.stack([world(g[:3], p) for g, p in zip(grips, base)]) @ self.axes
        heading = np.stack([rot(p)[:, 0] @ self.axes for p in base])
        err = np.arctan2(heading[:, 1], heading[:, 0])
        self.t += 1
        self.age += 1

        def move(i, delta, cap=1.):
            local = (self.axes[:2, :2] @ delta) @ rot(base[i])[:2, :2]
            a[i, :2] = np.clip(drive(local), -cap, cap)
            a[i, 2] = np.clip(-err[i]*1.1, -.35, .35)

        if self.phase == 'scan':
            # Strafe outward along the row. Wait for a fully visible hem.
            if self.age % 2 == 1:
                for i in range(2):
                    found = find_hem(obs, i, self.axes)
                    if found is not None:
                        if self.neckline is not None:
                            self.neck_up = self.neckline(obs, i, self.axes, found, colors, cloud)
                            if self.neck_up is None:
                                continue
                            print(f"Hem step={self.t} V_up={self.neck_up}", flush=True)
                        self.goals = found
                        self.enter('approach')
                        break
            if self.phase == 'scan':
                for i, sign in enumerate((-1, 1)):
                    extent = 2.95 if (self.age//150) % 2 == 0 else 0.
                    step = self.origin[i, :2] + [.26, sign*extent] - b[i, :2]
                    move(i, step, .78)
                    joints(a[i], target[i], .50, .47, 0.)
                return a

        goals = self.goals
        active = np.flatnonzero(~self.held)
        sequential = self.neckline is not None
        if sequential and not self.held.any() and self.phase != 'approach':
            # Keep R0 clear at hover until R1 has visibly lifted its edge.
            active = np.array([1])
        if (self.middle is not None and self.held[1] and not self.held[0] and
                (self.phase == 'refine' or self.phase.startswith("middle_"))):
            return self.middle(self, obs, a, b, jaw, err)
        if self.phase == 'approach':
            ready = True
            if np.min(jaw[active, 2]-goals[active, 2]) > .11:
                self.approach_clear = True
            for i in active:
                # Side shift compensates for the wrist offset from the mast.
                goal = goals[i, :2] - [REACH, -.08742]
                delta = goal-b[i, :2]
                if self.approach_clear:
                    move(i, delta)
                joints(a[i], target[i], goals[i, 2]+.205-b[i, 2])
                if np.max(abs(delta)) > .012 or abs(jaw[i, 2]-goals[i, 2]-.205) > .02:
                    ready = False
            if ready:
                self.enter('refine')
        elif self.phase == 'refine':
            for i in active:
                if 5 <= self.age <= 16 and not self.fine[i]:
                    fix = wrist_corner(obs, i, self.axes, goals[i])
                    if fix is not None and np.max(abs(fix-goals[i, :2])) < .08:
                        # Offsets are relative to a fresh wrist observation.
                        # After a changed first grip, retry the original corner.
                        attempt = self.retry[i]
                        outer = self.outer_grip and sequential and i == 0 and self.held[1]
                        if outer or self.inner_grip:
                            attempt -= 1
                        if attempt < 0:
                            inward = -.020 if outer else .020
                        else:
                            inward = (0., .025, .045)[attempt % 3]
                        fix[1] += (1 if i == 0 else -1) * inward
                        if self.outer_grip or self.inner_grip:
                            print(f"Pickup step={self.t} R{i} inward_m={inward}", flush=True)
                        goals[i, :2] = fix
                        self.fine[i] = True
                if (self.upper is not None and i == 0 and self.held[1]
                        and not self.retry[i] and self.fine[i] and self.age in (10, 14, 18)):
                    self.upper.inspect(obs, self.axes, goals[i], self.t)
                move(i, goals[i, :2]-jaw[i, :2], .14)
            if self.age >= 26 and all(self.fine[active]):
                self.enter('lower')
            elif self.age > 40:
                # Do not close blindly when a wrist is occluded.
                if not self.held.any():
                    self.fine.fill(False)
                    self.enter('scan')
                else:
                    self.enter('occluded')
        elif self.phase == 'occluded':
            if self.age >= 20:
                self.enter('refine')
        elif self.phase == 'lower':
            for i in active:
                if self.contact[i]:
                    continue
                height = jaw[i, 2] - goals[i, 2]
                if i == 0 and self.upper is not None and self.upper.target is not None:
                    # Set an absolute lift target before the jaw starts descending.
                    # A late stop leaves the servo commanded below the table.
                    top = self.upper.target
                    joints(a[i], target[i], goals[i, 2]+top-b[i, 2],
                           speed=.109 if height > .062 else .050)
                    if abs(height-top) <= .002 and abs(a[i, 3]) <= .002:
                        self.contact[i] = True
                        print(f"Pickup step={self.t} high_reached_m={height:.4f}", flush=True)
                    elif self.age > 65:
                        self.enter('recover')
                        return a
                    continue
                loaded = obs['joint_position'][i, 9]-target[i, 3] < -.023
                if (height < .01 and loaded) or height < -.011 or self.age > 65:
                    self.contact[i] = True
                    continue
                joints(a[i], target[i], goals[i, 2]-.043-b[i, 2],
                       speed=.109 if height > .062 else .050)
            if all(self.contact[active]):
                self.enter('settle')
        elif self.phase == 'settle':
            if self.age >= 10:
                self.enter('close')
        elif self.phase == 'close':
            a[active, 8] = 1.
            if self.age >= 19:
                raised = self.upper is not None and self.upper.target is not None
                self.enter('sample' if raised else 'test')
        elif self.phase == 'sample':
            # A short trial lift exposes differential motion for post-run review.
            # Keep R1 still. This does not confirm that just one layer was caught.
            top = self.upper.target
            height = jaw[0, 2] - goals[0, 2]
            joints(a[0], target[0], goals[0, 2]+top+.025-b[0, 2], speed=.028)
            if abs(height-top-.025) <= .002 or self.age >= 26:
                print(f"Pickup step={self.t} high_sample_m={height:.4f}", flush=True)
                self.enter('test')
        elif self.phase == 'test':
            for i in active:
                # Limit drag on the free corner during a single-sided lift.
                rise = .105 if sequential and not self.held.any() else .15
                joints(a[i], target[i], goals[i, 2]+rise-b[i, 2],
                       speed=.028 if self.age < 13 else .085)
            if self.age >= 50:
                if sequential:
                    self.confirm[active] = 0
                else:
                    self.confirm.fill(0)
                self.enter('verify')
        elif self.phase == 'verify':
            for i in active:
                if follows(obs, i):
                    self.confirm[i] += 1
            if self.age >= 10:
                if not sequential:
                    self.held |= self.confirm >= 7
                    self.enter('support' if self.held.all() else 'recover')
                    return a
                self.held[active] |= self.confirm[active] >= 7
                if self.held[1] and not self.held[0] and 0 not in active:
                    self.fine[0] = False
                    self.enter('refine')
                elif self.held.all():
                    self.confirm.fill(10)
                    self.enter('support')
                else:
                    self.enter('recover')
        elif self.phase == 'recover':
            # Hold a supported edge. Only the failed gripper opens and re-aims.
            for i in active:
                a[i, 8] = -1.
                joints(a[i], target[i], goals[i, 2]+.205-b[i, 2])
            if self.age >= 28:
                if self.upper is not None:
                    self.upper.reset()
                self.retry[active] += 1
                self.contact[active] = False
                self.fine[active] = False
                self.enter('refine')
        elif self.phase == 'support':
            if self.age % 10 == 0:
                for i in range(2):
                    gap = obs["fingertip_origin_distance"][i, 0]
                    if follows(obs, i):
                        self.confirm[i] = 10
                    elif gap < .048:
                        self.confirm[i] -= 3
                self.held &= self.confirm > 0
                if not self.held.all():
                    self.enter('recover')
        return a


def load_policy(checkpoint, observation_space, action_space):
    return Pickup()
