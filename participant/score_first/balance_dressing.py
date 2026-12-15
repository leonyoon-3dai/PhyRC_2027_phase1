"""A wrist-only advisory layer. No simulator state, scoring or action synthesis."""
from collections import deque
from math import isfinite

from .cuff_search import ResponseDressing
from .side_balance import SideBalance

VARIANT = "cuff-balance"
TITLE = "좌우 독립 전진"
BRIEF = """Prioritize the lagging arm. Use dressing.cuff_search.balance on each decision.
R0 handles the wearer's left, R1 the right. The protocol lead identifies the first
tested hand. Do NOT change that label just to work on the other side. The balance
cap and focus name the wearer's arms. They take precedence over alternating pulls
or a sleeve target. They never unlock any stage. Keep the two grips closed.
Use brief, measured probes. Near an elbow, stop advancing the leading jaw and
brake base drift. Hold its depth while working on the other fist. If taut, ease
the leading side by about 5 mm, check both arms, then change ONE local angle or
height. Free the trailing fold a little inward and down if clear, align the actual
sleeve around the stationary fist and draw the trailing side just 5-10 mm toward
the wearer. Recheck the cloth, even if the jaw reached its target. Mirror for a
right-side delay. Do not pull the capped side again until a trial is allowed.
If the jaw barely moved, inspect clearance, reach and yaw before retrying. If it
moved without the fabric, change the fold or view before another attempt.
Deep forearms may obscure the original wrist bands. In local_probe first verify
both grasps and seated forearms in two live views. Only then consider ONE local
fold or angle adjustment on focus. Preserve draw depth. This overrides the draw
advice above. A local probe never permits alternating pulls or proves support.
Missing visibility is unknown. Inspect from a fresh angle around a supported jaw,
avoid prolonged stillness and recover lost support first. Maintain both grips.
Use response.since_decision and last_probe. Distances are mm. Positive hem change
means progress toward the elbow. Blue may be a fold, not an opening. One visible
wrist or a bulge does not prove passage. Track the same sleeve on two views and
require both fingertips and wrist outside the correct opening. Respect existing
stage, recovery and release permissions. After confirmed progress to the upper
arms use the available later stages without treating the cap as a new permission."""


class BalanceDressing(ResponseDressing):
    """Attach guidance to the same evidence packet in the live and replay paths."""
    def __init__(self, progress):
        super().__init__(progress.reference)
        self.strategy = VARIANT
        self.balance = SideBalance()
        self.progress = progress
        self._recent = deque(maxlen=3)

    def observe(self, obs, step):
        if not super().observe(obs, step):
            self._recent.clear()
            return False
        # CuffWindow records a sample only when the public two-view hem and
        # forearm blue measurements agree on both arms. The fist can be hidden.
        if self.window.sampled_hem is not None:
            self._recent.append((step, tuple(self.window.sampled_hem)))
        return True

    def _local_focus(self, cuff, views, step, cap):
        """Conditional observation advice only. The operator must check retention."""
        if (len(self._recent) < 3 or self._recent[-1][0]-self._recent[0][0] != 8
                or not 0 <= step-self._recent[-1][0] < 4 or cuff.get("samples", 0) < 3):
            return None
        hems = {}
        for i, side in enumerate(("left", "right")):
            seen = set(views.get("cloth", ())).intersection(
                views.get(f"R{i}", ()), views.get(side+"_elbow", ()), range(5))
            row = cuff.get(side) or {}
            hem, blue = row.get("hem_minus_elbow_mm"), row.get("blue_minus_elbow_mm")
            span = row.get("hem_range_mm")
            values = [m[i] for _, m in self._recent] + [self._current[i, 0]]
            if (len(seen) < 2 or hem is None or blue is None
                    or not all(isfinite(v) for v in (hem, blue, *values))
                    or max(values)-min(values) > 35 or span is not None and not 0 <= span <= 35):
                return None
            hems[side] = hem
        if cap:
            return "left" if cap == "right" else "right"
        if abs(hems["left"]-hems["right"]) >= 5:
            return min(hems, key=hems.get)
        return None

    def packet(self, views):
        packet = super().packet(views)
        if self._frame is not None:
            progress = self.progress
            current = getattr(progress, "current", None) or {}
            step = self._frame[1]
            started = getattr(progress, "started", None)
            retained = (getattr(progress, "closed", False) and set(progress.tests) == {"left", "right"}
                        and started is not None and started < step and progress.step == step)
            supported = bool(retained and current.get("left") and current.get("right")
                             and current.get("sustained"))
            cuff = packet["cuff_search"]
            balance = self.balance.observe(step, cuff, supported=supported)
            if (retained and balance["phase"] == "recover" and self.transfer is None
                    and "shoulder" not in packet["allowed"]):
                focus = self._local_focus(cuff, views, step, balance["cap"])
                if focus:
                    other = "right" if focus == "left" else "left"
                    balance.update(phase="local_probe", focus=focus, guidance=(
                        "First confirm both grasps and seated forearms in two live views. "
                        "Keep grips closed. If unclear change view, if lost recover. "
                        f"If retained, hold {other} depth, ease its tension and consider one "
                        f"small {focus} fold or angle adjustment. No draw. Protect any retreat."))
            cuff["balance"] = balance
        return packet
