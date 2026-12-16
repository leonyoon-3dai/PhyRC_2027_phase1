"""One-jaw wrist practice from a freshly observed, closed pair of grasps.

The left tool reacquires a blue patch while the right tool holds still.
A successful short lift only enables a new pair of physical wrist tests.
"""
import numpy as np
from scipy.spatial import cKDTree

from .measured_entry import _log
from .reseat_entry import ReseatEntry


VARIANTS = ("advance-31", "advance-33")
_OPEN = ("release_left", "seek_blue", "blue_view", "hold_open")


def _clearance(points, limbs):
    """Distances in metres to the nearer calibrated finger or forearm axis."""
    minimum = np.full(len(points), np.inf)
    for limb in limbs:
        for a, b in zip(limb[:2], limb[1:3]):
            v = b-a
            t = np.clip((points-a) @ v / max(v @ v, 1.e-8), 0., 1.)
            minimum = np.minimum(minimum, np.linalg.norm(points-a-t[:, None]*v, axis=1))
    return minimum


def _shared(views):
    """Keep reciprocal blue samples from opposite robots within 6 mm."""
    a, b = np.vstack(views[::2]), np.vstack(views[1::2])
    if min(len(a), len(b)) < 3:
        return None
    da, idx = cKDTree(b).query(a, distance_upper_bound=.006)
    db, _ = cKDTree(a).query(b, distance_upper_bound=.006)
    same = np.isfinite(da)
    if same.sum() < 3 or np.isfinite(db).sum() < 3:
        return None
    return (a[same]+b[idx[same]])*.5


def _follow(before, after, rise):
    """Use the same horizontal samples in each view, rejecting layer switches."""
    if not .005 <= rise <= .010:
        return []
    result = []
    for cam, (old, new) in enumerate(zip(before, after), start=1):
        if min(len(old), len(new)) < 4:
            continue
        d, idx = cKDTree(new[:, :2]).query(old[:, :2], distance_upper_bound=.004)
        ok = np.isfinite(d)
        if len(np.unique(idx[ok])) < 4:
            continue
        dz = new[idx[ok], 2]-old[ok, 2]
        # Reject a static panel, a falling fold or an unrelated jump.
        follows = (dz >= .40*rise) & (dz <= rise+.004)
        if follows.mean() >= .55 and follows.sum() >= 4:
            result.append(cam)
    return result


