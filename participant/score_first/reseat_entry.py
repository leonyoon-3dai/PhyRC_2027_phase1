"""Recover a sagging lower lip and test the actual grip under an axial load.

The same public measurements and motion limits apply on approach and after a
restore. Neither a short arm command nor a single camera can confirm support.
"""
from collections import namedtuple

import numpy as np

from .cuff_entry import CuffEntry, CuffPolicy, CuffPractice
from .measured_entry import _log


VARIANTS = tuple(f"advance-{n:02d}" for n in range(22, 26))
_Profile = namedtuple("_Profile", "base lift centre reach speed low_first")
# Lift and centring are capped offsets (mm), reach is the maximum change of
# arm target during a loaded test (mm), and speed the maximum base rate (mm/s).
_PROFILES = (
    _Profile("advance-14", 6, 5, 12, 28, False),
    _Profile("advance-15", 8, 4, 15, 26, False),
    _Profile("advance-18", 6, 3, 15, 32, True),
    _Profile("advance-19", 8, 6, 12, 30, True),
)
_NAMES = ("left", "right")


def _settings(variant):
    if variant not in VARIANTS:
        raise ValueError("Unknown wrist reseating profile")
    return _PROFILES[VARIANTS.index(variant)]


def _lip(side):
    """Return a steering cue in mm. A partial lower lip is useful only for aiming."""
    if not side:
        return None
    patches = []
    for p in side["patches"]:
        y, z = p["yz"]
        lo, hi = p["x"]
        if (max(70, side["wrist"]) <= y <= 300 and -145 <= z <= -18 and hi-lo >= 6
                and any(len(v) >= 5 and v[4] >= 6 for v in p["cameras"].values())):
            patches.append((hi-lo, .5*(hi+lo), z, bool(p["overlap"])))
    return max(patches, default=None)


