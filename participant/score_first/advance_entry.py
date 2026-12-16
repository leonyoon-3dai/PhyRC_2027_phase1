"""Public RGB-D control for a fresh entry or a rechecked two-hand posture.

Both modes use the same wrist interlock and arm controller. A restored
observation supplies calibration and a drift check only. No earlier test,
control state, motion history or dressing result is carried over.
"""
from collections import deque, namedtuple

import numpy as np

from . import forearm_review, hands, policy, transfer
from .bridge_profiles import CARRY
from .entry_carry import CarryEntry
from .measured_entry import _log
from .recovery_entry import RecoveryEntry, RecoveryPolicy
from .submission_entry import _Sweep


VARIANTS = tuple(f"advance-{i:02d}" for i in range(14))
_NAMES = ("left", "right")
_Plan = namedtuple("_Plan", "stroke assist across drop speed pivot first sleeve retry")
# One arm leads. The supporting arm may follow by a few mm. Across is
# positive outboard, drop is extra vertical descent, speed is mm/s.
# Pivot and the last field (left retry dx, dy, roll) use mm and degrees.
_PLANS = (
    _Plan(10, 1,  0,  0, 29,  5, 1, None, ( 5, -5, -3)),
    _Plan( 9, 1, -3,  0, 26,  6, 1, None, (-7, -4,  5)),
    _Plan( 9, 0,  3,  0, 26, -6, 1, None, ( 8,  4, -4)),
    _Plan( 8, 2, -1, -1, 24, -8, 1, None, ( 3, -8,  8)),
    _Plan( 6, 0, -2,  2, 20,  4, 1, None, (-5, -7, -3)),
    _Plan( 9, 1,  0,  0, 28,  5, 0, None, ( 6, -3,  4)),
    _Plan( 8, 2, -3,  1, 24, -5, 0, None, (-4,  6,  7)),
    _Plan( 9, 1,  1,  3, 25,  6, 1, None, ( 5,  4, -5)),
    _Plan(11, 3,  0, -1, 30, -7, 1, None, (-8,  3,  3)),
    _Plan( 7, 1,  0,  0, 18,  4, 0, None, ( 4,  7, -4)),
    _Plan(10, 1,  0,  0, 29,  5, 1,    0, ( 0,  0,  0)),
    _Plan(10, 1,  0,  0, 29,  5, 1,    1, (-7, -4,  5)),
    _Plan( 8, 2, -2,  1, 24, -6, 0,    0, ( 8,  4, -4)),
    _Plan( 8, 2, -2,  1, 24, -6, 1,    1, ( 3, -8,  8)),
)


def _plan(variant):
    if variant not in VARIANTS:
        raise ValueError("Unknown forearm control setting")
    return _PLANS[VARIANTS.index(variant)]


def _cloth_at_jaws(obs, jaws):
    cameras = [[], []]
    centre = jaws.mean(axis=0)
    axis = jaws[1]-jaws[0]
    axis /= max(np.linalg.norm(axis), 1e-6)
    middle = []
    for cam in (1, 2, 3, 4):
        blue, yellow, _ = policy.colors(obs, cam)
        points = policy.cloud(obs, cam, blue | yellow)
        for i, jaw in enumerate(jaws):
            if (np.linalg.norm(points-jaw, axis=1) < .063).sum() >= 6:
                cameras[i].append(cam)
        hem = policy.cloud(obs, cam, yellow)-centre
        visible = hem[(abs(hem @ axis) < .125) & (np.linalg.norm(hem, axis=1) < .24)]
        if len(visible) >= 6:
            middle.append(np.median(visible, axis=0))
    return cameras, np.median(middle, axis=0) if len(middle) >= 2 else None


