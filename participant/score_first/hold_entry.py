"""R13 motions shared by the public policy and unscored pre-entry practice."""
import numpy as np


class HoldMotion:
    """Keep the first corner back as the second crosses under the opposite fist.

    The wearer frame points forward (+y) and up (+z). The first corner still
    has to slide sideways with the second or the span would close the pocket.
    All distances are metres. A bounded target never authorizes a support test.
    """
    variant = "retain"

    def reset(self):
        super().reset()
        self.seat = None

    def _lost(self, i):
        if i == 0:
            self.seat = None
        super()._lost(i)

    def _transfer(self, i):
        if i and self.tested[0] and self.seat is None:
            self.seat = (self.pos[0]-self.tip[0]).copy()
        super()._transfer(i)

    def _move(self, phase, end, speed=.080, yaw=None, roll=None):
        if self.variant in ("retain", "retain-low"):
            if not self.active and not self.protected and phase in (
                    "trajectory_under", "trajectory_pocket"):
                end = end.copy()
                end[:, 2] -= .015
            elif (self.active == 1 and self.tested[0] and not self.tested[1]
                  and self.seat is not None and (phase.startswith("trajectory_") or phase in (
                      "lower", "cross", "align", "lift", "capture", "follow", "unload", "recheck"))):
                end = end.copy()
                # In practice 2 the supporting corner moved from -118 to -35 mm
                # during spread. Limit that release while allowing lateral travel.
                limit = min(-.105, self.seat[1]+.105)
                end[0, 1] = min(end[0, 1], self.tip[0, 1]+limit)
                if phase in ("trajectory_spread", "trajectory_pocket"):
                    # The third spread target stalled 22 mm outside the tracked
                    # position. Bring it in under load, before lifting the lip.
                    end[1, 0] = min(end[1, 0], self.tip[1, 0]+.068)
                    if self.variant == "retain-low":
                        end[1, 2] -= .012
                # Avoid stretching the fabric when the rear corner stays back.
                length = np.linalg.norm(end[1]-end[0])
                if length > .390:
                    end[1] = end[0]+(end[1]-end[0])*(.390/length)
        super()._move(phase, end, speed, yaw, roll)
