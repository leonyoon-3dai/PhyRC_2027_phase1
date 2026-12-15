"""Autonomous RGB-D pickup, hem presentation and incremental wrist entry."""
from types import SimpleNamespace

import numpy as np

from . import forearm_live as live, forearm_review as geometry, hands, hem, policy, transfer
from .offline_entry import Entry
from .offline_pickup import Approach
from .retention import Retention


class Depth(live.ForearmLive):
    """Retain measured lip positions and select cameras by observed jaw order."""

    cameras = live.CAMERAS
    sides = None

    def _measure(self, obs, step):
        self.sides = None
        if self._profiles is None:
            status, _, _ = super()._measure(obs, step)
            if status != "tracking":
                return status, False, False
        for key in ("base_pose_world", "grasp_pose_base"):
            poses = np.asarray(obs[key], float)
            if not np.isfinite(poses).all() or np.any(abs(np.linalg.norm(poses[:, 3:], axis=1)-1) > .001):
                return "unresolved", False, False
        views = dict(geometry._views(obs))
        self.sides = [geometry._side(views, a, p) for a, p in zip(self._axes, self._profiles)]
        if np.all(obs["gripper_close_command"]):
            self._probe = live._probe_pair(self.sides[1])
        return "tracking", *(live._supported(s, c) for s, c in zip(self.sides, self.cameras))


class WristPolicy:
    """One policy call per 20 Hz observation, starting at reset."""
    entry_factory = Entry

    def __init__(self):
        self.reset()

    def reset(self):
        self.approach = Approach()
        self.support = Retention()
        self.support.depth = Depth()
        self.turn = self.entry = self.limbs = None
        self.tick = self.waiting = 0
        self.previous = self.last_progress = None

    def _turn_or_enter(self, obs):
        jaws = transfer.grasp_positions(obs, policy)
        a = self.approach
        if self.turn is None:
            # Only a positive V-up reading on the table triggers the end swap.
            guide = SimpleNamespace(started=False, roll=.96, twist=0.)
            self.turn = hem.Opening(policy, a.pickup, a.hands, guide)
            print(f"Presentation tick={self.tick} V_up={a.neck_up}", flush=True)
        turn = self.turn
        if self.entry is None:
            if turn.label != "present_hem" or turn.remaining:
                progress = (turn.label, turn.remaining, getattr(turn, 'angles', (0.,))[0])
                self.waiting = self.waiting+1 if self.last_progress == progress else 0
                self.last_progress = progress
                if self.waiting >= 20:
                    # Regain the same waypoint from actual poses if fabric
                    # held either tool back. Limit the renewed translation.
                    turn.goal = jaws.copy()
                    dist = np.linalg.norm(turn.end-jaws, axis=1).max()
                    turn.remaining = max(turn.remaining, int(np.ceil(dist/.006)))
                    self.waiting = 0
                return turn(obs, self.tick+1, jaws)
            self.entry = self.entry_factory(a.hands, self.limbs, turn.front, policy)
            axis = np.cross(turn.front, hem.UP)
            right = int(np.argmax(jaws @ axis))
            self.support.depth.cameras = tuple((i+1, i+3) for i in (right, 1-right))
        return self.entry.step(obs, jaws, self.support)

    def __call__(self, obs):
        self.support.observe(obs, self.tick)
        if self.limbs is None and self.tick < 12:
            self.limbs = hands.estimate_limbs(obs)
        action = self.approach(obs) if self.turn is None else None
        if action is None:
            action = self._turn_or_enter(obs)
        stage = (self.entry.phase if self.entry is not None else
                 self.turn.label if self.turn is not None else
                 "transport" if self.approach.route else self.approach.pickup.phase)
        if stage != self.previous:
            print(f"Offline tick={self.tick} phase={stage}", flush=True)
            self.previous = stage
        self.tick += 1
        action = np.asarray(action, dtype=np.float32)
        if action.shape != (2, 9) or not np.isfinite(action).all():
            raise ValueError("Expected two finite robot commands")
        return np.clip(action, -1., 1.)
