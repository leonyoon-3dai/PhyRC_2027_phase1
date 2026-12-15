"""Public RGB-D cue for inspecting one sleeve after bilateral wrist support.

The caller supplies a fresh window on entering dressing. Blue near a fist can
be a fold of the panel. This measurement cannot establish passage or retention.
"""
from collections import deque

import numpy as np

from participant.score_first import hands, policy
from participant.score_first.upper_entry import UP, _bands


SIDES = ("left", "right")  # After presentation, R0 and R1 respectively.
SAMPLES = 12  # 2.2 s between first and last at 5 Hz


def _arms(reference):
    limbs = hands.estimate_limbs(reference)
    if limbs is None or not np.isfinite(limbs).all():
        return None
    arms = []
    for tip, wrist, elbow in limbs[::-1]:
        length = np.linalg.norm(elbow-tip)
        across = np.cross(UP, elbow-tip)
        if np.linalg.norm(across) < 1e-6:
            return None
        along = (elbow-tip)/length
        across /= np.linalg.norm(across)
        basis = np.column_stack((across, along, np.cross(along, across)))
        arms.append((tip, basis, length, np.linalg.norm(wrist-tip)))
    return arms


def _measure(obs, arms, *, response=False):
    """Use the two-view agreement tests from UpperEntry in world coordinates."""
    views = []
    for cam in (1, 2, 3, 4):
        blue, yellow, _ = policy.colors(obs, cam)
        views.append((policy.cloud(obs, cam, blue, 2), policy.cloud(obs, cam, yellow)))
    rows = []
    for i, (tip, basis, length, wrist) in enumerate(arms):
        jaw = policy.world(obs["grasp_pose_base"][i, :3], obs["base_pose_world"][i])
        band = _bands(views, tip, basis, jaw, length, wrist)
        if response:
            # Preserve a visible hem even if the other side or fist disappears.
            # Arm coordinates share a fixed origin and basis across decisions.
            rows.append([band["rim"], band["flank"], *((jaw-tip) @ basis)])
        else:
            if band["rim"] is None or band["blue"] is None:
                return None
            rows.append([band["rim"]-length, band["blue"]-length, band["flank"]])
    return np.asarray(rows, float)*1000  # Missing fist blue becomes NaN internally.


def _mm(value):
    return round(float(value), 1) if np.isfinite(value) else None


class CuffWindow:
    def __init__(self, reference):
        self._arms = _arms(reference)
        self._step = self._sample = self._valid = None
        self.sampled_hem = None
        self._rows = deque(maxlen=SAMPLES)
        self._reset("collecting" if self._arms else "missing arm reference")

    def _reset(self, reason):
        self._rows.clear()
        self._lead = None
        self._report = dict(side=None, samples=0, reason=reason)

    def observe(self, obs, step):
        """Check both close signals at 20 Hz, sampling the four RGB-D views at 5 Hz."""
        self.sampled_hem = self._valid = None
        if not self._arms:
            return
        if self._step is not None and step != self._step+1:
            self._reset("observation gap")
            self._sample = None
        self._step = step
        closed = np.asarray(obs.get("gripper_close_command") if obs else None)
        if closed.size != 2 or not np.all(closed == 1):
            self._reset("both jaws must be closed")
            return
        for key in ("base_pose_world", "grasp_pose_base"):
            p = obs.get(key)
            if (np.shape(p) != (2, 7) or not np.isfinite(p).all()
                    or np.any(abs(np.linalg.norm(p[:, 3:], axis=1)-1) > .001)):
                self._reset("missing pose")
                return
        if (np.shape(obs.get("rgb")) != (5, 256, 256, 3)
                or any(np.shape(obs.get(k)) != (5, 256, 256, 1) for k in ("depth", "depth_valid"))):
            self._reset("missing RGB-D")
            return
        self._valid = step
        if self._sample is not None and step-self._sample < 4:
            return
        self._sample = step
        rows = _measure(obs, self._arms)
        if rows is None or not np.isfinite(rows[:, :2]).all():
            self._reset("unresolved hem or blue")
            return
        self.sampled_hem = rows[:, 0] + np.array([arm[2]*1000 for arm in self._arms])
        self._rows.append(rows)
        self._report = self._summarize(np.asarray(self._rows))

    def boundary(self, obs, step):
        """Exact decision-time hem, fist blue x and jaw xyz in mm. No eligibility update."""
        if self._valid is None or self._valid != step:
            return np.full((2, 5), np.nan)
        return _measure(obs, self._arms, response=True)

    def _summarize(self, rows):
        report = dict(side=None, samples=len(rows), reason="collecting")
        candidates = {}
        full = len(rows) == SAMPLES
        for name, arm in zip(SIDES, rows.transpose(1, 0, 2)):
            hem, blue, fist = arm.T
            # Same near-elbow margins as UpperEntry. Require simultaneous
            # measurements on the same arm for all three most recent samples.
            near = (hem[-3:] >= -45) & (blue[-3:] >= -85) & np.isfinite(fist[-3:])
            if near.sum() == 3:
                candidates[name] = np.median(np.minimum(hem[-3:]+45, blue[-3:]+85))
            delta = np.median(hem[-3:])-np.median(hem[:3])
            span = np.ptp(hem)
            report[name] = dict(hem_minus_elbow_mm=_mm(hem[-1]), blue_minus_elbow_mm=_mm(blue[-1]),
                                fist_blue_x_mm=_mm(fist[-1]), cue_samples=int(near.sum()),
                                hem_change_mm=_mm(delta) if full else None, hem_range_mm=_mm(span),
                                plateau=bool(full and abs(delta) <= 5 and span <= 12))
        if not full:
            return report
        if not any(report[name]["plateau"] for name in SIDES):
            report["reason"] = "no hem plateau"
        elif not candidates:
            report["reason"] = "no repeated elbow and fist cue"
        elif self._lead not in candidates and len(set(candidates.values())) < len(candidates):
            report["reason"] = "equal evidence"
        else:
            if self._lead not in candidates:
                self._lead = max(candidates, key=candidates.get)
            report.update(side=self._lead, reason="hem plateau and repeated blue near fist")
        return report

    def report(self):
        """Latest sampled evidence. Signed fist x increases toward wearer right."""
        return self._report.copy()
