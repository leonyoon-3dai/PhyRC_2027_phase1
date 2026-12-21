"""Paired V10 regrasp. By default A and B differ only in R0's pull direction.

tick reads one 20 Hz public observation and emits one normalized (2,9)
float32 action or None at the terminal boundary. All lengths are metres
except fields named *_mm. Neither the scorer nor the saved scene is read.
"""
from collections import deque
import json
import numpy as np

from participant.score_first.policy import rot
from participant.score_first.regrasp_entry import _clearance, _follow
from .perception import Scene, SIDES, UP, observe

RECHECK = 400
HORIZON = 1200
ANGLES = {"flat": (5., 0.), "down": (4., 3.), "shallow": (4.8, 1.4), "steep": (3., 4.)}


def validate_strategy(strategy):
    """Exactly the three public search parameters. No unbounded motion input."""
    if (type(strategy) is not dict or set(strategy) != {"angle", "offset", "lift"}
            or type(strategy["angle"]) is not str or strategy["angle"] not in ANGLES
            or type(strategy["offset"]) is not int or strategy["offset"] not in (-22, 0, 22)
            or type(strategy["lift"]) not in (int, float) or strategy["lift"] not in (6, 7.5, 9)):
        raise ValueError("Expected a bounded neckline strategy")


def pull_vector(variant, chest):
    """Nominal 5 mm displacement over 10 ticks in the wearer's sagittal plane."""
    if variant == "A":
        return .005*chest
    if variant == "B":
        return .004*chest-.003*UP
    raise ValueError("Expected A or B")


def _velocity(obs, robot, velocity, omega=0.):
    # Same CP3 scaling and turn compensation as AdvanceEntry._act.
    action = np.zeros((2, 9), np.float32)
    local = velocity @ rot(obs["base_pose_world"][robot])
    x, y = obs["grasp_pose_base"][robot, :2]
    action[robot, :2] = (local[:2]+omega*np.array([y, -x]))/.616
    action[robot, 2] = omega/2.86
    lift = float(obs["controller_target"][robot, 0])
    action[robot, 3] = (np.clip(lift+velocity[2]/20, 0, 1.2)-lift)/.077
    return np.clip(action, -1., 1.)


def _measurements(rows):
    return np.array([[rows[side][k] for k in ("rim_mm", "blue_mm")] for side in SIDES], float)


def _stable(history):
    return (len(history) == 11 and np.isfinite(history).all()
            and np.min(history, axis=(0, 1))[0] >= -120
            and np.min(history, axis=(0, 1))[1] >= -170
            and np.ptp(history, axis=0).max() <= 35)


def _proof(progress):
    """Only tests recomputed on this replay can be passed in by the worker."""
    if (progress is None or progress.dressing is None or progress.started is None
            or set(progress.tests) != set(SIDES)):
        return {}
    if {t["jaw"] for t in progress.tests.values()} != {"R0", "R1"}:
        return {}
    if any(not 5 <= t["inward_mm"] <= 10 or t["end"]+10 > progress.started
           for t in progress.tests.values()):
        return {}
    return {side: float(v["inward_mm"]) for side, v in progress.tests.items()}


