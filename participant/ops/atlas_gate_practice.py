"""Practice one next dressing milestone from a separately validated, unscored slot."""
import argparse
from copy import deepcopy
from contextlib import contextmanager
import fcntl
import itertools
import json
from pathlib import Path
import tempfile
import time

import h5py
import numpy as np

from participant.collection import atlas_presentation, atlas_skills, atlas_wrist_micro as micro, named_actions
from participant.collection import atlas_forearm_draw as forearm
from participant.collection.atlas import CAMERAS, GATES, MILESTONES, blinded_probe
from participant.collection.boundary import CONTRACT, validate_action
from participant.collection.checkpoint import sha256, verify_checkpoint
from participant.collection.codex_client import prepare_observation
from participant.collection.validate_capture import validate_capture
from participant.ops import atlas_restore_practice as practice
from participant.ops.atlas_groups import PILOT2_RUN

MAX_DECISIONS = 4
MAX_ACTION_STEPS = 5
MAX_TRANSPORT_STEPS = 12
SETTLE = 2
HORIZON = (MAX_DECISIONS - 1) * (MAX_TRANSPORT_STEPS + SETTLE) + MAX_ACTION_STEPS + SETTLE + 1
GATE_ORDER = tuple(g for g in MILESTONES if g in GATES)
VELOCITY_LIMIT = .30
ANCHORED_RIGHT_CUFF = 'anchored_right_cuff'
PILOT2_STEP = 698
PILOT2_KIND = 'pilot2_historical_replay'
PILOT2_DERIVED = 'pilot2_stabilized_descendant'
# Member digests from the checksum-verified private Pilot 2 episode and frame archive.
PILOT2_POLICY_SHA = '3b2afa183e45f0cf5d9cc0e6d2fd323a57e1b31285e8f3b14ce43c008267eb64'
PILOT2_FRAME_SHA = '9e5b21da2af1d73e56e5e6e130e6ef0dce935e37483f4acca55fa52a2cd1a74f'
DRESSED = 'full_dressing_visual'
DRESSED_STEPS = 10
DRESSED_CRITERION = ('Maintain each hand and wrist outside its anatomically correct, distinct sleeve, both upper arms covered, head '
                     'and neck out of the true collar, and the V-neck facing forward, simultaneously for 0.5 s. '
                     'If already arranged correctly, keep all commands neutral and observe the sustained state.')
DRESSED_ITEMS = ('hands_out_distinct_sleeves', 'left_upper_arm', 'right_upper_arm', 'head_neck_out', 'v_neck_forward')
RIGHT_CUFF_GUIDE = (
    'Keep the far supported fold stationary with robot_1: set all nine robot_1 commands to zero throughout. '
    'Keep both grips closed. Use the head and wrist images to trace the two lips of the true right sleeve '
    'and the right fingertips. The yellow lower hem can remain below the fist while the fingertips are outside. '
    'If the lips are occluded, choose a supported oblique sightline with robot_0 before attempting entry. '
    'Bring only the near lip in front of the fingertips with slack and open it laterally. Guide the visible '
    'fingertips between the lips before advancing the same cuff past the wrist. Verify that the cuff '
    'encircles the right wrist after settling from two views. If the anchor slips or the true opening '
    'cannot be approached with a changed action, return continue=false.'
)
PROPERTIES = {
    'continue': {'type': 'boolean'},
    'source_contact': {'type': 'string', 'enum': ['retained', 'lost', 'uncertain']},
    'views': {'type': 'array', 'items': {'type': 'string', 'enum': list(CAMERAS)}},
    'reason': {'type': 'string'}, 'prediction': {'type': 'string'},
    'proof_robot': {'type': 'integer', 'minimum': 0, 'maximum': 1},
    'steps': {'type': 'integer', 'minimum': 2, 'maximum': MAX_ACTION_STEPS}, 'action': {},
}
SCHEMA = named_actions.response_schema({'type': 'object', 'additionalProperties': False,
                                        'properties': PROPERTIES, 'required': list(PROPERTIES)})
for row in SCHEMA['properties']['action']['properties'].values():
    for channel, limits in row['properties'].items():
        if channel != 'gripper':
            limits.update(minimum=-VELOCITY_LIMIT, maximum=VELOCITY_LIMIT)


def next_gate(gate):
    if gate not in GATE_ORDER or gate == GATE_ORDER[-1]:
        return None
    return GATE_ORDER[GATE_ORDER.index(gate) + 1]


def candidates():
    reports = (*practice.PRACTICE.glob('atlas-demo*-a*/*/report.json'),
               *practice.PRACTICE.glob('atlas-demo*-a*/*/stabilized/report.json'))
    eligible = []
    ledger = practice.OUT / 'atlas/campaign.json'
    # The foreground right lane owns this parent/target for the duration of its allocation.
    lanes = practice.read(ledger).get('lanes', []) if ledger.is_file() else []
    used = {(r.get('source_slot_sha256'), r.get('target_gate')) for r in lanes if r.get('start_mode') == 'checkpoint'}
    for previous in (*practice.PRACTICE.glob('atlas-demo*-a*/*/next-*/report.json'),
                     *practice.PRACTICE.glob('atlas-demo*-a*/*/stabilized/next-*/report.json')):
        attempt = practice.read(previous)
        used.add((attempt.get('source_slot_sha256'), attempt.get('target')))
    for path in reports:
        row = practice.read(path)
        gate = row.get('gate')
        target = next_gate(gate)
        if row.get('status') != 'validated' or not target or not row.get('public_pose', {}).get('reference'):
            continue
        if (row.get('slot_sha256'), target) in used:
            continue
        eligible.append((-GATE_ORDER.index(gate), row['source_run'], str(path)))
    if eligible:
        return Path(min(eligible)[2])
    return None


def earned_candidate(*, conditioned=False, continuation_only=False):
    paths = list((practice.OUT / 'atlas-continuations').glob('atlas-demo*-a*/report.json'))
    if not continuation_only:
        paths.extend(practice.PRACTICE.glob('atlas-demo*-a*/*/next-*/report.json'))
        paths.extend(practice.PRACTICE.glob('atlas-demo*-a*/*/stabilized/next-*/report.json'))
    earned = []
    for path in paths:
        row = practice.read(path)
        if (row.get('status') != 'retained' or row.get('capture_qc') is not True or not row.get('finished_utc')
                or row['target'] not in GATE_ORDER):
            continue
        gate, run = row['target'], row['source_run']
        sha = row['acquired_checkpoint']['slot_sha256']
        folder = practice.PRACTICE / run / f'earned-{gate}-{sha[:16]}'
        if conditioned:
            parent = folder / 'report.json'
            if not parent.exists() or not practice.needs_conditioning(practice.read(parent)):
                continue
            folder = folder / 'stabilized'
        dest = folder / 'report.json'
        if gate in GATE_ORDER and practice.pending(dest):
            earned.append((-GATE_ORDER.index(gate), run, gate, path))
    if earned:
        _, run, gate, path = min(earned)
        return run, gate, path
    return None