def _compare(before, obs):
    """Compare the loaded jaw pair and central hem in observed world coordinates."""
    reasons = []
    old, new = [transfer.grasp_positions(o, policy) for o in (before, obs)]
    movement = np.linalg.norm(new-old, axis=1)*1000
    q, r = [o["base_pose_world"][:, 3:].astype(float) for o in (before, obs)]
    lengths = np.linalg.norm(q, axis=1)*np.linalg.norm(r, axis=1)
    cosine = abs((q*r).sum(1))/np.maximum(lengths, 1e-9)
    angle = np.rad2deg(2*np.arccos(np.clip(cosine, 0, 1)))
    if not (before["gripper_close_command"].all() and obs["gripper_close_command"].all()):
        reasons.append("grip open")
    if not np.isfinite([movement, angle]).all() or movement.max() > 20 or angle.max() > 5:
        reasons.append("pose drift")
    _, prior = _cloth_at_jaws(before, old)
    views, current = _cloth_at_jaws(obs, new)
    delta = None
    if min(map(len, views)) < 2:
        reasons.append("cloth not confirmed near both grips")
    if prior is None or current is None:
        reasons.append("insufficient central band views")
    else:
        delta = float(np.linalg.norm(prior-current)*1000)
        if not np.isfinite(delta) or delta > 60:
            reasons.append("central band drift")
    return dict(accepted=not reasons, reasons=reasons, jaw_delta_mm=movement.tolist(),
                base_angle_deg=angle.tolist(), cloth_views=views, rim_delta_mm=delta)


