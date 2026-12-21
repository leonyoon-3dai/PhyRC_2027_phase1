"""Public-only continuation of a replayed garment pose.

The objective is fixed beforehand. Exposed wrists are normal here. We look
for blue cloth along each forearm OR upper arm, check the loaded tool, and
ask for a bounded primitive. Neither a waypoint nor a visible hand earns a
score. Distances in the servo are metres, telemetry uses mm.
"""
import json

import numpy as np

from participant.score_first import hands, policy, sleeve_views
from participant.score_first.arm_center import _parts
from participant.score_first.center_layer import _matches
from participant.score_first.regrasp_entry import _clearance, _follow
from . import perception as p
from .controller import ANGLES, HORIZON, _velocity, validate_strategy


def crown(scene, reference):
    """Top of the static head from the same registered overview as the arms.

    Select a broad central cap behind both elbows. Refuse isolated returns,
    the raised hands and any scene without a reliable reset calibration.
    """
    registered = hands._observed_hands(reference)
    if registered is None:
        return None
    _, turn, offset, xyz, valid, _ = registered
    cloud = xyz[valid]
    cloud[:, :2] = cloud[:, :2] @ turn.T + offset
    mid = scene.limbs[:, 2].mean(0)
    rel = cloud-mid
    x, y = rel @ scene.across, rel @ scene.chest
    roi = cloud[(abs(x) < .128) & (y > .07) & (y < .55)
                & (rel[:, 2] > -.12) & (rel[:, 2] < .50)]
    if len(roi) < 30:
        return None
    z = np.percentile(roi[:, 2], 99)
    cap = roi[roi[:, 2] > z-.065]
    if (len(cap) < 12 or np.ptp(cap @ scene.across) < .065
            or np.ptp(cap @ scene.chest) > .22 or z-mid[2] < .07):
        return None
    top = np.median(cap, axis=0)
    top[2] = z
    # The calibrated overhead view sees the back surface of the head.
    return top-.025*scene.chest


def _safe(scene, top, jaw, fingers, other, goal):
    """Check swept grasp centre and fingertips against arms, head and neck."""
    path = np.linspace(jaw, goal, 24)
    paths = np.vstack([path, *(path+tip-jaw for tip in fingers)])
    shoulders = top+np.outer([.17, -.17], scene.across)-p.UP*.22
    upper = np.stack([scene.limbs[:, 1], scene.limbs[:, 2], shoulders], axis=1)
    if (not np.isfinite(paths).all()
            or _clearance(paths, scene.limbs).min() < .050
            or _clearance(paths, upper).min() < .060
            or np.linalg.norm(paths-other, axis=1).min() < .075):
        return False
    d = paths-top
    # A wide vertical exclusion zone extends below the neck into the torso.
    radius = np.where(d[:, 2] < -.205, .215, .153)
    return not np.any((np.linalg.norm(d[:, :2], axis=1) < radius) & (d[:, 2] < .075))


def _observed_patch(scene, views, eyes, jaw, aim, near_collar):
    """Rank reciprocal blue points. Near the head require compact curved trim."""
    if near_collar:
        yellow = np.vstack([y for _, y in views])
        arcs = []
        for part in _parts((yellow-scene.center)*1000):
            if len(part) < 10 or not 30 < np.ptp(part @ scene.across) < 258:
                continue
            if np.linalg.svd(part-part.mean(0), compute_uv=False)[1]/np.sqrt(len(part)) < 4:
                continue
            pts = part/1000+scene.center
            if np.linalg.norm(pts-aim, axis=1).min() < .100:
                arcs.append(pts)
        if len(arcs) != 1:
            return None, []
        from scipy.spatial import cKDTree
        rim = cKDTree(arcs[0])
        # A long hem or a lone yellow fragment cannot guide an over-head pull.
        if sum(np.count_nonzero(rim.query(y)[0] < .007) >= 3 for _, y in views) < 2:
            return None, []
    groups = {}
    for i, (b, _) in enumerate(views, 1):
        q = b[np.linalg.norm(b-aim, axis=1) < (.031 if jaw else .070)]
        if near_collar:
            q = q[rim.query(q)[0] < .045]
        groups[i] = q*1000
    shared = _matches(groups, eyes, 10.)
    if not shared:
        return None, []
    _, center, seen = min(shared, key=lambda m: np.linalg.norm(m[1]-aim*1000))
    return center/1000, sorted(seen)


def _support(scene, top, views):
    """Track proximal cloth in two cameras. Wrist skin is not a failure."""
    out = {}
    for name, (tip, basis, length, wrist) in zip(p.SIDES, scene.arms):
        side = 1 if name == "left" else -1
        elbow = tip+basis[:, 1]*length
        shoulder = top+scene.across*side*.17-p.UP*.22
        span = np.array([[tip+basis[:, 1]*wrist, elbow, shoulder]])
        out[name] = sum(np.count_nonzero(_clearance(b, span) < .104) >= 6
                        for b, _ in views) >= 2
    return out


