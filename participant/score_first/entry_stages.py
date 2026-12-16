"""Public-observation handoff from the paired entry controller to forearm draws.

The runner can capture evidence boundaries. The policy never sees slot contents,
the practice name, a checkpoint identifier or the evaluator.
"""
from collections import deque

import numpy as np

from . import transfer
from .entry_bridge import BridgeEntry
from .measured_entry import _log


def forearm_candidate(entry, obs):
    """Two-view hem and blue depth relative to each wrist, in millimetres."""
    jaws = (transfer.grasp_positions(obs, entry.geo)-entry.origin) @ entry.axes
    arms = entry._measure_arms(obs, jaws[np.argsort(jaws[:, 0])])
    if any(not a["grip"] or a["rim"] is None or a["blue"] is None for a in arms):
        return None
    mm = (np.array([[a["rim"], a["blue"]] for a in arms])-entry.wrist[:, None])*1000
    return mm if np.isfinite(mm).all() and mm.min() >= 5 else None


class StageEvidence:
    """Keep wrist proof separate from the later two-view elbow approach cue."""

    def __init__(self):
        self.pending = {}
        self.saved = set()
        self.wrists = None
        self._left = None
        self.candidates = deque(maxlen=3)
        self.history = deque(maxlen=4)
        self.ready = False

    def _first_left(self, entry, support):
        """A current left test plus eleven uninterrupted public observations."""
        test = support.tests.get("left")
        if (not support.closed or not support.current["left"] or not entry.tested[0]
                or entry.tested[1] or support.started is not None or set(support.tests) != {"left"}
                or test["jaw"] != "R1" or not 5 <= test["inward_mm"] <= 10
                or not 0 <= test["start"] < test["end"] <= support.step):
            self._left = None
            return
        if self._left is None or self._left[:2] != (test, support.step-1):
            since = support.step
        else:
            since = self._left[2]
        self._left = test.copy(), support.step, since
        if support.step-since == 10:
            self._save("left", dict(step=support.step, hold_intervals=10, tests={"left": test.copy()}))

    def _candidate(self, entry, support, obs):
        # A candidate is a training pose, never authorization to draw.
        step, tests = support.step, support.tests
        if not support.closed or set(tests) != {"left", "right"} or support.started is not None:
            self.candidates.clear()
            return
        first, second = sorted(tests.values(), key=lambda t: t["start"])
        if (first["end"] > second["start"] or first["jaw"] == second["jaw"]
                or any(not 5 <= t["inward_mm"] <= 10 for t in tests.values())):
            self.candidates.clear()
            return
        if self.candidates and self.candidates[-1][:2] != (step-1, tests):
            self.candidates.clear()
        current = {k: t.copy() for k, t in tests.items()}
        visible = support.current["left"] and support.current["right"]
        self.candidates.append((step, current, visible, forearm_candidate(entry, obs)))
        if len(self.candidates) < 3:
            return
        mm = [row[3] for row in self.candidates]
        if all(row[2] for row in self.candidates):
            cue, hold = "visible", 2
        elif all(m is not None for m in mm) and np.max(np.ptp(mm, axis=0)) <= 35:
            cue, hold = "forearm", 0
        else:
            return
        self._save("candidate", dict(step=step, tests=current, cue=cue, observations=3, hold_intervals=hold))

    def observe(self, entry, support, obs):
        step = support.step
        self.pending = {}
        if "left" not in self.saved and getattr(entry, "bridge_variant", "").startswith("bridge-twin"):
            self._first_left(entry, support)
        if "candidate" not in self.saved and getattr(entry, "bridge_variant", "").startswith("bridge-carry"):
            self._candidate(entry, support, obs)
        tests = support.tests
        if (not support.closed or set(tests) != {"left", "right"} or not all(entry.tested)
                or self.wrists and tests != self.wrists["tests"]):
            self.wrists = None
            self.ready = False
            self.history.clear()
            return
        if self.wrists is None:
            first, second = sorted(tests.values(), key=lambda t: t["start"])
            count = min(entry.evidence.streak[-1]-1, step-second["end"])
            if (count < 10 or not support.current["sustained"]
                    or first["end"] > second["start"] or first["jaw"] == second["jaw"]
                    or any(not 5 <= t["inward_mm"] <= 10 for t in tests.values())):
                return
            self.wrists = dict(step=step, hold_intervals=count, tests={k: t.copy() for k, t in tests.items()})
            self._save("wrists", self.wrists)
        start = support.started
        if start is None or start < self.wrists["step"] or not entry.upper:
            self.history.clear()
            self.ready = False
            return
        if step <= start or (step-start) % 4:
            return
        arms = entry._measure_arms(obs, entry.pos)
        if any(not a["grip"] or a["rim"] is None or a["blue"] is None for a in arms):
            self.history.clear()
            self.ready = False
            return
        current = (np.array([[a["rim"], a["blue"]] for a in arms])-entry.length[:, None])*1000
        if not np.isfinite(current).all() or (current < [-90., -130.]).any():
            self.history.clear()
            self.ready = False
            return
        self.history.append(current)
        # Four readings span 0.6 s. Reject rim jumps and loss of either edge.
        self.ready = len(self.history) == 4 and bool(np.max(np.ptp(self.history, axis=0)) <= 35.)
        if self.ready:
            self._save("elbows", dict(self.wrists, step=step, elbow_started=start, observations=4,
                                      hem_mm=current[:, 0].round(1).tolist(),
                                      blue_mm=current[:, 1].round(1).tolist()))

    def _save(self, kind, proof):
        if kind not in self.saved:
            self.pending[kind] = proof
            self.saved.add(kind)
            _log("WristStage", stage=kind, **proof)


