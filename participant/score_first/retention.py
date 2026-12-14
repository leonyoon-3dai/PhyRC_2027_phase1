"""Public evidence for the operator's first elbow decision, never action generation."""
import numpy as np

from participant.score_first import guide, hands, policy
from participant.score_first.forearm_live import ForearmLive


class Retention:
    """Track each deliberate test across decisions and require post-test continuity."""
    def __init__(self):
        self.depth = ForearmLive()
        self.axis = self.lead = self.started = None
        self.tests = {}
        self.pending = {}
        self.xy = None
        self.step = -1

    def observe(self, obs, step):
        if step != self.step+1:
            raise ValueError("Missing public observation between decisions")
        self.step = step
        self.current = self.depth.update(obs, step)
        if self.axis is None and step < 12:
            pair = hands.estimate_hands(obs)
            if pair is not None:
                axis = np.cross(np.cross(pair[1]-pair[0], guide.UP), guide.UP)
                if np.linalg.norm(axis) > .01:
                    self.axis = axis/np.linalg.norm(axis)
        self.closed = bool(np.all(obs["gripper_close_command"]))
        if not self.closed:
            self._clear()
        if self.axis is not None:
            jaws = [policy.world(p[:3].astype(float), b.astype(float))
                    for p, b in zip(obs["grasp_pose_base"], obs["base_pose_world"])]
            self.xy = np.asarray(jaws) @ self.axis * 1000

    def _clear(self):
        self.tests.clear()
        self.pending.clear()
        self.started = None

    def report(self):
        motion = {}
        if self.xy is not None and self.closed:
            for hand, (start, jaw, x) in list(self.pending.items()):
                dx = (self.xy[jaw]-x)*(1 if hand == "right" else -1)
                motion[hand] = round(float(dx), 2)
                if 5 <= dx <= 10:
                    self.tests[hand] = dict(start=start, end=self.step, jaw=f"R{jaw}", inward_mm=motion[hand])
                    del self.pending[hand]
        last = max((t["end"] for t in self.tests.values()), default=self.step)
        ready = (len(self.tests) == 2 and self.current["sustained"] and self.step-last >= 10)
        return dict(self.current, tests=self.tests.copy(), testing_mm=motion, elbow_started=self.started,
                    elbow_allowed=bool(ready or self.started is not None))

    def command(self, choice, evidence):
        # The reported lead hand sets the order. Positive W x points to wearer right.
        lead = choice["lead"]
        if lead != self.lead or lead == "undecided":
            self._clear()
            self.lead = lead
        if lead == "undecided" or not self.closed or self.xy is None:
            if choice["stage"] == "elbow":
                raise ValueError("Missing wrist support")
            return
        other = "right" if lead == "left" else "left"
        for hand, key in ((lead, "first_hand"), (other, "second_hand")):
            state = choice[key]
            if state in ("outside", "tip", "slipped"):
                self.tests.pop(hand, None)
                self.started = None
                if hand == lead:
                    self._clear()
            testing = state == "testing" or (state == "wrist" and choice["stage"] == "retain")
            if not testing:
                self.pending.pop(hand, None)
            elif hand not in self.pending and (hand == lead or lead in self.tests):
                # For the left hand test move the rightmost jaw inward, and vice versa.
                jaw = int(np.argmax(self.xy) if hand == "left" else np.argmin(self.xy))
                self.pending[hand] = (self.step, jaw, self.xy[jaw])
        if choice["stage"] == "elbow":
            if not evidence["elbow_allowed"] or len(self.tests) != 2:
                raise ValueError("Elbow advance without confirmed support")
            if self.started is None:
                self.started = self.step