def verify_pilot_source(path, source, slot, *, historical_evidence=False):
    from participant.ops.atlas_continuation import qualified_parent, wrist_proof_matches
    if historical_evidence:
        if (source['status'] != 'uncertain' or source['source_kind'] != PILOT2_KIND or not source.get('finished_utc')
                or not wrist_proof_matches(source)):
            raise ValueError('Pilot 2 lineage needs the reviewed historical source')
    elif not qualified_parent(source):
        raise ValueError('Pilot 2 requires anatomically verified sleeve retention')
    kind = source['source_kind']
    if kind in ('earned_practice_slot', 'stabilized_earned_slot'):
        training = practice.OUT / source['parent_training_report']
        if (training.resolve() != training or training.parent.parent != practice.OUT / 'atlas-continuations'
                or not practice.RUN.fullmatch(training.parent.name) or training.name != 'report.json'
                or sha256(training) != source['parent_training_sha256']):
            raise ValueError('invalid Pilot 2 descendant trajectory')
        trial = practice.read(training)
        upstream = practice.OUT / trial['parent_report']
        if (trial['run_id'] != training.parent.name or trial['source_run'] != PILOT2_RUN
                or trial['status'] != 'retained' or trial['capture_qc'] is not True
                or trial['target'] != source['gate'] or next_gate(trial['source_gate']) != source['gate']
                or sha256(upstream) != trial['parent_report_sha256']
                or upstream.resolve() != upstream or practice.PRACTICE / PILOT2_RUN not in upstream.parents):
            raise ValueError('invalid Pilot 2 descendant parent')
        predecessor = practice.read(upstream)
        if (predecessor['gate'] != trial['source_gate'] or predecessor['slot_sha256'] != trial['source_slot_sha256']
                or trial['acquired_checkpoint']['slot_sha256'] != (source['parent_slot_sha256']
                if kind == 'stabilized_earned_slot' else source['slot_sha256'])):
            raise ValueError('Pilot 2 earned slot differs from its parent')
        source_report(upstream)
        return
    attempt = source.get('attempt', 1)
    if type(attempt) is not int or attempt < 1:
        raise ValueError('invalid Pilot 2 registration attempt')
    work = path.parent if attempt == 1 else path.parent / f'retry-{attempt:03d}'
    original_report = practice.PRACTICE / PILOT2_RUN / 'one_wrist-000698/report.json'
    derived = kind == PILOT2_DERIVED
    step = source['checkpoint_step']
    key = f'milestone-one_wrist-{step:06d}'
    if (source['gate'] != 'one_wrist' or source['settled_step'] != PILOT2_STEP
            or slot != work / 'replay/checkpoints' / key / ('slot_'+key+'.npz')):
        raise ValueError('unrecognized Pilot 2 registration')
    if derived:
        parent = practice.read(original_report)
        conditioning = source.get('conditioning') or []
        if (path != original_report.parent/'stabilized/report.json' or source['registration_reference'] != 'new_conditioned_boundary'
                or not conditioning or conditioning[-1]['step'] != step or conditioning[-1]['quiet_blocks'] < 2
                or not 0 < step <= practice.MAX_EXTRA_NEUTRAL or source['parent_report'] != original_report.relative_to(practice.OUT).as_posix()
                or source['parent_report_sha256'] != sha256(original_report) or source['parent_slot_sha256'] != parent['slot_sha256']
                or source['slot_sha256'] == parent['slot_sha256'] or source['pilot_source'] != parent['pilot_source']
                or source['replay_lineage'] != parent['replay_lineage'] or not practice.within_pose_limit(source['parent_restore_repeatability'])):
            raise ValueError('Pilot 2 conditioned boundary differs from its reviewed parent')
        parent_slot = practice.OUT / Path(parent['slot_path']).relative_to('/output')
        verify_pilot_source(original_report,parent,parent_slot,historical_evidence=True)
        original_receipt = verify_checkpoint(parent_slot,source_group=PILOT2_RUN)
        if (original_receipt['slot_sha256'] != parent['slot_sha256'] or original_receipt['observation_step'] != PILOT2_STEP
                or sha256(parent_slot.parent/'receipt.json') != parent['slot_receipt_sha256']):
            raise ValueError('Pilot 2 historical held receipt mismatch')
    elif kind != PILOT2_KIND or path != original_report or step != PILOT2_STEP:
        raise ValueError('unrecognized Pilot 2 historical boundary')
    receipt = practice.read(practice.ROOT / 'docs/active/20261125-demo1-18-private-backup.json')
    original = next(row for row in receipt['runs'] if row['run_id'] == PILOT2_RUN)
    expected = dict(dataset='phyrc-dressing-pilot-45', demo=2, source_run=PILOT2_RUN, source_step=PILOT2_STEP,
                    repo_id=receipt['repo_id'], revision=receipt['revision'], archive_sha256=original['archive']['sha256'],
                    frames_sha256=original['review_frames']['sha256'], manifest_sha256=original['manifest_sha256'],
                    source_commit='275ef4b57458e2bdc86014677c3caaee1dff971d', policy_sha256=PILOT2_POLICY_SHA,
                    validated_transitions=original['qc']['transitions'], source_frame_sha256=PILOT2_FRAME_SHA)
    lineage = source['replay_lineage']
    if (not original['qc']['quality_passed'] or any(source['pilot_source'].get(k) != v for k, v in expected.items())
            or lineage['parent_attempt'] != PILOT2_RUN or lineage['source_group'] != PILOT2_RUN
            or lineage['source_steps'] != expected['validated_transitions'] or lineage['replay_steps'] != PILOT2_STEP
            or lineage['source_policy_sha256'] != PILOT2_POLICY_SHA
            or source['public_frame_sha256']['source.jpg'] != PILOT2_FRAME_SHA
            or source['review']['same_contact'] != 'retained' or source['review']['after_motion'] != 'retained'
            or len(set(source['review']['views']) & set(CAMERAS)) < 2):
        raise ValueError('Pilot 2 replay differs from pinned source')
    if not historical_evidence:
        if (not derived and not practice.within_pose_limit(source['original_to_replayed'])
                or practice.classify(source['review'],source['reset_drift'],source['probe_motion'],
                                     np.asarray(source['probe_action'])[:,3]>0) != 'validated'):
            raise ValueError('Pilot 2 boundary failed physical pose or lift registration')
    filenames = ['source.jpg', 'replayed.jpg', 'restored.jpg', 'moved.jpg', 'settled.jpg']
    if derived:
        filenames.append('precondition.jpg')
    for name in filenames:
        frame = path.parent / name
        if frame.is_symlink() or sha256(frame) != source['public_frame_sha256'][name]:
            raise ValueError('Pilot 2 validation camera checksum mismatch')


def source_report(path, *, terminal_source=False):
    path = path.absolute()
    relative = path.relative_to(practice.PRACTICE)
    if (path.resolve() != path or len(relative.parts) not in (3, 4) or relative.parts[-1] != 'report.json'
            or not (practice.RUN.fullmatch(relative.parts[0]) or relative.parts[0] == PILOT2_RUN)
            or (len(relative.parts) == 4 and relative.parts[2] != 'stabilized')):
        raise ValueError('invalid source report path')
    source = practice.read(path)
    gate = source['gate']
    directory = f"{gate}-{source['settled_step']:06d}"
    if source.get('source_kind') in ('earned_practice_slot', 'stabilized_earned_slot'):
        identity = source['parent_slot_sha256'] if source['source_kind'] == 'stabilized_earned_slot' else source['slot_sha256']
        directory = f'earned-{gate}-{identity[:16]}'
    usable = next_gate(gate) or (terminal_source and gate == 'both_shoulders')
    if (source['status'] != 'validated' or not usable or source['fresh_evaluation'] is not False
            or source['source_run'] != relative.parts[0] or relative.parts[1] != directory):
        raise ValueError('source is not a validated reusable practice start')
    slot = practice.OUT / Path(source['slot_path']).relative_to('/output')
    if source['source_run'] == PILOT2_RUN:
        verify_pilot_source(path, source, slot)
    receipt = verify_checkpoint(slot, source_group=source['source_run'])
    if (receipt['slot_sha256'] != source['slot_sha256'] or sha256(slot.parent / 'receipt.json') != source['slot_receipt_sha256']
            or receipt['observation_step'] != source['checkpoint_step']):
        raise ValueError('parent practice slot provenance mismatch')
    return source


def action_limit(gate, index):
    return MAX_TRANSPORT_STEPS if gate == 'carried_to_hands' and index < MAX_DECISIONS - 1 else MAX_ACTION_STEPS


def checked_action(decision, gate, index=0, method=None):
    if decision['source_contact'] != 'retained' or not decision['continue']:
        return None
    if len(set(decision['views']) & set(CAMERAS)) < 2 or not decision['prediction'].strip():
        return None
    action = validate_action(named_actions.pack(decision['action']), decision['steps'])
    if (not 2 <= decision['steps'] <= action_limit(gate, index) or np.max(np.abs(action[:, :8])) > VELOCITY_LIMIT + 1e-6
            or (not np.any(action[:, :8]) and not (gate == DRESSED and not np.any(action)))):
        raise ValueError('practice motion exceeds the bounded action schema or has zero displacement command')
    if method == ANCHORED_RIGHT_CUFF and (np.any(action[1]) or action[0, 8] < 0):
        raise ValueError('right cuff practice must keep robot_1 stationary and both grips closed')
    if gate in ('opening_lifted', 'carried_to_hands', atlas_presentation.FACTOR) and np.any(action[:, 8] < -.5):
        raise ValueError('practice action would release a verified support during an opening/transport test')
    return action


def actor_prompt(gate, target, method=None, *, wrist_micro=False, continuous=False):
    if target == DRESSED:
        goal = DRESSED_CRITERION
    else:
        goal = atlas_presentation.CRITERION if target == atlas_presentation.FACTOR else GATES[target]
    if target == atlas_presentation.FACTOR:
        goal += (' Use the validated hand waypoint to present the supported lower hem across BOTH anatomical '
                 'wrist lines before threading either arm. Preserve both supports and the continuous lower hem. '
                 'Do not attempt threading, the collar, neck, or shoulders in this pilot.')
    if method == ANCHORED_RIGHT_CUFF:
        goal += ' ' + RIGHT_CUFF_GUIDE
    travel = (' For carried_to_hands only, use a supported 6–12 step setup displacement for visible long transit '
              'when needed. End with a 2–5 step motion test of both supports and the hand relationship.' if target == 'carried_to_hands' else '')
    budget = ('Start each new supported direction with a 1–2-step probe. Continue after independently retained progress; '
              'extend a draw to 3–4 steps only when the current controller limit permits. ' if continuous else
              'At most eight decisions. Use only 1–2 steps on a single axis at up to 0.12 or a stationary observation. '
              if wrist_micro else 'Maximum four action decisions. Use 2–5 steps, normalized velocities within ±0.30. ')
    objective='Current anatomical target in the continuing demonstration' if continuous else 'This short isolated practice must achieve ONE next goal'
    return (f'You control two physical simulated dressing robots using only the designated public cameras, '
            f'depth and robot states. The shared long-term task is stable bilateral wrist/elbow coverage, then '
            f'neck and both shoulders. {objective}: {goal} '
            f'The proposed starting relationship is: {GATES[gate]} Recheck this in CURRENT images before each '
            'action; name two camera views where support is evidenced, or return continue=false if lost/unsafe. '
            'Keep existing useful grasps. Trace identifiable folds and the garment opening. A closed jaw, color '
            'overlap, or a past image is insufficient. The first five images are the current robot cameras in '
            'the stated order. One historical panel from the source may follow on the first call only. '
            'Choose an actionable, prospective physical test. Predict in Korean which tracked edge or limb '
            f'will move and where it will stay after relaxation. {budget}Small supported lift or separation may be '
            'sufficient. Avoid large unsupported excursions. Do not release established supports while opening '
            'or transporting. Return named per-robot actions. Neutral gripper preserves intent; above 0.5 closes, '
            'below -0.5 opens. The supervisor adds two neutral steps and independently tests this goal. '
            'Use proof_robot for the specific pad supplying new lift proof if the goal is grasp acquisition. '
            'Use continue=false when a bounded safe new test is no longer possible.' + travel)


