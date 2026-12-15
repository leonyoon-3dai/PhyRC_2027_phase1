"""R10. Prevent a moving jaw from passing the height gate on its way down."""
import numpy as np

from .tracked_entry import TrackedFeedEntry


class SettledFeedEntry(TrackedFeedEntry):
    """Use paired vertical measurements before leaving the low approach."""

    def _lower(self):
        super()._lower()
        self.stable_ticks = 0
        self.last_lift_idle = False

    def _act(self, obs):
        if self.phase != "feed_lower":
            return super()._act(obs)
        # A settled command can precede the actual end of the descent.
        # Defer the one-time calibration until BOTH jaws are quiet.
        still = np.all(np.abs(self.pos[:, 2]-self.last_height) < .001)
        if not still:
            # A quiet single actuator must not accumulate samples while
            # the opposite jaw is still moving.
            self.last_height.fill(np.nan)
        if not still or min(self.exposed) < 3 or any(self.contact):
            self.quiet.fill(0)
        action = super()._act(obs)
        self.last_lift_idle = bool(np.max(np.abs(action[:, 3])) < .001)
        if still and self.last_lift_idle and min(self.exposed) >= 3 and not any(self.contact):
            self.stable_ticks += 1
        else:
            self.stable_ticks = 0
        return action

    def _choose(self, rows):
        # FeedEntry calls this only after its normal contact, timeout,
        # 5 mm position and 145 mm clearance checks. Keep the same target
        # and timers while waiting. Never reset a stall by issuing a move.
        if (self.stable_ticks < 2 or not self.last_lift_idle
                or np.max(np.abs(self.pos[:, 2]-self.last_height)) >= .001):
            return
        super()._choose(rows)
