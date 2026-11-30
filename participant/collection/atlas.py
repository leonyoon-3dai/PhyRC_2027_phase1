"""Public-camera visual endpoints for fresh Dressing Atlas collections."""
from time import monotonic

MILESTONES = ('approach', 'at_table', 'jaw_at_rim', 'first_supported_grasp',
              'two_supported_grasps', 'opening_lifted', 'carried_to_hands',
              'one_wrist', 'both_wrists', 'one_elbow', 'both_elbows',
              'collar_at_crown', 'neck_through', 'one_shoulder', 'both_shoulders')
SITES = ('left_wrist', 'right_wrist', 'left_elbow', 'right_elbow')
CAMERAS = ('overview', 'robot_0_head', 'robot_1_head', 'robot_0_wrist', 'robot_1_wrist')
SCHEMA = {
    'type': 'object', 'additionalProperties': False,
    'required': ['milestone', 'covered', 'views', 'evidence'],
    'properties': {
        'milestone': {'type': 'string', 'enum': list(MILESTONES)},
        'covered': {'type': 'array', 'items': {'type': 'string', 'enum': list(SITES)}},
        'views': {'type': 'array', 'items': {'type': 'string', 'enum': list(CAMERAS)}},
        'evidence': {'type': 'string'},
    },
}
GUIDE = """For atlas_observation report only the CURRENT cloth/body relationship. milestone is the furthest visible attained landmark; use approach until the robot is at the table. For covered, list only individually identifiable anatomical wrists and elbows visibly surrounded by their own side of the shirt. Count a landmark only if you can trace that same limb and see the rim/body fabric past it, not a projection, an intended move, or hidden anatomy. Include named public views corroborating CURRENT coverage, which can be empty. In evidence write the Korean visual evidence for each counted limb and any uncertainty. The supervisor checks persistence across observations. If all four are visible in two views, hold or ease tension for a short verification. Keep actual sleeve exits and neck passage distinct from elbow coverage."""
STALL_SECONDS = 20 * 60


def failure_mode(milestone, labels, covered):
    if 'grasp_slip' in labels or ('no_progress' in labels and milestone in MILESTONES[2:5]):
        return 'grasp'
    if 'opening_collapsed' in labels:
        return 'opening'
    if milestone in MILESTONES[6:11] and set(labels) & {'no_progress', 'occluded', 'housing_obstruction', 'target_unconfirmed'}:
        seen = set(covered) & {'left_wrist', 'right_wrist'}
        return {'left_wrist': 'right_wrist', 'right_wrist': 'left_wrist'}.get(
            next(iter(seen)) if len(seen)==1 else None, 'wrist_unconfirmed')
    return None


class Progress:
    def __init__(self, goal, now=monotonic):
        self.goal = goal
        self.now = now
        self.last_advance = now()
        self.best = -1
        self.confirmation_step = None
        self.calls_without_advance = 0
        self.failure_mode = None
        self.repeated_failures = 0

    def observe(self, observation, step, labels=()):
        rank = MILESTONES.index(observation['milestone'])
        covered, views = set(observation['covered']), set(observation['views'])
        if (not covered <= set(SITES) or not views <= set(CAMERAS)
                or not isinstance(observation['evidence'], str) or not observation['evidence'].strip()):
            raise ValueError('invalid Atlas visual evidence')
        bilateral = covered == set(SITES) and len(views) >= 2 and rank >= MILESTONES.index('both_elbows')
        if MILESTONES.index('one_wrist') <= rank <= MILESTONES.index('both_elbows'):
            wrists = covered & {'left_wrist', 'right_wrist'}
            elbows = covered & {'left_elbow', 'right_elbow'}
            if bilateral:
                cap = 'both_elbows'
            elif elbows:
                cap = 'one_elbow'
            else:
                cap = ('carried_to_hands', 'one_wrist', 'both_wrists')[len(wrists)]
            rank = min(rank, MILESTONES.index(cap))
        mode = failure_mode(observation['milestone'], labels, covered)
        self.repeated_failures = self.repeated_failures + 1 if mode and mode == self.failure_mode else int(bool(mode))
        self.failure_mode = mode
        now = self.now()
        if rank > self.best:
            self.best, self.last_advance, self.calls_without_advance = rank, now, 0
        else:
            self.calls_without_advance += 1
        reason = None
        if self.goal == 'elbows' and bilateral:
            if self.confirmation_step is not None and step > self.confirmation_step:
                reason = 'bilateral_elbow_visual'
            self.confirmation_step = step
        else:
            self.confirmation_step = None
        age = int(now - self.last_advance)
        if reason is None and age >= STALL_SECONDS and self.calls_without_advance >= 4:
            reason = 'visual_plateau'
        info = dict(step=step, **observation, best_milestone=MILESTONES[self.best],
                    stalled_s=age, decisions_without_advance=self.calls_without_advance,
                    failure_mode=mode, repeated_failures=self.repeated_failures)
        return info, reason