def dressed_review(folder, start, immediate, settled, duration):
    """Review every observation across the final hold; never award official component points."""
    if settled - immediate != DRESSED_STEPS or duration < 0.5 - 1e-5:
        raise ValueError('final hold needs ten acknowledged 20 Hz transitions')
    views = {'type':'array', 'items':{'type':'string', 'enum':list(CAMERAS)}}
    proof = {'type':'object', 'additionalProperties':False, 'required':['verdict','views','evidence'],
             'properties':{'verdict':{'type':'string','enum':list(practice.VERDICTS)}, 'views':views,
                           'evidence':{'type':'string'}}}
    schema = {'type':'object', 'additionalProperties':False, 'required':list(DRESSED_ITEMS),
              'properties':{k:proof for k in DRESSED_ITEMS}}
    frames = [folder / 'frames' / f'{n:06d}.jpg' for n in range(immediate, settled+1)]
    prompt = (DRESSED_CRITERION + ' Each panel is one consecutive 20 Hz five-view observation of the hold, '
              'in order from onset to end. Retained requires the component throughout this same interval in '
              'at least two named views. Trace both hands through distinct cuffs and the collar around the '
              'neck. Record lost for visible failure and uncertain for insufficient evidence. Explain in Korean.')
    actor = practice.make_actor(folder / f'final-review-{settled:06d}')
    try:
        result = actor.invoke(prompt, frames, schema)['decision']
    finally:
        actor.close()
    for key in DRESSED_ITEMS:
        component = result[key]
        names = set(component['views'])
        if not names <= set(CAMERAS) or not component['evidence'].strip() or component['verdict'] not in practice.VERDICTS:
            raise ValueError('invalid final visual component')
        if component['verdict'] == 'retained' and len(names) < 2:
            component['verdict'] = 'uncertain'
    verdicts = {item['verdict'] for item in result.values()}
    verdict = 'lost' if 'lost' in verdicts else ('retained' if verdicts == {'retained'} else 'uncertain')
    return dict(gate=DRESSED, verdict=verdict, start_step=start, action_end_step=immediate, settled_step=settled,
                views=sorted({view for item in result.values() for view in item['views']}), components=result,
                hold_seconds=duration, evidence=' '.join(item['evidence'] for item in result.values()))


def write_report(folder, report, on_update=None):
    if report.get('timed_activity') != report.get('activity'):
        report['timed_activity'] = report['activity']
        report['activity_since'] = practice.now()
    practice.write(folder / 'report.json', report)
    if on_update is not None:
        on_update(report)


def wait_for_same_frame_plan(folder,report,sim,obs,step,since,planned_at,on_update):
    """Rate-limit invalid or declined proposals without advancing an acknowledged native boundary."""
    check_at=time.monotonic()
    interval=min(120., 15.+max(0.,check_at-since)/4)
    ready_at=planned_at+interval
    report['activity']='replanning_on_same_frame'
    write_report(folder,report,on_update)
    while True:
        practice.check_window()
        if (folder/'stop-prefix').exists():
            raise practice.WindowClosed('campaign_drain_requested')
        remaining=ready_at-time.monotonic()
        if remaining<=0:
            break
        time.sleep(min(2.,remaining))
    # Read the native cached observation to keep the input watchdog alive during long replanning.
    reply=sim.dispatch('observe',{})
    if sim.observation_step!=step or reply['simulation_time_s']!=obs['simulation_time_s']:
        raise RuntimeError('Same-frame replanning changed the native boundary')
    return reply


ALIGN_GRIPPER = 'align_gripper'
SHOULDER_SEQUENCE = {
    'left_wrist': ['Pull the supported garment toward the wearer’s left shoulder.'],
    'right_wrist': ['Nudge the working gripper slightly toward the visible right arm ahead.',
                    'Pull the supported garment toward the wearer’s right shoulder.'],
}


def active_motion_stages(report, completed_side=None):
    stages_by_side = {}
    for side, stages in report.get('shoulder_pending', {}).items():
        remaining = stages[1:] if side == completed_side else stages
        if remaining:
            stages_by_side[side] = remaining[0]
    return stages_by_side


def blocked_draw_direction(review, before, moved, settled, max_steps):
    """Confirm a full joint draw command made neither target motion nor fabric progress."""
    attempted = review['applied_draw']
    axis = attempted['axis']
    if (axis not in ('arm_extension', 'lift') or attempted['steps'] != max_steps
            or abs(attempted['amount']) < .12 - 1e-7 or attempted['measured']
            or review.get('forearm_advance') or review.get('physical_gain') or review.get('target_attained')):
        return None
    columns = CONTRACT['controller_target_columns']
    column = columns.index('arm' if axis == 'arm_extension' else axis)
    robot = attempted['robot']
    values = [np.asarray(o.get('controller_target'), dtype=float) for o in (before, moved, settled)]
    if any(value.shape != (2, len(columns)) for value in values):
        return None
    targets = [float(value[robot, column]) for value in values]
    if not np.isfinite(targets).all() or len(set(targets)) != 1:
        return None
    return dict(side=review.get('action_side'), robot=robot, axis=axis,
                sign=int(np.sign(attempted['amount'])), unchanged_controller_target=targets[0],
                travel_m=attempted['travel_m'], step=review.get('settled_step'))


def continue_last_draw(items, boundary, evidence, grips, *, within_batch=False):
    if not evidence or not evidence.get('verified_support') or evidence.get('contact_issue') in ('unsafe','slipped_wrist') or grips != [True, True]:
        return None
    previous = next((item for item in reversed(items) if item.get('settled_step') == boundary
                     and item.get('applied_action') is not None), None)
    if not previous:
        return None
    decision = previous.get('decision') or {}
    proof = previous.get('independent_review') or (evidence if within_batch and previous.get('review_deferred_until') else {})
    side = decision.get('side')
    command = np.asarray(previous['applied_action'])
    indexes = np.argwhere(command != 0)
    if (decision.get('purpose') != forearm.PURPOSE or side not in micro.SIDES or indexes.shape != (1,2)
            or not proof.get('verified_support') or proof.get('contact_issue') in ('unsafe','slipped_wrist')
            or proof.get('edge_change') == 'regressed' or evidence.get('edge_change') == 'regressed'
            or not forearm.measured(command, previous.get('measured_motion') or {})):
        return None
    robot, channel = map(int, indexes[0])
    axis = named_actions.CHANNELS[channel]
    if axis not in forearm.AXES:
        return None
    sign = 1 if command[robot,channel] > 0 else -1
    goal=previous.get('draw_goal','elbow')
    if not within_batch and (goal=='shoulder' or evidence.get('next_draw_goal')=='shoulder'):
        line=evidence.get('forearm_evidence',{}).get(side,{})
        if (goal!='shoulder' or evidence.get('next_draw_goal')!='shoulder' or side not in evidence.get('draw_sides',())
                or (line.get('working_robot'),line.get('draw_axis'),line.get('draw_sign'))!=(robot,axis,sign)):
            return None
    cue = dict(evidence, draw_sides=[side], direction_basis='last_measured_supported_motion',
               forearm_evidence={**evidence.get('forearm_evidence', {}), side:dict(working_robot=robot,draw_axis=axis,draw_sign=sign)})
    if 'draw_goal' in previous or 'next_draw_goal' in evidence:
        cue['next_draw_goal']=goal
    command = {name:{channel:0.0 for channel in named_actions.CHANNELS} for name in named_actions.ROBOTS}
    command[named_actions.ROBOTS[robot]][axis] = 0.06*sign
    return cue, dict(continue_=True, purpose=forearm.PURPOSE, side=side, steps=1, proof_robot=robot,
                     source_contact='retained', prediction='기존 방향으로 한 전이 후 정착하며 양쪽 천 지지를 유지합니다.',
                     views=evidence['views'], action=command)


def batched_draw_steps(remaining, settle_steps):
    """End with one-step draws when two full draws would cross the review boundary."""
    short_cycle=1+settle_steps
    return 1 if remaining in (short_cycle,2*short_cycle) else 2


