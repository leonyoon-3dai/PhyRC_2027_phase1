#!/usr/bin/env python3
"""Continuous fresh-reset two-lane collection. Public projections contain only review data."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from participant.ops import atlas_experiment as experiment
from participant.ops import atlas_groups as groups
from participant.ops import atlas_terminal_record as terminal
from participant.ops import atlas_draw_counts as draw_counts
from participant.ops import atlas_branch_campaign as branches
from participant.ops import atlas_recipes as recipes
from participant.collection import atlas_presentation, atlas_wrist_micro
from participant.collection.checkpoint import sha256
from participant.collection.codex_actor import SOL_MODEL
from participant.collection.atlas import MILESTONES, TRIAL_BUDGET, VERSION, failure_mode
from tools.review_wide_media import wide_clip, wide_panel
from tools.segment_review import Conflict, control_state, get_segment, request_intervention, submit_feedback, validate_direction
from PIL import Image

OUT = ROOT / 'output'
ATLAS = OUT / 'atlas'
LIVE = OUT / 'atlas-live'
LEDGER = ATLAS / 'campaign.json'
PYTHON = ROOT / '.venv/bin/python'
MODEL, EFFORT = SOL_MODEL, 'ultra'
SIDES = ('left', 'right')
PLANS = (
    ('R0 지지 · R1 바깥 밑단 재파지', 'R0 supports the right side. R1 adjusts to a separately visible outer yellow hem fold by the left hand, checks a short lift, and leads elbowward. Alternate sides once the supporting wrist is visibly retained.'),
    ('반대편 지지 · 한 손목씩 소매 입구 정렬', 'Keep a supported left wrist with R1 while R0 aligns the free rim in front of the right fingertips from an oblique view. Check both wrists before pulling. Alternate short forearm advances to settle the near cuff toward each elbow.'),
    ('입구 재형성 · 베이스 각도 수정', 'Use two table-supported free lips with slack. If pickup or wrist passage stalls, alter the free base approach angle first, then approach the same visible opening side-on while the other grip supports the cloth.'),
    ('A · 짧은 수직 시험 상승으로 파지 확인', 'For a new grasp, use a short vertical lift of the identified fold for the proof displacement. Keep the partner support steady. Check the fold at the pads after the added neutral settle.'),
    ('B · 예정 당김 방향으로 파지 확인', 'For a new grasp, use a short displacement of the identified fold ALONG THE INTENDED PULL direction for the proof displacement. Keep the partner support steady. Check the fold at the pads after the added neutral settle.'),
    ('7번 양측 파지 재현 · 바로 손 앞으로 운반',
     'After two independently retained supports, begin a 12–20 transition transport toward the hands on a visible unobstructed route, keeping the garment mouth open. Check any newly doubtful support or obstructed route before continuing.'),
    ('7번 양측 파지 재현 · 입구 확인 뒤 손 앞으로 운반',
     'After two independently retained supports, perform one short opening_lifted test first: separate the two visible lips with slack and check aperture under neutral settling. When retained, transport toward the hands on the same route.'),
    ('양측 파지 확인 · 첫 운반 최대 20전이', 'Limit the first transport action toward the hands to at most 20 transitions.'),
    ('양측 파지 확인 · 첫 운반 최대 5전이', 'Limit the first transport action toward the hands to at most 5 transitions.'),
    ('단계별 비교 · 검증된 기준 계획', ''),
    ('단계별 비교 · 한 가지 변경 계획', ''),
)
DIRECT_TRANSPORT, OPEN_THEN_TRANSPORT = 5, 6
REFERENCE = 'atlas-demo0007-a01'
GRASP_REFERENCE = ('From a fresh table, reproduce the demonstrated two-support sequence. Identify two distinct yellow edge folds. '
                   'Pinch the first fold, make a short vertical lift and verify the same fold follows and stays after settling, '
                   'using the wrist view plus a table-referenced head view. Keep this support fixed while the other robot '
                   'makes the same short vertical lift on the opposite fold. Verify both supports. '
                   'In the reference the first support was retained at boundary 83 and both at 105. '
                   'Judge each contact in the current camera views. If occluded, change the sightline; after an actual slip, '
                   'reacquire a visible edge with the other support anchored.')
FULL = 'After durable bilateral elbow coverage, trace the actual collar over the crown, seat each shoulder, check both hands through distinct cuffs and the V-neck facing forward. Preserve confirmed grips and clear the head and face. Continue to full dressing.'
LIMITS = '접촉 가설별 한정 복구 후 자동 다음 시연 · 320전이 · 50점'
STOP = '양팔 확인 · ' + LIMITS
FULL_STOP = LIMITS
DRAIN = ATLAS / 'drain.json'
FEEDBACK_HOLD_REASON = 'operator_feedback_required_before_next_demo'
R0_LOWER_REQUEST = ATLAS / 'r0-lower-pair-request.json'
MEDIA_VERSIONS = {}
PROGRESS_ENDS = {'visual_plateau', 'repeated_probe_failure', 'recovery_exhausted', 'bilateral_elbow_visual', 'full_score', 'hard_horizon', 'environment_end'}


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def read(path):
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return {}


def write(path, data):
    # Web relay and backup run under the shared group. Preserve the existing 0640
    # mode while allowing independent control requests to race without a shared .part.
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            os.fchmod(stream.fileno(), 0o640)
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    tmp.replace(path)


def launch_hold():
    path = ATLAS / 'defer-launch'
    try:
        hold = json.loads(path.read_bytes())
    except FileNotFoundError:
        return None
    except (ValueError, OSError):
        return {}
    return hold if isinstance(hold, dict) else {}


def launch_approved(run, *, independent=False, staged_run=None, automatic=False):
    hold = launch_hold()
    if independent and (hold is None or run != staged_run):
        return False
    if automatic:
        return (independent and hold.get('reason') == FEEDBACK_HOLD_REASON
                and hold.get('auto_continue_reviewed_terminal') is True)
    if hold is None:
        return True
    if hold.get('reason') != FEEDBACK_HOLD_REASON:
        return False
    approved = hold.get('approved_run_ids')
    return isinstance(approved, list) and run in approved


def automatic_feedback_pending(row):
    from participant.ops.atlas_plan_hold import frame_notes

    lane=row['lane']
    rid=row['run_id']
    folder=OUT/'atlas-continuations'/rid
    paths=[ATLAS/f'{lane}-feedback.json', *ATLAS.glob(f'{lane}-feedback-*.json')]
    for path in paths:
        try:
            message=read(path)
        except (OSError,ValueError):
            return True
        if not isinstance(message,dict):
            return True
        if message and message.get('run_id',rid)==rid:
            return True
    if (folder/'operator-close.json').exists():
        return True
    try:
        return bool(frame_notes(folder,row['step']))
    except (OSError,ValueError):
        return True


def automatic_lane_request(data, row, hold):
    if (hold.get('auto_continue_reviewed_terminal') is not True or row.get('status')!='waiting_peer'
            or row.get('reason')!='budget_exhausted' or row.get('qc') is not True
            or row.get('start_mode')!='checkpoint' or row.get('demo',0)<69 or row.get('step')!=200
            or row.get('automatic_handoff_error')
            or not any(p.get('run_id')==row['run_id'] and p.get('lane')==row['lane']
                       and p.get('status')=='closed' and p.get('qc') is True and p.get('step')==row['step']
                       for p in data['completed'])
            or automatic_feedback_pending(row)):
        return None
    from participant.ops.atlas_recorded_terminal import freeze_automatic_terminal

    target=run_id(row['demo']+2,1)
    source=freeze_automatic_terminal(OUT,row['run_id'],target)
    return dict(after_run=row['run_id'],run_id=target,source=source.relative_to(OUT).as_posix(),
                method=row['continuation_method'])


def independent_lane_launch_allowed(row, history, independent):
    automatic=row.get('automatic_source_request')==row['run_id']
    staged=row.get('automatic_source_request') if automatic else row.get('operator_source_request')
    lower_profile = branches.R0_LOWER_PAIR.get(row['run_id'])
    if (independent and lower_profile and staged == row['run_id'] and row.get('source_initial_r0_lower') is True
            and row.get('parent_run_id') == lower_profile['previous'] and launch_hold() is None):
        return True
    if not launch_approved(row['run_id'],independent=independent,staged_run=staged,automatic=automatic):
        return False
    if not automatic:
        return True
    hold=launch_hold() or {}
    requests=hold.get('lane_requests')
    override=requests.get(row['lane']) if isinstance(requests,dict) else None
    override=override if isinstance(override,dict) else {}
    prior=next((entry for entry in reversed(history) if entry['run_id']==row.get('parent_run_id')),None)
    return bool(prior and override.get('after_run')!=prior['run_id'] and not automatic_feedback_pending(prior))


def rear_guide_retry_source(previous, target_id):
    if (previous['run_id']!='atlas-demo0088-a01' or target_id!='atlas-demo0088-a02' or previous['lane']!='right'
            or not groups.technical_only(previous) or previous.get('reason')!='technical_interruption'
            or previous.get('r0_rear_guide') is not True):
        raise ValueError('Rear guide retry requires the exact closed zero-motion 88-a01 attempt')
    folder=OUT/'atlas-continuations'/previous['run_id']
    report_path=folder/'report.json'
    report=read(report_path)
    actions=folder/'actions.json'
    capture=read(folder/'rollout/capture.json')
    original=OUT/previous['branch_source']
    original_hash=sha256(original)
    if (report.get('run_id')!=previous['run_id'] or report.get('status')!='error' or not report.get('finished_utc')
            or report.get('error')!='ActorError: Codex inference timed out; no action returned'
            or report.get('acknowledged_steps')!=0 or report.get('decision_count')!=0
            or report.get('capture_qc') is not False or report.get('r0_rear_guide') is not True
            or read(actions)!=[] or sha256(actions)!=report.get('actions_sha256')
            or capture.get('steps')!=0 or capture.get('requests')!=1 or capture.get('complete') is not False
            or capture.get('termination_reason')!='operator_finished'
            or report.get('parent_source')!=previous['branch_source'] or original.resolve()!=original
            or original_hash!=report.get('parent_source_sha256') or original_hash!=report.get('source_identity_sha256')
            or original_hash!=previous.get('source_identity_sha256')):
        raise ValueError('Rear guide retry lacks its original zero-motion timeout evidence')
    source=read(original)
    if (source.get('target_run')!=previous['run_id'] or source.get('branch_lane')!='right'
            or source.get('source_run')!='atlas-demo0086-a01' or source.get('source_run')!=report.get('source_run')
            or source.get('source_step')!=150 or source.get('source_step')!=report.get('source_step')
            or not source.get('slot_sha256') or source['slot_sha256']!=report.get('source_slot_sha256')
            or source['slot_sha256']!=previous.get('source_slot_sha256')):
        raise ValueError('Rear guide retry must keep the original 86-a01 review slot at 150')
    return dict(source,target_run=target_id),sha256(report_path)


def approach_restart_source(previous, profile, load_source):
    previous_id, donor = profile['previous'], profile['donor']
    expected = f'atlas-branches/continuity/{donor}-for-{previous_id.removeprefix("atlas-demo")}.json'
    if (previous['run_id'] != previous_id or previous.get('branch_source') != expected
            or previous.get('step') != 0 or previous.get('qc') is not False
            or previous.get('reason') != 'planned_shutdown' or previous.get('r0_approach_and_lower') is not True):
        raise ValueError('Approach restart requires its preceding zero-motion planned stop')
    folder = OUT/'atlas-continuations'/previous_id
    original, report_path, action_log = OUT/expected, folder/'report.json', folder/'actions.json'
    if any(path.resolve() != path or not path.is_file() for path in (original, report_path, action_log)):
        raise ValueError('Approach restart requires canonical evidence for the preceding attempt')
    report, actions = read(report_path), read(action_log)
    original_hash = sha256(original)
    if (report.get('run_id') != previous_id or report.get('branch_lane') != profile['lane']
            or report.get('status') != 'stopped_by_window' or report.get('activity') != 'closed'
            or report.get('reason') != 'campaign_drain_requested' or report.get('error') is not None
            or not report.get('finished_utc') or report.get('acknowledged_steps') != 0
            or report.get('capture_qc') is not False or report.get('r0_approach_and_lower') is not True
            or report.get('parent_source') != expected or report.get('parent_source_sha256') != original_hash
            or report.get('source_identity_sha256') != original_hash or previous.get('source_identity_sha256') != original_hash
            or sha256(action_log) != report.get('actions_sha256')
            or not isinstance(actions,list) or len(actions) != report.get('decision_count')
            or any(item.get('start_step') != 0 or not item.get('held_without_motion') or any(
                key in item for key in ('applied_action','action_end_step','settled_step')) for item in actions)):
        raise ValueError('Approach restart lacks closed, zero-motion evidence for the preceding attempt')
    source = load_source(original)
    if (source.get('target_run') != previous_id or source.get('branch_lane') != profile['lane']
            or not donor == source.get('source_run') == report.get('source_run') == previous.get('source_run')
            or not 4 == source.get('source_step') == source.get('slot_observation_step') == report.get('source_step')
                    == previous.get('source_checkpoint_step')
            or not source.get('slot_sha256') or not source['slot_sha256'] == report.get('source_slot_sha256')
                    == previous.get('source_slot_sha256')):
        raise ValueError('Approach restart requires the original same-lane four-transition donor')
    return source, sha256(report_path)


def validate_r0_lower_retry(previous):
    profile = branches.R0_LOWER_RETRY
    prior = branches.R0_LOWER_PAIR[profile['previous']]
    folder = OUT/'atlas-continuations'/profile['previous']
    report_path = folder/'report.json'
    actions_path = folder/'actions.json'
    report, actions = read(report_path), read(actions_path)
    decision = actions[0] if isinstance(actions,list) and len(actions)==1 else {}
    if (previous.get('run_id')!=profile['previous'] or previous.get('lane')!=profile['lane']
            or previous.get('status')!='closed' or previous.get('attempt')!=1 or previous.get('step')!=0
            or previous.get('qc') is not False or previous.get('physical_started') is not True
            or previous.get('branch_source')!=prior['path']
            or previous.get('source_identity_sha256')!=sha256(OUT/prior['path'])
            or previous.get('source_identity_sha256')!=report.get('source_identity_sha256')
            or report.get('run_id')!=profile['previous'] or report.get('activity')!='closed'
            or not report.get('finished_utc') or report.get('status')!='uncertain' or report.get('error') is not None
            or report.get('closure_reason')!='initial_r0_lower_unconfirmed'
            or report.get('physical_started') is not True or report.get('acknowledged_steps')!=0
            or report.get('source_run')!=profile['donor'] or report.get('source_step')!=profile['step']
            or report.get('source_slot_sha256')!=profile['slot_sha256']
            or (report.get('source_check') or {}).get('verdict')!='anchor_retained'
            or report.get('decision_count')!=1 or report.get('actions_sha256')!=sha256(actions_path)
            or decision.get('phase')!='r0_arm_lower' or decision.get('start_step')!=0
            or (decision.get('decision') or {}).get('purpose')!='stop' or not decision.get('held_without_motion')
            or any(key in decision for key in ('applied_action','action_end_step','settled_step'))):
        raise ValueError('R0 lowering retry requires the exact closed, zero-motion Atlas 109 first attempt')
    return sha256(report_path)


def validate_r1_clockwise_yaw_start_retry(previous, profile):
    original=branches.R1_CONTINUED_CLOCKWISE_YAW_SOURCES[previous['run_id']]
    source=OUT/original['path']
    folder=OUT/'atlas-continuations'/previous['run_id']
    report_path=folder/'report.json'
    actions_path=folder/'actions.json'
    report=read(report_path)
    restoration=report.get('source_check') or {}
    identity=sha256(source)
    if (not groups.technical_only(previous) or source.resolve()!=source
            or previous.get('branch_source')!=original['path'] or previous.get('source_identity_sha256')!=identity
            or report.get('schema')!='phyrc-atlas-paired-branch-v1' or report.get('run_id')!=previous['run_id']
            or report.get('branch_lane')!=profile['lane'] or report.get('activity')!='closed'
            or not report.get('finished_utc') or report.get('status')!='error'
            or report.get('error')!='TypeError: list indices must be integers or slices, not tuple'
            or report.get('physical_started') is not True or report.get('capture_qc') is not False
            or report.get('acknowledged_steps')!=0 or report.get('decision_count')!=0
            or report.get('source_r1_clockwise_yaw_continue') is not True
            or restoration.get('anchor_retained') is not True
            or report.get('parent_source')!=original['path'] or report.get('parent_source_sha256')!=identity
            or report.get('source_identity_sha256')!=identity
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'))
                !=(profile['donor'],profile['step'],profile['slot_sha256'])
            or read(actions_path)!=[] or sha256(actions_path)!=report.get('actions_sha256')):
        raise ValueError('The R1 yaw retry requires the exact zero-motion startup failure and its original donor')
    return sha256(report_path)


def validate_zero_motion_grasp_predecessor(previous, profile, terminal_slot):
    """Accept the prior close-only attempt as closed while using the older reviewed physical donor."""
    run = previous['run_id']
    original = branches.R1_GRASP_AT_POSE_SOURCES[run]
    folder = OUT/'atlas-continuations'/run
    report_path, actions_path = folder/'report.json', folder/'actions.json'
    report = read(report_path)
    capture = read(folder/'rollout/capture.json')
    identity = sha256(OUT/original['path'])
    transcript = [json.loads(line) for line in (folder/'rollout/operator.jsonl').read_text().splitlines()]
    requests = [(item.get('tool'),item.get('executed_steps'),item.get('end_step')) for item in transcript
                if item.get('event')=='request_finished']
    if (terminal_slot['sha256']!=profile['previous_terminal_sha256']
            or report.get('run_id')!=run or report.get('branch_lane')!=profile['lane'] or report.get('activity')!='closed'
            or report.get('status')!='uncertain' or report.get('closure_reason')!='r1_vertical_yellow_grasp_target_unconfirmed'
            or report.get('error') is not None or report.get('finished_utc') is None
            or report.get('acknowledged_steps')!=0 or report.get('capture_qc') is not False
            or report.get('physical_started') is not True or report.get('source_r1_grasp_at_pose') is not True
            or report.get('terminal_r1_gripper_closed') is not False
            or (report.get('source_check') or {}).get('anchor_retained') is not True
            or report.get('parent_source')!=original['path'] or report.get('source_identity_sha256')!=identity
            or report.get('parent_source_sha256')!=identity or report.get('source_run')!=original['donor']
            or report.get('source_step')!=original['step'] or report.get('source_slot_sha256')!=original['slot_sha256']
            or report.get('actions_sha256')!=sha256(actions_path) or read(actions_path)!=[]
            or capture.get('schema')!='participant-live-capture-v2' or capture.get('steps')!=0
            or capture.get('termination_reason')!='operator_finished' or capture.get('requests')!=2
            or requests!=[('observe',0,0),('finish_episode',0,0)]):
        raise ValueError('The earlier right checkpoint requires its exact intervening zero-motion grasp closure')
    return sha256(report_path)


def validate_zero_motion_yaw_predecessor(previous, profile, terminal_slot):
    run = previous['run_id']
    original = branches.R1_FACE_WEARER_AFTER_EXTENSION_SOURCES[run]
    folder = OUT/'atlas-continuations'/run
    report_path, actions_path = folder/'report.json', folder/'actions.json'
    report = read(report_path)
    capture = read(folder/'rollout/capture.json')
    identity = sha256(OUT/original['path'])
    transcript = [json.loads(line) for line in (folder/'rollout/operator.jsonl').read_text().splitlines()]
    requests = [(item.get('tool'),item.get('executed_steps'),item.get('end_step')) for item in transcript
                if item.get('event')=='request_finished']
    if (terminal_slot['sha256']!=profile['previous_terminal_sha256']
            or report.get('run_id')!=run or report.get('branch_lane')!=profile['lane'] or report.get('activity')!='closed'
            or report.get('status')!='uncertain' or report.get('closure_reason')!='r1_face_wearer_native_clearance_stop'
            or report.get('error') is not None or not report.get('finished_utc')
            or report.get('acknowledged_steps')!=0 or report.get('decision_count')!=0
            or report.get('capture_qc') is not False or report.get('physical_started') is not True
            or report.get('source_r1_face_wearer_continuation') is not True
            or (report.get('source_check') or {}).get('verified_support') is not True
            or not all(report.get(f'terminal_r{i}_gripper_closed') is True for i in (0,1))
            or report.get('parent_source')!=original['path'] or report.get('source_identity_sha256')!=identity
            or report.get('parent_source_sha256')!=identity
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'))
                !=(original['donor'],original['step'],original['slot_sha256'])
            or report.get('actions_sha256')!=sha256(actions_path) or read(actions_path)!=[]
            or capture.get('schema')!='participant-live-capture-v2' or capture.get('steps')!=0
            or capture.get('termination_reason')!='operator_finished' or capture.get('requests')!=1
            or requests!=[('finish_episode',0,0)]):
        raise ValueError('The earlier right checkpoint requires the exact intervening zero-motion yaw clearance stop')
    return sha256(report_path)


def validate_zero_motion_extension_predecessor(previous, profile, terminal_slot):
    from participant.ops.atlas_branch_source import read_source
    from participant.ops.atlas_review_slot_source import verify_r1_holding_attachments

    run = previous['run_id']
    original = branches.R1_HELD_EXTENSION_AFTER_YAW_SOURCES[run]
    folder = OUT/'atlas-continuations'/run
    report_path, actions_path = folder/'report.json', folder/'actions.json'
    report = read(report_path)
    capture = read(folder/'rollout/capture.json')
    source_path = OUT/original['path']
    identity = sha256(source_path)
    transcript = [json.loads(line) for line in (folder/'rollout/operator.jsonl').read_text().splitlines()]
    requests = [(item.get('tool'),item.get('executed_steps'),item.get('end_step')) for item in transcript
                if item.get('event')=='request_finished']
    if (terminal_slot['sha256']!=profile['previous_terminal_sha256']
            or report.get('run_id')!=run or report.get('branch_lane')!=profile['lane'] or report.get('activity')!='closed'
            or report.get('status')!='uncertain' or report.get('source_restore_rejected') is not True
            or report.get('error') is not None or not report.get('finished_utc')
            or report.get('acknowledged_steps')!=0 or report.get('decision_count')!=0
            or report.get('capture_qc') is not False or report.get('physical_started') is not True
            or report.get('source_r1_held_extension') is not True
            or (report.get('source_check') or {}).get('verdict')!='uncertain'
            or report.get('parent_source')!=original['path'] or report.get('source_identity_sha256')!=identity
            or report.get('parent_source_sha256')!=identity
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'))
                !=(original['donor'],original['step'],original['slot_sha256'])
            or report.get('actions_sha256')!=sha256(actions_path) or read(actions_path)!=[]
            or capture.get('schema')!='participant-live-capture-v2' or capture.get('steps')!=0
            or capture.get('termination_reason')!='operator_finished' or capture.get('requests')!=1
            or requests!=[('finish_episode',0,0)]):
        raise ValueError('The extension recheck requires the exact intervening zero-motion visual stop')
    restored = folder/'rollout/checkpoints/terminal-000000/slot_terminal-000000.npz'
    if sha256(restored)!=terminal_slot['sha256']:
        raise ValueError('The extension recheck terminal slot differs from its recorded identity')
    source = read_source(source_path)
    verify_r1_holding_attachments(restored,OUT/Path(source['slot_path']).relative_to('/output'),[256,256])
    return sha256(report_path)


def validate_zero_motion_frontal_predecessor(previous, profile, terminal_slot):
    import numpy as np
    from participant.ops.atlas_branch_source import read_source

    run = previous['run_id']
    original = branches.R1_FRONTAL_FACE_SOURCES[run]
    folder = OUT/'atlas-continuations'/run
    report_path, actions_path = folder/'report.json', folder/'actions.json'
    report = read(report_path)
    capture = read(folder/'rollout/capture.json')
    source_path = OUT/original['path']
    identity = sha256(source_path)
    review = report.get('source_check') or {}
    transcript = [json.loads(line) for line in (folder/'rollout/operator.jsonl').read_text().splitlines()]
    requests = [(item.get('tool'),item.get('executed_steps'),item.get('end_step')) for item in transcript
                if item.get('event')=='request_finished']
    if (terminal_slot['sha256']!=profile['previous_terminal_sha256'] or report.get('run_id')!=run
            or report.get('branch_lane')!=profile['lane'] or (report.get('activity'),report.get('status'))!=('closed','error')
            or report.get('error')!="ImportError: cannot import name 'atlas_r1_frontal_face' from 'participant.ops' (unknown location)"
            or not report.get('finished_utc') or report.get('closure_reason') is not None
            or report.get('acknowledged_steps')!=0 or report.get('decision_count')!=0
            or report.get('capture_qc') is not False or report.get('physical_started') is not True
            or report.get('source_r1_frontal_face') is not True or review.get('anchor_retained') is not True
            or review.get('native_restore_checked') is not True or review.get('review_kind')!='frontal_face_native_restore'
            or report.get('parent_source')!=original['path'] or report.get('source_identity_sha256')!=identity
            or report.get('parent_source_sha256')!=identity
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'))
                !=(profile['donor'],profile['step'],profile['slot_sha256'])
            or report.get('actions_sha256')!=sha256(actions_path) or read(actions_path)!=[]
            or capture.get('schema')!='participant-live-capture-v2' or capture.get('steps')!=0
            or capture.get('termination_reason')!='operator_finished' or capture.get('requests')!=1
            or requests!=[('finish_episode',0,0)]):
        raise ValueError('Frontal recheck requires the exact intervening zero-motion startup interruption')
    restored = folder/'rollout/checkpoints/terminal-000000/slot_terminal-000000.npz'
    if sha256(restored)!=terminal_slot['sha256']:
        raise ValueError('Frontal recheck terminal slot differs from its recorded identity')
    source = read_source(source_path)
    with np.load(restored,allow_pickle=False) as trial, \
            np.load(OUT/Path(source['slot_path']).relative_to('/output'),allow_pickle=False) as donor:
        if (int(trial['r1_grab_ci'])!=-1 or int(donor['r1_grab_ci'])!=-1
                or not len(trial['r0_grab_idx']) or not np.array_equal(trial['r0_grab_idx'],donor['r0_grab_idx'])):
            raise ValueError('Frontal recheck must retain the original R0 cloth hold with R1 open')
    return sha256(report_path)


def validate_r0_retract_startup_retry(previous, profile, terminal_slot):
    folder=OUT/'atlas-continuations'/previous['run_id']
    report_path=folder/'report.json'
    report,state,capture=(read(path) for path in (report_path,folder/'state.json',folder/'rollout/capture.json'))
    actions=read(folder/'actions.json')
    original=branches.R0_RETRACT_HELD_SOURCES[previous['run_id']]
    if (previous.get('reason')!='technical_interruption' or previous.get('step')!=0
            or previous.get('source_r0_retract_held') is not True or terminal_slot.get('step')!=0
            or previous.get('branch_source')!=original['path']
            or previous.get('source_identity_sha256')!=sha256(OUT/original['path'])
            or state.get('status')!='error' or state.get('reason')!='technical_error' or state.get('step')!=0
            or report.get('acknowledged_steps')!=0 or report.get('capture_qc') is not False
            or report.get('source_check',{}).get('verdict')!='native_pose_and_jaws_match'
            or capture.get('steps')!=0 or capture.get('complete') is not False
            or len(actions)!=1 or actions[0].get('start_step')!=0
            or any(key in actions[0] for key in ('applied_action','action_end_step','settled_step'))):
        raise ValueError('The R0 retraction retry requires the original interrupted zero-transition record')
    return sha256(report_path)


def validate_r1_front_grasp_start_retry(previous, profile, terminal_slot):
    folder=OUT/'atlas-continuations'/previous['run_id']
    report_path=folder/'report.json'
    report=read(report_path)
    source=OUT/branches.R1_FRONT_GRASP_CCW_SOURCES[previous['run_id']]['path']
    review=report.get('r1_front_grasp_ccw_visual_review') or {}
    views=set(review.get('views',()))
    if (previous.get('step')!=0 or terminal_slot.get('step')!=0 or previous.get('qc') is not False
            or previous.get('source_identity_sha256')!=sha256(source)
            or report.get('activity')!='closed' or report.get('status')!='uncertain'
            or report.get('closure_reason')!='r1_front_grasp_ccw_target_unconfirmed'
            or report.get('acknowledged_steps')!=0 or report.get('capture_qc') is not False
            or report.get('source_check',{}).get('verdict')!='native_pose_and_jaws_match'
            or report.get('source_r1_front_grasp_color')!=profile['r1_front_grasp_color']
            or review.get('grounded') is not False or views!={'robot_1_wrist','robot_1_head','robot_0_wrist'}
            or read(folder/'rollout/capture.json').get('steps')!=0 or read(folder/'actions.json')!=[]):
        raise ValueError('The R1 grasp retry requires its original zero-transition camera-gate stop')
    return sha256(report_path)


def validate_r1_front_grasp_entry_retry(previous, profile, terminal_slot):
    folder=OUT/'atlas-continuations'/previous['run_id']
    report_path=folder/'report.json'
    report=read(report_path)
    original=branches.R1_FRONT_GRASP_CCW_SOURCES[previous['run_id']]
    if (previous.get('step')!=0 or terminal_slot.get('step')!=0 or previous.get('qc') is not False
            or previous.get('source_identity_sha256')!=sha256(OUT/original['path'])
            or report.get('activity')!='closed' or report.get('status')!='operator_feedback'
            or report.get('closure_reason')!='r1_front_grasp_ccw_operator_feedback'
            or report.get('working_phase')!='r1_front_grasp_ccw_approach'
            or report.get('source_r1_front_grasp_base_entry') is not True
            or report.get('source_r1_front_grasp_color')!=profile['r1_front_grasp_color']
            or report.get('acknowledged_steps')!=0 or report.get('capture_qc') is not False
            or report.get('source_check',{}).get('verdict')!='native_pose_and_jaws_match'
            or read(folder/'rollout/capture.json').get('steps')!=0 or read(folder/'actions.json')!=[]):
        raise ValueError('The R1 base entry retry requires the original zero-transition operator stop')
    return sha256(report_path)


def stage_independent_lane(data, row, request, *, automatic=False):
    previous_id = request['after_run']
    target_id = request['run_id']
    previous = next((r for r in reversed(data['completed']) if r['run_id'] == previous_id), None)
    if (previous is None or previous['lane'] != row['lane'] or previous.get('status') != 'closed'
            or row['run_id'] not in (previous_id, target_id)
            or row['status'] not in ('waiting_peer', 'queued')
            or row.get('operator_source_request') == target_id
            or automatic and row.get('automatic_source_request') == target_id):
        return row
    relative = Path(request['source'])
    if relative.is_absolute() or '..' in relative.parts:
        raise ValueError('Operator-selected source must be relative to output')
    from participant.ops.atlas_branch_source import read_source
    r0_crown_lead=request.get('r0_crown_lead') is True
    r0_crown_continue=request.get('r0_crown_continue') is True
    r0_continue_with_retreat=request.get('r0_continue_with_retreat') is True
    r0_left_shoulder_view=request.get('r0_left_shoulder_view') is True
    r0_rear_guide=request.get('r0_rear_guide') is True
    r0_wrist_probe=request.get('r0_wrist_probe') is True
    r0_arm_lower=request.get('r0_arm_lower') is True
    r0_approach_and_lower=request.get('r0_approach_and_lower') is True
    resume=branches.SAME_DEMO_REVIEW_RESUMES.get(target_id)
    guided=branches.AUTONOMOUS_GUIDANCE_STARTS.get(target_id)
    autonomous=branches.autonomous_review(target_id,r0_crown_lead,r0_approach_and_lower,
                                          request.get('r0_autonomous_review') is True)
    if resume and (resume!=(row['lane'],previous_id) or request.get('recheck_uncertain_start') is True):
        raise ValueError('Same-demonstration review requires the approved active lane and a saved terminal')
    if r0_crown_continue and (not r0_crown_lead or automatic):
        raise ValueError('G5 continuation requires explicit operator approval and its crown-lead profile')
    if r0_continue_with_retreat and not r0_crown_continue:
        raise ValueError('G5 retreat requires the open-R1 continuation profile')
    if r0_left_shoulder_view and (not r0_crown_continue or r0_continue_with_retreat):
        raise ValueError('G5 left shoulder view requires its own open-R1 continuation profile')
    if r0_rear_guide and (not r0_crown_continue or r0_continue_with_retreat or r0_left_shoulder_view):
        raise ValueError('G5 rear guide requires its own open-R1 continuation profile')
    if r0_wrist_probe and (not r0_crown_continue or r0_continue_with_retreat or r0_left_shoulder_view or r0_rear_guide):
        raise ValueError('G5 wrist probe requires its own open-R1 continuation profile')
    if r0_arm_lower and (not r0_crown_continue or any((r0_continue_with_retreat,r0_left_shoulder_view,
                                                      r0_rear_guide,r0_wrist_probe))):
        raise ValueError('G5 arm lowering requires its own open-R1 continuation profile')
    if r0_approach_and_lower and (not r0_crown_continue or any((r0_continue_with_retreat,r0_left_shoulder_view,
                                                              r0_rear_guide,r0_wrist_probe,r0_arm_lower))):
        raise ValueError('G5 approach and lowering requires its own open-R1 continuation profile')
    approach = branches.approach_profile(target_id,row['lane'],r0_approach_and_lower,request)
    retry=request.get('retry') is True
    recheck=retry and request.get('recheck_uncertain_start') is True
    same_source=retry and r0_rear_guide
    guided_retry=bool(guided and guided.get('retry'))
    pre_physics_retry=bool(guided and guided.get('pre_physics_retry'))
    close_approach_startup=bool(guided and guided.get('close_approach_startup_predecessor'))
    zero_motion_retry=bool(guided and guided.get('zero_motion_retry'))
    zero_motion_terminal=bool(guided and guided.get('zero_motion_terminal'))
    zero_motion_predecessor=bool(guided and guided.get('zero_motion_predecessor'))
    expected_donor_qc=not zero_motion_terminal
    restore_recheck=bool(guided and guided.get('restore_recheck'))
    expected_previous_qc=expected_donor_qc and not (zero_motion_predecessor or pre_physics_retry or restore_recheck)
    donor = previous
    reused_start = None
    operator_lower_retry = target_id == branches.R0_LOWER_RETRY_RUN
    if operator_lower_retry:
        if not (retry and not recheck and not automatic and row['lane']==guided['lane']
                and relative.as_posix()==guided['path'] and request.get('method')==previous['continuation_method']):
            raise ValueError('The operator retry must preserve the approved left-lane method and source')
        retry_report_hash = validate_r0_lower_retry(previous)
        donor = next((entry for entry in reversed(data['completed']) if entry['run_id']==guided['donor']),{})
        if donor.get('status')!='closed' or donor.get('lane')!=row['lane'] or donor.get('qc') is not True:
            raise ValueError('The Atlas 107 donor must have a verified terminal on the same lane')
        terminal_slot=terminal.archive_record(OUT,donor)
        if (not terminal_slot or not terminal_slot['saved'] or terminal_slot['step']!=guided['step']
                or terminal_slot['sha256']!=guided['slot_sha256']):
            raise ValueError('The operator retry requires the original verified 240-transition slot')
    elif guided:
        if (retry!=guided_retry or previous_id!=guided['previous'] or row['lane']!=guided['lane']
                or previous.get('r0_autonomous_review') is not True
                or not zero_motion_retry and previous.get('qc') is not expected_previous_qc
                or not pre_physics_retry and not (OUT/'atlas-continuations'/previous_id/'terminal-slot.json').is_file()):
            raise ValueError('Guided motion requires its prior lane to close at a validated native terminal')
        if guided_retry and (recheck != restore_recheck or automatic or request.get('method')!=previous.get('continuation_method')
                or previous.get('source_run')!=guided['donor'] or previous.get('source_checkpoint_step')!=guided['step']
                or previous.get('source_slot_sha256')!=guided['slot_sha256']):
            raise ValueError('Guided retry requires the original approved start slot and continuation method')
        if guided['donor']!=previous_id:
            donor=next((entry for entry in reversed(data['completed']) if entry['run_id']==guided['donor']),{})
            if donor.get('status')!='closed' or donor.get('lane')!=row['lane']:
                raise ValueError('Guided motion requires its earlier verified donor on the same lane')
        if pre_physics_retry:
            original_profiles = (branches.R1_CLOSE_APPROACH_SOURCES if close_approach_startup
                                 else branches.R1_GRIPPER_AXIS_BACKAWAY_SOURCES)
            original_path = (guided['retry_original_path'] if 'post_close_translation_steps' in guided
                             else original_profiles[previous_id]['path'])
            if (not groups.technical_only(previous) or previous.get('physical_started') is not False
                    or previous.get('start_only_observation') is not False or previous.get('terminal_slot') is not None
                    or previous.get('branch_source') != original_path):
                raise ValueError('The R1 retry requires the exact pre-physics failure on the same source')
        terminal_slot=terminal.archive_record(OUT,donor if pre_physics_retry else previous)
        if (not terminal_slot or not terminal_slot['saved']
                or (terminal_slot['step']!=0 if zero_motion_retry or zero_motion_terminal or zero_motion_predecessor or restore_recheck
                    else terminal_slot['step']<=0)):
            raise ValueError('Guided motion requires its approved saved terminal for the preceding lane run')
        if 'previous_terminal_step' in guided and (terminal_slot['step'],terminal_slot['sha256'])!=(
                guided['previous_terminal_step'],guided['previous_terminal_sha256']):
            raise ValueError('Guided motion requires the exact native terminal of its preceding lane run')
        if 'previous_closure_reason' in guided:
            prior = read(OUT/'atlas-continuations'/previous_id/'report.json')
            if (prior.get('run_id'),prior.get('branch_lane'),prior.get('activity'),
                    prior.get('closure_reason'),prior.get('closure_evidence')) != (
                    previous_id,row['lane'],'closed',guided['previous_closure_reason'],guided['previous_closure_evidence']):
                raise ValueError('Guided motion requires the recorded clearance stop on its preceding lane')
            if guided.get('r1_held_lift') and (prior.get('source_run'),prior.get('source_step'),
                    prior.get('source_slot_sha256')) != (guided['donor'],guided['step'],guided['slot_sha256']):
                raise ValueError('R1 lift requires the same original start as the preceding extension')
        if guided.get('previous_feedback_note_id'):
            prior = read(OUT/'atlas-continuations'/previous_id/'report.json')
            prior_note = prior.get('operator_plan_feedback') or {}
            if (prior.get('run_id')!=previous_id or prior.get('status')!='operator_feedback'
                    or prior_note.get('id')!=guided['previous_feedback_note_id']
                    or guided['donor']!=previous_id and
                        (prior.get('source_run'),prior.get('source_step'),prior.get('source_slot_sha256'))
                        !=(guided['donor'],guided['step'],guided['slot_sha256'])):
                raise ValueError('Guided motion requires the recorded stop from the same original source')
        if guided.get('r1_gripper_view_right') and not guided.get('r1_gripper_view_right_continuation') and (
                previous.get('source_run'),previous.get('source_checkpoint_step'),previous.get('source_slot_sha256')
                )!=(guided['donor'],guided['step'],guided['slot_sha256']):
            raise ValueError('R1 observer-right motion requires the same initial checkpoint as its preceding run')
        if zero_motion_retry:
            retry_report_hash=validate_r1_clockwise_yaw_start_retry(previous,guided)
        if zero_motion_predecessor:
            validate_predecessor = (validate_zero_motion_yaw_predecessor
                                    if guided.get('face_wearer_clearance_predecessor')
                                    else validate_zero_motion_extension_predecessor
                                    if guided.get('held_extension_visual_predecessor')
                                    else validate_zero_motion_frontal_predecessor
                                    if guided.get('frontal_face_import_predecessor')
                                    else validate_r0_retract_startup_retry
                                    if guided.get('r0_retract_startup_retry')
                                    else validate_r1_front_grasp_start_retry
                                    if guided.get('r1_front_grasp_start_retry')
                                    else validate_r1_front_grasp_entry_retry
                                    if guided.get('r1_front_grasp_entry_retry')
                                    else validate_zero_motion_grasp_predecessor)
            predecessor_report_hash=validate_predecessor(previous,guided,terminal_slot)
        if 'reused_run' in guided:
            reused_start=next((entry for entry in reversed(data['completed']) if entry['run_id']==guided['reused_run']),{})
            if (reused_start.get('status')!='closed' or reused_start.get('lane')!=row['lane']
                    or reused_start.get('branch_source')!=guided['reused_path']):
                raise ValueError('The earlier approved orbit start must match both archived source records')
        if guided.get('periodic_source') or guided.get('reconstructed_source'):
            donor_step=terminal_slot['step'] if donor is previous else donor.get('step')
            if type(donor_step) is not int or donor_step<guided['step'] or donor.get('qc') is not True:
                raise ValueError('The verified donor closed before its approved source boundary')
    if approach:
        if retry:
            raise ValueError('An approved approach restart requires a new demonstration')
        restart_source,restart_report_hash = approach_restart_source(previous,approach,read_source)
        donor = next((entry for entry in reversed(data['completed']) if entry['run_id'] == approach['donor']),{})
        if donor.get('status') != 'closed' or donor.get('lane') != row['lane']:
            raise ValueError('The previously validated approach donor must be closed on the same lane')
    if same_source:
        if recheck:
            raise ValueError('Rear guide timeout retry requires its prior source, without a restore-rejection override')
        retry_source,retry_report_hash=rear_guide_retry_source(previous,target_id)

    def approved_source(path):
        source=read_source(path)
        branches.review_display_offset(target_id,source,autonomous)
        branches.guided_start_source(target_id,row['lane'],relative.as_posix(),source)
        if pre_physics_retry and (source.get('source_startup_retry') or {}).get('original_descriptor_sha256')!=previous.get('source_identity_sha256'):
            raise ValueError('The R1 retry requires the unchanged source of its failed first attempt')
        if (source.get('r0_crown_continue') is True)!=r0_crown_continue:
            raise ValueError('An open-R1 G5 source requires its explicit continuation profile')
        if (source.get('r0_continue_with_retreat') is True)!=r0_continue_with_retreat:
            raise ValueError('A G5 retreat source requires its explicit retreat profile')
        if (source.get('r0_left_shoulder_view') is True)!=r0_left_shoulder_view:
            raise ValueError('A G5 left shoulder source requires its explicit view profile')
        if (source.get('r0_rear_guide') is True)!=r0_rear_guide:
            raise ValueError('A G5 rear guide source requires its explicit guide profile')
        if (source.get('r0_wrist_probe') is True)!=r0_wrist_probe:
            raise ValueError('A G5 wrist-probe source requires its explicit probe profile')
        if (source.get('r0_arm_lower') is True)!=r0_arm_lower:
            raise ValueError('A G5 arm-lowering source requires its explicit lift profile')
        if (source.get('r0_approach_and_lower') is True)!=r0_approach_and_lower:
            raise ValueError('A G5 approach-and-lowering source requires its explicit motion profile')
        if r0_crown_continue and (source.get('kind')!='recorded_terminal' or source.get('anchor_robot')!=0
                or source.get('target_run')!=target_id or source.get('branch_lane')!=row['lane']):
            raise ValueError('G5 continuation requires its approved same-lane R0-anchor terminal')
        if r0_continue_with_retreat or r0_left_shoulder_view or r0_rear_guide:
            source_boundary=50 if r0_continue_with_retreat else 150
            periodic_donor=retry_source['source_run'] if same_source else previous_id
            if (source.get('periodic_source') is not True or source.get('source_step')!=source_boundary
                    or source.get('slot_observation_step')!=source_boundary or source.get('source_run')!=periodic_donor):
                raise ValueError(f'G5 continuation requires the preceding same-lane {source_boundary}-transition review slot')
        if ((r0_wrist_probe or r0_arm_lower or r0_approach_and_lower)
                and not (guided and (source.get('periodic_source') or source.get('reconstructed_source')))):
            slot=donor.get('terminal_slot') or {}
            if (donor.get('qc') is not expected_donor_qc or slot.get('saved') is not True or not slot.get('sha256')
                    or source.get('source_run')!=donor['run_id'] or source.get('periodic_source') is True
                    or not source.get('terminal_record') or source.get('slot_sha256')!=slot['sha256']
                    or not donor.get('step')==slot.get('step')==source.get('source_step')==source.get('slot_observation_step')):
                raise ValueError('G5 continuation requires the approved same-lane validated terminal slot')
        if reused_start and (source.get('source_reused_start')!=reused_start['branch_source']
                or not source.get('source_reused_start_sha256')
                or source['source_reused_start_sha256']!=reused_start.get('source_identity_sha256')
                or source['source_run']!=reused_start.get('source_run')
                or source['source_step']!=reused_start.get('source_checkpoint_step')
                or source['slot_sha256']!=reused_start.get('source_slot_sha256')):
            raise ValueError('Rear orbit must reuse the exact earlier approved starting pose and its immutable receipt')
        if approach and any(source.get(field) != restart_source.get(field) for field in (
                'source_run','source_step','slot_path','slot_sha256','slot_receipt_sha256','source_frame_sha256')):
            raise ValueError('The new approach assignment changed the original physical starting pose')
        if same_source:
            identity=dict(source)
            identity.pop('source_rear_ground_marks',None)
            if identity!=retry_source:
                raise ValueError('Rear guide retry changed the frozen source identity')
        return source

    if recheck:
        folder = OUT / 'atlas-continuations' / previous_id
        report = read(folder / 'report.json')
        source = approved_source(OUT / relative)
        action_log=folder/'actions.json'
        actions=read(action_log)
        drained_zero=(report.get('status')=='stopped_by_window' and report.get('reason')=='campaign_drain_requested'
                      and report.get('error') is None)
        retry_start_error = guided.get('retry_start_error') if restore_recheck else None
        approved_start_error = bool(retry_start_error and report.get('error') == retry_start_error
                                    and report.get('source_check', {}).get('verdict') == 'native_pose_and_jaws_match')
        eligible=(drained_zero or approved_start_error or report.get('source_restore_rejected') is True
                  or report.get('source_check',{}).get('verdict')=='retained'
                  and report.get('closure_reason') in ('gripper_alignment_no_safe_path','restore_no_confirmed_direction'))
        if not (previous.get('step') == 0 and (previous.get('physical_started') is True or drained_zero) and not previous.get('qc')
                and report.get('finished_utc') and eligible and report.get('acknowledged_steps') == 0
                and isinstance(actions,list) and len(actions)==report.get('decision_count')
                and sha256(action_log)==report.get('actions_sha256')
                and all(a.get('start_step')==0 and a.get('held_without_motion') and not any(
                    key in a for key in ('applied_action','action_end_step','settled_step')) for a in actions)
                and source.get('target_run') == target_id and source.get('branch_lane') == row['lane']
                and source['source_run'] == report.get('source_run')
                and source['source_step'] == report.get('source_step')
                and source.get('slot_sha256') == report.get('source_slot_sha256')):
            raise ValueError('A start recheck requires the same donor and a closed zero-motion restore rejection')
    elif retry and not (resume or operator_lower_retry or guided_retry) and not groups.technical_only(previous):
        raise ValueError('Only an interrupted zero-motion demonstration can be retried here')
    number = previous['branch_round'] if retry or resume else previous['branch_round'] + 1
    attempt = previous['attempt'] + 1 if retry or resume else 1
    child = branches.assignment(number, row['lane'], relative.as_posix(), OUT, fresh, approved_source, attempt=attempt)
    if child['run_id'] != target_id or branches.used_run_id(data, OUT, target_id):
        raise ValueError('Operator-approved run does not identify a new same-lane demonstration')
    prior_method=previous['continuation_method'] if same_source or resume else child['continuation_method']
    method = request.get('method', prior_method)
    if same_source and method!=prior_method:
        raise ValueError('Rear guide retry must preserve the prior continuation method')
    if resume and (method!=prior_method or child['display_id']!=previous['display_id']):
        raise ValueError('Same-demonstration review preserves the displayed run and the current method')
    if method not in branches.METHODS:
        raise ValueError('Unsupported operator-selected continuation method')
    guidance = request.get('guidance')
    if guidance is not None:
        if not isinstance(guidance, str) or len(guidance) > 1500:
            raise ValueError('Operator guidance must be short public-camera text')
        validate_direction(guidance)
        child['operator_guidance'] = guidance
    if request.get('align_grippers') is True and guidance:
        child['align_grippers'] = True
    if request.get('shoulder_sequence') is True and guidance:
        child['shoulder_sequence'] = True
        stripe = request.get('left_stripe')
        if stripe is not None:
            if type(stripe) is not int or stripe < 1:
                raise ValueError('The requested stripe must be a positive ordinal')
            child['left_stripe'] = stripe
    if r0_crown_lead and any(request.get(flag) is True for flag in (
            'align_grippers', 'shoulder_sequence', 'outward_side_regrasp', 'clockwise_left_shoulder', 'open_gripper_orbit')):
        raise ValueError('R0 crown lead requires its own neck-dressing profile')
    if r0_crown_lead or request.get('neck_dressing') is True or previous.get('neck_dressing') is True:
        child.update(neck_dressing=True,operator_start_gate='both_elbows',target_gate='collar_at_crown')
        if r0_crown_lead:
            child['r0_crown_lead']=True
        if r0_crown_continue:
            child.update(r0_crown_continue=True,review_model=SOL_MODEL,review_effort=EFFORT)
        if r0_continue_with_retreat:
            child['r0_continue_with_retreat']=True
        if r0_left_shoulder_view:
            child['r0_left_shoulder_view']=True
        if r0_rear_guide:
            child['r0_rear_guide']=True
        if r0_wrist_probe:
            child['r0_wrist_probe']=True
        if r0_arm_lower:
            child['r0_arm_lower']=True
        if r0_approach_and_lower:
            child['r0_approach_and_lower']=True
        if approach:
            child[approach['flag']]=True
        if autonomous:
            child.update(r0_autonomous_review=True,review_every_transitions=branches.AUTONOMOUS_REVIEW_TRANSITIONS,
                         display_step_offset=child['source_checkpoint_step'] if resume else 0,
                         review_model=SOL_MODEL,review_effort=EFFORT)
        if request.get('outward_side_regrasp') is True:
            child['outward_side_regrasp']=True
        if request.get('clockwise_left_shoulder') is True:
            child['clockwise_left_shoulder']=True
        if request.get('open_gripper_orbit') is True:
            child['open_gripper_orbit']=True
    child.update(continuation_method=method, parent_run_id=previous_id)
    if automatic:
        child.update(automatic_source_request=target_id,selection_basis='automatic_capped_terminal')
    else:
        child.update(operator_source_request=target_id,
                     selection_basis='operator_resumed_terminal' if resume else 'operator_selected_source')
    history='automatic_branch_sources' if automatic else 'operator_branch_sources'
    selection=dict(
        branch_round=child['branch_round'], at=stamp(), runs=[target_id],
        prior_runs=[previous_id], sources=[relative.as_posix()],
        source_identities=[child['source_identity_sha256']])
    if r0_crown_lead:
        selection['r0_crown_lead']=True
    if r0_crown_continue:
        selection['r0_crown_continue']=True
    if r0_continue_with_retreat:
        selection['r0_continue_with_retreat']=True
    if r0_left_shoulder_view:
        selection['r0_left_shoulder_view']=True
    if r0_rear_guide:
        selection['r0_rear_guide']=True
    if r0_wrist_probe:
        selection['r0_wrist_probe']=True
    if r0_arm_lower:
        selection['r0_arm_lower']=True
    if r0_approach_and_lower:
        selection['r0_approach_and_lower']=True
    if approach:
        selection[approach['flag']]=True
        selection['prior_zero_motion_report_sha256']=restart_report_hash
    if autonomous:
        selection.update(r0_autonomous_review=True,display_step_offset=child['display_step_offset'])
    if child.get('source_r1_orbit_view') is True:
        selection['source_r1_orbit_view']=True
    if guided:
        selection['prior_terminal_sha256']=terminal_slot['sha256']
        if guided.get('initial_r0_lower'):
            child['source_initial_r0_lower'] = selection['source_initial_r0_lower'] = True
        if guided.get('continuous_r0_lower'):
            child['source_continuous_r0_lower'] = selection['source_continuous_r0_lower'] = True
        if guided.get('continuous_r0_retract'):
            child['source_continuous_r0_retract'] = selection['source_continuous_r0_retract'] = True
        if guided.get('reconstruct_r0_lower'):
            child['source_reconstruct_r0_lower'] = selection['source_reconstruct_r0_lower'] = True
        if guided.get('orbit_dress_over_head'):
            child['source_orbit_dress_over_head'] = selection['source_orbit_dress_over_head'] = True
        if guided.get('straight_rear'):
            child['source_straight_rear'] = selection['source_straight_rear'] = True
        if guided.get('straight_rear_track_line'):
            child['source_straight_rear_track_line'] = selection['source_straight_rear_track_line'] = True
        if guided.get('r1_blue_sleeve_side_view'):
            child['source_r1_blue_sleeve_side_view'] = selection['source_r1_blue_sleeve_side_view'] = True
        if guided.get('r1_outward_view_only'):
            child['source_r1_outward_view_only'] = selection['source_r1_outward_view_only'] = True
        if guided.get('r1_outward_until_feedback'):
            child['source_r1_outward_until_feedback'] = selection['source_r1_outward_until_feedback'] = True
        if guided.get('r1_forward_line'):
            child['source_r1_forward_line'] = selection['source_r1_forward_line'] = True
        if guided.get('r1_clockwise_yaw'):
            child['source_r1_clockwise_yaw'] = selection['source_r1_clockwise_yaw'] = True
        if guided.get('r1_clockwise_yaw_continue'):
            child['source_r1_clockwise_yaw_continue'] = selection['source_r1_clockwise_yaw_continue'] = True
        if guided.get('r1_slow_clockwise_yaw'):
            child['source_r1_slow_clockwise_yaw'] = selection['source_r1_slow_clockwise_yaw'] = True
        if guided.get('r1_gripper_forward'):
            child['source_r1_gripper_forward'] = selection['source_r1_gripper_forward'] = True
        if guided.get('r1_vertical_yellow_grasp'):
            child['source_r1_vertical_yellow_grasp'] = selection['source_r1_vertical_yellow_grasp'] = True
        if guided.get('r1_straight_cloth_grasp'):
            child['source_r1_straight_cloth_grasp'] = selection['source_r1_straight_cloth_grasp'] = True
        if guided.get('r1_grasp_at_pose'):
            child['source_r1_grasp_at_pose'] = selection['source_r1_grasp_at_pose'] = True
        if guided.get('r1_operator_extend_and_grasp'):
            child['source_r1_operator_extend_and_grasp'] = selection['source_r1_operator_extend_and_grasp'] = True
        if guided.get('r1_operator_yaw_and_grasp'):
            child['source_r1_operator_yaw_and_grasp'] = selection['source_r1_operator_yaw_and_grasp'] = True
        if guided.get('r1_operator_close'):
            child['source_r1_operator_close'] = selection['source_r1_operator_close'] = True
        if guided.get('r1_operator_extend_before_close'):
            child['source_r1_operator_extend_before_close'] = selection['source_r1_operator_extend_before_close'] = True
        if guided.get('r1_clockwise_yaw_while_holding'):
            child['source_r1_clockwise_yaw_while_holding'] = selection['source_r1_clockwise_yaw_while_holding'] = True
        if guided.get('r1_clockwise_front_orbit'):
            child['source_r1_clockwise_front_orbit'] = selection['source_r1_clockwise_front_orbit'] = True
        if guided.get('r1_gripper_axis_backaway'):
            child['source_r1_gripper_axis_backaway'] = selection['source_r1_gripper_axis_backaway'] = True
        if guided.get('r1_gripper_axis_forward_while_holding'):
            child['source_r1_gripper_axis_forward_while_holding'] = True
            selection['source_r1_gripper_axis_forward_while_holding'] = True
        if guided.get('r1_release_retract_face'):
            child['source_r1_release_retract_face'] = selection['source_r1_release_retract_face'] = True
        if guided.get('r1_release_retract_face_resume_open'):
            child['source_r1_release_retract_face_resume_open'] = True
            selection['source_r1_release_retract_face_resume_open'] = True
        if guided.get('r1_frontal_face'):
            child['source_r1_frontal_face'] = selection['source_r1_frontal_face'] = True
        if guided.get('r1_close_approach'):
            child['source_r1_close_approach'] = selection['source_r1_close_approach'] = True
        if guided.get('r0_clockwise_rear_held'):
            child['source_r0_clockwise_rear_held'] = selection['source_r0_clockwise_rear_held'] = True
        if guided.get('r0_counterclockwise_rear_held'):
            child['source_r0_counterclockwise_rear_held'] = selection['source_r0_counterclockwise_rear_held'] = True
        if guided.get('r0_retract_held'):
            child['source_r0_retract_held'] = selection['source_r0_retract_held'] = True
        if guided.get('r0_back_lift_held'):
            child['source_r0_back_lift_held'] = selection['source_r0_back_lift_held'] = True
        if guided.get('r0_withdraw_only'):
            child['source_r0_withdraw_only'] = selection['source_r0_withdraw_only'] = True
        if guided.get('r1_open_withdraw'):
            child['source_r1_open_withdraw'] = selection['source_r1_open_withdraw'] = True
        if guided.get('r1_front_grasp_ccw'):
            child['source_r1_front_grasp_ccw'] = selection['source_r1_front_grasp_ccw'] = True
            color = guided['r1_front_grasp_color']
            child['source_r1_front_grasp_color'] = selection['source_r1_front_grasp_color'] = color
            if guided.get('r1_front_grasp_base_entry'):
                child['source_r1_front_grasp_base_entry'] = selection['source_r1_front_grasp_base_entry'] = True
        if guided.get('r1_lower_then_yaw'):
            child['source_r1_lower_then_yaw'] = selection['source_r1_lower_then_yaw'] = True
        if guided.get('r1_forward_operator'):
            child['source_r1_forward_operator'] = selection['source_r1_forward_operator'] = True
            if guided.get('r1_forward_operator_lower'):
                child['source_r1_forward_operator_lower'] = selection['source_r1_forward_operator_lower'] = True
        if guided.get('r1_counterclockwise_operator'):
            child['source_r1_counterclockwise_operator'] = selection['source_r1_counterclockwise_operator'] = True
        if guided.get('r0_rear_head_lift_back'):
            child['source_r0_rear_head_lift_back'] = selection['source_r0_rear_head_lift_back'] = True
        if guided.get('r0_orbit_back_lower'):
            child['source_r0_orbit_back_lower'] = selection['source_r0_orbit_back_lower'] = True
        if guided.get('r0_orbit_lower'):
            child['source_r0_orbit_lower'] = selection['source_r0_orbit_lower'] = True
        if guided.get('r0_rear_orbit_only'):
            child['source_r0_rear_orbit_only'] = selection['source_r0_rear_orbit_only'] = True
        if guided.get('r0_rear_orbit_start_reuse'):
            child['source_r0_rear_orbit_start_reuse'] = selection['source_r0_rear_orbit_start_reuse'] = True
        if guided.get('r1_release_before_r0_clockwise_rear'):
            child['source_r1_release_before_r0_clockwise_rear'] = True
            selection['source_r1_release_before_r0_clockwise_rear'] = True
        if 'r0_clockwise_rear_speed_multiplier' in guided:
            speed = guided['r0_clockwise_rear_speed_multiplier']
            child['source_r0_clockwise_rear_speed_multiplier'] = selection['source_r0_clockwise_rear_speed_multiplier'] = speed
        if guided.get('shared_forward_held'):
            child['source_shared_forward_held'] = selection['source_shared_forward_held'] = True
        if guided.get('r0_back_r1_forward'):
            child['source_r0_back_r1_forward'] = selection['source_r0_back_r1_forward'] = True
        if guided.get('r0_back_r1_raise'):
            child['source_r0_back_r1_raise'] = selection['source_r0_back_r1_raise'] = True
        if guided.get('open_gripper_head_views'):
            child['source_open_gripper_head_views'] = selection['source_open_gripper_head_views'] = True
        if guided.get('open_dual_reverse'):
            child['source_open_dual_reverse'] = selection['source_open_dual_reverse'] = True
        if guided.get('r1_release_r0_back'):
            child['source_r1_release_r0_back'] = selection['source_r1_release_r0_back'] = True
        if guided.get('r0_backward_lower'):
            child['source_r0_backward_lower'] = selection['source_r0_backward_lower'] = True
        if guided.get('r0_lower_r1_forward'):
            child['source_r0_lower_r1_forward'] = selection['source_r0_lower_r1_forward'] = True
        if guided.get('r0_lower_r1_raise'):
            child['source_r0_lower_r1_raise'] = selection['source_r0_lower_r1_raise'] = True
        if guided.get('r0_lower_only'):
            child['source_r0_lower_only'] = selection['source_r0_lower_only'] = True
            if guided.get('reconstructed_source'):
                child['reconstructed_source'] = selection['reconstructed_source'] = True
        if guided.get('r0_slow_forward'):
            child['source_r0_slow_forward'] = selection['source_r0_slow_forward'] = True
        if guided.get('r0_local_backward'):
            child['source_r0_local_backward'] = selection['source_r0_local_backward'] = True
        if guided.get('r0_slow_forward_start_reuse'):
            child['source_r0_slow_forward_start_reuse'] = selection['source_r0_slow_forward_start_reuse'] = True
        for flag in ('r0_rear_r1_yaw_held','r0_rear_r1_lower_held','r0_rear_r1_forward_held'):
            if guided.get(flag):
                child['source_'+flag] = selection['source_'+flag] = True
        if guided.get('r1_forward_then_clockwise_yaw'):
            child['source_r1_forward_then_clockwise_yaw'] = selection['source_r1_forward_then_clockwise_yaw'] = True
        if guided.get('r1_gripper_view_left_then_clockwise_yaw'):
            child['source_r1_gripper_view_left_then_clockwise_yaw'] = selection['source_r1_gripper_view_left_then_clockwise_yaw'] = True
        if guided.get('r1_gripper_view_left'):
            child['source_r1_gripper_view_left'] = selection['source_r1_gripper_view_left'] = True
        if guided.get('r1_gripper_view_right'):
            child['source_r1_gripper_view_right'] = selection['source_r1_gripper_view_right'] = True
        if guided.get('r1_wearer_right'):
            child['source_r1_wearer_right'] = selection['source_r1_wearer_right'] = True
        if guided.get('r1_face_wearer'):
            child['source_r1_face_wearer'] = selection['source_r1_face_wearer'] = True
        if guided.get('r1_face_wearer_continuation'):
            child['source_r1_face_wearer_continuation'] = selection['source_r1_face_wearer_continuation'] = True
        if guided.get('r1_held_extension'):
            child['source_r1_held_extension'] = selection['source_r1_held_extension'] = True
        if guided.get('r1_held_lift'):
            child['source_r1_held_lift'] = selection['source_r1_held_lift'] = True
        if guided.get('r1_face_wearer_operator_clearance_override'):
            child['source_r1_face_wearer_operator_clearance_override'] = True
            selection['source_r1_face_wearer_operator_clearance_override'] = True
        if guided.get('r1_continuous_arm_extension'):
            child['source_r1_continuous_arm_extension'] = selection['source_r1_continuous_arm_extension'] = True
        if 'straight_rear_speed_scale' in guided:
            child['source_straight_rear_speed_scale'] = selection['source_straight_rear_speed_scale'] = guided['straight_rear_speed_scale']
        if 'source_base_yaw_first_sign' in guided:
            child['source_base_yaw_first_sign'] = selection['source_base_yaw_first_sign'] = guided['source_base_yaw_first_sign']
        if 'source_base_yaw_command_magnitude' in guided:
            child['source_base_yaw_command_magnitude'] = selection['source_base_yaw_command_magnitude'] = guided['source_base_yaw_command_magnitude']
        if guided.get('forward_slacken'):
            child['source_forward_slacken'] = selection['source_forward_slacken'] = True
        if guided.get('orbit_until_feedback'):
            child['source_orbit_until_feedback'] = selection['source_orbit_until_feedback'] = True
        if 'orbit_speed_scale' in guided:
            child['source_orbit_speed_scale'] = selection['source_orbit_speed_scale'] = guided['orbit_speed_scale']
    if operator_lower_retry:
        child['source_operator_r0_lower'] = selection['source_operator_r0_lower'] = True
    if same_source or operator_lower_retry or zero_motion_retry:
        selection['retry_report_sha256']=retry_report_hash
    if zero_motion_predecessor:
        selection['prior_zero_motion_report_sha256']=predecessor_report_hash
    data.setdefault(history, []).append(selection)
    return child


def stage_r0_lower_pair(data, *, freeze=False):
    """Stage the operator's approved pair without modifying the restored ledger."""
    from participant.ops.atlas_recorded_terminal import select_final_terminal

    if data.get('group_protocol') != groups.PAIRED_PROTOCOL or len(data.get('lanes', ())) != 2:
        raise ValueError('The R0 lowering pair requires the restored two-lane campaign')
    window = data['collection_window']
    previous_window = window if window['status'] == 'drained' else (data.get('past_collection_windows') or [{}])[-1]
    if (previous_window.get('status') != 'drained' or previous_window.get('mode') != 'until_feedback'
            or window['status'] not in ('drained', 'armed') or freeze and window['status'] != 'drained'):
        raise ValueError('The prior pair must finish its original collection window before staging')
    rows = {row['lane']: row for row in data['lanes']}
    staged = dict(data, lanes=[], operator_branch_sources=list(data.get('operator_branch_sources', ())))
    for run, profile in branches.R0_LOWER_PAIR.items():
        row = rows[profile['lane']]
        if row['run_id'] != profile['previous'] or row.get('status') != 'waiting_peer':
            raise ValueError('The R0 lowering pair requires the exact drained endpoints')
        if freeze:
            select_final_terminal(run)
        child = stage_independent_lane(staged, row, dict(
            after_run=row['run_id'], run_id=run, source=profile['path'], method=row['continuation_method'],
            r0_crown_lead=True, r0_crown_continue=True, r0_approach_and_lower=True, r0_autonomous_review=True))
        if child is row:
            raise ValueError('The archived run has no unstarted successor on the same lane')
        staged['lanes'].append(child)
    receipt = dict(previous_window_id=previous_window['id'], sources={
        row['run_id']: row['source_identity_sha256'] for row in staged['lanes']})
    return staged, receipt