class RegraspEntry(ReseatEntry):
    """Select a left inner fold or a central patch visible from the left."""

    def __init__(self, *args, variant, model, recheck=False):
        if variant not in VARIANTS:
            raise ValueError("Unknown one-jaw regrasp profile")
        self.central = variant == "advance-33"
        super().__init__(*args, variant="advance-22", model=model, recheck=recheck)
        self.bridge_variant = variant

    def reset(self):
        super().reset()
        self.regrasped = False
        self.protected = False
        self.retesting = True
        self.patch = self.first_grasp = None
        self.regrips = self.stable = self.hidden = self.views_taken = 0
        self.lift_start = self.baseline = None
        if self.limbs is not None:
            self.segments = (self.limbs[::-1]-self.origin) @ self.axes
            wrists = self.segments[:, 1]
            self.region = wrists.mean(axis=0) if self.central else wrists[0]

    def _grip_phase(self, phase, reason, **data):
        self.reason = reason
        self._stop(phase)
        self.stable = self.hidden = self.anchor_hidden = 0
        _log("Regrasp", step=int(self.tick), variant=self.bridge_variant,
             phase=phase, reason=reason, jaw=int(self.order[0]), **data)

    def _observe(self, obs):
        cloud = []
        anchor = 0
        for cam in (1, 2, 3, 4):
            blue, yellow, _ = self.geo.colors(obs, cam)
            p = (self.geo.cloud(obs, cam, blue)-self.origin) @ self.axes
            y = (self.geo.cloud(obs, cam, yellow)-self.origin) @ self.axes
            cloth = np.vstack((p, y))
            if np.count_nonzero(np.linalg.norm(cloth-self.pos[1], axis=1) < .060) >= 5:
                anchor += 1
            q = p-self.region
            # The central profile stays on the accessible left half. Both
            # regions exclude points at the original grip and at the anchor.
            keep = np.linalg.norm(q, axis=1) <= (.080 if self.central else .082)
            keep &= q[:, 0] < .002 if self.central else q[:, 0] > .053
            keep &= (q[:, 2] > -.035) & (q[:, 2] < .065)
            cloud.append(p[keep])
        return cloud, anchor >= 2

    def _choose(self, views):
        pts = _shared(views)
        if pts is None:
            return None
        keep = ((_clearance(pts, self.segments) > .061)
                & (np.linalg.norm(pts-self.first_grasp, axis=1) > .050)
                & (np.linalg.norm(pts-self.pos[1], axis=1) > .120))
        pts = pts[keep]
        if len(pts) < 4:
            return None
        bias = (0., -.018, .016)[self.regrips]
        aim = self.region + ([-.044, bias, .024] if self.central else [.070, bias-.012, .014])
        if self.patch is not None:
            aim = .85*self.patch+.15*aim
        # Rank real, locally supported points. Prefer a fold over a smooth
        # neighbourhood for the wrist profile. Do not average across layers.
        tree = cKDTree(pts)
        distance = np.linalg.norm(pts-aim, axis=1)
        ranked = []
        sides = [np.vstack(views[::2]), np.vstack(views[1::2])]
        for k in np.argsort(distance)[:24]:
            group = pts[tree.query_ball_point(pts[k], .014)]
            if len(group) < 4:
                continue
            if any(np.count_nonzero(np.linalg.norm(side-pts[k], axis=1) < .014) < 3
                   for side in sides):
                continue
            bend = np.linalg.svd(group-group.mean(axis=0), compute_uv=False)[-1]/np.sqrt(len(group))
            rank = distance[k] - (0. if self.central else min(.008, 3*bend))
            ranked.append((rank, k))
        return pts[min(ranked)[1]] if ranked else None

    def _near(self, views):
        # A common cylinder in wearer coordinates remains fixed through the lift.
        out = []
        for points in views:
            d = points-self.patch
            out.append(points[(np.linalg.norm(d[:, :2], axis=1) <= .023)
                              & (abs(d[:, 2]) < .022)])
        return out

    def _clear(self, point):
        # Check the entire straight approach and the supporting jaw, including
        # the current pose. Re-evaluate after every update to the selected fold.
        path = np.linspace(self.pos[0], point, 33)
        return (_clearance(path, self.segments).min() >= .060
                and np.linalg.norm(path-self.pos[1], axis=1).min() > .120
                and np.linalg.norm(point-self.pos[1]) <= .445)

    def _retry_grip(self, reason):
        self.obstructions += 1
        self.regrips += 1
        self.patch = None
        self.views_taken = 0
        # A failed search must not close a tool on an unseen surface.
        if self.phase in ("seek_blue", "blue_view"):
            new = "hold_open" if self.regrips >= 3 else "seek_blue"
        else:
            new = "grip_blocked" if self.regrips >= 3 else "find_blue"
        self._grip_phase(new, reason)

    def _seek(self, views, gap):
        candidate = self._choose(views)
        if candidate is None or not self._clear(candidate):
            self.hidden += 1
            self.stable = 0
            self.moving = ()
            if self.hidden >= 6:
                if self.views_taken >= 4:
                    return self._retry_grip("no_clear_patch")
                opened = self.phase == "seek_blue"
                self._grip_phase("blue_view" if opened else "inspect_blue", "find_second_view")
                self.yaw[0] = self.start_yaw + np.deg2rad((4, -5, 8, -8)[self.views_taken])
                self.views_taken += 1
                self.inspections_done += 1
                self.moving = (0,)
            return
        self.hidden = 0
        self.stable = self.stable+1 if (self.patch is not None and
                                       np.linalg.norm(candidate-self.patch) <= .009) else 1
        self.patch = candidate
        if self.phase == "find_blue":
            if self.stable >= 3:
                self.old_gap = gap
                self._grip_phase("release_left", "clear_path", target_mm=(candidate*1000).round(1).tolist())
            return
        delta = np.linalg.norm(self.pos[0]-candidate)
        if delta < .007 and self.stable >= 2:
            self.open_gap = gap
            return self._grip_phase("close_left", "blue_at_jaw")
        if self.age >= 150:
            return self._retry_grip("approach_stall")
        self.goal[0] = candidate
        self.speed = .058 if delta > .035 else .025
        self.moving = (0,) if self.stable >= 2 else ()

    def _purchase(self, obs):
        if self.phase in ("grip_blocked", "hold_open"):
            return
        closed = obs["gripper_close_command"].reshape(2)[self.order]
        gap = float(obs["fingertip_origin_distance"].reshape(2)[self.order[0]])
        if not closed[1] or not np.isfinite(gap) or self.limbs is None:
            return self._grip_phase("grip_blocked", "missing_anchor_or_calibration")
        if self.phase == "present":
            self.first_grasp = self.pos[0].copy()
            self.start_yaw = self.heading[0]
            self._grip_phase("find_blue", "inspect_patch")
        views, anchored = self._observe(obs)
        if not anchored:
            self.moving = ()
            self.stable = 0
            self.anchor_hidden += 1
            if self.anchor_hidden > 12:
                self._grip_phase("grip_blocked" if closed[0] else "hold_open", "anchor_hidden")
            return
        self.anchor_hidden = 0
        if self.phase in ("inspect_blue", "blue_view"):
            if self.age < 11:
                self.moving = (0,)
                return
            self.patch = None
            return self._grip_phase("seek_blue" if self.phase == "blue_view" else "find_blue", "new_view")
        if self.phase == "release_left":
            if not closed[0] and gap-self.old_gap >= .005 and self.age >= 5:
                self.patch = None
                return self._grip_phase("seek_blue", "opened", opening_mm=round(1000*(gap-self.old_gap), 2))
            if self.age >= 22:
                return self._retry_grip("opening_stall")
            return
        if self.phase == "find_blue":
            if closed[0]:
                return self._seek(views, gap)
            return
        if self.phase == "seek_blue":
            if closed[0] or gap-self.old_gap < .005:
                return self._retry_grip("opening_lost")
            return self._seek(views, gap)
        if self.phase == "close_left":
            near = self._near(views)
            if closed[0] and self.open_gap-gap >= .005 and _shared(near) is not None:
                self.stable += 1
            else:
                self.stable = 0
            if self.age >= 8 and self.stable >= 3:
                end = self.pos[0]+[0., 0., .008]
                if not self._clear(end):
                    return self._retry_grip("lift_clearance")
                self.lift_start = self.pos[0].copy()
                self.baseline = near
                self._grip_phase("check_lift", "closed_on_blue", closure_mm=round(1000*(self.open_gap-gap), 2))
                self.goal[0] = end
                self.speed = .018
                self.moving = (0,)
            elif self.age >= 26:
                self._retry_grip("purchase_hidden")
            return
        if self.phase == "check_lift":
            change = self.pos[0]-self.lift_start
            rise = float(change[2])
            near = self._near(views)
            following = _follow(self.baseline, near, rise)
            if (closed[0] and self.open_gap-gap >= .005 and np.linalg.norm(change[:2]) <= .005
                    and len({cam % 2 for cam in following}) == 2 and _shared(near) is not None):
                self.stable += 1
            else:
                self.stable = 0
            if self.stable >= 2:
                self.regrasped = True
                self.home_heading = np.rad2deg(self.heading)
                self._grip_phase("recheck_hands", "blue_followed", rise_mm=round(rise*1000, 2), views=following)
            elif self.age >= 24 or rise > .010 or not closed[0]:
                self._grip_phase("return_lift", "unverified_lift", rise_mm=round(rise*1000, 2))
                self.goal[0] = self.lift_start
                self.speed = .018
                self.moving = (0,)
            else:
                self.moving = (0,) if rise < .0075 else ()
            return
        if self.phase == "return_lift":
            if self.age >= 18 or np.linalg.norm(self.pos[0]-self.lift_start) < .0015:
                return self._retry_grip("change_patch")
            self.moving = (0,)

    def step(self, obs, jaws, support):
        if self.regrasped:
            return super().step(obs, jaws, support)
        # Entry.step intentionally resets on open jaws. Own just this interval
        # and invalidate all prior tests, including during the closed lift.
        self.tick = support.step
        support.command(dict(lead="undecided", stage="thread", first_hand="unknown",
                             second_hand="unknown"), support.report())
        self.evidence.observe(support)
        self.stages.observe(self, support, obs)
        pos = (jaws-self.origin) @ self.axes
        if self.order is None:
            self.order = np.argsort(pos[:, 0])
        self.pos = pos[self.order]
        axes = np.stack([self.geo.rot(b)[:, 0] for b in obs["base_pose_world"]]) @ self.axes
        self.heading = np.arctan2(axes[:, 1], axes[:, 0])[self.order]
        self.angles = obs["controller_target"][self.order, 4].astype(float)
        self.age += 1
        self._purchase(obs)
        return self._act(obs)

    def _act(self, obs):
        action = super()._act(obs)
        if not self.regrasped:
            action[self.order[1], :8] = 0.
            action[self.order[1], 8] = 1.
            action[self.order[0], 8] = -1. if self.phase in _OPEN else 1.
        return action
