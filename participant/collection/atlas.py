"""Public-camera visual endpoints for fresh Dressing Atlas collections."""
from time import monotonic

VERSION = 'paired-probe-v2'
TRIAL_BUDGET = 320
STALL_SECONDS = 240
STALL_DECISIONS = 6
SETTLE_STEPS = 2

MILESTONES = ('approach', 'at_table', 'jaw_at_rim', 'first_supported_grasp',
              'two_supported_grasps', 'opening_lifted', 'carried_to_hands',
              'one_wrist', 'both_wrists', 'one_elbow', 'both_elbows',
              'collar_at_crown', 'neck_through', 'one_shoulder', 'both_shoulders')
SITES = ('left_wrist', 'right_wrist', 'left_elbow', 'right_elbow')
CAMERAS = ('overview', 'robot_0_head', 'robot_1_head', 'robot_0_wrist', 'robot_1_wrist')
GATES = {
    'first_supported_grasp': 'One identifiable fold moves with the gripping pads and stays pinched after settling, viewed against the table or other fixed reference.',
    'two_supported_grasps': 'Two distinct garment portions remain supported at their respective pads after the test displacement and settling.',
    'opening_lifted': 'Both supports and two distinct lips remain separated above the table after settling.',
    'carried_to_hands': 'The opening reaches the identifiable hands while both supports persist after motion.',
    'one_wrist': 'Trace the hand along its forearm; the same garment opening visibly passes the identifiable wrist and stays past it.',
    'both_wrists': 'Trace both limbs independently; the corresponding garment lips stay beyond both wrist lines.',
    'one_elbow': 'The traced garment edge is visibly retained beyond an identifiable elbow bend after relaxation.',
    'both_elbows': 'Both traced wrists and both elbow bends remain covered by their respective garment edges after relaxation.',
    'collar_at_crown': 'The actual neckline and crown remain aligned after settling.',
    'neck_through': 'The head emerges through the neckline and remains through after settling.',
    'one_shoulder': 'The collar and fabric remain seated over one identifiable shoulder.',
    'both_shoulders': 'The neckline and fabric remain seated past both identifiable shoulders.',
}
REVIEW_SCHEMA = {
    'type': 'object', 'additionalProperties': False,
    'required': ['verdict', 'views', 'evidence'],
    'properties': {
        'verdict': {'type': 'string', 'enum': ['retained', 'lost', 'uncertain']},
        'views': {'type': 'array', 'items': {'type': 'string', 'enum': list(CAMERAS)}},
        'evidence': {'type': 'string'},
    },
}

SCHEMA = {
    'type': 'object', 'additionalProperties': False,
    'required': ['milestone', 'covered', 'views', 'evidence', 'probe_gate', 'prediction'],
    'properties': {
        'probe_gate': {'type': 'string', 'enum': ['none', *GATES]},
        'prediction': {'type': 'string'},
        'milestone': {'type': 'string', 'enum': list(MILESTONES)},
        'covered': {'type': 'array', 'items': {'type': 'string', 'enum': list(SITES)}},
        'views': {'type': 'array', 'items': {'type': 'string', 'enum': list(CAMERAS)}},
        'evidence': {'type': 'string'},
    },
}
GUIDE = """For atlas_observation report only the CURRENT cloth/body relationship. milestone is the furthest visible attained landmark; use approach until the robot is at the table. For covered, list only individually identifiable anatomical wrists and elbows visibly surrounded by their own side of the shirt. Count a landmark only if you can trace that same limb and see the rim/body fabric past it, not a projection, an intended move, or hidden anatomy. Include named public views corroborating CURRENT coverage, which can be empty. In evidence write the Korean visual evidence for each counted limb and any uncertainty. The supervisor checks persistence across observations. If all four are visible in two views, hold or ease tension for a short verification. Keep actual sleeve exits and neck passage distinct from elbow coverage."""
GUIDE += """ Before acting, select probe_gate and write one SHORT prospective prediction for that NEXT action, with which fold/limb and camera to watch. Use none for approach, straightforward transport and gross positioning. At a new grasp, opening, wrist or elbow test use one bounded 2–5 step action, then two neutral settling steps are added by the supervisor. A separate reviewer receives before/immediate/settled public camera panels. For wrist tests trace the intended hand, wrist line and garment opening; a visible hand or cloth edge alone is insufficient. Once two supports are verified, travel toward the hands promptly. After two failed tests change ONE contact variable and predict the observable effect. Do not request the same already-proven test on ordinary travel. Verify bilateral elbows twice at separate settled boundaries before ending."""


