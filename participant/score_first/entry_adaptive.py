"""Bounded changes to a single family of already-authorized bridge targets."""
import numpy as np

from .bridge_profiles import ADAPTIVE
from .entry_stages import StagedEntry
from .measured_entry import MeasuredPolicy, _log


class AdaptiveEntry(StagedEntry):
    """Keep the standard bridge approach, MLP, tests and stage transitions.

    The selected adjustment can replace a target before the original motion
    limits are applied. It cannot select a phase, initiate a draw or pass a
    wrist test. Positions are estimated in the wearer frame, in metres.
    """

    def __init__(self, hands, limbs, front, geo, *, variant, model=None):
        if variant not in ADAPTIVE:
            raise ValueError("Expected an adaptive bridge variant")
        family, self.tuning = ADAPTIVE[variant]
        self.adjust = {"left": self._left, "right": self._right,
                       "slip": self._slip, "elbow": self._elbow}[family]
        super().__init__(hands, limbs, front, geo, variant="bridge", model=model)
        # MeasuredEntry.profile indexes the existing fallback lift table.
        self.bridge_variant = variant

    def _move(self, phase, end, speed=.080, yaw=None, roll=None):
        target = self.adjust(phase, end, speed, yaw, roll)
        if target is None:
            return super()._move(phase, end, speed, yaw, roll)
        super()._move(phase, *target)
        if self.phase == phase:
            _log("WristVariant", profile=self.bridge_variant, step=int(self.tick), phase=phase,
                 goal_mm=((self.goal-self.tip)*1000).round(1).tolist(),
                 roll_deg=np.rad2deg(self.roll).round(1).tolist(),
                 yaw_deg=np.rad2deg(self.yaw).round(1).tolist(), speed=float(self.speed))

    def _left(self, phase, end, speed, yaw, roll):
        if (phase not in ("trajectory_under", "trajectory_pocket")
                or self.route != "LEFT" or self.active or self.protected
                or any(self.tested) or any(self.seen) or self.recovering
                or self.state[0] not in ("outside", "unknown")):
            return
        _, y, z = self.pos[0]-self.tip[0]
        if not (-.205 < z < -.080 and -.150 < y < .160):
            return
        dx, dy, dz, turn, rate, heading, gap = self.tuning
        # On a hidden hand halve the shift and do not go deeper.
        scale = 1. if self.state[0] == "outside" else .5
        shift = .001*scale*np.array([dx, dy, dz if scale == 1. else max(0, dz)])
        end = end+shift
        if gap:
            # Centre the gap change about the pair. Do not widen an
            # already stretched shirt beyond the normal 390 mm limit.
            trial = end.copy()
            trial[:, 0] += np.array([-1., 1.])*.0005*gap*scale
            if np.linalg.norm(trial[1]-trial[0]) <= max(.390, np.linalg.norm(end[1]-end[0])):
                end = trial
        if heading:
            yaw = np.rad2deg(self.heading) if yaw is None else np.array(yaw, float)
            yaw[0] += heading*scale
        roll = np.rad2deg(self.angles) if roll is None else np.array(roll, float)
        roll[0] = np.clip(roll[0]+turn*scale, -85., 85.)
        return end, min(speed, rate), yaw, roll

    def _right(self, phase, end, speed, yaw, roll):
        if (phase not in ("trajectory_spread", "trajectory_pocket", "trajectory_rise", "bridge_draw")
                or self.active != 1 or self.route != "RIGHT" or not self.tested[0]
                or self.tested[1] or not self.left_held or self.seen[1]
                or self.recovering or self.exposed[0]):
            return
        inset, ahead, turn, lateral = self.tuning
        x, y, z = self.pos[1]-self.tip[1]
        if phase == "bridge_draw":
            if self.state[1] not in ("tip", "rising") or self.lip is None or not -.145 <= y <= .060:
                return
            # The original lip-response test and span limit still apply.
            trial = self.pos+.85*(end-self.pos)
            trial[1, 0] += lateral*.001
            if (np.linalg.norm(trial[1]-trial[0]) <= .405
                    and np.linalg.norm(trial[1]-self.pos[1]) <= .014
                    and trial[1, 1]-self.tip[1, 1] >= -.145):
                return trial, speed, yaw, roll
            return
        if (not (.035 < x < .120 and -.060 < y < .085 and -.185 < z < .010)
                or self.state[1] not in ("outside", "unknown")):
            return
        # Change the spread landing, then halve the correction on ascent.
        end = end.copy()
        scale = .5 if phase == "trajectory_rise" else 1.
        if scale == 1.:
            end[1, 0] = min(end[1, 0], self.tip[1, 0]+.068)
        end[1, :2] += .001*scale*np.array([-inset, ahead])
        roll = np.rad2deg(self.angles) if roll is None else np.array(roll, float)
        roll[1] = np.clip(roll[1]+scale*turn, -75., -15.)
        return end, speed, yaw, roll

    def _slip(self, phase, end, speed, yaw, roll):
        if (phase not in ("trajectory_rise", "trajectory_draw", "bridge_view")
                or self.active != 1 or self.route != "RIGHT" or not self.tested[0]
                or self.tested[1] or self.seat is None or self.recovering or self.exposed[0]):
            return
        back, height, turns = self.tuning
        if phase == "bridge_view":
            if not self.left_held and 1 <= self.views <= 3:
                yaw = np.rad2deg(self.heading)
                yaw[0] += turns[self.views-1]
                return end, speed, yaw, roll
            return
        if (not self.left_held or self.state[0] != "wrist" or self.seen[1]
                or not -.120 < self.pos[1, 2]-self.tip[1, 2] < .060):
            return
        # Anchor the seated corner at the crest, before it becomes hidden.
        # HoldMotion will subsequently restrict seat release and total span.
        end = end.copy()
        limit = self.tip[0, 1]+min(-.105, self.seat[1]+.105)
        nominal = min(end[0, 1], limit)
        end[0, 1] = min(nominal, max(self.pos[0, 1]-.010, nominal-back*.001))
        end[0, 2] = self.pos[0, 2]+np.clip(end[0, 2]-self.pos[0, 2], -height*.001, height*.001)
        return end, speed, yaw, roll

    def _elbow(self, phase, end, speed, yaw, roll):
        if (phase not in ("forearm_draw", "sleeve_search") or not self.upper
                or not all(self.tested) or self.motion is None or not self.arm
                or self.stages.wrists is None or phase == "sleeve_search" and not self.stages.ready
                or any(not a["grip"] or a["rim"] is None or a["blue"] is None
                       or not np.isfinite([a["rim"], a["blue"]]).all() for a in self.arm)):
            return
        fraction, follow, cap, rate = self.tuning
        i = self.motion[0]
        trial = self.pos+fraction*(end-self.pos)
        trial[1-i] = self.pos[1-i]+follow*(end[1-i]-self.pos[1-i])
        edge = self.arm[i].get("flank")
        if phase == "forearm_draw" and edge is not None and np.isfinite(edge):
            trial[i, 0] -= np.clip(.10*edge, -.001*cap, .001*cap)
        if (np.linalg.norm(trial[1]-trial[0]) > max(.47, np.linalg.norm(self.pos[1]-self.pos[0]))
                or np.linalg.norm(trial[i]-self.pos[i]) > np.linalg.norm(end[i]-self.pos[i])):
            trial = self.pos+fraction*(end-self.pos)
        return trial, min(speed, rate), yaw, roll


class AdaptivePolicy(MeasuredPolicy):
    """Use the same MLP and evidence object during full and restored runs."""

    def __init__(self, *, variant, model):
        if variant not in ADAPTIVE or model is None:
            raise ValueError("Expected an adaptive bridge variant and wrist MLP")
        super().__init__(variant="bridge", model=model)
        self.variant = variant

    def entry_factory(self, *args):
        entry = AdaptiveEntry(*args, variant=self.variant, model=self.model)
        entry.evidence = self.evidence
        return entry
