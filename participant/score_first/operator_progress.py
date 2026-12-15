"""Direct operator only. Track visual reports, never generate or modify an action."""
import numpy as np

from participant.score_first import direct, hand_evidence, hands, policy
from participant.score_first.retention import Retention


def visible(obs, reference):
    """Reject unsupported camera citations. Proximity alone cannot identify an opening."""
    limbs = hands.estimate_limbs(reference)
    jaws = [policy.world(g[:3], b) for g, b in zip(obs["grasp_pose_base"], obs["base_pose_world"])]
    found = dict(cloth=[], right_elbow=[], left_elbow=[], right_hand=[], left_hand=[], R0=[], R1=[])
    for cam in range(5):
        blue, yellow, _ = policy.colors(obs, cam)
        mask = blue | yellow
        if np.count_nonzero(mask) < 6:
            continue
        found["cloth"].append(cam)

        def points(mask):
            if cam == 0:
                return hand_evidence._overview(obs, mask, reference)
            return policy.cloud(obs, cam, mask)

        cloth = points(mask)
        if cloth is None:
            continue
        for i, jaw in enumerate(jaws):
            if np.count_nonzero(np.linalg.norm(cloth-jaw, axis=1) < .09) >= 6:
                found[f"R{i}"].append(cam)
        if limbs is None:
            continue
        depth = obs["depth"][cam, ..., 0]
        valid = obs["depth_valid"][cam, ..., 0] & np.isfinite(depth) & (depth > 0)
        warm = points(hands._warm_patch(obs["rgb"][cam], valid))
        for side, (tip, wrist, elbow) in zip(direct.SIDES, limbs):
            # Loose neighborhoods of the public reset estimates. The operator
            # still has to track the hem and distinguish each cuff from folds.
            if np.count_nonzero(np.linalg.norm(cloth-elbow, axis=1) < .18) >= 6:
                found[side+"_elbow"].append(cam)
            if all(np.count_nonzero(np.linalg.norm(warm-p, axis=1) < .055) >= 3 for p in (tip, wrist)):
                found[side+"_hand"].append(cam)
    return found