def run_decisions(folder, source, actor, sim, obs, report, actions, *, on_update=None):
    frames, gate, target = folder / 'frames', source['gate'], report['target']
    method = report.get('method')
    settle_steps = DRESSED_STEPS if target == DRESSED else SETTLE
    wrist_micro = report.get('wrist_policy') == micro.VERSION
    draw_enabled = bool(wrist_micro and report.get('branch_source'))
    guidance = actor_prompt(gate, target, method, wrist_micro=wrist_micro, continuous=draw_enabled) + '\n' + report.get('correction', '')
    last_evidence = report.get('source_check') if wrist_micro else None
    previous_side = None
    previous_draw = source.get('last_draw_side')
    draw_prompted = bool(report.get('operator_guidance'))
    extended_draw=False
    same_frame_since=None
    repeat_enabled=draw_enabled and report.get('continue_last_draw')
    review_every=report.get('review_every_transitions') if repeat_enabled else None
    transition_limit=report.get('max_transitions') if report.get('branch_source') else None
    batch_start=0
    donor_actions=practice.read(practice.OUT/'atlas-continuations'/source['source_run']/'actions.json') if repeat_enabled else []
    wait_for_direction=draw_enabled and report.get('fast_elbow_review') and not (last_evidence or {}).get('draw_sides')
    last_reassessment_step=sim.observation_step if wait_for_direction else None
    recheck='no_visually_supported_path' if wait_for_direction else None
    if draw_enabled:
        report['draw_summary']=draw=dict(proposed=0,applied=0,settled=0,decline_replans=0,
            minimum_draw_transitions=forearm.MIN_DRAW_WINDOW_TRANSITIONS,active_draw_transitions=0,
            draw_settle_transitions=0,draw_window_transitions=0,
            attempts=[],retained_sides=[],window_action='physical_evidence')
    rejection = None
    insertion_seen = False
    declined = False
    for index in itertools.count():
        if not draw_enabled and index>=report.get('max_decisions',MAX_DECISIONS):
            break
        practice.check_window()
        start = sim.observation_step
        batch_step_count=batched_draw_steps(batch_start+review_every-start,settle_steps) if review_every else None
        active_budget = None if transition_limit is None else transition_limit-start-settle_steps
        if active_budget is not None and active_budget < (batch_step_count or 1):
            report['closure_reason']='operator_transition_limit'
            return 'budget_exhausted'
        fallback = None
        within_batch=bool(review_every and start>batch_start)
        restore_mode=(last_evidence or {}).get('restore_direction_mode') if repeat_enabled and not start else None
        if restore_mode and not last_evidence.get('draw_sides'):
            report['closure_reason']='restore_no_confirmed_direction'
            return 'uncertain'
        fallback_allowed = recheck in (None,'no_visually_supported_path','possible_visual_plateau')
        last_held_fallback=bool(actions and actions[-1].get('start_step')==start
                                and actions[-1].get('decision_origin')=='prior_verified_direction')
        repeat_requested=bool(within_batch or recheck or rejection or not (last_evidence or {}).get('draw_sides'))
        if restore_mode:
            repeat_requested=restore_mode=='measured'
            if repeat_requested:
                from participant.ops import atlas_plan_hold
                repeat_requested=not atlas_plan_hold.frame_notes(folder,0)
        if repeat_enabled and fallback_allowed and not last_held_fallback and repeat_requested:
            fallback = continue_last_draw(actions if start else donor_actions, start if start else source['source_step'],
                                          last_evidence, atlas_skills.closed_grips(obs),within_batch=within_batch)
            if restore_mode=='measured' and fallback:
                cue,command=fallback
                side=command['side']
                actual=cue['forearm_evidence'][side]
                verified=last_evidence['forearm_evidence'][side]
                fields=('working_robot','draw_axis','draw_sign')
                if side not in last_evidence['draw_sides'] or any(actual[k]!=verified[k] for k in fields):
                    fallback=None
            if fallback:
                last_evidence, _ = fallback
                recheck = rejection = None
            elif within_batch or recheck or rejection or not (last_evidence or {}).get('draw_sides'):
                report['closure_reason']='no_supported_measured_direction'
                return 'uncertain'
        if repeat_enabled and last_held_fallback and rejection:
            report['closure_reason']='previous_direction_command_rejected'
            return 'uncertain'
        alignment = report.get('alignment_pending', ())
        if alignment and not (set(alignment) & set((last_evidence or {}).get('draw_sides', ()))):
            report['closure_reason'] = 'gripper_alignment_no_safe_path'
            return 'uncertain'
        if draw_enabled:
            if recheck:
                from participant.ops import atlas_branch, atlas_plan_hold
                result=atlas_plan_hold.reassessment_hold(folder,report,sim,recheck,
                    lambda boundary=start,cause=recheck: atlas_branch.reassess_draw_plan(folder,report,source,actions,boundary,cause),
                    lambda: write_report(folder,report,on_update),defer_first=(last_reassessment_step==start))
                last_reassessment_step=start
                recheck=None
                if result['outcome']!='continue':
                    if result['outcome'] not in ('blocked','plateau'):
                        raise ValueError('Independent plan hold returned without a resolved review')
                    report.update(closure_reason=('independent_visual_plateau' if result['outcome']=='plateau'
                                                  else 'independent_no_safe_path'),closure_evidence=result['evidence'])
                    return 'visual_plateau' if result['outcome']=='plateau' else 'uncertain'
                last_evidence=dict(result['cue'],reassessed_plan=result['evidence'])
                # The new visual plan may change the active direction. Start it with a short draw.
                extended_draw=False
                draw_prompted=False
                same_frame_since=None
                rejection=None
            elif rejection:
                if same_frame_since is None:
                    same_frame_since=planned_at
                obs=wait_for_same_frame_plan(folder,report,sim,obs,start,same_frame_since,planned_at,on_update)
            planned_at=time.monotonic()
        example_ids = []
        if fallback:
            decision = fallback[1]
            decision['continue'] = decision.pop('continue_')
            if review_every:
                decision['steps']=batch_step_count
            result, actor_s = {'model':None,'effort':None}, 0.0
        else:
            report['activity'] = 'model_request'
            write_report(folder, report, on_update)
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                payload, images = prepare_observation(obs, Path(tmp) / 'current')
                if index == 0:
                    if report.get('source_reference_frame'):
                        images.append(practice.OUT/report['source_reference_frame'])
                    else:
                        reference_dir = (practice.OUT / report['parent_report']).parent if report.get('parent_report') else folder.parent
                        images.append(reference_dir / 'restored.jpg')
                prompt = guidance + '\nCURRENT public observation: ' + json.dumps(payload, ensure_ascii=False)
                if last_evidence:
                    prompt += '\nPrevious motion test in this episode: ' + json.dumps(last_evidence, ensure_ascii=False)
                if report.get('fast_elbow_review'):
                    from participant.ops.atlas_plan_hold import frame_notes
                    if notes := frame_notes(folder,start):
                        prompt += '\nFrame-linked operator sightings to check against the current cameras: '+json.dumps(notes,ensure_ascii=False)
                if wrist_micro:
                    prompt += '\nLast physical insertion side: ' + str(previous_side)
                    if rejection:
                        prompt += '\nPrevious request was held without moving: ' + rejection
                begun = time.monotonic()
                schema = deepcopy(SCHEMA)
                schema['properties']['steps']['maximum'] = action_limit(target, index)
                if wrist_micro:
                    schema['properties'].update(micro.ACTION_FIELDS)
                    if draw_enabled:
                        schema['properties']['purpose']={'type':'string',
                            'enum':[*micro.ACTION_FIELDS['purpose']['enum'],forearm.PURPOSE]}
                        prompt+='\n'+forearm.GUIDE+' Previous elbowward draw side: '+str(previous_draw)
                        prompt+=f'. Current maximum draw steps: {forearm.EXTENDED_STEPS if extended_draw else 2}.'
                        prompt+=(f' This lane has completed {draw["draw_window_transitions"]} of the requested minimum '
                                 f'{draw["minimum_draw_transitions"]} eligible physical transitions '
                                 f'({draw["active_draw_transitions"]} draw + {draw["draw_settle_transitions"]} immediate settle). '
                                 'Use the current supported direction to draw until this window is met, and keep going '
                                 'while the edge advances. If a tested direction only tightened slack, predict a concrete '
                                 'different supported test from the present cameras. Decline a motion whose safety '
                                 'or direction you cannot establish. If a supported path is visible, replan from '
                                 'that same physical state. Compare the before, action and settled evidence for '
                                 'a changed signed path when the actual edge stagnates.')
                        if alignment:
                            schema['properties']['purpose']['enum'] = [ALIGN_GRIPPER, 'observe']
                            prompt += ('\nFIRST align the grippers to their own wearer arms. Remaining sides: '
                                       + ', '.join(alignment) + '. Ignore the ordinary draw instruction in this stage. '
                                       'Use align_gripper for exactly one step with one independently reviewed '
                                       'signed translation up to 0.06 on the working robot. Keep both jaws closed '
                                       'and the other robot stationary. Do not start elbowward drawing yet.')
                        elif (last_evidence or {}).get('next_draw_goal')=='shoulder':
                            prompt += (' Follow the independently accepted shoulderward line for this batch. '
                                       'The command purpose draw_elbowward also encodes this bounded proximal draw. '
                                       'Use the reviewed robot, signed axis and stationary opposite pad.')
                            if stages := active_motion_stages(report):
                                prompt += (' Apply these active movement goals instead of generic alignment: '
                                           + json.dumps(stages, ensure_ascii=False) + ' Follow only the current goal for that side.')
                    schema['required'].extend(micro.ACTION_FIELDS)
                    schema['properties']['steps'].update(minimum=1, maximum=micro.MAX_STEPS)
                    if draw_enabled and extended_draw:
                        schema['properties']['steps']['maximum']=forearm.EXTENDED_STEPS
                    for robot_schema in schema['properties']['action']['properties'].values():
                        for channel, field in robot_schema['properties'].items():
                            if channel == 'gripper':
                                field.update(minimum=0)
                            else:
                                field.update(minimum=-micro.LIMIT, maximum=micro.LIMIT)
                if method == ANCHORED_RIGHT_CUFF:
                    robots = schema['properties']['action']['properties']
                    for field in robots['robot_1']['properties'].values():
                        field.update(minimum=0, maximum=0)
                    robots['robot_0']['properties']['gripper']['minimum'] = 0
                if report.get('branch_source'):
                    from participant.ops import atlas_visual_skills
                    examples, example_images, example_ids = atlas_visual_skills.context(
                        practice.OUT,folder.name,report.get('source_run'),target,limit=min(2,16-len(images)),image_offset=len(images))
                    if examples:
                        prompt += '\n' + examples
                        images.extend(example_images)
                        report['visual_skill_ids'] = example_ids
                if review_every:
                    schema['properties']['steps'].update(minimum=batch_step_count,maximum=batch_step_count)
                    schema['properties']['purpose']={'type':'string','enum':[forearm.PURPOSE,'observe']}
                    prompt += f' Use exactly {batch_step_count} active transitions on the reviewed line, or decline with continue=false.'
                if active_budget is not None:
                    schema['properties']['steps']['maximum']=min(schema['properties']['steps']['maximum'],active_budget)
                result = actor.invoke(prompt, images, schema)
                decision = result['decision']
                actor_s = round(time.monotonic() - begun, 3)
        if not fallback:
            report['last_actor_wall_s'] = actor_s
        item = dict(index=index, start_step=start, model=result.get('model', practice.DEFAULT_MODEL),
                    effort=result.get('effort', 'ultra'),
                    actor_wall_s=None if fallback else actor_s, decision=decision)
        if fallback:
            item['decision_origin']='prior_verified_direction'
        draw_goal='elbow'
        if report.get('anatomical_draw_review') and decision.get('purpose')==forearm.PURPOSE:
            draw_goal=(last_evidence or {}).get('next_draw_goal') or 'elbow'
            item['draw_goal']=draw_goal
        if example_ids:
            item['visual_skill_ids'] = example_ids
        actions.append(item)
        practice.write(folder / 'actions.json', actions)
        report['decision_count'] = len(actions)
        report['actor_calls'] = sum(item.get('model') is not None for item in actions)
        if wrist_micro:
            draw_command=draw_enabled and decision['continue'] and decision['purpose']==forearm.PURPOSE
            if draw_command:
                draw['proposed']+=1
            if (draw_enabled and decision['source_contact']=='lost'
                    and (last_evidence or {}).get('contact_issue') not in ('slipped_wrist','unsafe')):
                item['held_without_motion']='Actor reported lost contact; verify the current boundary before movement'
                practice.write(folder/'actions.json',actions)
                recheck='actor_contact_alert'
                continue
            if decision['source_contact'] == 'lost' or (last_evidence or {}).get('contact_issue') == 'slipped_wrist':
                if draw_enabled:
                    report['closure_reason']='support_lost'
                return 'lost'
            if (last_evidence or {}).get('contact_issue') == 'unsafe':
                if draw_enabled:
                    report['closure_reason']='unsafe_tension'
                return 'uncertain'
            try:
                afforded=(last_evidence or {}).get('draw_sides')
                if review_every and decision['continue'] and decision['purpose']!=forearm.PURPOSE:
                    raise ValueError('This interval is reserved for a short elbowward draw; no observation-only padding')
                if (draw_enabled and not alignment and afforded and decision['continue'] and
                        decision['purpose'] in ('observe','recover') and not draw_prompted):
                    draw_prompted=True
                    raise ValueError('The current independent views identify an elbowward test on '+
                        ', '.join(afforded)+'. Inspect the visible limb direction and select '
                        'draw_elbowward using its reviewed robot/axis/sign if safe. If the views instead '
                        'show a hazard or a different path, identify it in the new plan.')
                if (draw_enabled and decision['continue'] and decision['purpose']=='observe'
                        and any(i.get('decision',{}).get('purpose')=='observe' and i.get('settled_step')==start
                                for i in actions[:-1])):
                    raise ValueError('This exact stationary geometry was already inspected. Use an independently '
                                     'safe draw or changed recovery, or explicitly decline; no repeated neutral padding.')
                if not decision['continue']:
                    if alignment:
                        report['closure_reason'] = 'gripper_alignment_declined'
                        return 'uncertain'
                    if draw_enabled:
                        draw['decline_replans']+=1
                        item['held_without_motion']=decision.get('reason') or 'No proposed safe next motion'
                        practice.write(folder/'actions.json',actions)
                        if not (afforded or (last_evidence or {}).get('safe_next_sides')
                                or (last_evidence or {}).get('candidate_sides')):
                            recheck='no_visually_supported_path'
                        else:
                            rejection=('No motion was dispatched. From these same cameras reassess the supported '
                                       'signed direction, both contacts, garment edge and anatomical landmarks. '
                                       'Propose a supported draw or changed sightline only if it is clear.')
                        continue
                    if declined or report.get('acknowledged_steps',0):
                        return 'uncertain' if report.get('last_review') else 'policy_no_motion'
                    declined = True
                    raise ValueError('No action was sent. For a safe inspection use continue=true, purpose=observe, '
                                     'side=left_wrist or right_wrist, steps=1, all 18 commands zero. If no safe '
                                     'change or useful inspection remains, choose continue=false to close this trial.')
                if decision['source_contact'] != 'retained' and decision['purpose'] != 'observe':
                    raise ValueError('For unconfirmed support, use continue=true, purpose=observe, steps=1, '
                                     'name the inspected anatomical side and keep every channel zero.')
                if not decision['prediction'].strip() or len(set(decision['views']) & set(CAMERAS)) < 2:
                    raise ValueError('Identify two current cameras and predict the settled result')
                action = validate_action(named_actions.pack(decision['action']), decision['steps'])
                if decision['purpose'] == ALIGN_GRIPPER:
                    if decision['side'] not in alignment or decision['steps'] != 1 or np.max(np.abs(action)) > .0600001:
                        raise ValueError('Align one pending arm using one reviewed axis in one transition up to 0.06')
                    forearm.validate(action, 1, decision['side'], last_evidence or {}, None,
                                     atlas_skills.closed_grips(obs), False)
                else:
                    micro.validate(action,decision['steps'],purpose=decision['purpose'],side=decision['side'],
                                   cue=last_evidence or {},previous_side=previous_draw if decision['purpose']==forearm.PURPOSE else previous_side,
                                   closed_grips=atlas_skills.closed_grips(obs),draw_enabled=draw_enabled,extended_draw=extended_draw)
                if report.get('branch_source'):
                    from participant.ops import atlas_branch
                    prior=[t for h in report.get('prior_same_source_trials',[]) for t in h['tests']]
                    atlas_branch.forbid_repeated_reveal(action,decision,last_evidence or {},
                                                        prior+atlas_branch.observed_actions(actions[:-1]))
            except ValueError as exc:
                item['held_without_motion'] = rejection = str(exc)
                practice.write(folder/'actions.json',actions)
                continue
            rejection = None
            same_frame_since=None
            if decision['purpose'] == 'insert':
                previous_side = decision['side']
            elif decision['purpose']==forearm.PURPOSE:
                previous_draw=decision['side']
            elif draw_enabled and np.any(action):
                extended_draw=False
        else:
            action = checked_action(decision, target, index, method)
        if action is None:
            return 'lost' if decision['source_contact'] == 'lost' else 'uncertain'
        if active_budget is not None and decision['steps'] > active_budget:
            raise RuntimeError('proposed action plus neutral settling exceeds the transition limit')
        if review_every and (decision['steps']!=batch_step_count
                             or start+decision['steps']+settle_steps>batch_start+review_every):
            raise RuntimeError('proposed action plus neutral settling exceeds the scheduled review boundary')
        before = obs
        draw_step_limit = forearm.EXTENDED_STEPS if extended_draw else 2
        report['activity'] = 'executing_action'
        write_report(folder, report, on_update)
        immediate = start
        while immediate < start + decision['steps']:
            count = min(MAX_ACTION_STEPS, start + decision['steps'] - immediate)
            practice.wait_for_fresh(report)
            dispatched = time.monotonic()
            result = sim.dispatch('act', {'action': action.tolist(), 'steps': count})
            report['last_dispatch_wall_s'] = round(time.monotonic() - dispatched, 3)
            if report.get('branch_source'):
                report.update(acknowledged_steps=sim.observation_step,
                              acknowledged_simulation_time_s=float(result['observation']['simulation_time_s']))
            ack=sim.observation_step
            if immediate<ack<=immediate+count:
                if draw_enabled and decision['purpose']==forearm.PURPOSE:
                    forearm.record_draw_ack(draw,decision['side'],start,ack)
                item.update(applied_action=action.tolist(), action_end_step=ack)
                report['acknowledged_steps'] = ack
                practice.write(folder / 'actions.json', actions)
                write_report(folder, report, on_update)
            if not result.get('active') or ack != immediate + count:
                raise RuntimeError('practice action boundary differs from acknowledgement')
            immediate = ack
        moved = result['observation']
        settled = immediate
        while settled < immediate + settle_steps:
            practice.wait_for_fresh(report)
            count = min(MAX_ACTION_STEPS, immediate + settle_steps - settled)
            dispatched = time.monotonic()
            result = sim.dispatch('act', {'action': np.zeros((2, 9)).tolist(), 'steps': count})
            report['last_dispatch_wall_s'] = round(time.monotonic() - dispatched, 3)
            if report.get('branch_source'):
                report.update(acknowledged_steps=sim.observation_step,
                              acknowledged_simulation_time_s=float(result['observation']['simulation_time_s']))
            ack=sim.observation_step
            if settled<ack<=settled+count:
                complete=ack==immediate+settle_steps
                if draw_enabled and decision['purpose']==forearm.PURPOSE:
                    forearm.record_draw_ack(draw,decision['side'],start,immediate,ack,complete=complete)
                item.update(neutral_steps=ack-immediate)
                if complete:
                    item['settled_step']=ack
                else:
                    item['settle_ack_step']=ack
                report['acknowledged_steps'] = ack
                practice.write(folder / 'actions.json', actions)
                write_report(folder, report, on_update)
            if not result.get('active') or ack != settled + count:
                raise RuntimeError('practice settling boundary differs from acknowledgement')
            settled = ack
        obs = result['observation']
        physical = atlas_skills.measured_motion(before, moved)
        robot = decision['proof_robot']
        qualified = (atlas_skills.motion_qualified(target, action, physical, robot) and
                     atlas_skills.held_during_proof(target, robot, *(atlas_skills.closed_grips(v) for v in (before, moved, obs))))
        if method == ANCHORED_RIGHT_CUFF:
            qualified = qualified and all(atlas_skills.closed_grips(v) == [True, True] for v in (before, moved, obs))
        item.update(settled_step=settled, neutral_steps=settle_steps, measured_motion=physical,
                    phase='transport_setup' if decision['steps'] > MAX_ACTION_STEPS else 'gate_test',
                    motion_qualified=bool(qualified))
        report['acknowledged_steps'] = settled
        if review_every and settled < batch_start+review_every:
            item['review_deferred_until']=batch_start+review_every
            if not forearm.measured(action,physical) or atlas_skills.closed_grips(obs)!=[True,True]:
                practice.write(folder/'actions.json',actions)
                report['closure_reason']='batch_motion_or_grip_check_failed'
                return 'uncertain'
            practice.write(folder/'actions.json',actions)
            write_report(folder,report,on_update)
            continue
        practice.write(folder / 'actions.json', actions)
        write_report(folder, report, on_update)
        if decision['steps'] > MAX_ACTION_STEPS:
            review = dict(verdict='uncertain', views=[], evidence='긴 준비 이송 완료. 현재 시야로 2–5스텝 확인 동작을 선택하십시오.')
        elif report.get('branch_source'):
            from participant.ops import atlas_branch
            if (review_every and report.get('save_review_slots')
                    and (transition_limit is None or settled<transition_limit)):
                report['activity']='saving_review_slot'
                write_report(folder,report,on_update)
                slot=atlas_branch.capture_review_slot(folder,sim,settled,obs,report['source_group'])
                report.setdefault('review_slots',[]).append(slot)
                item['review_slot']=slot
                practice.write(folder/'actions.json',actions)
            report['activity']='independent_review'
            write_report(folder,report,on_update)
            if review_every:
                review=atlas_branch.interval(folder,source,report,decision,start,immediate,settled,action,physical,
                                             comparison_start=batch_start,draw_goal=draw_goal)
                batch_start=settled
                report['next_review_step']=None if settled==transition_limit else settled+review_every
            else:
                review=atlas_branch.interval(folder,source,report,decision,start,immediate,settled,action,physical)
        elif target == DRESSED:
            report['activity'] = 'independent_review'
            write_report(folder, report, on_update)
            review = dressed_review(folder, start, immediate, settled, obs['simulation_time_s'] - moved['simulation_time_s'])
        elif qualified or wrist_micro:
            report['activity'] = 'independent_review'
            write_report(folder, report, on_update)
            if report.get('run_id') or method == 'left_sleeve':
                from participant.ops.atlas_continuation import review_motion
                review = review_motion(folder, target, decision['prediction'], start, immediate, settled,
                                       micro_cue=wrist_micro)
                if wrist_micro:
                    # Tiny intended insertions can move less than the legacy 2 mm grasp-lift cutoff.
                    measured = micro.measured_insertion(action,decision['purpose'],physical)
                    insertion_seen = insertion_seen or measured
                    item['measured_wrist_insertion'] = bool(measured)
                    if review['verdict'] == 'retained' and not insertion_seen:
                        review = dict(review, visual_verdict='retained',verdict='uncertain')
            else:
                review = blinded_probe(lambda name: practice.make_actor(folder / ('reviewer-' + name)), frames,
                                       target, decision['prediction'], start, immediate, settled,
                                       wrist_proof=target in ('one_wrist', 'both_wrists'),
                                       presentation=target == atlas_presentation.FACTOR)
            if method == ANCHORED_RIGHT_CUFF and review['verdict'] == 'retained' and 'right_wrist' not in review['seated_wrists']:
                review.update(generic_verdict='retained', verdict='uncertain')
            if target == atlas_presentation.FACTOR:
                grounded = review['bilateral_presentation']
                review.update(generic_verdict=review['verdict'], verdict=grounded['verdict'],
                              views=grounded['views'], evidence=grounded['evidence'])
        else:
            review = dict(verdict='uncertain', views=[], evidence='실측 변위 또는 파지 유지 기준 미달.')
        item['independent_review'] = last_evidence = review
        report['last_review'] = review
        practice.write(folder / 'actions.json', actions)
        if decision.get('purpose') == ALIGN_GRIPPER:
            side = decision['side']
            travel = forearm.working_travel(action, physical)
            supported = (review.get('verified_support') and not review.get('source_anchor_lost')
                         and review.get('contact_issue') not in ('unsafe', 'slipped_wrist')
                         and atlas_skills.closed_grips(obs) == [True, True])
            alignment_record = dict(side=side, settled_step=settled, travel_m=travel, support_retained=bool(supported))
            if stage := active_motion_stages(report).get(side):
                alignment_record['operator_motion_stage'] = stage
            report.setdefault('alignment_attempts', []).append(alignment_record)
            if not supported:
                report['closure_reason'] = 'gripper_alignment_support_unconfirmed'
                return 'uncertain'
            if not forearm.measured(action, physical):
                current_axis = tuple(np.argwhere(action != 0)[0])
                edge = review.get('forearm_evidence', {}).get(side, {})
                same_line = (edge.get('working_robot') == current_axis[0]
                             and edge.get('draw_axis') == named_actions.CHANNELS[current_axis[1]]
                             and edge.get('draw_sign') == np.sign(action[current_axis]))
                if same_line:
                    last_evidence = dict(review, draw_sides=[s for s in review.get('draw_sides', ()) if s != side])
            else:
                shoulder_stages = report.get('shoulder_pending', {}).get(side)
                if shoulder_stages:
                    shoulder_stages.pop(0)
                if not shoulder_stages:
                    report['alignment_pending'].remove(side)
                draw_prompted = False
            write_report(folder, report, on_update)
        if draw_enabled and decision['purpose']==forearm.PURPOSE:
            side=review['forearm_evidence'][decision['side']]
            draw_motion=forearm.measured(action,physical)
            draw['attempts'][-1].update(retained=side['retained_after_settle'],advanced=review['forearm_advance'],
                                        measured=draw_motion)
            if side['tension_lost'] or review.get('contact_issue') in ('unsafe','slipped_wrist') or review.get('source_anchor_lost'):
                report['closure_reason']='draw_support_or_tension_lost'
                return 'lost' if review.get('contact_issue')=='slipped_wrist' else 'uncertain'
            if (not review['verified_support'] or not side['opposite_stable']
                    or not side['neck_clear'] or not side['retained_after_settle']):
                recheck='uncertain_support_or_clearance'
                continue
            if decision['side'] not in draw['retained_sides']:
                draw['retained_sides'].append(decision['side'])
            extended_draw=draw_motion and side['edge_traced_on_limb'] and side['both_pads_support']
            draw['extended_next']=extended_draw
            robot,axis=np.argwhere(action!=0)[0]
            review['applied_draw']=dict(robot=int(robot),axis=named_actions.CHANNELS[axis],amount=float(action[robot,axis]),
                steps=immediate-start,travel_m=forearm.working_travel(action,physical),measured=draw_motion)
            if report.get('anatomical_draw_review'):
                review['applied_draw']['goal']=draw_goal
            blocked = blocked_draw_direction(review, before, moved, obs, draw_step_limit)
            if blocked:
                item['blocked_draw_direction'] = blocked
                blocked_axis = blocked['robot'], blocked['axis'], blocked['sign']
                alternatives = []
                for alternative in review.get('draw_sides', ()):
                    edge = review['forearm_evidence'][alternative]
                    if (edge['working_robot'], edge['draw_axis'], edge['draw_sign']) != blocked_axis:
                        alternatives.append(alternative)
                last_evidence = dict(review, draw_sides=alternatives, blocked_draw_direction=blocked)
                if not (alternatives or review.get('safe_next_sides') or review.get('candidate_sides')):
                    practice.write(folder/'actions.json',actions)
                    report.update(closure_reason='mechanical_limit_no_alternative', mechanical_limit=blocked)
                    return 'mechanical_limit_no_alternative'
            elif not draw_motion and decision['side'] in review.get('draw_sides',()):
                review['draw_adjustment']=('The working pad/base moved less than 0.2 mm; the same draped edge and '
                    'opposite support stayed in place and the reviewer still sees a signed clear path. Inspect '
                    'current clearance and increase the magnitude on its reviewed axis within 0.12, or use both '
                    'allowed steps, before judging this direction ineffective. Keep both numeric grippers at 0.')
            practice.write(folder/'actions.json',actions)
            draw_prompted=False
            if atlas_branch.potential_plateau(report,actions,settled):
                recheck='possible_visual_plateau'
        if wrist_micro and review.get('candidate_sides'):
            from participant.collection import atlas_wrist_candidates as candidates
            from participant.collection.codex_client import SimulatorRequestRejected
            candidate = candidates.save(sim,obs,review=review,action=action,run_id=report['run_id'],
                source_group=source.get('source_group',source['source_run']),out=practice.OUT,rollout=folder/'rollout',trace=folder,
                frames=frames,rejected=SimulatorRequestRejected,parent_report=report['parent_report'],
                parent_slot=source['slot_sha256'])
            if candidate:
                item['wrist_candidate'] = report['wrist_candidate'] = dict(
                    step=settled,status=candidate['status'],basis=candidate['basis'],sides=candidate['sides'])
                practice.write(folder/'actions.json',actions)
                write_report(folder,report,on_update)
        if review.get('source_anchor_lost') or (wrist_micro and review.get('contact_issue') == 'slipped_wrist'):
            return 'lost'
        if wrist_micro and review.get('contact_issue') == 'unsafe':
            return 'uncertain'
        if report.get('branch_source'):
            if not review.get('branch_advance'):
                continue
            key=f'branch-end-{settled:06d}'
            sim.dispatch('hold',{'hold_id':key,'reason':'independently reviewed branch advance'})
            end=sim.dispatch('save_checkpoint',{'key':key})['checkpoint']
            if end['observation_step']!=settled or end['simulation_time_s']!=obs['simulation_time_s']:
                raise RuntimeError('Branch endpoint differed from its observed settled boundary')
            milestone=dict(checkpoint=end, pose=practice.recorded_pose(obs),review=review,
                           frame_sha256=sha256(frames/f'{settled:06d}.jpg'))
            report.setdefault('saved_gains',[]).append(milestone)
            report.update(acquired_checkpoint=end,acquired_public_pose=milestone['pose'],
                          acquired_reference_sha256=milestone['frame_sha256'])
            write_report(folder,report,on_update)
            earned=review['earned_gate']
            if (not draw_enabled or earned in ('both_elbows',DRESSED)):
                report['closure_reason']='completed_target_saved_for_handoff'
                return 'retained' if review['verdict']=='retained' else 'progressed'
            if review['verdict']=='retained' and earned!=gate:
                # The source descriptor remains immutable while the adjacent anatomical target advances in place.
                gate=earned
                target=next_gate(gate)
                report.update(active_gate=gate,target=target)
                report.setdefault('gate_transitions',[]).append(dict(step=settled,attained=gate,next_target=target))
                draw_prompted=False
                guidance=(actor_prompt(gate,target,method,wrist_micro=True,continuous=True)+'\n'+forearm.GUIDE+
                          '\nThe previous target was attained in this same live scene. Preserve it and work toward '+GATES[target])
            # Keep the acquired partial position while testing the next increment in the same scene.
            report['best_wrist_levels']=review['wrist_levels']
            report['best_garment_entry_levels']=review.get('garment_entry_levels',{})
            report['best_forearm_positions']=review.get('earned_forearm_positions',{})
            report['best_covered_white_stripes']=review.get('covered_white_stripes',source.get('covered_white_stripes',{}))
            sim.dispatch('resume',{'hold_id':key,'human_feedback':False})
            continue
        if review['verdict'] == 'retained':
            if target in (atlas_presentation.FACTOR, DRESSED):
                return 'retained'
            key = f'practice-{target}-{settled:06d}'
            sim.dispatch('hold', {'hold_id': key, 'reason': 'independently retained next practice gate'})
            receipt = sim.dispatch('save_checkpoint', {'key': key})['checkpoint']
            if receipt['observation_step'] != settled or receipt['simulation_time_s'] != obs['simulation_time_s']:
                raise RuntimeError('achieved practice checkpoint differs from its settled source')
            report.update(acquired_checkpoint=receipt, acquired_public_pose=practice.recorded_pose(obs),
                          acquired_reference_sha256=sha256(frames / f'{settled:06d}.jpg'),
                          acquired_slot_restore_status='pending',
                          acquired_restore_result='restore-result.json')
            return 'retained'
    if wrist_micro and not report.get('acknowledged_steps') and not report.get('last_review'):
        return 'policy_no_motion'
    return 'budget_exhausted'


