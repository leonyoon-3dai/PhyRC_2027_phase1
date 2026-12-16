"""Public-action preconditioning and a time-bounded sleeve trial, shared by live use and replay."""

from .sleeve_time import SleeveTime
from .wrist_recheck import supported_start


class ElbowResume:
    """Replay the approach up to a selected boundary, never import its sleeve reports."""

    def __init__(self, meta, inputs):
        from .wrist_stream import FOCUS, PAIRED, FREE, horizon, TEST
        n = meta["prefix_steps"]
        if (meta["variant"] not in FOCUS or meta["mode"] != "advance" or type(n) is not int
                or not 0 < inputs["first_elbow"] < n == len(inputs["prefix"])
                or meta["limit"] != n + TEST + horizon(meta["variant"])):
            raise ValueError("Invalid sleeve continuation length")
        self.inputs, self.count = inputs, n
        self.side = meta["variant"].split("-")[1]
        self.paired = meta["variant"] in PAIRED
        self.recheck = TEST
        self.free = None
        self.variant = meta["variant"]
        self.release = self.variant in FREE
        if self.release:
            from .free_clock import BAND, BandClock, FreeClock
            self.clock = (BandClock if self.variant in BAND else FreeClock)(self.side)
        else:
            self.clock = SleeveTime(self.side)
        self.replayed = self.start = None
        self.why = None
        self.until = n

    def _prefix(self, progress, state, obs, step):
        from .wrist_stream import source_step
        data = self.inputs
        if step == self.count:
            self.why = "planned_boundary"
            return None
        block = source_step(step, data["prefix"], obs, data["reference"](step))
        if block is None or not progress.closed:
            self.why = "grasp_diverged"
            return None
        if step <= data["first_elbow"]:
            # Re-evaluate the test displacements on the NEW public observations.
            # The old decision identifies the tested side, never its result.
            choice = data["recheck_choices"][step]
            if step == data["first_elbow"]:
                if not supported_start(state):
                    self.why = "repeat_wrist_tests"
                    return None
            else:
                following = min(k for k in data["recheck_choices"] if k > step)
                block = data["prefix"][step:min(following, step+20)]
            progress.command(choice, state)
        elif progress.dressing is None:
            self.why = "lost_support"
            return None
        return block

    def visit(self, progress, state, obs, step):
        """Return public state, optional historical action block, and stop reason."""
        if self.replayed is None:
            block = self._prefix(progress, state, obs, step)
            if block is not None:
                return state, block, None
            self.replayed = step
            self.until = step + self.recheck

        dressing = state.get("dressing") or {}
        cue = (dressing.get("cuff_search") or {}).get("exit_focus") or {}
        # A pair must first reposition for two views. Sleeve actions stay
        # locked until that separate check succeeds in the timed window.
        entry = "elbow" if self.paired or self.release else "sleeve"
        if (self.start is None and cue.get("side") == self.side and cue.get("evidence")
                and entry in dressing["allowed"] and progress.closed
                and set(progress.tests) == {"left", "right"}):
            self.start = step
            if self.release:
                from .free_sleeve import FreeSleeve
                self.free = FreeSleeve(progress, self.variant)
        if self.start is not None:
            if self.free is not None:
                state = self.free.observe(obs, step, state)
            if self.paired and self.clock.side == self.side:
                pair = (dressing.get("cuff_search") or {}).get("pair") or {}
                other = "right" if self.side == "left" else "left"
                if (pair.get("initial") == self.side and pair.get("focus") == other
                        and pair.get("handoff_step") == step and cue.get("side") == other
                        and self.side+"_exit" in (dressing.get("confirmed") or {})
                        and not pair.get("frozen") and progress.closed):
                    self.clock.retarget(other)
            review = self.clock.observe(step-self.start, state)
            self.until = self.start + self.clock.until
            if self.paired:
                progress.pair_until = self.until
            if review is not None:
                state = dict(state, time_review=review)
        if step > self.until:
            raise ValueError("Missed continuation boundary")
        info = dict(target=self.clock.side, replay_steps=self.replayed, reason=self.why,
                    phase="recheck" if self.start is None else "advance",
                    remaining_s=(self.until-step)/20)
        outcome = None
        if step == self.until:
            outcome = "rejected" if self.start is None else "complete"
        return dict(state, resume=info), None, outcome