class Dressing:
    """Evidence after the first elbow command, independent of actor window boundaries."""
    def __init__(self):
        self.pending = {}
        self.confirmed = {}
        self.last = None
        self.transfer = None

    def _both(self, suffix):
        return all(side+suffix in self.confirmed for side in direct.SIDES)

    def allowed(self):
        stages = ["review", "recover"]
        if self.transfer is not None and self.transfer["closed"] is None:
            return stages + ["regrasp"]
        stages.append("elbow")
        if not self._both("_elbow"):
            return stages
        stages.append("sleeve")
        if any(side+"_exit" in self.confirmed for side in direct.SIDES):
            stages.append("shoulder")
        if self._both("_exit") and self._both("_upper"):
            stages.append("regrasp")
            if "center" in self.confirmed and "neckline" in self.confirmed:
                stages.append("head")
                if "crown" in self.confirmed:
                    stages.append("neck")
        return stages

    def packet(self, views):
        return dict(allowed=self.allowed(), visible=views, last=self.last, release_options=self.releases(views),
                    review=sorted(self.confirmed.keys()-self.pending.keys()),
                    pending=self.pending.copy(), confirmed=self.confirmed.copy(),
                    transfer=None if self.transfer is None else self.transfer.copy())

    def releases(self, views):
        if not (self._both("_exit") and self._both("_upper") and "neckline" in self.confirmed):
            return []
        if self.transfer is not None and self.transfer["closed"] is None:
            return [self.transfer["jaw"]]
        # Opening a jaw needs two *recent* supporting views of the other grip.
        # Do not rely on a previous transfer or a neckline lost behind a fold.
        def current(key):
            return key in self.confirmed and self.confirmed[key][-1] == self.pending.get(key)

        if not current("neckline") or self.last["report"]["neckline"] != "visible":
            return []
        # Reclosing without a visible purchase permits a retry by the same
        # jaw only. Never trade away the original supporting grip on that basis.
        candidates = [jaw for jaw, anchor in (("R0", "R1"), ("R1", "R0"))
                      if views[anchor] and current(anchor+"_support")]
        if self.transfer is not None and not current("center"):
            return [jaw for jaw in candidates if jaw == self.transfer["jaw"]]
        return candidates

    def _forget(self, *keys):
        for key in keys:
            self.confirmed.pop(key, None)
            self.pending.pop(key, None)

    def _mark(self, key, step, views, positive, negative=False):
        # Unknown breaks a pending pair. Keep completed history across temporary
        # occlusion, but a visible contradiction invalidates the corresponding pair.
        previous = self.pending.pop(key, None)
        if negative:
            self._forget(key)
        elif positive:
            current = dict(step=step, views=sorted(views))
            if previous is not None and previous["step"] < step:
                self.confirmed[key] = [previous, current]
            self.pending[key] = current

    def _exit_evidence(self, side, step, ids, views, eligible, seen, elbow, exit_):
        hand = seen and bool(ids.intersection(views[side+"_hand"]))
        return ("sleeve" in eligible and hand and exit_ == "through",
                exit_ in ("inside", "tip") or elbow == "short")

    def _reports(self, step, report, views, eligible, seated):
        for side in direct.SIDES:
            ids = set(report[side+"_views"]).intersection(views["cloth"])
            elbow, exit_, upper = (report[side+k] for k in ("_elbow", "_exit", "_upper"))
            seen = seated and len(ids) >= 2
            near = seen and bool(ids.intersection(views[side+"_elbow"]))
            passed, contradicted = self._exit_evidence(side, step, ids, views, eligible, seen, elbow, exit_)
            self._mark(side+"_elbow", step, ids, near and elbow == "past", elbow == "short")
            self._mark(side+"_exit", step, ids, passed, contradicted)
            self._mark(side+"_upper", step, ids, "shoulder" in eligible and near and upper in ("covered", "shoulder"),
                       upper == "short" or elbow == "short")
            self._mark(side+"_shoulder", step, ids, "shoulder" in eligible and near and upper == "shoulder",
                       upper in ("short", "covered") or elbow == "short")

        ids = set(report["center_views"]).intersection(views["cloth"])
        clear = seated and len(ids) >= 2
        for jaw in ("R0", "R1"):
            self._mark(jaw+"_support", step, ids, clear and "regrasp" in eligible
                       and bool(ids.intersection(views[jaw])) and report["neckline"] == "visible")
        secured = (clear and self.transfer is not None and self.transfer["closed"] is not None
                   and all(ids.intersection(views[r]) for r in ("R0", "R1")))
        neckline = report["neckline"]
        self._mark("center", step, ids, secured and report["center"] == "secured", report["center"] == "free")
        self._mark("neckline", step, ids, clear and neckline != "unknown" and "regrasp" in eligible)
        self._mark("crown", step, ids, clear and "head" in eligible and neckline in ("over_crown", "at_neck"),
                   neckline == "visible")
        self._mark("neck", step, ids, clear and "neck" in eligible and neckline == "at_neck",
                   neckline in ("visible", "over_crown"))
        self._mark("front", step, ids, clear and report["front"] == "correct", report["front"] == "reversed")
        if not self._both("_exit") or not self._both("_upper"):
            self._forget("center", "neckline", "crown", "neck", "R0_support", "R1_support")
        if "center" not in self.confirmed:
            self._forget("crown", "neck")

    def observe(self, obs, step):
        """Allow only the declared jaw to open. Measure actual widening and reclosing."""
        closed = obs["gripper_close_command"].reshape(2)
        t = self.transfer
        if t is None or t["closed"] is not None:
            return bool(closed.all())
        i = int(t["jaw"][1])
        if not closed[1-i]:
            return False
        gap = float(obs["fingertip_origin_distance"].reshape(2)[i])
        if not closed[i]:
            t["peak"] = max(t["peak"], gap)
            if t["opened"] is None and gap-t["initial"] >= .005:
                t["opened"] = step
        elif t["opened"] is not None and t["peak"]-gap >= .005:
            t["closed"] = step
        return True

    def command(self, choice, obs, step, views):
        stage, report = choice["stage"], choice["dressing"]
        eligible = self.allowed()
        releases = self.releases(views)
        if stage not in eligible or (self.last is not None and step <= self.last["step"]):
            raise ValueError("Unavailable dressing stage or repeated boundary")
        seated = choice["first_hand"] == choice["second_hand"] == "retained"
        self._reports(step, report, views, eligible, seated)
        self.last = dict(step=step, report=report, observation=choice["observation"])
        openings = {f"R{i}" for s in choice["segments"] for i, row in enumerate(s["action"])
                    if np.float32(row[8]) < -.5}
        release = report["release"]
        if stage not in ("review", "recover") and (stage not in self.allowed() or not seated):
            raise ValueError("Review lost or uncertain arm support before advancing")
        if openings or release != "none":
            if (stage != "regrasp" or openings != {release} or release not in releases
                    or release not in self.releases(views)):
                raise ValueError("Unconfirmed one-sided regrasp")
            if self.transfer is not None and self.transfer["closed"] is None:
                return
            i = int(release[1])
            gap = float(obs["fingertip_origin_distance"].reshape(2)[i])
            self.transfer = dict(jaw=release, start=step, initial=gap, peak=gap, opened=None, closed=None)
            self._forget("center", "crown", "neck")
        elif (stage in ("review", "recover") and self.transfer is not None
              and self.transfer["opened"] is None and np.all(obs["gripper_close_command"])):
            self.transfer = None  # A failed release, still closed. Either side may be retried.


