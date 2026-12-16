"""S02. Re-seat a partially entered left fist before trying a different approach."""
import numpy as np

from . import policy, tip_sections, trajectory_refs, transfer
from .entry_twin import TwinEntry
from .measured_entry import _log
from .presentation_entry import PresentationPolicy
from .submission_entry import SubmissionPolicy, _EndOfSweep
from .trajectory_entry import opening_shift


# Translation across and along the wearer, change in opening width, opposite
# roll. Distances are mm. All rolls leave room inside the observed -65° stop.
_LINES = ((-8, -12, 9, -53), (10, 8, -10, -61), (-15, 4, 5, -44),
          (6, -15, 12, -58), (-4, 13, -6, -48), (14, -7, 4, -55))


def _lip(side):
    """A paired yellow section may steer a correction, never prove retention."""
    if not side:
        return None
    patches = [p for p in side["patches"] if p["overlap"] and p["x"][0] <= -5
               and p["x"][1] >= 5 and -35 <= p["yz"][0] <= 230]
    for top in patches:
        for low in patches:
            if top["yz"][1] >= 18 and low["yz"][1] <= -18 and low["yz"][0] >= 0:
                x = (sum(top["x"])+sum(low["x"]))/4
                return np.array([x, min(top["yz"][0], low["yz"][0]), side["wrist"]])
    return None