def practice_gif(folder):
    """Publish only a complete 20 Hz five-view animation with decoded frame verification."""
    from participant.ops.atlas_gallery import encode_gif, verify_video
    from participant.ops.atlas_media import encode_frames
    qc = practice.read(folder / 'rollout/validation.json')
    steps = qc.get('validated_transitions', 0)
    if not qc.get('quality_passed') or steps <= 0 or steps != qc.get('total_transitions'):
        raise ValueError('full practice QC is required for GIF publication')
    destination = folder / 'practice.gif'
    if destination.is_file():
        verify_video(destination, steps + 1)
        return destination
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        video = Path(tmp) / 'practice.mp4'
        gif = Path(tmp) / 'practice.gif'
        encode_frames(folder / 'frames', 0, steps, video)
        encode_gif(video, gif, steps + 1)
        gif.replace(destination)
    return destination


@contextmanager
def source_lock(source, target):
    """One live attempt per validated slot and goal, across background and foreground collectors."""
    directory = practice.PRACTICE / '.slot-locks'
    directory.mkdir(exist_ok=True)
    with (directory / (source['slot_sha256'] + '-' + target + '.lock')).open('a') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def train(path, *, presentation=False, anchored_right_cuff=False, left_sleeve=False):
    source = source_report(path)
    if (presentation or anchored_right_cuff or left_sleeve) and source['gate'] != 'carried_to_hands':
        raise ValueError('presentation pilot requires a validated hand waypoint')
    target = atlas_presentation.FACTOR if presentation else next_gate(source['gate'])
    suffix = '_' + ANCHORED_RIGHT_CUFF if anchored_right_cuff else ''
    if left_sleeve:
        suffix = '_left_sleeve'
    folder = path.parent / ('next-' + target + suffix)
    report_path = folder / 'report.json'
    if report_path.exists():
        return 'already_attempted'
    room = practice.resources()
    if not practice.has_headroom(room):
        return 'deferred_headroom'
    metadata = {}
    if left_sleeve:
        from participant.ops.atlas_continuation import LEFT_PREP, LEFT_GUIDE
        metadata.update(method=LEFT_PREP, correction=LEFT_GUIDE, start_mode='preparatory')
    if presentation:
        metadata.update(method='registered_presentation_pilot', protocol='bilateral hem before threading',
                      anatomical_cuff_credit=False)
    if anchored_right_cuff:
        prior = [path.parent / ('next-' + gate) / 'report.json' for gate in ('one_wrist', atlas_presentation.FACTOR)]
        metadata.update(method=ANCHORED_RIGHT_CUFF, protocol=RIGHT_CUFF_GUIDE,
                      prior_trials=[dict(report=p.relative_to(practice.OUT).as_posix(), sha256=sha256(p),
                                         last_review=practice.read(p).get('last_review')) for p in prior if p.is_file()])
    with source_lock(source, target) as available:
        if not available:
            return 'source_busy'
        return execute_trial(path, source, target, folder, room, metadata=metadata)


