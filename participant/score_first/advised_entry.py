"""Optional wrist intent advice confined to alignment and short follow motions.

Entry retains all grip, slip, retention test and elbow decisions. In particular,
neither confidence nor predicted intent can establish fingertip passage.
"""
import json

import numpy as np

from . import wrist_mlp as mlp
from .offline_entry import Entry, NAMES, _pocket


class AdvisedEntry(Entry):
    def __init__(self, hands, limbs, front, geo, model):
        self.model = model
        super().__init__(hands, limbs, front, geo)

    def reset(self):
        super().reset()
        self.history = None if self.limbs is None else mlp.History(self.limbs, self.front)
        self.features = None
        self.counts = dict.fromkeys(("decisions", "applied", "gated", "low_confidence",
                                     "no_history", *mlp.INTENTS), 0)

    def step(self, obs, jaws, support):
        self.tick = support.step
        self.features = None
        if self.history is not None and self.phase not in ("verify", "elbow", "hold"):
            self.features = self.history.update(obs)
        return super().step(obs, jaws, support)

    def _advice(self, decision, allowed):
        """A rejected prediction receives the exact ordinary Entry behavior."""
        self.counts["decisions"] += 1
        prediction = confidence = intent = None
        reason = "no_history"
        if self.features is not None and self.features[-1]:
            _, p = mlp._forward(self.features, self.model.params)
            prediction = mlp.INTENTS[int(p.argmax())]
            confidence = round(float(p.max()), 4)
            intent = self.model.suggest(self.features, allowed=allowed)
            if intent is not None:
                reason = "applied"
                self.counts[intent] += 1
            else:
                reason = "low_confidence" if p.max() < .60 else "gated"
        self.counts[reason] += 1
        event = dict(step=self.tick, hand=NAMES[self.active], decision=decision,
                     predicted=prediction, confidence=confidence, allowed=sorted(allowed),
                     applied=intent, reason=reason, counts=self.counts)
        print("WristPrior "+json.dumps(event, separators=(",", ":")), flush=True)
        return intent

    def _align(self, row):
        i = self.active
        ready, shift = _pocket(row)
        margin = (2*i-1)*(self.pos[i, 0]-self.tip[i, 0])
        below = self.tip[i, 2]-self.pos[i, 2]
        allowed = set()
        if (self._arrived() and .070 <= margin <= .155 and .088 <= below <= .17
                and self.state[i] in ("unknown", "outside")):
            if ready:
                allowed.add("lift")
            elif self.adjusted >= 2:
                allowed.add("recover")
            if self.adjusted < 3 and (not ready or abs(shift[1]) > .015):
                allowed.add("align")
            if self.tested[1-i] and self.state[1-i] == "wrist" and (ready or self.adjusted < 3):
                allowed.add("preserve")
        intent = self._advice("align", allowed)
        if intent is None:
            return super()._align(row)

        end = self.pos.copy()
        if intent == "recover":
            # An unresolved split after multiple corrections permits an
            # early unload. The normal retry still chooses the new geometry.
            end[i, 1] += .022
            end[i, 2] -= .012
            self._move("unload", end, .045)
        elif ready and intent in ("lift", "preserve"):
            # Aim the visible far lip just past the tip. With the other wrist
            # seated, preserve can favor a shorter, slower first lift.
            band = row["at_tip20"] or row["nearest_40_80"]
            far_z = band["lips_minus_tip_W"][1][2]
            end[i, 2] += .031 if intent == "preserve" else np.clip(.010-far_z/1000, .030, .047)
            self._move("lift", end, .045)
        else:
            # Recenter both low corners. Preserve keeps the supported corner
            # fixed and limits the increase in lateral tension.
            self.adjusted += 1
            if shift is None:
                delta = np.array([0., .018 if self.adjusted % 2 else -.023, -.010])
            else:
                limits = np.array([.016, .018, .009])
                delta = np.clip(shift, -limits, limits)
            if intent == "preserve":
                delta[0] = np.clip(delta[0], -.006, .006)
            new_margin = margin+(2*i-1)*delta[0]
            delta[0] += (2*i-1)*(np.clip(new_margin, .074, .150)-new_margin)
            delta[2] = np.clip(delta[2], below-.16, below-.092)
            end[i] += delta
            if shift is not None and intent == "align":
                end[1-i] += delta
            self._move("align", end, .045)

    def _follow(self):
        # The baseline must have observed fingertip passage before advice
        # can shorten a draw. Diagnostic and formal probes stay untouched.
        allowed = self.phase != "diagnose" and self.state[self.active] == "tip"
        super()._follow()
        if allowed and self._advice("follow", {"preserve"}) == "preserve":
            delta = self.goal-self.pos
            if np.linalg.norm(delta[self.active]) > .030:
                delta *= .75
            self._move("follow", self.pos+delta, .046)