def apply_r0_lower_pair(data):
    request = read(R0_LOWER_REQUEST)
    if not request or launch_hold() is not None or DRAIN.exists():
        return
    current = {row['run_id']: row.get('source_identity_sha256') for row in data['lanes']}
    if current != request['sources']:
        staged, receipt = stage_r0_lower_pair(data)
        if receipt != request:
            raise ValueError('The staged R0 lowering request differs from the verified terminal sources')
        write(LEDGER, staged)
        data.update(staged)
    R0_LOWER_REQUEST.unlink()


def request_r0_lower_retry():
    from participant.ops.atlas_recorded_terminal import select_final_terminal

    data = read(LEDGER)
    profile, target = branches.R0_LOWER_RETRY, branches.R0_LOWER_RETRY_RUN
    if (not data.get('independent_lanes') or DRAIN.exists()
            or data.get('collection_window',{}).get('status')!='running'):
        raise ValueError('The Atlas 109 retry requires a running independent-lane campaign')
    row = next(row for row in data['lanes'] if row['lane']==profile['lane'])
    if row['run_id']==target:
        return
    if row['run_id']!=profile['previous'] or row['status']!='waiting_peer' or branches.used_run_id(data,OUT,target):
        raise ValueError('The left lane must be waiting at the closed first Atlas 109 attempt')
    previous = next(entry for entry in reversed(data['completed']) if entry['run_id']==profile['previous'])
    validate_r0_lower_retry(previous)
    hold = launch_hold()
    if hold is not None and hold.get('reason')!=FEEDBACK_HOLD_REASON:
        raise ValueError('The existing launch hold has a different purpose')
    source = select_final_terminal(target).relative_to(OUT).as_posix()
    request = dict(after_run=profile['previous'],run_id=target,source=source,retry=True,
                   method=previous['continuation_method'],r0_crown_lead=True,r0_crown_continue=True,
                   r0_approach_and_lower=True,r0_autonomous_review=True,
                   guidance='Operator sees space to the head in the overview and requests the short R0 descent and a contact check.')
    hold = hold or {}
    approved = list(hold.get('approved_run_ids') or ())
    if target not in approved:
        approved.append(target)
    write(ATLAS/'defer-launch',dict(hold,reason=FEEDBACK_HOLD_REASON,independent_lanes=True,
                                   approved_run_ids=approved,lane_requests={**hold.get('lane_requests',{}),profile['lane']:request}))


