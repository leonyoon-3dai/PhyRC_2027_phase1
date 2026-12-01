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
from participant.collection.atlas import MILESTONES, TRIAL_BUDGET, VERSION, failure_mode
from tools.review_wide_media import wide_clip, wide_panel
from tools.segment_review import Conflict, control_state, get_segment, request_intervention, submit_feedback, validate_direction
from PIL import Image

OUT = ROOT / 'output'
ATLAS = OUT / 'atlas'
LIVE = OUT / 'atlas-live'
LEDGER = ATLAS / 'campaign.json'
PYTHON = ROOT / '.venv/bin/python'
MODEL, EFFORT = 'gpt-6.2-astra', 'ultra'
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


def run_id(demo, attempt):
    return f'atlas-demo{demo:04d}-a{attempt:02d}'


def fresh(side, demo, method, goal, attempt=1):
    seed = 240 if demo in (9, 10) else 43 + 97 * max(0, (demo - 3) // 2)
    return dict(lane=side, demo=demo, attempt=attempt, run_id=run_id(demo, attempt), method=method,
                goal=goal, seed=seed, status='queued', reason=None,
                method_version=VERSION,
                started_at=None, updated_at=stamp(), model=MODEL, effort=EFFORT)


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
        else:
            cmd += ['--parent', str(OUT / row['source_report'])]
        (spec / 'task.txt').write_text(f"{row.get('source_kind', 'snapshot')} {row['source_run']} "
                                      f"at {row['source_checkpoint_step']}; {row['continuation_method']}.\n")
        env = dict(os.environ, PYTHONPATH='.:src/PhyRC_Sim')
        with (spec / 'client.log').open('xb') as log:
            child = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                     stderr=subprocess.STDOUT, start_new_session=True)
        row.update(pid=child.pid, started_at=stamp(), status='starting', updated_at=stamp())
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
           '--max-steps', str(TRIAL_BUDGET), '--model-timeout', '180', '--checkpoint-step', 'finish',
           '--gpt-task-prompt', str(spec / 'task.txt'), '--atlas-goal', row['goal']]
    with (spec / 'client.log').open('xb') as log:
        child = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                 stderr=subprocess.STDOUT, start_new_session=True)
    row.update(pid=child.pid, started_at=stamp(), status='starting', updated_at=stamp())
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
                verified_stage=state.get('verified_stage'), updated_at=state.get('updated_at') or row['updated_at'],
                diagnostic=state.get('diagnostic'), actor_calls=state.get('actor_calls', state.get('decision_count', 0)),
                plan='검증된 자세 복원 · 다음 착의 단계 연습', stop_conditions='다음 단계 정착 · 지지 이탈 · 판독 불확실 · 연습 예산 소진')
    if row['status'] in ('starting', 'running') and state:
        info['status'] = 'running' if frame else 'starting'
        info['activity'] = state.get('activity') or state.get('status')
    if row.get('branch_round'):
        info.update(branch_review_fields(state))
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
                    info['observation']=state['plan_hold'].get('evidence') or '현재 자세를 유지하고 원본 화면을 독립적으로 다시 판독 중'
                    info['next_plan']='같은 장면에서 안전한 다음 당김을 확인한 뒤 재개'
        info['plan'] = (f"원본 {row['source_checkpoint_step']}전이까지 행동 재생 후 분기"
                        if row['source_kind'] == 'seed_prefix' else f"물리 슬롯 {row['source_checkpoint_step']}전이 복원 후 분기")
        if row.get('continuity_source'):
            info['plan']=f"{row['source_run']}의 마지막 물리 슬롯 {row['source_checkpoint_step']}전이 복원 · 양쪽 지지 확인 후 계속"
        if prefix and not (folder / 'frames/000000.jpg').is_file():
            info.update(activity=f"원본 행동 재생 {prefix_step}/{row['source_checkpoint_step']}", status=row['status'])
            if frame and row['status'] in ('running', 'starting'):
                info['status'] = 'running'
    return public_branch_row(info)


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
    if not report or report.get('origin') != 'astra_ultra':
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
                        help='Resume a held lane with public-camera guidance')
    migration = parser.add_mutually_exclusive_group()
    migration.add_argument('--drain', action='store_true', help='Gracefully close and validate both lanes, waiting for completion')
    migration.add_argument('--next-pair', action='store_true', help='Prepare the matched Atlas 3/4 pair once after a full drain; stop supervisor first')
    migration.add_argument('--activate-recovery', action='store_true', help='Release legacy routine feedback waits under the new policy; stop supervisor first')
    migration.add_argument('--continue-until-feedback', action='store_true',
                           help='Disarm the current timed cutoff and collect until an operator requests a drain')
    migration.add_argument('--collect-for-minutes', type=int, metavar='N',
                           help='Arm a timed session beginning at the first new fresh v4 launch')
    migration.add_argument('--resume', action='store_true', help='Allow allocation after a planned shutdown')
    migration.add_argument('--set-pair-sources', type=Path, nargs=2, metavar=('LEFT','RIGHT'), help='Stage a donor for each unstarted or zero-motion drained lane')
    migration.add_argument('--activate-branches', action='store_true', help='Regroup the drained archive and stage G3 round one')
    migration.add_argument('--activate-groups', action='store_true', help='Enable Group 3 under the stopped supervisor lock')
    migration.add_argument('--prefer-checkpoint', nargs=3, metavar=('RUN','GATE','STEP'),
                           help='Prefer this independently validated source once for a future right segment')
    args = parser.parse_args()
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
    if args.feedback:
        side, direction = args.feedback
        if side not in SIDES or not direction.strip() or len(direction) > 1500:
            parser.error('Specify left/right and a short public-camera instruction.')
        try:
            validate_direction(direction)
        except ValueError as exc:
            parser.error(str(exc))
        row = next(r for r in read(LEDGER)['lanes'] if r['lane'] == side)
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
        before = json.dumps(data)
        states = []
        for i, row in enumerate(data['lanes']):
            # Projection/verification of one lane can span the deadline for the other.
            update_window(data)
            draining = DRAIN.exists()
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
            if (row['status'] == 'queued' and not draining and not (ATLAS / 'defer-launch').exists()
                    and continuation_ready(row, data['completed'])):
                if shutil.disk_usage(OUT).free < 15 * 1024**3:
                    row.update(status='technical_hold', reason='저장 공간 15 GiB 미만')
                else:
                    update_window(data)
                    draining = DRAIN.exists()
                    if not draining:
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
                    if row.get('source_restore_rejected') and not draining:
                        from participant.ops.atlas_branch_source import read_source
                        alternate=branches.retry_failed_start(data,row,OUT,fresh,read_source,stamp)
                    if alternate is not None:
                        data['lanes'][i]=alternate
                    elif groups.technical_only(row) and not draining:
                        new = branches.retry(row, run_id, stamp, time.time())
                        data['lanes'][i] = new
                    else:
                        data['lanes'][i] = dict(row, status='waiting_peer')
                else:
                    data['lanes'][i] = successor(row, data['completed'])
                    prepare_queued(data, data['lanes'][i])
                write(LEDGER, data)
                info = project(data['lanes'][i])
            states.append(info)
        if (not DRAIN.exists() and data.get('group_protocol') == groups.PAIRED_PROTOCOL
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
