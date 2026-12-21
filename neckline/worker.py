"""One local neckline pilot lane. Launch the pair through the scheduler.

The simulator sees only the existing CP3 recorder and a bounded action port.
The controller sees public observations and fresh checks. Only after the
simulator exits do we replay the scorer and make an RGB-only review montage.
"""
import argparse
from concurrent.futures import Future
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import shutil
import subprocess
from threading import Event, Thread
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
MAX_WAIT = 400  # seconds, less than the CP3 exchange deadline of 475 s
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


def preflight(base, lane, parent=None):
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
    if parent is not None:
        from .continuation import Followup
        from .lineage import load_prefix
        arrays = load_prefix(base, parent)
        if len(arrays['actions']) != parent['step']:
            raise ValueError('Prefix length differs from the approved parent')
        return root, image, (arrays, {}, parent['sha256'])
    return root, image, load_replay(base)


def montage(rgb, lane, step, phase, *, live=False):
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
    draw.text((14, 505), 'CP3    /    LIVE' if live else 'CP3    /    3x replay', fill='#cbd5e1', font=face)
    return screen


def encode(trace, total, lane, at, video, *, prefix=PREFIX, objective=None):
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
            if objective is not None:
                phase = ('Parent replay' if step < prefix else 'Handoff check' if at is None
                         else f"{objective['stage'].title()} / {objective['side']}")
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


class ParentReplay:
    """Reproduce one verified trajectory from reset, including its own settles.

    Recheck each jaw at 4 Hz, every grip transition and the exact handoff.
    A released jaw is valid when the parent command also had that jaw open.
    """
    def __init__(self, arrays):
        self.data = arrays
        self.anchor = self.proof = None

    def dispatch(self, obs, step):
        if step == 0:
            self.anchor = obs
        ref = {key: self.data[key][step] for key in POSE_KEYS}
        delta = np.linalg.norm(wrist_recheck._jaws(obs) - wrist_recheck._jaws(ref), axis=1)
        grips = self.data['gripper_close_command']
        if (not np.isfinite(delta).all() or delta.max() > .030
                or not np.array_equal(obs['gripper_close_command'], grips[step])):
            return None, 'grasp_diverged'
        if step == len(self.data['actions']):
            return None, None
        changes = np.flatnonzero(np.any(grips[step+1:step+6] != grips[step], axis=(1, 2)))
        length = int(changes[0]) + 1 if changes.size else 5
        return self.data['actions'][step:step+length], None


def transfer_progress(info, step, prefix=PREFIX):
    """Convert controller-local ticks to absolute simulation boundaries."""
    record = dict(info)
    for key in ('advance_at', 'pull_at'):
        value = info.get(key)
        if value is not None:
            if type(value) is not int or not 0 <= value <= step - prefix:
                raise ValueError(f'Invalid {key}')
            record[key] = prefix + value
        else:
            record[key] = None
    at, pull = record['advance_at'], record['pull_at']
    if (at is not None and at > prefix + CHECK
            or pull is not None and (at is None or at > pull)
            or step > (prefix + CHECK if at is None else at + FOCUS)):
        raise ValueError('Invalid trial clock')
    return dict(record, prefix_steps=prefix, step=step, sim_s=step/20, updated=time.time())


def load_strategy(folder, lane):
    """The plan is a frozen, lane-specific input. Never accept paths or code from it."""
    from .advisor import validate_plan
    path = folder.parent / 'plan.json'
    if path.is_symlink() or not path.is_file():
        raise ValueError('RSI needs a local plan.json for this new pair')
    raw = path.read_bytes()
    plan = json.loads(raw)
    validate_plan(plan)  # Includes validate_strategy for both lanes and the one-variable rule.
    rsi = dict(strategy=plan['lanes'][lane], plan_sha256=hashlib.sha256(raw).hexdigest())
    if plan.get('parent') is not None:
        rsi.update(parent=plan['parent'], objective=plan['objective'])
    return rsi


