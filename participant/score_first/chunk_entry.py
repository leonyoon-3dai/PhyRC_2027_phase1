"""Closed-loop, bounded use of predicted wrist action chunks in both policies."""
from collections import deque
import json

import numpy as np

from . import chunk_data
from .upper_entry import UpperEntry
from .offline_entry import _pocket
from .offline_policy import WristPolicy


def blend(command, predicted, order, tested, weight):
    """Constrain the two bases, joints and rolls in physical robot order."""
    action = np.asarray(command, dtype=np.float32).copy()
    learned = np.asarray(predicted, dtype=np.float32).reshape(2, 9)
    if not np.isfinite(learned).all() or np.max(abs(learned)) > 1:
        raise ValueError("Nonfinite or unbounded wrist prediction")
    # Clamp deviations separately for translation, angular speed and joints.
    limit = np.array([.110, .125, .080, .055, .027, .035, .05, .082])
    correction = np.clip(learned[:, :8]-action[:, :8], -limit, limit)
    for i, robot in enumerate(order):
        if not tested[i]:
            action[robot, :8] += correction[robot]*weight
    action[:, 8] = 1
    return np.clip(action, -1., 1.)


class ChunkEntry(UpperEntry):
    """Same motion limits, admission tests and horizon for both networks."""

    def __init__(self, hands, limbs, front, geo, predictor):
        self.predictor = predictor
        super().__init__(hands, limbs, front, geo)

    def reset(self):
        super().reset()
        self.key = None
        self.queue = deque()

    def step(self, obs, jaws, support):
        self.tick = support.step
        return super().step(obs, jaws, support)

    def _align(self, row):
        # On repeated misses, target the *centre* of the most open nearby
        # interval. An offset pocket can guide translation but never a lift.
        i = self.active
        ready, shift = _pocket(row)
        candidates = []
        for x, y, z, yy, zz, agreement in row["nearby20"]:
            gap = yy-y
            if (agreement and gap >= 50 and .5*gap+.866*(z-zz) > 0
                    and -190 < min(z, zz) and max(z, zz) <= 15):
                candidates.append((gap, x, y, z, yy, zz))
        first = not any(self.tested) and not self.recovering and i == 0
        if self.tries[i] >= 2 and first and not ready and self.adjusted < 4:
            if candidates:
                _, x, y, z, yy, zz = max(candidates)
                shift = np.array([-x, -(y+yy)/2, -55-(z+zz)/2])*.001
            if shift is not None:
                end = self.pos.copy()
                delta = np.clip(shift, [-.032, -.025, -.012], [.032, .025, .015])
                # Translate both edges together. Keep the jaw outside the
                # fingers, allowing the wider window to cross their axis.
                margin = self.tip[0, 0]-end[0, 0]
                delta[0] = margin-np.clip(margin-delta[0], .074, .189)
                delta[2] = np.clip(delta[2], self.tip[0, 2]-.157-end[0, 2],
                                   self.tip[0, 2]-.092-end[0, 2])
                if .012 <= np.linalg.norm(delta) <= .045:
                    self.adjusted += 1
                    self._move("align", end+delta, .058)
                    print("WristCentre "+json.dumps(dict(
                        step=int(self.tick), retry=self.tries[i],
                        delta_mm=(delta*1000).round(1).tolist())), flush=True)
                    return
        super()._align(row)

    def _act(self, obs):
        base = super()._act(obs)
        # Never let a stale prediction cross a test, contact, retry or hand switch.
        key = (self.phase, self.active, tuple(self.tries), tuple(self.tested), tuple(self.state))
        if self.key != key or self.age == 0:
            self.queue.clear()
            self.key = key
        if (self.phase not in ("open", "align", "lift", "capture", "follow")
                or self.limbs is None or self.tested[self.active]
                or self.state[self.active] == "wrist" or self.seen[self.active]
                or self.age >= min(24, self.timeout//2)):
            self.queue.clear()
            return base
        error = np.linalg.norm(self.goal-self.pos, axis=1).max()
        # Use pose control for long translations and the final settling correction.
        if error > .095 or error < .009 or self._arrived():
            self.queue.clear()
            return base
        fresh = not self.queue
        if fresh:
            images, state = chunk_data.observation(obs, self.limbs, self.front)
            chunk = self.predictor.predict(images, state)
            if chunk.shape != (10, 18) or not np.isfinite(chunk).all() or abs(chunk).max() > 1:
                raise ValueError("Invalid wrist action sequence")
            self.queue.extend(chunk[:3])
        weight = .68 if self.phase in ("align", "lift", "capture") else .43
        action = blend(base, self.queue.popleft(), self.order, self.tested, weight)
        if fresh:
            change = float(np.max(abs(action-base)))
            event = dict(step=int(self.tick), phase=self.phase, kind=self.predictor.kind,
                         used=change > 1e-6, change=round(change, 6), distance_mm=round(error*1000, 1))
            print("WristChunk "+json.dumps(event, separators=(",", ":")), flush=True)
        return action


class ChunkPolicy(WristPolicy):
    def __init__(self, predictor):
        self.predictor = predictor
        super().__init__()

    def reset(self):
        self.predictor.reset()
        super().reset()

    def entry_factory(self, *args):
        return ChunkEntry(*args, predictor=self.predictor)