def request_drained_pair(profiles, guidance):
    from participant.ops.atlas_recorded_terminal import select_final_terminal
    from participant.ops.atlas_review_slot_source import freeze_periodic_source

    data=read(LEDGER)
    window=data.get('collection_window',{})
    if (not data.get('independent_lanes') or not DRAIN.exists() or not read(LIVE/'state.json').get('drained')
            or window.get('status')!='drained' or window.get('mode')!='until_feedback'):
        raise ValueError('Both lanes must finish draining the until-feedback collection')
    hold=launch_hold() or {}
    if hold and hold.get('reason')!=FEEDBACK_HOLD_REASON:
        raise ValueError('The existing launch hold has a different purpose')
    request_path=ATLAS/'window-request.json'
    next_window=read(request_path)
    if next_window and (next_window.get('resume_from')!=window['id'] or next_window.get('mode')!='until_feedback'):
        raise ValueError('A different collection window is already pending')
    rows={row['lane']:row for row in data['lanes']}
    requests=dict(hold.get('lane_requests',{}))
    approved=list(hold.get('approved_run_ids',[]))
    verification=dict(data,operator_branch_sources=list(data.get('operator_branch_sources',[])))
    for target,profile in profiles.items():
        lane=profile['lane']
        row=rows[lane]
        if row['run_id']!=profile['previous'] or row['status']!='waiting_peer' or branches.used_run_id(data,OUT,target):
            raise ValueError(f'{lane} must be waiting at the exact prior closed run')
        source=(freeze_periodic_source(OUT,profile['donor'],profile['step'],target) if profile.get('periodic_source')
                else select_final_terminal(target))
        request=dict(after_run=row['run_id'],run_id=target,source=source.relative_to(OUT).as_posix(),method=row['continuation_method'],
                     r0_crown_lead=True,r0_crown_continue=True,r0_approach_and_lower=True,r0_autonomous_review=True,
                     guidance=guidance)
        if profile.get('retry'):
            request['retry']=True
        if profile.get('restore_recheck'):
            request['recheck_uncertain_start']=True
        if stage_independent_lane(verification,row,request) is row:
            raise ValueError(f'{lane} cannot stage the approved successor')
        requests[lane]=request
        if target not in approved:
            approved.append(target)
    write(ATLAS/'defer-launch',dict(hold,reason=FEEDBACK_HOLD_REASON,independent_lanes=True,
                                   approved_run_ids=approved,lane_requests=requests))
    if not next_window:
        write(request_path,dict(id=uuid.uuid4().hex,requested_at=stamp(),mode='until_feedback',
                                duration_minutes=None,deadline_at=None,resume_from=window['id']))


def request_continuous_r0_lower_pair():
    request_drained_pair(branches.R0_CONTINUOUS_LOWER_PAIR,
                         'Operator requests continued small R0 descents and review every 40 transitions until feedback.')


def request_faster_r0_rear_orbit_pair():
    request_drained_pair(branches.R0_FASTER_ORBIT_PAIR,
                         'Continue the verified clockwise route at the approved slightly faster speed, with R1 open and the existing R0 grip.')


def request_straight_r0_rear_pair():
    request_drained_pair(branches.R0_STRAIGHT_REAR_SOURCES,
                         'Keep R1 open and retain the same R0 grip. Move R0 straight behind the wearer parallel to the head rear axis and guide the neckline over the crown.')


def request_forward_r0_slacken():
    request_drained_pair(branches.R0_FORWARD_SLACKEN_SOURCES,
                         'Keep R1 open and retain the same R0 grip. Move the R0 base a short distance in the arm direction toward the wearer to relieve fabric tension.')


def request_r0_orbit_until_feedback():
    request_drained_pair(branches.R0_ORBIT_UNTIL_FEEDBACK_SOURCES,
                         'Continue clockwise overhead dressing at the previous verified speed. Keep R1 open and retain the existing R0 grip until the operator provides feedback.')


def request_r0_lower_after_orbit():
    request_drained_pair(branches.R0_LOWER_AFTER_ORBIT_SOURCES,
                         'Restore the reviewed 40-transition clockwise poses. Keep R1 open and retain the R0 grip. Lower R0 slowly and independently review every 40 transitions until operator feedback.')


def request_r0_straight_rear_after_lower():
    request_drained_pair(branches.R0_STRAIGHT_REAR_AFTER_LOWER_SOURCES,
                         'Restore the reviewed 40-transition descent poses. Keep R1 open and retain the R0 grip. Move R0 straight behind the wearer parallel to the head rear axis and guide the neckline over the crown.')


def request_r0_straight_rear_retry():
    request_drained_pair(branches.R0_STRAIGHT_REAR_RETRY_SOURCES,
                         'Retry from the original reviewed 40-transition descent poses. Keep R1 open and retain the R0 grip. Track the line parallel to the wearer head rear axis while guiding the neckline over the crown.')


def request_r0_base_yaw_rear():
    request_drained_pair(branches.R0_BASE_YAW_REAR_SOURCES,
                         'Restore the exact reviewed straight-rear poses. Keep R1 open and retain the R0 grip. Rotate the R0 base in place to sweep its arm and gripper toward the wearer rear.')


def request_r0_base_yaw_rear_retry():
    request_drained_pair(branches.R0_BASE_YAW_REAR_RETRY_SOURCES,
                         'Retry from the original reviewed poses. Keep R1 open and retain the R0 grip. Rotate only the R0 base with the revised yaw pulse and verify settled rearward gripper travel.')


def request_faster_r0_straight_rear():
    request_drained_pair(branches.R0_FASTER_STRAIGHT_REAR_SOURCES,
                         'Restore the selected reviewed poses. Keep R1 open and retain the R0 grip. Continue straight rearward dressing along the verified rear axis at the revised slightly faster speed.')


def request_r0_clockwise_after_straight(lane='right'):
    profiles={target:profile for target,profile in branches.R0_CLOCKWISE_AFTER_STRAIGHT_SOURCES.items() if profile['lane']==lane}
    request_live_guided_runs(profiles,
                             'Restore the selected straight-rear pose. Keep R1 open and retain the R0 grip. Guide the neckline over the head while moving R0 clockwise toward the wearer rear.')


def request_r1_blue_edge_view(*, from_yaw_start=False):
    profiles=branches.R1_BLUE_EDGE_VIEW_YAW_START_SOURCES if from_yaw_start else branches.R1_BLUE_EDGE_VIEW_SOURCES
    guidance='Restore the original reviewed poses. Hold R0 and its grip fixed. Move open R1 to the wearer’s anatomical left to view the upper leftmost blue shirt edge beside the left wrist. Stop there for operator review.'
    if from_yaw_start:
        guidance += ' First adjust the R1 base or camera yaw for a clear side view of the upper outside corner of the left sleeve before changing hand height.'
    request_drained_pair(profiles,guidance)


def request_r1_outward_view(*, continuation=False):
    profiles=branches.R1_CONTINUED_OUTWARD_VIEW_SOURCES if continuation else branches.R1_OUTWARD_VIEW_SOURCES
    request_live_guided_runs(profiles,
                             'Restore the exact held endpoints with R0 stationary and retaining its grip. Continue the open R1 base slightly outward toward the wearer’s left-front side, maintaining a gap to fabric for a later yellow neckline grasp. Hold for operator review.')


def request_r1_outward_until_feedback():
    request_live_guided_runs(branches.R1_OUTWARD_UNTIL_FEEDBACK_SOURCES,
                             'Restore the exact held poses. Retain the R0 grip and keep R0 stationary. Continue the open R1 base along the same outward left-front path while maintaining clearance until operator feedback.')


def request_r1_forward_line():
    request_live_guided_runs(branches.R1_FORWARD_LINE_SOURCES,
                             'Restore the exact selected pose. Keep R0 stationary and retain its grip. Move the open R1 base quickly along a straight line parallel to the wearer’s forward axis until operator feedback.')


def request_r1_clockwise_yaw(*, continuation=False):
    profiles=branches.R1_CONTINUED_CLOCKWISE_YAW_SOURCES if continuation else branches.R1_CLOCKWISE_YAW_SOURCES
    guidance=('Restore the exact selected endpoints. Keep R0 fixed and holding its original grip. '
              'Keep R1 open and rotate only its base clockwise in place until operator feedback.')
    if continuation:
        guidance+=' Continue after each periodic review and reassess unclear paths automatically from the settled pose.'
    request_live_guided_runs(profiles,guidance)


def request_r1_clockwise_yaw_start_retry():
    request_live_guided_runs(branches.R1_CLOCKWISE_YAW_START_RETRY_SOURCES,
                             'Restore the exact previously approved poses and resume the same clockwise R1 base-only rotation until operator feedback.')


def request_r1_gripper_forward():
    request_live_guided_runs(branches.R1_GRIPPER_FORWARD_SOURCES,
                             'Restore the exact selected review poses. Keep R0 stationary with its original grip. Translate the open R1 base parallel to the direction in which its restored gripper faces. Continue after periodic review until operator feedback.')


def request_r1_clockwise_after_gripper_forward():
    request_live_guided_runs(branches.R1_CLOCKWISE_AFTER_GRIPPER_FORWARD_SOURCES,
                             'Restore the exact selected review poses. Keep R0 stationary and holding its grip. Rotate the open R1 base clockwise in place. Continue after each periodic review until operator feedback.')


def request_r1_vertical_yellow_grasp():
    request_live_guided_runs(branches.R1_VERTICAL_YELLOW_GRASP_SOURCES,
                             'Restore the exact selected review poses. Keep both bases fixed and preserve the R0 hold. In the forward R1 view, identify the left yellow V-neck edge, orient the R1 wrist with one jaw above and one below, then extend the arm to grasp that edge.')


def request_r1_clockwise_after_vertical_grasp():
    request_live_guided_runs(branches.R1_CLOCKWISE_AFTER_VERTICAL_GRASP_SOURCES,
                             'Restore the exact closed pose. Keep R0 stationary with its original grip, and keep the R1 arm and vertically oriented jaws fixed and open. Rotate only the R1 base clockwise in place and continue after periodic review until operator feedback.')


def request_r1_straight_cloth_grasp():
    request_live_guided_runs(branches.R1_STRAIGHT_CLOTH_GRASP_SOURCES,
                             'Restore the exact selected pose with R0 holding its cloth and the R1 jaws open. Keep both bases and the R1 wrist and lift fixed. Telescope R1 forward along its existing axis and close only when the garment is verified inside its open jaw gap.')


def request_r1_continuous_arm_extension():
    request_live_guided_runs(branches.R1_CONTINUOUS_ARM_EXTENSION_SOURCES,
                             'Restore the exact terminal poses. Preserve the R0 hold and the open R1 jaws. Keep both chassis, the R1 wrist and lift still. Continue to extend only the R1 arm along its current axis until operator feedback.')


def request_r1_slow_clockwise_yaw():
    request_live_guided_runs(branches.R1_SLOW_CLOCKWISE_YAW_SOURCES,
                             'Restore the exact selected pose. Keep R0 stationary with its original grip. Hold the restored R1 arm length, wrist, lift and open jaws. Slowly rotate only the R1 base clockwise in place and continue after periodic review until operator feedback.')


def request_r1_grasp_at_pose():
    request_live_guided_runs(branches.R1_GRASP_AT_POSE_SOURCES,
                             'Restore the exact stopped pose. Keep R0 stationary with its original grip. Hold both chassis and the R1 lift, wrist and arm length. Verify the cloth inside the current R1 jaw gap and close only if the current view confirms capture geometry.')


def request_r1_grasp_from_selected_reviews():
    profiles = (branches.R1_STRAIGHT_CLOTH_GRASP_AFTER_SLOW_YAW_SOURCES
                | branches.R1_STRAIGHT_CLOTH_GRASP_FROM_EARLIER_EXTENSION_SOURCES)
    request_live_guided_runs(profiles,
                             'Restore each selected review pose and preserve the R0 hold and both bases. Keep the R1 wrist and lift fixed. Check for cloth inside the open jaw gap, extend only along the current arm axis if there is a verified short approach, and close only upon an observed capture geometry.')


def request_r1_operator_grasp_continuation():
    request_live_guided_runs(branches.R1_OPERATOR_GRASP_CONTINUATION_SOURCES,
                             'Restore the exact prior pose and preserve the R0 hold. Perform the selected R1 positioning motion with jaws open. Close if the current view confirms cloth between the pads. If grasp remains uncertain, wait for the operator to decide.')


def request_r1_operator_close():
    request_live_guided_runs(branches.R1_OPERATOR_CLOSE_SOURCES,
                             'Restore the exact stopped pose. Preserve the R0 hold, both bases and the R1 arm and wrist. Immediately close only the R1 jaws as instructed. After settling, review whether the gripper captured cloth.')


def request_r1_operator_extend_then_close():
    request_live_guided_runs(branches.R1_OPERATOR_EXTEND_THEN_CLOSE_SOURCES,
                             'Restore the exact stopped pose and preserve the R0 hold, both bases and the R1 wrist and lift. Extend only the R1 arm in its prior direction for 20 transitions, then immediately close only the R1 jaws. Review whether the gripper captured cloth after the action settles.')


def request_r1_clockwise_yaw_while_holding():
    request_live_guided_runs(branches.R1_CLOCKWISE_YAW_WHILE_HOLDING_SOURCES,
                             'Restore the exact stopped pose and preserve both closed grippers. Keep R0 still and maintain the R1 arm length, wrist and lift. Rotate only the R1 base clockwise in place in short pulses until operator feedback.')


def request_r1_clockwise_front_orbit():
    request_live_guided_runs(branches.R1_CLOCKWISE_FRONT_ORBIT_SOURCES,
                             'Restore the exact selected review poses. Preserve both cloth holds, R0 pose and R1 arm, wrist and lift. Move the R1 base clockwise around the wearer on a circular path toward the front in short pulses.')


def request_r1_gripper_axis_backaway(lane):
    profiles = {run:profile for run,profile in branches.R1_GRIPPER_AXIS_BACKAWAY_SOURCES.items()
                if profile['lane']==lane}
    request_live_guided_runs(profiles,
                             'Restore the selected source pose. Preserve both cloth holds, R0 pose and R1 arm, wrist and lift. Back the R1 base straight away opposite the initial horizontal R1 gripper axis in short pulses.')


def request_r1_gripper_axis_backaway_retry():
    request_live_guided_runs(branches.R1_GRIPPER_AXIS_BACKAWAY_RETRY_SOURCES,
                             'Restore the original reconstructed checkpoint. Preserve both cloth holds, R0 pose and R1 arm, wrist and lift. Back the R1 base straight away opposite the initial horizontal R1 gripper axis in short pulses.')


def request_r1_gripper_axis_forward_held():
    request_live_guided_runs(
        branches.R1_GRIPPER_AXIS_FORWARD_HELD_SOURCES,
        'Restore the selected saved posture and verify both cloth holds. Keep both arm poses and '
        'both headings fixed. Translate only the R1 base straight in the restored gripper’s horizontal facing direction.',
    )


def request_r1_release_retract_face(*, resume_open=False):
    profiles = {run:profile for run,profile in branches.R1_RELEASE_RETRACT_FACE_SOURCES.items()
                if bool(profile.get('r1_release_retract_face_resume_open')) == resume_open}
    request_live_guided_runs(
        profiles,
        'Restore each lane at its recorded terminal. Keep R0 and its original cloth hold fixed. '
        'Open only the R1 gripper, retract its telescope slightly, then drive the R1 base a short distance '
        'parallel to the wearer’s forward direction. Finally turn the R1 base in place to face the wearer’s face.',
    )


def request_r1_frontal_face(lane):
    previous = next(row['run_id'] for row in read(LEDGER)['lanes'] if row['lane']==lane)
    profiles = {run:profile for run,profile in branches.R1_FRONTAL_FACE_SOURCES.items()
                if profile['lane']==lane and profile['previous']==previous}
    if not profiles:
        raise ValueError('No approved frontal motion follows the current lane')
    request_live_guided_runs(
        profiles,
        'Restore the saved posture with the R0 hold intact and R1 open. Bring R1 to the wearer’s frontal line '
        'and turn its base so the open gripper faces the wearer.',
    )


def request_r1_close_approach():
    current = {row['lane']:row['run_id'] for row in read(LEDGER)['lanes']}
    profiles = {run:profile for run,profile in branches.R1_CLOSE_APPROACH_SOURCES.items()
                if profile['previous']==current.get(profile['lane'])}
    if not profiles:
        raise ValueError('No approved close-and-approach motion follows the current lanes')
    request_live_guided_runs(
        profiles,
        'Restore each lane at its frontal alignment terminal. Close only the R1 gripper in place, then move '
        'only the R1 base toward the wearer. Proceed without camera assessment and wait for operator stop feedback.',
    )


def request_r0_clockwise_rear_held():
    request_live_guided_runs(
        branches.R0_CLOCKWISE_REAR_HELD_SOURCES,
        'Restore each saved terminal with both grippers holding the cloth. Keep R1 and both arm targets fixed. '
        'Move the R0 base clockwise on an arc toward the wearer’s rear to guide the cloth. Continue without camera judgment.',
    )


def request_r0_clockwise_rear_resume():
    request_live_guided_runs(
        branches.R0_CLOCKWISE_REAR_RESUME_SOURCES,
        'Restore the selected right periodic checkpoint. Keep R1 at its restored pose with both grips held, '
        'and continue only the R0 base along its clockwise arc toward the wearer’s rear.',
    )


def request_r0_clockwise_rear_release():
    request_live_guided_runs(
        branches.R0_CLOCKWISE_REAR_RELEASE_SOURCES,
        'Restart at each earlier R0 orbit’s original saved posture. Open only the R1 gripper in place. '
        'Keep R0 holding the cloth and move its base clockwise along the same rear arc. Wait for operator feedback.',
    )