def preview(folder, image):
    image.save(folder / 'preview.tmp', 'JPEG', quality=90)
    (folder / 'preview.tmp').replace(folder / 'preview.jpg')


class MaxGate:
    """Bind one bounded choice to the public frame currently held by CP3."""
    def __init__(self, operator, folder, lane, stop, prefix=PREFIX):
        self.operator, self.folder, self.lane = operator, folder, lane
        self.stop = operator.stop = stop
        self.prefix = prefix
        self.deadline = self.step = self.decision = self.rgb = None
        self.count = 0

    def tick(self, controller, obs, step):
        self.step, self.rgb, self.decision = step, obs['rgb'], None
        try:
            action, info = controller.tick(obs)
            if info.get('decision') != self.decision:
                raise ValueError('Operator and controller decisions disagree')
            return action, dict(info, max_decisions=self.count)
        finally:
            self.rgb = None

    def decide(self, phase, features, options):
        if (self.rgb is None or self.decision is not None or self.stop.is_set()
                or features.get('tick') != self.step - self.prefix):
            raise ValueError('Stale or repeated RSI request')
        image = montage(self.rgb, self.lane, self.step, phase, live=True)
        preview(self.folder, image)
        write(self.folder / 'progress.json', dict(status='running', stage='awaiting_max',
              phase=phase, step=self.step, sim_s=self.step/20, updated=time.time(),
              max_decisions=self.count, prefix_steps=self.prefix))
        self.deadline = time.monotonic() + MAX_WAIT
        try:
            choice = self.operator.decide(phase, features, list(options), image)
            if self.stop.is_set() or time.monotonic() >= self.deadline:
                raise TimeoutError('No action may follow a cancelled or late decision')
            if type(choice) is not str or choice not in options:
                raise ValueError('Decision outside the current controller options')
            self.decision = dict(phase=phase, choice=choice)
            self.count += 1
            return choice
        finally:
            self.deadline = None


def serve(port, folder, lane, arrays, choices, stop, *, gate=None, strategy=None, objective=None):
    from .controller import Controller
    if (strategy is None) != (gate is None):
        raise ValueError('RSI requires both a frozen strategy and an operator')
    if objective is not None:
        from .continuation import Followup
        prefix = len(arrays['actions'])
        if gate is None or gate.prefix != prefix:
            raise ValueError('Parent trajectory and decision clock disagree')
        limit, replay = prefix + FOCUS, ParentReplay(arrays)
    else:
        prefix, limit, replay = PREFIX, LIMIT, Replay(arrays, choices)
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
            if step <= prefix:
                rows, reason = replay.dispatch(obs, step)
                stage = ('parent_replay' if objective is not None else 'approach' if step < APPROACH
                         else 'reset_settle' if step < WRIST else 'elbow_replay')
                state = dict(stage=stage, reason=reason, pull_sets=0)
                if step == prefix and not reason:
                    if objective is not None:
                        controller = Followup(variant=lane, reference=replay.anchor,
                                              strategy=strategy, objective=objective, decide=gate.decide)
                    else:
                        controller = Controller(lane, replay.anchor, progress=replay.progress,
                                                strategy=strategy, decide=gate.decide if gate else None)
            if controller is not None:
                action, state = gate.tick(controller, obs, step) if gate else controller.tick(obs)
                if objective is not None and state.get('advance_at') != 0:
                    raise ValueError('Followup must begin at the parent boundary')
                if action is None:
                    rows = None
                else:
                    if (action.shape != (2, 9) or action.dtype != np.float32
                            or not np.isfinite(action).all() or np.abs(action).max() > 1):
                        raise ValueError('Invalid public action')
                    rows = action[None, :, :]
            progress = transfer_progress(state, step, prefix)
            for key in ('advance_at', 'pull_at'):
                if previous.get(key) is not None and progress[key] != previous[key]:
                    raise ValueError('A previously measured start moved')
            progress.update(status='running')
            if (step < WRIST or step % 4 == 0 or rows is None or 'decision' in state
                    or progress['stage'] != previous.get('stage')):
                preview(folder, montage(obs['rgb'], lane, step, state['stage'], live=True))
                write(folder / 'progress.json', progress)
            previous = progress
            if rows is None:
                reply = dict(step=step, stop='complete' if progress['pull_at'] is not None else 'rejected')
            else:
                if (not len(rows) or step + len(rows) > limit or
                        step >= prefix and step >= (progress['advance_at'] + FOCUS
                        if progress['advance_at'] is not None else prefix + CHECK)):
                    raise ValueError('Action past trial horizon')
                sent.append(rows.copy())
                reply = dict(step=step, rows=rows.tolist())
            frame_hash = wrist_slot.obs_hash(obs)
            journal.write(json.dumps(dict(progress, obs_sha256=frame_hash, command=reply), allow_nan=False) + '\n')
            journal.flush()
            if stop.is_set():
                raise RuntimeError('Cancelled before dispatch')
            v9_service.atomic(path.with_suffix('.json'), dict(step=step, decision=reply))
            if rows is None:
                actions = np.concatenate(sent) if sent else np.empty((0, 2, 9), np.float32)
                return progress, actions, frame_hash, replay.proof
            step += len(rows)
    raise RuntimeError('Simulator exited before terminal boundary')


