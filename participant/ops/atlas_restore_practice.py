"""Verify an Atlas start state in an isolated, unscored Isaac Sim instance."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

import h5py
import numpy as np
from PIL import Image

from participant.collection.atlas import CAMERAS, GATES
from participant.collection.checkpoint import sha256, verify_checkpoint
from participant.collection.codex_actor import Actor, DEFAULT_MODEL, SOL_MODEL, project_binary
from participant.collection.codex_client import Simulator
from participant.collection.continuation import iter_action_chunks, load_replay_prefix
from participant.collection.physics_profile import (
    CHECKPOINT_2, CHECKPOINT_3, friction_environment, verify_checkpoint3_material_sources,
)
from participant.collection.segment_frames import write_boundary

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'output'
PRACTICE = OUT / 'atlas-practice'
LANE = 'atlas-practice'
RUN = re.compile(r'atlas-demo[0-9]{4,}-a[0-9]{2,}')
POSE_FIELDS = ('base_pose_world', 'grasp_pose_base', 'gripper_close_command')
# In metres. Two-centimetre drift is substantial at a garment edge. The camera
# reviewer must additionally see a matching, retained contact on that same edge.
MAX_RESTORE_DRIFT_M = .020
MIN_PROBE_TRAVEL_M = .001
FINAL = ('validated', 'lost', 'uncertain')
VERDICTS = ('retained', 'lost', 'uncertain')
SETTLE_BLOCK = 5
MAX_EXTRA_NEUTRAL = 60
REVIEW_SCHEMA = {
    'type': 'object', 'additionalProperties': False,
    'properties': {
        'same_contact': {'type': 'string', 'enum': list(VERDICTS)},
        'after_motion': {'type': 'string', 'enum': list(VERDICTS)},
        'views': {'type': 'array', 'items': {'type': 'string', 'enum': list(CAMERAS)}},
        'evidence': {'type': 'string'},
    },
    'required': ['same_contact', 'after_motion', 'views', 'evidence'],
}


def now():
    return datetime.now(timezone.utc).isoformat()


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    tmp.replace(path)


def out_path(path):
    return '/output/' + path.relative_to(OUT).as_posix()


def pose(source):
    return {k: np.asarray(source[k], dtype=bool if k == 'gripper_close_command' else float).reshape(2, -1)
            for k in POSE_FIELDS}


def recorded_pose(observation):
    return {k: v.tolist() for k, v in pose(observation).items()}


def pose_change(before, after):
    a, b = pose(before), pose(after)
    changes = {}
    for name in POSE_FIELDS[:2]:
        if a[name].shape != (2, 7) or b[name].shape != (2, 7) or not (
                np.isfinite(a[name]).all() and np.isfinite(b[name]).all()):
            raise ValueError('invalid public robot pose')
        changes[name + '_translation_m'] = np.linalg.norm(b[name][:, :3] - a[name][:, :3], axis=1).tolist()
        qa, qb = a[name][:, 3:], b[name][:, 3:]
        alignment = np.abs(np.sum(qa * qb, axis=1) / (np.linalg.norm(qa, axis=1) * np.linalg.norm(qb, axis=1)))
        changes[name + '_rotation_deg'] = np.rad2deg(2 * np.arccos(np.clip(alignment, 0, 1))).tolist()
    changes['grip_intent_matches'] = np.array_equal(a['gripper_close_command'], b['gripper_close_command'])
    changes['grasp_lift_m'] = (b['grasp_pose_base'][:, 2] - a['grasp_pose_base'][:, 2]).tolist()
    return changes


def matching_pose_change(current, archived):
    """Check pose changes while allowing machine roundoff in derived angles."""
    if not isinstance(archived, dict) or current.keys() != archived.keys():
        return False
    for key, value in current.items():
        recorded = archived[key]
        if key.endswith('_rotation_deg'):
            if (not isinstance(recorded, list) or len(recorded) != len(value)
                    or not all(type(b) in (float, int) and math.isclose(a, b, rel_tol=0., abs_tol=1e-10)
                               for a, b in zip(value, recorded, strict=True))):
                return False
        elif value != recorded:
            return False
    return True


def lift_state(obs):
    measured = np.asarray(obs['joint_position']).reshape(2, 13)[:, 3]
    target = np.asarray(obs['controller_target']).reshape(2, 9)[:, 0]
    return dict(position_m=measured.tolist(), velocity_m_s=np.asarray(obs['joint_velocity']).reshape(2, 13)[:, 3].tolist(),
                target_m=target.tolist(), target_residual_m=(target - measured).tolist())


def within_pose_limit(reset):
    return (reset['grip_intent_matches'] and max(reset['base_pose_world_translation_m'] +
            reset['grasp_pose_base_translation_m']) <= MAX_RESTORE_DRIFT_M and max(
            reset['base_pose_world_rotation_deg'] + reset['grasp_pose_base_rotation_deg']) <= 5)


def needs_conditioning(parent):
    return (parent.get('status') == 'uncertain' and parent.get('review', {}).get('same_contact') == 'retained'
            and parent['review'].get('after_motion') == 'retained' and bool(parent.get('reset_drift'))
            and not within_pose_limit(parent['reset_drift']))


def classify(review, reset, movement, support, *, min_views=2):
    verdicts = (review['same_contact'], review['after_motion'])
    if any(v not in VERDICTS for v in verdicts) or not review['evidence'].strip():
        raise ValueError('invalid independent practice review')
    if 'lost' in verdicts:
        return 'lost'
    views = set(review['views'])
    if len(views) < min_views or not views <= set(CAMERAS) or 'uncertain' in verdicts:
        return 'uncertain'
    if not within_pose_limit(reset):
        return 'uncertain'
    lifts = [dz for dz, commanded in zip(movement['grasp_lift_m'], support) if commanded]
    return 'validated' if lifts and min(lifts) >= MIN_PROBE_TRAVEL_M else 'uncertain'


def resources():
    gpu = subprocess.check_output(['nvidia-smi', '--query-gpu=uuid,memory.free',
                                   '--format=csv,noheader,nounits'], text=True).splitlines()[0]
    uuid, free = gpu.split(', ')
    mem = next(int(l.split()[1]) for l in Path('/proc/meminfo').read_text().splitlines()
               if l.startswith('MemAvailable:')) / 1024
    load = os.getloadavg()[0]
    return dict(uuid=uuid, gpu_free_mib=int(free), ram_free_mib=round(mem),
                cpu_load_1min=round(load, 2), cpu_count=len(os.sched_getaffinity(0)))


def has_headroom(room):
    return (room['gpu_free_mib'] >= 16 * 1024 and room['ram_free_mib'] >= 18 * 1024
            and room['cpu_load_1min'] < room['cpu_count'])


class WindowClosed(RuntimeError):
    """The automatic scheduler has reached an operator-requested stop."""


def check_window():
    if os.environ.get('PHYRC_ATLAS_AUTOMATIC_PRACTICE') != '1':
        return
    ledger = OUT / 'atlas/campaign.json'
    if (ledger.parent / 'drain.json').exists():
        raise WindowClosed('campaign_drain_requested')
    if not ledger.is_file():
        raise WindowClosed('waiting_for_campaign_ledger')
    window = read(ledger).get('collection_window', {})
    if not window:
        raise WindowClosed('waiting_for_collection_window')
    if window.get('status') != 'running':
        raise WindowClosed('collection_window_' + str(window.get('status', 'unknown')))
    if window.get('mode') == 'until_feedback' and 'deadline_at' in window and window['deadline_at'] is None:
        return
    if not window.get('deadline_at'):
        raise WindowClosed('collection_window_missing_deadline')
    if datetime.now(timezone.utc) >= datetime.fromisoformat(window['deadline_at']):
        raise WindowClosed('collection_window_elapsed')


def fresh_physics_busy():
    ledger = OUT / 'atlas/campaign.json'
    if not ledger.exists():
        return False
    for row in read(ledger).get('lanes', []):
        run = row.get('run_id', '')
        if not RUN.fullmatch(run):
            continue
        capture = (OUT / 'atlas-continuations' / run / 'rollout' if row.get('start_mode') == 'checkpoint'
                   else OUT / 'collections' / run)
        log = capture / 'operator.jsonl'
        if not log.is_file() or time.time() - log.stat().st_mtime > 100:
            continue
        with log.open('rb') as stream:
            stream.seek(max(0, log.stat().st_size - 8192))
            lines = stream.read().splitlines(keepends=True)
        complete = [line for line in lines if line.endswith(b'\n')]
        if complete:
            event = json.loads(complete[-1])
            if event.get('event') == 'request_accepted' and event.get('request', {}).get('tool') == 'act':
                return True
    return False


def wait_for_fresh(report):
    """Give foreground simulator actions priority over practice physics work."""
    started = time.monotonic()
    check_window()
    while fresh_physics_busy():
        check_window()
        if time.monotonic() - started >= 300:
            raise TimeoutError('fresh physics occupied the GPU for five minutes')
        time.sleep(1)
    waited = time.monotonic() - started
    report['yielded_to_fresh_wall_s'] = round(report.get('yielded_to_fresh_wall_s', 0) + waited, 2)
    check_window()


def prepare(gpu, lane_name=LANE, *, physics_profile=CHECKPOINT_2):
    """Prepare an isolated study lane with its explicit official physics settings."""
    friction = friction_environment(physics_profile)
    os.environ['PHYRC_STUDY_LANE'] = lane_name
    os.environ['PHYRC_STUDY_GPU_UUID'] = gpu
    for name in tuple(os.environ):
        if name.startswith(('STRETCH4_', 'HUMAN_', 'BOX_', 'ROBOT_', 'ROBOT1_', 'ROBOT2_')) or name == 'GARMENT_X_OFFSETS':
            del os.environ[name]
    os.environ.update(friction)
    lane = ROOT / '.runtime/study-lanes' / lane_name
    material = Path('PhyRC_Sim/Env_Config/Garment/ZeroSceneFriction.py')
    official_material = ROOT / 'src' / material
    with (ROOT / 'cache/runtime.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        if not lane.is_dir():
            lane.parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=lane.parent) as staging:
                target = Path(staging) / lane_name
                target.mkdir()
                for name in ('PhyRC_Sim', 'RCareWorld-2.0'):
                    subprocess.run(['cp', '-a', '--reflink=auto', str(ROOT / '.runtime' / name) + '/.',
                                    str(target / name)], check=True)
                if physics_profile == CHECKPOINT_3:
                    shutil.copy2(official_material, target / material)
                    verify_checkpoint3_material_sources(target / 'PhyRC_Sim')
                target.rename(lane)
        elif physics_profile == CHECKPOINT_3:
            verify_checkpoint3_material_sources(lane / 'PhyRC_Sim')


def open_source(run, gate, historical):
    if not RUN.fullmatch(run) or gate not in GATES:
        raise ValueError('invalid Atlas run or gate')
    trace = OUT / 'operator-traces' / run
    record = read(trace / 'replay-checkpoints.json').get('milestones', {}).get(gate, {})
    if record.get('status') != 'saved' and not historical:
        raise ValueError('no captured milestone at this gate')
    step = record.get('settled_step')
    for line in (trace / 'decisions.jsonl').read_bytes().splitlines(keepends=True):
        if not line.endswith(b'\n'):
            continue
        item = json.loads(line)
        if (item.get('type') == 'atlas_probe' and item.get('gate') == gate and item.get('verdict') == 'retained'
                and len(set(item.get('views', [])) & set(CAMERAS)) >= 2
                and (step is None or item['settled_step'] == step)):
            return trace, record, item
    raise ValueError('no matching retained, independent public-camera probe')


def panel(folder, name, obs, step):
    write_boundary(folder, {'rgb': np.asarray(obs['rgb'], dtype=np.uint8)}, step)
    (folder / f'{step:06d}.jpg').replace(folder / name)


@contextmanager
def simulation(folder, label, group, horizon, options=(), *, guided=False, model=None, prompt=None, prefix=False, terminal=False):
    # The simulator's container uses a different UID, with this process's group.
    dest = folder / label
    folder.chmod(0o770)
    prompt = prompt or 'Isolated unscored slot practice.'
    # Match fresh collection: Kit also sees native argv, including text that
    # Python's own sys.argv isolation has already removed.
    if model:
        prompt_file = folder / (label + '-prompt.txt')
        with prompt_file.open('x', encoding='utf-8') as stream:
            os.fchmod(stream.fileno(), 0o640)
            stream.write(prompt)
        prompt_option = ['--prompt-file', out_path(prompt_file)]
    else:
        prompt_option = ['--prompt', prompt]
    entry = '/scripts/collect_atlas_branch.py' if prefix or terminal else '/scripts/collect_operator.py'
    # Paired control may need two independent 240s reads followed by a 240s actor turn and one correction.
    # Leave 180s for provisioning and serialization inside the simulator's zero-physics waiting interval.
    input_timeout = 1200 if terminal else 420
    command = ['./run.sh', 'python', '-X', 'faulthandler', entry,
               '--output', out_path(dest), '--source', 'gpt' if model else 'integration_test', '--source-group', group,
               '--model-id', model or 'trusted-bounded-practice-probe', *prompt_option,
               '--input-timeout', str(input_timeout), '--max-steps', str(horizon), *options]
    if terminal:
        command += ['--branch-terminal-folder', out_path(folder)]
    if model:
        command += ['--gpt-only', '--close-on-disconnect']
    elif guided:
        command += ['--user-guided']
    with (folder / (label + '-simulator.log')).open('x') as log:
        request_timeout = 1800 if prefix else 240
        # Cold concurrent Isaac lanes can take longer to initialize than a running command.
        sim = Simulator(command, ROOT, log, timeout_s=600 if terminal and not prefix else request_timeout)
        finished = False
        initialized = False
        try:
            ready = sim.receive()
            sim.timeout_s = request_timeout
            if ready.get('ready') is not True or sim.observation_step != 0:
                raise RuntimeError('isolated collector missed its reset acknowledgement')
            initialized = True
            try:
                yield sim, ready['observation']
            finally:
                if sim.pending_request is None and sim.process.poll() is None:
                    sim.dispatch('finish_episode')
                    finished = True
        finally:
            # A practice collector using HOLD preserves itself on EOF by design.
            # If transport failed, signal only our new foreground Docker CLI so
            # the container can flush and close, without sending an ambiguous action.
            if guided and (not initialized or not finished) and sim.process.poll() is None:
                sim.process.terminate()
            code = sim.close()
        # The recorder deliberately marks a closed zero-transition episode incomplete. A real READY and
        # clean zero-step finish still carry their own physical boundary and the original review outcome.
        no_transitions=((terminal or (prefix and guided)) and code==1 and finished and sim.observation_step==0
                        and (dest/'capture.json').is_file() and read(dest/'capture.json').get('termination_reason')=='operator_finished')
        if code != 0 and not no_transitions:
            raise RuntimeError(f'isolated collector exited {code}')


class Unsettled(RuntimeError):
    pass


def settle_candidate(sim, initial, report, *, expected_grips=None):
    """Wait for two quiet public-pose windows in this practice replay only."""
    previous = initial
    quiet = 0
    report['conditioning'] = []
    for _ in range(MAX_EXTRA_NEUTRAL // SETTLE_BLOCK):
        start = sim.observation_step
        wait_for_fresh(report)
        result = sim.dispatch('act', {'action': np.zeros((2, 9)).tolist(), 'steps': SETTLE_BLOCK})
        if not result.get('active') or sim.observation_step != start + SETTLE_BLOCK:
            raise RuntimeError('conditioning boundary was not acknowledged')
        obs = result['observation']
        if expected_grips is not None and not np.array_equal(pose(obs)['gripper_close_command'], expected_grips):
            raise Unsettled('gripper intent changed during neutral conditioning')
        travel = pose_change(previous, obs)['grasp_pose_base_translation_m']
        lift_speed = np.asarray(obs['joint_velocity']).reshape(2, 13)[:, 3].tolist()
        quiet = quiet + 1 if max(travel) <= .003 and max(abs(v) for v in lift_speed) <= .015 else 0
        report['conditioning'].append(dict(step=sim.observation_step, pad_travel_m=travel,
                                           lift_speed_m_s=lift_speed, quiet_blocks=quiet))
        if quiet >= 2:
            return obs
        previous = obs
    raise Unsettled('no pair of quiet 5-step windows within 60 neutral practice steps')


def apply_prefix(sim, actions, obs, report):
    for chunk in iter_action_chunks(actions, max_steps=5):
        wait_for_fresh(report)
        obs = sim.dispatch('act', {'action': chunk.action.tolist(), 'steps': chunk.steps})['observation']
        if sim.observation_step != chunk.end_step:
            raise RuntimeError('action replay stopped at a different boundary')
    return obs


def replay_slot(folder, run, gate, step, data, *, training=None, source_root=ROOT):
    if training:
        from participant.ops.atlas_gate_practice import verified_actions
        parent, original, actions, original_pose = verified_actions(training)
        if len(actions) != step or original['target'] != gate:
            raise ValueError('practice trajectory has inconsistent goal or length')
        group = parent['source_run']
        opts = ('--initial-slot', parent['slot_path'])
        data['replay_lineage'] = dict(resume_kind='verified_practice_actions', parent_slot_sha256=parent['slot_sha256'],
                                      source_report_sha256=sha256(training), actions_sha256=original['actions_sha256'],
                                      transitions=len(actions))
    else:
        replay = load_replay_prefix(source_root, run, step)
        actions, group = replay.actions, replay.trusted_metadata['source_group']
        opts = ('--nearest-table', '--reset-seed', str(replay.trusted_metadata['reset_seed']))
        data['replay_lineage'] = replay.public_lineage
        policy = replay.trusted_metadata['source_capture'] / 'policy.hdf5'
        with h5py.File(policy, 'r') as src:
            endpoint = src['data/' + replay.public_lineage['source_episode'] + '/next_obs']
            original_pose = {k: endpoint[k][step - 1] for k in POSE_FIELDS}
    stabilize = data['source_kind'] in ('stabilized_replay_slot', 'stabilized_earned_slot')
    horizon = step + (MAX_EXTRA_NEUTRAL if stabilize else 0) + 1
    wait_for_fresh(data)
    with simulation(folder, 'replay', group, horizon, opts, guided=True) as (sim, obs):
        if training and not within_pose_limit(pose_change(parent['public_pose']['reference'], obs)):
            raise Unsettled('source practice restore exceeded its pose limit before replay')
        obs = apply_prefix(sim, actions, obs, data)
        data['original_to_replayed'] = pose_change(original_pose, obs)
        if stabilize and not within_pose_limit(data['original_to_replayed']):
            raise Unsettled('replayed gate exceeded its reference pose limit before conditioning')
        if stabilize:
            panel(folder, 'precondition.jpg', obs, step)
            obs = settle_candidate(sim, obs, data)
        capture_step = sim.observation_step
        key = f'milestone-{gate}-{capture_step:06d}'
        sim.dispatch('hold', {'hold_id': key, 'reason': 'unscored practice slot provenance'})
        receipt = sim.dispatch('save_checkpoint', {'key': key})['checkpoint']
        if receipt['observation_step'] != capture_step or receipt['simulation_time_s'] != obs['simulation_time_s']:
            raise RuntimeError('replayed slot boundary differs')
        panel(folder, 'replayed.jpg', obs, capture_step)
    if stabilize:
        data['original_to_conditioned'] = pose_change(original_pose, obs)
    return receipt, pose(obs) if stabilize else original_pose, original_pose


def condition_physical_slot(folder, run, gate, parent, report):
    """Load the named physical parent, then save a quiet descendant on its local clock."""
    slot = OUT/Path(parent['slot_path']).relative_to('/output')
    receipt = verify_checkpoint(slot, source_group=run)
    if receipt['slot_sha256'] != parent['slot_sha256'] or receipt['observation_step'] != parent['checkpoint_step']:
        raise ValueError('Original physical parent no longer matches its registered receipt')
    original = parent['public_pose']['original']
    grips = pose(original)['gripper_close_command']
    if gate == 'carried_to_hands' and not grips.all():
        raise Unsettled('hand waypoint requires the two original supported grippers')
    report.update(parent_slot_sha256=receipt['slot_sha256'],parent_checkpoint_step=receipt['observation_step'],
                  parent_slot_receipt_sha256=sha256(slot.parent/'receipt.json'),conditioning_start_step=0,
                  conditioning_kind='neutral_after_physical_slot_restore')
    wait_for_fresh(report)
    with simulation(folder,'replay',run,MAX_EXTRA_NEUTRAL+1,('--initial-slot',parent['slot_path']),guided=True) as (sim,initial):
        if sim.observation_step != 0 or not np.array_equal(pose(initial)['gripper_close_command'],grips):
            raise Unsettled('physical parent reset did not preserve the original grip intents at step zero')
        report['parent_restore_repeatability'] = pose_change(parent['public_pose']['restored'],initial)
        panel(folder,'precondition.jpg',initial,0)
        settled = settle_candidate(sim,initial,report,expected_grips=grips)
        step = sim.observation_step
        key = f'milestone-{gate}-{step:06d}'
        sim.dispatch('hold',{'hold_id':key,'reason':'quiet descendant of registered physical slot'})
        child = sim.dispatch('save_checkpoint',{'key':key})['checkpoint']
        if child['observation_step'] != step or child['simulation_time_s'] != settled['simulation_time_s']:
            raise ValueError('Derived slot boundary differs from its held observation')
        panel(folder,'replayed.jpg',settled,step)
        report.update(conditioning_steps=step,original_to_conditioned=pose_change(original,settled))
        return child,pose(settled),original


def probe_slot(folder, run, record, evidence, report, *, training=None, source_root=ROOT, source_frame=None, candidate=None):
    gate, step = evidence['gate'], evidence['settled_step']
    frame_dir = training.parent / 'frames' if training else OUT / 'operator-traces' / run / 'segment-frames'
    shutil.copyfile(source_frame or frame_dir / f'{step:06d}.jpg', folder / 'source.jpg')
    direct = report['source_kind'] in ('captured_slot', 'earned_practice_slot')
    if direct:
        receipt = record['receipt']
        source_pose = original_pose = record['public_pose']
    elif candidate is not None:
        receipt, source_pose, original_pose = candidate
    else:
        receipt, source_pose, original_pose = replay_slot(folder, run, gate, step, report, training=training, source_root=source_root)
    slot = Path(receipt['slot_path']).relative_to('/output')
    expected_parent = (training.parent / 'rollout' if training else OUT / 'collections' / run) if direct else folder / 'replay'
    expected_step = report['conditioning'][-1]['step'] if report.get('conditioning') else step
    if ((OUT / slot).parent.parent != expected_parent / 'checkpoints' or receipt['source_group'] != run
            or verify_checkpoint(OUT / slot, source_group=run) != receipt or receipt['observation_step'] != expected_step):
        raise ValueError('practice source slot failed lineage verification')
    report.update(slot_sha256=receipt['slot_sha256'], slot_path=receipt['slot_path'], checkpoint_step=expected_step,
                  slot_receipt_sha256=sha256((OUT / slot).parent / 'receipt.json'),
                  registration_reference='new_conditioned_boundary' if report.get('conditioning') else 'original_boundary')
    wait_for_fresh(report)
    with simulation(folder, 'restored', run, 8, ('--initial-slot', receipt['slot_path'])) as (sim, initial):
        panel(folder, 'restored.jpg', initial, 0)
        drift = pose_change(source_pose, initial)
        report['original_source_to_restored'] = pose_change(original_pose, initial)
        report['within_original_pose_limit'] = bool(within_pose_limit(report['original_source_to_restored']))
        report['public_pose'] = dict(original=recorded_pose(original_pose), reference=recorded_pose(source_pose),
                                     restored=recorded_pose(initial))
        # Standardized short lift on the source's supporting grippers. Neutral
        # jaw commands preserve the restored intent and cannot re-acquire a lost grasp.
        support = pose(source_pose)['gripper_close_command'].ravel()
        robots = support.copy()
        if gate == 'first_supported_grasp' and evidence.get('proof_robot') in (0, 1):
            robots[:] = False
            robots[evidence['proof_robot']] = True
        elif not np.any(robots):
            # In later seating stages the garment may already rest on the body.
            # Move the empty pads and check whether the recorded garment stays put.
            robots[:] = True
        lift = np.zeros((2, 9))
        lift[robots, 3] = .20
        wait_for_fresh(report)
        result = sim.dispatch('act', {'action': lift.tolist(), 'steps': 5})
        if sim.observation_step != 5 or not result.get('active'):
            raise RuntimeError('restored lift boundary not acknowledged')
        panel(folder, 'moved.jpg', result['observation'], 5)
        movement = pose_change(initial, result['observation'])
        report['public_pose']['after_lift'] = recorded_pose(result['observation'])
        wait_for_fresh(report)
        result = sim.dispatch('act', {'action': np.zeros((2, 9)).tolist(), 'steps': 2})
        if sim.observation_step != 7 or not result.get('active'):
            raise RuntimeError('restored neutral boundary not acknowledged')
        panel(folder, 'settled.jpg', result['observation'], 7)
        report['public_pose']['after_neutral'] = recorded_pose(result['observation'])
    with np.load(folder / 'restored/slot_reset/before_settle.npz', allow_pickle=False) as pre:
        report['restore_settling'] = dict(before=lift_state(pre), after=lift_state(initial),
                saved_to_before_settle=pose_change(source_pose, pre),
                before_to_after_settle=pose_change(pre, initial))
    report.update(reset_drift=drift, probe_motion=movement, probe_action=lift.tolist(),
                  source_grip_intent=support.tolist(),
                  probe_steps=5, neutral_steps=2, reset_settle_control_ticks=90,
                  resources_after_sim=resources())
    names = ['source.jpg', 'restored.jpg', 'moved.jpg', 'settled.jpg']
    if not direct:
        names.append('replayed.jpg')
    if report.get('conditioning'):
        names.append('precondition.jpg')
    report['public_frame_sha256'] = {name: sha256(folder / name) for name in names}


MODEL_TIMEOUT_S = 240
REVIEW_MODEL = DEFAULT_MODEL


def recorded_model_matches(report, item=None):
    """Accept historical Sol evidence only when the recorded identities agree."""
    if item is None:
        return (report.get('model') in (DEFAULT_MODEL, SOL_MODEL)
                and report.get('review_model') == report['model'])
    model = item.get('model')
    return (model in (DEFAULT_MODEL, SOL_MODEL) and report.get('model', model) == model
            and report.get('review_model', model) == model)


def make_actor(runtime, *, model=REVIEW_MODEL):
    binary = project_binary(ROOT)
    return Actor(runtime, model=model, effort='ultra', timeout_s=MODEL_TIMEOUT_S, binary_path=binary)


def review_frames(folder, runtime, report):
    names = ['source.jpg']
    labels = ['A original retained source boundary']
    if 'precondition.jpg' in report['public_frame_sha256']:
        names.append('precondition.jpg')
        labels.append('replayed original boundary before extra neutral settling')
    if 'replayed.jpg' in report['public_frame_sha256']:
        names.append('replayed.jpg')
        labels.append('action replay at the actual saved slot, including any extra neutral settling')
    names += ['restored.jpg', 'moved.jpg', 'settled.jpg']
    labels += ['restored approximate slot after 90 control ticks of physics', 'after 5-step lift test',
               'after 2 neutral settling steps']
    min_views = report.get('limits',{}).get('min_cameras',2)
    if report.get('conditioning_kind') == 'neutral_after_physical_slot_restore':
        labels[names.index('precondition.jpg')] = 'actual parent slot restored at local step zero'
        labels[names.index('replayed.jpg')] = 'newly saved local boundary after neutral conditioning'
    prompt = (f'Compare these five-view PUBLIC camera panels in order: {", ".join(labels)}. '
              f'Criterion: {GATES[report["gate"]]} For same_contact, check if the original source, any action replay, '
              'and restored boundary show the SAME tracked cloth and body/pad relationship. For after_motion, '
              'judge whether that relationship persists through the test lift and relaxation. Distinguish a held '
              'fold from a corner on the table or a closed empty pad. Use retained only with positive visible '
              f'evidence from at least {min_views} named camera views; uncertain for insufficient viewpoint or motion; '
              'lost for a visible failure. Describe the observations in Korean.')
    # Actor receives only actual JPGs converted to PNG, never paths, slots, state, or scores.
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        images = []
        for name in names:
            png = Path(tmp) / Path(name).with_suffix('.png')
            with Image.open(folder / name) as img:
                img.save(png)
            images.append(png)
        actor = make_actor(runtime / 'reviewer')
        try:
            review = actor.invoke(prompt, images, REVIEW_SCHEMA)['decision']
        finally:
            actor.close()
    report['review'] = review
    status = classify(review, report['reset_drift'], report['probe_motion'], np.asarray(report['probe_action'])[:, 3] > 0,min_views=min_views)
    from participant.ops.atlas_continuation import target_for, slot_wrist_review
    if status == 'validated' and report['gate'] != 'carried_to_hands' and target_for(report['gate']):
        report['wrist_restore_proof'] = slot_wrist_review(folder, runtime, report)
    return status


def intact_frames(folder, prior, record, evidence, *, stabilize=False):
    names = {'source.jpg', 'restored.jpg', 'moved.jpg', 'settled.jpg'}
    if record.get('status') != 'saved' or stabilize:
        names.add('replayed.jpg')
    if stabilize:
        names.add('precondition.jpg')
    hashes = prior.get('public_frame_sha256', {})
    return (prior.get('public_source_review') == evidence and set(hashes) == names
            and 'grasp_lift_m' in prior.get('probe_motion', {})
            and (stabilize or record.get('status') != 'saved' or record['receipt']['slot_sha256'] == prior.get('slot_sha256'))
            and all((folder / name).is_file() and not (folder / name).is_symlink()
                    and sha256(folder / name) == hashes[name] for name in names))


def verify(run, gate, *, historical=False, stabilize=False, training=None, direct_captured=False):
    if direct_captured and (not stabilize or historical or training):
        raise ValueError('direct physical conditioning requires a saved fresh source and stabilize')
    if training:
        if training.parent.parent == OUT / 'atlas-continuations':
            from participant.ops.atlas_gate_practice import verified_actions
            verified_actions(training)
        result = read(training)
        evidence, receipt = result['last_review'], result['acquired_checkpoint']
        step = result['acknowledged_steps']
        if (result['status'] != 'retained' or result.get('capture_qc') is not True or result['source_run'] != run
                or result['target'] != gate or evidence.get('gate') != gate or evidence.get('verdict') != 'retained'
                or evidence['settled_step'] != step or len(set(evidence['views']) & set(CAMERAS)) < 2
                or sha256(training.parent / 'frames' / f'{step:06d}.jpg') != result['acquired_reference_sha256']):
            raise ValueError('invalid achieved practice gate or public frame lineage')
        record = dict(status='saved', receipt=receipt, public_pose=result['acquired_public_pose'])
        folder = PRACTICE / run / f"earned-{gate}-{receipt['slot_sha256'][:16]}"
    else:
        _, record, evidence = open_source(run, gate, historical)
        step = evidence['settled_step']
        folder = PRACTICE / run / f'{gate}-{step:06d}'
    if stabilize:
        parent = read(folder / 'report.json')
        if not needs_conditioning(parent):
            raise ValueError('conditioning needs a previously reviewed, pose-uncertain original slot')
        parent_path = folder/'report.json'
        previous = folder/'stabilized/report.json'
        registered = read(previous) if previous.is_file() else {}
        if registered.get('source_kind') == 'stabilized_captured_slot':
            direct_captured = True
        elif direct_captured and registered.get('source_kind'):
            raise ValueError('This canonical child already records a different stabilization method')
        if direct_captured:
            if (record.get('status') != 'saved' or parent.get('source_kind') != 'captured_slot'
                    or parent['slot_sha256'] != record['receipt']['slot_sha256']
                    or parent['checkpoint_step'] != step or parent['public_source_review'] != evidence):
                raise ValueError('Direct conditioning requires matching original slot and independent source evidence')
        folder = folder / 'stabilized'
    path = folder / 'report.json'
    prior = read(path) if path.exists() else {}
    if prior.get('status') in FINAL:
        return 'already_checked'
    headroom = resources()
    cached = intact_frames(folder, prior, record, evidence, stabilize=stabilize)
    if not cached and not has_headroom(headroom):
        return 'deferred_headroom'
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o770)
    # Retry broken infrastructure in a separate work directory; never overwrite a
    # physical experiment or its lineage. Retried evidence is promoted atomically.
    attempt = prior.get('attempt', 0) + 1
    work = folder if attempt == 1 else folder / f'retry-{attempt:03d}'
    work.mkdir(exist_ok=True)
    source_kind = 'captured_slot' if record.get('status') == 'saved' else 'historical_action_replay'
    if training:
        source_kind = 'stabilized_earned_slot' if stabilize else 'earned_practice_slot'
    elif stabilize:
        source_kind = 'stabilized_captured_slot' if direct_captured else 'stabilized_replay_slot'
    report = dict(prior if cached else {}, schema='phyrc-atlas-restore-practice-v1', status='running', attempt=attempt,
                  source_run=run, gate=gate, settled_step=step, opened_utc=now(),
                  public_source_review=evidence, source_kind=source_kind,
                  exact_physics_checkpoint=False, fresh_evaluation=False, evaluation_enabled=False,
                  training_approval='unreviewed', model=REVIEW_MODEL, effort='ultra', resources_before=headroom,
                  reused_probe_evidence=cached, limits=dict(max_reset_translation_m=MAX_RESTORE_DRIFT_M,
                  max_reset_rotation_deg=5, min_each_commanded_lift_m=MIN_PROBE_TRAVEL_M, min_cameras=3 if direct_captured else 2))
    report.pop('error', None)
    if training:
        report.update(parent_training_report=training.relative_to(OUT).as_posix(),
                      parent_training_sha256=sha256(training), parent_slot_sha256=result['source_slot_sha256'])
    if stabilize:
        report.update(parent_slot_sha256=parent['slot_sha256'], parent_status=parent['status'])
    if direct_captured:
        report.update(parent_report=parent_path.relative_to(OUT).as_posix(),parent_report_sha256=sha256(parent_path),
                      parent_checkpoint_step=step, conditioning_kind='neutral_after_physical_slot_restore')
    write(path, report)
    started = time.monotonic()
    try:
        if not cached:
            prepare(headroom['uuid'])
            probe_started = time.monotonic()
            candidate = condition_physical_slot(work,run,gate,parent,report) if direct_captured else None
            probe_slot(work, run, record, evidence, report, training=training,candidate=candidate)
            report['simulator_wall_s'] = round(time.monotonic() - probe_started, 2)
            if work != folder:
                for name in report['public_frame_sha256']:
                    shutil.copyfile(work / name, folder / name)
            write(path, report)
        review_started = time.monotonic()
        try:
            report['status'] = review_frames(folder, work, report)
        finally:
            report['reviewer_wall_s'] = round(time.monotonic() - review_started, 2)
    except WindowClosed as exc:
        report.update(status='stopped_by_window', reason=str(exc))
    except Unsettled as exc:
        report.update(status='uncertain', reason=str(exc))
    except Exception as exc:
        report.update(status='error', error=f'{type(exc).__name__}: {exc}')
    finally:
        report.update(finished_utc=now(), wall_s=round(time.monotonic() - started, 2),
                      work_directory=work.relative_to(OUT).as_posix())
        write(path, report)
        if training and report['status'] in FINAL:
            name = 'stabilized-restore-result.json' if stabilize else 'restore-result.json'
            write(training.parent / name, dict(status=report['status'], gate=gate,
                  training_report_sha256=sha256(training), restored_slot_sha256=report.get('slot_sha256'),
                  validation_report=path.relative_to(OUT).as_posix(), validation_report_sha256=sha256(path)))
    return report['status']


def pending(report_path):
    result = read(report_path) if report_path.exists() else {}
    if result.get('status') in FINAL or result.get('attempt', 0) >= 3:
        return False
    return result.get('status') != 'error' or time.time() - report_path.stat().st_mtime >= 300


def next_candidate(*, conditioned=False):
    candidates = []
    for path in sorted((OUT / 'operator-traces').glob('atlas-demo*-a*/replay-checkpoints.json')):
        run = path.parent.name
        if not RUN.fullmatch(run):
            continue
        for gate, item in read(path).get('milestones', {}).items():
            if gate not in GATES or item.get('status') != 'saved':
                continue
            folder = PRACTICE / run / f"{gate}-{item['settled_step']:06d}"
            if conditioned:
                parent = folder / 'report.json'
                qc = OUT / 'collections' / run / 'validation.json'
                if (not parent.exists() or not needs_conditioning(read(parent))
                        or not qc.exists() or read(qc).get('quality_passed') is not True):
                    continue
                folder = folder / 'stabilized'
            if not pending(folder / 'report.json'):
                continue
            candidates.append((-list(GATES).index(gate), run, gate))
    if candidates:
        _, run, gate = min(candidates)
        return run, gate
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    selector = parser.add_mutually_exclusive_group(required=True)
    selector.add_argument('--run', help='Atlas source run ID, with --gate')
    selector.add_argument('--next', action='store_true', help='Check one pending isolated practice slot')
    parser.add_argument('--gate', choices=GATES)
    parser.add_argument('--historical', action='store_true', help='Reconstruct a missing historical slot from a QC-verified action prefix')
    parser.add_argument('--stabilize', action='store_true', help='Test a separate quiet replay-derived child of a pose-uncertain slot')
    parser.add_argument('--direct-captured',action='store_true',help='Condition the original saved slot, using a new local step clock')
    args = parser.parse_args()
    if args.direct_captured and (not args.stabilize or args.historical or not args.run):
        parser.error('--direct-captured requires --run, --gate and --stabilize')
    if bool(args.run) != bool(args.gate) or ((args.historical or args.stabilize) and not args.run):
        parser.error('--run and --gate are required together for an explicit candidate')
    PRACTICE.mkdir(exist_ok=True)
    if args.next:
        os.environ['PHYRC_ATLAS_AUTOMATIC_PRACTICE'] = '1'
        try:
            check_window()
        except WindowClosed as exc:
            print('stopped_by_window', str(exc))
            return
    with (PRACTICE / 'verify.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('practice_busy')
            return
        if args.next:
            from participant.ops.atlas_gate_practice import earned_candidate
            # A foreground continuation can advance only after its actual earned slot passes this test.
            for conditioned in (False, True):
                completed = earned_candidate(conditioned=conditioned, continuation_only=True)
                if completed:
                    run, gate, training = completed
                    status = verify(run, gate, training=training, stabilize=conditioned)
                    print(status, run, gate, flush=True)
                    if status == 'error':
                        raise SystemExit(1)
                    return
        candidate = (args.run, args.gate) if args.run else next_candidate()
        stabilize = args.stabilize
        if args.next and candidate is None:
            from participant.ops.atlas_gate_practice import candidates, earned_candidate, train
            earned = earned_candidate()
            if earned:
                run, gate, training = earned
                status = verify(run, gate, training=training)
                print(status, run, gate, flush=True)
                if status == 'error':
                    raise SystemExit(1)
                return
            start = candidates()
            if start:
                status = train(start)
                print(status, start.parent.name, flush=True)
                if status == 'error':
                    raise SystemExit(1)
                return
            candidate = next_candidate(conditioned=True)
            stabilize = bool(candidate)
            if candidate is None:
                child = earned_candidate(conditioned=True)
                if child:
                    run, gate, training = child
                    status = verify(run, gate, stabilize=True, training=training)
                    print(status, run, gate, 'stabilized', flush=True)
                    if status == 'error':
                        raise SystemExit(1)
                    return
        status = verify(*candidate, historical=args.historical, stabilize=stabilize,direct_captured=args.direct_captured) if candidate else 'no_pending_slot'
        print(status, *candidate if candidate else (), flush=True)
        if status == 'error':
            raise SystemExit(1)


if __name__ == '__main__':
    main()
