"""R09. Estimate the repeatable vertical offset during a low, unloaded approach."""
import numpy as np

from .feed_entry import FeedEntry


class TrackedFeedEntry(FeedEntry):
    """Keep the original measured arrival, visibility and stall conditions."""

    def reset(self):
        super().reset()
        self.trim = np.zeros(2)
        self.last_height = np.full(2, np.nan)
        self.quiet = np.zeros(2, dtype=int)

    def _lower(self):
        super()._lower()
        self.quiet.fill(0)
        self.last_height.fill(np.nan)

    def _act(self, obs):
        action = super()._act(obs)
        if (self.phase not in ("feed_lower", "feed_yield", "feed_stage", "feed_ease",
                               "feed_slide", "feed_brake", "feed_lift", "feed_draw")
                or self.fixed_right or self.prior or any(self.tested)):
            return action
        # Learn only with both fists exposed. Do not integrate against an
        # obstruction. The observed offset must persist after the nominal
        # lift command has settled, close to the intended low waypoint.
        if self.phase == "feed_lower":
            z = self.pos[:, 2]
            error = self.goal[:, 2]-z
            quiet = ((np.abs(action[self.order, 3]) < .001)
                     & (np.abs(z-self.last_height) < .001)
                     & (np.abs(error) <= .012) & (np.abs(error) >= .004)
                     & (z <= self.tip[:, 2]-.145) & (self.trim == 0))
            if (min(self.exposed) < 3 or any(self.contact)
                    or np.abs(action[:, 3]).max() >= .001):
                quiet[:] = False
            self.quiet = np.where(quiet, self.quiet+1, 0)
            self.last_height[:] = z
            take = self.quiet == 2
            if take.any():
                self.trim[take] = np.clip(error[take], -.010, .010)
                self._log("height_trim")
        # Apply a bias to the actuator setpoint only. Arrival is still based
        # on the physical jaw positions and the original geometric goal.
        for i, robot in enumerate(self.order):
            if self.trim[i] == 0:
                continue
            height = self.goal[i, 2]+self.origin[2]-obs["base_pose_world"][robot, 2]
            target = obs["controller_target"][robot]
            corrected = np.zeros(9)
            self.geo.joints(corrected, target, height+self.trim[i], reach=.48,
                            pitch=.22, speed=self.speed/1.54)
            action[robot, 3] = corrected[3]
        return action