def execute_trial(path, source, target, folder, room, *, metadata=None, on_update=None, on_reset=None, lane=practice.LANE):
    """Capture one unscored physical segment, beginning at the validated checkpoint."""
    folder.mkdir(exist_ok=True)
    folder.chmod(0o770)
    frames = folder / 'frames'
    frames.mkdir()
    frames.chmod(0o770)
    report = dict(schema='phyrc-atlas-next-gate-practice-v1', status='running', opened_utc=practice.now(),
                  source_run=source['source_run'], source_gate=source['gate'], source_step=source['settled_step'],
                  checkpoint_step=source['checkpoint_step'], source_slot_sha256=source['slot_sha256'],
                  parent_report_sha256=sha256(path), parent_report=path.relative_to(practice.OUT).as_posix(),
                  target=target, model=practice.DEFAULT_MODEL, effort='ultra', max_decisions=MAX_DECISIONS,
                  max_transitions=sum(action_limit(target, i) + (DRESSED_STEPS if target == DRESSED else SETTLE) for i in range(MAX_DECISIONS)),
                  decision_count=0, acknowledged_steps=0,
                  fresh_evaluation=False, evaluation_enabled=False, training_approval='unreviewed',
                  resources_before=room)
    report.update(metadata or {})
    if report.get('run_id') and target in micro.TARGETS:
        report.update(wrist_policy=micro.VERSION, max_decisions=micro.MAX_DECISIONS,
                      max_transitions=micro.MAX_DECISIONS * (micro.MAX_STEPS + SETTLE))
        report['correction'] = report.get('correction', '') + '\n' + micro.GUIDE
    actions = []
    write_report(folder, report, on_update)
    practice.write(folder / 'actions.json', actions)
    started = time.monotonic()
    try:
        practice.prepare(room['uuid'], lane_name=lane)
        practice.wait_for_fresh(report)
        opts = ('--initial-slot', source['slot_path'], '--segment-frame-dir', practice.out_path(frames))
        prompt = actor_prompt(source['gate'], target, report.get('method'), wrist_micro=report.get('wrist_policy') == micro.VERSION)
        with practice.simulation(folder, 'rollout', source['source_run'], max(HORIZON,report['max_transitions']+1), opts, model=practice.DEFAULT_MODEL,
                                 prompt=prompt + '\n' + report.get('correction', '')) as (sim, obs):
            reset = practice.pose_change(source['public_pose']['reference'], obs)
            report['reset_drift'] = reset
            report['physical_started'] = True
            if not practice.within_pose_limit(reset):
                report['status'] = 'uncertain'
                report['reason'] = 'new practice restore exceeded the validated start pose limit'
            else:
                if on_reset is not None:
                    report['activity'] = 'source_review'
                    write_report(folder, report, on_update)
                    report['source_check'] = on_reset(path, folder, source)
            if report.get('source_check', {}).get('verdict', 'retained') != 'retained':
                report.update(status=report['source_check']['verdict'], reason='restored_contact_unconfirmed')
            if report['status'] == 'running':
                actor = practice.make_actor(folder / 'actor', model=practice.DEFAULT_MODEL)
                try:
                    report['status'] = run_decisions(folder, source, actor, sim, obs, report, actions, on_update=on_update)
                finally:
                    actor.close()
    except practice.WindowClosed as exc:
        report.update(status='stopped_by_window', reason=str(exc))
    except Exception as exc:
        report.update(status='error', error=f'{type(exc).__name__}: {exc}')
    finally:
        if report['acknowledged_steps']:
            try:
                qc = validate_capture(folder / 'rollout')
                practice.write(folder / 'rollout/validation.json', qc)
                report['capture_qc'] = qc['quality_passed']
                if not qc['quality_passed'] or qc['validated_transitions'] != report['acknowledged_steps']:
                    raise RuntimeError('unscored practice transition capture failed full QC')
            except Exception as exc:
                report['qc_error'] = str(exc)
                if report['status'] != 'stopped_by_window':
                    report['status'] = 'error'
        if report.get('capture_qc') is True:
            try:
                gif = practice_gif(folder)
                report['preview'] = dict(file=gif.name, sha256=sha256(gif), fps=20,
                                         size=[768, 552], frames=report['acknowledged_steps'] + 1)
            except Exception as exc:
                report['preview_error'] = str(exc)
        report.update(finished_utc=practice.now(), wall_s=round(time.monotonic() - started, 2), activity='closed',
                      camera_frames=len(list(frames.glob('*.jpg'))), actions_sha256=sha256(folder / 'actions.json'))
        write_report(folder, report, on_update)
    return report['status']