class AdvanceEntry(RecoveryEntry, CarryEntry):
    """S02 left retry, R82 right crossing, then measured arm strokes."""

    def __init__(self, *args, variant, model, recheck=False):
        self.plan = _plan(variant)
        self.from_wrist = recheck
        super().__init__(*args, variant=CARRY[7], model=model)
        self.bridge_variant = variant

    def reset(self):
        super().reset()
        # The original odd carry profile started with only the left hand.
        # Resolve both hands separately here or start from the presentation.
        self.rejoin = False
        self.retesting = self.from_wrist
        self.reason = "recheck" if self.retesting else "entry"
        self.first_elbows = None
        self.obstructions = self.followed_strokes = self.inspections_done = self.cuff_tries = 0
        self.moving = ()
        self.home_heading = self.probe_start = self.reseat_start = None
        self.check_views = self.reseats = 0
        self._clear_draw()

    def _clear_draw(self):
        self.pending_draw = self.start_mm = self.gain_mm = self.best_blue = None
        self.recent = deque(maxlen=3)
        self.misses = [0, 0]
        self.last_arm = None
        self.cuff_stalls = 0

    def step(self, obs, jaws, support):
        action = super().step(obs, jaws, support)
        if "elbows" in self.checkpoints and self.first_elbows is None:
            self.first_elbows = support.step
        return action

    def _move(self, phase, end, speed=.080, yaw=None, roll=None):
        # Preserve S02's first left path. The retry line alone changes in
        # each profile, including when the full policy never seats a wrist.
        line = self.line
        if line is None or self.active or not phase.startswith("trajectory_"):
            return super()._move(phase, end, speed, yaw, roll)
        dx, dy, angle = self.plan.retry
        shift, width, right = line
        self.line = np.clip(shift+[dx, dy], -25, 25), width, np.clip(right+angle, -63, -40)
        try:
            return super()._move(phase, end, speed, yaw, roll)
        finally:
            self.line = line

    def _open(self):
        if self.retesting:
            self.home_heading = np.rad2deg(self.heading)
            return self._stop("recheck_hands")
        super()._open()

    def _stop(self, phase):
        self.moving = ()
        self._move(phase, self.pos)

    def _lost(self, i):
        if not (self.retesting or self.upper):
            return super()._lost(i)
        # Entry.step reports 'slipped' to Retention on this frame. Loss of
        # the lead invalidates both tests. The other loss preserves the lead.
        self.tested[i:] = [False]*(2-i)
        self._clear_upper()
        self._clear_draw()
        self.retesting = True
        self.active = i
        self.check_views = self.reseats = 0
        self.obstructions += 1
        self.reason = _NAMES[i]+"_exposed"
        self._stop("recheck_hands")

    def _pivot(self, i):
        if self.home_heading is None:
            self.home_heading = np.rad2deg(self.heading)
        yaw = np.rad2deg(self.heading)
        angle = self.plan.pivot*(1, -1, .55, -1.2)[self.inspections_done % 4]
        if abs((self.home_heading[i]+angle-yaw[i]+180) % 360-180) < 2:
            angle *= -1
        yaw[i] = self.home_heading[i]+angle
        self.inspections_done += 1
        self.check_views += 1
        self.moving = (i,)
        self._move("advance_view", self.pos, .024, yaw)

    def _read(self, obs):
        # No cached camera measurements may approve a stroke. A circumferential
        # band is a later cue and can be absent at a valid wrist checkpoint.
        if not self.upper or self.since_view:
            self.arm = self._measure_arms(obs, self.pos)
        if any(not a["grip"] or a["rim"] is None or a["blue"] is None for a in self.arm):
            return None
        mm = np.array([[a["rim"], a["blue"]] for a in self.arm])*1000
        return mm if np.isfinite(mm).all() else None

    def _reseat(self, obs, i):
        mm = self._read(obs)
        self.check_views = 0
        if mm is None or self.reseats >= 2:
            self.reason = "missing_cloth" if mm is None else "reseat_limit"
            return self._pivot(i)
        # A small lateral adjustment is possible with two-view cloth, even
        # when the strict paired lips are unresolved. Do not infer a pass.
        flank = self.arm[i]["flank"]
        dx = 0 if flank is None or not np.isfinite(flank) else np.clip(-.35*flank, -.004, .004)
        end = self.pos.copy()
        end[i] += self.along[i]*.004
        end[i, 0] += dx if not self.reseats else (1-2*i)*.003
        end[i, 2] -= .002 if self.reseats else 0
        if np.linalg.norm(end[1]-end[0]) > .44:
            self.reason = "span"
            return self._pivot(i)
        self.reason = _NAMES[i]+"_reseat"
        self.reseats += 1
        self.moving = (i,)
        self.reseat_start = self.pos.copy(), mm
        self._move("reseat", end, .019)

    def _recheck(self, obs, evidence):
        tests = evidence["tests"]
        if self.phase == "reseat":
            mm = self._read(obs)
            start, before = self.reseat_start
            if mm is None or np.min(mm-before) < -4:
                self.obstructions += 1
                self.reason = "reseat_reversal"
                return self._move("test_return", start, .020)
            if self.age < 9:
                return
            self._stop("recheck_hands")
        if self.phase == "test_return":
            if self.age < 10 and np.linalg.norm(self.goal-self.pos, axis=1).max() > .001:
                return
            self._stop("recheck_hands")
        if self.phase == "test":
            name = _NAMES[self.active]
            if name not in tests:
                if self.age < 18 and abs(evidence["testing_mm"].get(name, 0)) <= 10:
                    return
                self.obstructions += 1
                self.reason = "test_unresolved"
                return self._move("test_return", self.probe_start, .019)
            self._stop("recheck_hands")
            self.check_views = self.reseats = 0
        for i, name in enumerate(_NAMES):
            if name not in tests:
                self.tested[i] = False
            elif evidence[name] and self.seen[i] >= 2:
                self.tested[i] = True
        i = int(self.tested[0])
        name = _NAMES[i]
        if (name not in tests and evidence[name] and self.seen[i] >= 2
                and (not i or evidence["left"])):
            self.active = i
            self.probe_start = self.pos.copy()
            self.reason = "test_"+name
            self.moving = (1-i,)
            return self._probe(True)
        if all(self.tested) and evidence["left"] and evidence["right"]:
            if self.phase != "verify":
                self._stop("verify")
            self.reason = "confirm_both"
            if (not evidence["sustained"] or not evidence["elbow_allowed"]
                    or self.evidence.streak[-1] < 10):
                return
            # Retention has already measured the moving jaws. Check the
            # order and the post-test interval again before the first draw.
            a, b = tests["left"], tests["right"]
            if (not 0 <= a["start"] < a["end"] <= b["start"] < b["end"] <= self.tick-10
                    or {a["jaw"], b["jaw"]} != {"R0", "R1"}
                    or not all(5 <= t["inward_mm"] <= 10 for t in (a, b))):
                self.reason = "invalid_tests"
                return
            mm = self._read(obs)
            if self._retained(mm):
                self.check_views = self.reseats = 0
                self.start_mm = mm.copy()
                self.best_blue = mm[:, 1].copy()
                self.gain_mm = [[0., 0.], [0., 0.]]
                self.home_heading = np.rad2deg(self.heading)
                return self._stroke_pair(mm, first=True)
            self.reason = "missing_cloth"
        else:
            self.reason = "visibility"
        if self.age < 9:
            return
        hidden = 0 if not evidence["left"] else 1
        if self.check_views < 2:
            return self._pivot(hidden)
        self._reseat(obs, hidden)

    def _retained(self, mm):
        return mm is not None and not any(self.exposed) and (mm > self.wrist[:, None]*1000).all()

    def _attempt(self, mm, end, i, kind, first=False):
        if (np.linalg.norm(end[1]-end[0]) > .440
                or np.linalg.norm(end-self.pos, axis=1).max() > .015):
            self.obstructions += 1
            self.reason = "span"
            return self._pivot(i)
        self.moving = tuple(j for j in (0, 1) if np.linalg.norm(end[j]-self.pos[j]) > .0001)
        self.last_arm = i
        self.pending_draw = i, self.pos.copy(), mm.copy(), kind, self.arm[i]["flank"]
        self.recent.clear()
        self.reason = _NAMES[i]+"_"+kind
        if kind == "sleeve":
            self.cuff_tries += 1
        speed = self.plan.speed*.001 if kind == "draw" else .018
        if first:
            self.retesting = False
            self.pulls = 1
        self._move("elbow" if first else "advance_"+kind, end, speed)

    def _thread(self, mm):
        # The target is selected by the profile, never by an evaluator.
        # Hold the supporting jaw and centre the blue edge at one fist.
        i = self.plan.sleeve
        flank = self.arm[i]["flank"]
        if self.exit_frames[i] >= 2 or self.cuff_tries >= 4 or self.cuff_stalls >= 2:
            self.reason = "inspect_cuff"
            return self._pivot(i)
        if flank is None or not np.isfinite(flank):
            self.reason = "missing_cuff"
            return self._pivot(i)
        end = self.pos.copy()
        correction = np.clip(-.4*flank, -.006, .006)
        end[i, 0] += correction
        if abs(flank) < .028:
            end[i] += .004*self.along[i]
        if self.plan.pivot < 0:
            end[i, 2] += .003
        return self._attempt(mm, end, i, "sleeve")

    def _stroke_pair(self, mm, first=False):
        # Measure remaining travel for the two colours independently. The
        # blue panel can slide toward the fist while the hem still advances.
        deficit = self.length[:, None]*1000-mm-[90, 130]
        need = deficit.max(axis=1)
        if not first and max(need) <= 0:
            if self.stages.ready and self.plan.sleeve is not None:
                return self._thread(mm)
            self.reason = "elbows_stable" if self.stages.ready else "confirm_elbows"
            if self.phase != "elbow_hold":
                return self._stop("elbow_hold")
            if self.age >= 18:
                return self._pivot(self.inspections_done % 2)
            return
        i = self.plan.first if first else int(np.argmax(need))
        if not first and self.last_arm is not None and min(need) > 0:
            if abs(need[0]-need[1]) < 16 or self.misses[self.last_arm]:
                i = 1-self.last_arm
        if need[i] <= 0 < need[1-i]:
            i = 1-i
        misses = self.misses[i]
        station = (self.pos[i]-self.tip[i]) @ self.along[i]*1000
        end = self.pos.copy()
        if (misses % 3 == 2 or station > min(self.length[i]*1000+25, mm[i, 0]+85)):
            # Unload the advancing edge, without winding the other jaw back.
            delta = -3*self.along[i]+np.array([(1-2*i)*4., 0., -3.])
            end[i] += delta*.001
            return self._attempt(mm, end, i, "ease", first)
        length = self.plan.stroke
        if misses or mm[i, 0]-mm[i, 1] > 38 or self.best_blue[i]-mm[i, 1] > 3:
            length = min(length, 6)
        delta = self.along[i]*length
        flank = self.arm[i]["flank"]
        if flank is not None and np.isfinite(flank):
            delta[0] += np.clip(-180*flank, -3, 3)
        delta[0] += (2*i-1)*self.plan.across
        if misses:
            delta[0] += (2*i-1)*(3 if misses % 2 else -3)
        delta[0] = np.clip(delta[0], -6, 6)
        delta[2] = np.clip(delta[2]-self.plan.drop, -7, -1)
        end[i] += delta*.001
        if not misses and need[1-i] > 12:
            end[1-i] += self.plan.assist*self.along[1-i]*.001
        self._attempt(mm, end, i, "draw", first)

    def _rollback(self, reason, change=None):
        i, start, _, kind, _ = self.pending_draw
        self.pending_draw = None
        self.recent.clear()
        self.obstructions += 1
        self.misses[i] += 1
        self.cuff_stalls += int(kind == "sleeve")
        self.reason = reason
        _log("AdvanceStroke", step=int(self.tick), arm=i, motion=kind, reason=reason,
             change_mm=None if change is None else change.round(1).tolist())
        # Only return the jaws that participated in this short stroke.
        self._move("advance_return", start, .025)

    def _response(self, mm):
        i, start, old, kind, flank = self.pending_draw
        change = mm-old
        if change.min() < -5 or change.max() > 24:
            return self._rollback("retreat" if change.min() < -5 else "depth_jump", change)
        if self.age < 14 and (self.age < 7 or np.linalg.norm(self.goal-self.pos, axis=1).max() > .002):
            return
        # Require motion of both colours, measured over several actual views.
        measured = np.median(self.recent, axis=0)
        change = measured-old
        travel = np.linalg.norm(self.pos[i]-start[i])*1000
        if travel < 2 or change[1-i].min() < -3:
            return self._rollback("jaw_stall" if travel < 2 else "other_retreat", change)
        if kind == "draw":
            if change[i, 1] < .9 or self.best_blue[i]-measured[i, 1] > 5:
                return self._rollback("blue_lag", change)
            if change[i, 0] < 1:
                return self._rollback("hem_lag", change)
            self.followed_strokes += 1
            self.misses[i] = 0
        elif kind == "ease":
            if change[i].min() < -3:
                return self._rollback("ease_retreat", change)
            self.misses[i] += 1
        else:
            current = self.arm[i]["flank"]
            if (current is None or not np.isfinite(current) or change[i].min() < -2
                    or (abs(current) >= abs(flank)-.001 and self.exit_frames[i] < 2)):
                return self._rollback("cuff_stall", change)
        self.best_blue = np.maximum(self.best_blue, measured[:, 1])
        self.pending_draw = None
        _log("AdvanceStroke", step=int(self.tick), arm=i, motion=kind, reason="observed",
             change_mm=change.round(1).tolist())
        self._stroke_pair(measured)

    def _forearm(self, obs, evidence):
        if not self.stages.wrists or set(evidence["tests"]) != set(_NAMES):
            self._clear_upper()
            self._clear_draw()
            self.retesting = True
            self.reason = "revalidate"
            return self._stop("recheck_hands")
        mm = self._read(obs)
        self.gain_mm = None if mm is None else (mm-self.start_mm).round(1).tolist()
        if self.phase == "advance_return":
            if self.age < 14 and np.linalg.norm(self.goal-self.pos, axis=1).max() > .001:
                return
            return self._pivot(self.last_arm)
        if self.phase == "advance_view" and self.age < 9:
            return
        if not self._retained(mm):
            self.recent.clear()
            if self.pending_draw is not None:
                return self._rollback("lost_view")
            self.reason = "missing_cloth"
            return self._pivot(self.inspections_done % 2)
        self.recent.append(mm)
        if self.pending_draw is not None:
            return self._response(mm)
        if len(self.recent) < 3:
            return
        self._stroke_pair(np.median(self.recent, axis=0))

    def _advance(self, obs, jaws, evidence):
        if self.upper:
            return self._forearm(obs, evidence)
        if self.phase == "verify" and all(self.tested):
            self.retesting = True
        if self.retesting:
            return self._recheck(obs, evidence)
        return super()._advance(obs, jaws, evidence)

    def _act(self, obs):
        if not (self.retesting or self.upper or self.phase == "elbow"):
            return super()._act(obs)
        # Under cloth load the unloaded arm inverse kinematics lifted the
        # right grasp during a draw. Keep reach and pitch fixed and command
        # the lift from the observed vertical error. Freeze the other base.
        action = np.zeros((2, 9), np.float32)
        action[:, 8] = 1.
        for i in self.moving:
            robot = self.order[i]
            v = 4.2*(self.goal[i]-self.pos[i])
            v *= min(1., self.speed/max(np.linalg.norm(v), 1e-8))
            x, y = obs["grasp_pose_base"][robot, :2]
            local = v @ self.axes.T @ self.geo.rot(obs["base_pose_world"][robot])
            omega = np.clip(3*self._turn()[i], -.42, .42)
            action[robot, :2] = (local[:2]+omega*np.array([y, -x]))/.616
            action[robot, 2] = omega/2.86
            height = obs["controller_target"][robot, 0]
            action[robot, 3] = (np.clip(height+v[2]/20, 0, 1.2)-height)/.077
        return np.clip(action, -1., 1.)


