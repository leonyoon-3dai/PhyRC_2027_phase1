"""One-sided search for a sleeve in a verified wrist exercise only."""
import numpy as np

from .cuff_window import CuffWindow
from .wrist_recheck import supported_start
from .operator_progress import Dressing


BRIEF = (
    "Alternate small advances and ease the opposite corner when the hem stalls. "
    "Exception to waiting for both elbows: when dressing.cuff_search.target is left or right "
    "and sleeve is allowed, look for that wearer's own BLUE sleeve opening first. "
    "The measured plateau is a search cue only. It proves neither elbow passage nor an exit. "
    "Use actual geometry, never elapsed time. Protect both seated arms and keep both jaws closed. "
    "Ease the opposite corner, bring the near sleeve opening to the fixed fist with a small lateral "
    "or roll adjustment and inspect the response before drawing toward the elbow. "
    "After two unproductive probes change view or ease the fold. Do not repeat blind pulls. "
    "Report the elbow honestly, even if short. Require the fingertips AND wrist outside that "
    "distinct sleeve in two views and check that fabric continues along the arm. A hand visible "
    "through the yellow hem is a slip. A fold, neck opening or hidden hand is not a cuff exit. "
    "Use review if unclear and recover immediately on loss. Protect a confirmed first exit while "
    "working on the other side. Follow the normal shoulder and later permissions."
)


def guard_entry(choice, evidence):
    """Validate all dispatched segments before the dressing tracker starts."""
    if any(np.float32(row[8]) < -.5 for seg in choice["segments"] for row in seg["action"]):
        raise ValueError("Opening a grip during a cuff recheck or recovery")
    if choice["stage"] == "elbow" and not (
            choice["first_hand"] == choice["second_hand"] == "retained" and supported_start(evidence)):
        raise ValueError("Require renewed two-sided wrist tests and retention")


class CuffDressing(Dressing):
    """Only widen search eligibility. All later permissions stay with Dressing."""

    def __init__(self, reference):
        super().__init__()
        self.window = CuffWindow(reference)
        self.target = None
        self.last_probe = None

    def observe(self, obs, step):
        if not super().observe(obs, step):
            return False
        self.window.observe(obs, step)
        side = self.window.report()["side"]
        self.target = (side if side in ("left", "right") and side+"_exit" not in self.confirmed
                       and not self._both("_elbow") and self.transfer is None else None)
        return True

    def allowed(self):
        stages = super().allowed()
        if self.target and "sleeve" not in stages and "elbow" in stages:
            stages.append("sleeve")
        return stages

    def packet(self, views):
        packet = super().packet(views)
        packet["cuff_search"] = dict(self.window.report(), target=self.target)
        return packet

    def command(self, choice, obs, step, views):
        if self.target and choice["stage"] == "sleeve":
            self.last_probe = (self.target, step)
        super().command(choice, obs, step, views)

    def _exit_evidence(self, side, step, ids, views, eligible, seen, elbow, exit_):
        # Emerging hands can hide the cloth used for the approach cue. Allow
        # two seconds to *observe* the probed side after the cue disappears.
        # This grace period never enables further sleeve motion.
        recent = (self.last_probe is not None and self.last_probe[0] == side
                  and 0 <= step-self.last_probe[1] <= 40)
        normal = self.target is None and "sleeve" in eligible and self._both("_elbow")
        if normal and not recent and side+"_exit" not in self.confirmed:
            return super()._exit_evidence(side, step, ids, views, eligible, seen, elbow, exit_)
        hand = seen and len(ids.intersection(views[side+"_hand"])) >= 2
        return ((recent or normal) and hand and exit_ == "through", exit_ in ("inside", "tip"))