def _read(scene, top, obs, seek, need_collar, offset):
    views = list(p._views(obs))
    bases = obs["base_pose_world"].astype(float)
    grips = obs["grasp_pose_base"].astype(float)
    jaws = np.array([policy.world(g[:3], b) for g, b in zip(grips, bases)])
    eyes = {i: sleeve_views._lens(i, bases, grips)[1]*1000 for i in range(1, 5)}
    near = [b[np.linalg.norm(b-jaws[0], axis=1) <= .028] for b, _ in views]
    rows, _ = p.coverage(scene, views)
    supported = _support(scene, top, views)
    aim = jaws[0]
    if seek:
        # An open tool must acquire a current, measured patch instead of
        # aiming at a stale point. Try the displaced panel near this jaw.
        aim = jaws[0]+scene.across*offset/1000
    point, seen = _observed_patch(scene, views, eyes, not seek, aim, need_collar)
    if seek and point is None:
        point, seen = p.target(scene, views, {i: pt/1000 for i, pt in eyes.items()},
                               offset_mm=offset)
    return jaws, rows, supported, near, point, seen


def _targets(stage, side, scene, top, start, strategy):
    """Waypoints in wearer coordinates. Travel to the crown is segmented."""
    sign = {"left": 1., "right": -1., "both": 0.}[side]
    inward, drop = ANGLES[strategy["angle"]]
    along, cross, up = scene.chest, scene.across, p.UP
    offset = strategy["offset"]/1000
    if stage == "opposite":
        # Bias the lagging sleeve toward its fist. Protect the emerged side
        # by capping total lateral movement and checking both upper arms.
        vec = (inward*along-drop*up)/1000
        total = 24*vec+cross*(sign*.036+offset)
        return [("align opposite sleeve", start+total*t) for t in (.25, .50, .75, 1.)]
    if stage == "neck":
        # Lift on the front side. Do not descend until the tool is behind
        # the measured head. A tool too low to clear the crown cannot cross.
        high = top+up*(.110+strategy["lift"]/1000)+cross*offset
        first = start.copy()
        first[2] = max(start[2], high[2])
        behind = high+along*(.210+inward*.002)
        return [("lift collar clear", first),
                ("approach above forehead", high-along*.19),
                ("cross above crown", high),
                ("clear back of head", behind),
                ("lower behind head", behind-up*(.20+drop*.008))]
    if stage == "shoulders":
        if not sign:
            sign = 1 if (start-top) @ cross >= 0 else -1
        # Start from either a rear or a front grip; go around the head
        # before advancing or lowering toward the outboard shoulder.
        side_pos = sign*(.265+offset*sign)
        out = start+cross*(side_pos-(start-top) @ cross)
        high = top+cross*side_pos+along*.025-up*.095
        return [("spread toward shoulder", out),
                ("seat over upper arm", high),
                ("draw outboard seam down", high-up*(.096+drop*.009)+along*inward*.005)]
    # Do not try to flip the garment with both arms in the sleeves.
    # Smooth outward and down on the observed side, away from the neck.
    outward = (start-top).copy()
    outward[2] = 0.
    direction = outward/max(np.linalg.norm(outward), .001)
    return [("ease tension away from neck", start+.040*direction),
            ("smooth torso and hold", start+.055*direction+offset*cross-up*(.045+drop*.008))]


