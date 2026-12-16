"""Unscored wrist practice from public calibration frames and a fresh reset.

Only the separate simulator runner opens slot files. Never restore a policy
object, grip test or observation from the continuation of a parent run.
"""
from collections import deque

import numpy as np

if __package__:
    from participant.table_pickup_pilot import eval_isaac as pilot
    from . import forearm_review, hands, policy, transfer
    from .bridge_profiles import BRIDGES, CARRY, MEASURED, TWIN
    from .offline_policy import Depth
    from .presentation_entry import PresentationEntry
    from .retention import Retention
    from .hold_entry import HoldMotion
else:  # Standalone runner and frozen R12 bundle on the official development tree.
    import pilot
    from bridge_profiles import BRIDGES, CARRY, MEASURED, TWIN
    from wrist_control import forearm_review, hands, policy, transfer
    from wrist_control.offline_policy import Depth
    from wrist_control.presentation_entry import PresentationEntry
    from wrist_control.retention import Retention
    from hold_entry import HoldMotion


def _finish_reference(depth):
    # The loaded jaws may already be beyond the distance trigger used on
    # approach. Fit the same neutral-hand profile from precontact frames.
    if depth._profiles is None:
        if len(depth._samples) < 3:
            raise ValueError("Insufficient neutral hand samples")
        depth._profiles = [forearm_review._profile(np.vstack([p[i] for _, p in depth._samples]))
                           for i in range(2)]
        depth._reference_steps = [k for k, _ in depth._samples]
        depth._samples.clear()
    depth.sides = depth._probe = None


def rim(obs, jaws):
    """Cloth at each jaw and the central yellow band, measured in public cameras."""
    visible = [[], []]
    center = jaws.mean(0)
    axis = jaws[1]-jaws[0]
    axis /= max(np.linalg.norm(axis), 1e-6)
    patches = []
    for cam in range(1, 5):
        blue, yellow, _ = policy.colors(obs, cam)
        points = policy.cloud(obs, cam, blue | yellow)
        for i, jaw in enumerate(jaws):
            if np.count_nonzero(np.linalg.norm(points-jaw, axis=1) < .063) >= 6:
                visible[i].append(cam)
        band = policy.cloud(obs, cam, yellow)-center
        middle = band[(np.abs(band @ axis) < .125) & (np.linalg.norm(band, axis=1) < .24)]
        if len(middle) >= 6:
            patches.append(np.median(middle, axis=0))
    return visible, np.median(patches, axis=0) if len(patches) >= 2 else None


def reset_check(before, obs):
    """Reject drift, open or empty jaws, or loss of the visible central band."""
    reasons = []
    old, new = [transfer.grasp_positions(o, policy) for o in (before, obs)]
    movement = np.linalg.norm(new-old, axis=1)*1000
    quats = [o["base_pose_world"][:, 3:].astype(float) for o in (before, obs)]
    q, r = [a/np.linalg.norm(a, axis=1, keepdims=True) for a in quats]
    yaw = np.rad2deg(2*np.arccos(np.clip(abs((q*r).sum(1)), 0, 1)))
    _, prior = rim(before, old)
    views, current = rim(obs, new)
    delta = None
    if not (before["gripper_close_command"].all() and obs["gripper_close_command"].all()):
        reasons.append("grip open")
    if not np.isfinite([movement, yaw]).all() or movement.max() > 20 or yaw.max() > 5:
        reasons.append("pose drift")
    if min(map(len, views)) < 2:
        reasons.append("cloth not confirmed near both grips")
    if prior is None or current is None:
        reasons.append("insufficient central band views")
    else:
        delta = float(np.linalg.norm(prior-current)*1000)
        if not np.isfinite(delta) or delta > 60:
            reasons.append("central band drift")
    return dict(accepted=not reasons, reasons=reasons, jaw_delta_mm=movement.tolist(),
                base_angle_deg=yaw.tolist(), cloth_views=views, rim_delta_mm=delta)


class PracticeEntry(HoldMotion, PresentationEntry):
    """One bounded intervention per practice. Existing support tests stay in force."""

    def _begin(self, name):
        if name == "LEFT" and self.variant == "alternate":
            # Start with the other validated first-hand path, only once.
            self.attempted.add("LEFT")
            name = "OTHER_LEFT"
        super()._begin(name)

    def _move(self, phase, end, speed=.080, yaw=None, roll=None):
        if phase.startswith("trajectory_") and not self.active and not self.protected:
            end = end.copy()
            if self.variant == "lower" and phase in ("trajectory_under", "trajectory_pocket"):
                end[:, 2] -= .015
            elif self.variant == "wide" and phase in ("trajectory_spread", "trajectory_under"):
                span = np.linalg.norm(end[1]-end[0])
                margin = min(.008, max(0., .390-span)/2)
                end[:, 0] += [-margin, margin]
            elif self.variant == "slower" and phase in ("trajectory_rise", "trajectory_draw"):
                speed *= .75
        super()._move(phase, end, speed, yaw, roll)