def request_shared_forward_held():
    request_live_guided_runs(
        branches.SHARED_FORWARD_HELD_SOURCES,
        'Restore the original starting checkpoint with both cloth holds. Move both bases simultaneously '
        'in the restored R1 gripper’s forward world-horizontal direction while retaining both arm and jaw targets.',
    )


def request_r0_rear_r1_motion_held():
    current = {row['lane']:row['run_id'] for row in read(LEDGER)['lanes']}
    profiles = {run:profile for run,profile in branches.R0_REAR_R1_MOTION_HELD_SOURCES.items()
                if profile['previous']==current.get(profile['lane'])}
    if not profiles:
        raise ValueError('No approved paired R0 and R1 motion follows the current lanes')
    request_live_guided_runs(
        profiles,
        'Restore the exact operator-selected periodic checkpoints with both cloth holds. Move R0 clockwise around the wearer '
        'toward the rear and perform the selected simultaneous R1 motion.',
    )


def record_preparing_plans(profiles, description=None):
    """Expose in-progress setup for closed lanes without approving a launch."""
    hold = launch_hold() or {}
    if hold and hold.get('reason') != FEEDBACK_HOLD_REASON:
        raise ValueError('The existing launch hold has a different purpose')
    rows = {row['lane']:row for row in read(LEDGER)['lanes']}
    plans = dict(hold.get('preparing_lanes',{}))
    for run, profile in profiles.items():
        lane = profile['lane']
        row = rows[lane]
        if row['run_id']!=profile['previous'] or row['status']!='waiting_peer':
            raise ValueError('The preparing plan must follow the current closed lane')
        prior = plans.get(lane) or {}
        prior_description = prior.get('description') if prior.get('run_id')==run and prior.get('after_run')==row['run_id'] else None
        plans[lane] = dict(run_id=run, after_run=profile['previous'], source_run=profile['donor'],
                           source_step=profile['step'], description=description or prior_description or '출발 자세와 동작 확인')
    write(ATLAS/'defer-launch',dict(hold,reason=FEEDBACK_HOLD_REASON,independent_lanes=True,preparing_lanes=plans))


def record_selected_terminal_start(lane, run):
    """Remember an operator-selected pose while waiting for a motion plan."""
    hold = launch_hold() or {}
    if hold.get('reason') != FEEDBACK_HOLD_REASON or hold.get('independent_lanes') is not True:
        raise ValueError('A terminal start selection requires the independent operator feedback hold')
    row = next(item for item in read(LEDGER)['lanes'] if item['lane'] == lane)
    slot = row.get('terminal_slot') or {}
    if row['run_id'] != run or row['status'] != 'waiting_peer' or row.get('qc') is not True or slot.get('saved') is not True:
        raise ValueError('Select the current closed demonstration with a verified terminal checkpoint')
    selected = dict(hold.get('selected_terminal_starts', {}))
    selected[lane] = dict(source_run=run, source_step=slot['step'], slot_sha256=slot['sha256'])
    write(ATLAS/'defer-launch', dict(hold, selected_terminal_starts=selected))
    return selected[lane]


def request_r1_forward_then_clockwise_yaw():
    request_live_guided_runs(branches.R1_FORWARD_THEN_CLOCKWISE_YAW_SOURCES,
                             'Restore the selected pose and preserve both cloth holds, R0 pose and R1 arm, wrist and lift. Move the R1 base briefly along its own forward heading, then turn it clockwise in place in short pulses.')


def request_r1_gripper_view_left_then_clockwise_yaw():
    request_live_guided_runs(branches.R1_GRIPPER_VIEW_LEFT_THEN_CLOCKWISE_YAW_SOURCES,
                             'Restore the selected pose and preserve both cloth holds, R0 pose and R1 arm, wrist and lift. Move the R1 base briefly to the left as seen by an observer facing its gripper head-on, then turn it clockwise in place in short pulses.')


def request_r1_gripper_view_left():
    request_live_guided_runs(branches.R1_GRIPPER_VIEW_LEFT_SOURCES,
                             'Restore the same approved start while holding R0 and both grasps. Translate only the R1 base toward the left seen by an observer facing its gripper head-on. Hold the R1 chassis heading, arm, wrist and lift.')


def request_r1_gripper_view_right():
    request_live_guided_runs(branches.R1_GRIPPER_VIEW_RIGHT_SOURCES,
                             'Restore the same approved start while holding R0 and both grasps. Translate only the R1 base toward the right seen by an observer facing its gripper head-on. Hold the R1 chassis heading, arm, wrist and lift.')


def request_r1_gripper_view_right_continuation():
    request_live_guided_runs(
        branches.R1_GRIPPER_VIEW_RIGHT_CONTINUATION_SOURCES,
        'Restore the saved 40-transition poses and verify both cloth holds. '
        'Keep R0 fixed and translate only the R1 base toward the right seen by an observer facing its gripper head-on. '
        'Hold the R1 chassis heading, arm, wrist and lift.',
        allow_armed=True,
    )


def request_r1_wearer_right():
    request_live_guided_runs(
        branches.R1_WEARER_RIGHT_SOURCES,
        'Restore each closed lane at its terminal checkpoint and verify both cloth holds. '
        'Move only the R1 base toward the wearer’s anatomical right on a straight line perpendicular '
        'to the wearer’s forward axis. Keep the R0 pose, R1 heading, arm, wrist and lift fixed.',
    )


def request_r1_face_wearer():
    request_drained_pair(
        branches.R1_FACE_WEARER_SOURCES,
        'Restore the selected terminal checkpoints and verify both cloth holds. '
        'Keep both base centers and the R1 arm, wrist and lift fixed. Rotate only the R1 base '
        'in short pulses until the gripper faces the wearer, then stop.',
    )


def request_r1_face_wearer_continuation():
    request_live_guided_runs(
        branches.R1_FACE_WEARER_CONTINUATION_SOURCES,
        'Verify both cloth holds at the restored terminal. Continue rotating only the R1 base clockwise '
        'toward the wearer. Keep both holds and the arm targets fixed, and stop when the gripper faces the wearer.',
    )


def request_r1_held_extension():
    request_live_guided_runs(
        branches.R1_HELD_EXTENSION_SOURCES,
        'Restore the saved terminal and verify both cloth holds. Keep both bases, the R1 lift and wrist fixed. '
        'Extend only the R1 arm forward along its existing axis while preserving the grasps and clearance.',
    )


def request_r1_held_lift():
    request_live_guided_runs(
        branches.R1_HELD_LIFT_SOURCES,
        'Restore right Atlas 196 at transition 80 and verify both cloth holds. Hold both bases, '
        'the R1 telescope and wrist fixed. Raise only the R1 lift.',
    )


def request_r1_face_wearer_left_clearance_override():
    request_live_guided_runs(
        branches.R1_FACE_WEARER_LEFT_CLEARANCE_OVERRIDE_SOURCES,
        'Restore the left Atlas 197 terminal and verify both cloth holds. Continue clockwise base-only '
        'rotation. The operator approved proceeding past the R1-to-R0 clearance floor in this simulation.',
    )


def request_r1_face_wearer_after_extension():
    request_live_guided_runs(
        branches.R1_FACE_WEARER_AFTER_EXTENSION_SOURCES,
        'Restore the operator-selected checkpoint for each lane and verify both cloth holds. '
        'Keep the R1 arm at the restored length and turn only its base clockwise toward the wearer.',
    )


def request_r1_yaw_from_right_review():
    request_live_guided_runs(
        branches.R1_FACE_WEARER_RIGHT_REVIEW_SOURCES,
        'Restore right Atlas 192 at transition 120 and verify both holds. '
        'Keep the restored arm length and turn only the R1 base clockwise toward the wearer.',
    )


def request_r1_extension_from_left_yaw_review():
    request_live_guided_runs(
        branches.R1_HELD_EXTENSION_AFTER_YAW_SOURCES,
        'Restore left Atlas 191 at transition 200 and verify both cloth holds. '
        'Keep both bases, the R1 wrist and lift fixed. Extend only the R1 arm along its current axis.',
    )


def request_r1_extension_from_left_yaw_review_retry():
    request_live_guided_runs(
        branches.R1_HELD_EXTENSION_LEFT_REVIEW_RETRY_SOURCES,
        'Restore left Atlas 191 at transition 200. Check the original holds with the wrist and head views. '
        'Keep both bases, the R1 wrist and lift fixed. Extend only the R1 arm along its current axis.',
    )


def request_r1_extension_from_right_yaw_review():
    request_live_guided_runs(
        branches.R1_HELD_EXTENSION_RIGHT_YAW_REVIEW_SOURCES,
        'Restore right Atlas 196 at transition 80 and verify both cloth holds. '
        'Keep both bases, the R1 wrist and lift fixed. Extend only the R1 arm along its current axis.',
    )


def request_r1_yaw_from_left_extension_terminal():
    request_live_guided_runs(
        branches.R1_FACE_WEARER_LEFT_TERMINAL_SOURCES,
        'Restore left Atlas 195 at its final boundary and verify both holds. '
        'Keep the restored arm length and turn only the R1 base clockwise toward the wearer.',
    )


def request_live_guided_runs(profiles, guidance, *, allow_armed=False):
    from participant.ops.atlas_recorded_terminal import select_final_terminal, select_zero_terminal
    from participant.ops.atlas_review_slot_source import freeze_periodic_source

    data=read(LEDGER)
    window=data.get('collection_window',{})
    allowed_statuses = ('armed', 'running') if allow_armed else ('running',)
    if (not data.get('independent_lanes') or DRAIN.exists() or window.get('status') not in allowed_statuses
            or window.get('mode')!='until_feedback'):
        raise ValueError('Guided continuation requires the ongoing independent until-feedback collection')
    rows={row['lane']:row for row in data['lanes']}
    if any(rows[profile['lane']]['run_id']!=profile['previous'] or rows[profile['lane']]['status']!='waiting_peer'
           or branches.used_run_id(data,OUT,target) for target,profile in profiles.items()):
        raise ValueError('Each selected lane must be waiting at its exact prior closed capture')
    hold=launch_hold() or {}
    if hold and hold.get('reason')!=FEEDBACK_HOLD_REASON:
        raise ValueError('The existing launch hold has a different purpose')
    record_preparing_plans(profiles)
    hold=launch_hold()
    requests=dict(hold.get('lane_requests',{}))
    approved=list(hold.get('approved_run_ids',[]))
    verification=dict(data,operator_branch_sources=list(data.get('operator_branch_sources',[])))
    for target,profile in profiles.items():
        lane=profile['lane']
        row=rows[lane]
        source=OUT/profile['path']
        if (profile.get('pre_physics_retry') and 'post_close_translation_steps' not in profile
                and not profile.get('close_approach_startup_predecessor') and not source.is_file()):
            from participant.ops.atlas_reconstruct_front_orbit import freeze

            source=freeze(retry=True)
        if profile.get('reconstructed_source') and not source.is_file():
            raise ValueError(f'Freeze the verified isolated replay before staging {target}')
        reuse_frozen=source.is_file() and (
            profile.get('zero_motion_retry') or profile.get('r1_gripper_forward')
            or profile.get('r1_continuous_arm_extension') or profile.get('r1_grasp_at_pose')
            or profile.get('r1_operator_close') or profile.get('r1_operator_extend_before_close')
            or profile.get('r1_clockwise_yaw_while_holding') or profile.get('reconstructed_source')
            or profile.get('r0_orbit_back_lower')
            or target in branches.R1_OPERATOR_GRASP_CONTINUATION_SOURCES
            or target in branches.R1_CLOCKWISE_AFTER_VERTICAL_GRASP_SOURCES
            or profile.get('periodic_source') and (profile.get('r1_clockwise_yaw_continue')
                                                  or profile.get('r1_vertical_yellow_grasp')))
        if 'post_close_translation_steps' in profile and not source.is_file():
            from participant.ops.atlas_post_close_translation import freeze

            source = freeze(target)
        elif not reuse_frozen and profile.get('r1_forward_operator') and 'post_close_translation_steps' not in profile:
            from participant.ops.atlas_r1_forward_operator_source import freeze

            source=freeze(target)
        elif not reuse_frozen and profile.get('r1_lower_then_yaw'):
            from participant.ops.atlas_r1_lower_then_yaw_source import freeze

            source=freeze(target)
        elif not reuse_frozen and profile.get('periodic_source') and 'post_close_translation_steps' not in profile:
            source=freeze_periodic_source(OUT,profile['donor'],profile['step'],target)
        elif not reuse_frozen and profile.get('zero_motion_terminal'):
            source=select_zero_terminal(target)
        elif not reuse_frozen and profile.get('r0_orbit_back_lower'):
            from participant.ops.atlas_r0_lower_after_forward_source import freeze_terminal_source

            source=freeze_terminal_source(OUT,target)
        elif not reuse_frozen and 'post_close_translation_steps' not in profile:
            source=select_final_terminal(target)
        request=dict(after_run=row['run_id'],run_id=target,source=source.relative_to(OUT).as_posix(),
                     method=row['continuation_method'],r0_crown_lead=True,r0_crown_continue=True,
                     r0_approach_and_lower=True,r0_autonomous_review=True,
                     guidance=guidance)
        if profile.get('retry'):
            request['retry']=True
        if profile.get('restore_recheck'):
            request['recheck_uncertain_start']=True
        if stage_independent_lane(verification,row,request) is row:
            raise ValueError(f'{lane} cannot stage the approved motion')
        requests[lane]=request
        if target not in approved:
            approved.append(target)
    write(ATLAS/'defer-launch',dict(hold,reason=FEEDBACK_HOLD_REASON,independent_lanes=True,
                                   approved_run_ids=approved,lane_requests=requests))


def request_r0_rear_orbit_pair():
    request_live_guided_runs({branches.R0_REAR_ORBIT_RUN:branches.R0_REAR_ORBIT_SOURCE,
                              branches.R0_REAR_ORBIT_RIGHT_RUN:branches.R0_REAR_ORBIT_RIGHT_SOURCE},
                             'Keep R1 open and retain the same R0 grip. Guide the neckline over the crown while moving clockwise behind the wearer.')


def request_continuous_r0_retraction(lane='left'):
    profiles={run:profile for run,profile in branches.R0_CONTINUOUS_RETRACT_SOURCES.items() if profile['lane']==lane}
    if not profiles:
        raise ValueError('The retraction approval requires a known lane')
    request_live_guided_runs(profiles,
                             'Retain the same R0 grip. Retract the R0 arm slightly and review settled motion every 40 transitions until feedback.')


def request_resumed_r0_orbit(lanes=('left',)):
    profiles={run:source for run,source in branches.R0_RESUMED_ORBIT_SOURCES.items() if source['lane'] in lanes}
    if not profiles:
        raise ValueError('The resumed orbit approval requires a known lane')
    request_live_guided_runs(profiles,
                             'Retain the same R0 grip and open R1. Resume the established clockwise path behind the wearer and guide the neckline over the crown.')


def run_id(demo, attempt):
    return f'atlas-demo{demo:04d}-a{attempt:02d}'


def fresh(side, demo, method, goal, attempt=1):
    seed = 240 if demo in (9, 10) else 43 + 97 * max(0, (demo - 3) // 2)
    return dict(lane=side, demo=demo, attempt=attempt, run_id=run_id(demo, attempt), method=method,
                goal=goal, seed=seed, status='queued', reason=None,
                method_version=VERSION,
                started_at=None, updated_at=stamp(), model=MODEL, effort=EFFORT,
                review_model=MODEL, review_effort=EFFORT)


def confirmed(row):
    return (row.get('qc') and row.get('evaluation_valid') and row.get('reset_verified')
            and row['reason'] in ('full_score', 'bilateral_elbow_visual')
            and (row['reason'] != 'full_score' or not row.get('experiment')
                 or (row.get('score') == 50 and row.get('dressing_success') is True)))


def phase(history):
    seeds = {r['actual_seed'] for r in history if confirmed(r) and type(r.get('actual_seed')) is int
             and not (r.get('user_interventions') or r.get('feedback') or r.get('last_guidance'))}
    return 'full_dressing' if len(seeds) >= 3 else 'elbows'


def decision(history, current):
    """Use completed matched-seed evidence, then change the grip test if neither method advanced."""
    if confirmed(current):
        return current['method']
    matched = next((r for r in reversed(history) if r['lane'] != current['lane'] and
                    r.get('method_version') == VERSION and r.get('actual_seed') == current.get('actual_seed')
                    and r.get('qc') and r.get('reset_verified') and r.get('evaluation_valid')), None)
    if matched:
        def rank(row):
            stages = row.get('verified_landmarks', {})
            return max((MILESTONES.index(stage) for stage in stages if stage in MILESTONES), default=-1)
        if confirmed(matched) or rank(matched) > rank(current):
            return matched['method']
        if rank(current) > rank(matched) and current.get('qc') and current.get('evaluation_valid'):
            return current['method']
    if current['method'] in (DIRECT_TRANSPORT, OPEN_THEN_TRANSPORT):
        return OPEN_THEN_TRANSPORT if current['method'] == DIRECT_TRANSPORT else DIRECT_TRANSPORT
    return 4 if current['method'] == 3 else 3


def physics_lane(side):
    return ROOT / '.runtime/study-lanes' / f'atlas-{side}'


def prepare_runtime():
    for name in ('collections', 'operator-traces'):
        folder = OUT / name
        folder.mkdir(parents=True, exist_ok=True)
        folder.chmod(folder.stat().st_mode | (0o050 if name == 'operator-traces' else 0o070))
    OUT.chmod(OUT.stat().st_mode | 0o070)
    # Staging + rename avoids partially copied lanes on reboot. Reuse shader caches and assets across runs.
    with (ROOT / 'cache/runtime.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        for side in SIDES:
            target = physics_lane(side)
            if target.is_dir():
                continue
            tmp = target.with_name(target.name + '-preparing')
            tmp.mkdir(parents=True, exist_ok=True)
            for name in ('PhyRC_Sim', 'RCareWorld-2.0'):
                subprocess.run(['cp', '-a', '--reflink=auto', str(ROOT / '.runtime' / name) + '/.',
                                str(tmp / name)], check=True)
            tmp.rename(target)
    return subprocess.check_output(['nvidia-smi', '--query-gpu=uuid', '--format=csv,noheader'],
                                   text=True).splitlines()[0].strip()


def alive(row):
    if not row.get('pid'):
        return False
    try:
        words = Path(f"/proc/{row['pid']}/cmdline").read_bytes().split(b'\x00')
    except (FileNotFoundError, ProcessLookupError):
        return False
    module = b'participant.ops.atlas_continuation' if row.get('start_mode') == 'checkpoint' else b'participant.collection.codex_client'
    return row['run_id'].encode() in words and module in words


def trial_prompt(row, history):
    task = (ROOT / 'participant/collection/prompts/atlas_fresh.txt').read_text()
    if row.get('experiment'):
        cap = row['experiment']['first_transport_max_steps']
        transport_instruction = PLANS[7 if cap == 20 else 8][1]
        task += ('\n' + GRASP_REFERENCE + '\n' + row['skill_prompt'] +
                 '\nWith two retained folds, move the supported opening toward the same waypoint directly in front '
                 'of both hands. Preserve both folds through the first transport and neutral settle. Use the current '
                 'cameras to choose the direction and displacement. After that check, continue to the hand waypoint '
                 'if needed and verify it from two views. ' + transport_instruction + '\n' + row['wrist_prompt'])
        task += ('\n' + FULL if row['goal'] == 'full_dressing' else
                 '\nContinue until stable bilateral elbow coverage and retain both cuffs for independent verification.')
        if row.get('recipe_prompt'):
            task += '\n' + row['recipe_prompt']
        if row.get('feedback'):
            task += '\nOperator direction on visible robot motion: ' + row['feedback']
        return task
    if row['method'] in (DIRECT_TRANSPORT, OPEN_THEN_TRANSPORT):
        task += '\n' + GRASP_REFERENCE
    task += '\n' + PLANS[row['method']][1]
    if row['goal'] == 'full_dressing':
        task += '\n' + FULL
    else:
        task += '\nThis collection ends at stable bilateral elbow coverage from the fresh table. Keep that state for the next observation.'
    if row.get('correction'):
        task += '\nSelected correction for this run: ' + row['correction']
    previous = next((r for r in reversed(history) if r['lane'] == row['lane'] and r.get('observation')), None)
    if previous and row['demo'] not in (3, 4, 9, 10):
        # Only public scene interpretations cross the actor boundary. Score/seed/QC stay with supervisor.
        task += '\nEarlier fresh-reset attempt, public-camera interpretation only. Recheck in the new scene: ' + previous['observation'][:1200]
        evidence = previous.get('diagnostic')
        if evidence:
            task += (f"\nLast independent {evidence['gate']} test was {evidence['verdict']}: "
                     + evidence['evidence'][:600])
            if evidence['verdict'] == 'uncertain':
                task += ' Change the sightline before repeating this test.'
            elif evidence['verdict'] == 'lost':
                task += ' Keep the stronger support; regrasp a new accessible section before repeating this test.'
    if row.get('feedback'):
        task += '\nOperator direction on visible robot motion: ' + row['feedback']
    return task


def launch(row, history, gpu):
    spec = ATLAS / 'runs' / row['run_id']
    spec.mkdir(parents=True, exist_ok=False)
    if row.get('start_mode') == 'checkpoint':
        folder = OUT / 'atlas-continuations' / row['run_id']
        cmd = [str(PYTHON), '-m', 'participant.ops.atlas_continuation', '--run-id', row['run_id'],
               '--output', str(folder), '--method', row['continuation_method']]
        if row.get('branch_source'):
            cmd += ['--lane', row['lane'], '--branch-source', str(OUT / row['branch_source'])]
            if row.get('operator_guidance'):
                cmd += ['--operator-guidance', row['operator_guidance']]
            if row.get('align_grippers'):
                cmd += ['--align-grippers']
            if row.get('shoulder_sequence'):
                cmd += ['--shoulder-sequence']
            if row.get('left_stripe'):
                cmd += ['--left-stripe', str(row['left_stripe'])]
            if row.get('neck_dressing'):
                cmd += ['--neck-dressing']
            if row.get('r0_crown_lead'):
                cmd += ['--r0-crown-lead']
            if row.get('r0_crown_continue'):
                cmd += ['--r0-crown-continue']
            if row.get('r0_continue_with_retreat'):
                cmd += ['--r0-continue-with-retreat']
            if row.get('r0_left_shoulder_view'):
                cmd += ['--r0-left-shoulder-view']
            if row.get('r0_rear_guide'):
                cmd += ['--r0-rear-guide']
            if row.get('r0_wrist_probe'):
                cmd += ['--r0-wrist-probe']
            if row.get('r0_arm_lower'):
                cmd += ['--r0-arm-lower']
            if row.get('r0_approach_and_lower'):
                cmd += ['--r0-approach-and-lower']
            if row.get('r0_autonomous_review'):
                cmd += ['--r0-autonomous-review']
            for flag in branches.APPROACH_PROFILE_FLAGS:
                if row.get(flag):
                    cmd.append('--'+flag.replace('_','-'))
            if row.get('outward_side_regrasp'):
                cmd += ['--outward-side-regrasp']
            if row.get('clockwise_left_shoulder'):
                cmd += ['--clockwise-left-shoulder']
            if row.get('open_gripper_orbit'):
                cmd += ['--open-gripper-orbit']
            cmd += ['--action-model', MODEL]
        else:
            cmd += ['--parent', str(OUT / row['source_report'])]
        (spec / 'task.txt').write_text(f"{row.get('source_kind', 'snapshot')} {row['source_run']} "
                                      f"at {row['source_checkpoint_step']}; {row['continuation_method']}.\n")
        env = dict(os.environ, PYTHONPATH='.:src/PhyRC_Sim')
        env.setdefault('PHYRC_ATLAS_REVIEW_MODEL', MODEL)
        if row.get('r0_crown_continue') or row.get('r0_autonomous_review'):
            env['PHYRC_ATLAS_REVIEW_MODEL']=SOL_MODEL
        with (spec / 'client.log').open('xb') as log:
            child = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                     stderr=subprocess.STDOUT, start_new_session=True)
        row.update(pid=child.pid, started_at=stamp(), status='starting', updated_at=stamp(),
                   model=MODEL, effort=EFFORT, review_model=env['PHYRC_ATLAS_REVIEW_MODEL'], review_effort=EFFORT)
        return child
    task = trial_prompt(row, history)
    (spec / 'task.txt').write_text(task)
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ('STRETCH4_', 'HUMAN_', 'BOX_', 'ROBOT_', 'ROBOT1_', 'ROBOT2_')) and k != 'GARMENT_X_OFFSETS'}
    env.update(PYTHONPATH='.:src/PhyRC_Sim', PHYRC_STUDY_GPU_UUID=gpu, PHYRC_STUDY_LANE='atlas-' + row['lane'],
               PATH=str(ROOT / '.runtime/codex-0.166.0/node_modules/.bin') + os.pathsep + env['PATH'])
    if row.get('experiment'):
        env.update(PHYRC_ATLAS_TRANSPORT_STEPS=str(row['experiment']['first_transport_max_steps']),
                   PHYRC_ATLAS_METHOD_VERSION=experiment.VERSION,
                   PHYRC_ATLAS_SKILL_IDS=','.join(row['skill_cards']))
        test = row['experiment']
        if row.get('group_id') == 'G3' and row.get('start_mode') == 'fresh':
            env['PHYRC_ATLAS_WRIST_MICRO'] = '1'
        if test.get('presentation_recovery'):
            env['PHYRC_ATLAS_PRESENTATION_RECOVERY'] = '1'
        else:
            env.pop('PHYRC_ATLAS_PRESENTATION_RECOVERY', None)
        if test.get('hypothesis_id') and test['role'] != 'collection':
            env['PHYRC_ATLAS_TEST_FACTOR'] = test['hypothesis_id']
        elif test.get('presentation_recovery'):
            env['PHYRC_ATLAS_TEST_FACTOR'] = atlas_presentation.FACTOR
    cmd = [str(PYTHON), '-m', 'participant.collection.codex_client', '--run-id', row['run_id'],
           '--mode', 'dressing', '--gpt-only', '--until-full-score-or-feedback', '--model', MODEL, '--effort', EFFORT,
           '--actor-backend', 'exec', '--plan-size', '1', '--seed', str(row['seed']), '--camera-briefing',
           '--named-actions', '--wrist-depth-panel', '--segment-review-dir', 'output/segment-review',
           '--segment-decisions', '4', '--segment-steps', '80', '--post-action-settle-steps', '0',
           '--max-steps', str(TRIAL_BUDGET), '--model-timeout', '240', '--checkpoint-step', 'finish',
           '--gpt-task-prompt', str(spec / 'task.txt'), '--atlas-goal', row['goal']]
    with (spec / 'client.log').open('xb') as log:
        child = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                 stderr=subprocess.STDOUT, start_new_session=True)
    row.update(pid=child.pid, started_at=stamp(), status='starting', updated_at=stamp(),
               model=MODEL, effort=EFFORT, review_model=MODEL, review_effort=EFFORT)
    return child


def published(row):
    db = OUT / 'segment-review/journal.sqlite3'
    if not db.exists():
        return {}
    try:
        with sqlite3.connect(db.as_uri() + '?mode=ro', uri=True, timeout=1) as conn:
            entry = conn.execute('SELECT payload FROM segments WHERE run=? ORDER BY rowid DESC LIMIT 1',
                                 (row['run_id'],)).fetchone()
            return json.loads(entry[0]) if entry else {}
    except sqlite3.OperationalError:
        return {}


def media(source, dest, version):
    if not source.is_file():
        return None, None
    if MEDIA_VERSIONS.get(dest) != version or not dest.is_file():
        tmp = dest.with_suffix('.part')
        tmp.unlink(missing_ok=True)
        if source.suffix == '.jpg':
            with Image.open(source) as image:
                wide_panel(image).save(tmp, format='JPEG', quality=95, subsampling=0)
        else:
            cache = ATLAS / 'wide-cache' / dest.stem
            wide = wide_clip(source, cache)
            os.link(wide, tmp)
            # Raw review clips remain immutable in the journal.
            for stale in cache.glob('*.mp4'):
                if stale != wide:
                    stale.unlink()
        tmp.replace(dest)
        MEDIA_VERSIONS[dest] = version
    return dest.name, version


