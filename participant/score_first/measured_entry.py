"""Measured right-corner lifts with optional, bounded wrist corrections.

The R13 pickup, turn, approach and formal opposite-jaw tests are shared.
Positions are in metres in the wearer frame. Camera sections are in mm.
"""
from collections import deque
import json

import numpy as np

from . import tip_sections
from .hold_entry import HoldMotion
from .offline_entry import NAMES
from .offline_policy import WristPolicy
from .presentation_entry import PresentationEntry


# Rise, roll change in degrees, outward displacement per observed segment.
PROFILES = {"measured": (.020, 0, 0.), "measured-low": (.015, 0, 0.),
            "measured-roll": (.020, 5, 0.), "measured-wide": (.020, 0, .004),
            "bridge": (.020, 0, 0.), "bridge-soft": (.015, 0, 0.)}
ALIGN = ("trajectory_under", "trajectory_pocket", "align")
RISE = ("trajectory_rise", "lift", "measured_lift")
DRAW = ("trajectory_draw", "capture", "follow")


def edges(row):
    """Two corroborated, adjacent sections at the actual fingertip.

    The near lip has to stay below the tip. A negative inclined gap may
    describe a fold, so these measurements can only authorize a short probe.
    """
    direct = row and row.get("at_tip20")
    if not direct or direct["two_robot_fraction"] != 1:
        return None
    pair = np.asarray(direct["lips_minus_tip_W"], float)[:, 1:].ravel()
    y, z, yy, zz = pair
    if not (-200 < z < -18 and -165 < zz < 65 and y < -8 and yy > 8 and 50 <= yy-y <= 180):
        return None
    for dx, a, b, c, d, both in row["nearby20"]:
        if (abs(dx) == 20 and both == 1 and a < -8 and c > 8 and b < -18
                and 50 <= c-a <= 180 and max(abs(pair-[a, b, c, d])) < 30):
            return pair
    return None


def _log(label, **event):
    print(label+" "+json.dumps(event, separators=(",", ":"), allow_nan=False), flush=True)


def _validate(variant, model, predictor):
    if variant not in PROFILES or (model is not None and predictor is not None):
        raise ValueError("Expected one measured wrist profile and at most one model")
    if predictor is not None and predictor.kind not in ("act", "smol"):
        raise ValueError("Expected ACT or SmolVLA wrist corrections")


class Evidence:
    """Report observed support separately from travel-tested continuity."""

    def __init__(self):
        self.first_tests, self.previous = {}, {}
        self.test_count, self.losses = [0, 0], [0, 0]
        self.first_elbow = None
        self.streak = [0]*6
        self.best = [0]*6

    def observe(self, support):
        tests = support.tests
        events = []
        visible = [bool(support.closed and support.current[name]) for name in NAMES]
        tested = [visible[i] and name in tests for i, name in enumerate(NAMES)]
        for i, name in enumerate(NAMES):
            if name in tests and self.previous.get(name) != tests[name]:
                self.test_count[i] += 1
                self.first_tests.setdefault(name, tests[name].copy())
                events.append(name+"_passed")
            if name in self.previous and name not in tests:
                self.losses[i] += 1
                events.append(name+"_invalidated")
        self.previous = tests.copy()
        if self.first_elbow is None and support.started is not None:
            self.first_elbow = support.started
            events.append("elbow")
        for i, flag in enumerate([*visible, all(visible), *tested, all(tested)]):
            self.streak[i] = self.streak[i]+1 if flag else 0
            self.best[i] = max(self.best[i], self.streak[i]-1)
        if self.streak[-1] == 11:
            events.append("both_tested_0.5s")
        if support.step+1 in (1200, 1800):
            events.append("boundary")
        if events:
            _log("WristEvidence", steps=support.step+1, event="+".join(events), tests=tests,
                 first_tests=self.first_tests, first_elbow=self.first_elbow,
                 max_visible_intervals=self.best[:3], max_tested_intervals=self.best[3:],
                 losses=self.losses, test_count=self.test_count)