def verified_actions(path):
    """Verify the closed HDF5 trajectory against every recorded command and neutral transition."""
    path = path.absolute()
    origin = practice.read(path)
    continuation = (path.parent.parent == practice.OUT / 'atlas-continuations' and
                    practice.RUN.fullmatch(path.parent.name) and origin.get('run_id') == path.parent.name)
    source_path = practice.OUT / origin['parent_report'] if continuation else path.parent.parent / 'report.json'
    source = source_report(source_path, terminal_source=True) if continuation else source_report(source_path)
    actions_path = path.parent / 'actions.json'
    target = origin.get('target')
    pilot = (target == atlas_presentation.FACTOR and source['gate'] == 'carried_to_hands'
             and origin.get('method') == 'registered_presentation_pilot')
    expected = 'next-' + target if isinstance(target, str) else None
    if origin.get('method') == ANCHORED_RIGHT_CUFF and target == 'one_wrist' and source['gate'] == 'carried_to_hands':
        expected += '_' + ANCHORED_RIGHT_CUFF
    if origin.get('method') == 'left_sleeve' and target == 'one_wrist' and source['gate'] == 'carried_to_hands':
        expected += '_left_sleeve'
    final = continuation and target == DRESSED and source['gate'] == 'both_shoulders'
    if (not (pilot or final or target == next_gate(source['gate'])) or path.name != 'report.json' or (not continuation and path.parent.name != expected)
            or path.resolve() != path or origin.get('capture_qc') is not True
            or origin.get('parent_report_sha256') != sha256(source_path)
            or origin.get('source_slot_sha256') != source['slot_sha256']
            or origin.get('actions_sha256') != sha256(actions_path)):
        raise ValueError('closed practice action source failed integrity checks')
    qc = practice.read(path.parent / 'rollout/validation.json')
    policy = path.parent / 'rollout/policy.hdf5'
    if not qc.get('quality_passed') or qc['validated_transitions'] != origin['acknowledged_steps'] or sha256(policy) != qc['sha256']['policy.hdf5']:
        raise ValueError('closed practice HDF5 failed QC or checksum verification')
    with h5py.File(policy, 'r') as hdf:
        episode = hdf['data/demo_0']
        actions = episode['actions'][:].reshape(-1, 2, 9)
        final_pose = {k: episode['next_obs'][k][-1] for k in practice.POSE_FIELDS}
        wrist_micro = origin.get('wrist_policy') == micro.VERSION
        grips = episode['obs/gripper_close_command'][:] if wrist_micro else None
    records = [item for item in practice.read(actions_path) if 'applied_action' in item]
    expected = []
    cue = origin.get('source_check') or {}
    previous_side = None
    for index, item in enumerate(records):
        steps = item['action_end_step'] - item['start_step']
        neutral = item.get('settled_step', item['action_end_step']) - item['action_end_step']
        preempted = origin['status'] == 'stopped_by_window' and index == len(records) - 1
        if (len(expected) != item['start_step'] or
                not (1 if preempted or wrist_micro else 2) <= steps <= (micro.MAX_STEPS if wrist_micro else action_limit(target, index))
                or not (neutral == (DRESSED_STEPS if target==DRESSED else SETTLE) or (preempted and neutral in (0, 5) and neutral < (DRESSED_STEPS if target==DRESSED else SETTLE)))):
            raise ValueError('source action boundaries are inconsistent')
        if wrist_micro:
            decision = item['decision']
            micro.validate(item['applied_action'],steps,purpose=decision['purpose'],side=decision['side'],
                           cue=cue,previous_side=previous_side,closed_grips=np.asarray(grips[len(expected)]).reshape(-1))
            if decision['purpose'] == 'insert':
                previous_side = decision['side']
            cue = item.get('independent_review') or {}
        expected.extend([validate_action(item['applied_action'], steps)] * steps)
        expected.extend([np.zeros((2, 9), dtype=np.float32)] * neutral)
    if len(expected) != origin['acknowledged_steps'] or not np.array_equal(np.asarray(expected), actions):
        raise ValueError('recorded practice commands differ from HDF5')
    return source, origin, actions, final_pose