def audit_pre_terminal_branches(data):
    """Record what can actually be reopened for physical runs closed before exit capture."""
    from participant.collection.checkpoint import verify_checkpoint
    for row in data['completed']:
        if (row.get('branch_round') not in (1, 2) or 'terminal_slot' in row
                or groups.technical_only(row) or not row.get('physical_started')):
            continue
        folder = OUT / 'atlas-continuations' / row['run_id']
        report = read(folder / 'report.json')
        frame = folder / 'frames' / f"{row['step']:06d}.jpg"
        if not report.get('finished_utc') or report.get('acknowledged_steps') != row['step'] or not frame.is_file():
            continue
        # A saved progress checkpoint at exactly the final ACK also preserves that endpoint.
        archived = dict(saved=False, step=row['step'])
        for slot in (folder / 'rollout/checkpoints').glob('*/*.npz'):
            try:
                receipt = verify_checkpoint(slot, source_group=report['source_group'])
            except (KeyError, ValueError, OSError):
                continue
            if receipt.get('observation_step') == row['step']:
                archived.update(saved=True, sha256=receipt['slot_sha256'])
                break
        row['terminal_slot'] = archived


def branch_review_fields(state):
    fields = {}
    for key in ('closure_reason','closure_evidence'):
        if isinstance(state.get(key),str):
            fields[key]=state[key]
    draw = draw_counts.compact(state.get('draw_summary'), state.get('step'))
    if draw is not None:
        fields['draw_summary'] = draw
    slot = terminal.compact(state.get('terminal_slot'), state.get('step'))
    if slot is not None:
        fields['terminal_slot'] = slot
    levels = (state.get('diagnostic') or {}).get('wrist_levels')
    if isinstance(levels, dict):
        fields['wrist_levels'] = levels
    diagnostic = state.get('diagnostic') or {}
    for field in ('garment_entry_levels', 'garment_entry_states', 'forearm_levels', 'forearm_positions', 'forearm_evidence'):
        if isinstance(diagnostic.get(field), dict):
            fields[field] = diagnostic[field]
    end = state.get('end_validation')
    if isinstance(end, dict):
        fields['end_validation'] = {k: end[k] for k in ('qualified', 'local_step', 'source_gate', 'wrist_levels', 'garment_entry_levels', 'forearm_levels', 'forearm_positions') if k in end}
    return fields


def public_branch_row(row):
    if not row.get('branch_round'):
        return row
    public = dict(row)
    public.pop('verified_end_source', None)
    public.pop('branch_source', None)
    if row.get('r0_autonomous_review') and type(row.get('step')) is int:
        public['display_step']=row['display_step_offset']+row['step']
    if row['status'] in ('closed', 'waiting_peer', 'waiting_source', 'goal_reached'):
        public['end_source_promoted'] = row.get('end_source_promoted') is True
    return public


def project_continuation(row):
    folder = OUT / 'atlas-continuations' / row['run_id']
    state = read(folder / 'state.json')
    step = state.get('step', 0)
    panel = folder / 'frames' / f'{step:06d}.jpg'
    prefix = read(folder / 'prefix-progress.json') if row.get('source_kind') == 'seed_prefix' else {}
    prefix_step = prefix.get('step')
    tag = f'suffix-{step}'
    if prefix_step is not None and not panel.is_file():
        candidates = sorted((folder / 'prefix-frames').glob('*.jpg'))
        if candidates:
            panel = candidates[-1]
            tag = f'prefix-{panel.stem}'
    frame, version = media(panel, LIVE / f"{row['lane']}.jpg", f"{row['run_id']}-{tag}")
    info = dict(row, step=step, frame=frame, frame_version=version, clip=None, clip_version=None,
                score=None, prefix_step=prefix_step, activity=state.get('activity'), stage=state.get('verified_stage'),
                activity_since=state.get('activity_since'),
                verified_stage=state.get('verified_stage'), updated_at=state.get('updated_at') or row['updated_at'],
                diagnostic=state.get('diagnostic'), actor_calls=state.get('actor_calls', state.get('decision_count', 0)),
                plan='검증된 자세 복원 · 다음 착의 단계 연습', stop_conditions='다음 단계 정착 · 지지 이탈 · 판독 불확실 · 연습 예산 소진')
    if row['status'] in ('starting', 'running') and state:
        info['status'] = 'running' if frame else 'starting'
        info['activity'] = state.get('activity') or state.get('status')
    if row.get('branch_round'):
        info.update(branch_review_fields(state))
        info.update({key: state[key] for key in ('review_model', 'review_effort', 'last_actor_wall_s',
                    'last_dispatch_wall_s', 'last_reviewer_wall_s', 'ended_at') if state.get(key) is not None})
        info['target_gate'] = state.get('target_gate') or row.get('target_gate')
        draw_policy=state.get('draw_plan_review')
        starting_draw=(row['status'] in ('queued','starting','running') and not draw_policy
                       and not state.get('actor_calls') and not step
                       and info['target_gate'] in (*atlas_wrist_micro.TARGETS,'one_elbow','both_elbows'))
        if draw_policy or starting_draw:
            info['stop_conditions']=('최소 당김 구간 70전이 · 안전한 전진은 계속 · 지지 이탈이나 위험 확인, '
                                     '70전이 이후 서로 다른 방향에서 정체되고 안전한 대안이 없을 때, '
                                     '양 팔꿈치 정착, 운영자 중지 또는 기술 중단')
        if state.get('plan_hold'):
            info['plan_hold']=state['plan_hold']
            if state.get('activity') in ('waiting_plan_review','plan_reassessment'):
                info['observation']=state['plan_hold'].get('evidence') or '현재 자세를 유지하고 원본 화면을 확인 중'
                info['next_plan']='같은 자세에서 피드백을 확인한 뒤 재개'
        info['plan'] = (f"원본 {row['source_checkpoint_step']}전이까지 행동 재생 후 분기"
                        if row['source_kind'] == 'seed_prefix' else f"물리 슬롯 {row['source_checkpoint_step']}전이 복원 후 분기")
        if row.get('continuity_source'):
            info['plan']=f"{row['source_run']}의 마지막 물리 슬롯 {row['source_checkpoint_step']}전이 복원 · 양쪽 지지 확인 후 계속"
        if row.get('neck_dressing'):
            info.update(plan='한 로봇씩 노란 밑단 중앙 옆으로 재파지한 뒤 실제 목둘레를 머리 위로 넘기기',
                        stop_conditions='50전이마다 판독·물리 슬롯 저장 · 이상 발생 시 지정 슬롯에서 재시작')
            if row.get('r0_crown_lead'):
                info.update(plan='R1 집게 개방·짧은 후퇴와 R0 상승을 맞춘 뒤 R0가 기존 파지로 목둘레 넘기기',
                            stop_conditions='50전이마다 판독·물리 슬롯 저장 · 피드백이 필요하면 같은 자세에서 대기')
            if row.get('r0_crown_continue'):
                info.update(r0_crown_continue=True,plan='R1은 열린 채 고정 · R0가 복원된 옷감을 잡고 앞·위로 계속 이동')
            if row.get('r0_continue_with_retreat'):
                info.update(r0_continue_with_retreat=True,plan='R0가 옷감을 잡고 앞·위로 이동 · R1은 집게를 연 채 동시에 바깥으로 후퇴')
            if row.get('r0_left_shoulder_view'):
                info.update(r0_left_shoulder_view=True,plan='R0는 옷감을 잡고 착의를 계속 · R1은 착용자 왼쪽 어깨 바깥으로 이동해 시야 확보')
            if row.get('r0_rear_guide'):
                info.update(r0_rear_guide=True,plan='R1은 집게를 연 채 고정 · R0가 옷감을 잡고 착용자 등 뒤로 돌아 정수리 뒤쪽으로 안내')
            if row.get('r0_wrist_probe'):
                info.update(r0_wrist_probe=True,plan='R1은 집게를 연 채 고정 · R0는 잡은 옷감을 놓지 않고 손목 각도를 조금 바꿔 옷감이 따라오는지 확인')
            if row.get('r0_arm_lower'):
                info.update(r0_arm_lower=True,plan='R1은 집게를 연 채 고정 · R0는 옷감을 잡은 채 손목 각도를 유지하고 팔 높이를 조금 낮춰 확인')
            if row.get('r0_approach_and_lower'):
                info.update(r0_approach_and_lower=True,plan='R1은 집게를 연 채 고정 · R0는 같은 옷감 파지로 조금 접근한 뒤 팔 높이를 낮춰 확인')
            if row.get('r0_verified_approach'):
                info['plan']='검증한 이동 경로를 확인한 뒤 R0가 같은 옷감 파지로 짧게 접근하고 팔 높이를 낮춰 확인'
            if row.get('r1_view_before_r0_approach'):
                info['plan']='R0가 옷감을 잡은 채 대기 · R1은 열린 집게로 옆 시야를 확보한 뒤 R0 접근과 팔 낮추기 확인'
            if row.get('r0_autonomous_review'):
                cadence=row['review_every_transitions']
                offset=row['display_step_offset']
                info.update(display_step_offset=offset,review_every_transitions=cadence,
                            next_review_display_step=state.get('next_review_display_step',offset+cadence-offset%cadence),
                            stop_conditions=f'누적 {cadence}전이마다 독립 판독·물리 슬롯 저장 · 안전한 경로가 있으면 자동 진행')
                if row.get('source_r1_orbit_view') is True:
                    info['plan']='R0 파지를 유지하며 R1을 왼쪽으로 옮겨 R0 쪽 시야 확보 · 이후 시계 방향 후방 이동 재개'
                elif row.get('source_guidance_phase')==branches.BLUE_HEM_REGRASP_PHASE:
                    info['plan']='R0 파지 유지 · R1이 파란 옷단에 접근하고 파지를 확인한 뒤 양쪽 착의'
                elif row.get('source_guidance_phase')==branches.LEFT_FRONT_REGRASP_PHASE:
                    info['plan']='R1이 시계 방향으로 이동해 착용자 왼팔 앞 시야 확보 · 파란 옷단 파지 확인 후 왼쪽 어깨로 유도'
                elif row.get('source_guidance_phase')==branches.FIXED_BASE_BLUE_HEM_PROBE_PHASE:
                    info['plan']='R0와 두 차체를 고정 · 열린 R1을 짧게 한 번 올린 뒤 같은 파란 주름과 패드 사이 거리 확인'
                elif row.get('source_guidance_phase')==branches.BLUE_HEM_VIEW_CLEARANCE_PHASE:
                    info['plan']='열린 R1을 고정 · R0의 노란 파지를 유지하며 짧게 움직여 왼팔과 R1 패드 사이 확인'
                elif row.get('source_guidance_phase')==branches.R1_VERTICAL_YELLOW_GRASP_PHASE:
                    info['plan']=('두 차체와 R1 손목·높이 고정 · R1 팔 전진 · 천이 집게 사이에 들어오면 파지 확인'
                                  if row.get('source_r1_straight_cloth_grasp') else
                                  '두 차체 고정 · R0 파지 유지 · R1 집게를 위아래로 돌리고 팔을 뻗어 정면 영상의 왼쪽 노란 V넥 가장자리 파지')
                    if row.get('source_r1_grasp_at_pose'):
                        info['plan']='R0 파지와 R1 자세 유지 · 현재 집게 사이에 천이 있는지 판독한 뒤 R1 집게만 닫기'
                    if row.get('source_r1_operator_extend_and_grasp'):
                        info['plan']='R0 파지 유지 · R1 팔 연장 후 파지 확인 · 불확실하면 사용자 결정 대기'
                    if row.get('source_r1_operator_yaw_and_grasp'):
                        info['plan']='R0 파지 유지 · R1 차체를 시계 방향으로 더 회전한 뒤 파지 확인 · 불확실하면 사용자 결정 대기'
                    if row.get('source_r1_operator_close'):
                        info['plan']='R0 파지와 R1 자세 유지 · 사용자 지시에 따라 R1 집게만 바로 닫고 정착 후 파지 판독'
                    if row.get('source_r1_operator_extend_before_close'):
                        info['plan']='R0 파지 유지 · R1 팔을 같은 방향으로 20전이 더 뻗고 곧바로 R1 집게 닫기 · 정착 후 파지 판독'
                    if row.get('source_r1_clockwise_yaw_while_holding'):
                        info['plan']='두 집게와 R1 팔 자세 유지 · R1 차체만 제자리에서 조금씩 시계 방향 회전 · 피드백까지 진행'
                    if row.get('source_r1_clockwise_front_orbit'):
                        info['plan']='두 파지와 R0 자세 유지 · R1 차체를 착용자 앞쪽으로 시계 방향 원호 이동'
                    if row.get('source_r1_gripper_axis_backaway'):
                        info['plan']='두 파지와 팔 자세 유지 · R1 차체만 집게가 향한 방향의 반대로 직선 후진'
                    if row.get('source_r1_gripper_axis_forward_while_holding'):
                        info['plan']='두 파지와 팔 자세 유지 · R1 차체만 복원된 집게가 향하는 방향으로 직선 전진'
                    if row.get('source_r1_release_retract_face'):
                        info['plan']='R0 파지 유지 · R1 파지 해제 및 팔 소폭 접기 · 착용자 정면 축 방향 이동 · 얼굴 쪽으로 차체 회전'
                        info['stop_conditions']='R1 그리퍼가 착용자 얼굴 방향에 정렬 · 파지 이탈 · 동작 또는 경로 확인 불가 · 운영자 중지'
                    if row.get('source_r1_frontal_face') or row.get('source_r1_release_retract_face_resume_open'):
                        info['plan']='R0 파지와 열린 R1 집게 유지 · 착용자 정면선 위로 R1 이동 · 그리퍼를 얼굴 쪽으로 회전'
                        if row.get('source_r1_release_retract_face_resume_open'):
                            info['plan']='R1 팔을 접어 로봇 사이 간격 확보 · '+info['plan']
                    if row.get('source_r1_close_approach'):
                        info['plan']='R1 집게 제자리 닫기 · R1 차체만 착용자 쪽으로 전진 · 영상 판독 없이 사용자 중지까지 진행'
                        info['stop_conditions']='사용자 중지 지시'
                    if row.get('source_r0_counterclockwise_rear_held'):
                        info['plan']='두 파지와 R1 자세 유지 · R0가 착용자의 뒤통수를 바라보며 반시계 방향 원호 이동'
                        info['stop_conditions']='후방 도달 · 파지 또는 이동 경로 확인 실패 · 운영자 중지'
                    elif row.get('source_r0_clockwise_rear_held'):
                        info['plan']='두 파지와 R1 자세 유지 · R0 차체를 시계 방향 원호로 착용자 뒤쪽에 옮겨 옷감 안내'
                        info['stop_conditions']='사용자 중지 지시'
                    if row.get('source_r0_retract_held'):
                        info['plan']='두 베이스와 열린 R1 유지 · R0 파지를 유지하며 팔 길이를 줄여 옷감 안내'
                        info['stop_conditions']='사용자 중지 지시 · R0 팔 수축 한계'
                    if row.get('source_r0_back_lift_held'):
                        info['plan']='R0 파지·팔 길이 유지 · 소폭씩 팔 상승 · R0 그리퍼 방향 반대로 베이스 후진'
                        info['stop_conditions']='사용자 중지 지시'
                    if row.get('source_r0_withdraw_only'):
                        info['plan']='R0 파지와 팔 자세 유지 · 그리퍼가 향하는 방향의 정반대로 베이스만 후진'
                    if row.get('source_r1_open_withdraw'):
                        info['plan']='R0 정지·파지 유지 · 열린 R1 그리퍼 방향의 반대로 R1 베이스만 후진'
                        info['stop_conditions']='사용자 중지 지시'
                    if row.get('source_r1_front_grasp_ccw'):
                        target_cloth = ('손목 화면의 가장 높은 노란 옷감' if row.get('source_r1_front_grasp_color')=='yellow'
                                        else '정면의 가까운 파란 옷감')
                        info['plan']=f'R0 파지 유지 · R1 {target_cloth} 파지 · 확인 후 R1 손목 반시계 방향 회전'
                        if row.get('source_r1_front_grasp_base_entry'):
                            info['plan']='R1 베이스 시계 방향 소폭 회전 후 직진 · '+info['plan']
                        info['stop_conditions']='파지 변화 · 회전 한계 · 사용자 중지 지시'
                    if row.get('source_r1_lower_then_yaw'):
                        info['plan']='R0 파지 유지 · R1 높이 소폭 하강 · R1 베이스 시계 방향 회전'
                        info['stop_conditions']='사용자 중지 지시'
                    if row.get('source_r1_forward_operator'):
                        info['plan']=('R1 팔 높이 소폭 하강 · R1 베이스 직진' if row.get('source_r1_forward_operator_lower')
                                      else 'R1 베이스 현재 방향으로 직진')
                        info['stop_conditions']='사용자 중지 지시'
                    if row.get('source_r1_counterclockwise_operator'):
                        info['plan']='R1 그리퍼 닫기 · 옷감 파지 확인 후 R1 베이스 반시계 방향 회전'
                        info['stop_conditions']='사용자 중지 지시 · 옷감 파지 확인 대기'
                    if row.get('source_r0_rear_head_lift_back'):
                        info['plan']='R0 시계 방향으로 후방 이동 · 뒤통수 방향 정렬 · 소폭 상승 후 같은 방향을 보며 후진'
                        info['stop_conditions']='사용자 중지 지시'
                    if row.get('source_r0_orbit_back_lower'):
                        info['plan']='R0 파지 유지 · 시계 방향 원호로 후진하며 팔 하강 · R1 정지'
                        info['stop_conditions']='사용자 중지 지시 · R0 파지 상태 변경'
                    if row.get('source_r0_rear_orbit_only'):
                        info['plan']='R0 파지와 팔 자세 유지 · 시계 방향 원호로 착용자 뒤쪽 이동'
                        info['stop_conditions']='사용자 중지 지시 · 착용자 뒤쪽 도달 시 대기'
                    if row.get('source_r0_orbit_lower'):
                        info['plan']='R0 파지 유지 · 착용자 둘레 시계 방향 원호 이동과 팔 하강 동시 진행'
                        info['stop_conditions']='사용자 중지 지시 · R0 파지 상태 변경'
                    if row.get('source_r1_release_before_r0_clockwise_rear'):
                        info['plan']='R1 집게를 제자리에서 열기 · R0 파지 유지 · R0만 같은 시계 방향 원호로 착용자 뒤쪽 이동'
                        if speed := row.get('source_r0_clockwise_rear_speed_multiplier'):
                            info['plan']+=f' · 이동 명령 {speed:g}배'
                    if row.get('source_shared_forward_held'):
                        info['plan']='두 파지와 팔 목표 유지 · R0와 R1이 R1 그리퍼의 수평 방향으로 동시에 전진'
                        info['stop_conditions']='사용자 중지 지시'
                    if row.get('source_r0_back_r1_forward'):
                        info['plan']='두 파지 유지 · 각 베이스 방향 기준 R0 후진과 R1 전진 동시 진행'
                        info['stop_conditions']='사용자 중지 지시 · 파지 상태 변경'
                    if row.get('source_r0_back_r1_raise'):
                        info['plan']='두 파지 유지 · R0 차체 직선 후진과 R1 팔 상승 동시 진행'
                        info['stop_conditions']='파지 상태 변경 · 리프트 또는 이동 한계 · 운영자 중지'
                    if row.get('source_open_gripper_head_views'):
                        info['plan']='두 집게를 연 뒤 R0는 뒤통수 정면, R1은 얼굴 정면으로 차례로 이동'
                        info['stop_conditions']='두 카메라 위치 도달 · 파지 해제 또는 경로 확인 실패 · 운영자 중지'
                    if row.get('source_open_dual_reverse'):
                        info['plan']='열린 두 집게 유지 · R0와 R1이 각 차체 정면의 반대 방향으로 동시에 직선 후진'
                        info['stop_conditions']='후진 또는 이동 경로 확인 실패 · 파지 상태 변경 · 운영자 중지'
                    if row.get('source_r1_release_r0_back'):
                        info['plan']='R1 그리퍼 열기 · 옷감을 놓은 뒤 R0 파지 유지하며 계속 후진'
                        info['stop_conditions']='사용자 중지 지시 · 옷감 해제 확인 실패 · R0 파지 상태 변경'
                    if row.get('source_r0_lower_r1_forward'):
                        info['plan']='두 파지 유지 · R1 차체 전진과 R0 팔 하강 동시 진행'
                        info['stop_conditions']='사용자 중지 지시 · 파지 또는 유지 관절 목표 변경 · 리프트 하한'
                    elif row.get('source_r0_backward_lower'):
                        info['plan']='R0 파지 유지 · 베이스 후진과 함께 R0 팔 높이 조금씩 하강'
                        info['stop_conditions']='사용자 중지 지시 · R0 파지 상태 변경'
                    if row.get('source_r0_lower_r1_raise'):
                        info['plan']='두 차체 정지 · 두 파지 유지 · R1 팔 상승과 R0 팔 하강 동시 진행'
                        info['stop_conditions']='사용자 중지 지시 · 파지 또는 유지 관절 목표 변경 · 리프트 한계'
                    elif row.get('source_r0_lower_only'):
                        info['plan']='두 베이스 정지 · R0 파지 유지하며 팔 높이만 조금씩 하강'
                        info['stop_conditions']='사용자 중지 지시 · 리프트 하강 한계 · R0 파지 상태 변경'
                    if row.get('source_r0_slow_forward'):
                        info['plan']='R0 파지와 팔 자세 유지 · R0 베이스 현재 방향으로 천천히 전진'
                        info['stop_conditions']='사용자 중지 지시 · R0 파지 상태 변경'
                    if row.get('source_r0_local_backward'):
                        info['plan']='R0 파지와 팔 자세 유지 · R0 베이스 정면의 반대 방향으로 후진'
                        info['stop_conditions']='사용자 중지 지시 · R0 파지 상태 변경'
                    if row.get('source_r0_rear_r1_yaw_held'):
                        info['plan']='두 파지 유지 · R1 제자리 시계 방향 회전 · R0 시계 방향 후방 원호 이동'
                        info['stop_conditions']='사용자 중지 지시'
                    if row.get('source_r0_rear_r1_lower_held'):
                        info['plan']='두 파지 유지 · R1 팔 높이 하강 · R0 시계 방향 후방 원호 이동'
                        info['stop_conditions']='사용자 중지 지시'
                    if row.get('source_r0_rear_r1_forward_held'):
                        info['plan']='두 파지 유지 · R1 그리퍼 방향으로 천천히 직진 · R0 시계 방향 후방 원호 이동'
                        info['stop_conditions']='사용자 중지 지시'
                    if row.get('source_r1_forward_then_clockwise_yaw'):
                        info['plan']='두 파지와 팔 자세 유지 · R1 차체 정면으로 짧게 전진 후 제자리에서 시계 방향 회전'
                    if row.get('source_r1_gripper_view_left_then_clockwise_yaw'):
                        info['plan']='두 파지와 팔 자세 유지 · R1 집게를 마주 보는 관찰자 기준 왼쪽으로 짧게 이동 후 제자리에서 시계 방향 회전'
                    if row.get('source_r1_gripper_view_left'):
                        info['plan']='두 파지와 팔·차체 방향 유지 · R1 차체만 집게를 마주 보는 관찰자 기준 왼쪽으로 직선 이동'
                    if row.get('source_r1_gripper_view_right'):
                        info['plan']='두 파지와 팔·차체 방향 유지 · R1 차체만 집게를 마주 보는 관찰자 기준 오른쪽으로 직선 이동'
                    if row.get('source_r1_wearer_right'):
                        info['plan']='두 파지와 팔·차체 방향 유지 · R1 차체만 사람 정면 축에 수직으로 착용자 오른쪽 이동'
                    if row.get('source_r1_face_wearer'):
                        info['plan']='두 파지와 팔 자세 유지 · R1 차체만 제자리에서 회전해 집게를 착용자 쪽으로 향하게 함'
                    if row.get('source_r1_face_wearer_operator_clearance_override'):
                        info['plan']='197번 종료 자세 복원 · 두 파지와 팔 길이 유지 · R1 시계 방향 회전 · 로봇 간 250mm 예외 적용'
                    if row.get('source_r1_held_extension'):
                        info['plan']='두 파지와 베이스·손목 자세 유지 · R1 팔만 현재 축으로 앞으로 연장'
                    if row.get('source_r1_held_lift'):
                        info['plan']='196번 80전이 자세 복원 · 두 파지와 베이스·팔 길이·손목 유지 · R1 팔 높이만 상승'
                elif row.get('source_guidance_phase')==branches.R1_CONTINUOUS_ARM_EXTENSION_PHASE:
                    info['plan']='두 차체와 R1 손목·높이 고정 · R0 파지 유지 · 열린 R1 팔 전진 · 피드백까지 진행'
                elif row.get('source_guidance_phase')==branches.R1_BLUE_EDGE_VIEW_PHASE:
                    info['plan']='R0 고정 · 열린 R1을 착용자 왼쪽으로 이동 · 왼손목 옆 파란 옷 가장자리 확인'
                    if row.get('source_r1_blue_sleeve_side_view'):
                        info['plan']='R0 고정 · 열린 R1의 측면 시야 확보 · 왼쪽 소매 위 바깥 모서리 확인'
                    if row.get('source_r1_outward_view_only'):
                        info['plan']='R0 파지 유지 · 열린 R1 차체를 왼쪽 앞 바깥으로 이동 · 천과 간격 확보'
                    if row.get('source_r1_forward_line'):
                        info['plan']='R0 파지 유지 · 열린 R1 차체를 착용자 정면과 평행하게 직진 · 피드백까지 계속'
                    elif row.get('source_r1_clockwise_yaw'):
                        info['plan']=('R0 파지와 R1 팔 길이·열린 집게 유지 · R1 차체를 제자리에서 천천히 시계 방향 회전 · 피드백까지 진행'
                                      if row.get('source_r1_slow_clockwise_yaw') else
                                      'R0 파지 유지 · 열린 R1 차체를 제자리에서 시계 방향 회전 · 피드백까지 계속')
                    elif row.get('source_r1_gripper_forward'):
                        info['plan']='R0 파지 유지 · 열린 R1 그리퍼가 향하는 방향으로 차체 직진 · 피드백까지 계속'
                    elif row.get('source_r1_outward_until_feedback'):
                        info['plan']+=' · 피드백까지 계속'
                elif row.get('source_guidance_phase')==branches.FIXED_BASE_REAR_ARM_PHASE:
                    motion='두 베이스를 고정하고 R0 팔로 천을 등 뒤쪽에 유도'
                    info['plan']=f'누적 {offset}전이에서 재개 · {motion}' if offset else motion
                elif row.get('source_guidance_phase')==branches.BASE_YAW_REAR_PHASE:
                    info['plan']='R0 차체 제자리 회전 · 기존 파지를 유지하며 팔과 집게를 착용자 등 뒤쪽으로 이동'
                elif offset:
                    info['plan']=f'누적 {offset}전이의 저장 자세에서 이어서 진행 · 같은 천 파지 유지'
                elif row.get('source_guidance_phase')==branches.REAR_ORBIT_PHASE:
                    info['plan']='같은 천 파지를 유지하며 의자 바깥을 따라 시계 방향으로 착용자 등 뒤로 이동'
                if row.get('source_orbit_until_feedback'):
                    info['plan']='R0 시계 방향 후방 이동 · 목둘레를 정수리 너머로 안내 · 피드백까지 진행'
                elif row.get('source_forward_slacken'):
                    info['plan']='R0 바닥 몸체를 팔 방향으로 짧게 전진 · 같은 파지 유지 · 40전이마다 독립 판독'
                    report=read(folder/'report.json')
                    for key in ('continued_r0_forward_mm','continued_r0_pad_forward_mm'):
                        if type(report.get(key)) in (int,float):
                            info[key]=report[key]
                elif row.get('source_straight_rear'):
                    info['plan']='R0 직선 후방 이동 · 머리 뒤쪽 축과 평행 · 목둘레를 정수리 너머로 안내'
                elif row.get('source_continuous_r0_retract'):
                    info['plan']='R0 팔 짧은 후퇴 · 40전이마다 독립 판독 · 피드백 대기'
                    retraction=read(folder/'report.json').get('continued_r0_retraction_mm')
                    if type(retraction) in (int,float):
                        info['continued_r0_retraction_mm']=retraction
                elif row.get('source_continuous_r0_lower'):
                    info['plan']='R0 짧은 하강 · 40전이마다 독립 판독 · 피드백 대기'
                    descent=read(folder/'report.json').get('continued_r0_descent_mm')
                    if type(descent) in (int,float):
                        info['continued_r0_descent_mm']=descent
                elif row.get('source_initial_r0_lower'):
                    info['plan']='같은 파지로 R0 높이를 소폭 낮추고 정착 확인 · '+info['plan']
            if state.get('neck_dressing_phase'):
                info['neck_dressing_phase']=state['neck_dressing_phase']
        if prefix and not (folder / 'frames/000000.jpg').is_file():
            info.update(activity=f"원본 행동 재생 {prefix_step}/{row['source_checkpoint_step']}", status=row['status'])
            if frame and row['status'] in ('running', 'starting'):
                info['status'] = 'running'
        notice = continuation_notice(folder, state)
        if notice:
            info['reason'] = notice
        if row['status'] == 'waiting_peer' and (state.get('closure_reason') or '').startswith(
                ('r1_clockwise_yaw_', 'r1_gripper_forward_', 'r1_vertical_yellow_grasp_', 'r1_continuous_arm_extension_',
                 'r1_clockwise_front_orbit_', 'r1_gripper_axis_backaway_', 'r1_forward_then_clockwise_yaw_',
                 'r1_gripper_view_left_', 'r1_gripper_view_right_', 'r1_wearer_right_', 'r1_face_wearer_',
                 'r1_held_extension_', 'r1_held_lift_', 'r1_gripper_axis_forward_while_holding_',
                 'r1_release_retract_face_', 'r1_frontal_face_', 'r1_close_approach_', 'r0_clockwise_rear_held_', 'r0_retract_held_',
                 'r0_back_lift_held_', 'r0_rear_head_lift_back_', 'r0_orbit_lower_', 'r1_open_withdraw_', 'r1_front_grasp_ccw_',
                 'r1_lower_then_yaw_', 'r1_forward_operator_', 'r1_counterclockwise_operator_', 'shared_forward_held_',
                 'r0_back_r1_forward_', 'r1_release_r0_back_', 'r0_backward_lower_', 'r0_lower_only_', 'r0_slow_forward_',
                 'r0_local_backward_',
                 'r0_rear_r1_yaw_held_', 'r0_rear_r1_lower_held_', 'r0_rear_r1_forward_held_')):
            reached = ('r1_vertical_yellow_grasp_verified', 'r1_clockwise_front_orbit_front_reached',
                       'r1_face_wearer_alignment_reached','r1_release_retract_face_alignment_reached',
                       'r1_frontal_face_alignment_reached')
            info['status'] = 'goal_reached' if state['closure_reason'] in reached else 'closed'
    return public_branch_row(info)