class AdvancePolicy(RecoveryPolicy):
    """Zero-start public policy. No calibration or restoration API is used."""

    def __init__(self, *, model, variant):
        _plan(variant)
        super().__init__(model=model)
        self.variant = variant

    def _new_entry(self, *args, recheck=False):
        entry = AdvanceEntry(*args, variant=self.variant, model=self.model, recheck=recheck)
        entry.evidence = self.evidence
        return entry

    def entry_factory(self, *args):
        if self.turn is not None and self.turn.flip and self.turn.remaining:
            entry = _Sweep(*args, variant="bridge-twin1", model=self.model)
            entry.evidence = self.evidence
            return entry
        return self._new_entry(*args)

    def milestones(self):
        return self.entry.checkpoints if self.entry is not None else {}

    def summary(self):
        e, ev = self.entry, self.evidence
        return dict(steps=self.tick, variant=self.variant, first_tests=ev.first_tests.copy(),
                    first_elbow=ev.first_elbow, max_visible_intervals=ev.best[:3],
                    max_tested_intervals=ev.best[3:], dual_s=ev.best[-1]/20,
                    elbows_stable=bool(e and e.stages.ready), first_elbows=getattr(e, "first_elbows", None),
                    blocked=getattr(e, "obstructions", 0), followed=getattr(e, "followed_strokes", 0),
                    views=getattr(e, "inspections_done", 0), reason=getattr(e, "reason", "approach"),
                    phase=getattr(e, "phase", self.previous), gain_mm=getattr(e, "gain_mm", None),
                    sleeve_attempts=getattr(e, "cuff_tries", 0))

    def _report(self, action):
        if self.tick % 100 == 0:
            _log("AdvanceEvidence", **self.summary())
        return action

    def __call__(self, obs):
        return self._report(super().__call__(obs))


