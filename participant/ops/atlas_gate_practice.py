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
from participant.collection.boundary import validate_action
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
    practice.write(folder / 'report.json', report)
    if on_update is not None:
        on_update(report)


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
    draw_prompted = False
    extended_draw=False
    last_decline_step=None
    last_reassessment_step=None
    recheck=None
    if draw_enabled:
        report['draw_summary']=draw=dict(proposed=0,applied=0,settled=0,decline_replans=0,
            minimum_draw_transitions=forearm.MIN_DRAW_WINDOW_TRANSITIONS,active_draw_transitions=0,
            draw_settle_transitions=0,draw_window_transitions=0,
            attempts=[],retained_sides=[],extensions=0,window_action='independent_reassessment',draw_limit=forearm.MAX_DRAWS,
            decision_limit=report.get('max_decisions',forearm.MAX_DECISIONS),
            progress_positions=dict(report.get('start_forearm_positions',forearm.EMPTY)))
    rejection = None
    insertion_seen = False
    declined = False
    for index in itertools.count():
        if not draw_enabled and index>=report.get('max_decisions',MAX_DECISIONS):
            break
        practice.check_window()
        start = sim.observation_step
        if draw_enabled:
            if not recheck and index>=draw['decision_limit']:
                recheck='planning_window'
            if (not recheck and draw['draw_window_transitions']>=draw['minimum_draw_transitions']
                    and draw['applied']>=draw['draw_limit']):
                recheck='draw_window'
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
                draw['draw_limit']=max(draw['draw_limit'],draw['applied']+forearm.MAX_DRAWS)
                draw['decision_limit']=max(draw['decision_limit'],index+forearm.MAX_DECISIONS)
                draw_prompted=False
                last_decline_step=None
                rejection=None
        example_ids = []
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
                             'or direction you cannot establish. A decline or a spent planning window calls '
                             'for an independent review of this same scene.')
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
            decision = actor.invoke(prompt, images, schema)['decision']
            actor_s = round(time.monotonic() - begun, 3)
        item = dict(index=index, start_step=start, model=practice.DEFAULT_MODEL, effort='ultra',
                    actor_wall_s=actor_s, decision=decision)
        if example_ids:
            item['visual_skill_ids'] = example_ids
        actions.append(item)
        practice.write(folder / 'actions.json', actions)
        report['decision_count'] = len(actions)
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
                if (draw_enabled and afforded and (
                        (not decision['continue'] and last_decline_step!=start) or
                        (decision['continue'] and decision['purpose'] in ('observe','recover') and not draw_prompted))):
                    if decision['continue']:
                        draw_prompted=True
                    else:
                        declined=True
                        draw['decline_replans']+=1
                        last_decline_step=start
                    raise ValueError('The current independent views identify an elbowward test on '+
                        ', '.join(last_evidence['draw_sides'])+'. Inspect the visible limb direction and select '
                        'draw_elbowward using its reviewed robot/axis/sign if safe; cuff lips need not be visible. '
                        'If the present camera shows a hazard or the direction is uncertain, describe it and decline.')
                if (draw_enabled and decision['continue'] and decision['purpose']=='observe'
                        and any(i.get('decision',{}).get('purpose')=='observe' and i.get('settled_step')==start
                                for i in actions[:-1])):
                    raise ValueError('This exact stationary geometry was already inspected. Use an independently '
                                     'safe draw or changed recovery, or explicitly decline; no repeated neutral padding.')
                if not decision['continue']:
                    if draw_enabled:
                        item['held_without_motion']=decision.get('reason') or 'No proposed safe next motion'
                        practice.write(folder/'actions.json',actions)
                        recheck='actor_declined'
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
        before = obs
        report['activity'] = 'executing_action'
        write_report(folder, report, on_update)
        immediate = start
        while immediate < start + decision['steps']:
            count = min(MAX_ACTION_STEPS, start + decision['steps'] - immediate)
            practice.wait_for_fresh(report)
            result = sim.dispatch('act', {'action': action.tolist(), 'steps': count})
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
            result = sim.dispatch('act', {'action': np.zeros((2, 9)).tolist(), 'steps': count})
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
        practice.write(folder / 'actions.json', actions)
        write_report(folder, report, on_update)
        if decision['steps'] > MAX_ACTION_STEPS:
            review = dict(verdict='uncertain', views=[], evidence='긴 준비 이송 완료. 현재 시야로 2–5스텝 확인 동작을 선택하십시오.')
        elif report.get('branch_source'):
            from participant.ops import atlas_branch
            report['activity']='independent_review'
            write_report(folder,report,on_update)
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
            if not draw_motion and decision['side'] in review.get('draw_sides',()):
                review['draw_adjustment']=('The working pad/base moved less than 0.2 mm; the same draped edge and '
                    'opposite support stayed in place and the reviewer still sees a signed clear path. Inspect '
                    'current clearance and increase the magnitude on its reviewed axis within 0.12, or use both '
                    'allowed steps, before judging this direction ineffective. Keep both numeric grippers at 0.')
            practice.write(folder/'actions.json',actions)
            if (draw['draw_window_transitions']<draw['minimum_draw_transitions'] and review.get('draw_sides')
                    and not review.get('source_anchor_lost') and review.get('contact_issue') not in ('unsafe','slipped_wrist')):
                # A real settled draw earned another planning window. Rejected or idle requests cannot renew it.
                draw['decision_limit']=max(draw['decision_limit'],index+1+forearm.MAX_DECISIONS)
                draw_prompted=False
            if extended_draw:
                forearm.renew(draw,review,decision['side'],index+1,settled)
                forearm.renew_narrowing(draw,review,decision['side'],index+1)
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
                draw['decision_limit']=max(draw['decision_limit'],index+1+forearm.MAX_DECISIONS)
                draw['draw_limit']=max(draw['draw_limit'],draw['applied']+forearm.MAX_DRAWS)
                draw_prompted=False
                last_decline_step=None
                guidance=(actor_prompt(gate,target,method,wrist_micro=True,continuous=True)+'\n'+forearm.GUIDE+
                          '\nThe previous target was attained in this same live scene. Preserve it and work toward '+GATES[target])
            # Keep the acquired partial position while testing the next increment in the same scene.
            report['best_wrist_levels']=review['wrist_levels']
            report['best_garment_entry_levels']=review.get('garment_entry_levels',{})
            report['best_forearm_positions']=review.get('earned_forearm_positions',{})
            report['best_covered_white_stripes']=review.get('covered_white_stripes',source.get('covered_white_stripes',{}))
            if review.get('white_stripe_advance'):
                draw['decision_limit']=max(draw['decision_limit'],index+1+forearm.MAX_DECISIONS)
                draw['draw_limit']=max(draw['draw_limit'],draw['applied']+forearm.MAX_DRAWS)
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
                actor = practice.make_actor(folder / 'actor')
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