def replay_actions(path):
    """Re-execute one closed practice trajectory from its verified slot without scoring."""
    path = path.absolute()
    source, origin, actions, final_pose = verified_actions(path)
    headroom = practice.resources()
    if not practice.has_headroom(headroom):
        return 'deferred_headroom'
    destination = practice.OUT / 'atlas-practice-replays' / source['source_run']
    destination.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=source['slot_sha256'][:16] + '-', dir=destination))
    folder.chmod(0o770)
    frames = folder / 'frames'
    frames.mkdir()
    frames.chmod(0o770)
    report = dict(schema='phyrc-atlas-practice-action-replay-v1', opened_utc=practice.now(),
                  source_training_report=path.relative_to(practice.OUT).as_posix(), source_report_sha256=sha256(path),
                  source_slot_sha256=source['slot_sha256'], fresh_evaluation=False, model_called=False,
                  exact_physics_checkpoint=False, training_approval='unreviewed', acknowledged_steps=0)
    try:
        practice.prepare(headroom['uuid'])
        practice.wait_for_fresh(report)
        options = ('--initial-slot', source['slot_path'], '--segment-frame-dir', practice.out_path(frames))
        with practice.simulation(folder, 'rollout', source['source_run'], HORIZON, options, guided=True) as (sim, obs):
            report['reset_drift'] = practice.pose_change(source['public_pose']['reference'], obs)
            if not practice.within_pose_limit(report['reset_drift']):
                report['status'] = 'uncertain'
            else:
                obs = practice.apply_prefix(sim, actions, obs, report)
                report['acknowledged_steps'] = sim.observation_step
                if sim.observation_step != origin['acknowledged_steps']:
                    raise ValueError('replayed transition count differs from source')
                report['recorded_endpoint_drift'] = practice.pose_change(final_pose, obs)
                report['status'] = 'actions_replayed'
    except Exception as exc:
        report.update(status='error', error=f'{type(exc).__name__}: {exc}')
    report['finished_utc'] = practice.now()
    practice.write(folder / 'report.json', report)
    print(folder / 'report.json', flush=True)
    return report['status']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--parent', type=Path, help='Validated practice start; otherwise choose the furthest available gate')
    mode.add_argument('--replay', type=Path, help='Re-execute the actions from a completed next-gate practice report in isolation')
    mode.add_argument('--backfill-gifs', action='store_true', help='Export GIFs of completed, QC-passing practice rollouts')
    variants = parser.add_mutually_exclusive_group()
    variants.add_argument('--left-sleeve', action='store_true', help='Unscored preparation of an anatomical left-sleeve start')
    variants.add_argument('--anchored-right-cuff', action='store_true',
                          help='Test a stationary far grip and lateral right sleeve entry from a validated hand waypoint')
    variants.add_argument('--presentation', action='store_true', help='Run the registered bilateral hem presentation pilot on a validated hand waypoint')
    args = parser.parse_args()
    if (args.presentation or args.anchored_right_cuff or args.left_sleeve) and not args.parent:
        parser.error('wrist variants require an explicit --parent hand-waypoint report')
    if args.backfill_gifs:
        for path in (*practice.PRACTICE.glob('atlas-demo*-a*/*/next-*/report.json'),
                     *practice.PRACTICE.glob('atlas-demo*-a*/*/stabilized/next-*/report.json')):
            report = practice.read(path)
            if report.get('finished_utc') and report.get('capture_qc') is True:
                print(practice_gif(path.parent), flush=True)
        return
    practice.PRACTICE.mkdir(exist_ok=True)
    with (practice.PRACTICE / 'verify.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('practice_busy')
            return
        if args.replay:
            status = replay_actions(args.replay)
        else:
            path = args.parent.absolute() if args.parent else candidates()
            status = train(path, presentation=args.presentation, anchored_right_cuff=args.anchored_right_cuff, left_sleeve=args.left_sleeve) if path else 'no_validated_start'
        print(status, flush=True)
        if status == 'error':
            raise SystemExit(1)


if __name__ == '__main__':
    main()
