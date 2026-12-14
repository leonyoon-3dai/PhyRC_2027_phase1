"""Local hand-entry strategies after the same RGB-D pickup."""
from collections import deque
import importlib.util
from pathlib import Path

import numpy as np

ENTRY_MODES = ("both", "lead-r1", "early-r1", "center-r1", "retry-r1", "follow-r0", "v9-hem", "v9-wrist", "v9-astra", "v9-lift", "v9-upper", "v9-diagonal", "v9-scoop")
POSITION_TOLERANCE = .026


def module(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def angle(u, v):
    return np.arctan2(u[0]*v[1]-u[1]*v[0], u[:2] @ v[:2])


def grasp_positions(obs, geometry):
    return np.stack([geometry.world(g[:3], p) for g, p in zip(
        obs['grasp_pose_base'], obs['base_pose_world'])])


def turn_compensation(grasp, yaw_command):
    """Cancel the jaw's horizontal sweep as the two bases turn apart."""
    x, y = grasp[:2]
    omega = 2.86*yaw_command
    return omega*np.array([y, -x])


def lift_span(obs, geometry):
    """Use fingertip midpoints as a proxy for the supported fabric span."""
    pair = [geometry.world(f.mean(0), b) for f, b in zip(
        obs['fingertip_position_base'], obs['base_pose_world'])]
    distance = np.linalg.norm(pair[1]-pair[0])
    if not np.isfinite(distance):
        return .350
    # Leave slack for the two lips. Stay within tested robot separations.
    return float(np.clip(distance-.014, .350, .420))


def plan(start, axes, hands, entry="both"):
    """Targets are relative to the observed grippers and hand surfaces, in metres."""
    if entry not in ENTRY_MODES:
        raise ValueError("Invalid hand entry mode")
    lateral = hands[1]-hands[0]
    lateral[2] = 0
    lateral /= np.linalg.norm(lateral)
    front = np.array([lateral[1], -lateral[0], 0.])
    if front @ axes[:, 0] < .6:
        return []
    offsets = np.array([[-1.], [1.]])
    up = np.array([0., 0., 1.])
    shoulder_line = hands.mean(0)
    # Fold the wrists up to clear the tabletop, then travel along the aisle.
    high = start.copy()
    high[:, 2] = hands[:, 2]+.135
    retreat = high.copy()
    # The bases follow 0.60 m behind the jaws. Keep another 0.48 m in
    # front of the observed hands until lateral travel is complete.
    aisle = .60 + .48
    retreat += np.minimum(0., (shoulder_line-high.mean(0)) @ axes[:, 0]+aisle)*axes[:, 0]
    half = .234
    if entry in ("v9-lift", "v9-upper", "v9-diagonal"):
        # Carry parallel, preserving the supported separation before yaw.
        half = .5*np.clip(abs((start[1]-start[0]) @ axes[:, 1]), .40, .468)
    across = shoulder_line + aisle*axes[:, 0]+offsets*half*axes[:, 1]+.135*up
    at_hands = hands+offsets*.041*lateral
    bias = lateral if entry == "early-r1" else np.zeros(3)
    route = [
        ("lift", high, axes[:, 0], 0., .105, .14),
        ("clear", retreat, axes[:, 0], 0., .105, .22),
        ("carry", across, axes[:, 0], 0., .105, .34),
        ("present", at_hands+.23*front+.115*up, front, .34, .10, .14),
        ("guide", at_hands+.025*front+.073*up-.035*bias, front, .39, .04, .070),
        ("draw", at_hands-.15*front-.012*up-.060*bias, front, .47, .02, .06),
    ]
    if entry in ("v9-hem", "v9-wrist", "v9-astra", "v9-lift", "v9-upper", "v9-diagonal", "v9-scoop"):
        return route[:3]
    if entry == "both":
        return route + [("lower", at_hands-.26*front-.15*up, front, .56, .12, .055)]

    # Bring the R1 sleeve towards its hand by shifting the supported hem
    # toward R0. Compare starting that shift during alignment vs after draw.
    width = np.linalg.norm(at_hands[1]-at_hands[0])

    def lead(shift, depth, drop):
        # Isolate lateral bias: retain the asymmetric pull and the same span.
        if entry in ("center-r1", "follow-r0"):
            shift = 0.
        # Adjust the projected span so the deeper R1 jaw does not stretch
        # the hem beyond the intended three-dimensional jaw separation.
        goals = at_hands - shift*lateral - np.outer(depth, front) - np.outer(drop, up)
        delta = goals[1]-goals[0]
        span = delta @ lateral
        transverse = delta-span*lateral
        target = np.sqrt(max(0., width**2 - transverse @ transverse))
        return goals + offsets*.5*(target-span)*lateral

    route += [
        ("lead", lead(.070, [.22, .27], [.045, .070]), front, .54, .08, .06),
        ("lower", lead(.105, [.28, .37], [.08, .13]), front, .62, .12, .06),
        ("side", lead(.16, [.31, .41], [.11, .17]), front, .70, .12, .05),
    ]
    if entry == "follow-r0":
        # Continue only once the centered route reaches its last goal. Pull
        # the R0 edge first, keep R1 supported, then bring R1 into line.
        route += [
            ("right_pull", lead(0., [.39, .41], [.15, .17]), front, .70, .12, .045),
            ("right_draw", lead(0., [.46, .41], [.19, .17]), front, .70, .12, .040),
            ("left_align", lead(0., [.46, .46], [.19, .19]), front, .70, .12, .040),
            ("forearms", lead(0., [.51, .51], [.22, .22]), front, .70, .12, .040),
        ]
    return route


def visible_exit(obs, geo, hand, front, i):
    """Conservative motion cue only. A visible hand alone does not prove passage.

    In the same RGB-D view look for a light hand and exposed striped wrist,
    then blue fabric further toward the elbow, away from the yellow hem.
    """
    along = -.8 * front - np.array([0., 0., .6])
    for cam in (i+1, i+3):
        r, g, b = obs["rgb"][cam].astype(np.int16).transpose(2, 0, 1)
        z = obs["depth"][cam, ..., 0]
        valid = obs["depth_valid"][cam, ..., 0].astype(bool) & (z > 0) & np.isfinite(z)
        skin = valid & (r > 165) & (r-g > 3) & (r-b > 1) & (r-b < 40)
        if skin.sum() < 6:
            continue
        skin_xyz = geo.cloud(obs, cam, skin)
        if np.count_nonzero(np.linalg.norm(skin_xyz-hand, axis=1) < .065) < 6:
            continue
        blue, yellow, _ = geo.colors(obs, cam)
        dark = valid & (r < 100) & (abs(r-b) < 25) & (abs(r-g) < 25)

        def count(mask, lo, hi, radius):
            pts = geo.cloud(obs, cam, mask) - hand
            depth = pts @ along
            side = np.linalg.norm(pts - depth[:, None]*along, axis=1)
            return np.count_nonzero((depth > lo) & (depth < hi) & (side < radius))

        if (count(dark, .035, .11, .06) >= 6
                and count(blue, .11, .25, .095) >= 15
                and count(blue | yellow, -.06, .055, .055) < 5
                and count(yellow, .05, .25, .095) < 5):
            return True
    return False


def stalled(window):
    """Two seconds at 20 Hz, comparing public grasp centres in the world frame."""
    return len(window) == 41 and np.linalg.norm(np.ptp(np.asarray(window), axis=0)) < .002


def retry_targets(lower, side):
    """Retrace to the last reached target, then retry half the last displacement."""
    _, start, front, spread, pitch, speed = lower
    _, end, _, end_spread, _, end_speed = side
    return [
        ("backoff", start, front, spread, pitch, speed),
        ("reenter", (start+end)/2, front, (spread+end_spread)/2, pitch, end_speed),
    ]


class Transfer:
    def __init__(self, geometry, estimate_hands, vla=None, entry="both"):
        self.geo = geometry
        self.hem = module("hem") if entry in ("v9-hem", "v9-wrist", "v9-astra", "v9-lift", "v9-upper", "v9-diagonal", "v9-scoop") else None
        self.guide = module("guide") if entry in ("v9-wrist", "v9-astra", "v9-lift", "v9-upper", "v9-diagonal", "v9-scoop") else None
        if self.guide:
            self.facing = module("facing")
            self.limb_estimator = module("hands").estimate_limbs
            self.tracker = module("wrist").WristTracker
            upper = module("top_grip").Upper(geometry) if entry == "v9-upper" else None
            self.pickup = geometry.Pickup(self.hem.neckline, outer_grip=entry == "v9-wrist",
                                          inner_grip=entry in ("v9-lift", "v9-upper"), upper=upper)
        else:
            self.pickup = geometry.Pickup(self.hem.neckline) if self.hem else geometry.Pickup()
        self.estimate = estimate_hands
        self.vla = vla
        self.port = module("v9_port") if entry == "v9-astra" else None
        self.entry = entry
        self.reset()

    def reset(self):
        self.pickup.reset()
        if self.vla is not None:
            self.vla.reset()
        self.opening = None
        self.hands = self.limbs = None
        self.route = None
        self.index = self.age = self.tick = 0
        self.lost = np.zeros(2, dtype=int)
        self.paused = False
        self.window = deque(maxlen=41)
        self.exit_views = 0
        self.last_cues = None

    def __call__(self, obs):
        self.tick += 1
        if self.tick == 1 and self.port is not None:
            self.port.reference(obs)
        a = np.zeros((2, 9), np.float32)
        if self.hands is None and self.tick <= 12:
            self.hands = self.estimate(obs)
        if self.guide and self.limbs is None and self.tick <= 12:
            self.limbs = self.limb_estimator(obs)
        if self.route is None:
            settle = 36 if self.hem else 70
            if (self.guide and self.pickup.phase == "support" and self.pickup.age >= 10
                    and all(self.geo.follows(obs, i) for i in range(2))):
                settle = 10
            if self.pickup.phase != "support" or self.pickup.age < settle or self.hands is None:
                return self.pickup(obs)
            start = grasp_positions(obs, self.geo)
            limit = lift_span(obs, self.geo) if self.entry in ("v9-lift", "v9-upper", "v9-diagonal") else None
            self.route = plan(start, self.pickup.axes, self.hands, self.entry)
            if self.hem and self.route:
                guide = (self.guide.Guide(self.hands, self.limbs, self.tracker(self.limbs, self.geo), self.facing)
                         if self.guide else None)
                if self.entry == "v9-scoop":
                    # Retain the original carry, turn and presentation.
                    guide.lift = True
                    guide.scoop = module("diagonal")
                if self.entry == "v9-astra" and self.pickup.neck_up:
                    guide.port = self.port
                if self.entry in ("v9-lift", "v9-upper", "v9-diagonal"):
                    guide.lift = True
                    guide.span_limit = limit
                    if self.entry == "v9-diagonal":
                        guide.diagonal = module("diagonal")
                    print(f"Transfer step={self.tick} span_limit_m={limit:.4f}", flush=True)
                self.opening = self.hem.Opening(self.geo, self.pickup, self.hands, guide)
            print(f"Transfer step={self.tick} waypoints={len(self.route)}", flush=True)
        if self.index >= len(self.route) and self.opening is None:
            return a
        if self.tick % 4 == 0:
            for i in range(2):
                if self.geo.follows(obs, i):
                    self.lost[i] = 0
                elif obs["fingertip_origin_distance"][i, 0] < .047:
                    self.lost[i] += 1
        if self.lost.max() >= 4:
            # A supported edge must not be released on a suspected slip.
            self.window.clear()
            self.exit_views = 0
            if not self.paused:
                self.paused = True
                print(f"Transfer step={self.tick} lost support, holding", flush=True)
            return a
        self.paused = False
        if self.opening is not None and self.index == len(self.route):
            return self.opening(obs, self.tick, grasp_positions(obs, self.geo))
        if (self.entry == "follow-r0" and self.route[self.index][0] == "forearms"
                and self.age == 0):
            if self.tick % 4:
                return a
            front = self.route[self.index][2]
            cues = tuple(
                visible_exit(obs, self.geo, self.hands[i], front, i) for i in range(2))
            if self.last_cues is None:
                print(f"Transfer step={self.tick} phase=check_cuffs")
            if cues != self.last_cues:
                print(f"Visual cues step={self.tick} R0={int(cues[0])} R1={int(cues[1])}")
                self.last_cues = cues
            clear = not self.lost.any() and all(cues)
            self.exit_views = self.exit_views + 1 if clear else 0
            if self.exit_views < 3:
                return a
        if self.entry == "retry-r1" and self.route[self.index][0] == "side":
            # No recovery on a suspected loss. Never loosen either gripper.
            jaw = grasp_positions(obs, self.geo)[1]
            target = self.route[self.index][1][1]
            if self.lost.any() or np.linalg.norm(jaw-target) <= POSITION_TOLERANCE:
                self.window.clear()
            else:
                self.window.append(jaw)
            if stalled(self.window):
                # Replace the final waypoint, so a second retry is impossible.
                self.route[self.index:] = retry_targets(self.route[self.index-1],
                                                        self.route[self.index])
                self.age = 0
                self.window.clear()
        self.age += 1
        label, goal, front, splay, pitch, speed = self.route[self.index]
        if self.age == 1:
            print(f"Transfer step={self.tick} phase={label}", flush=True)
        # Alternate in short, non-overlapping blocks. Do not let the model open
        # the supported jaws or carry a stale prediction across an intervention.
        if self.vla is not None and label in ("guide", "draw", "lower") and self.age <= 16:
            if self.age == 1:
                self.vla.reset()
            proposal = self.vla(obs)
            a[:, :8] = np.clip(proposal[:, :8], -.08, .08)
            return a
        ready = True
        pos = grasp_positions(obs, self.geo)
        for i, base in enumerate(obs['base_pose_world']):
            turn = angle(self.geo.rot(base)[:, 0], front)+(1-2*i)*splay
            a[i, 2] = np.clip(turn*.72, -.10, .10)
            delta = (goal[i]-pos[i]) @ self.geo.rot(base)
            self.geo.joints(a[i], obs['controller_target'][i], goal[i, 2]-base[2],
                            pitch=pitch, speed=.103)
            velocity = 2.35*delta[:2]
            velocity *= speed/max(speed, np.linalg.norm(velocity))
            if splay:
                velocity += turn_compensation(obs['grasp_pose_base'][i], a[i, 2])
            a[i, :2] = np.clip(velocity/.616, -1., 1.)
            if (np.linalg.norm(delta) > POSITION_TOLERANCE or abs(turn) > .035
                    or abs(obs['joint_position'][i, 9]-pitch) > .04):
                ready = False
        if ready and self.age > 6:
            self.index += 1
            self.age = 0
        return a


def load_policy(checkpoint, observation_space, action_space):
    vla = None
    if Path(__file__).with_name("smol_adapter.py").is_file():
        vla = module("smol_adapter").load_policy(checkpoint, observation_space, action_space)
    config = Path(__file__).with_name("entry.txt")
    entry = config.read_text().strip() if config.is_file() else "both"
    return Transfer(module("pickup"), module("hands").estimate_hands, vla, entry)