def reserve(root, folder, lane, image, sha, rsi=None):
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
    if rsi and 'parent' in rsi:
        parent = rsi['parent']
        meta.update(resume=f"{parent['pair']}/{parent['lane']}", prefix_steps=parent['step'],
                    limit=parent['step'] + FOCUS)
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
    launch.update(pair=folder.parent.name, rsi=rsi)
    write(folder / 'launch.json', launch)
    write(run / 'launch.json', launch)
    return entry, port, run, launch


def container_id(launch):
    """Match only this random CP3 command, project label and pinned image."""
    script = launch['command'][-1]
    live = subprocess.check_output(['docker', 'ps', '--no-trunc', '--filter',
              'label=phyrc.project=PhyRC_2027', '--format', '{{.ID}} {{.Command}}'],
              text=True, timeout=5)
    for line in live.splitlines():
        cid, _, command = line.partition(' ')
        if script in command and re.fullmatch('[a-f0-9]{64}', cid):
            data = subprocess.check_output(['docker', 'inspect', '--format',
                    '{{.Image}} {{json .Config.Cmd}}', cid], text=True, timeout=5)
            image, _, args = data.partition(' ')
            if image == launch['image_id'] and json.loads(args) == [script]:
                return cid
    return None


def terminate(proc, launch, cid):
    """Stop only this run's container, even if the docker client died first."""
    try:
        owned = cid or container_id(launch)
        if owned:
            subprocess.run(['docker', 'stop', '--time', '6', owned], timeout=12, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        print('Check CP3 cleanup for', launch['run'], error, flush=True)
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(timeout=5)
        except ProcessLookupError:
            pass


def simulate(root, folder, port, launch, arrays, choices):
    stop, service = Event(), Future()
    gate = strategy = None
    objective = None
    if launch.get('rsi'):
        from .advisor import Operator
        strategy = launch['rsi']['strategy'].copy()
        prefix = launch['meta']['prefix_steps']
        if 'parent' in launch['rsi']:
            objective = launch['rsi']['objective'].copy()
        gate = MaxGate(Operator(folder, launch['lane'], strategy.copy()), folder, launch['lane'],
                       stop, prefix=prefix)

    def dispatch():
        try:
            service.set_result(serve(port, folder, launch['lane'], arrays, choices, stop,
                                     gate=gate, strategy=strategy, objective=objective))
        except BaseException as error:
            service.set_exception(error)

    with (folder / 'sim.log').open('x') as log:
        proc = subprocess.Popen(launch['command'], cwd=root, start_new_session=True, stdout=log,
                                stderr=subprocess.STDOUT, env=dict(os.environ, PHYRC_IMAGE=check_zip.BASE))
        thread = Thread(target=dispatch, daemon=True)
        cid, next_check = None, time.monotonic() + 2
        try:
            thread.start()
            runtime = dict(run=launch['run'], pid=proc.pid, image_id=launch['image_id'], docker_id=None)
            write(folder / 'runtime.json', runtime)
            while proc.poll() is None:
                if service.done() and service.exception():
                    service.result()
                now = time.monotonic()
                deadline = gate.deadline if gate else None
                if deadline is not None and now >= deadline:
                    raise TimeoutError('Max decision timed out')
                if not cid and now >= next_check:
                    cid = container_id(launch)
                    if cid:
                        write(folder / 'runtime.json', dict(runtime, docker_id=cid))
                    next_check = now + 5
                time.sleep(.2)
            stop.set()
            if proc.returncode:
                raise RuntimeError(f'CP3 exited with {proc.returncode}. Inspect {log.name}')
            return service.result(timeout=10)
        except BaseException:
            stop.set()
            (port / 'failed').touch()
            terminate(proc, launch, cid)
            raise
        finally:
            stop.set()
            if thread.is_alive():
                thread.join(timeout=12)


def check_decisions(folder, trace, count, strategy, prefix=PREFIX, objective=None):
    """Reconcile every Max decision with its exact recorded public observation."""
    seen = 0
    with (folder / 'events.jsonl').open() as source:
        for line in source:
            row = json.loads(line)
            if 'decision' not in row:
                continue
            seen += 1
            step = row['step']
            obs = {key: values[step] for key, values in trace.items()}
            if (row['max_decisions'] != seen or row['obs_sha256'] != wrist_slot.obs_hash(obs)
                    or row['tick'] != step - prefix):
                raise ValueError('Max decision does not match the recorded observation')
            path = folder / 'max' / f'{seen:02d}'
            inputs = read(path / 'input.json')
            accepted = read(path / 'accepted.json')
            if type(accepted['attempt']) is not int or accepted['attempt'] not in (1, 2):
                raise ValueError('Unknown Max attempt')
            attempt = path / f"try-{accepted['attempt']}"
            receipt = read(attempt / 'receipt.json')
            choice = accepted['reply']['action']
            if (inputs['sensors']['tick'] != row['tick'] or inputs['setting'] != strategy
                    or inputs['sensors'].get('objective') != objective or row.get('objective') != objective
                    or choice not in inputs['options']
                    or row['decision'] != dict(phase=inputs['phase'], choice=choice)
                    or (receipt['model'], receipt['effort'], receipt['status']) !=
                       ('gpt-6.3-astra', 'max', 'verified')
                    or accepted['receipt_sha256'] != digest(attempt / 'receipt.json')
                    or accepted['reply'] != read(attempt / 'response.json')):
                raise ValueError('Unverified or inconsistent Max decision')
            image = montage(obs['rgb'], folder.name, step, inputs['phase'], live=True)
            with Image.open(path / 'frame.png') as sent:
                if (sent.size != image.size or sent.mode != 'RGB'
                        or sent.tobytes() != image.tobytes()):
                    raise ValueError('Max input differs from the recorded public frame')
    if seen != count:
        raise ValueError('Incomplete Max decision history')


def verify(root, folder, entry, run, launch, response):
    from .lineage import annotate, load_prefix
    progress, actions, obs_hash, proof = response
    step, pull = progress['step'], progress['pull_at']
    rsi = launch['rsi'] or {}
    parent = rsi.get('parent')
    prefix = launch['meta']['prefix_steps']
    write(folder / 'progress.json', dict(progress, stage='verify', updated=time.time()))
    check_zip.check_source(root)
    if (launch['rsi'] and load_strategy(folder, launch['lane']) != launch['rsi']):
        raise ValueError('RSI plan changed during execution')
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
        fields, recorded = wrist_verify._trace(trace, step, launch['meta']['limit'])
        final = {k: value[step] for k, value in fields.items()}
        if not np.array_equal(recorded, actions) or wrist_slot.obs_hash(final) != obs_hash:
            raise ValueError('Trace actions or terminal camera observation changed')
        if parent:
            source = load_prefix(root.parent, parent)
            if (prefix != parent['step'] or launch['replay_sha256'] != parent['sha256']
                    or not np.array_equal(recorded[:prefix], source['actions'][:step])):
                raise ValueError('Recorded prefix differs from the verified parent')
        if rsi:
            check_decisions(folder, fields, progress.get('max_decisions', 0),
                            rsi['strategy'], prefix, rsi.get('objective'))
        video = folder / 'video.mp4'
        encode(trace, step, launch['lane'], progress['advance_at'], video,
               prefix=prefix, objective=rsi.get('objective'))
    # _scope in the legacy audit only permits restored slots. The checks above
    # bind this continuous replay to its own code, actions and terminal state.
    # Primary credit begins after the first pull. Later stages begin exactly
    # after the verified parent observation, never during its replay.
    at = progress['advance_at'] if parent else pull
    diag = dict(run=run.name, status=status, steps=step, replay_steps=min(step, prefix),
                advance_at=at, target=None, diagnostic=True, leaderboard_eligible=False)
    report, samples = sleeve_score._episode(run, launch['meta'], diag)
    awards = sleeve_score._replay(samples, report, diag, sleeve_score._official(run))
    sleeve_score._summarize(diag, report['result'], awards)
    diag.pop('target_sleeve_points')
    diag.pop('target')
    official = report['result'] or {}
    success = official['success'] if official.get('success_evaluated') else None
    diag.update(cp3_success=success, credit_boundary='verified_parent' if parent else 'first_pull', wrist_proof=proof,
                release_at=progress['advance_at'], trace_sha256=digest(trace_path),
                events_sha256=digest(folder / 'events.jsonl'), launch_sha256=digest(folder / 'launch.json'))
    write(folder / 'diagnostic.json', diag)
    result = dict(progress, **released_credit(diag), verified=True, cp3_success=success, leaderboard_eligible=False,
                  status='done' if pull is not None else 'blocked', updated=time.time(),
                  video_sha256=digest(video), diagnostic_sha256=digest(folder / 'diagnostic.json'))
    if launch['rsi']:
        result.update(launch['rsi'])
    annotate(folder, result, diag, trace_path, launch)
    write(folder / 'result.json', result)
    write(folder / 'progress.json', result)


def main(argv=None):
    from .results import pair_name
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True, type=Path)
    parser.add_argument('--lane', choices=('A', 'B'), required=True)
    parser.add_argument('--pair', type=pair_name, required=True)
    parser.add_argument('--check-only', action='store_true')
    parser.add_argument('--rsi', action='store_true', help='Use the frozen pair plan and Max decisions')
    args = parser.parse_args(argv)
    base = args.base.resolve(strict=True)
    folder = base / 'runs' / args.pair / args.lane
    if folder.resolve() != folder:
        raise ValueError('Unexpected run link')
    rsi = load_strategy(folder, args.lane) if args.rsi else None
    root, image, (arrays, choices, sha) = preflight(base, args.lane, (rsi or {}).get('parent'))
    if args.check_only:
        print(args.lane, 'Ready', len(arrays['actions']), 'steps before handoff', sha)
        return
    if not args.rsi and (folder.parent / 'plan.json').exists():
        raise ValueError('An existing RSI plan requires --rsi')
    with (root / 'output/score-first.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        folder.mkdir(mode=0o700, parents=True)
        write(folder / 'progress.json', dict(stage='startup', status='running', step=0, updated=time.time()))
        try:
            entry, port, run, launch = reserve(root, folder, args.lane, image, sha, rsi)
            try:
                response = simulate(root, folder, port, launch, arrays, choices)
            finally:
                shutil.rmtree(port)
            verify(root, folder, entry, run, launch, response)
        except BaseException as error:
            last = read(folder / 'progress.json')
            reason = 'worker_error'
            if last.get('stage') == 'awaiting_max':
                reason = 'max_timeout' if isinstance(error, TimeoutError) else 'max_error'
            write(folder / 'progress.json', dict(last, status='error', reason=reason, updated=time.time()))
            raise


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    main()