class ReseatEntry(CuffEntry):
    """Preserve the leading grip and recover the observed lower edge before drawing."""

    def __init__(self, *args, variant, model, recheck=False):
        self.fit = _settings(variant)
        super().__init__(*args, variant=self.fit.base, model=model, recheck=recheck)
        self.bridge_variant = variant

    def reset(self):
        super().reset()
        self.load = self.adjustment = self.envelope = None
        self.realign = self.probe_failures = 0
        self.lips = (None, None)
        self.reach_origin = None

    def step(self, obs, jaws, support):
        sides = getattr(support.depth, "sides", None)
        self.lips = tuple(_lip(s) for s in sides[::-1]) if sides else (None, None)
        return super().step(obs, jaws, support)

    def _probe(self, formal):
        if formal:
            self.load = None
            self.probe_start = self.pos.copy()
        return super()._probe(formal)

    def _act(self, obs):
        action = super()._act(obs)
        if self.phase == "test_return" and self.load is not None:
            # Unwind this trial's arm compensation before trying a different line.
            j = self.order[1-self.active]
            action[j, 4] = np.clip(self.load[0]-obs["controller_target"][j, 1], -.0016, .0016)/.0605
            return action
        if self.phase != "test" or self.probe_start is None:
            return action
        i = 1-self.active
        j = self.order[i]
        target = float(obs["controller_target"][j, 1])
        grip = float(obs["grasp_pose_base"][j, 0])
        # Total telescoping extension, independent of base odometry. The public
        # grasp is also measured so compliant joints cannot simulate a pass.
        joints = obs.get("joint_position")
        arm = float(np.sum(joints[j, 4:8])) if joints is not None else grip
        if self.age == 0 or self.load is None:
            self.load = target, grip, arm
            if self.reach_origin is None:
                self.reach_origin = obs["controller_target"][:, 1].copy()
        initial, start, extension = self.load
        inward = 2*self.active-1
        travel = inward*(self.pos[i, 0]-self.probe_start[i, 0])
        if self.age < 3 or travel >= .0048:
            return action
        projection = inward*np.cos(self.heading[i])
        # The same base command can shorten the loaded telescoping arm instead
        # of moving its end. Increase reach in small increments only on a lag.
        loss = max(0., projection*(start-grip), projection*(extension-arm))
        delay = min(.0065, .00080*self.age)-travel
        if delay <= .0006 and loss < .0015:
            return action
        need = min(.0070-travel, .007)
        if abs(projection) > .55 and need > 0:
            delta = np.sign(projection)*min(self.fit.reach*.001, .8*loss+.75*need)
            center = float(self.reach_origin[j])
            goal = np.clip(initial+delta, max(0.,center-.017), min(.52,center+.017))
            action[j, 4] = np.clip(goal-target, -.0016, .0016)/.0605
        # At most 1.6 mm per tick. Reduce the base rate as the observed jaw
        # approaches the 5 mm threshold; the next observation decides credit.
        speed = min(self.fit.speed*.001, max(0., .006-travel)*7)
        action[j, :2] = speed/.616*inward*np.array([np.cos(self.heading[i]), -np.sin(self.heading[i])])
        if self.age in (4, 12, 20):
            _log("GripLoad", step=int(self.tick), hand=_NAMES[self.active], jaw=int(j),
                 travel_mm=round(float(travel*1000), 2), compression_mm=round(float(loss*1000), 2))
        return action

    def _adjust(self, obs, evidence):
        mm = self._read(obs)
        if mm is None:
            self.reason = "check_cloth"
            return self._pivot(int(evidence["left"]))
        if self.envelope is None:
            self.envelope = self.pos.copy()
        # In both recorded poses the far right lower lip can hide behind the
        # fist while the supported side is still visible. Use its actual offset.
        i = 1 if not evidence["right"] and self.lips[1] else int(evidence["left"])
        lip = self.lips[i]
        # After two changes of view a completely hidden lower edge may
        # still be lifted if both fresh colour depths extend past the wrists.
        # This never changes the strict two-view window used for credit.
        if lip is None and not self.probe_failures and (self.check_views < 2 or not self._retained(mm)):
            self.reason = "find_lower_edge"
            return self._pivot(i)
        mode = (self.realign + int(self.fit.low_first)) % 4
        self.realign += 1
        j = int(np.argmin(self.pos[:, 2])) if mode == 1 else i
        if mode == 3:
            self.reason = "change_view"
            return self._pivot(i)
        end = self.pos.copy()
        dx = 0 if lip is None else np.clip(-.4*lip[1], -self.fit.centre, self.fit.centre)
        if mode == 0:
            end[j] += np.array([dx, .0, self.fit.lift])*.001
        elif mode == 1:
            # Lift the low corner without widening the span or relaxing a grip.
            end[j, 2] += self.fit.lift*.001
            end[j, 0] += (1-2*j)*.002
        else:
            end[j] += self.along[j]*.004
            end[j, 0] += .0005*dx
            end[j, 2] += .003
        # Vary the line after a fruitless cycle, always relative to the original jaw pair.
        if self.realign > 4:
            end[j, 1] += (1 if (self.realign-1)//4 % 2 else -1)*.003
        if (np.linalg.norm(end[1]-end[0]) > .44 or
                np.linalg.norm(end[j]-self.envelope[j]) > .022):
            self.reason = "return_to_observed_grips"
            end[j] = self.envelope[j]
        else:
            self.reason = ("lift_and_center", "lift_low_edge", "thread_lower_edge")[mode]
        self.adjustment = i, j, self.pos.copy(), mm.copy(), lip
        self.moving = (j,)
        self.check_views = 0
        _log("GripReseat", step=int(self.tick), jaw=int(self.order[j]), reason=self.reason,
             lip=lip, delta_mm=((end[j]-self.pos[j])*1000).round(2).tolist())
        self._move("align_lower", end, .026)

    def _recheck(self, obs, evidence):
        if self.phase == "align_lower":
            i, j, start, before, old = self.adjustment
            mm = self._read(obs)
            if mm is None or (mm-before).min() < -6 or any(v >= 3 for v in self.exposed):
                self.obstructions += 1
                self.reason = "edge_retreat"
                return self._move("undo_lower", start, .022)
            if evidence[_NAMES[i]] and self.seen[i] >= 2 and self.age >= 4:
                self.reason = "fresh_wrist"
                return self._stop("recheck_hands")
            if self.age < 14 and np.linalg.norm(self.goal[j]-self.pos[j]) > .001:
                return
            lip = self.lips[i]
            improved = lip and (not old or lip[0] >= old[0]+3 or abs(lip[1])+3 < abs(old[1])
                                or lip[2] >= old[2]+4 or lip[3] and not old[3])
            if not improved:
                self.obstructions += 1
                self.reason = "no_edge_response"
                return self._move("undo_lower", start, .023)
            return self._stop("recheck_hands")
        if self.phase == "undo_lower":
            if self.age < 13 and np.linalg.norm(self.goal-self.pos, axis=1).max() > .001:
                return
            return self._stop("recheck_hands")
        if self.phase == "test":
            name = _NAMES[self.active]
            if name in evidence["tests"]:
                self.probe_failures = 0
            elif self.age >= 18:
                move = evidence["testing_mm"].get(name, 0)
                if self.age < 28 and -.8 < move < 5 and evidence[name]:
                    return
                self.probe_failures += 1
        if self.phase == "test_return" and self.probe_failures:
            if self.age < 12:
                return
            self.load = None
            self._stop("recheck_hands")
            return self._adjust(obs, evidence)
        if self.phase in ("recheck_hands", "advance_view") and self.age >= 6:
            if not evidence["left"] or evidence["tests"].get("left") and not evidence["right"]:
                return self._adjust(obs, evidence)
        return super()._recheck(obs, evidence)

    def _advance(self, obs, jaws, evidence):
        # A full approach can reach the same stalled pose. Keep normal entry
        # until the second hand is observed and both can be checked together.
        if (not self.upper and not self.retesting and self.phase == "test"
                and evidence["left"] and evidence["right"] and self.age >= 5):
            self.retesting = True
            self.moving = (1-self.active,)
            self.home_heading = np.rad2deg(self.heading)
        return super()._advance(obs, jaws, evidence)


class _ReseatController:
    def __init__(self, *, model, variant):
        super().__init__(model=model, variant=_settings(variant).base)
        self.variant = variant

    def _new_entry(self, *args, recheck=False):
        entry = ReseatEntry(*args, variant=self.variant, model=self.model, recheck=recheck)
        entry.evidence = self.evidence
        return entry


class ReseatPolicy(_ReseatController, CuffPolicy):
    """Fresh 0 s approach with closed-loop test travel under load."""


class ReseatPractice(_ReseatController, CuffPractice):
    """Rerun the same probe on fresh measurements after restoring a slot."""