class Practice:
    def __init__(self, reference, variant, kind, *, entry_factory=None):
        variants = {"nominal", "alternate", "lower", "wide", "slower", "retain", "retain-low"}
        if entry_factory is not None:
            variants = MEASURED
        self.entry_factory = entry_factory
        if (variant not in variants
                or kind not in {"before-entry", "after-turn"}):
            raise ValueError("Unknown practice setting")
        self.variant, self.kind = variant, kind
        self.frames = [{key: reference[key][i] for key in pilot.RGBD_FIELDS}
                       for i in range(len(reference["steps"]))]
        if ("boundary" in reference) != (variant in CARRY[1::2]):
            raise ValueError("Wrong reset boundary for practice")
        self.before = reference.get("boundary", self.frames[-1])
        self.tick = 0
        self.review = []
        self.window = deque(maxlen=100)
        self.support = Retention()
        self.support.depth = Depth()
        self.entry = None
        self.first_test = {}
        self.longest = [0, 0, 0]
        self.streak = [0, 0, 0]
        self.first_elbow = None
        self.checked = False

    def check(self, obs):
        if self.checked:
            raise ValueError("Cannot reset evidence during a practice")
        self.checked = True
        result = reset_check(self.before, obs)
        self.before = None
        pair = hands.estimate_hands(self.frames[0])
        limbs = hands.estimate_limbs(self.frames[0])
        if pair is None or limbs is None:
            result["reasons"].append("no public hand calibration")
        if result["reasons"]:
            result["accepted"] = False
            return result
        up = np.array([0., 0., 1.])
        front = np.cross(pair[1]-pair[0], up)
        front /= np.linalg.norm(front)
        self.support.axis = np.cross(front, up)
        jaws = transfer.grasp_positions(obs, policy)
        order = np.argsort(jaws @ self.support.axis)
        self.support.depth.cameras = tuple((i+1, i+3) for i in order[::-1])
        # Rebuild only the pre-entry hand profiles from earlier public images.
        # Negative indices keep spacing relative to the new tick zero. No call
        # to observe() or command() is made until a fresh observation arrives.
        depth = self.support.depth
        depth._measure(self.frames[0], 0)
        for k, frame in enumerate(self.frames[1:-1], start=-8):
            depth._measure(frame, k*10)
        if depth._axes is None:
            result["reasons"].append("missing hand axes")
            result["accepted"] = False
            return result
        if self.variant in CARRY[1::2]:
            depth._measure(self.frames[-1], 0)
            try:
                _finish_reference(depth)
            except ValueError:
                result["reasons"].append("missing precontact depth profiles")
                result["accepted"] = False
                return result
        if self.entry_factory is None:
            self.entry = PracticeEntry(pair, limbs, front, policy)
            self.entry.variant = self.variant
        else:
            entry = self.entry_factory(pair, limbs, front, policy)
            base_profile = ("bridge-soft" if self.variant in (*TWIN, *CARRY) else
                            "bridge" if self.variant in BRIDGES[2:] else self.variant)
            if (entry.profile != base_profile
                    or getattr(entry, "bridge_variant", entry.profile) != self.variant):
                raise ValueError("Practice setting and loaded controller differ")
            self.entry = entry
        self.entry.preparing = self.kind == "after-turn"
        self.frames.clear()
        return result

    def __call__(self, obs):
        if self.entry is None:
            raise ValueError("Practice reset not accepted")
        self.support.observe(obs, self.tick)
        a = self.entry.step(obs, transfer.grasp_positions(obs, policy), self.support)
        evidence = self.support.report()
        for name, test in evidence["tests"].items():
            self.first_test.setdefault(name, test.copy())
        if self.first_elbow is None and self.support.started is not None:
            self.first_elbow = self.support.started
        left, right = evidence["left"], evidence["right"]
        for i, flag in enumerate((left, right, left and right)):
            self.streak[i] = self.streak[i]+1 if flag and self.support.closed else 0
            self.longest[i] = max(self.longest[i], self.streak[i])
        self.window.append(pilot._wrist_sample(self, self.support.closed))
        self.tick += 1
        return np.asarray(a, np.float32)

    def milestones(self):
        """New public evidence only. The runner owns all simulator state."""
        return self.entry.checkpoints if self.variant in BRIDGES else {}

    def extend(self):
        # The established review uses its last 100 observations only. Record
        # the actual practice boundary, not the full run's review timestamp.
        result = pilot.wrist_review(list(self.window), self.support.closed)
        self.review.append(dict(step=self.tick, rule=result["rule"], sides=result["sides"],
                                extend=result["extend"]))
        return result["extend"]

    def summary(self):
        return dict(steps=self.tick, first_tests=self.first_test, first_elbow=self.first_elbow,
                    max_visible_intervals=[max(0, n-1) for n in self.longest], reviews=self.review)