class Followup:
    """One frozen objective, one public feedback stream, at most 12 decisions."""

    def __init__(self, variant, reference, strategy, objective, decide):
        validate_strategy(strategy)
        if (variant not in ("A", "B") or set(objective) != {"stage", "side"}
                or objective["stage"] not in ("opposite", "neck", "shoulders", "front")
                or objective["side"] not in (*p.SIDES, "both")
                or objective == {"stage": "opposite", "side": "both"}
                or objective["stage"] in ("neck", "front") and objective["side"] != "both"):
            raise ValueError("Invalid continuation objective")
        self.scene = p.Scene.from_reset(reference)
        self.top = crown(self.scene, reference)
        self.objective, self.strategy, self.decide = objective.copy(), strategy.copy(), decide
        self.kind = objective["stage"]
        self.stage, self.since, self.step = "check", 0, -1
        self.reason = self.clock = self.pull_at = self.initial = None
        self.goal = self.anchor = self.travel = self.patch = self.rise = None
        self.count = self.sets = self.stable = self.lost = self.retries = 0
        self.waypoints = []
        self.passive = False

    def _stop(self, reason):
        self.reason = reason
        return None

    def _enter(self, stage):
        self.stage, self.since, self.stable = stage, self.step, 0

    def _ask(self, phase, motion, goal, options=("proceed", "stop")):
        if self.count >= 12:
            return self._stop("decision_budget")
        self.count += 1
        features = dict(tick=self.step, phase=phase, objective=self.objective,
                        motion=motion, support=self.support, coverage_mm=self.rows,
                        views=self.seen, jaw_mm=(self.jaws*1000).round(1).tolist(),
                        closed=self.closed.tolist(), gap_mm=(self.gap*1000).round(1).tolist(),
                        goal_mm=(goal*1000).round(1).tolist(), pull_sets=self.sets,
                        crown_mm=(self.top*1000).round(1).tolist(), travel_mm=self.travel,
                        patch_mm=None if self.point is None else (self.point*1000).round(1).tolist())
        answer = self.decide(phase, json.loads(json.dumps(features, allow_nan=False)), list(options))
        if type(answer) is not str or answer not in options:
            answer = "invalid"
        self.decision = dict(phase=phase, choice=answer)
        if answer in ("stop", "invalid"):
            return self._stop("decision_stop" if answer == "stop" else "invalid_decision")
        return answer

    def _clear(self, goal):
        fingers = policy.world(self.obs["fingertip_position_base"][0],
                               self.obs["base_pose_world"][0])
        return _safe(self.scene, self.top, self.jaws[0], fingers, self.jaws[1], goal)

    def _move(self, goal, rate):
        if not self._clear(goal):
            return self._stop("path_blocked")
        speed = 4.2*(goal-self.jaws[0])
        speed *= min(1., rate/max(np.linalg.norm(speed), 1e-8))
        return _velocity(self.obs, 0, speed)

    def _start_test(self):
        self.anchor, self.baseline = self.jaws[0].copy(), self.near
        self.goal = self.anchor+p.UP*self.strategy["lift"]/1000
        if not self._clear(self.goal):
            return self._stop("path_blocked")
        if not self._ask(self.kind, "verify R0 cloth with short test lift", self.goal):
            return None
        self._enter("test_lift")
        return self.hold

    def _prepare(self):
        if self.stage == "check":
            # Keep an existing purchase. Regrasp only at rest and only
            # while both proximal arm regions show continuing cloth.
            if self.kind == "front" and not self.closed.any():
                if not self._ask("front", "hold open tools while checking drape for 0.5 s", self.jaws[0]):
                    return None
                self.pull_at, self.passive = self.step, True
                self._enter("settle")
                return self.hold
            if self.closed[0] and self.point is not None:
                self.stable += 1
                if self.stable >= 3:
                    return self._start_test()
            else:
                self.stable = 0
            if self.age < 10:
                return self.hold
            if not self.closed[0]:
                self._enter("seek")
                return self.hold
            # Do not relinquish the only purchase without a measured
            # replacement. Reacquire after opening rather than reusing it.
            self.point, self.seen = _read(self.scene, self.top, self.obs, True,
                                          self.kind == "neck", self.strategy["offset"])[-2:]
            if self.point is None:
                return self._stop("neckline_unresolved")
            if not self._clear(self.point):
                return self._stop("path_blocked")
            if not self._ask("release", "open only R0 for a new visible grip", self.point):
                return None
            self.old_gap = self.gap[0]
            self._enter("release")
            self.hold[0, 8] = -1.
            return self.hold
        if self.stage == "release":
            if not self.closed[0] and self.gap[0]-self.old_gap >= .005:
                self._enter("seek")
            elif self.age > 24:
                return self._stop("release_unconfirmed")
            return self.hold
        if self.stage == "seek":
            if self.age > 170 or self.closed[0]:
                return self._stop("neckline_unresolved")
            if self.point is None:
                self.stable = 0
                return self.hold
            self.stable = (self.stable+1 if self.patch is not None
                           and np.linalg.norm(self.point-self.patch) < .009 else 1)
            self.patch = self.point
            if self.stable < 3:
                return self.hold
            if np.linalg.norm(self.point-self.jaws[0]) > .007:
                return self._move(self.point, .038)
            if not self._clear(self.point):
                return self._stop("path_blocked")
            if not self._ask("grasp", "close only R0 on observed cloth", self.point):
                return None
            self.old_gap = self.gap[0]
            self._enter("close")
            self.hold[0, 8] = 1.
            return self.hold
        if self.stage == "close":
            if self.closed[0] and self.old_gap-self.gap[0] >= .005 and self.point is not None:
                self.stable += 1
                if self.stable >= 3 and self.age >= 8:
                    return self._start_test()
            else:
                self.stable = 0
            if self.age > 26:
                return self._stop("pinch_unconfirmed")
            return self.hold

    def _authorize(self, retry=False):
        if not self.waypoints:
            self._enter("settle")
            return self.hold
        motion, goal = self.waypoints[0]
        if not self._clear(goal):
            return self._stop("path_blocked")
        options = ("retry", "stop") if retry else ("proceed", "stop")
        self.goal = goal
        if not self._ask(self.kind, motion, goal, options):
            return None
        self.anchor = self.jaws[0].copy()
        self._enter(self.kind)
        return self.hold

    def _act(self):
        if self.step >= HORIZON:
            return self._stop("followup_timeout")
        if np.linalg.norm(np.subtract(*self.obs["base_pose_world"][:, :2])) < .460:
            return self._stop("base_clearance")
        holding = self.stage in ("test_lift", self.kind, "settle")
        if self.passive and self.closed.any():
            return self._stop("unexpected_close")
        if holding and not self.passive and not self.closed[0]:
            return self._stop("pinch_lost")
        if not all(self.support.values()) or holding and not self.passive and self.point is None:
            self.stable = 0
            self.lost += 1
            if self.lost > 8:
                return self._stop("collar_unobserved" if self.kind == "neck" else "cloth_unobserved")
            return self.hold
        self.lost = 0
        if not holding:
            return self._prepare()
        if self.stage == "test_lift":
            change = self.jaws[0]-self.anchor
            self.rise = round(float(change[2]*1000), 2)
            follows = _follow(self.baseline, self.near, change[2])
            self.stable = self.stable+1 if len(follows) >= 2 else 0
            if (self.stable >= 2 and self.rise >= self.strategy["lift"]-1
                    and np.linalg.norm(change[:2]) <= .005):
                self.waypoints = _targets(self.kind, self.objective["side"], self.scene,
                                          self.top, self.jaws[0], self.strategy)
                return self._authorize()
            if self.age >= 26 or change[2] > .010:
                return self._stop("lift_unconfirmed")
            return self._move(self.goal, .018)
        if self.stage == "settle":
            self.stable += 1
            if self.stable >= 11:
                if self.passive:
                    self.sets = 1
                    self.travel = [0., 0., 0.]
                return self._stop("followup_complete")
            return self.hold
        dist = np.linalg.norm(self.goal-self.jaws[0])
        if dist <= .005:
            self.sets += 1
            self.travel = ((self.jaws[0]-self.anchor)*1000).round(1).tolist()
            self.waypoints.pop(0)
            return self._authorize()
        if self.age > 220 or self.age % 20 == 0 and self.age and (
                np.linalg.norm(self.jaws[0]-self.anchor) < .004):
            if self.retries:
                return self._stop("reach_stalled")
            self.retries += 1
            return self._authorize(retry=True)
        action = self._move(self.goal, .034 if self.kind == "opposite" else .062)
        if action is not None and self.pull_at is None:
            self.pull_at = self.step
        return action

    def tick(self, obs):
        if self.reason:
            raise ValueError("Continuation already stopped")
        now = float(obs["simulation_time_s"])
        if not np.isfinite(now) or self.clock is not None and abs(now-self.clock-.05) > 1e-6:
            raise ValueError("Expected 20 Hz public stream")
        self.step += 1
        self.age = self.step-self.since
        self.decision = None
        self.obs, self.clock = obs, now
        self.hold = np.zeros((2, 9), np.float32)
        if self.top is None:
            return self._stop("head_unresolved"), dict(
                tick=self.step, status="stopped", stage=self.stage, reason=self.reason,
                advance_at=0, pull_at=None, pull_sets=0, objective=self.objective)
        self.closed = np.asarray(obs["gripper_close_command"], bool).reshape(2)
        self.gap = np.asarray(obs["fingertip_origin_distance"], float).reshape(2)
        self.jaws, self.rows, self.support, self.near, self.point, self.seen = _read(
            self.scene, self.top, obs, self.stage == "seek", self.kind == "neck",
            self.strategy["offset"])
        if self.initial is None:
            self.initial = self.rows
        action = self._act()
        info = dict(tick=self.step, status="stopped" if self.reason else "running",
                    stage=self.stage, reason=self.reason, objective=self.objective,
                    advance_at=0, pull_at=self.pull_at, pull_sets=self.sets, gain_mm=None,
                    measured_lift_mm=self.rise, travel_mm=self.travel,
                    pre_release_mm=self.initial, post_release_mm=self.initial,
                    coverage_mm=self.rows, support=self.support, candidate_views=self.seen,
                    candidate_mm=None if self.point is None else (self.point*1000).round(1).tolist(),
                    jaw_mm=(self.jaws[0]*1000).round(1).tolist())
        if self.decision:
            info["decision"] = self.decision
        return action, info
