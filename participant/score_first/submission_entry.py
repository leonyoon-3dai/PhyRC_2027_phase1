"""S01. Use the synchronized presentation and start the wrist policy on live RGB-D."""
from . import policy, transfer
from .entry_twin import TwinEntry, TwinPolicy
from .presentation_entry import PresentationPolicy


class _EndOfSweep(Exception):
    """Leave the presentation before it can issue its own first wrist command."""


class _Sweep(TwinEntry):
    """If the synchronized approach aborts, retain normal R70 recovery."""

    def _begin(self, name):
        # PresentationEntry advances the last segment only when both tools
        # have reached their target. Transfer this observation, not the next.
        if self.phase == "presentation":
            raise _EndOfSweep
        super()._begin(name)


class SubmissionPolicy(TwinPolicy, PresentationPolicy):
    """Use R12's turn override and R70's unmodified wrist and forearm controller."""

    def __init__(self, *, model):
        super().__init__(variant="bridge-twin1", model=model)

    def entry_factory(self, *args):
        # PresentationPolicy checks the live jaw offsets before arming its
        # sweep. If rotation is unnecessary or the window was missed, the
        # ordinary end of present_hem goes straight to the wrist controller.
        if self.turn is not None and self.turn.flip and self.turn.remaining:
            entry = _Sweep(*args, variant=self.variant, model=self.model)
            entry.evidence = self.evidence
            return entry
        return super().entry_factory(*args)

    def _turn_or_enter(self, obs):
        try:
            return super()._turn_or_enter(obs)
        except _EndOfSweep:
            # Retain this episode's public hand calibration and camera order.
            # No wrist test, MLP history or motion state comes from the sweep.
            self.entry = super().entry_factory(self.approach.hands, self.limbs, self.turn.front, policy)
            return self.entry.step(obs, transfer.grasp_positions(obs, policy), self.support)
