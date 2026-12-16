"""Public RGB-D presentation before the first hand. No inherited support."""
import numpy as np

from .bridge_profiles import ALIGN, ANCHOR
from .entry_anchor import AnchorEntry
from .measured_entry import MeasuredPolicy, _log


# Travel speed, centre offset in mm, gap adjustment in mm, inspection roll.
SETTINGS = ((.102, 0, 0, 5), (.085, -8, 6, -5), (.094, 6, -6, 7),
            (.079, -12, 4, -7), (.097, 9, 3, -4), (.083, -6, -4, 6),
            (.090, 4, 7, -6), (.077, -10, -3, 4))


def band(obs, jaws, geo, axes, origin, tip):
    """Centre of the visible yellow strip relative to the left fingertip, in mm."""
    axis = jaws[1]-jaws[0]
    length = np.linalg.norm(axis)
    if not .28 < length < .48:
        return None
    centre = jaws.mean(axis=0)
    seen = np.zeros(2, dtype=int)
    views = []
    for cam in range(1, 5):
        blue, yellow = geo.colors(obs, cam)[:2]
        cloth = geo.cloud(obs, cam, blue | yellow)
        for i, jaw in enumerate(jaws):
            seen[i] += int(np.count_nonzero(np.linalg.norm(cloth-jaw, axis=1) < .063) >= 6)
        strip = geo.cloud(obs, cam, yellow)-centre
        middle = strip[(np.abs(strip @ (axis/length)) < .125) & (np.linalg.norm(strip, axis=1) < .24)]
        if len(middle) >= 6:
            views.append(np.median(middle, axis=0))
    if min(seen) < 2 or len(views) < 2:
        return None
    point = (np.median(views, axis=0)+centre-origin) @ axes
    return (point-tip)*1000


def confirmed(previous, current, span):
    def inside(p):
        return (p is not None and 65 <= p[0] <= 105 and 195 <= p[1] <= 295
                and -70 <= p[2] <= -30)
    return bool(.365 <= span <= .392 and inside(previous) and inside(current)
                and np.linalg.norm(current-previous) <= 30)


def coordinated(pos, goal, speed):
    """Preserve the inter-jaw gap during the diagonal descent, using live positions."""
    delta = goal-pos
    axis = pos[1]-pos[0]
    span = float(np.linalg.norm(axis))
    # Interpolate both jaws with the same time constant, then undo compression.
    v = delta*min(4., speed/max(1.e-8, np.linalg.norm(delta, axis=1).max()))
    if span > .10:
        unit = axis/span
        opening = float((v[1]-v[0]) @ unit)
        rate = np.clip(opening, np.clip(4*(.368-span), -.16, .044),
                       np.clip(4*(.392-span), -.044, .16))
        v += np.array([[-.5], [.5]])*(rate-opening)*unit
    return v*min(1., speed/max(1.e-8, np.linalg.norm(v, axis=1).max()))


class AlignEntry(AnchorEntry):
    """Move to a fingertip-relative reference and inspect the cloth before spreading."""

    def __init__(self, *args, variant, model=None):
        if variant not in ALIGN:
            raise ValueError("Unknown presentation profile")
        self.setting = SETTINGS[ALIGN.index(variant)]
        super().__init__(*args, variant=ANCHOR[0], model=model)
        self.bridge_variant = variant

    def reset(self):
        super().reset()
        self.aligning = False
        self.last_band = None
        self.looks = self.reliefs = self.travel = 0

    def _note(self, reason, current=None):
        _log("WristAlign", step=int(self.tick), reason=reason, variant=self.bridge_variant,
             gap_mm=round(float(np.linalg.norm(self.pos[1]-self.pos[0]))*1000, 1),
             band_mm=current.round(1).tolist() if current is not None else None, looks=self.looks)

    def _move(self, phase, end, speed=.080, yaw=None, roll=None):
        if (phase == "trajectory_present" and self.route == "LEFT" and self.point == 0
                and not self.protected and not any(self.seen) and not any(self.tested)):
            speed, offset, gap, _ = self.setting
            end = end.copy()
            end[:, 0] += np.array([-.5, .5])*gap*.001
            end[:, 1] += offset*.001
            end[:, 2] -= .008
            self.aligning = True
            self._note("begin")
        elif phase != "trajectory_present":
            self.aligning = False
        return super()._move(phase, end, speed, yaw, roll)

    def _act(self, obs):
        a = super()._act(obs)
        if not self.aligning or self.phase != "trajectory_present":
            return a
        v = coordinated(self.pos, self.goal, self.speed)
        for i, robot in enumerate(self.order):
            b = obs["base_pose_world"][robot]
            local = v[i] @ self.axes.T @ self.geo.rot(b)
            x, y = obs["grasp_pose_base"][robot, :2]
            a[robot, :2] = (local[:2]+a[robot, 2]*2.86*np.array([y, -x]))/.616
            target = obs["controller_target"][robot, 0]
            a[robot, 3] = (np.clip(target+v[i, 2]/20, 0., 1.2)-target)/.077
        return np.clip(a, -1., 1.)

    def _advance(self, obs, jaws, evidence):
        if not self.aligning or self.phase != "trajectory_present":
            return super()._advance(obs, jaws, evidence)
        if self.protected or any(self.seen) or any(s in ("tip", "rising", "wrist") for s in self.state):
            self.aligning = False
            self._note("contact")
            return super()._advance(obs, jaws, evidence)
        self.travel += 1
        if self.travel > 100:
            return self._recover_view()
        if self._error() > .013:
            self.last_band = None
            return
        current = band(obs, jaws, self.geo, self.axes, self.origin, self.tip[0])
        self.looks += 1
        ready = confirmed(self.last_band, current, np.linalg.norm(self.pos[1]-self.pos[0]))
        self.last_band = current
        if ready:
            self._note("ready", current)
            self.aligning = False
            return super()._advance(obs, jaws, evidence)
        if self.looks % 5 == 1:
            self._note("inspect", current)
        if self.looks < 7:
            return
        if self.reliefs >= 2:
            return self._recover_view()
        self._note("relief", current)
        # Unload the fold in front of the fists. Never chase a jumping camera median.
        end = self.goal.copy()
        end[:, 1] -= .012
        turn = self.setting[3]*(1 if not self.reliefs else -1)
        roll = np.rad2deg(self.roll)+np.array([turn, -turn])
        self.reliefs += 1
        self.looks = 0
        self.last_band = None
        super()._move("trajectory_present", end, .042, np.rad2deg(self.yaw), roll)

    def _recover_view(self):
        self._note("baseline_recovery")
        self.aligning = False
        return self._finish_path("stall")


class PairedPolicy(MeasuredPolicy):
    def __init__(self, *, variant, model):
        if variant not in ANCHOR+ALIGN or model is None:
            raise ValueError("Expected a paired wrist variant and model")
        super().__init__(variant="bridge", model=model)
        self.variant = variant

    def entry_factory(self, *args):
        cls = AlignEntry if self.variant in ALIGN else AnchorEntry
        entry = cls(*args, variant=self.variant, model=self.model)
        entry.evidence = self.evidence
        return entry