class OperatorProgress(Retention):
    """Use the original retention checks until the first eligible elbow dispatch."""
    def __init__(self):
        super().__init__()
        self.dressing = None
        self.reference = None
        self.dressing_factory = Dressing
        self.entry_guard = None

    def observe(self, obs, step):
        # Match ForearmLive's first usable reset anchor, including a briefly
        # unresolved overview at tick zero.
        if step < 12 and self.reference is None and hands.estimate_limbs(obs) is not None:
            self.reference = obs
        self.obs = obs
        if self.dressing is None:
            return super().observe(obs, step)
        if step != self.step+1:
            raise ValueError("Missing public observation between decisions")
        if not self.dressing.observe(obs, step):
            self.dressing = None
            return super().observe(obs, step)  # Unplanned opening clears wrist evidence.
        self.step = step
        self.current = self.depth.update(obs, step)
        self.closed = bool(np.all(obs["gripper_close_command"]))

    def report(self):
        evidence = super().report()
        if self.dressing is not None:
            evidence["dressing"] = self.dressing.packet(visible(self.obs, self.reference))
        return evidence

    def command(self, choice, evidence):
        if self.dressing is None:
            if choice["stage"] in direct.LATE or "dressing" in choice:
                raise ValueError("Dressing before first supported elbow decision")
            if self.entry_guard is not None:
                self.entry_guard(choice, evidence)
            super().command(choice, evidence)
            if self.started is not None:
                self.pending.clear()
                self.dressing = self.dressing_factory()
            return
        if "dressing" not in choice:
            raise ValueError("Missing active dressing report")
        if choice["lead"] != self.lead and choice["stage"] not in ("review", "recover"):
            raise ValueError("Recover before changing the lead")
        self.dressing.command(choice, self.obs, self.step, evidence["dressing"]["visible"])
        lost = ("outside", "tip", "slipped")
        if choice["lead"] != self.lead or choice["first_hand"] in lost or choice["second_hand"] in lost:
            self.dressing = None
            if choice["lead"] != self.lead or choice["first_hand"] in lost or not self.closed:
                self._clear()
            else:
                self.started = None
                self.tests.pop("left" if self.lead == "right" else "right", None)
