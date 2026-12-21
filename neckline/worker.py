"""One local neckline pilot lane. Launch the pair through the scheduler.

The simulator sees only the existing CP3 recorder and a bounded action port.
The controller sees public observations and fresh checks. Only after the
simulator exits do we replay the scorer and make an RGB-only review montage.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import fcntl
import json
import os
from pathlib import Path
import signal
import shutil
import subprocess
from threading import Event
import time
from uuid import uuid4

import h5py
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from participant.score_first import (check_zip, sleeve_score, v9_service, wrist_branch,
                                     wrist_recheck, wrist_slot, wrist_stream, wrist_verify)
from participant.score_first.cuff_search import guard_entry
from participant.score_first.operator_progress import OperatorProgress
from participant.score_first.v9_host import _observation
from participant.score_first.check_zip import capture, digest, read

HERE = Path(__file__).resolve().parent
CAPTURE = 'wrist-capture-79ec4d983d7b'
ADVANCE = 'wrist-advance-58a8e35f0fc6'
APPROACH, SETTLE = 2895, 30  # CP3 settles slot loads for 90 control ticks.
WRIST = APPROACH + SETTLE
PREFIX = WRIST + 767
STORED = PREFIX - SETTLE
CHECK, FOCUS = 400, 1200
LIMIT = PREFIX + CHECK + FOCUS
BUNDLE = {**wrist_branch.BUNDLE, 'worker_sim.py': HERE / 'worker_sim.py'}
POSE_KEYS = ('base_pose_world', 'grasp_pose_base', 'gripper_close_command')


def write(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, allow_nan=False, ensure_ascii=False))
    tmp.chmod(0o640)
    tmp.replace(path)


def load_replay(base):
    ready = read(base / 'ready.json')
    path = base / 'replay.npz'
    if digest(path) != ready['replay_sha256']:
        raise ValueError('Replay differs from prepared manifest')
    with np.load(path, allow_pickle=False) as archive:
        arrays = {name: archive[name] for name in (*POSE_KEYS, 'actions', 'reference_steps')}
    steps = arrays['reference_steps'].tolist()
    if (not 3 <= len(steps) <= 8 or any(type(i) is not int or not 0 <= i < APPROACH for i in steps)
            or any(b - a < 10 for a, b in zip(steps, steps[1:]))):
        raise ValueError('Expected three to eight spaced public calibration frames')
    actions = arrays['actions']
    if (actions.shape != (STORED, 2, 9) or actions.dtype != np.float32
            or not np.isfinite(actions).all() or np.abs(actions).max() > 1
            or np.any(actions[APPROACH:, :, 8] < -.5)):
        raise ValueError('Unexpected action sequence')
    for key in POSE_KEYS:
        dtype, shape = wrist_branch.RGBD_FIELDS[key]
        if (arrays[key].shape != (STORED + 1, *shape) or arrays[key].dtype != dtype
                or not np.isfinite(arrays[key]).all()):
            raise ValueError(f'Invalid prefix poses: {key}')
    if not arrays['gripper_close_command'][APPROACH:].all():
        raise ValueError('Both grips must have stayed closed during elbow approach')

    # Reuse intended tests, never old positive support reports. Require the
    # recorded pre-elbow commands to match the verified HDF5 actions exactly.
    source = base / 'records' / ADVANCE
    choices = {}
    at = 0
    while at <= CHECK:
        event = read(source / 'events' / f'{at:04d}.json')
        decision = event['decision']
        if event['absolute_step'] != at or event['phase'] not in ('recheck', 'advance'):
            raise ValueError('Misaligned wrist intent')
        choices[at] = decision
        if decision['stage'] == 'elbow':
            return with_settle(arrays), choices, ready['replay_sha256']
        count = event['executed']
        if type(count) is not int or not 1 <= count <= 80:
            raise ValueError('Invalid wrist test duration')
        from participant.score_first.direct import decode
        rows = decode(decision, event['step'], 1800)
        if not np.array_equal(rows[:count], actions[APPROACH + at:APPROACH + at + count]):
            raise ValueError('Wrist intent and archived actions differ')
        at += count
    raise ValueError('No recorded elbow boundary within 20 seconds')


def with_settle(arrays):
    # The old branch began after a physical slot reset. Approximate the same
    # neutral interval while retaining the continuous cloth state and scorer.
    out = dict(arrays)
    actions = arrays['actions']
    out['actions'] = np.concatenate((actions[:APPROACH], np.zeros((SETTLE, 2, 9), np.float32),
                                     actions[APPROACH:]))
    for k in POSE_KEYS:
        a = arrays[k]
        out[k] = np.concatenate((a[:APPROACH], np.repeat(a[APPROACH:APPROACH+1], SETTLE, axis=0),
                                 a[APPROACH:]))
    return out


def preflight(base, lane):
    from .controller import Controller  # fail before launching Isaac
    root = base / lane
    for key in ('A', 'B'):
        path = base / key / 'output'
        if (base / key).resolve() != base / key or path.is_symlink():
            raise ValueError('Unexpected CP3 lane link')
        path.mkdir(exist_ok=True)
    if (any(key.startswith(check_zip.OVERRIDES) for key in os.environ)
            or (base / 'A/output').samefile(base / 'B/output')):
        raise ValueError('Require distinct CP3 outputs with no scene overrides')
    check_zip.check_source(root)
    if not (root / '.runtime/PhyRC_Sim/Assets/Garment/Tops/Modelink/t_shirt_short.usd').is_file():
        raise FileNotFoundError('Run the neckline preparation first')
    if not shutil.which('ffprobe') or 'libx264 ' not in capture(root, 'ffmpeg', '-hide_banner', '-encoders'):
        raise RuntimeError('Install ffprobe and ffmpeg with libx264')
    image = capture(root, 'docker', 'image', 'inspect', '--format', '{{.Id}}', check_zip.BASE)
    ready = read(base / 'ready.json')
    if ready['cp3'] != check_zip.CP3 or ready['image_id'] != image:
        raise ValueError('CP3 or Docker image changed since preparation')
    if digest(root / sleeve_score.SCORER) != sleeve_score.SCORER_SHA256:
        raise ValueError('Unexpected CP3 scorer')
    return root, image, load_replay(base)


def montage(rgb, lane, step, phase):
    """Public RGB only. R1 on the left, R0 on the right."""
    if rgb.shape != (5, 256, 256, 3) or rgb.dtype != np.uint8:
        raise ValueError('Expected exactly five public RGB images')
    screen = Image.new('RGB', (768, 560), '#101625')
    draw = ImageDraw.Draw(screen)
    try:
        face = ImageFont.truetype('DejaVuSans.ttf', 15)
        bold = ImageFont.truetype('DejaVuSans-Bold.ttf', 22)
    except OSError:
        face = bold = ImageFont.load_default()
    for i, x, y, name in ((0, 0, 0, 'Overview'), (4, 256, 0, 'R1 Head'),
                          (3, 512, 0, 'R0 Head'), (2, 256, 280, 'R1 Wrist'),
                          (1, 512, 280, 'R0 Wrist')):
        screen.paste(Image.fromarray(rgb[i]), (x, y + 24))
        draw.text((x + 8, y + 2), name, fill='#cbd5e1', font=face)
    draw.text((14, 319), f'NECKLINE   /   {lane}', fill='#ffdb37', font=bold)
    draw.text((14, 364), f'{step / 20:.2f} s', fill='white', font=bold)
    draw.text((14, 410), phase, fill='white', font=face)
    draw.text((14, 505), 'CP3    /    3x replay', fill='#cbd5e1', font=face)
    return screen


def encode(trace, total, lane, at, video):
    """Render the HDF5 trace directly. The player runs three times faster."""
    tmp = video.with_suffix('.part.mp4')
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
           '-s', '768x560', '-r', '15', '-i', '-', '-an', '-c:v', 'libx264',
           '-crf', '20', '-threads', '2', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', tmp]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as pipe:
        for step in range(0, total + 1, 4):
            phase = ('Approach' if step < APPROACH else 'Settle' if step < WRIST
                     else 'Elbow replay' if step < PREFIX
                     else 'Support check' if at is None or step < at else 'Neckline trial')
            pipe.stdin.write(montage(trace['rgb'][step], lane, step, phase).tobytes())
        pipe.stdin.close()
        if pipe.wait():
            raise RuntimeError('Failed to encode public montage')
    frames = capture(video.parent, 'ffprobe', '-v', 'error', '-select_streams', 'v:0',
                     '-show_entries', 'stream=nb_frames', '-of', 'csv=p=0', str(tmp.resolve()))
    if int(frames) != total // 4 + 1:
        raise ValueError('Truncated review video')
    tmp.replace(video)


def released_credit(diagnostic):
    """Count only new sleeves. A rejected start is not a zero-score trial."""
    at = diagnostic['advance_at']
    earned = diagnostic['continuation_breakdown']
    return dict(before_sleeve=sum(a['points'] for a in diagnostic['awards']
                                  if a['item'] in sleeve_score.SLEEVES and a['phase'] != 'continuation'),
                new_first=None if at is None else earned['first_sleeve'],
                new_sleeve=diagnostic['continuation_sleeve_points'],
                raw_points=diagnostic['raw_points'])


class Replay:
    def __init__(self, arrays, choices):
        self.data = arrays
        self.choices = choices
        self.refs = []
        self.anchor = self.progress = self.proof = None

    def dispatch(self, obs, step):
        """Inspect fresh public measurements at each test and replay boundary."""
        ref = {key: self.data[key][step] for key in POSE_KEYS}
        if step == 0:
            self.anchor = obs
        if step in self.data['reference_steps']:
            self.refs.append((step, obs))
        # At the final boundary, check pose before handing off even though
        # there are no more recorded rows to return.
        if step == PREFIX:
            delta = np.linalg.norm(wrist_recheck._jaws(obs) - wrist_recheck._jaws(ref), axis=1)
            if delta.max() > .030 or not obs['gripper_close_command'].all():
                return None, 'grasp_diverged'
        else:
            rows = wrist_stream.source_step(step, self.data['actions'], obs, ref)
            if rows is None:
                return None, 'grasp_diverged'
        if step < WRIST:
            future = [APPROACH, WRIST, *self.data['reference_steps']]
            return rows[:min(i for i in future if i > step) - step], None

        local = step - WRIST
        if not local:
            self.progress = OperatorProgress()
            try:
                wrist_recheck._calibrate(self.progress, self.anchor, self.refs)
            except ValueError:
                return None, 'calibration_unresolved'
            self.progress.entry_guard = guard_entry
        progress = self.progress
        progress.observe(obs, local)
        if not progress.closed:
            return None, 'grip_lost'
        if local in self.choices:
            choice = self.choices[local]
            state = progress.report()
            if choice['stage'] == 'elbow':
                if not wrist_recheck.supported_start(state):
                    return None, 'wrist_tests_unconfirmed'
                self.proof = state
            progress.command(choice, state)
        if local >= max(self.choices) and progress.dressing is None:
            return None, 'wrist_support_lost'
        return (None if step == PREFIX else rows[:1]), None


def transfer_progress(info, step):
    """Convert controller-local ticks to absolute simulation boundaries."""
    record = dict(info)
    for key in ('advance_at', 'pull_at'):
        value = info.get(key)
        if value is not None:
            if type(value) is not int or not 0 <= value <= step - PREFIX:
                raise ValueError(f'Invalid {key}')
            record[key] = PREFIX + value
        else:
            record[key] = None
    at, pull = record['advance_at'], record['pull_at']
    if (at is not None and at > PREFIX + CHECK
            or pull is not None and (at is None or at > pull)
            or step > (PREFIX + CHECK if at is None else at + FOCUS)):
        raise ValueError('Invalid trial clock')
    return dict(record, step=step, sim_s=step/20, updated=time.time())


def serve(port, folder, lane, arrays, choices, stop):
    from .controller import Controller
    replay = Replay(arrays, choices)
    controller = None
    step, previous = 0, {}
    sent = []
    with (folder / 'events.jsonl').open('x') as journal:
        while not stop.wait(.01):
            path = port / f'{step:04d}.npz'
            if not path.exists():
                continue
            obs = _observation(v9_service.read_public(path))
            path.unlink()
            if step <= PREFIX:
                rows, reason = replay.dispatch(obs, step)
                stage = 'approach' if step < APPROACH else 'reset_settle' if step < WRIST else 'elbow_replay'
                state = dict(stage=stage, reason=reason, pull_sets=0)
                if step == PREFIX and not reason:
                    controller = Controller(lane, replay.anchor, progress=replay.progress)
            if controller is not None:
                action, state = controller.tick(obs)
                if action is None:
                    rows = None
                else:
                    if (action.shape != (2, 9) or action.dtype != np.float32
                            or not np.isfinite(action).all() or np.abs(action).max() > 1):
                        raise ValueError('Invalid public action')
                    rows = action[None, :, :]
            progress = transfer_progress(state, step)
            for key in ('advance_at', 'pull_at'):
                if previous.get(key) is not None and progress[key] != previous[key]:
                    raise ValueError('A previously measured start moved')
            progress.update(status='running')
            if (step < WRIST or step % 4 == 0 or rows is None
                    or progress['stage'] != previous.get('stage')):
                image = montage(obs['rgb'], lane, step, state['stage'])
                image.save(folder / 'preview.tmp', 'JPEG', quality=90)
                (folder / 'preview.tmp').replace(folder / 'preview.jpg')
                write(folder / 'progress.json', progress)
            previous = progress
            if rows is None:
                reply = dict(step=step, stop='complete' if progress['pull_at'] is not None else 'rejected')
            else:
                if (not len(rows) or step + len(rows) > LIMIT or
                        step >= PREFIX and step >= (progress['advance_at'] + FOCUS
                        if progress['advance_at'] is not None else PREFIX + CHECK)):
                    raise ValueError('Action past trial horizon')
                sent.append(rows.copy())
                reply = dict(step=step, rows=rows.tolist())
            frame_hash = wrist_slot.obs_hash(obs)
            journal.write(json.dumps(dict(progress, obs_sha256=frame_hash, command=reply), allow_nan=False) + '\n')
            journal.flush()
            v9_service.atomic(path.with_suffix('.json'), dict(step=step, decision=reply))
            if rows is None:
                return progress, np.concatenate(sent), frame_hash, replay.proof
            step += len(rows)
    raise RuntimeError('Simulator exited before terminal boundary')


def reserve(root, folder, lane, image, sha):
    name, token = 'neckline-' + uuid4().hex[:12], uuid4().hex
    entry = root / 'participant' / name
    (entry / 'bundle').mkdir(parents=True)
    run = root / 'output' / 'wrist-branches' / name
    run.mkdir(parents=True)
    port = root / 'output' / ('v9port-' + token)
    port.mkdir()
    for p in (entry.parent, entry, entry / 'bundle', run.parent):
        p.chmod(p.stat().st_mode | 0o750)
    for p in (port, run):
        p.chmod(0o770)
    meta = dict(mode='replay', variant='neckline-' + lane, parent='dev18207_c48139b8bb64',
                capture=CAPTURE, resume=ADVANCE, prefix_steps=PREFIX, limit=LIMIT)
    for name_, path in BUNDLE.items():
        shutil.copyfile(path, entry / name_)
    write(entry / 'setup.json', meta)
    (entry / 'port.txt').write_text(token)
    files = {}
    for rel in (*BUNDLE, 'setup.json', 'port.txt'):
        (entry / rel).chmod(0o640)
        files[rel] = digest(entry / rel)
    command = ['./run.sh', 'python', f'/project/participant/{name}/worker_sim.py']
    launch = dict(run=name, command=command, lane=lane, code=capture(HERE, 'git', 'rev-parse', 'HEAD'),
                  cp3=check_zip.CP3, files=files, meta=meta, image_id=image,
                  sources={p.name: digest(p) for p in HERE.glob('*.py')},
                  replay_sha256=sha, approach_steps=APPROACH, synthetic_hold_steps=SETTLE,
                  started=time.time(), purpose='continuous_replay_diagnostic', leaderboard_eligible=False)
    write(folder / 'launch.json', launch)
    write(run / 'launch.json', launch)
    return entry, port, run, launch


def simulate(root, folder, port, launch, arrays, choices):
    stop = Event()

    def dispatch():
        try:
            return serve(port, folder, launch['lane'], arrays, choices, stop)
        except BaseException:
            (port / 'failed').touch()
            raise

    with ThreadPoolExecutor(max_workers=1) as pool, (folder / 'sim.log').open('x') as log:
        service = pool.submit(dispatch)
        proc = None
        try:
            proc = subprocess.Popen(launch['command'], cwd=root, start_new_session=True, stdout=log,
                                    stderr=subprocess.STDOUT, env=dict(os.environ, PHYRC_IMAGE=check_zip.BASE))
            while proc.poll() is None:
                if service.done() and service.exception():
                    service.result()
                time.sleep(.2)
            stop.set()
            data = service.result()
            if proc.returncode:
                raise RuntimeError(f'CP3 exited with {proc.returncode}. Inspect {log.name}')
            return data
        finally:
            stop.set()
            if proc is not None and proc.poll() is None:
                (port / 'failed').touch()
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                    proc.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
                except ProcessLookupError:
                    pass


def verify(root, folder, entry, run, launch, response):
    progress, actions, obs_hash, proof = response
    step, pull = progress['step'], progress['pull_at']
    write(folder / 'progress.json', dict(progress, stage='verify', updated=time.time()))
    check_zip.check_source(root)
    if (read(run / 'launch.json') != launch or read(folder / 'launch.json') != launch
            or any(digest(entry / key) != sha for key, sha in launch['files'].items())
            or any(digest(HERE / key) != sha for key, sha in launch['sources'].items())):
        raise ValueError('Launch or controller modified during execution')
    end = read(run / 'result/completion.json')
    status = 'complete' if pull is not None else 'rejected'
    if (end['steps'] != step or end['status'] != status or end['sim_s'] != step/20
            or end['observation_sha256'] != obs_hash):
        raise ValueError('Terminal state mismatch')
    trace_path = run / 'result/rgbd.hdf5'
    with h5py.File(trace_path, 'r') as trace:
        fields, recorded = wrist_verify._trace(trace, step, LIMIT)
        final = {k: value[step] for k, value in fields.items()}
        if not np.array_equal(recorded, actions) or wrist_slot.obs_hash(final) != obs_hash:
            raise ValueError('Trace actions or terminal camera observation changed')
        video = folder / 'video.mp4'
        encode(trace, step, launch['lane'], progress['advance_at'], video)
    # _scope in the legacy audit only permits restored slots. The checks above
    # bind this continuous replay to its own code, actions and terminal state.
    # Score one uninterrupted session, charging only after the first pull.
    diag = dict(run=run.name, status=status, steps=step, replay_steps=min(step, PREFIX),
                advance_at=pull, target=None, diagnostic=True, leaderboard_eligible=False)
    report, samples = sleeve_score._episode(run, launch['meta'], diag)
    awards = sleeve_score._replay(samples, report, diag, sleeve_score._official(run))
    sleeve_score._summarize(diag, report['result'], awards)
    diag.pop('target_sleeve_points')
    diag.pop('target')
    diag.update(credit_boundary='first_pull', wrist_proof=proof,
                release_at=progress['advance_at'], trace_sha256=digest(trace_path),
                events_sha256=digest(folder / 'events.jsonl'), launch_sha256=digest(folder / 'launch.json'))
    write(folder / 'diagnostic.json', diag)
    result = dict(progress, **released_credit(diag), verified=True, leaderboard_eligible=False,
                  status='done' if pull is not None else 'blocked', updated=time.time(),
                  video_sha256=digest(video), diagnostic_sha256=digest(folder / 'diagnostic.json'))
    write(folder / 'result.json', result)
    write(folder / 'progress.json', result)


def main(argv=None):
    from .results import pair_name
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True, type=Path)
    parser.add_argument('--lane', choices=('A', 'B'), required=True)
    parser.add_argument('--pair', type=pair_name, required=True)
    parser.add_argument('--check-only', action='store_true')
    args = parser.parse_args(argv)
    base = args.base.resolve(strict=True)
    root, image, (arrays, choices, sha) = preflight(base, args.lane)
    if args.check_only:
        print(args.lane, 'Ready', PREFIX, 'steps before recheck', sha)
        return
    folder = base / 'runs' / args.pair / args.lane
    if folder.resolve() != folder:
        raise ValueError('Unexpected run link')
    with (root / 'output/score-first.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        folder.mkdir(mode=0o700, parents=True)
        write(folder / 'progress.json', dict(stage='startup', status='running', step=0, updated=time.time()))
        try:
            entry, port, run, launch = reserve(root, folder, args.lane, image, sha)
            try:
                response = simulate(root, folder, port, launch, arrays, choices)
            finally:
                shutil.rmtree(port)
            verify(root, folder, entry, run, launch, response)
        except BaseException:
            last = read(folder / 'progress.json')
            write(folder / 'progress.json', dict(last, status='error', reason='worker_error', updated=time.time()))
            raise


if __name__ == '__main__':
    main()
