"""Causal, host-only forearm measurements from public observations at 20 Hz.

Use a fresh ForearmLive per episode, including across actor window changes.
The current run of agreeing depth observations never establishes rim identity,
passage or retention. Check entry images and measured opposite jaw motion too.
"""
from collections import deque

import numpy as np

from participant.score_first import forearm_review as review, hands, policy


# Wearer's right is viewed by R1 and left by R0 after the end swap.
CAMERAS = ((2, 4), (1, 3))


def _reference_points(views, axes):
    """Same neutral surface samples as review._reference, with a visibility check."""
    arms = [[], []]
    visible = [0, 0]
    for _, _, world, valid, _, rgb, labels in views.values():
        neutral = np.ptp(rgb[valid], axis=1) < 38
        lab = labels[valid]
        for i, (tip, basis, _) in enumerate(axes):
            points = (world-tip) @ basis * 1000
            x, y, z = points.T
            hand = (abs(x) < 60) & (abs(z) < 60) & (y >= -17) & (y < 70)
            if np.count_nonzero(hand & ((lab == 1) | (lab == 2))) >= 3:
                return None
            visible[i] += int(np.count_nonzero(hand & (lab == 3)) >= 6)
            mask = (abs(x) < 70) & (z > -62) & (z < 35) & (y > -17) & (y < 337)
            arms[i].append(points[neutral & mask])
    if min(visible) >= 2:
        return tuple(np.vstack(a) for a in arms)
    return None


def _supported(side, cameras):
    # Keep all strict review checks. Also require both patches to reach
    # the estimated wrist if it lies beyond the 70 mm search threshold.
    patches = [p for p in side["patches"] if p["yz"][0] >= side["wrist"]]
    return review._window_samples(dict(side, patches=patches), cameras)


class ForearmLive:
    def __init__(self):
        self._axes = self._profiles = None
        self._samples = deque(maxlen=8)
        self._reference_steps = []
        self._step = self._clock = self._since = None

    def _measure(self, obs, step):
        if self._axes is None and step < 12:
            limbs = hands.estimate_limbs(obs)
            if limbs is not None:
                self._axes = [review._axis(limb) for limb in limbs]
        if self._axes is None:
            return "unresolved", False, False
        bases, grasps = (obs[k].astype(float) for k in ("base_pose_world", "grasp_pose_base"))
        if any(not np.isfinite(p).all() or abs(np.linalg.norm(p[3:])-1) > .001
               for p in (*bases, *grasps)):
            return "unresolved", False, False
        if self._profiles is None:
            # Ignore transport and collect at most eight spaced views on approach.
            tips = np.stack([a[0] for a in self._axes])
            jaws = np.stack([policy.world(g[:3], b) for g, b in zip(grasps, bases)])
            distance = np.linalg.norm(jaws.mean(0)-tips.mean(0))
            if distance > .45:
                return "calibrating", False, False
            if distance > .16 or len(self._samples) < 3:
                if not self._samples or step-self._samples[-1][0] >= 10:
                    points = _reference_points(dict(review._views(obs)), self._axes)
                    if points is not None:
                        self._samples.append((step, points))
                return "calibrating", False, False
            try:
                self._profiles = [review._profile(np.vstack([p[i] for _, p in self._samples]))
                                  for i in range(2)]
            except ValueError:
                self._samples.popleft()
                return "unresolved", False, False
            self._reference_steps = [k for k, _ in self._samples]
            self._samples.clear()
        views = dict(review._views(obs))
        sides = [_supported(review._side(views, a, p), cameras)
                 for a, p, cameras in zip(self._axes, self._profiles, CAMERAS)]
        return "tracking", *sides

    def update(self, obs, step):
        """Read each public boundary once. A gap breaks the run, even on a retry."""
        if type(step) is not int or step < 0:
            raise ValueError("Expected a nonnegative integer step")
        clock = float(np.asarray(obs["simulation_time_s"]).item())
        if not np.isfinite(clock):
            raise ValueError("Expected finite public time")
        if self._step is not None and (
                step != self._step+1 or abs(clock-self._clock-.05) > 1e-7):
            self._since = None
        self._step, self._clock = step, clock
        status, right, left = self._measure(obs, step)
        if not (right and left):
            self._since = None
        elif self._since is None:
            self._since = step
        intervals = 0 if self._since is None else step-self._since
        return dict(status=status, reference_steps=self._reference_steps.copy(),
                    right=right, left=left, both_since=self._since,
                    intervals=intervals, sustained=intervals >= 10)