class MeasuredEntry(HoldMotion, PresentationEntry):
    """HoldMotion still uses its original retain profile during approach."""

    def __init__(self, hands, limbs, front, geo, *, variant="measured", model=None, predictor=None):
        _validate(variant, model, predictor)
        self.profile, self.model, self.predictor = variant, model, predictor
        self.evidence = Evidence()
        super().__init__(hands, limbs, front, geo)

    def reset(self):
        super().reset()
        self.lifts = 0
        self.previous_edges = self.start_edges = None
        self.history = self.features = self.key = None
        self.queue = deque()
        self.left_held = False
        if self.model is not None and self.limbs is not None:
            from .wrist_mlp import History
            self.history = History(self.limbs, self.front)

    def _lost(self, i):
        super()._lost(i)
        # After three positive exposures Entry clears both tests. Do not
        # continue an old right-hand alignment after that invalidation.
        if i == 0 and self.active == 1:
            self._transfer(0)

    def _move(self, phase, end, speed=.080, yaw=None, roll=None):
        # The inherited path may switch from alignment to ascent within
        # one observation. Block even its first command on a hidden left.
        if self.active == 1 and self.tested[0] and not self.left_held and phase in RISE+DRAW:
            self._event("left_unconfirmed")
            phase, end, yaw, roll = "measured_pause", self.pos, None, None
        self.queue.clear()
        self.previous_edges = None
        if phase != "measured_lift":
            self.lifts = 0
        super()._move(phase, end, speed, yaw, roll)

    def _event(self, reason, pair=None):
        _log("WristMeasure", step=int(self.tick), phase=self.phase, reason=reason,
             left=self.left_held, attempts=self.adjusted, lifts=self.lifts,
             jaw_mm=((self.pos[1]-self.tip[1])*1000).round(1).tolist(),
             edges_mm=None if pair is None else pair.round(1).tolist())

    def _lift(self, pair):
        dz, roll, out = PROFILES[self.profile]
        end = self.pos.copy()
        end[1] += [out, 0., dz]
        if (self.lifts >= 8 or end[1, 2]-self.tip[1, 2] > .035
                or np.linalg.norm(end[1]-end[0]) > .440):
            self._event("limit", pair)
            return self._move("measured_pause", self.pos)
        # Keep the tested corner at its measured pose. Do not reset the
        # span to the unloaded approach value in the middle of a probe.
        angles = np.rad2deg(self.angles)
        if self.lifts == 0:
            angles[1] += roll
        self.lifts += 1
        self.start_edges, self.start_z = pair, self.pos[1, 2]
        self._move("measured_lift", end, .043, roll=angles)
        self._event("lift", pair)

    def _align(self, row):
        if self.active == 1 and self.adjusted >= 3:
            pair = edges(row)
            x, _, z = self.pos[1]-self.tip[1]
            if (self.left_held and self.state[1] in ("outside", "unknown")
                    and .053 <= x <= .150 and -.165 <= z <= -.065
                    and self._arrived() and pair is not None and pair[3] < 0
                    and self.previous_edges is not None
                    and max(abs(pair-self.previous_edges)) <= 12):
                return self._lift(pair)
            if self.adjusted >= 4:
                # An unresolved view is not a reason to lift blindly.
                self._event("realign", pair)
                return self._retry()
        return super()._align(row)

    def _response(self, obs, jaws):
        if not self.left_held:
            self._event("left_unconfirmed")
            return self._move("measured_pause", self.pos)
        if self.seen[1] >= 2:
            return self._probe(True)
        if self.state[1] == "tip":
            return self._follow()
        if self.state[1] == "rising":
            end = self.pos.copy()
            end[1, 1] -= .025
            return self._move("capture", end, .041)
        rows = tip_sections.observe(obs, jaws, self.limbs, self.front)
        pair = edges(rows and rows["right"])
        if pair is None or max(abs(pair[[0, 2]]-self.start_edges[[0, 2]])) > 28:
            self._event("split_lost", pair)
            return self._move("measured_pause", self.pos)
        if self.age > 20:
            self._event("stall", pair)
            return self._move("measured_pause", self.pos)
        if self.goal[1, 2]-self.pos[1, 2] > .003:
            return
        if pair[3]-self.start_edges[3] < 5 or self.pos[1, 2]-self.start_z < .010:
            self._event("no_response", pair)
            return self._move("measured_pause", self.pos)
        if pair[3] >= 18:
            # A raised far lip is a reason to draw, never to award support.
            self._event("draw", pair)
            end = self.pos.copy()
            end[1, 1] -= .025
            return self._move("capture", end, .041)
        self._lift(pair)

    def _advance(self, obs, jaws, evidence):
        self.left_held = bool(self.tested[0] and "left" in evidence["tests"] and evidence["left"])
        if self.phase == "measured_pause":
            # Stay still for a fresh view or a confirmed slip. A hidden
            # hand does not clear either test or authorize a further lift.
            if self.left_held and self.seen[1] >= 2:
                return self._probe(True)
            if self.age >= 4 and self.left_held and self.state[1] == "tip":
                return self._follow()
            if self.age >= (4 if self.left_held else 12):
                return self._retry()
            return
        if self.phase == "measured_lift":
            return self._response(obs, jaws)
        if (self.active == 1 and self.tested[0] and not self.left_held
                and self.phase in RISE+DRAW):
            self._event("left_unconfirmed")
            return self._move("measured_pause", self.pos)
        if self.active == 1 and self.phase == "align" and self.adjusted >= 3:
            # Compare consecutive frames, including the one *before* arrival.
            age = self.age
            super()._advance(obs, jaws, evidence)
            if self.phase == "align" and self.age == age and self.left_held:
                rows = tip_sections.observe(obs, jaws, self.limbs, self.front)
                self.previous_edges = edges(rows and rows["right"])
            else:
                self.previous_edges = None
            return
        return super()._advance(obs, jaws, evidence)

    def step(self, obs, jaws, support):
        self.features = None
        if self.history is not None and self.phase not in ("verify", "elbow", "hold"):
            self.features = self.history.update(obs)
        action = super().step(obs, jaws, support)
        self.evidence.observe(support)
        return action

    def _act(self, obs):
        if self.phase == "measured_pause":
            action = np.zeros((2, 9), np.float32)
            action[:, 8] = 1
            return action
        action = super()._act(obs)
        if self.phase == "measured_lift":
            # Correct both measured heights. The unloaded inverse linkage
            # otherwise commands a descent even at the seated left target.
            for i, robot in enumerate(self.order):
                target = obs["controller_target"][robot, 0]
                dz = np.clip(.20*(self.goal[i, 2]-self.pos[i, 2]), -self.speed/20, self.speed/20)
                action[robot, 3] = (np.clip(target+dz, 0., 1.2)-target)/.077
        if self.predictor is None and self.model is None:
            return action
        return self._correct(obs, action)

    def _correct(self, obs, base):
        i = self.active
        key = (self.phase, i, tuple(self.state), tuple(self.tries), tuple(self.tested), self.left_held)
        if key != self.key:
            self.queue.clear()
            self.key = key
        # Do not modify seating, a test, the tested corner, a released
        # first hand, or an approach/recovery of the supporting jaw.
        distance = np.linalg.norm(self.goal[i]-self.pos[i])
        if (self.phase not in ALIGN+RISE+DRAW or self.limbs is None or self.recovering
                or self.tested[i] or self.state[i] == "wrist" or self.seen[i]
                or (i and not self.left_held) or self.age >= 12 or not .009 < distance < .100):
            self.queue.clear()
            return base

        robot = self.order[i]
        action = base.copy()
        fresh = True
        details = {}
        if self.model is not None:
            from . import wrist_mlp as mlp
            if self.features is None or not self.features[-1]:
                return base
            kind = "mlp"
            _, probabilities = mlp._forward(self.features, self.model.params)
            intent = mlp.INTENTS[int(probabilities.argmax())]
            confidence = float(probabilities.max())
            details = dict(predicted=intent, confidence=round(confidence, 5))
            # The classifier cannot turn an alignment into a blind lift.
            allowed = set()
            if self.phase in ALIGN:
                allowed.add("align")
                if self.adjusted >= 2 and self.state[i] == "outside":
                    allowed.add("recover")
            if self.phase in RISE and base[robot, 3] > 0:
                allowed.add("lift")
            if self.left_held or self.phase in DRAW:
                allowed.add("preserve")
            applied = confidence >= .60 and intent in allowed
            if applied:
                if intent == "align":
                    action[robot, :3] *= .85
                elif intent == "lift":
                    action[robot, 3] *= 1.12
                elif intent == "preserve":
                    action[robot, :4] *= .80
                else:
                    # Unload the approaching corner at most 0.5 mm per
                    # command, with an additional 165 mm lower bound.
                    if self.pos[i, 2] > self.tip[i, 2]-.164:
                        action[robot, 3] -= .006
            reason = "admitted" if applied else "low_confidence" if confidence < .60 else "gated"
        else:
            from . import chunk_data
            from .chunk_entry import blend
            kind = self.predictor.kind
            fresh = not self.queue
            if fresh:
                chunk = self.predictor.predict(*chunk_data.observation(obs, self.limbs, self.front))
                if chunk.shape != (10, 18) or not np.isfinite(chunk).all() or abs(chunk).max() > 1:
                    raise ValueError("Invalid wrist action sequence")
                self.queue.extend(chunk[:3])
            # Both networks receive the same short horizon and limits.
            protected = [True, True]
            protected[i] = False
            action = blend(base, self.queue.popleft(), self.order, protected, .25)
            applied = True
            reason = "admitted" if fresh else "queued"

        if applied:
            # No reversal of ascent or creation of one during recentering.
            lift = base[robot, 3]
            low = max(0., lift*.60) if lift > 0 and self.phase in RISE else lift-.014
            high = lift+.014 if lift > 0 else 0.
            target = obs["controller_target"][robot, 0]
            action[robot, 3] = np.clip(np.clip(action[robot, 3], low, high),
                                       -target/.077, (1.20-target)/.077)
            action = np.clip(action, -1., 1.)
        change = float(np.max(abs(action-base)))
        _log("WristCorrection", step=int(self.tick), phase=self.phase, kind=kind, called=fresh,
             applied=applied, used=change > 1e-6, change=round(change, 7), reason=reason,
             hand=NAMES[i], robot=int(robot), **details)
        return action


class MeasuredPolicy(WristPolicy):
    def __init__(self, *, variant="measured", model=None, predictor=None):
        _validate(variant, model, predictor)
        self.variant, self.model, self.predictor = variant, model, predictor
        super().__init__()

    def reset(self):
        if self.predictor is not None:
            self.predictor.reset()
        self.evidence = Evidence()
        super().reset()

    def __call__(self, obs):
        action = super().__call__(obs)
        if self.entry is None:
            self.evidence.observe(self.support)
        return action

    def entry_factory(self, *args):
        factory = MeasuredEntry
        if self.variant in ("bridge", "bridge-soft"):
            from .entry_stages import StagedEntry
            factory = StagedEntry
        entry = factory(*args, variant=self.variant, model=self.model, predictor=self.predictor)
        entry.evidence = self.evidence
        return entry
