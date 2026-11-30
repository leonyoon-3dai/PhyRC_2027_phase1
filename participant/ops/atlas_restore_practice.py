"""Verify an Atlas start state in an isolated, unscored Isaac Sim instance."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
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
from participant.collection.codex_actor import Actor, DEFAULT_MODEL
from participant.collection.codex_client import Simulator
from participant.collection.continuation import iter_action_chunks, load_replay_prefix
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


def classify(review, reset, movement, support):
    verdicts = (review['same_contact'], review['after_motion'])
    if any(v not in VERDICTS for v in verdicts) or not review['evidence'].strip():
        raise ValueError('invalid independent practice review')
    if 'lost' in verdicts:
        return 'lost'
    views = set(review['views'])
    if len(views) < 2 or not views <= set(CAMERAS) or 'uncertain' in verdicts:
        return 'uncertain'
    if (not reset['grip_intent_matches'] or max(reset['base_pose_world_translation_m'] +
            reset['grasp_pose_base_translation_m']) > MAX_RESTORE_DRIFT_M or max(
            reset['base_pose_world_rotation_deg'] + reset['grasp_pose_base_rotation_deg']) > 5):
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


def prepare(gpu):
    os.environ['PHYRC_STUDY_LANE'] = LANE
    os.environ['PHYRC_STUDY_GPU_UUID'] = gpu
    for name in tuple(os.environ):
        if name.startswith(('STRETCH4_', 'HUMAN_', 'BOX_', 'ROBOT_', 'ROBOT1_', 'ROBOT2_')) or name == 'GARMENT_X_OFFSETS':
            del os.environ[name]
    lane = ROOT / '.runtime/study-lanes' / LANE
    with (ROOT / 'cache/runtime.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        if not lane.is_dir():
            lane.parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=lane.parent) as staging:
                target = Path(staging) / LANE
                target.mkdir()
                for name in ('PhyRC_Sim', 'RCareWorld-2.0'):
                    subprocess.run(['cp', '-a', '--reflink=auto', str(ROOT / '.runtime' / name) + '/.',
                                    str(target / name)], check=True)
                target.rename(lane)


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
def simulation(folder, label, group, horizon, options=(), *, guided=False):
    # The simulator's container uses a different UID, with this process's group.
    dest = folder / label
    folder.chmod(0o770)
    command = ['./run.sh', 'python', '-X', 'faulthandler', '/scripts/collect_operator.py',
               '--output', out_path(dest), '--source', 'integration_test', '--source-group', group,
               '--model-id', 'trusted-bounded-practice-probe', '--prompt', 'Isolated unscored slot practice.',
               '--input-timeout', '180', '--max-steps', str(horizon), *options]
    if guided:
        command += ['--user-guided']
    with (folder / (label + '-simulator.log')).open('x') as log:
        sim = Simulator(command, ROOT, log, timeout_s=240)
        finished = False
        try:
            ready = sim.receive()
            if ready.get('ready') is not True or sim.observation_step != 0:
                raise RuntimeError('isolated collector missed its reset acknowledgement')
            yield sim, ready['observation']
            sim.dispatch('finish_episode')
            finished = True
        finally:
            # A practice collector using HOLD preserves itself on EOF by design.
            # If transport failed, signal only our new foreground Docker CLI so
            # the container can flush and close, without sending an ambiguous action.
            if guided and not finished and sim.process.poll() is None:
                sim.process.terminate()
            code = sim.close()
        if code != 0:
            raise RuntimeError(f'isolated collector exited {code}')


def replay_slot(folder, run, gate, step, data):
    replay = load_replay_prefix(ROOT, run, step)
    group = replay.trusted_metadata['source_group']
    opts = ('--nearest-table', '--reset-seed', str(replay.trusted_metadata['reset_seed']))
    with simulation(folder, 'replay', group, step + 1, opts, guided=True) as (sim, obs):
        for chunk in iter_action_chunks(replay.actions):
            obs = sim.dispatch('act', {'action': chunk.action.tolist(), 'steps': chunk.steps})['observation']
            if sim.observation_step != chunk.end_step:
                raise RuntimeError('historical action replay stopped at a different boundary')
        key = f'milestone-{gate}-{step:06d}'
        sim.dispatch('hold', {'hold_id': key, 'reason': 'unscored practice slot provenance'})
        receipt = sim.dispatch('save_checkpoint', {'key': key})['checkpoint']
        if receipt['observation_step'] != step or receipt['simulation_time_s'] != obs['simulation_time_s']:
            raise RuntimeError('replayed slot boundary differs')
        panel(folder, 'replayed.jpg', obs, step)
        data['replay_lineage'] = replay.public_lineage
    policy = replay.trusted_metadata['source_capture'] / 'policy.hdf5'
    with h5py.File(policy, 'r') as src:
        group = src['data/' + replay.public_lineage['source_episode'] + '/next_obs']
        source_pose = {k: group[k][step - 1] for k in POSE_FIELDS}
    data['original_to_replayed'] = pose_change(source_pose, obs)
    return receipt, source_pose


def probe_slot(folder, run, record, evidence, report):
    gate, step = evidence['gate'], evidence['settled_step']
    trace = OUT / 'operator-traces' / run
    shutil.copyfile(trace / 'segment-frames' / f'{step:06d}.jpg', folder / 'source.jpg')
    if record.get('status') == 'saved':
        receipt = record['receipt']
        source_pose = record['public_pose']
    else:
        receipt, source_pose = replay_slot(folder, run, gate, step, report)
    slot = Path(receipt['slot_path']).relative_to('/output')
    expected_parent = (OUT / 'collections' / run if record.get('status') == 'saved' else folder / 'replay')
    if ((OUT / slot).parent.parent != expected_parent / 'checkpoints' or receipt['source_group'] != run
            or verify_checkpoint(OUT / slot, source_group=run) != receipt or receipt['observation_step'] != step):
        raise ValueError('practice source slot failed lineage verification')
    report.update(slot_sha256=receipt['slot_sha256'], slot_path=receipt['slot_path'],
                  slot_receipt_sha256=sha256((OUT / slot).parent / 'receipt.json'))
    with simulation(folder, 'restored', run, 8, ('--initial-slot', receipt['slot_path'])) as (sim, initial):
        panel(folder, 'restored.jpg', initial, 0)
        drift = pose_change(source_pose, initial)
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
        result = sim.dispatch('act', {'action': lift.tolist(), 'steps': 5})
        if sim.observation_step != 5 or not result.get('active'):
            raise RuntimeError('restored lift boundary not acknowledged')
        panel(folder, 'moved.jpg', result['observation'], 5)
        movement = pose_change(initial, result['observation'])
        result = sim.dispatch('act', {'action': np.zeros((2, 9)).tolist(), 'steps': 2})
        if sim.observation_step != 7 or not result.get('active'):
            raise RuntimeError('restored neutral boundary not acknowledged')
        panel(folder, 'settled.jpg', result['observation'], 7)
    report.update(reset_drift=drift, probe_motion=movement, probe_action=lift.tolist(),
                  source_grip_intent=support.tolist(),
                  probe_steps=5, neutral_steps=2, reset_settle_control_ticks=90,
                  resources_after_sim=resources())
    names = ['source.jpg', 'restored.jpg', 'moved.jpg', 'settled.jpg']
    if report['source_kind'] == 'historical_action_replay':
        names.append('replayed.jpg')
    report['public_frame_sha256'] = {name: sha256(folder / name) for name in names}


def review_frames(folder, runtime, report):
    names = ['source.jpg']
    labels = ['A original retained source boundary']
    if 'replayed.jpg' in report['public_frame_sha256']:
        names.append('replayed.jpg')
        labels.append('B historical action replay ending in a newly saved slot')
    names += ['restored.jpg', 'moved.jpg', 'settled.jpg']
    labels += ['restored approximate slot after 90 control ticks of physics', 'after 5-step lift test',
               'after 2 neutral settling steps']
    prompt = (f'Compare these five-view PUBLIC camera panels in order: {", ".join(labels)}. '
              f'Criterion: {GATES[report["gate"]]} For same_contact, check if the original source, any action replay, '
              'and restored boundary show the SAME tracked cloth and body/pad relationship. For after_motion, '
              'judge whether that relationship persists through the test lift and relaxation. Distinguish a held '
              'fold from a corner on the table or a closed empty pad. Use retained only with positive visible '
              'evidence from at least two named camera views; uncertain for insufficient viewpoint or motion; '
              'lost for a visible failure. Describe the observations in Korean.')
    # Actor receives only actual JPGs converted to PNG, never paths, slots, state, or scores.
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        images = []
        for name in names:
            png = Path(tmp) / Path(name).with_suffix('.png')
            with Image.open(folder / name) as img:
                img.save(png)
            images.append(png)
        binary = (ROOT / '.runtime/codex-0.166.0/node_modules/@openai/codex-linux-x64'
                  / 'vendor/x86_64-unknown-linux-musl/bin/codex')
        actor = Actor(runtime / 'reviewer', model=DEFAULT_MODEL, effort='ultra', timeout_s=180,
                      binary_path=binary)
        try:
            review = actor.invoke(prompt, images, REVIEW_SCHEMA)['decision']
        finally:
            actor.close()
    report['review'] = review
    return classify(review, report['reset_drift'], report['probe_motion'], np.asarray(report['probe_action'])[:, 3] > 0)


def intact_frames(folder, prior, record, evidence):
    names = {'source.jpg', 'restored.jpg', 'moved.jpg', 'settled.jpg'}
    if record.get('status') != 'saved':
        names.add('replayed.jpg')
    hashes = prior.get('public_frame_sha256', {})
    return (prior.get('public_source_review') == evidence and set(hashes) == names
            and 'grasp_lift_m' in prior.get('probe_motion', {})
            and (record.get('status') != 'saved' or record['receipt']['slot_sha256'] == prior.get('slot_sha256'))
            and all((folder / name).is_file() and not (folder / name).is_symlink()
                    and sha256(folder / name) == hashes[name] for name in names))


def verify(run, gate, *, historical=False):
    _, record, evidence = open_source(run, gate, historical)
    step = evidence['settled_step']
    folder = PRACTICE / run / f'{gate}-{step:06d}'
    path = folder / 'report.json'
    prior = read(path) if path.exists() else {}
    if prior.get('status') in FINAL:
        return 'already_checked'
    headroom = resources()
    cached = intact_frames(folder, prior, record, evidence)
    if not cached and (headroom['gpu_free_mib'] < 16 * 1024 or headroom['ram_free_mib'] < 18 * 1024
            or headroom['cpu_load_1min'] >= headroom['cpu_count']):
        return 'deferred_headroom'
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o770)
    # Retry broken infrastructure in a separate work directory; never overwrite a
    # physical experiment or its lineage. Retried evidence is promoted atomically.
    attempt = prior.get('attempt', 0) + 1
    work = folder if attempt == 1 else folder / f'retry-{attempt:03d}'
    work.mkdir(exist_ok=True)
    report = dict(prior if cached else {}, schema='phyrc-atlas-restore-practice-v1', status='running', attempt=attempt,
                  source_run=run, gate=gate, settled_step=step, opened_utc=now(),
                  public_source_review=evidence, source_kind='captured_slot' if record.get('status') == 'saved'
                  else 'historical_action_replay',
                  exact_physics_checkpoint=False, fresh_evaluation=False, evaluation_enabled=False,
                  training_approval='unreviewed', model=DEFAULT_MODEL, effort='ultra', resources_before=headroom,
                  reused_probe_evidence=cached, limits=dict(max_reset_translation_m=MAX_RESTORE_DRIFT_M,
                  max_reset_rotation_deg=5, min_each_commanded_lift_m=MIN_PROBE_TRAVEL_M, min_cameras=2))
    report.pop('error', None)
    write(path, report)
    started = time.monotonic()
    try:
        if not cached:
            prepare(headroom['uuid'])
            probe_started = time.monotonic()
            probe_slot(work, run, record, evidence, report)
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
    except Exception as exc:
        report.update(status='error', error=f'{type(exc).__name__}: {exc}')
    finally:
        report.update(finished_utc=now(), wall_s=round(time.monotonic() - started, 2),
                      work_directory=work.relative_to(OUT).as_posix())
        write(path, report)
    return report['status']


def next_candidate():
    candidates = []
    for path in sorted((OUT / 'operator-traces').glob('atlas-demo*-a*/replay-checkpoints.json')):
        run = path.parent.name
        if not RUN.fullmatch(run):
            continue
        for gate, item in read(path).get('milestones', {}).items():
            if gate not in GATES or item.get('status') != 'saved':
                continue
            folder = PRACTICE / run / f"{gate}-{item['settled_step']:06d}"
            result = read(folder / 'report.json') if (folder / 'report.json').exists() else {}
            if result.get('status') in FINAL:
                continue
            if result.get('status') == 'error' and (result.get('attempt', 0) >= 3 or
                    time.time() - (folder / 'report.json').stat().st_mtime < 300):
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
    args = parser.parse_args()
    if bool(args.run) != bool(args.gate) or (args.historical and not args.run):
        parser.error('--run and --gate are required together for an explicit candidate')
    PRACTICE.mkdir(exist_ok=True)
    with (PRACTICE / 'verify.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('practice_busy')
            return
        candidate = (args.run, args.gate) if args.run else next_candidate()
        status = verify(*candidate, historical=args.historical) if candidate else 'no_pending_slot'
        print(status, *candidate if candidate else (), flush=True)
        if status == 'error':
            raise SystemExit(1)


if __name__ == '__main__':
    main()