def blinded_probe(factory, frames, gate, prediction, start, immediate, settled):
    if not start < immediate < settled:
        raise ValueError('probe needs three distinct acknowledged boundaries')
    actor = factory(f'probe-{start:06d}-{settled:06d}')
    prompt = (f'Review only these five-view PUBLIC camera mosaics in chronological order: before '
              f'the action, immediately afterward, and after two neutral settling steps. Criterion: '
              f'{GATES[gate]} Prospective prediction: {prediction}. Report retained only if the '
              'criterion is visible and persists in at least two distinct views at settling. '
              'Report lost for visible loss, failed capture or clearly missed passage; uncertain for '
              'occlusion, ambiguous anatomical continuity or inadequate motion. Name the contributing '
              'views and describe the before/immediate/settled evidence in concise Korean.')
    begun = monotonic()
    try:
        result = actor.invoke(prompt, [frames / f'{n:06d}.jpg' for n in (start, immediate, settled)], REVIEW_SCHEMA)
        review = result['decision']
        verdict, views, evidence = review['verdict'], list(dict.fromkeys(review['views'])), review['evidence']
        if (verdict not in ('lost', 'retained', 'uncertain') or not set(views) <= set(CAMERAS)
                or not isinstance(evidence, str) or not evidence.strip()):
            raise ValueError('invalid independent review')
        if verdict == 'retained' and len(views) < 2:
            verdict = 'uncertain'
        return dict(gate=gate, prediction=prediction, verdict=verdict, views=views,
                    evidence=evidence, start_step=start, action_end_step=immediate,
                    settled_step=settled, wall_s=round(monotonic()-begun, 3))
    finally:
        actor.close()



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
        self.goal, self.now = goal, now
        self.last_advance = now()
        self.best = -1
        self.last_step = None
        self.last_probe = None
        self.last_gate_advance_step = None
        self.confirmation_step = None
        self.calls_without_advance = 0
        self.failure_mode = None
        self.repeated_failures = 0
        self.failures = {}

    @property
    def best_milestone(self):
        return MILESTONES[self.best] if self.best >= 0 else None

    def advance(self, rank):
        if rank <= self.best:
            return False
        self.best = rank
        self.last_advance = self.now()
        self.calls_without_advance = 0
        return True

    def observe(self, observation, step, labels=()):
        stage = observation['milestone']
        rank = MILESTONES.index(stage)
        if (not set(observation['covered']) <= set(SITES) or not set(observation['views']) <= set(CAMERAS)
                or not isinstance(observation['evidence'], str) or not observation['evidence'].strip()):
            raise ValueError('invalid Atlas visual evidence')
        # Only preparatory landmarks can advance solely on the action actor's report.
        progressed = self.advance(min(rank, MILESTONES.index('jaw_at_rim')))
        if step != self.last_step and not progressed and step != self.last_gate_advance_step:
            self.calls_without_advance += 1
        self.last_step = step
        gate = observation.get('probe_gate', 'none')
        prediction = observation.get('prediction', '')
        if gate not in ('none', *GATES) or (gate != 'none' and not prediction.strip()):
            raise ValueError('invalid next action test')
        # A claimed new material relation must survive the next physical action and neutral settling.
        if gate == 'none' and stage in GATES and rank > self.best:
            gate, prediction = stage, GATES[stage]
        if (gate in GATES and MILESTONES.index(gate) <= self.best and gate != 'both_elbows'
                and not self.repeated_failures and not failure_mode(stage, labels, observation['covered'])):
            gate = 'none'
        age = int(self.now() - self.last_advance)
        reason = ('visual_plateau' if (self.calls_without_advance >= STALL_DECISIONS or
                  (age >= STALL_SECONDS and self.calls_without_advance >= 2)) else None)
        info = dict(step=step, **observation, best_milestone=self.best_milestone,
                    stalled_s=age, decisions_without_advance=self.calls_without_advance,
                    failure_mode=self.failure_mode, repeated_failures=self.repeated_failures,
                    next_probe=gate, next_prediction=prediction)
        return info, reason

    def record_probe(self, record):
        gate, step = record['gate'], record['settled_step']
        rank = MILESTONES.index(gate)
        family = ('grasp' if gate.endswith('grasp') or gate.endswith('grasps') else
                  'wrist' if 'wrist' in gate else 'elbow' if 'elbow' in gate else gate)
        self.last_probe = record
        if record['verdict'] == 'retained':
            self.failures.pop(family, None)
            self.failure_mode, self.repeated_failures = None, 0
            if self.advance(rank):
                self.last_gate_advance_step = step
            if self.goal == 'elbows' and gate == 'both_elbows':
                if self.confirmation_step == record['start_step'] and step > self.confirmation_step:
                    return 'bilateral_elbow_visual'
                self.confirmation_step = step
            else:
                self.confirmation_step = None
            return None
        self.confirmation_step = None
        self.failures[family] = self.failures.get(family, 0) + 1
        self.failure_mode, self.repeated_failures = family, self.failures[family]
        return 'repeated_probe_failure' if self.repeated_failures >= 3 else None