def continuation_notice(folder, state):
    reason = state.get('closure_reason')
    if isinstance(reason, str) and reason.startswith('r1_clockwise_yaw_'):
        return state.get('closure_evidence') or 'R1 시계 방향 회전 중단 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_clockwise_front_orbit_'):
        return state.get('closure_evidence') or 'R1 시계 방향 원호 이동 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_gripper_axis_backaway_'):
        return state.get('closure_evidence') or 'R1 집게 축 방향 직선 후진 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_gripper_axis_forward_while_holding_'):
        return state.get('closure_evidence') or 'R1 집게 방향 직선 전진 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_release_retract_face_'):
        return state.get('closure_evidence') or 'R1 얼굴 방향 정렬 시연 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_frontal_face_'):
        return state.get('closure_evidence') or 'R1 착용자 정면선 정렬 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_close_approach_'):
        return state.get('closure_evidence') or 'R1 착용자 방향 전진 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r0_clockwise_rear_held_'):
        return state.get('closure_evidence') or 'R0 착용자 뒤쪽 원호 이동 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r0_retract_held_'):
        return state.get('closure_evidence') or 'R0 팔 수축 동작 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r0_back_lift_held_'):
        return state.get('closure_evidence') or 'R0 팔 상승과 베이스 후진 동작 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r0_rear_head_lift_back_'):
        return state.get('closure_evidence') or 'R0 뒤통수 방향 정렬과 후진 동작 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r0_orbit_lower_'):
        return state.get('closure_evidence') or 'R0 시계 방향 원호 이동과 팔 하강 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_open_withdraw_'):
        return state.get('closure_evidence') or 'R1 그리퍼 축 후진 동작 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_front_grasp_ccw_'):
        return state.get('closure_evidence') or 'R1 옷감 파지와 반시계 방향 손목 회전 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_lower_then_yaw_'):
        return state.get('closure_evidence') or 'R1 팔 하강과 시계 방향 베이스 회전 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_forward_operator_'):
        return state.get('closure_evidence') or 'R1 베이스 전진 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_counterclockwise_operator_'):
        return state.get('closure_evidence') or 'R1 그리퍼 파지와 반시계 방향 베이스 회전 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('shared_forward_held_'):
        return state.get('closure_evidence') or 'R0와 R1 동시 전진 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r0_back_r1_forward_'):
        return state.get('closure_evidence') or 'R0 후진과 R1 전진 동시 동작 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_release_r0_back_'):
        return state.get('closure_evidence') or 'R1 파지 해제와 R0 베이스 후진 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r0_backward_lower_'):
        return state.get('closure_evidence') or 'R0 베이스 후진과 팔 하강 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r0_lower_only_'):
        return state.get('closure_evidence') or 'R0 팔 하강 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r0_slow_forward_'):
        return state.get('closure_evidence') or 'R0 베이스 저속 전진 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r0_local_backward_'):
        return state.get('closure_evidence') or 'R0 베이스 후진 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith(('r0_rear_r1_yaw_held_', 'r0_rear_r1_lower_held_', 'r0_rear_r1_forward_held_')):
        return state.get('closure_evidence') or 'R0와 R1 동시 착의 동작 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_forward_then_clockwise_yaw_'):
        return state.get('closure_evidence') or 'R1 짧은 전진과 시계 방향 회전 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_gripper_view_left_then_clockwise_yaw_'):
        return state.get('closure_evidence') or 'R1 짧은 왼쪽 이동과 시계 방향 회전 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_gripper_view_left_'):
        return state.get('closure_evidence') or 'R1 관찰자 기준 왼쪽 직선 이동 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_gripper_view_right_'):
        return state.get('closure_evidence') or 'R1 관찰자 기준 오른쪽 직선 이동 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_wearer_right_'):
        return state.get('closure_evidence') or 'R1 착용자 오른쪽 직선 이동 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_face_wearer_'):
        return state.get('closure_evidence') or 'R1 집게 방향 정렬 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_held_extension_'):
        return state.get('closure_evidence') or 'R1 팔 연장 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_held_lift_'):
        return state.get('closure_evidence') or 'R1 팔 높이 상승 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_gripper_forward_'):
        return state.get('closure_evidence') or 'R1 그리퍼 방향 이동 중단 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_vertical_yellow_grasp_'):
        return state.get('closure_evidence') or 'R1 노란 V넥 파지 시도 종료 · 종료 자세 기록'
    if isinstance(reason, str) and reason.startswith('r1_continuous_arm_extension_'):
        return state.get('closure_evidence') or 'R1 팔 전진 시연 종료 · 종료 자세 기록'
    if reason=='operator_transition_limit':
        return '시연 최대 전이 수 도달 · 정착 자세에서 시연 종료'
    if reason in ('gripper_alignment_no_safe_path', 'gripper_alignment_declined',
                  'gripper_alignment_support_unconfirmed', 'mechanical_limit_no_alternative',
                  'independent_no_safe_path','restore_no_confirmed_direction'):
        return '다음 동작 확정 불가 · 이동 방향 또는 천 지지를 확인하지 못해 종료 · 피드백 대기'
    if state.get('activity') == 'replanning_on_same_frame':
        return '다음 동작 확정 불가 · 새 움직임 없이 현재 화면에서 재검토 중'
    if state.get('activity') in ('waiting_plan_review', 'plan_reassessment') and state.get('plan_hold'):
        if state.get('r0_crown_lead') and state['activity']=='waiting_plan_review':
            return '다음 동작 확인 대기 · 현재 시연을 열어 둔 채 사용자 피드백 대기'
        return '다음 동작 확인 대기 · 현재 자세에서 별도 판독 중'
    if state.get('status') == 'error':
        error = read(folder / 'report.json').get('error') or ''
        if 'inference timed out' in error:
            return '모델 응답 시간 초과 · 다음 동작 보류 · 피드백 대기'
    return None


def project(row):
    if row.get('start_mode') == 'checkpoint':
        return project_continuation(row)
    trace = OUT / 'operator-traces' / row['run_id']
    attempt = read(trace / 'attempt.json')
    progress = attempt.get('atlas_progress', {})
    review = published(row)
    step = attempt.get('simulation_steps', 0)
    frames = trace / 'segment-frames'
    # A single action contains at most 20 new observations; the client commits the step after its ACK.
    latest = next((n for n in range(step + 20, step - 1, -1) if (frames / f'{n:06d}.jpg').is_file()), None)
    if latest is not None:
        frame, fv = media(frames / f'{latest:06d}.jpg', LIVE / (row['lane'] + '.jpg'), f"{row['run_id']}-{latest}")
    else:
        frame, fv = None, None
    clip, cv = None, None
    if review and review['end_step'] > review['start_step']:
        sid = review['segment_id']
        clip, cv = media(OUT / 'segment-review/media' / row['run_id'] / (sid + '.mp4'),
                         LIVE / (row['lane'] + '.mp4'), f"{row['run_id']}-{sid}")
    info = dict(row, step=step, stage=progress.get('milestone'), status=row['status'],
                plan=row.get('recipe_summary') or PLANS[row['method']][0],
                next_plan=progress.get('next_plan') or row.get('recipe_summary') or PLANS[row['method']][0],
                stop_conditions=STOP if row['goal'] == 'elbows' else FULL_STOP,
                diagnostic=attempt.get('atlas_diagnostic'), recovery=progress.get('recovery'), verified_stage=progress.get('best_milestone'),
                decisions_without_advance=progress.get('decisions_without_advance'),
                reviewer_calls=attempt.get('reviewer_calls', 0), reviewer_wall_s=attempt.get('reviewer_wall_s', 0),
                observation=progress.get('analysis', review.get('analysis')), evidence=progress.get('evidence'),
                covered=progress.get('covered', []), labels=progress.get('labels', []), score=review.get('score_after'),
                actor_calls=attempt.get('actor_calls_attempted', 0), last_actor_wall_s=attempt.get('last_actor_wall_s'),
                last_dispatch_wall_s=attempt.get('last_dispatch_wall_s'), last_progress_at=attempt.get('last_progress_at'),
                frame=frame, frame_version=fv, clip=clip, clip_version=cv)
    if row['status'] in ('starting','running') and attempt:
        info.update(status='running' if latest is not None else 'starting',
                    activity=attempt.get('activity'), updated_at=stamp())
    if progress and row.get('last_report_step') != progress['step']:
        mode = failure_mode(progress['milestone'], progress['labels'], progress['covered'])
        row['repeated_failures'] = (row.get('repeated_failures', 0)+1 if mode and mode == row.get('failure_mode')
                                    else int(bool(mode)))
        row['failure_mode'] = mode
        row.setdefault('history', []).append(dict(step=progress['step'], text=progress['analysis']))
        row['history'] = row['history'][-5:]
        row['last_report_step'] = progress['step']
    info.update(history=row.get('history', []), failure_mode=row.get('failure_mode'),
                repeated_failures=row.get('repeated_failures', 0))
    info.pop('skill_prompt', None)
    info.pop('wrist_prompt', None)
    info.pop('recipe_prompt', None)
    if row.get('experiment'):
        info.update(first_transport=attempt.get('atlas_first_transport'), transport_endpoint=attempt.get('atlas_transport_endpoint'),
                    wrist_diagnostic=attempt.get('atlas_wrist_diagnostic'), seated_wrists=attempt.get('atlas_seated_wrists', []),
                    presentation_attempts=attempt.get('atlas_presentation_attempts', []),
                    bilateral_presentation=attempt.get('atlas_bilateral_presentation'),
                    gate_metrics=attempt.get('atlas_gate_metrics', {}))
    if row.get('method_version') in ('bounded-recovery-v3', VERSION):
        info.update(failure_mode=progress.get('failure_mode'),
                    repeated_failures=progress.get('repeated_failures', 0))
    return info


def closeout(row, info):
    if row.get('start_mode') == 'checkpoint':
        folder = OUT / 'atlas-continuations' / row['run_id']
        report = read(folder / 'report.json')
        state = read(folder / 'state.json')
        qc = read(folder / 'rollout/validation.json')
        steps = state.get('step', 0)
        complete = (steps > 0 and report.get('capture_qc') is True and qc.get('quality_passed') is True
                    and steps == qc.get('total_transitions') == qc.get('validated_transitions'))
        reason = state.get('reason') if state.get('status') == 'closed' else 'technical_interruption'
        observed_start_only = (steps == 0 and state.get('physical_started') is True
                               and reason in ('uncertain', 'lost') and (folder / 'frames/000000.jpg').is_file()
                               and report.get('finished_utc') and state.get('run_id') == row['run_id'])
        if reason == 'stopped_by_window' or row.get('drain_requested'):
            reason = 'planned_shutdown'
        elif (steps == 0 and state.get('physical_started') and not report.get('last_review')
              and reason in ('budget_exhausted','policy_no_motion') and report.get('decision_count', 0) > 0):
            reason = 'policy_no_motion'
        elif not complete and not observed_start_only and reason != 'technical_interruption':
            reason = 'validation_failed'
        row.update(status='closed', reason=reason or 'technical_interruption', step=steps,
                   updated_at=report.get('finished_utc') or stamp(), qc=complete, start_only_observation=bool(observed_start_only),
                   physical_started=bool(state.get('physical_started')),
                   evaluation_valid=False, fresh_evaluation=False, score=None,
                   diagnostic=state.get('diagnostic'), verified_stage=state.get('verified_stage'),
                   verified_landmarks={}, source_transitions=[0, steps])
        if row.get('branch_round'):
            row.update(branch_review_fields(state))
            row['target_gate'] = state.get('target_gate') or row.get('target_gate')
            if (steps==0 and row.get('selection_basis') and row.get('demo') in (49,50)):
                if (observed_start_only and report.get('source_restore_rejected') is True
                        and report.get('source_identity_sha256')==row.get('source_identity_sha256')
                        and (report.get('source_check') or {}).get('verdict')=='uncertain'):
                    row['source_restore_rejected']=True
                elif groups.technical_only(row):
                    # Only a reproducible source-file failure changes donor after a startup incident.
                    from participant.ops.atlas_branch_source import read_source
                    path=OUT/row['branch_source']
                    try:
                        read_source(path)
                        if sha256(path)!=row['source_identity_sha256']:
                            raise ValueError('Selected donor descriptor changed after assignment')
                    except (OSError,KeyError,TypeError,ValueError):
                        row['source_restore_rejected']=True
        if row.get('branch_round') and complete:
            expected = f"atlas-continuations/{row['run_id']}/end-source.json"
            verified = report.get('verified_end_source') or state.get('verified_end_source')
            if verified and (OUT / verified) == OUT / expected and (OUT / expected).is_file():
                row['verified_end_source'] = expected
        return
    capture = OUT / 'collections' / row['run_id']
    report = read(capture / 'validation.json')
    if not report and (capture / 'capture.json').is_file():
        with (ATLAS / 'runs' / row['run_id'] / 'validation.log').open('a') as log:
            subprocess.run([str(PYTHON), '-m', 'participant.collection.validate_capture', str(capture),
                            '--output', str(capture / 'validation.json')], cwd=ROOT, stdout=log,
                           stderr=subprocess.STDOUT, env=dict(os.environ, PYTHONPATH='.:src/PhyRC_Sim'))
        report = read(capture / 'validation.json')
    attempt = read(OUT / 'operator-traces' / row['run_id'] / 'attempt.json')
    reason = attempt.get('autonomous_control', {}).get('close_reason', 'technical_interruption')
    evaluated = (report.get('episodes') or [{}])[0].get('evaluation', {})
    reset = read(capture / 'run_metadata.json').get('collection_start', {})
    if reason == 'human_finish':
        if row.get('drain_requested'):
            reason = 'planned_shutdown'
        elif row.get('last_guidance', {}).get('at_horizon'):
            reason = 'hard_horizon'
    n = report.get('validated_transitions')
    raw = read(capture / 'capture.json')
    clean = bool(attempt.get('activity') == 'closed' and attempt.get('finished') and
                 attempt.get('simulator_returncode') == 0 and raw.get('complete') is True and n and
                 n == report.get('total_transitions') == raw.get('steps') == attempt.get('simulation_steps'))
    if reason == 'full_score' and (evaluated.get('raw_points') != 50 or
                                   (row.get('experiment') and evaluated.get('dressing_success') is not True)):
        reason = 'score_verification_failed'
    if reason in PROGRESS_ENDS and (not clean or not report.get('quality_passed') or not evaluated.get('valid')):
        reason = 'validation_failed'
    row.update(status='closed', updated_at=stamp(), reason=reason, qc=bool(clean and report.get('quality_passed')),
               physical_started=(info['step'] > 0 or
                                 (OUT / 'operator-traces' / row['run_id'] / 'segment-frames/000000.jpg').is_file()),
               dressing_success=evaluated.get('dressing_success'),
               evaluation_valid=evaluated.get('valid'), reset_verified=reset.get('verified_after_reset') is True,
               actual_seed=reset.get('episode_seed'), score=evaluated.get('raw_points'),
               step=info['step'], observation=info.get('observation'), stage=info.get('stage'),
               verified_stage=info.get('verified_stage'), diagnostic=info.get('diagnostic'), recovery=info.get('recovery'),
               reviewer_calls=info.get('reviewer_calls'), reviewer_wall_s=info.get('reviewer_wall_s'),
               actor_calls=info.get('actor_calls'), actor_wall_s=attempt.get('actor_call_wall_s'),
               actor_reported_sites=info.get('covered'), source_transitions=[0, info['step']],
               verdict_counts=attempt.get('atlas_verdicts', {}), verified_landmarks=attempt.get('atlas_verified_landmarks', {}),
               user_interventions=attempt.get('autonomous_control', {}).get('intervention_count'))
    if row.get('experiment'):
        from participant.collection.atlas_skills import read_events
        events = read_events(OUT / 'operator-traces' / row['run_id'] / 'decisions.jsonl')
        trials = [dict(skill_id=e['skill_id'], gate=e.get('gate'), verdict=e.get('verdict'),
                       motion_qualified=e.get('motion_qualified'), settled_step=e.get('settled_step'))
                  for e in events if e.get('type') == 'atlas_probe' and e.get('skill_id') in row['skill_cards']]
        gates = {}
        for event in events:
            if event.get('type') == 'atlas_probe':
                gate = event.get('gate')
                gates[gate] = gates.get(gate, 0) + 1
        score_index = read(OUT / 'operator-traces' / row['run_id'] / 'score_segments.json')
        awards = [dict(step=a['transition_boundary_step'], before=a['raw_points_before'], after=a['raw_points_after'],
                       changes=a.get('changes', []))
                  for a in score_index.get('award_batches', []) if score_index.get('evaluation_valid')]
        official = read(capture / 'evaluation_summary.json').get('report', {})
        breakdown = official.get('result', {}).get('breakdown') if official.get('valid') else None
        row.update(first_transport=attempt.get('atlas_first_transport'), transport_endpoint=attempt.get('atlas_transport_endpoint'),
                   score_awards=awards, score_breakdown=breakdown,
                   presentation_attempts=attempt.get('atlas_presentation_attempts', []),
                   bilateral_presentation=attempt.get('atlas_bilateral_presentation'), wrist_diagnostic=attempt.get('atlas_wrist_diagnostic'), seated_wrists=attempt.get('atlas_seated_wrists', []),
                   gate_metrics=attempt.get('atlas_gate_metrics', {}), gate_attempts=gates,
                   factor_actions=[e for e in events if e.get('type') == 'atlas_factor_action'], skill_trials=trials)


def successor(row, history):
    if row.get('start_mode') == 'checkpoint':
        physical_stop = ((row.get('qc') or row.get('start_only_observation'))
                         and row['reason'] in ('retained', 'lost', 'uncertain', 'budget_exhausted'))
        new = fresh('right', row['demo'] + 2 if physical_stop else row['demo'], 9, 'next_gate',
                    1 if physical_stop else row['attempt'] + 1)
        groups.assign_identity(new)
        new.update(parent_run_id=row['run_id'], parent_step_range=[0, row.get('step', 0)])
        if not physical_stop and row['reason'] != 'policy_no_motion':
            for field in ('source_report', 'source_run', 'source_gate', 'source_checkpoint_step',
                          'source_slot_sha256', 'target_gate', 'continuation_method', 'source_continuation_run',
                          'source_request_id', 'original_checkpoint_step', 'neutral_conditioning_steps'):
                if field in row:
                    new[field] = row[field]
            errors = [r for r in history if r['demo'] == row['demo'] and r['reason'] not in ('planned_shutdown',)]
            if row['reason'] != 'planned_shutdown' and len(errors) >= 2:
                new.update(status='technical_hold', reason=row['reason'])
        return new
    technical = row['reason'] not in PROGRESS_ENDS
    planned = row['reason'] == 'planned_shutdown'
    method = row['method'] if technical or row.get('experiment') else decision(history, row)
    new = fresh(row['lane'], row['demo'] if technical else row['demo'] + 2,
                method, phase(history), row['attempt'] + 1 if technical else 1)
    new.update(parent_run_id=row['run_id'], parent_step_range=[0, row.get('step', 0)])
    if technical:
        # Preserve the original experiment, including its reset, on an execution retry.
        for key in ('seed', 'technique_reference_run', 'correction', 'feedback', 'experiment', 'skill_cards', 'skill_prompt', 'wrist_prompt', 'goal',
                    'recipe_prompt', 'recipe_summary'):
            if key in row:
                new[key] = row[key]
    elif new['method'] in (DIRECT_TRANSPORT, OPEN_THEN_TRANSPORT):
        new['technique_reference_run'] = REFERENCE
        last = row.get('diagnostic') or {}
        gate = (row.get('recovery') or {}).get('gate') or last.get('gate') or 'unexpected'
        if last.get('verdict') == 'uncertain':
            correction = 'Before retrying the blocked relation, move the free head or wrist to an oblique view that separates the contact and fixed reference.'
        elif last.get('verdict') == 'lost':
            correction = 'Protect the other support and select an accessible new edge segment before retesting the failed relation.'
        elif 'wrist' in gate:
            correction = 'Trace the same fingers and real cuff from two views; angle the free side to reveal the passage while retaining the supported arm.'
        else:
            correction = 'Build on the last independently retained relation, then separate the two lips with slack and use a bounded transport or wrist-entry test.'
        new['correction'] = correction
    errors = [r for r in history if r['demo'] == row['demo']
              and r['reason'] not in (PROGRESS_ENDS | {'planned_shutdown'})]
    if technical and not planned and len(errors) >= 2:
        new.update(status='technical_hold', reason=row['reason'])
    return new


def sync_media(history, workers):
    # One low-priority ffmpeg job at a time; collection and the other lane continue.
    for rid, process in list(workers.items()):
        if process.poll() is not None:
            if process.returncode:
                next(r for r in history if r['run_id'] == rid)['media_error'] = '전체 영상 변환 실패'
            del workers[rid]
    for row in history:
        rid = row['run_id']
        if not row.get('qc'):
            continue
        for ext, key in (('mp4', 'video'), ('gif', 'gif')):
            relative = f'runs/{rid}.{ext}'
            if (LIVE / relative).is_file():
                row[key] = relative
            elif key in row:
                row.pop(key)
                row.pop('media_error', None)
        if not workers and not row.get('gif') and not row.get('media_error'):
            with (ATLAS / 'runs' / rid / 'media.log').open('a') as log:
                workers[rid] = subprocess.Popen([str(PYTHON), str(ROOT / 'participant/ops/atlas_media.py'), rid],
                                                cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)


def drain_run(row):
    if row.get('start_mode') == 'checkpoint':
        # The continuation worker checks the shared drain/window before each physics request.
        row['drain_requested'] = True
        return
    journal = OUT / 'segment-review'
    if not (journal / 'journal.sqlite3').is_file():
        return
    rid = row['run_id']
    try:
        state = control_state(journal, rid)
        if state == 'running':
            request_intervention(journal, {'run_id': rid, 'id': 'scheduled-shutdown'})
        elif state == 'held':
            held = get_segment(journal, rid)
            if held and not held.get('claimed_feedback_id'):
                submit_feedback(journal, {'run_id': rid, 'segment_id': held['segment_id'],
                                         'id': 'scheduled-shutdown', 'action': 'finish', 'text': ''})
        row['drain_requested'] = True
    except Conflict:
        pass  # A concurrently completed boundary already owns this request.


def migrate_pair(data):
    """Replace only the two unlaunched shutdown retries after a deliberate plan rollover."""
    rows = data['lanes']
    if data.get('plan_migration') == 'paired-probe-v2':
        return
    if [(r['lane'], r['demo'], r['status']) for r in rows] != [
            ('left', 1, 'queued'), ('right', 2, 'queued')]:
        raise ValueError('expected drained, queued Atlas 1/2 retries')
    next_rows = []
    for index, row in enumerate(rows):
        prior = next((r for r in reversed(data['completed']) if r['demo'] == row['demo'] and
                      r['lane'] == row['lane']), None)
        if not prior or prior['reason'] != 'planned_shutdown' or not prior.get('qc'):
            raise ValueError('missing validated planned shutdown of previous run')
        new = fresh(row['lane'], row['demo'] + 2, 3 + index, 'elbows')
        new['parent_run_id'] = prior['run_id']
        new['parent_step_range'] = [0, prior['step']]
        next_rows.append(new)
    data.update(lanes=next_rows, plan_migration='paired-probe-v2')


def activate_recovery(data):
    """Release only routine feedback waits; keep attempts, lineage and technical holds."""
    if data.get('recovery_version') == VERSION:
        return
    for row in data['lanes']:
        if row['status'] != 'feedback_requested':
            continue
        row.update(status='queued', reason=None, method_version=VERSION, updated_at=stamp(),
                   method=DIRECT_TRANSPORT if row['lane'] == 'left' else OPEN_THEN_TRANSPORT,
                   technique_reference_run=REFERENCE)
        if row['demo'] in (9, 10):
            row['seed'] = 240
    data['recovery_version'] = VERSION


def deliver_guidance(row, data):
    """Retry a queued operator message at a safe boundary of its addressed run."""
    side = row['lane']
    paths = sorted(ATLAS.glob(side + '-feedback-*.json'))
    legacy = ATLAS / (side + '-feedback.json')
    if legacy.exists():
        paths.insert(0, legacy)
    if not paths:
        return
    path = paths[0]
    message = read(path)
    rid = row['run_id']
    if message.get('run_id', rid) != rid:
        # A late message only applies to the addressed run.
        path.unlink(missing_ok=True)
        return
    direction = message['direction']
    if row['status'] in ('queued', 'technical_hold', 'feedback_requested', 'waiting_peer', 'waiting_source', 'goal_reached'):
        row.update(status='queued', feedback=direction, reason=None)
        write(LEDGER, data)
        path.unlink(missing_ok=True)
        return
    if row['status'] not in ('starting', 'running'):
        return
    journal = OUT / 'segment-review'
    if not (journal / 'journal.sqlite3').exists():
        return
    key = message.get('id', 'legacy-direction')
    segment = message.get('segment')
    try:
        if not segment:
            state = control_state(journal, rid)
            if state == 'running':
                request_intervention(journal, {'run_id': rid, 'id': key})
            elif state == 'held':
                held = get_segment(journal, rid)
                if held and not held.get('claimed_feedback_id'):
                    segment = held['segment_id']
                    message['segment'] = segment
                    write(path, message)
            if not segment:
                return
        held = get_segment(journal, rid, segment)
        # The run reached its administrative limit during delivery. Finish the held boundary.
        final = held.get('hold_reason') == 'hard_horizon'
        submit_feedback(journal, {'run_id': rid, 'segment_id': segment, 'id': key,
                                 'action': 'finish' if final else 'revise', 'text': '' if final else direction})
        row['last_guidance'] = {'segment': segment, 'direction': direction, 'at_horizon': final}
        write(LEDGER, data)
        path.unlink(missing_ok=True)
    except Conflict:
        # Another controller may have consumed the boundary. Never retarget a claimed message.
        if segment and get_segment(journal, rid, segment).get('claimed_feedback_id'):
            path.unlink(missing_ok=True)


def refresh_skills(data):
    from participant.collection.atlas_skills import refresh_registry
    rows = [r for r in data['completed'] + data['lanes']
            if r.get('start_mode') != 'checkpoint' and (r.get('experiment') or {}).get('role') != 'heldout']
    # During closeout the lane still refers to the same run. Prefer the completed record.
    unique = {}
    for row in rows:
        unique.setdefault(row['run_id'], row)
    return refresh_registry(OUT, list(unique.values()))


def skill_context(data):
    from participant.collection.atlas_skills import actor_skill_prompt, select_skills
    registry = refresh_skills(data)
    ids = select_skills(registry)
    return ids, actor_skill_prompt(registry, ids)


