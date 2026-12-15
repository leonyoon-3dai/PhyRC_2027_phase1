"""R12: coordinate both tools from the end of the V-neck turn to the first hand."""
import numpy as np

from . import policy, trajectory_refs, transfer
from .offline_policy import WristPolicy
from .trajectory_entry import TrajectoryEntry


# Wearer left then right in mm and degrees. See trajectory_build.presentation.
APPROACH = (
    ((424, 545, 19), (382, 414, 71), (-12, 167), (1, -1)),
    ((349, 518, 9), (322, 394, 65), (-9, 170), (9, -8)),
    ((192, 431, -21), (178, 347, 46), (-3, 176), (26, -22)),
    ((51, 329, -52), (41, 285, 25), (3, -178), (42, -37)),
    ((-78, 213, -83), (-88, 209, 5), (9, -172), (59, -51)),
)


def _wrap(a):
    return np.arctan2(np.sin(a), np.cos(a))


class PresentationEntry(TrajectoryEntry):
    """Move on one shared path parameter, limited by the slower tool."""

    def reset(self):
        super().reset()
        self.preparing = False

    def _open(self):
        if self.preparing and self.phase == "present" and not self.protected:
            self.preparing = False
            self.path = iter((*APPROACH, trajectory_refs.LEFT[0][1:]))
            self._move("presentation", self.pos, .22)
            self._segment()
            return
        super()._open()

    def _segment(self):
        pose = next(self.path, None)
        if pose is None:
            self._begin("LEFT")
            return
        left, right, yaw, roll = pose
        self.end = self.tip+np.asarray([left, right])*.001
        self.end_yaw = np.deg2rad(yaw)
        self.end_roll = np.deg2rad(roll)
        distance = np.linalg.norm(self.end-self.goal, axis=1).max()
        duration = max(distance/self.speed, max(abs(_wrap(self.end_yaw-self.yaw)))/.44,
                       max(abs(self.end_roll-self.roll))/.36)
        self.remaining = max(1, int(np.ceil(duration*20)))
        self.timeout = self.age+self.remaining+30

    def _advance(self, obs, jaws, evidence):
        if self.phase != "presentation":
            return super()._advance(obs, jaws, evidence)
        if self.age > self.timeout or self.protected or any(n >= 2 for n in self.seen):
            # Do not continue the sweep after loss of tracking or unexpected support.
            if max(self.seen) >= 2:
                self.active = int(np.argmax(self.seen))
                return self._probe(True)
            return self._move("recheck", self.pos)
        if not self.remaining and self._error() <= .016:
            self._segment()

    def _act(self, obs):
        if self.phase != "presentation":
            return super()._act(obs)
        # Freeze the shared reference while either jaw lags. Keep correcting
        # actual position while paused, including the lift under cloth load.
        advance = self.remaining and self._error() < .028
        count = self.remaining if advance else 1
        dpos = (self.end-self.goal)/count if advance else np.zeros((2, 3))
        dyaw = _wrap(self.end_yaw-self.yaw)/count if advance else np.zeros(2)
        velocity = 20*dpos+3.4*(self.goal-self.pos)
        omega = np.clip(20*dyaw+3*self._turn(), -.55, .55)
        self.goal += dpos
        self.yaw += dyaw
        if advance:
            self.roll += (self.end_roll-self.roll)/count
            self.remaining -= 1
        action = super()._act(obs)
        for i, robot in enumerate(self.order):
            target = obs["controller_target"][robot]
            local = velocity[i] @ self.axes.T @ self.geo.rot(obs["base_pose_world"][robot])
            x, y = obs["grasp_pose_base"][robot, :2]
            action[robot, :2] = (local[:2]+omega[i]*np.array([y, -x]))/.616
            action[robot, 2] = omega[i]/2.86
            lift = target[0]+np.clip(velocity[i, 2]/20, -.0055, .0055)
            action[robot, 3] = (np.clip(lift, 0., 1.20)-target[0])/.077
        return np.clip(action, -1., 1.)


class PresentationPolicy(WristPolicy):
    entry_factory = PresentationEntry

    def _turn_or_enter(self, obs):
        action = super()._turn_or_enter(obs)
        turn = self.turn
        if self.entry is not None or not turn.flip or self.limbs is None:
            return action
        if turn.label == "turn_roll":
            # The original pickup and base turn are unchanged. Only defer roll.
            action[:, 7] = 0.
        elif turn.label == "present_hem" and turn.remaining:
            jaws = transfer.grasp_positions(obs, policy)
            e = self.entry_factory(self.approach.hands, self.limbs, turn.front, policy)
            positions = (jaws-e.origin) @ e.axes
            order = np.argsort(positions[:, 0])
            offset = positions[order]-e.tip
            start = np.asarray(APPROACH[0][:2])*.001
            if (.25 < np.diff(e.tip[:, 0])[0] < .48 and np.all(obs["gripper_close_command"])
                    and np.linalg.norm(offset-start, axis=1).max() < .085
                    and max(abs(obs["controller_target"][:, 4])) < .15):
                self.entry = e
                e.preparing = True
                self.support.depth.cameras = tuple((i+1, i+3) for i in order[::-1])
                return e.step(obs, jaws, self.support)
        return action
