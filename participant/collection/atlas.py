"""Public-camera visual endpoints for fresh Dressing Atlas collections."""
from time import monotonic

VERSION = 'skill-reuse-v4'
TRIAL_BUDGET = 320
STALL_SECONDS = 240
STALL_DECISIONS = 6
SETTLE_STEPS = 2
PREPARATION_LIMIT = 3
BASE_RECOVERY_ROUNDS = 2
PARTIAL_GAINS = ('none', 'new_contact', 'support_recovered', 'sightline_cleared',
                 'opening_separated', 'limb_advanced')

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
    'required': ['verdict', 'views', 'evidence', 'partial_gain'],
    'properties': {
        'partial_gain': {'type': 'string', 'enum': list(PARTIAL_GAINS)},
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
GUIDE += """ Before acting, select probe_gate and write one SHORT prospective prediction for that NEXT action, with which fold/limb and camera to watch. Use none for approach, straightforward transport and gross positioning. At a new grasp, opening, wrist or elbow test use one bounded 2–5 step action, then two neutral settling steps are added by the supervisor. A separate reviewer receives before/immediate/settled public camera panels. For wrist tests trace the intended hand, wrist line and garment opening; a visible hand or cloth edge alone is insufficient. Once two supports are verified, travel toward the hands promptly. On a failed test keep the useful support and change one contact or sightline variable in a bounded recovery. Do not request the same already-proven test on ordinary travel. Verify bilateral elbows twice at separate settled boundaries before ending."""


WRIST_GATES = ('one_wrist', 'both_wrists', 'one_elbow', 'both_elbows')
WRIST_RELATIONS = ('cuff_seated', 'overhead_pass', 'loose_drape', 'fingertip_outside',
                   'first_wrist_lost', 'sightline_uncertain')
WRIST_CORRECTIONS = {
    'overhead_pass': 'Keep any seated cuff and good support. Back the free mouth away from the hand. Reopen the yellow lower span and bring the intended sleeve entrance to fingertip height before a short forward test.',
    'loose_drape': 'Unload the loose top panel, trace the real sleeve opening and widen it between the supported edges. Re-align its interior with the fingertip.',
    'fingertip_outside': 'Preserve the seated side and retreat the free mouth just beyond the fingertip. Align the fingertip inside the actual sleeve tunnel before advancing.',
    'first_wrist_lost': 'Stop elbow travel. Preserve any seated side, re-open and reseat the lost wrist; verify both distinct cuff paths again.',
    'sightline_uncertain': 'Hold the good side and change the free pad or approach sightline to expose fingertip, cuff edge, and forearm together.',
}
WRIST_GUIDE = (' At the hand waypoint, widen the visible yellow lower hem between both grippers to expose the opening. '
    'Trace the first reachable hand from fingertip to forearm. Place that fingertip INSIDE the intended sleeve mouth, '
    'then advance the cuff over the hand and confirm a closed fabric rim around its wrist from two public views '
    'after settling. Cloth crossing above a wrist, fingertip contact or loose fabric resting on a wrist fails the test. '
    'Keep that seated side supported while reopening and realigning the other sleeve with its own fingertip. '
    'Prove both wrists through distinct sleeve paths before advancing above the elbows.')
WRIST_PROOF_FIELDS = {
    'sleeve_path': {'type':'string', 'enum':['opening_A', 'opening_B', 'unresolved']},
    'side': {'type': 'string', 'enum': ['left_wrist', 'right_wrist']},
    'views': {'type': 'array', 'items': {'type': 'string', 'enum': list(CAMERAS)}},
    'traced_fingertip_inside_sleeve': {'type': 'boolean'},
    'cuff_encircles_wrist': {'type': 'boolean'}, 'retained_after_settle': {'type': 'boolean'},
    'visual_trace': {'type': 'string'},
}
WRIST_REVIEW = dict(REVIEW_SCHEMA, required=[*REVIEW_SCHEMA['required'], 'wrist_relation', 'wrist_proofs'],
    properties=dict(REVIEW_SCHEMA['properties'], wrist_relation={'type':'string', 'enum':list(WRIST_RELATIONS)},
                    wrist_proofs={'type':'array', 'items':{'type':'object', 'additionalProperties': False,
                    'required':list(WRIST_PROOF_FIELDS), 'properties':WRIST_PROOF_FIELDS}}))


def wrist_side_status(proofs, seated, contributing):
    states = {side: ('seated' if side in seated else 'unconfirmed') for side in ('left_wrist', 'right_wrist')}
    for proof in proofs:
        side, local = proof.get('side'), proof.get('side_relation')
        if side not in states or side in seated:
            continue
        if local == 'sightline_uncertain':
            states[side] = local
        elif (local in ('overhead_pass', 'loose_drape', 'fingertip_outside', 'first_wrist_lost')
              and proof.get('sleeve_path') in ('opening_A', 'opening_B') and proof.get('visual_trace')
              and len(set(proof['views']) & set(contributing)) >= 2):
            states[side] = local
    return states


def localized_wrist_schema():
    fields = dict(WRIST_PROOF_FIELDS, side_relation={'type':'string','enum':list(WRIST_RELATIONS)})
    proofs = {'type':'array','items':{'type':'object','additionalProperties':False,
              'required':list(fields),'properties':fields}}
    return dict(WRIST_REVIEW, properties=dict(WRIST_REVIEW['properties'],wrist_proofs=proofs))


def grounded_wrists(review, gate):
    relation = review['wrist_relation']
    if relation not in WRIST_RELATIONS:
        raise ValueError('invalid wrist passage classification')
    seated = {}
    contributing = set(review['views'])
    for proof in review['wrist_proofs']:
        views = set(proof['views'])
        if (proof['side'] in ('left_wrist', 'right_wrist') and proof.get('side_relation','cuff_seated') == 'cuff_seated'
                and proof.get('sleeve_path') in ('opening_A','opening_B') and
                len(views) >= 2 and views <= contributing and
                all(proof.get(k) is True for k in ('traced_fingertip_inside_sleeve', 'cuff_encircles_wrist',
                                                   'retained_after_settle')) and proof['visual_trace'].strip()):
            seated[proof['side']] = proof['sleeve_path']
    if len(seated) == 2 and len(set(seated.values())) != 2:
        seated.clear()
    enough = len(seated) >= (1 if gate == 'one_wrist' else 2)
    verdict = review['verdict']
    if relation in ('overhead_pass', 'loose_drape', 'fingertip_outside', 'first_wrist_lost'):
        verdict = 'lost'
    elif verdict == 'retained' and (relation != 'cuff_seated' or not enough):
        verdict = 'uncertain'
        if relation == 'cuff_seated':
            relation = 'sightline_uncertain'
    side_status = wrist_side_status(review['wrist_proofs'], seated, contributing)
    return dict(verdict=verdict, wrist_relation=relation, wrist_proofs=review['wrist_proofs'],
                seated_wrists=sorted(seated), wrist_side_status=side_status)


def blinded_probe(factory, frames, gate, prediction, start, immediate, settled, *, wrist_proof=False,
                  localized_sides=False, presentation=False, wrist_micro=False):
    if not start < immediate < settled:
        raise ValueError('probe needs three distinct acknowledged boundaries')
    actor = factory(f'probe-{start:06d}-{settled:06d}')
    criterion = ('The SAME two identifiable folds continue to travel with their respective closed pads relative '
                 'to a fixed reference as the robots move toward the hands. Both remain supported and the '
                 'span stays open at settling. Reaching the hands is assessed separately.'
                 if gate == 'transport_support' else GATES.get(gate))
    if presentation:
        from participant.collection import atlas_presentation
        if gate == atlas_presentation.FACTOR:
            criterion = atlas_presentation.CRITERION
    if not criterion:
        raise ValueError('unknown review criterion')
    prompt = (f'Review only these five-view PUBLIC camera mosaics in chronological order: before '
              f'the action, immediately afterward, and after two neutral settling steps. Criterion: '
              f'{criterion} Prospective prediction: {prediction}. Report retained only if the '
              'criterion is visible and persists in at least two distinct views at settling. '
              'Report lost for visible loss, failed capture or clearly missed passage; uncertain for '
              'occlusion, ambiguous anatomical continuity or inadequate motion. Name the contributing '
              'views and describe before/immediate/settled evidence in concise Korean. partial_gain means '
              'a specific physical or visibility change persisting at the settled frame versus the before '
              'frame. Use none for motion or occlusion with no identifiable improvement. You may report '
              'partial progress without confirming the full target.')
    if wrist_proof:
        prompt += WRIST_GUIDE + (' Identify independently for each anatomical side which distinct sleeve mouth '
            'contains its fingertip, and which cuff surrounds its wrist after settling. Label the two different sleeve mouths opening_A and opening_B within this review. Specify the two views '
            'actually corroborating each side. If an already seated wrist leaves its cuff, report '
            'first_wrist_lost. Use overhead_pass for fabric crossing above the wrist, loose_drape for fabric '
            'resting atop without an encircling cuff, fingertip_outside for a visible missed sleeve, and '
            'sightline_uncertain for unresolved geometry. Include seated contralateral proof even on a miss.')
    schema = WRIST_REVIEW if wrist_proof else REVIEW_SCHEMA
    if wrist_proof and localized_sides:
        schema = localized_wrist_schema()
        prompt += (' In each side record side_relation only for that exact traced side. If one wrist is '
                   'outside and the other is hidden, mark the hidden side sightline_uncertain.')
    if presentation:
        schema = atlas_presentation.attach_schema(schema, CAMERAS)
        prompt += (' Assess the separate bilateral_presentation field in these same frames. '
                   + atlas_presentation.CRITERION)
    if wrist_micro:
        from participant.collection import atlas_wrist_micro as micro
        schema = dict(schema, required=[*schema['required'],*micro.CUE_FIELDS],
                      properties=dict(schema['properties'],**micro.CUE_FIELDS))
        prompt += micro.REVIEW_PROMPT
        if wrist_proof:
            from copy import deepcopy
            from participant.collection import atlas_wrist_candidates as candidates
            schema = deepcopy(schema)
            schema['properties'].update(candidates.FIELDS)
            schema['required'].extend(candidates.FIELDS)
            prompt += candidates.GUIDE
            proof = schema['properties']['wrist_proofs']['items']
            proof['properties']['correct_anatomical_sleeve'] = {'type':'boolean'}
            proof['required'].append('correct_anatomical_sleeve')
            prompt += ' Trace each sleeve to its own garment shoulder and assign correct_anatomical_sleeve accordingly.'
    begun = monotonic()
    try:
        result = actor.invoke(prompt, [frames / f'{n:06d}.jpg' for n in (start, immediate, settled)], schema)
        review = result['decision']
        verdict, views, evidence = review['verdict'], list(dict.fromkeys(review['views'])), review['evidence']
        if (verdict not in ('lost', 'retained', 'uncertain') or not set(views) <= set(CAMERAS)
                or not isinstance(evidence, str) or not evidence.strip()):
            raise ValueError('invalid independent review')
        gain = review.get('partial_gain', 'none')
        if gain not in PARTIAL_GAINS:
            raise ValueError('invalid partial gain')
        if verdict == 'retained' and len(views) < 2:
            verdict = 'uncertain'
        result = dict(gate=gate, prediction=prediction, verdict=verdict, views=views,
                    partial_gain=gain if views else 'none',
                    evidence=evidence, start_step=start, action_end_step=immediate,
                    settled_step=settled, wall_s=round(monotonic()-begun, 3))
        if wrist_proof:
            if wrist_micro:
                review = dict(review,wrist_proofs=[p for p in review['wrist_proofs']
                    if p.get('side_relation') != 'cuff_seated' or p.get('correct_anatomical_sleeve') is True])
            result.update(grounded_wrists(dict(review, verdict=verdict), gate))
        if wrist_micro:
            sides = list(dict.fromkeys(review['safe_next_sides']))
            if not set(sides) <= set(micro.SIDES) or review['contact_issue'] not in micro.CUE_FIELDS['contact_issue']['enum']:
                raise ValueError('invalid settled wrist microstep cue')
            clear = [side for side in sides if side not in result.get('seated_wrists',())]
            result.update(contact_issue=review['contact_issue'],safe_next_sides=clear if len(views)>=2 else [])
            if wrist_proof:
                result.update(candidate_sides=review['candidate_sides'],candidate_basis=review['candidate_basis'])
        if presentation:
            result['bilateral_presentation'] = atlas_presentation.grounded(review['bilateral_presentation'], CAMERAS)
        return result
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
        self.recovery = {}
        self.restorations = set()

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

    def begin_recovery(self, gate, trigger, step):
        if self.recovery.get('active'):
            return
        if gate in ('first_supported_grasp', 'two_supported_grasps'):
            instruction = '확실한 지지를 유지하고 접근 각도·천 위치·턱 정렬 중 하나를 바꾼 뒤 시험 변위로 재파지를 확인한다.'
        elif 'wrist' in gate or 'elbow' in gate:
            instruction = '반대쪽 지지를 유지하고 손과 같은 소매 끝이 함께 보이는 시야를 확보한 뒤 짧게 전진해 확인한다.'
        else:
            instruction = '남은 지지를 유지하고 접근 방향이나 장력을 바꾼 뒤 같은 가장자리의 이동과 정착을 확인한다.'
        if trigger == 'uncertain':
            instruction += ' 가려진 접촉은 다른 시야에서 먼저 확인한다.'
        self.recovery = dict(active=True, gate=gate, trigger=trigger, start_step=step,
                             round=1, max_rounds=BASE_RECOVERY_ROUNDS, setup_used=0,
                             setup_limit=PREPARATION_LIMIT, last_status='preparing',
                             last_verdict=trigger if trigger in ('uncertain', 'lost') else None,
                             partial_gain='none', instruction=instruction)

    def recovery_prompt(self):
        r = self.recovery
        if not r.get('active'):
            return ''
        remaining = r['setup_limit'] - r['setup_used']
        if r['setup_used'] == 0:
            action = ('Prepare a materially changed contact or sightline now. Stabilize the good side. '
                      'Use probe_gate=none for this preparatory adjustment.')
        elif remaining == 0:
            action = f"Now command a physical proof displacement for {r['gate']}. Explicitly predict its result."
        else:
            action = (f"Make the proof displacement for {r['gate']} when ready, or use at most "
                      f"{remaining} more setup actions to align, open/close, or regrasp.")
        return (f"\nRecovery round {r['round']}/{r['max_rounds']}, target {r['gate']}: "
                + r['instruction'] + ' ' + action)

    def note_setup(self):
        if self.recovery.get('active'):
            self.recovery['setup_used'] += 1
            self.recovery['last_status'] = 'preparing'

    def reserve(self, gate, prediction, steps, remaining):
        """Leave room for a physical action and neutral confirmation at the matched transition cap."""
        if self.recovery.get('active') and remaining <= SETTLE_STEPS + 1:
            gate = self.recovery['gate']
            prediction = GATES[gate]
        if gate != 'none':
            steps = min(steps, 5, max(1, remaining - SETTLE_STEPS))
            if self.recovery.get('active'):
                self.recovery['last_status'] = 'checking'
        elif self.recovery.get('active'):
            # Approach travel remains fast; corrections near cloth or limbs stay short.
            steps = min(steps, 12 if self.best < MILESTONES.index('jaw_at_rim') else 5,
                        max(1, remaining - SETTLE_STEPS - 1))
        return gate, prediction, steps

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
                and not self.recovery.get('active') and not self.repeated_failures and not failure_mode(stage, labels, observation['covered'])):
            gate = 'none'
        age = int(self.now() - self.last_advance)
        soft_stall = (self.calls_without_advance >= STALL_DECISIONS or
                      (age >= STALL_SECONDS and self.calls_without_advance >= 2))
        regression = ('grasp_slip' in labels or 'opening_collapsed' in labels or
                      (rank < self.best and 'recovery' in labels))
        if regression or soft_stall:
            if regression and self.best >= MILESTONES.index('first_supported_grasp'):
                if 'grasp_slip' in labels:
                    target = 'two_supported_grasps' if self.best >= MILESTONES.index('two_supported_grasps') else 'first_supported_grasp'
                elif 'opening_collapsed' in labels:
                    target = 'opening_lifted'
                else:
                    target = self.best_milestone
            elif gate in GATES:
                target = gate
            else:
                next_rank = max(self.best + 1, MILESTONES.index('first_supported_grasp'))
                target = MILESTONES[min(next_rank, len(MILESTONES) - 1)]
            self.begin_recovery(target, 'regression' if regression else 'plateau', step)
        r = self.recovery
        if r.get('active'):
            if r['setup_used'] == 0 or (gate != r['gate'] and r['setup_used'] < r['setup_limit']):
                gate = 'none'
            else:
                if gate != r['gate']:
                    prediction = GATES[r['gate']]
                gate = r['gate']
        info = dict(step=step, **observation, best_milestone=self.best_milestone,
                    stalled_s=age, decisions_without_advance=self.calls_without_advance,
                    failure_mode=self.failure_mode, repeated_failures=self.repeated_failures,
                    recovery=dict(r), next_probe=gate, next_prediction=prediction)
        return info, None

    def record_probe(self, record):
        gate, step = record['gate'], record['settled_step']
        rank = MILESTONES.index(gate)
        family = ('grasp' if gate.endswith('grasp') or gate.endswith('grasps') else
                  'wrist' if 'wrist' in gate else 'elbow' if 'elbow' in gate else gate)
        self.last_probe = record
        r = self.recovery
        if record['verdict'] == 'retained':
            self.failure_mode, self.repeated_failures = None, 0
            advanced = self.advance(rank)
            if advanced:
                self.last_gate_advance_step = step
                self.restorations.clear()
            if r.get('active') and gate == r['gate']:
                # Regaining a lost support is meaningful even when the best-ever rank is unchanged.
                # A repeated restoration of the same gate does not reset the soft-stall clock again.
                if not advanced and gate not in self.restorations:
                    self.last_advance, self.calls_without_advance = self.now(), 0
                    self.last_gate_advance_step = step
                self.restorations.add(gate)
                r.update(active=False, last_status='restored', last_verdict='retained',
                         partial_gain=record.get('partial_gain', 'none'))
            if self.goal == 'elbows' and gate == 'both_elbows':
                if self.confirmation_step == record['start_step'] and step > self.confirmation_step:
                    return 'bilateral_elbow_visual'
                self.confirmation_step = step
            else:
                self.confirmation_step = None
            return None
        self.confirmation_step = None
        self.failure_mode = family
        if not r.get('active'):
            self.repeated_failures = 1
            self.begin_recovery(gate, record['verdict'], step)
            return None
        self.repeated_failures += 1
        gain = record.get('partial_gain', 'none')
        r.update(last_verdict=record['verdict'], partial_gain=gain)
        if gain != 'none':
            r['max_rounds'] = BASE_RECOVERY_ROUNDS + 1
        if r['round'] >= r['max_rounds']:
            r.update(active=False, last_status='exhausted')
            return 'recovery_exhausted'
        r.update(round=r['round'] + 1, setup_used=0, last_status='retry')
        return None