class RecoveryEntry(TwinEntry):
    """Change only the untested left entry after its demonstrated path fails."""

    def reset(self):
        super().reset()
        self.line = self.contact = self.left_lip = None
        self.retries = self.looks_left = 0
        self.last_failure = None
        self.partial_used = False

    def step(self, obs, jaws, support):
        sides = getattr(support.depth, "sides", None)
        self.left_lip = _lip(sides[1]) if sides and self.active == 0 else None
        return super().step(obs, jaws, support)

    def _eligible(self):
        return (self.active == 0 and "LEFT" in self.attempted and "RIGHT" not in self.attempted
                and not self.protected and not any(self.tested) and not self.recovering
                and not self.upper and self.stages.wrists is None)

    def _begin(self, name):
        self.line = None
        return super()._begin(name)

    def _lost(self, i):
        self.line = self.contact = None
        return super()._lost(i)

    def _retry(self):
        if not self._eligible():
            return super()._retry()
        self.line = None
        self.last_failure = (self.pos-self.tip)*1000
        self.looks_left = 0
        self._view_left()

    def _view_left(self):
        # A pivot about the measured jaw changes the view without dragging a
        # possible fingertip contact back out through the hem.
        yaw = np.rad2deg(self.heading)
        yaw[0] += (5, -9, 4)[self.looks_left % 3] * (-1 if self.retries % 2 else 1)
        self.looks_left += 1
        self._move("recovery_view", self.pos, .025, yaw)

    def _finish_path(self, reason):
        if self.line is None or not self._eligible():
            return super()._finish_path(reason)
        self._record(reason)
        self._retry()

    def _start_line(self, obs, jaws):
        # Rejoin the last low pivot once per fresh partial capture. A large
        # return from another posture would pull straight across the fist.
        close = (self.contact is not None and self.exposed[0] == 0 and self.tick-self.contact[0] <= 45
                 and np.linalg.norm(self.pos-self.contact[1], axis=1).max() <= .075)
        tail = close and not self.partial_used
        row = tip_sections.observe(obs, jaws, self.limbs, self.front)
        gap = opening_shift(row and row["left"])
        dx, dy, width, roll = _LINES[self.retries % len(_LINES)]
        correction = np.zeros(2)
        if gap is not None:
            correction = gap[:2]*1000
        elif self.left_lip is not None:
            centre, reach, wrist = self.left_lip
            correction = [-centre, -np.clip((wrist-reach)*.25, 0, 12)]
        # Use the measured last seat error as a small counter-bias. Crossing
        # the same fold again calls for a new line, even if the split is lost.
        failed = self.last_failure[0, :2]
        prior = np.array(trajectory_refs.LEFT[-1][1][:2], float)
        bias = np.clip(.25*(prior-failed), -6, 6)
        shift = np.clip(np.array([dx, dy])+correction+bias, -21, 21)
        self.retries += 1
        self.tries[0] += 1
        self.line = shift, width, roll
        self.partial_used = tail
        self.route = "LEFT" if tail else "OTHER_LEFT"
        # A still-visible partial insertion calls for the alternative low
        # seat, not a full sweep out toward the fingertips again.
        self.point = 18 if tail else len(trajectory_refs.OTHER_LEFT)-1 if close else 0
        self.attempted.add(self.route)
        self.offset.fill(0)
        self.contact = self.glimpse = None
        self.followed = self.adjusted = 0
        _log("WristRecovery", step=int(self.tick), attempt=self.retries, path=self.route,
             point=self.point, shift_mm=shift.round(1).tolist(), spread_mm=width, right_roll=roll,
             cue="split" if gap is not None else "lips" if self.left_lip is not None else "pose",
             previous_mm=self.last_failure.round(1).tolist())
        self._target()

    def _move(self, phase, end, speed=.080, yaw=None, roll=None):
        if self.line is not None and not self.active and phase.startswith("trajectory_"):
            shift, width, right_roll = self.line
            end = end.copy()
            end[:, :2] += .001*shift
            end[:, 0] += .0005*width*np.array([-1., 1.])
            # Raise the far lip slightly on a narrower line, lower on a wide
            # line. Preserve the approach's measured depth and span limits.
            end[1, 2] -= width*.0006
            span = np.linalg.norm(end[1]-end[0])
            if span > .44:
                end[1] = end[0]+(end[1]-end[0])*(.44/span)
            roll = (min(82., roll[0]), right_roll)
            speed = min(speed, .058 if self.route == "LEFT" else .079)
        return super()._move(phase, end, speed, yaw, roll)

    def _advance(self, obs, jaws, evidence):
        if self._eligible():
            if self.state[0] == "tip" and self.phase in ("trajectory_seat", "trajectory_pivot", "bridge_left"):
                self.contact = self.tick, self.pos.copy()
            if self.phase == "recheck" and self.contact is not None and not any(self.seen):
                if self.age < 2:
                    return
                return self._retry()
            if self.phase == "recovery_view":
                if self.seen[0] >= 2:
                    return self._probe(True)
                if self.seen[1] >= 2:
                    self.recovering = True
                    return self._transfer(0)
                if self.age < 7 or any(self.seen):
                    return
                if self.state[0] == "unknown" and self.left_lip is None and self.looks_left < 3:
                    return self._view_left()
                return self._start_line(obs, jaws)
        elif self.phase == "recovery_view":
            return self._move("recheck", self.pos)
        return super()._advance(obs, jaws, evidence)

    def _act(self, obs):
        action = super()._act(obs)
        if self.phase == "recovery_view":
            action[self.order[1], :8] = 0.
            action[self.order[0], 3:8] = 0.
        return action


class RecoveryPolicy(SubmissionPolicy):
    """Use the S01 presentation and start recovery-capable entry on the same boundary."""

    def _new_entry(self, *args):
        entry = RecoveryEntry(*args, variant=self.variant, model=self.model)
        entry.evidence = self.evidence
        return entry

    def entry_factory(self, *args):
        if self.turn is not None and self.turn.flip and self.turn.remaining:
            return super().entry_factory(*args)
        return self._new_entry(*args)

    def _turn_or_enter(self, obs):
        try:
            return PresentationPolicy._turn_or_enter(self, obs)
        except _EndOfSweep:
            self.entry = self._new_entry(self.approach.hands, self.limbs, self.turn.front, policy)
            return self.entry.step(obs, transfer.grasp_positions(obs, policy), self.support)
