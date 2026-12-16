"""Single-side cloth alignment during an observed forearm plateau.

A blue edge at a fist can belong to the body panel. We use it to aim a
short motion only. It cannot grant a wrist, an elbow, or a sleeve result.
"""
from collections import deque, namedtuple

import numpy as np

from .advance_entry import AdvanceEntry, AdvancePolicy, AdvancePractice
from .measured_entry import _log


VARIANTS = tuple(f"advance-{i:02d}" for i in range(14, 22))
# Each pair tries left (even) or right (odd) with the other jaw fixed.
# The first two fields select existing initial recovery and draw behaviours.
# The final two are minimum yellow and blue extensions beyond the wrist, mm.
Profile = namedtuple("Profile", "left right route rim blue")
_PROFILES = (
    Profile("advance-05", "advance-00", "centre", 55, 35),
    Profile("advance-06", "advance-01", "lift",   65, 40),
    Profile("advance-09", "advance-02", "unload", 60, 35),
    Profile("advance-03", "advance-04", "sweep",  45, 30),
)
# Along the forearm, toward wrist height, fraction of lateral error, mm cap.
_PATHS = {
    "centre": ( 5, 2, .55, 6),
    "lift":   ( 2, 8, .35, 4),
    "unload": (-3, 5, .60, 6),
    "sweep":  ( 7, 4, .80, 8),
}


def _settings(variant):
    if variant not in VARIANTS:
        raise ValueError("Unknown single-side control profile")
    pair, arm = divmod(VARIANTS.index(variant), 2)
    profile = _PROFILES[pair]
    return profile, arm, profile[arm]


class CuffEntry(AdvanceEntry):
    """Add an early alignment branch after the two fresh wrist tests."""

    def __init__(self, *args, variant, model, recheck=False):
        self.cuff_profile, self.target_arm, base = _settings(variant)
        super().__init__(*args, variant=base, model=model, recheck=recheck)
        self.bridge_variant = variant
        # Test the intended arm first. The inherited draw logic still
        # prioritizes a shallow opposite side when the target is at elbow.
        self.plan = self.plan._replace(first=self.target_arm, assist=0)

    def _clear_draw(self):
        super()._clear_draw()
        self.samples = deque(maxlen=13)
        self.drew_target = False
        self.last_cuff = self.rearm_blue = None

    def _read(self, obs):
        mm = super()._read(obs)
        if not self.upper:
            return mm
        # _read obtains fresh depths on each call, including during a
        # return or pivot. Never let a stale or missing view bridge a gap.
        flank = self.arm[self.target_arm]["flank"]
        if (not self._retained(mm) or flank is None or not np.isfinite(flank)
                or abs(flank) > .055):
            self.samples.clear()
            return mm
        if self.samples and self.samples[-1][0] != self.tick-1:
            self.samples.clear()
        self.samples.append((self.tick, mm.copy(), float(flank)*1000))
        return mm

    def _plateau(self, mm):
        """Require 0.6 s of measured support. A progressing blue panel wins."""
        i = self.target_arm
        if (len(self.samples) != self.samples.maxlen or self.samples[-1][0] != self.tick
                or not self._retained(mm) or self.exit_frames[i] >= 2 or self.cuff_tries >= 6
                or not self.stages.wrists or not (self.drew_target or self.stages.ready)):
            return None
        readings = np.array([m for _, m, _ in self.samples])
        margin = readings.min(axis=0)-self.wrist[:, None]*1000
        if (np.any(margin[i] < [self.cuff_profile.rim, self.cuff_profile.blue])
                or margin[1-i].min() < 12):
            return None
        edges = np.array([x for _, _, x in self.samples])
        flank = float(np.median(edges[-5:]))
        if np.ptp(edges) > 12 or abs(flank) < 2 or flank*edges[-1] <= 0:
            return None
        drift = np.median(readings[-4:], axis=0)-np.median(readings[:4], axis=0)
        # Never redirect a moving sleeve or try to catch a retreating hand
        # with the other jaw. A yellow-only advance is not blue progress.
        if drift.min() < -3 or drift[i, 1] >= 2.0 or drift[i, 0] > 10:
            return None
        if self.rearm_blue is not None:
            if mm[i, 1] < self.rearm_blue:
                return None
            self.rearm_blue = None
            self.cuff_stalls = 0
        return flank, drift[i]

    def _stroke_pair(self, mm, first=False):
        decision = None if first else self._plateau(mm)
        if decision is None:
            return super()._stroke_pair(mm, first)
        i = self.target_arm
        flank, drift = decision
        routes = tuple(_PATHS)
        route = routes[(routes.index(self.cuff_profile.route)+self.cuff_tries) % len(routes)]
        along, height, lateral, cap = _PATHS[route]
        axis = self.along[i]
        across = np.cross([0., 0., 1.], axis)
        across /= max(np.linalg.norm(across), 1e-7)
        wrist = self.tip[i]+self.wrist[i]*axis
        # Move toward the blue edge's centreline and toward wrist height.
        # Keep the other base stationary and both grip commands closed.
        delta = along*axis + np.clip(-flank*lateral, -cap, cap)*across
        delta[2] += np.clip((wrist[2]-self.pos[i, 2])*1000, -height, height)
        end = self.pos.copy()
        end[i] += delta*.001
        if np.linalg.norm(end[1]-end[0]) > .440:
            return super()._stroke_pair(mm)
        self._attempt(mm, end, i, "sleeve")
        self.samples.clear()
        self.last_cuff = route
        _log("CuffProbe", step=int(self.tick), arm=i, path=route,
             drift_mm=drift.round(1).tolist(), edge_mm=round(flank, 1),
             delta_mm=delta.round(1).tolist())

    def _response(self, mm):
        i, start, old, kind, flank = self.pending_draw
        if (kind == "draw" and i == self.target_arm and
                np.linalg.norm(self.pos[i]-start[i]) >= .002):
            self.drew_target = True
        if kind == "sleeve":
            current = self.arm[i]["flank"]
            if (current is None or not np.isfinite(current)
                    or abs(current-flank) > .015):
                return self._rollback("cuff_view_lost", mm-old)
            if (mm-old).min() < -3:
                return self._rollback("cuff_retreat", mm-old)
        # The existing response also requires actual jaw travel and a
        # centred edge or visible emergence. No outcome is inferred here.
        return super()._response(mm)

    def _rollback(self, reason, change=None):
        i, _, old, kind, _ = self.pending_draw
        if kind == "sleeve":
            self.samples.clear()
            # Two distinct unsuccessful approaches require new panel
            # progress before any more attempts at the same wrist.
            if self.cuff_stalls >= 1:
                self.rearm_blue = old[i, 1]+4
        return super()._rollback(reason, change)


class _CuffController:
    def __init__(self, *, model, variant):
        _, _, base = _settings(variant)
        super().__init__(model=model, variant=base)
        self.variant = variant

    def _new_entry(self, *args, recheck=False):
        entry = CuffEntry(*args, variant=self.variant, model=self.model, recheck=recheck)
        entry.evidence = self.evidence
        return entry


class CuffPolicy(_CuffController, AdvancePolicy):
    """Zero-start entry and single-side recovery from the public cameras."""


class CuffPractice(_CuffController, AdvancePractice):
    """Start from a restored grasp and rerun the two wrist tests."""