class Controller:
    def __init__(self, variant, reference, progress=None, decide=None, strategy=None):
        self.scene = Scene.from_reset(reference)
        self.vector = pull_vector(variant, self.scene.chest)
        self.decide = decide
        self.offset_mm = 0
        self.lift = .0075
        if strategy is not None:
            validate_strategy(strategy)
            inward, down = ANGLES[strategy["angle"]]
            self.vector = (inward*self.scene.chest-down*UP)/1000
            self.offset_mm = strategy["offset"]
            self.lift = strategy["lift"]/1000
        self.tests = _proof(progress)
        self.waited = False
        self.step = -1
        self.stage, self.since = "recheck", 0
        self.clock = self.reason = self.advance_at = self.pull_at = None
        self.pre = self.post = self.patch = self.start = None
        self.history = deque(maxlen=11)
        self.stable = self.lost = self.scans = self.pull_sets = self.stalls = 0
        self.seen = []
        self.last_gain = self.travel = self.test_rise = None

    def _ask(self, phase, options):
        """Give the callback a detached public snapshot and a closed choice set."""
        features = dict(tick=self.step, support=self.support, coverage_mm=self.rows,
                        jaw_mm=(self.jaws*1000).round(2).tolist(),
                        gap_mm=(self.gap*1000).round(1).tolist(), closed=self.closed.tolist(),
                        views=self.seen, scans_left=3-self.scans, pull_sets=self.pull_sets,
                        patch_mm=None if self.point is None else (self.point*1000).round(1).tolist(),
                        stalls=self.stalls, gain_mm=self.last_gain, travel_mm=self.travel,
                        measured_lift_mm=self.test_rise, pull_vector_mm=(self.vector*1000).round(2).tolist())
        if phase == "release":
            # One row per arm (left, right); columns are rim and blue. Positive
            # deltas mean motion toward the elbow over the last half second.
            features.update(waited=self.waited, opposite_mm=self.tests,
                            delta_mm=(self.mm-self.history[0]).round(1).tolist(),
                            spread_mm=np.ptp(self.history, axis=0).round(1).tolist())
        snapshot = json.loads(json.dumps(features, allow_nan=False))
        choice = self.decide(phase, snapshot, list(options))
        if type(choice) is not str or choice not in options:
            choice = "invalid"
            self._stop("invalid_decision")
        elif choice == "stop":
            self._stop("decision_stop")
        self.decision = dict(phase=phase, choice=choice)
        return choice

    def _enter(self, stage):
        self.stage, self.since, self.stable = stage, self.step, 0

    def _stop(self, reason):
        self.reason = reason
        return None

    def _move(self, goal, limit, robot=0, feed=None):
        here = self.jaws[robot]
        path = np.linspace(here, goal, 16)
        if (np.linalg.norm(path-self.jaws[1-robot], axis=1).min() < .070
                or _clearance(path, self.scene.limbs).min() < .055):
            return self._stop("path_blocked")
        speed = 4.2*(goal-here)
        if feed is not None:
            speed += feed
        speed *= min(1., limit/max(np.linalg.norm(speed), 1e-9))
        return _velocity(self.obs, robot, speed)

    def _recheck(self):
        if not all(self.closed):
            return self._stop("grip_lost_before_release")
        if not all(self.support.values()) or min(self.cloth) < 2:
            self.history.clear()
            return self.hold
        if len(self.tests) < 2:
            # If replay did not supply fresh proof, test one opposite jaw at a time.
            left = not self.tests
            axis = self.scene.across*(1 if left else -1)
            robot = int(np.argmin(self.jaws @ axis))
            if self.start is None:
                self.start = self.jaws[robot].copy()
            delta = float((self.jaws[robot]-self.start) @ axis)
            if delta > .010 or delta < -.010:
                return self._stop("probe_out_of_range")
            if delta < .005:
                return self._move(self.start+.0075*axis, .020, robot)
            self.tests["left" if left else "right"] = round(delta*1000, 2)
            self.start = None
            return self.hold
        self.history.append(self.mm)
        if not _stable(self.history):
            return self.hold
        if self.decide is not None:
            options = ("proceed", "stop") if self.waited else ("proceed", "wait", "stop")
            choice = self._ask("release", options)
            if choice == "wait":
                # Keep this boundary and re-earn 10 consecutive intervals.
                # A lost observation restarts the window, never the wait budget.
                self.waited = True
                self.history.clear()
                self.history.append(self.mm)
                return self.hold
            if choice != "proceed":
                return None
        self.pre = self.rows
        self.open_from = self.gap.copy()
        self._enter("release")
        self.hold[:, 8] = -1.
        return self.hold

    def _release(self):
        if self.stage == "release":
            if not any(self.closed) and min(self.gap-self.open_from) >= .005:
                self._enter("settle")
            elif self.age >= 24:
                return self._stop("release_unconfirmed")
            self.hold[:, 8] = -1.
            return self.hold
        if any(self.closed):
            return self._stop("release_lost")
        # Never reuse pre-release support. One additional second is allowed
        # if the trailing edge retreated more than 15 mm in the first.
        if self.age < 20:
            return self.hold
        if not np.isfinite(self.mm).all() or self.lost:
            return self._stop("release_unobserved")
        baseline = _measurements(self.pre) if self.stage == "settle" else self.last
        if np.any(baseline[:, 0]-self.mm[:, 0] > 15):
            if self.stage == "resettle":
                return self._stop("continued_retreat")
            self.last = self.mm
            self._enter("resettle")
            return self.hold
        self.post, self.advance_at = self.rows, self.step
        self._enter("seek")
        return self.hold

    def _rescan(self):
        if self.scans >= 3:
            return self._stop("neckline_unresolved")
        self.scans += 1
        self.patch = None
        self._enter("inspect")
        return self.hold

    def _seek(self):
        if any(self.closed):
            return self._stop("unexpected_close")
        if self.stage == "inspect":
            if self.age < 10:
                omega = (.16, -.32, .16)[self.scans-1]
                return _velocity(self.obs, 0, np.zeros(3), omega)
            self._enter("seek")
            return self.hold
        if self.point is None:
            self.stable = 0
            if self.age >= 15:
                return self._rescan()
            return self.hold
        self.stable = (self.stable+1 if self.patch is not None
                       and np.linalg.norm(self.patch-self.point) <= .009 else 1)
        self.patch = self.point
        if self.stable < 3:
            return self.hold
        dist = np.linalg.norm(self.patch-self.jaws[0])
        if dist > .007:
            # Step over the forearm if the direct approach crosses it. The
            # intermediate path is subject to the same checks as the final one.
            goal = self.patch.copy()
            direct = np.linspace(self.jaws[0], goal, 20)
            if _clearance(direct, self.scene.limbs).min() < .055:
                safe_z = max(self.patch[2], self.scene.limbs[:, :, 2].max()+.085)
                if self.jaws[0, 2] < safe_z-.005:
                    goal = self.jaws[0].copy()
                goal[2] = safe_z
            return self._move(goal, .055 if dist > .035 else .021)
        if min(self.gap-self.open_from) < .005 or not self.visible:
            return self.hold
        if self.decide is not None:
            options = ("proceed", "rescan", "stop") if self.scans < 3 else ("proceed", "stop")
            choice = self._ask("grasp", options)
            if choice == "rescan":
                return self._rescan()
            if choice != "proceed":
                return None
        self.open_gap = self.gap[0]
        self._enter("close")
        self.hold[0, 8] = 1.
        return self.hold

    def _purchase(self):
        held = (self.closed[0] and self.open_gap-self.gap[0] >= .005 and self.visible)
        if self.stage == "close":
            self.stable = self.stable+1 if held else 0
            if self.age >= 8 and self.stable >= 3:
                self.baseline = self.near
                self.start = self.jaws[0].copy()
                self._enter("test_lift")
            elif self.age >= 26:
                return self._stop("pinch_unconfirmed")
            return self.hold
        if not held:
            return self._stop("pinch_lost")
        displacement = self.jaws[0]-self.start
        following = _follow(self.baseline, self.near, displacement[2])
        self.stable = self.stable+1 if len(following) >= 2 else 0
        reached = self.lift == .0075 or displacement[2] >= self.lift-.001
        if reached and self.stable >= 2 and np.linalg.norm(displacement[:2]) <= .005:
            self.test_rise = round(float(displacement[2])*1000, 2)
            if self.decide is not None and self._ask("pull", ("proceed", "stop")) != "proceed":
                return None
            self._begin_set()
            return self.hold
        if self.age >= 26 or displacement[2] > .010:
            return self._stop("lift_unconfirmed")
        return self._move(self.start+self.lift*UP, .018)

    def _begin_set(self):
        self._enter("pull")
        self.start = self.jaws[0].copy()
        self.initial_mm = self.mm[:, 1].copy()

    def _pull(self):
        if not self.closed[0] or not self.visible:
            return self._stop("pinch_lost")
        if min(self.mm[:, 1]-self.initial_mm) < -15:
            return self._stop("arm_retreat")
        if self.stage == "retry":
            # Hold both tools, then remeasure the baseline without resetting
            # the consecutive-stall budget. All support interlocks still apply.
            if self.age >= 5:
                self._begin_set()
            return self.hold
        if self.age <= 30:
            # Three consecutive half-second strokes. The servo tracks a
            # common ramp; neither variant gets extra time for a slow jaw.
            ref = self.start+(self.age-1)/10*self.vector
            action = self._move(ref, .018, feed=2*self.vector)
            if action is not None and self.pull_at is None:
                self.pull_at = self.step
            return action
        self.pull_sets += 1
        self.travel = ((self.jaws[0]-self.start)*1000).round(2).tolist()
        gain = self.mm[:, 1]-self.initial_mm
        self.last_gain = gain.round(1).tolist()
        # This is blue coverage, not a claim about the actual sleeve edge.
        self.stalls = 0 if max(gain) >= 5 else self.stalls+1
        if self.stalls >= 2:
            return self._stop("cloth_stalled")
        if self.pull_sets >= 6:
            return self._stop("pull_complete")
        if self.decide is not None:
            options = ("retry", "stop") if self.stalls else ("proceed", "stop")
            choice = self._ask("pull", options)
            if choice == "retry":
                self._enter("retry")
                return self.hold
            if choice != "proceed":
                return None
        self._begin_set()
        return self.hold

    def _act(self):
        if self.advance_at is None and self.step >= RECHECK:
            return self._stop("recheck_timeout")
        if self.advance_at is not None and self.step >= self.advance_at+HORIZON:
            return self._stop("focus_timeout")
        if self.stage == "recheck":
            return self._recheck()
        if self.lost:
            if self.lost > 5 or self.stage in ("test_lift", "pull", "retry"):
                return self._stop("arm_support_unobserved")
            self.stable = 0
            return self.hold
        if self.advance_at is None:
            return self._release()
        if self.closed[1]:
            return self._stop("observer_closed")
        if np.any(self.mm[:, 1] < _measurements(self.post)[:, 1]-25):
            return self._stop("arm_retreat")
        if self.stage in ("seek", "inspect"):
            return self._seek()
        if self.stage in ("close", "test_lift"):
            return self._purchase()
        return self._pull()

    def tick(self, obs):
        if self.reason:
            raise ValueError("Controller already stopped")
        now = float(obs["simulation_time_s"])
        if not np.isfinite(now) or (self.clock is not None and abs(now-self.clock-.05) > 1e-6):
            raise ValueError("Expected consecutive public observations at 20 Hz")
        self.clock, self.obs = now, obs
        self.decision = None
        self.step += 1
        self.age = self.step-self.since
        self.hold = np.zeros((2, 9), np.float32)
        self.gap = np.asarray(obs["fingertip_origin_distance"], float).reshape(2)
        self.closed = np.asarray(obs["gripper_close_command"], bool).reshape(2)
        (self.jaws, self.rows, self.support, self.near, self.cloth, self.point,
         self.seen) = observe(self.scene, obs, self.stage == "seek", self.patch, self.offset_mm)
        self.mm = _measurements(self.rows)
        self.visible = sum(len(p) >= 4 for p in self.near) >= 2
        self.lost = 0 if all(self.support.values()) else self.lost+1
        bases = obs["base_pose_world"]
        if not np.isfinite(self.jaws).all() or not np.isfinite(self.gap).all():
            raise ValueError("Invalid public gripper pose")
        if np.linalg.norm(bases[0, :2]-bases[1, :2]) < .460:
            action = self._stop("base_clearance")
        else:
            action = self._act()
        info = dict(tick=self.step, stage=self.stage, reason=self.reason,
                    status="stopped" if self.reason else "running", advance_at=self.advance_at,
                    support=self.support, coverage_mm=self.rows, pre_release_mm=self.pre,
                    post_release_mm=self.post, tests_mm=self.tests.copy(),
                    jaw_mm=(self.jaws[0]*1000).round(2).tolist(), candidate_views=self.seen,
                    candidate_mm=None if self.point is None else (self.point*1000).round(1).tolist(),
                    pull_at=self.pull_at, pull_sets=self.pull_sets, measured_lift_mm=self.test_rise, gain_mm=self.last_gain,
                    travel_mm=self.travel)
        if self.decision is not None:
            info["decision"] = self.decision
        return action, info
