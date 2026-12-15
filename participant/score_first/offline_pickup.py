"""V3 simultaneous pickup and transport to the aisle, with passive V-neck sensing."""

from . import hands, hem, policy, transfer


class Approach(transfer.Transfer):
    """Return the V3 action through carry, then None on the first turn observation.

    The caller must pass that same observation to the turn controller. A failed
    route estimate or a hold during transport is not a completed carry.
    """

    def __init__(self):
        # The default transfer retains V3's simultaneous grip, 70-tick support
        # check and lift/clear/carry gains. A neckline callback on Pickup would
        # change both the grip order and the height of the first test lift.
        super().__init__(policy, hands.estimate_hands, entry="both")

    @property
    def axes(self):
        return self.pickup.axes

    @property
    def neck_up(self):
        return self.pickup.neck_up

    def __call__(self, obs):
        if self.route and self.route[self.index][0] == "present":
            return None

        action = super().__call__(obs)
        pickup = self.pickup
        if pickup.phase == "scan":
            # A failed refinement may send us back to find another table.
            pickup.neck_up = None
        elif (self.neck_up is None and pickup.phase in ("approach", "refine")
              and not pickup.held.any()):
            # The scan can resolve the hem at tick one. Use the same frame and
            # selected table for both head views. Retry ambiguous views while
            # the shirt is flat without delaying or changing any V3 action.
            views = {hem.neckline(obs, i, self.axes, pickup.goals,
                                  self.geo.colors, self.geo.cloud) for i in range(2)}
            views.discard(None)
            if len(views) == 1:
                pickup.neck_up = views.pop()
        return action
