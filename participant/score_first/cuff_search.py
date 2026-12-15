"""One-sided sleeve search after verified bilateral wrist support."""
import numpy as np

from .cuff_window import CuffWindow, SIDES, _mm
from .wrist_recheck import supported_start
from .operator_progress import Dressing


_SEARCH = (
    "Alternate small advances and ease the opposite corner when the hem stalls. "
    "Exception to waiting for both elbows: when dressing.cuff_search.target is left or right "
    "and sleeve is allowed, look for that wearer's own BLUE sleeve opening first. "
    "The measured plateau is a search cue only. It proves neither elbow passage nor an exit. "
    "Use actual geometry, never elapsed time. Protect both seated arms and keep both jaws closed. "
)
_ORIGINAL = (
    "Ease the opposite corner, bring the near sleeve opening to the fixed fist with a small lateral "
    "or roll adjustment and inspect the response before drawing toward the elbow. "
    "After two unproductive probes change view or ease the fold. Do not repeat blind pulls. "
)
_EVIDENCE = (
    "Report the elbow honestly, even if short. Require the fingertips AND wrist outside that "
    "distinct sleeve in two views and check that fabric continues along the arm. A hand visible "
    "through the yellow hem is a slip. A fold, neck opening or hidden hand is not a cuff exit. "
    "Use review if unclear and recover immediately on loss. Protect a confirmed first exit while "
    "working on the other side. Follow the normal shoulder and later permissions."
)
BRIEF = _SEARCH + _ORIGINAL + _EVIDENCE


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


_STRATEGIES = {
    "cuff-align": (
        "Align the visible sleeve mouth laterally FIRST. Keep the support corner steady and "
        "the draw depth fixed. Try one small lateral or compensated roll correction on the "
        "target side, brake and inspect the blue edge relative to the fixed fist. If a fold "
        "absorbs motion, change roll or ease diagonal tension before trying a new direction."
    ),
    "cuff-release": (
        "Unload the OPPOSITE corner FIRST with the target jaw steady. Keep both grips closed. "
        "Ease the spread slightly while supporting the far hem at its current depth. Inspect "
        "whether slack frees the near fold. Change the fold or pivot the view around a fixed "
        "jaw before steering the freed opening toward the fist. Never release a grip to unload."
    ),
    "cuff-diagonal": (
        "Reshape the opening diagonally FIRST. Inspect the twist and choose an asymmetric "
        "height change with a compensating roll to untwist the blue fold. Preserve depth at "
        "both wrists. Let the freed fabric drape over the fist and check the new opening "
        "from another view. Undo a narrowing split or extra tension before trying another angle."
    ),
}


def response_brief(strategy):
    """Search guidance after wrist proof. The operator chooses every motion."""
    if strategy not in _STRATEGIES:
        raise ValueError("Unknown cuff strategy")
    return _SEARCH + _EVIDENCE + (
        " For early search use dressing.cuff_search.response. " + _STRATEGIES[strategy] +
        " Dispatch one short adjustment per decision. Compare both sides since the last "
        "decision and check last_probe even after a view change. All distances are mm. "
        "R0 serves wearer left, R1 right. Positive x is wearer right, positive hem change "
        "is toward the elbow. centering_mm is the reduction in absolute blue x offset at "
        "the fixed fist. Blue can be a fold. Do not target zero blindly. Check the actual "
        "opening in two views. If either hem retreats (check low_mm and other_low_mm for "
        "the worst sampled changes), stop the draw, protect that wrist and restore support "
        "first. weak_blue flags a lateral shift below 5 mm or half the jaw displacement. "
        "If readings are missing, motion is weak or alignment worsens, change the fold or "
        "view immediately. Do not repeat a failed pull or increase force. "
        "Only after seeing the correct opening aligned and following, with both arms secure, "
        "try one short draw along the forearm and reassess. Old probe data grants no permission."
    )


def _change(before, now, low, i):
    """Compare measured surfaces, without assuming that blue pixels track one material point."""
    shift = now-before
    jaw = np.linalg.norm(shift[:, 2:], axis=1)
    hem = shift[:, 0]
    minimum = np.fmin(low, now[:, 0])-before[:, 0]
    blue = shift[i, 1]
    return dict(jaw_mm=_mm(jaw[i]), jaw_dx_mm=_mm(shift[i, 2]), other_jaw_mm=_mm(jaw[1-i]),
                blue_dx_mm=_mm(blue), centering_mm=_mm(abs(before[i, 1])-abs(now[i, 1])),
                hem_mm=_mm(hem[i]), other_hem_mm=_mm(hem[1-i]),
                low_mm=_mm(minimum[i]), other_low_mm=_mm(minimum[1-i]),
                weak_blue=(bool(abs(blue) < max(5., .5*jaw[i]))
                           if np.isfinite(blue) and np.isfinite(jaw[i]) else None))


class ResponseDressing(CuffDressing):
    """Add decision-to-decision observations without changing search or exit permissions."""
    def __init__(self, reference, strategy="cuff-align"):
        if strategy not in _STRATEGIES:
            raise ValueError("Unknown cuff strategy")
        super().__init__(reference)
        self.strategy = strategy
        self._frame = self._current = self._previous = None
        self._completed = None
        self._low = np.full(2, np.nan)

    def observe(self, obs, step):
        if not super().observe(obs, step):
            return False
        self._frame = (obs, step)
        self._current = None
        if self.window.sampled_hem is not None:
            self._low = np.fmin(self._low, self.window.sampled_hem)
        return True

    def _response(self):
        data = dict(strategy=self.strategy, last_probe=self._completed)
        if self._frame is None:
            return data
        if self._current is None:
            self._current = self.window.boundary(*self._frame)
        now = self._current
        data["fist_blue_x_mm"] = {side: _mm(now[i, 1]) for i, side in enumerate(SIDES)}
        if self._previous is not None and self._previous[0] < self._frame[1]:
            start, stage, target, before = self._previous
            changes = {side: _change(before, now, self._low, i) for i, side in enumerate(SIDES)}
            data["since_decision"] = dict(start=start, end=self._frame[1], stage=stage, **changes)
            if stage == "sleeve" and target:
                data["last_probe"] = dict(start=start, end=self._frame[1], side=target, **changes[target])
        return data

    def packet(self, views):
        packet = super().packet(views)
        packet["cuff_search"]["response"] = self._response()
        return packet

    def command(self, choice, obs, step, views):
        response = self._response()
        super().command(choice, obs, step, views)
        self._completed = response["last_probe"]
        self._previous = (step, choice["stage"], self.target, self._current) if self._current is not None else None
        self._low.fill(np.nan)