class AdvancePractice(AdvancePolicy):
    """Fresh public hand calibration and decisions from the restored pose."""

    def reset(self):
        super().reset()
        self.before = self.frames = None
        self.checked = False

    def restore(self, reference, boundary):
        if self.checked or self.frames is not None or self.tick:
            raise ValueError("Reset the controller before changing the reference")
        fields = ("base_pose_world", "grasp_pose_base", "gripper_close_command",
                  "rgb", "depth", "depth_valid")
        if len(reference["rgb"]) != 10:
            raise ValueError("Expected the pre-entry hand calibration frames")
        self.frames = [{k: reference[k][i] for k in fields} for i in range(10)]
        self.before = {k: boundary[k] for k in fields}

    def check(self, obs):
        if self.checked or self.before is None:
            raise ValueError("Expected a single new reset after restore")
        self.checked = True
        frames, before = self.frames, self.before
        self.frames = self.before = None
        check = _compare(before, obs)
        if not check["accepted"]:
            return check
        pair, limbs = hands.estimate_hands(frames[0]), hands.estimate_limbs(frames[0])
        if pair is None or limbs is None:
            return dict(check, accepted=False, reasons=["no public hand calibration"])
        front = np.cross(pair[1]-pair[0], [0., 0., 1.])
        front /= np.linalg.norm(front)
        self.support.axis = np.cross(front, [0., 0., 1.])
        order = np.argsort(transfer.grasp_positions(obs, policy) @ self.support.axis)
        depth = self.support.depth
        depth.cameras = tuple((i+1, i+3) for i in order[::-1])
        # Build the static arm profile without a single call to observe or
        # command. All temporal counters still start with the new episode.
        depth._measure(frames[0], 0)
        for k, frame in enumerate(frames[1:], start=-8):
            depth._measure(frame, k*10)
        if depth._profiles is None:
            if depth._axes is None or len(depth._samples) < 3:
                return dict(check, accepted=False, reasons=["insufficient public hand views"])
            try:
                depth._profiles = [forearm_review._profile(np.vstack([p[i] for _, p in depth._samples]))
                                   for i in range(2)]
            except ValueError:
                return dict(check, accepted=False, reasons=["missing precontact depth profiles"])
            depth._reference_steps = [k for k, _ in depth._samples]
            depth._samples.clear()
        depth.sides = depth._probe = None
        self.entry = self._new_entry(pair, limbs, front, policy, recheck=True)
        return check

    def __call__(self, obs):
        if self.entry is None:
            raise ValueError("Practice reset not accepted")
        self.support.observe(obs, self.tick)
        action = self.entry.step(obs, transfer.grasp_positions(obs, policy), self.support)
        self.tick += 1
        return self._report(np.asarray(action, np.float32))