class StagedEntry(BridgeEntry):
    """Use the existing measured arm responses, with shorter lagging-side draws."""

    def reset(self):
        super().reset()
        self.stages = StageEvidence()
        self.focus = None

    @property
    def checkpoints(self):
        return self.stages.pending

    def step(self, obs, jaws, support):
        action = super().step(obs, jaws, support)
        self.stages.observe(self, support, obs)
        if self.stages.wrists is None:
            self.focus = None
        return action

    def _draw(self):
        # UpperEntry calls this only after verified bilateral support. Recheck
        # both forearm bands after each stroke and unload on a stalled rim.
        if self.stages.wrists is None or any(
                not a["grip"] or a["rim"] is None or a["blue"] is None for a in self.arm):
            return self._inspect()
        deficits = self.length - np.array([a["rim"] for a in self.arm])
        if self.stages.ready and max(deficits) <= .090 and all(
                a["blue"] >= length-.130 for a, length in zip(self.arm, self.length)):
            return self._sleeve()
        # If one arm is already seated, keep it still. Avoid over-stretch
        # on an unresolved reading or moving both grippers against a fold.
        if max(deficits) < .025:
            return self._inspect()
        i = int(np.argmax(deficits)) if abs(deficits[0]-deficits[1]) > .020 else self.lead
        end = self.pos.copy()
        end[i] += .014*self.along[i]
        if deficits[1-i] > .090:
            end[1-i] += .003*self.along[1-i]
        self._stroke(i, end, "forearm_draw")

    def _stroke(self, i, end, phase):
        station = (self.pos[i]-self.tip[i]) @ self.along[i]
        if (station > min(self.length[i]+.035, self.arm[i]["rim"]+.120)
                or np.linalg.norm(end[0]-end[1]) > max(.47, np.linalg.norm(self.pos[0]-self.pos[1]))):
            return self._relieve(i)
        self.motion = i, self.pos[i].copy(), self.arm[i]["rim"]
        self.lead = 1-i
        self._move(phase, end, .032)

    def _sleeve(self):
        # A sustained two-view exterior cue can change the target but is
        # never credited as a score. Keep the other arm and both grips fixed.
        outside = [n >= 3 for n in self.exit_frames]
        if all(outside):
            return self._inspect()
        if self.focus is None:
            self.focus = min(range(2), key=lambda i: abs(self.arm[i]["flank"])
                             if self.arm[i]["flank"] is not None else np.inf)
        if outside[self.focus]:
            self.focus = 1-self.focus
        i = self.focus
        x = self.arm[i]["flank"]
        if x is None or not np.isfinite(x):
            return self._inspect()
        end = self.pos.copy()
        end[i, 0] += np.clip(-.20*x, -.006, .006)
        if abs(x) <= .035:
            end[i] += .006*self.along[i]
        self._stroke(i, end, "sleeve_search")