def prepare_queued(data, row):
    if data.get('group_protocol') == groups.PAIRED_PROTOCOL:
        if not row.get('branch_round') or not row.get('branch_source'):
            raise ValueError('Paired lane lacks a frozen source')
        if not row.get('target_gate'):
            stages = (*MILESTONES, 'full_dressing_visual')
            row['target_gate'] = stages[stages.index(row['source_gate']) + 1]
        return
    if data.get('group_protocol') == groups.PROTOCOL:
        groups.assign_identity(row)
        if row['start_mode'] == 'checkpoint':
            row.update(goal='next_gate', seed=None, fresh_evaluation=False)
            return
        if row['lane'] == 'left' and row['demo'] >= 27 and not row.get('experiment') and row['status'] == 'queued':
            # The right lane now studies restored states. Collect fresh runs without inventing a matched arm.
            study = experiment.experiment_state(data)
            recipe, variation = recipes.fresh_variation(study, data['completed'], row['goal'])
            label = recipes.HYPOTHESES[variation][1] if variation else '채택한 동작'
            ids, prompt = skill_context(data)
            wrist_prompt = (study['common_protocol']['prompt'] +
                            ' When both sides are accessible, try the mannequin left sleeve first and retain it '
                            'while positioning the right. Capture a verified seated wrist for segment practice.')
            row.update(method=9, skill_cards=ids, skill_prompt=prompt, wrist_prompt=wrist_prompt,
                       recipe_summary='새 테이블 · ' + label,
                       recipe_prompt=recipes.recipe_prompt(recipe, row['goal']),
                       seed=10000 + ((row['demo'] - 1) // 2) * 4096,
                       experiment=dict(protocol=experiment.VERSION, role='collection', arm='baseline',
                                       first_transport_max_steps=recipe['transport_limit'], recipe_id=recipe['id'],
                                       fresh_variation=variation,
                                       wrist_policy=study['common_protocol']['id']))
            if recipe.get('presentation_recovery'):
                row['experiment']['presentation_recovery'] = True
            return
    # Reserve a plan before publishing a queued successor. An existing run specification
    # may belong to an uncommitted live process and must be adopted under its original plan.
    if (row['status'] == 'queued' and not row.get('experiment') and
            not (ATLAS / 'runs' / row['run_id']).is_dir() and not DRAIN.exists()):
        experiment.assign(data, row, lambda: skill_context(data), get_analyst=lambda: read_analyst(data))


def continuation_ready(row, history=()):
    if row.get('branch_source'):
        return time.time() >= row.get('retry_after', 0)
    if row.get('start_mode') != 'checkpoint' or row.get('source_report'):
        return True
    if row.get('next_selection_at', 0) > time.time():
        return False
    from participant.ops import atlas_continuation as continuation
    request = read(ATLAS / 'checkpoint-request.json')
    if request and any(r.get('source_request_id') == request.get('id') for r in history):
        request = {}
    selected = continuation.select_start(preferred=request) if request else continuation.select_start()
    if not selected:
        row.update(reason='손 앞 운반·왼손목 정착 또는 그 이후의 검증된 자세와 다음 진입 방법 대기',
                   next_selection_at=time.time() + 30)
        return False
    path, method = selected
    parent = read(path)
    row.update(source_report=path.relative_to(OUT).as_posix(), continuation_method=method, reason=None,
               source_slot_sha256=parent['slot_sha256'], source_run=parent['source_run'],
               source_checkpoint_step=parent['checkpoint_step'], source_gate=parent['gate'],
               target_gate=continuation.target_for(parent['gate']))
    if parent['gate'] != 'carried_to_hands':
        row['required_seated_side'] = 'left_wrist'
    if request and (parent['source_run'],parent.get('settled_step'),parent['gate']) == (
            request['source_run'],request['original_step'],request['gate']):
        row['source_request_id'] = request['id']
    if parent.get('conditioning'):
        row['original_checkpoint_step'] = parent['settled_step']
        row['neutral_conditioning_steps'] = len(parent['conditioning']) * continuation.practice.SETTLE_BLOCK
    training = Path(parent.get('parent_training_report', ''))
    if training.parts[:1] == ('atlas-continuations',) and len(training.parts) == 3:
        row['source_continuation_run'] = training.parts[1]
    row.pop('next_selection_at', None)
    return True


def read_analyst(data):
    report = read(ATLAS / 'analyst.json')
    if not report:
        return None
    from participant.collection.atlas_analyst import validated_report
    return report if validated_report(OUT, report, data) else None


def poll_analyst(data, process):
    study = data.get('skill_experiment')
    if not study or (process and process.poll() is None):
        return process
    proposals = study.setdefault('analyst_requests', {})
    for block in sorted(map(int, study['blocks']), reverse=True):
        key = str(block)
        pairs = [p for p in study['pairs'].values() if p['block'] == block and p['role'] == 'development']
        if len(pairs) != 2 or any(p.get('comparison', {}).get('status') != 'matched' for p in pairs):
            continue
        if str(block + 1) in study['blocks']:
            continue
        request = proposals.get(key, {})
        if request:
            archive = ATLAS / 'analyst' / f'block-{block:04d}.json'
            if archive.is_file():
                if request.get('status') == 'requested':
                    result = read(archive)
                    request.update(status=result.get('status'), origin=result.get('origin'))
                continue
            try:
                argv = Path(f"/proc/{request['pid']}/cmdline").read_bytes().split(b'\x00')
            except (FileNotFoundError, ProcessLookupError):
                argv = []
            if b'participant.collection.atlas_analyst' in argv:
                continue
            if request.get('attempts', 1) >= 2:
                request['status'] = 'failed_use_deterministic_selection'
                continue
        log_path = ATLAS / 'analyst.log'
        with log_path.open('a') as log:
            process = subprocess.Popen([str(PYTHON), '-m', 'participant.collection.atlas_analyst',
                                        '--output', str(OUT), '--basis-block', key], cwd=ROOT,
                                       stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                       start_new_session=True)
        proposals[key] = dict(requested_at=stamp(), pid=process.pid, attempts=request.get('attempts', 0) + 1,
                              status='requested')
        break
    return process


_skill_stats = (None, {})


def skill_counts():
    global _skill_stats
    path = ATLAS / 'skills.json'
    if not path.exists():
        return {}
    stat = path.stat()
    version = (stat.st_ino, stat.st_mtime_ns)
    if _skill_stats[0] != version:
        registry = read(path)
        cards = list(registry.get('cards', {}).values())
        detailed = registry.get('schema') == 'atlas-public-skill-memory-v2'
        seeds = {s for card in cards for s in card['distinct_reuse_seeds']}
        novel = {s for card in cards for s in card.get('distinct_cross_seed_reuse_seeds', [])}
        _skill_stats = version, dict(cards=len(cards), bootstrap=sum(c['bootstrap'] for c in cards),
                                     minted=sum(not c['bootstrap'] for c in cards),
                                     named_trials=sum(c.get('claimed_reuses', c['reuses']) for c in cards),
                                     matched_trials=sum(c['reuses'] for c in cards) if detailed else None,
                                     unmatched_claims=sum(c['unmatched_claims'] for c in cards) if detailed else None,
                                     unqualified_claims=sum(c['unqualified_claims'] for c in cards) if detailed else None,
                                     lost_trials=sum(c['lost'] for c in cards) if detailed else None,
                                     uncertain_trials=sum(c['uncertain'] for c in cards) if detailed else None,
                                     retained_reuses=sum(c['retained'] for c in cards),
                                     reproduced_cards=sum(c['retained'] > 0 for c in cards),
                                     distinct_reuse_seeds=sorted(seeds), distinct_cross_seed_reuse_seeds=sorted(novel))
    return _skill_stats[1]


def public_experiment(data):
    study = data.get('skill_experiment')
    if not study:
        return {}
    summary = {key: study[key] for key in ('protocol', 'common_protocol', 'default_arm', 'decisions', 'pairs')}
    designs = [b['design'] for b in study['blocks'].values() if 'design' in b]
    return dict(summary, skill_counts=skill_counts(), default_recipe=study.get('default_recipe', 'transport-20'),
                latest_design=designs[-1] if designs else None)


def request_continuation(now=None):
    now = now or datetime.now(timezone.utc)
    mailbox = ATLAS / 'window-continuation.json'
    with (ATLAS / 'window-control.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        window = read(LEDGER).get('collection_window', {})
        if not window.get('id') or window.get('status') != 'running' or DRAIN.exists():
            raise ValueError('a live running collection without a drain request is required')
        if window.get('mode') == 'until_feedback' and window.get('deadline_at') is None:
            return
        deadline = window.get('deadline_at')
        if not deadline or now >= datetime.fromisoformat(deadline):
            raise ValueError('the current timed window must still be running before its cutoff')
        prior = read(mailbox)
        if prior:
            if prior.get('window_id') == window['id'] and prior.get('previous_deadline_at') == deadline:
                return
            raise ValueError('a different window command is already awaiting acknowledgment')
        write(mailbox, dict(id=uuid.uuid4().hex, window_id=window['id'], previous_deadline_at=deadline,
                            action='continue_until_feedback', reason='owner_requested_no_fixed_cutoff',
                            requested_at=now.isoformat()))


def apply_continuation(data, now):
    mailbox = ATLAS / 'window-continuation.json'
    if not mailbox.is_file():
        return
    with (ATLAS / 'window-control.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        command = read(mailbox)
        if not command:
            return
        window = data.get('collection_window', {})
        deadline = window.get('deadline_at')
        same = window.get('id') == command.get('window_id')
        if (same and window.get('mode') == 'until_feedback' and
                any(e['id'] == command['id'] for e in window.get('control_history', []))):
            mailbox.unlink(missing_ok=True)
            return
        accepted = (same and window.get('status') == 'running' and not DRAIN.exists()
                    and command.get('action') == 'continue_until_feedback' and deadline
                    and deadline == command.get('previous_deadline_at') and now < datetime.fromisoformat(deadline))
        receipt = dict(command, processed_at=now.isoformat(), status='applied' if accepted else 'stale_or_draining')
        if accepted:
            receipt['previous_duration_minutes'] = window.get('duration_minutes')
            window.setdefault('control_history', []).append(receipt)
            window.update(mode='until_feedback', deadline_at=None, duration_minutes=None)
        data['last_window_control'] = receipt
        write(LEDGER, data)
        mailbox.unlink(missing_ok=True)


def update_window(data, now=None):
    now = now or datetime.now(timezone.utc)
    request = ATLAS / 'window-request.json'
    requested = read(request)
    window = data.get('collection_window', {})
    if requested:
        if requested.get('resume_from') and DRAIN.exists():
            return
        if window.get('id') != requested['id'] and window.get('status') not in ('armed', 'running', 'draining'):
            if window:
                data.setdefault('past_collection_windows', []).append(window)
            window = data['collection_window'] = dict(requested, status='armed')
            write(LEDGER, data)
        request.unlink(missing_ok=True)
    apply_continuation(data, now)
    deadline = window.get('deadline_at')
    if window.get('status') in ('running', 'draining') and deadline and now >= datetime.fromisoformat(deadline):
        if not DRAIN.exists():
            write(DRAIN, dict(id=window['id'], requested_at=now.isoformat(), reason='collection_window_elapsed'))
    if DRAIN.exists() and window.get('status') in ('running', 'armed'):
        request = read(DRAIN)
        window.update(status='draining', drain_requested_at=request.get('requested_at', now.isoformat()),
                      drain_reason=request.get('reason', 'operator_requested'))
        write(LEDGER, data)
    elif window.get('status') == 'draining' and not DRAIN.exists():
        # A durable in-progress drain survives restore even if its separate marker
        # had not reached the same backup checkpoint as the campaign journal.
        write(DRAIN, dict(id=window['id'], reason=window.get('drain_reason', 'operator_requested'),
                          requested_at=window.get('drain_requested_at', now.isoformat())))


def start_window(data, rid, now=None):
    window = data.get('collection_window', {})
    if window.get('status') == 'armed':
        now = now or datetime.now(timezone.utc)
        deadline = None if window.get('mode') == 'until_feedback' else (
            now + timedelta(minutes=window['duration_minutes'])).isoformat()
        window.update(status='running', started_at=now.isoformat(), first_run_id=rid, deadline_at=deadline)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--feedback', nargs=2, metavar=('LANE', 'DIRECTION'),
                        help='Send public-camera guidance to a held lane or active hem-regrasp trial')
    migration = parser.add_mutually_exclusive_group()
    migration.add_argument('--lower-r0-arm', choices=SIDES, metavar='LANE',
                           help='Request a bounded R0 lift decrease at a held G5 frame')
    migration.add_argument('--drain', action='store_true', help='Gracefully close and validate both lanes, waiting for completion')
    migration.add_argument('--next-pair', action='store_true', help='Prepare the matched Atlas 3/4 pair once after a full drain; stop supervisor first')
    migration.add_argument('--activate-recovery', action='store_true', help='Release legacy routine feedback waits under the new policy; stop supervisor first')
    migration.add_argument('--continue-until-feedback', action='store_true',
                           help='Disarm the current timed cutoff and collect until an operator requests a drain')
    migration.add_argument('--collect-for-minutes', type=int, metavar='N',
                           help='Arm a timed session beginning at the first new fresh v4 launch')
    migration.add_argument('--resume', action='store_true', help='Allow allocation after a planned shutdown')
    migration.add_argument('--set-pair-sources', type=Path, nargs=2, metavar=('LEFT','RIGHT'), help='Stage a donor for each unstarted or zero-motion drained lane')
    migration.add_argument('--stage-r0-lower-pair', action='store_true',
                           help='Stage Atlas 109/110 from the exact 107/108 endpoints on a restored clean server')
    migration.add_argument('--stage-r0-lower-retry', action='store_true',
                           help='Approve Atlas 109-a02 from the same 107 terminal after the zero-motion prior attempt')
    migration.add_argument('--stage-continuous-r0-lower', action='store_true',
                           help='Stage the drained left/right pair for continued R0 lowering until intervention')
    migration.add_argument('--stage-r0-rear-orbit', action='store_true',
                           help='Start 113/114 clockwise from the selected closed descent boundaries')
    migration.add_argument('--stage-faster-r0-rear-orbit', action='store_true',
                           help='Stage 115/116 from each exact 400-transition terminal for the faster clockwise orbit')
    migration.add_argument('--stage-continuous-r0-retraction', action='store_true',
                           help='Stage Atlas 117 from the left Atlas 115 reviewed 40-transition slot')
    migration.add_argument('--stage-right-r0-retraction', action='store_true',
                           help='Stage Atlas 118 from the right Atlas 116 reviewed 200-transition slot')
    migration.add_argument('--stage-resumed-r0-orbit', action='store_true',
                           help='Stage Atlas 119 clockwise from the exact left Atlas 117 retraction terminal')
    migration.add_argument('--stage-resumed-right-r0-orbit', action='store_true',
                           help='Stage Atlas 120 clockwise from the exact right Atlas 118 retraction terminal')
    migration.add_argument('--stage-resumed-r0-orbit-pair', action='store_true',
                           help='Stage Atlas 119/120 from their exact retraction terminals')
    migration.add_argument('--stage-straight-r0-rear', action='store_true',
                           help='Stage Atlas 121/122 for straight rearward dressing from the preceding 40-transition slots')
    migration.add_argument('--stage-forward-r0-slacken', action='store_true',
                           help='Stage Atlas 123/124 to relieve tension from the left Atlas 119 terminal and right Atlas 122 review slot')
    migration.add_argument('--stage-r0-orbit-until-feedback', action='store_true',
                           help='Stage Atlas 125/126 for clockwise overhead dressing from the exact Atlas 123/124 terminals')
    migration.add_argument('--stage-r0-lower-after-orbit', action='store_true',
                           help='Stage Atlas 127/128 to slowly lower R0 from the exact Atlas 125/126 40-transition review slots')
    migration.add_argument('--stage-r0-straight-rear-after-lower', action='store_true',
                           help='Stage Atlas 129/130 for straight rearward dressing from the exact Atlas 127/128 40-transition review slots')
    migration.add_argument('--stage-r0-straight-rear-retry', action='store_true',
                           help='Retry Atlas 129/130 from their exact original Atlas 127/128 40-transition review slots')
    migration.add_argument('--stage-r0-base-yaw-rear', action='store_true',
                           help='Stage Atlas 131/132 for an in-place R0 base turn from the reviewed Atlas 129-a02 and 130-a02 poses')
    migration.add_argument('--stage-r0-base-yaw-rear-retry', action='store_true',
                           help='Retry Atlas 131/132 from their exact original poses with the revised yaw pulse')
    migration.add_argument('--stage-faster-r0-straight-rear', action='store_true',
                           help='Stage Atlas 133/134 for slightly faster straight rearward dressing from the selected 129-a02 and 130-a02 poses')
    migration.add_argument('--stage-r0-clockwise-after-straight', action='store_true',
                           help='Stage right Atlas 136 clockwise from the verified Atlas 134 80-transition review slot')
    migration.add_argument('--stage-left-r0-clockwise-after-straight', action='store_true',
                           help='Stage left Atlas 135 clockwise from the verified Atlas 133 120-transition review slot')
    migration.add_argument('--stage-r1-blue-edge-view', action='store_true',
                           help='Stage Atlas 137/138 to position open R1 for the blue edge beside the wearer’s left wrist')
    migration.add_argument('--stage-r1-blue-edge-view-from-yaw-start', action='store_true',
                           help='Stage Atlas 139/140 for the same blue-edge view from the original Atlas 131/132 start poses')
    migration.add_argument('--stage-r1-outward-view', action='store_true',
                           help='Stage Atlas 141/142 to continue outward R1 positioning from the exact Atlas 139/140 terminals')
    migration.add_argument('--stage-r1-outward-view-continuation', action='store_true',
                           help='Stage Atlas 143/144 for the same R1 movement from the exact Atlas 141/142 terminals')
    migration.add_argument('--stage-r1-outward-until-feedback', action='store_true',
                           help='Stage Atlas 145/146 from the exact Atlas 143/144 poses to continue R1 outward until feedback')
    migration.add_argument('--stage-left-r1-forward-line', action='store_true',
                           help='Stage left Atlas 147 from the exact Atlas 145 terminal for straight R1 movement parallel to wearer forward')
    migration.add_argument('--stage-r1-clockwise-yaw', action='store_true',
                           help='Stage Atlas 148/149 for in-place clockwise R1 base rotation from the actual Atlas 146/147 terminals')
    migration.add_argument('--stage-r1-clockwise-yaw-continuation', action='store_true',
                           help='Stage Atlas 150/151 for continued clockwise R1 rotation from the actual Atlas 148/149 terminals')
    migration.add_argument('--stage-r1-clockwise-yaw-start-retry', action='store_true',
                           help='Retry the original Atlas 150/151 poses after the exact zero-motion startup error')
    migration.add_argument('--stage-r1-gripper-forward', action='store_true',
                           help='Stage Atlas 152/153 for straight R1 motion along its open gripper direction from the selected yaw slots')
    migration.add_argument('--stage-r1-clockwise-after-gripper-forward', action='store_true',
                           help='Stage Atlas 154/155 for clockwise R1 rotation from the selected Atlas 152/153 review slots')
    migration.add_argument('--stage-r1-vertical-yellow-grasp', action='store_true',
                           help='Stage Atlas 156/157 for fixed-base R1 yellow V-neck grasp from the selected Atlas 154/155 review slots')
    migration.add_argument('--stage-r1-clockwise-after-vertical-grasp', action='store_true',
                           help='Stage right Atlas 158 for continuous clockwise R1 base rotation from the exact Atlas 156 terminal')
    migration.add_argument('--stage-r1-straight-cloth-grasp', action='store_true',
                           help='Stage right Atlas 160 for direct R1 extension and cloth grasp from the exact Atlas 158 review slot')
    migration.add_argument('--stage-r1-continuous-arm-extension', action='store_true',
                           help='Stage Atlas 159/162 for continuous open R1 arm extension from the exact prior terminals')
    migration.add_argument('--stage-r1-slow-clockwise-yaw', action='store_true',
                           help='Stage left Atlas 161 to slowly rotate the R1 base from the exact Atlas 159 review slot')
    migration.add_argument('--stage-r1-grasp-at-pose', action='store_true',
                           help='Stage right Atlas 164 for immediate R1 grasp from the exact Atlas 162 terminal')
    migration.add_argument('--stage-r1-grasp-from-selected-reviews', action='store_true',
                           help='Stage Atlas 163/166 from the exact Atlas 161 and 162 step 80 review slots')
    migration.add_argument('--stage-r1-operator-grasp-continuation', action='store_true',
                           help='Stage Atlas 165/168 from the exact Atlas 163/166 native terminal poses')
    migration.add_argument('--stage-r1-operator-close', action='store_true',
                           help='Stage right Atlas 170 to close only R1 from the exact Atlas 168 terminal')
    migration.add_argument('--stage-r1-operator-extend-then-close', action='store_true',
                           help='Stage left Atlas 167 for 20 R1 extension transitions and immediate close from Atlas 165')
    migration.add_argument('--stage-r1-clockwise-yaw-while-holding', action='store_true',
                           help='Stage Atlas 169/172 for small clockwise R1 base rotation from the closed-grip Atlas 167/170 terminals')
    migration.add_argument('--stage-r1-clockwise-front-orbit', action='store_true',
                           help='Stage Atlas 171/174 for clockwise R1 orbit from the selected Atlas 169/172 review poses')
    migration.add_argument('--stage-r1-gripper-axis-backaway', choices=('left','right'),
                           help='Stage the selected lane from its verified source for straight R1 backaway')
    migration.add_argument('--stage-r1-gripper-axis-backaway-retry', action='store_true',
                           help='Retry the pre-physics left Atlas 173 failure from the unchanged reconstruction')
    migration.add_argument('--stage-r1-forward-then-clockwise-yaw', action='store_true',
                           help='Stage right Atlas 178 from Atlas 176 step 40 for short forward travel then clockwise turn')
    migration.add_argument('--stage-r1-gripper-view-left-then-clockwise-yaw', action='store_true',
                           help='Stage left Atlas 175 from Atlas 173-a02 step 40 for observer-left travel then clockwise turn')
    migration.add_argument('--stage-r1-gripper-view-left', action='store_true',
                           help='Stage Atlas 177/180 from the exact selected native slots for observer-left translation')
    migration.add_argument('--stage-r1-gripper-view-right', action='store_true',
                           help='Stage Atlas 179/182 from their preceding runs’ original starts for observer-right translation')
    migration.add_argument('--continue-r1-gripper-view-right', action='store_true',
                           help='Stage the same observer-right translation from the preserved Atlas 179/182 step 40 poses')
    migration.add_argument('--stage-r1-wearer-right', action='store_true',
                           help='Stage wearer-right R1 translation from the Atlas 181/184 terminal checkpoints')
    migration.add_argument('--stage-r1-face-wearer', action='store_true',
                           help='Stage in-place R1 rotation from the Atlas 183/186 terminal checkpoints')
    migration.add_argument('--continue-r1-face-wearer', action='store_true',
                           help='Continue clockwise from the Atlas 185/188 terminal checkpoints')
    migration.add_argument('--stage-r1-held-extension', action='store_true',
                           help='Extend R1 from the Atlas 187/190 terminal checkpoints')
    migration.add_argument('--stage-r1-yaw-after-extension', action='store_true',
                           help='Turn R1 clockwise from the Atlas 189 review and Atlas 192 terminal checkpoints')
    migration.add_argument('--stage-r1-yaw-from-right-review', action='store_true',
                           help='Turn right R1 clockwise from the Atlas 192 step 120 checkpoint')
    migration.add_argument('--stage-r1-extension-from-left-yaw-review', action='store_true',
                           help='Extend left R1 forward from the Atlas 191 step 200 checkpoint')
    migration.add_argument('--activate-branches', action='store_true', help='Regroup the drained archive and stage G3 round one')
    migration.add_argument('--activate-groups', action='store_true', help='Enable Group 3 under the stopped supervisor lock')
    migration.add_argument('--prefer-checkpoint', nargs=3, metavar=('RUN','GATE','STEP'),
                           help='Prefer this independently validated source once for a future right segment')
    args = parser.parse_args()
    if args.lower_r0_arm and args.feedback:
        parser.error('--lower-r0-arm and --feedback each send one instruction')
    os.umask(0o027)
    ATLAS.mkdir(parents=True, exist_ok=True)
    LIVE.mkdir(parents=True, exist_ok=True)
    if args.prefer_checkpoint:
        from participant.ops import atlas_continuation as continuation
        rid, gate, text_step = args.prefer_checkpoint
        if (not (continuation.practice.RUN.fullmatch(rid) or rid == groups.PILOT2_RUN)
                or not continuation.target_for(gate) or not text_step.isascii() or not text_step.isdecimal()):
            parser.error('Expected a known run ID, a supported checkpoint gate and a nonnegative source step')
        write(ATLAS/'checkpoint-request.json', dict(id=uuid.uuid4().hex, requested_at=stamp(),
              source_run=rid, gate=gate, original_step=int(text_step)))
        return
    if args.stage_r0_lower_pair:
        with (ATLAS / 'scheduler.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            restore = read(OUT/'atlas-clean-server/state.json')
            if (restore.get('phase') != 'restored'
                    or launch_hold() != dict(reason='clean_restore_waiting_for_owner', restore_id=restore['id'])):
                parser.error('Complete the clean-server restore with its original launch hold before staging')
            try:
                _, request = stage_r0_lower_pair(read(LEDGER), freeze=True)
            except (OSError, KeyError, TypeError, ValueError) as exc:
                parser.error(str(exc))
            write(R0_LOWER_REQUEST, request)
            print('Atlas 109/110 are staged. The clean-server resume command releases both lanes.')
        return
    if args.stage_r0_lower_retry:
        try:
            request_r0_lower_retry()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'Atlas 109 retry evidence is missing')
        print('Atlas 109-a02 operator retry requested.')
        return
    if args.stage_continuous_r0_lower:
        try:
            request_continuous_r0_lower_pair()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'Continued R0 lowering evidence is missing')
        print('Atlas 111/112 staged for an until-feedback window. Resume the drained collection to launch.')
        return
    if args.stage_r0_rear_orbit:
        try:
            request_r0_rear_orbit_pair()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'R0 rear orbit evidence is missing')
        print('Atlas 113/114 approved from the selected descent slots.')
        return
    if args.stage_faster_r0_rear_orbit:
        try:
            request_faster_r0_rear_orbit_pair()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The faster orbit terminal evidence is missing')
        print('Atlas 115/116 staged from their respective 400 terminals. Resume the drained collection to launch.')
        return
    if args.stage_continuous_r0_retraction or args.stage_right_r0_retraction:
        lane='right' if args.stage_right_r0_retraction else 'left'
        try:
            request_continuous_r0_retraction(lane)
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or f'The {lane} retraction source evidence is missing')
        print('Atlas 118 approved from the Atlas 116 200-transition slot. The left lane remains live.' if lane=='right' else
              'Atlas 117 approved from the Atlas 115 40-transition slot. The right lane remains live.')
        return
    if args.stage_resumed_r0_orbit or args.stage_resumed_right_r0_orbit or args.stage_resumed_r0_orbit_pair:
        lanes=SIDES if args.stage_resumed_r0_orbit_pair else ('right',) if args.stage_resumed_right_r0_orbit else ('left',)
        try:
            request_resumed_r0_orbit(lanes)
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The resumed orbit source evidence is missing')
        approved=', '.join(run for run,source in branches.R0_RESUMED_ORBIT_SOURCES.items() if source['lane'] in lanes)
        print(f'{approved} approved from exact retraction terminals.')
        return
    if args.stage_straight_r0_rear:
        try:
            request_straight_r0_rear_pair()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The straight rear movement source evidence is missing')
        print('Atlas 121/122 staged from the preceding 40-transition slots. Resume the drained collection to launch.')
        return
    if args.stage_forward_r0_slacken:
        try:
            request_forward_r0_slacken()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The forward tension relief terminal evidence is missing')
        print('Atlas 123/124 staged from the exact Atlas 119 terminal and Atlas 122 40-transition review slot.')
        return
    if args.stage_r0_orbit_until_feedback:
        try:
            request_r0_orbit_until_feedback()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The clockwise overhead continuation terminal evidence is missing')
        print('Atlas 125/126 staged from the exact Atlas 123/124 40-transition terminals.')
        return
    if args.stage_r0_lower_after_orbit:
        try:
            request_r0_lower_after_orbit()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The reviewed clockwise source evidence for lowering is missing')
        print('Atlas 127/128 staged from the exact Atlas 125/126 40-transition review slots.')
        return
    if args.stage_r0_straight_rear_after_lower:
        try:
            request_r0_straight_rear_after_lower()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The reviewed descent source evidence for straight rear movement is missing')
        print('Atlas 129/130 staged from the exact Atlas 127/128 40-transition review slots.')
        return
    if args.stage_r0_straight_rear_retry:
        try:
            request_r0_straight_rear_retry()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The original Atlas 129/130 start evidence is missing')
        print('Atlas 129-a02 and 130-a02 staged from their original 40-transition review slots.')
        return
    if args.stage_r0_base_yaw_rear:
        try:
            request_r0_base_yaw_rear()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The reviewed straight rear pose for the R0 base turn is missing')
        print('Atlas 131/132 staged from the exact Atlas 129-a02 step 40 and 130-a02 step 120 review slots.')
        return
    if args.stage_r0_base_yaw_rear_retry:
        try:
            request_r0_base_yaw_rear_retry()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The original reviewed R0 base turn poses are missing')
        print('Atlas 131-a02 and 132-a02 staged from their original reviewed poses.')
        return
    if args.stage_faster_r0_straight_rear:
        try:
            request_faster_r0_straight_rear()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The reviewed tracked rear-line poses for the faster continuation are missing')
        print('Atlas 133/134 staged from Atlas 129-a02 step 40 and 130-a02 step 120.')
        return
    if args.stage_r0_clockwise_after_straight or args.stage_left_r0_clockwise_after_straight:
        lane='left' if args.stage_left_r0_clockwise_after_straight else 'right'
        try:
            request_r0_clockwise_after_straight(lane)
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or f'The {lane} straight-rear review slot for clockwise dressing is missing')
        print('Left Atlas 135 staged from the exact Atlas 133 120-transition review slot.' if lane=='left' else
              'Right Atlas 136 staged from the exact Atlas 134 80-transition review slot.')
        return
    if args.stage_r1_blue_edge_view or args.stage_r1_blue_edge_view_from_yaw_start:
        try:
            request_r1_blue_edge_view(from_yaw_start=args.stage_r1_blue_edge_view_from_yaw_start)
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The original reviewed blue-edge viewing poses are missing')
        print('Atlas 139/140 staged from the original Atlas 131/132 start poses.' if args.stage_r1_blue_edge_view_from_yaw_start else
              'Atlas 137/138 staged from the original reviewed poses at Atlas 133 step 120 and 134 step 80.')
        return
    if args.stage_r1_outward_view or args.stage_r1_outward_view_continuation:
        try:
            request_r1_outward_view(continuation=args.stage_r1_outward_view_continuation)
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact held R1 positioning terminals are missing')
        print('Atlas 143/144 staged from the exact Atlas 141/142 held terminals.' if args.stage_r1_outward_view_continuation else
              'Atlas 141/142 staged from the exact Atlas 139/140 held terminals.')
        return
    if args.stage_r1_outward_until_feedback:
        try:
            request_r1_outward_until_feedback()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact R1 terminal poses for continued outward movement are missing')
        print('Atlas 145/146 staged from the exact Atlas 143/144 held terminals.')
        return
    if args.stage_left_r1_forward_line:
        try:
            request_r1_forward_line()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact left R1 positioning terminal is missing')
        print('Left Atlas 147 staged from the exact Atlas 145 terminal.')
        return
    if args.stage_r1_clockwise_yaw or args.stage_r1_clockwise_yaw_continuation:
        try:
            request_r1_clockwise_yaw(continuation=args.stage_r1_clockwise_yaw_continuation)
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact R1 terminal poses for clockwise yaw are missing')
        print('Atlas 150/151 staged from the exact Atlas 148/149 terminals.' if args.stage_r1_clockwise_yaw_continuation else
              'Atlas 148/149 staged from the exact Atlas 146/147 terminals.')
        return
    if args.stage_r1_clockwise_yaw_start_retry:
        try:
            request_r1_clockwise_yaw_start_retry()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The original Atlas 150/151 startup evidence is missing')
        print('Atlas 150-a02 and 151-a02 staged from their original reviewed poses.')
        return
    if args.stage_r1_gripper_forward:
        try:
            request_r1_gripper_forward()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact R1 clockwise review slots for gripper-forward motion are missing')
        print('Atlas 152/153 staged from the exact Atlas 150-a02 step 200 and 151-a02 step 240 review slots.')
        return
    if args.stage_r1_clockwise_after_gripper_forward:
        try:
            request_r1_clockwise_after_gripper_forward()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact R1 gripper-forward review slots for clockwise rotation are missing')
        print('Atlas 154/155 staged from the exact Atlas 152 step 40 and 153 step 200 review slots.')
        return
    if args.stage_r1_vertical_yellow_grasp:
        try:
            request_r1_vertical_yellow_grasp()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact R1 clockwise review slots for the yellow V-neck grasp are missing')
        print('Atlas 156/157 staged from the exact Atlas 154 step 120 and 155 step 160 review slots.')
        return
    if args.stage_r1_clockwise_after_vertical_grasp:
        try:
            request_r1_clockwise_after_vertical_grasp()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact above/below open R1 yaw starting pose is missing')
        print('Right Atlas 158 staged from the exact Atlas 156 step 136 terminal pose.')
        return
    if args.stage_r1_straight_cloth_grasp:
        try:
            request_r1_straight_cloth_grasp()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact R1 clockwise review slot for the direct cloth grasp is missing')
        print('Right Atlas 160 staged from the exact Atlas 158 step 40 review slot.')
        return
    if args.stage_r1_continuous_arm_extension:
        try:
            request_r1_continuous_arm_extension()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact open R1 extension starting poses are missing')
        print('Atlas 159/162 staged from the exact Atlas 157 step 164 and Atlas 160 step zero terminal poses.')
        return
    if args.stage_r1_slow_clockwise_yaw:
        try:
            request_r1_slow_clockwise_yaw()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact open R1 extension review slot for slow clockwise yaw is missing')
        print('Left Atlas 161 staged from the exact Atlas 159 step 40 review slot.')
        return
    if args.stage_r1_grasp_at_pose:
        try:
            request_r1_grasp_at_pose()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact open R1 terminal pose for immediate grasp is missing')
        print('Right Atlas 164 staged from the exact Atlas 162 step 132 terminal.')
        return
    if args.stage_r1_grasp_from_selected_reviews:
        try:
            request_r1_grasp_from_selected_reviews()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact R1 grasp source review poses are missing')
        print('Atlas 163/166 staged from the exact Atlas 161 and 162 step 80 review slots.')
        return
    if args.stage_r1_operator_grasp_continuation:
        try:
            request_r1_operator_grasp_continuation()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact prior R1 terminal poses are missing')
        print('Atlas 165/168 staged from the exact Atlas 163/166 zero-motion terminal poses.')
        return
    if args.stage_r1_operator_close:
        try:
            request_r1_operator_close()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact operator-selected terminal for immediate R1 closing is missing')
        print('Right Atlas 170 staged from the exact Atlas 168 step 4 terminal.')
        return
    if args.stage_r1_operator_extend_then_close:
        try:
            request_r1_operator_extend_then_close()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact operator-selected left terminal for extension then close is missing')
        print('Left Atlas 167 staged from the exact Atlas 165 step 12 terminal.')
        return
    if args.stage_r1_clockwise_yaw_while_holding:
        try:
            request_r1_clockwise_yaw_while_holding()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact operator-selected closed-grip terminal for R1 yaw is missing')
        print('Atlas 169/172 staged from the exact Atlas 167 step 48 and Atlas 170 step 28 terminals.')
        return
    if args.stage_r1_clockwise_front_orbit:
        try:
            request_r1_clockwise_front_orbit()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact operator-selected closed-grip reviews for R1 orbit are missing')
        print('Atlas 171/174 staged from the exact Atlas 169 step 160 and Atlas 172 step 40 review slots.')
        return
    if args.stage_r1_gripper_axis_backaway:
        try:
            request_r1_gripper_axis_backaway(args.stage_r1_gripper_axis_backaway)
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The approved source for straight R1 backaway is missing')
        print(('Left Atlas 173 staged from the verified physical replay of Atlas 171 step 4.'
               if args.stage_r1_gripper_axis_backaway=='left' else
               'Right Atlas 176 staged from the exact Atlas 172 step 40 native review slot.'))
        return
    if args.stage_r1_gripper_axis_backaway_retry:
        try:
            request_r1_gripper_axis_backaway_retry()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'Could not verify the unchanged reconstructed source of Atlas 173')
        print('Atlas 173-a02 staged from the same verified physical replay of Atlas 171 step 4.')
        return
    if args.stage_r1_forward_then_clockwise_yaw:
        try:
            request_r1_forward_then_clockwise_yaw()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact Atlas 176 step 40 source is unavailable')
        print('Right Atlas 178 staged from the exact Atlas 176 step 40 native review slot.')
        return
    if args.stage_r1_gripper_view_left_then_clockwise_yaw:
        try:
            request_r1_gripper_view_left_then_clockwise_yaw()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact Atlas 173-a02 step 40 source is unavailable')
        print('Left Atlas 175 staged from the exact Atlas 173-a02 step 40 native review slot.')
        return
    if args.stage_r1_gripper_view_left:
        try:
            request_r1_gripper_view_left()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact previous left start is unavailable')
        print('Atlas 177/180 staged from the exact Atlas 173-a02 step 40 and Atlas 178 step 80 native review slots.')
        return
    if args.stage_r1_gripper_view_right:
        try:
            request_r1_gripper_view_right()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The original Atlas 177/180 starts are unavailable')
        print('Atlas 179/182 staged from the exact Atlas 173-a02 step 40 and Atlas 178 step 80 native review slots.')
        return
    if args.continue_r1_gripper_view_right:
        try:
            request_r1_gripper_view_right_continuation()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The preserved Atlas 179/182 step 40 poses are unavailable')
        print('Observer-right continuations staged from the preserved Atlas 179/182 step 40 poses.')
        return
    if args.stage_r1_wearer_right:
        try:
            request_r1_wearer_right()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact Atlas 181/184 terminal checkpoints are unavailable')
        print('Atlas 183/186 staged for wearer-right translation perpendicular to the wearer’s forward axis.')
        return
    if args.stage_r1_face_wearer:
        try:
            request_r1_face_wearer()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact Atlas 183/186 terminal checkpoints are unavailable')
        print('Atlas 185/188 staged to turn R1 toward the wearer.')
        return
    if args.continue_r1_face_wearer:
        try:
            request_r1_face_wearer_continuation()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact Atlas 185/188 terminal checkpoints are unavailable')
        print('Atlas 187/190 staged to continue clockwise toward the wearer.')
        return
    if args.stage_r1_held_extension:
        try:
            request_r1_held_extension()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The exact Atlas 187/190 terminal checkpoints are unavailable')
        print('Atlas 189/192 staged to extend R1 forward from their terminal poses.')
        return
    if args.stage_r1_yaw_after_extension:
        try:
            request_r1_face_wearer_after_extension()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The selected Atlas 189/192 checkpoints are unavailable')
        print('Atlas 191/194 staged to turn clockwise from Atlas 189 step 160 and Atlas 192 step 132.')
        return
    if args.stage_r1_yaw_from_right_review:
        try:
            request_r1_yaw_from_right_review()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The Atlas 192 120-transition checkpoint is unavailable')
        print('Right Atlas 196 staged to turn clockwise from Atlas 192 step 120.')
        return
    if args.stage_r1_extension_from_left_yaw_review:
        try:
            request_r1_extension_from_left_yaw_review()
        except (OSError, KeyError, StopIteration, TypeError, ValueError) as exc:
            parser.error(str(exc) or 'The Atlas 191 200-transition checkpoint is unavailable')
        print('Left Atlas 193 staged to extend R1 from Atlas 191 step 200.')
        return
    if args.set_pair_sources:
        from participant.ops.atlas_branch_source import read_source
        if not (DRAIN.is_file() or (ATLAS / 'defer-launch').is_file()):
            parser.error('Hold new launches before selecting the paired donors')
        with (ATLAS / 'scheduler.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            sources = args.set_pair_sources
            if any(p.is_absolute() or '..' in p.parts for p in sources):
                parser.error('Provide a descriptor path relative to output')
            data = read(LEDGER)
            roots = (ATLAS / 'runs', OUT / 'collections', OUT / 'atlas-continuations')
            started = {r['run_id'] for r in data['lanes'] if any((root/r['run_id']).exists() for root in roots)}
            branches.set_pair_sources(data, [p.as_posix() for p in sources], started, OUT, fresh, read_source, stamp)
            write(LEDGER, data)
            state = read(LIVE/'state.json')
            if DRAIN.is_file() and state.get('drained'):
                state.update(lanes=[project(row) for row in data['lanes']], updated_at=stamp())
                write(LIVE/'state.json',state)
        return
    if args.activate_branches:
        from participant.ops.atlas_branch_source import read_source, put_new
        with (ATLAS / 'scheduler.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            data = read(LEDGER)
            if data.get('group_protocol') == groups.PAIRED_PROTOCOL:
                return
            if not DRAIN.exists():
                parser.error('Drain before changing groups')
            roots = (ATLAS / 'runs', OUT / 'collections', OUT / 'atlas-continuations')
            started = {r['run_id'] for r in data['lanes'] if any((root/r['run_id']).exists() for root in roots)}
            archive = OUT / 'atlas-branches/campaign-before-g3.json'
            put_new(archive, data)
            branches.activate(data, started, OUT, fresh, read_source, stamp)
            if any((root/r['run_id']).exists() for root in roots for r in data['lanes']):
                raise ValueError('New G3 identifiers have prior artifacts')
            write(LEDGER, data)
        return
    if args.activate_groups:
        with (ATLAS / 'scheduler.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            data = read(LEDGER)
            run_roots = (ATLAS / 'runs', OUT / 'collections', OUT / 'atlas-continuations')
            started_ids = {r['run_id'] for r in data['lanes']
                           if any((folder / r['run_id']).exists() for folder in run_roots)}
            groups.activate(data, started_run_ids=started_ids)
            write(LEDGER, data)
        return
    if args.activate_recovery:
        with (ATLAS / 'scheduler.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            data = read(LEDGER)
            activate_recovery(data)
            write(LEDGER, data)
        return
    if args.next_pair:
        if not DRAIN.exists() or not read(LIVE / 'state.json').get('drained'):
            parser.error('drain the running collection before preparing the next pair')
        with (ATLAS / 'scheduler.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            data = read(LEDGER)
            migrate_pair(data)
            write(LEDGER, data)
        return
    if args.drain:
        if not DRAIN.exists():
            write(DRAIN, {'requested_at': stamp(), 'reason': 'operator_requested'})
        while not read(LIVE / 'state.json').get('drained'):
            time.sleep(2)
        print('Atlas drained; closed captures and ledger are ready to snapshot.')
        return
    if args.continue_until_feedback:
        try:
            request_continuation()
        except ValueError as exc:
            parser.error(str(exc))
        return
    if args.collect_for_minutes is not None:
        if args.collect_for_minutes <= 0:
            parser.error('collection duration must be positive')
        request = ATLAS / 'window-request.json'
        window = read(LEDGER).get('collection_window', {})
        if window.get('status') in ('armed', 'running', 'draining') or request.exists():
            parser.error('a timed collection is already pending or active')
        if DRAIN.exists():
            parser.error('resume the drained collection before arming another window')
        write(request, dict(id=uuid.uuid4().hex, requested_at=stamp(), duration_minutes=args.collect_for_minutes))
        return
    if args.resume:
        data = read(LEDGER)
        window = data.get('collection_window', {})
        idle = bool(data.get('lanes')) and all(
            r['status'] in ('queued', 'technical_hold', 'feedback_requested', 'waiting_peer', 'waiting_source', 'goal_reached') for r in data['lanes'])
        # The public live projection is regenerated on a clean host. Honor the durable
        # completed window when restoring a ledger that was already fully drained.
        paired_first_launch = (data.get('group_protocol') == groups.PAIRED_PROTOCOL
                               and window.get('status') == 'armed'
                               and all(r['status'] == 'queued' and r.get('branch_round') for r in data['lanes']))
        restored_drain = idle and (window.get('status') == 'drained' or paired_first_launch)
        if DRAIN.exists() and not restored_drain and not read(LIVE / 'state.json').get('drained'):
            parser.error('allow in-flight work to finish draining before resuming')
        request = ATLAS/'window-request.json'
        if (DRAIN.exists() and window.get('status')=='drained' and window.get('mode')=='until_feedback'
                and data.get('group_protocol')==groups.PAIRED_PROTOCOL
                and all(r.get('branch_round') and r['status']=='queued' for r in data['lanes'])
                and not request.exists()):
            write(request,dict(id=uuid.uuid4().hex,requested_at=stamp(),mode='until_feedback',
                               duration_minutes=None,deadline_at=None,resume_from=window['id']))
        DRAIN.unlink(missing_ok=True)
        return
    if args.feedback or args.lower_r0_arm:
        if args.lower_r0_arm:
            from participant.ops.atlas_plan_hold import ARM_LOWER_FEEDBACK

            side, direction = args.lower_r0_arm, ARM_LOWER_FEEDBACK
        else:
            side, direction = args.feedback
        if side not in SIDES or not direction.strip() or len(direction) > 1500:
            parser.error('Specify left/right and a short public-camera instruction.')
        try:
            validate_direction(direction)
        except ValueError as exc:
            parser.error(str(exc))
        row = next(r for r in read(LEDGER)['lanes'] if r['lane'] == side)
        if row.get('r0_crown_lead') and row.get('start_mode') == 'checkpoint':
            from participant.ops import atlas_visual_feedback

            report=read(OUT/'atlas-continuations'/row['run_id']/'report.json')
            step=report.get('acknowledged_steps')
            guidance_phase=report.get('source_guidance_phase',row.get('source_guidance_phase'))
            if (args.feedback and (report.get('source_continuous_r0_retract') is True
                    or report.get('source_continuous_r0_lower') is True
                    or report.get('source_forward_slacken') is True
                    or report.get('source_orbit_until_feedback') is True
                    or report.get('source_straight_rear_speed_scale') == 1.10
                    or report.get('source_r1_outward_until_feedback') is True
                    or report.get('source_r1_vertical_yellow_grasp') is True
                    or report.get('source_r1_continuous_arm_extension') is True
                    or report.get('source_r1_clockwise_yaw_while_holding') is True
                    or report.get('source_r1_clockwise_front_orbit') is True
                    or report.get('source_r1_gripper_axis_backaway') is True
                    or report.get('source_r1_gripper_axis_forward_while_holding') is True
                    or report.get('source_r1_release_retract_face') is True
                    or report.get('source_r1_frontal_face') is True
                    or report.get('source_r1_close_approach') is True
                    or report.get('source_r0_clockwise_rear_held') is True
                    or report.get('source_r0_counterclockwise_rear_held') is True
                    or report.get('source_r0_retract_held') is True
                    or report.get('source_r0_back_lift_held') is True
                    or report.get('source_r0_rear_head_lift_back') is True
                    or report.get('source_r0_orbit_lower') is True
                    or report.get('source_r1_open_withdraw') is True
                    or report.get('source_r1_front_grasp_ccw') is True
                    or report.get('source_r1_lower_then_yaw') is True
                    or report.get('source_r1_forward_operator') is True
                    or report.get('source_r1_counterclockwise_operator') is True
                    or report.get('source_shared_forward_held') is True
                    or report.get('source_r0_back_r1_forward') is True
                    or report.get('source_r0_back_r1_raise') is True
                    or report.get('source_open_gripper_head_views') is True
                    or report.get('source_open_dual_reverse') is True
                    or report.get('source_r1_release_r0_back') is True
                    or report.get('source_r0_backward_lower') is True
                    or report.get('source_r0_lower_only') is True
                    or report.get('source_r0_slow_forward') is True
                    or report.get('source_r0_local_backward') is True
                    or report.get('source_r0_rear_r1_yaw_held') is True
                    or report.get('source_r0_rear_r1_lower_held') is True
                    or report.get('source_r0_rear_r1_forward_held') is True
                    or report.get('source_r1_forward_then_clockwise_yaw') is True
                    or report.get('source_r1_gripper_view_left_then_clockwise_yaw') is True
                    or report.get('source_r1_gripper_view_left') is True
                    or report.get('source_r1_gripper_view_right') is True
                    or report.get('source_r1_wearer_right') is True
                    or report.get('source_r1_face_wearer') is True
                    or report.get('source_r1_held_extension') is True
                    or report.get('source_r1_held_lift') is True
                    or guidance_phase in (branches.BLUE_HEM_REGRASP_PHASE,branches.LEFT_FRONT_REGRASP_PHASE,
                                          branches.FIXED_BASE_BLUE_HEM_PROBE_PHASE,branches.BLUE_HEM_VIEW_CLEARANCE_PHASE))
                    and report.get('status')=='running' and type(step) is int and alive(row)):
                try:
                    frame=atlas_visual_feedback.frame_path(OUT,row['run_id'],step,'suffix')
                    atlas_visual_feedback.record(OUT,row['run_id'],step,'suffix',direction.strip(),
                                                 expected_frame_sha256=sha256(frame))
                except (OSError,ValueError) as exc:
                    parser.error(str(exc))
                return
            hold=report.get('plan_hold') or {}
            if (report.get('activity')!='waiting_plan_review' or hold.get('status')!='waiting'
                    or hold.get('step')!=report.get('acknowledged_steps') or not hold.get('frame_sha256')
                    or not alive(row)):
                parser.error('This G5 lane does not have a live frame awaiting operator feedback')
            try:
                atlas_visual_feedback.record(OUT,row['run_id'],hold['step'],'suffix',direction.strip(),
                                             expected_frame_sha256=hold['frame_sha256'])
            except (OSError,ValueError) as exc:
                parser.error(str(exc))
            return
        if args.lower_r0_arm:
            parser.error('R0 arm lowering requires a live G5 checkpoint lane awaiting operator feedback')
        key = f'guide-{time.time_ns()}-{uuid.uuid4().hex[:8]}'
        write(ATLAS / f'{side}-feedback-{key}.json', {'id': key, 'run_id': row['run_id'], 'direction': direction.strip()})
        return
    lock = (ATLAS / 'scheduler.lock').open('a')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    data = read(LEDGER)
    if not data:
        if any((ATLAS / 'runs').glob('atlas-demo*')) or any((OUT / 'collections').glob('atlas-demo*')):
            raise RuntimeError('Restore output/atlas/campaign.json before resuming existing captures')
        data = dict(dataset='PhyRC Dressing Atlas', slug='phyrc-dressing-atlas', schema=1, completed=[],
                    lanes=[fresh(side, i+1, DIRECT_TRANSPORT+i, 'elbows') for i, side in enumerate(SIDES)])
        write(LEDGER, data)
    if data.get('group_protocol') == groups.PAIRED_PROTOCOL:
        from participant.ops.atlas_branch_source import read_source
        branches.reconcile_queued_continuity(data,OUT,fresh,read_source,stamp)
        terminal.audit_historical_finishes(OUT, data)
        audit_pre_terminal_branches(data)
    for row in data['lanes']:
        prepare_queued(data, row)
    write(LEDGER, data)
    initial = [project(row) for row in data['lanes']]
    write(LIVE / 'state.json', dict(dataset=data['dataset'], phase=phase(data['completed']),
                                    updated_at=stamp(), draining=DRAIN.exists(), drained=False, lanes=initial,
                                    collection_window=data.get('collection_window', {}),
                                    skill_experiment=public_experiment(data),
                                    completed=[public_branch_row(r) for r in data['completed'] if not groups.technical_only(r)]))
    gpu = prepare_runtime()
    children, media_workers, validations = {}, {}, {}
    analyst_worker = None
    qc_workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix='atlas-qc')
    while True:
        apply_r0_lower_pair(data)
        before = json.dumps(data)
        states = []
        hold = launch_hold() or {}
        if hold.get('reason') == FEEDBACK_HOLD_REASON and hold.get('independent_lanes') is True:
            data['independent_lanes'] = True
        independent = data.get('independent_lanes') is True
        requests = hold.get('lane_requests')
        requests = requests if isinstance(requests, dict) else {}
        for i, row in enumerate(data['lanes']):
            # Projection/verification of one lane can span the deadline for the other.
            update_window(data)
            draining = DRAIN.exists()
            if independent and not draining and hold.get('reason') == FEEDBACK_HOLD_REASON:
                request=requests.get(row['lane'])
                if not isinstance(request,dict) or not (
                        request.get('after_run')==row['run_id'] or row['status']=='queued'
                        and request.get('after_run')==row.get('parent_run_id') and request.get('run_id')==row['run_id']):
                    request=None
                automatic=request is None
                try:
                    if automatic and data.get('collection_window',{}).get('status')=='running':
                        request=automatic_lane_request(data,row,hold)
                    child=stage_independent_lane(data,row,request,automatic=automatic) if request else row
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    if automatic:
                        row['automatic_handoff_error']=str(exc)
                        row['reason']=f'종료 슬롯 자동 승계 확인 실패 ({exc})'
                    else:
                        row['reason']=f'사용자 지정 출발점 확인 실패 ({exc})'
                else:
                    if child is not row:
                        data['lanes'][i] = row = child
                        write(LEDGER, data)
            rid = row['run_id']
            if not draining:
                if row['status'] == 'waiting_source' and (OUT / row['branch_source']).is_file():
                    from participant.ops.atlas_branch_source import read_source
                    next_row = branches.assignment(row['branch_round'], row['lane'], row['branch_source'], OUT, fresh, read_source)
                    data['lanes'][i] = row = next_row
                    write(LEDGER, data)
                if row.get('start_mode') != 'checkpoint':
                    deliver_guidance(row, data)
                prepare_queued(data, row)
            # Adoption remains necessary during drain or a deployment pause. An
            # orphaned worker still needs its final boundary and validation.
            if row['status'] == 'queued' and (ATLAS / 'runs' / rid).is_dir():
                pid = next((int(p.name) for p in Path('/proc').glob('[0-9]*')
                            if alive(dict(row, pid=int(p.name)))), None)
                row.update(status='starting', pid=pid)
            if (row['status'] == 'queued' and not draining and independent_lane_launch_allowed(row,data['completed'],independent)
                    and continuation_ready(row, data['completed'])):
                if shutil.disk_usage(OUT).free < 15 * 1024**3:
                    row.update(status='technical_hold', reason='저장 공간 15 GiB 미만')
                else:
                    update_window(data)
                    draining = DRAIN.exists()
                    if not draining and independent_lane_launch_allowed(row,data['completed'],independent):
                        start_window(data, rid)
                        write(LEDGER, data)
                        children[rid] = launch(row, data['completed'], gpu)
                        write(LEDGER, data)
            if rid in children and children[rid].poll() is not None:
                del children[rid]
            if draining and row['status'] in ('starting','running'):
                drain_run(row)
            info = project(row)
            if row['status'] in ('starting', 'running') and not alive(row):
                row.update(status='validating', updated_at=stamp())
            if row['status'] == 'validating' and rid not in validations:
                closed = dict(row)
                validations[rid] = (qc_workers.submit(closeout, closed, info), closed)
            if rid in validations and validations[rid][0].done():
                future, row = validations.pop(rid)
                future.result()
                data['completed'].append(dict(row))
                if row.get('experiment'):
                    experiment.update_decisions(data, PROGRESS_ENDS)
                    refresh_skills(data)
                if row.get('branch_round'):
                    alternate=None
                    if row.get('source_restore_rejected') and not draining and not independent:
                        from participant.ops.atlas_branch_source import read_source
                        alternate=branches.retry_failed_start(data,row,OUT,fresh,read_source,stamp)
                    if alternate is not None:
                        data['lanes'][i]=alternate
                    elif groups.technical_only(row) and not draining and not independent:
                        new = branches.retry(row, run_id, stamp, time.time())
                        data['lanes'][i] = new
                    else:
                        data['lanes'][i] = dict(row, status='waiting_peer')
                else:
                    data['lanes'][i] = successor(row, data['completed'])
                    prepare_queued(data, data['lanes'][i])
                write(LEDGER, data)
                info = project(data['lanes'][i])
            if independent and info['status'] == 'waiting_peer':
                info = dict(info, status='feedback_requested',
                            reason=info.get('reason') or '이 레인의 다음 출발점에 대한 사용자 피드백 대기')
            states.append(info)
        if (not independent and not DRAIN.exists() and data.get('group_protocol') == groups.PAIRED_PROTOCOL
                and all(r['status'] == 'waiting_peer' for r in data['lanes'])):
            from participant.ops.atlas_branch_source import read_source
            branches.advance(data, OUT, fresh, read_source, stamp)
            write(LEDGER, data)
            states = [project(r) for r in data['lanes']]
        sync_media(data['completed'], media_workers)
        if not draining and data.get('group_protocol') != groups.PAIRED_PROTOCOL:
            analyst_worker = poll_analyst(data, analyst_worker)
        if before != json.dumps(data):
            write(LEDGER, data)
        drained = draining and not validations and not media_workers and all(
            r['status'] in ('queued','technical_hold','feedback_requested','waiting_peer','waiting_source','goal_reached') for r in data['lanes'])
        window = data.get('collection_window', {})
        if drained and window.get('status') in ('armed', 'running', 'draining'):
            window.update(status='drained', drained_at=stamp())
            write(LEDGER, data)
        write(LIVE / 'state.json', dict(dataset=data['dataset'], phase=phase(data['completed']),
                                        collection_window=window, skill_experiment=public_experiment(data),
                                        draining=draining, drained=drained, updated_at=stamp(),
                                        branch_decision=({k: decision[k] for k in ('branch_round', 'at', 'outcome', 'runs')}
                                                         if (decision := (data.get('branch_decisions') or [None])[-1]) else None),
                                        lanes=states, completed=[public_branch_row(r) for r in data['completed'] if not groups.technical_only(r)]))
        time.sleep(2)


if __name__ == '__main__':
    main()
