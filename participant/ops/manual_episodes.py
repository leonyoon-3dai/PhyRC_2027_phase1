"""Independent human-operated episodes and a trusted native simulator worker."""

import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import fcntl
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
from stat import S_IMODE, S_IXGRP
import tempfile
import time
import uuid

import numpy as np

from participant.collection.boundary import CONTRACT, validate_action
from participant.collection.codex_actor import SOL_MODEL
from participant.collection.named_actions import CHANNELS, ROBOTS, pack
from participant.episode_studio.coordinates import OPERATOR_FRAME, robot_coordinates


ROOT = Path(__file__).resolve().parents[2]
IDENTITY = 'phyrc-interactive-episodes-v1'
DEFAULT_ROOT = ROOT / 'output' / IDENTITY
CAMERAS = tuple(CONTRACT['competition_access']['allowed_cameras'])
ROBOTS_STATUS = ({'id': 'R0', 'name': 'Robot 0'}, {'id': 'R1', 'name': 'Robot 1'})
REQUEST_ID = re.compile(r'[A-Za-z0-9_.-]{1,128}\Z')
EPISODE_ID = re.compile(r'episode-[0-9a-f]{32}\Z')
RAW_FILES = ('policy.hdf5', 'audit.hdf5', 'run_metadata.json', 'capture.json')
EXACT_COMMANDS = {
    '에피소드 시작': 'start', '새 에피소드 시작': 'start', '다음 에피소드': 'start', '실험 시작': 'start',
    '저장': 'finish', '종료': 'finish', '저장하고 종료': 'finish',
    '버리기': 'discard', '폐기': 'discard', '정지': 'stop', '관찰': 'observe',
    '마찰 재검증': 'revalidate',
}
METRIC_QUANTITY = re.compile(
    r'\d+(?:\.\d+)?\s*(?:mm\b|cm\b|km\b|m\b|deg\b|rad\b|[°도]|밀리미터|센티미터|미터|라디안)', re.IGNORECASE)
METRIC_CLARIFICATION = '거리나 각도를 목표로 하는 명령은 지원하지 않습니다. 정규화 속도와 동작 시간을 지정하세요.'
POSE_JOINTS = {'lift': 'lift_joint', 'wrist_yaw': 'wrist_yaw_joint',
               'wrist_pitch': 'wrist_pitch_joint', 'wrist_roll': 'wrist_roll_joint'}
EXTENSION_JOINTS = tuple(f'arm_l{index}_joint' for index in range(1, 5))
FINGER_JOINTS = ('gripper_finger_left_joint', 'gripper_finger_right_joint')
MOVES = {
    'forward': ('base_forward', 1.), 'reverse': ('base_forward', -1.),
    'left': ('base_left', 1.), 'right': ('base_left', -1.),
    'counterclockwise': ('base_CCW_yaw', 1.), 'clockwise': ('base_CCW_yaw', -1.),
    'raise': ('lift', 1.), 'lower': ('lift', -1.),
    'extend': ('arm_extension', 1.), 'retract': ('arm_extension', -1.),
    'wrist_yaw_left': ('wrist_yaw', 1.), 'wrist_yaw_right': ('wrist_yaw', -1.),
    'wrist_pitch_up': ('wrist_pitch', 1.), 'wrist_pitch_down': ('wrist_pitch', -1.),
    'wrist_roll_left': ('wrist_roll', 1.), 'wrist_roll_right': ('wrist_roll', -1.),
    'open': ('gripper', -1.), 'close': ('gripper', 1.),
}
SYSTEM_COMMANDS = ('start', 'finish', 'discard', 'observe', 'stop', 'revalidate', 'move', 'clarify')
DIRECT_COMMANDS = ('start', 'finish', 'discard', 'stop', 'move')
SCHEMA_PROPERTIES = {
    'kind': {'type': 'string', 'enum': list(SYSTEM_COMMANDS)},
    'moves': {'type': 'array', 'maxItems': 2, 'items': {
        'type': 'object', 'additionalProperties': False, 'required': ['robot', 'motion'],
        'properties': {'robot': {'type': 'string', 'enum': ['R0', 'R1']},
                       'motion': {'type': 'string', 'enum': list(MOVES)}}}},
    'steps': {'type': 'integer', 'minimum': 1, 'maximum': 20},
    'speed': {'type': 'number', 'minimum': .01, 'maximum': 1.},
    'message': {'type': 'string'},
}
PARSE_SCHEMA = {'type': 'object', 'properties': SCHEMA_PROPERTIES,
                'required': list(SCHEMA_PROPERTIES), 'additionalProperties': False}


def now():
    return datetime.now(timezone.utc).isoformat()


def json_text(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def json_file(path):
    return json.loads(path.read_text(encoding='utf-8'))


class CommandError(ValueError):
    pass


class ControlConflict(CommandError):
    """A direct control conflicts with the current episode or command queue."""


class NativeEpisodeError(RuntimeError):
    """An operator-facing failure with an explicitly authored safe message."""

    def __init__(self, message, *, transition_count=None):
        super().__init__(message)
        self.transition_count = transition_count


class ManualEpisodes:
    """Database API shared by the trusted web bridge and the single worker."""

    def __init__(self, root=DEFAULT_ROOT):
        self.root = Path(root).resolve()
        self.root.mkdir(mode=0o750, parents=True, exist_ok=True)
        self.root.chmod(S_IMODE(self.root.stat().st_mode) | S_IXGRP)
        self.database = self.root / 'episodes.sqlite3'
        with closing(sqlite3.connect(self.database, timeout=10, isolation_level=None)) as db:
            db.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS worker_state (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1), heartbeat TEXT, episode_id TEXT
                );
                INSERT OR IGNORE INTO worker_state(singleton) VALUES(1);
                CREATE TABLE IF NOT EXISTS episodes (
                    id TEXT PRIMARY KEY, phase TEXT NOT NULL, created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL, step INTEGER NOT NULL DEFAULT 0, frame_revision INTEGER,
                    robots TEXT, profile TEXT, error TEXT, archive TEXT
                );
                CREATE TABLE IF NOT EXISTS commands (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT UNIQUE NOT NULL,
                    text TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'queued', submitted_at TEXT NOT NULL,
                    episode_id TEXT, error TEXT
                );
                CREATE TABLE IF NOT EXISTS direct_commands (
                    command_seq INTEGER PRIMARY KEY REFERENCES commands(seq), payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
                    episode_id TEXT, request_id TEXT, kind TEXT NOT NULL, data TEXT NOT NULL
                );
            ''')
        self.database.chmod(0o600)

    @contextmanager
    def connection(self, *, write=False):
        with closing(sqlite3.connect(self.database, timeout=10, isolation_level=None)) as db:
            db.row_factory = sqlite3.Row
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            try:
                yield db
            except BaseException:
                db.rollback()
                raise
            else:
                db.commit()

    @staticmethod
    def log(db, kind, data, *, episode_id=None, request_id=None):
        return db.execute('INSERT INTO events(created_at,episode_id,request_id,kind,data) VALUES(?,?,?,?,?)',
                          (now(), episode_id, request_id, kind, json_text(data))).lastrowid

    def submit(self, text, request_id):
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1024:
            raise CommandError('명령을 1~1024자로 입력하세요.')
        if not isinstance(request_id, str) or not REQUEST_ID.fullmatch(request_id):
            raise CommandError('잘못된 요청 ID입니다.')
        text = text.strip()
        with self.connection(write=True) as db:
            old = db.execute('SELECT * FROM commands WHERE request_id=?', (request_id,)).fetchone()
            if old:
                if old['text'] != text:
                    raise CommandError('동일한 요청 ID에 다른 명령을 보낼 수 없습니다.')
                return dict(old)
            stamp = now()
            episode_id = db.execute('SELECT episode_id FROM worker_state WHERE singleton=1').fetchone()[0]
            newest = db.execute('INSERT INTO commands(request_id,text,submitted_at,episode_id) VALUES(?,?,?,?)',
                                (request_id, text, stamp, episode_id)).lastrowid
            self.log(db, 'command_queued', {'text': text, 'command_seq': newest},
                     episode_id=episode_id, request_id=request_id)
            return dict(db.execute('SELECT * FROM commands WHERE seq=?', (newest,)).fetchone())

    def submit_control(self, payload):
        control, _ = validate_control(payload)
        request_id, kind, episode_id = (control[key] for key in ('request_id', 'kind', 'episode_id'))
        encoded = json_text(control)
        with self.connection(write=True) as db:
            old = db.execute('SELECT * FROM commands WHERE request_id=?', (request_id,)).fetchone()
            if old is not None:
                direct = db.execute('SELECT payload FROM direct_commands WHERE command_seq=?', (old['seq'],)).fetchone()
                if direct is None or direct['payload'] != encoded:
                    raise ControlConflict('동일한 요청 ID에 다른 명령을 보낼 수 없습니다.')
                return dict(old, control=control)
            active = db.execute('SELECT e.id,e.phase FROM worker_state w LEFT JOIN episodes e ON e.id=w.episode_id '
                                'WHERE w.singleton=1').fetchone()
            if kind == 'start':
                if active['id'] is not None:
                    raise ControlConflict('현재 실험을 저장하거나 폐기한 다음 새 실험을 시작하세요.')
            elif active['id'] != episode_id or active['phase'] != 'active':
                raise ControlConflict('선택한 실험이 활성 상태가 아닙니다. 현재 실험을 확인하세요.')
            if kind in ('start', 'move') and db.execute(
                    "SELECT 1 FROM commands WHERE status IN ('queued','working') LIMIT 1").fetchone():
                raise ControlConflict('이전 명령을 처리하고 있습니다. 완료 후 다시 입력하세요.')
            newest = db.execute('INSERT INTO commands(request_id,text,submitted_at,episode_id) VALUES(?,?,?,?)',
                                (request_id, '', now(), episode_id)).lastrowid
            db.execute('INSERT INTO direct_commands(command_seq,payload) VALUES(?,?)', (newest, encoded))
            self.log(db, 'command_queued', {'control': control, 'command_seq': newest},
                     episode_id=episode_id, request_id=request_id)
            return dict(db.execute('SELECT * FROM commands WHERE seq=?', (newest,)).fetchone(), control=control)

    def status(self):
        with self.connection() as db:
            worker = db.execute('SELECT * FROM worker_state WHERE singleton=1').fetchone()
            row = db.execute('SELECT * FROM episodes ORDER BY rowid DESC LIMIT 1').fetchone()
            saved = db.execute("SELECT id AS episode_id,archive,step FROM episodes WHERE phase='saved' "
                               "ORDER BY rowid DESC LIMIT 1").fetchone()
            queued = db.execute("SELECT count(*) FROM commands WHERE status IN ('queued','working')").fetchone()[0]
            revision = db.execute('SELECT coalesce(max(seq),0) FROM events').fetchone()[0]
        episode = dict(row) if row else None
        if episode:
            for key in ('robots', 'profile', 'error'):
                if episode[key] is not None:
                    episode[key] = json.loads(episode[key])
        phase = episode['phase'] if episode else 'idle'
        robots = (episode['robots'] or ROBOTS_STATUS) if episode else ROBOTS_STATUS
        simulation_time_s = robots[0].get('simulation_time_s')
        if episode:
            episode['simulation_time_s'] = simulation_time_s
        return dict(schema=IDENTITY, revision=revision, episode=episode, phase=phase, queued=queued,
                    robots=robots, simulation_time_s=simulation_time_s,
                    operator_frame=OPERATOR_FRAME, direct_controls=True,
                    last_saved=dict(saved) if saved else None, parser_model=SOL_MODEL, parser_effort='ultra',
                    camera_keys=CAMERAS, cameras={key: dict(revision=episode['frame_revision'] if episode else None)
                                                   for key in CAMERAS},
                    worker_heartbeat=worker['heartbeat'],
                    polling_ms=250 if queued or phase in ('active', 'starting', 'finishing') else 1000)

    def events(self, after=0, limit=100):
        if type(after) is not int or after < 0 or type(limit) is not int or not 1 <= limit <= 500:
            raise CommandError('잘못된 이벤트 조회 범위입니다.')
        with self.connection() as db:
            rows = db.execute('SELECT * FROM events WHERE seq>? ORDER BY seq LIMIT ?', (after, limit)).fetchall()
        return [dict(row, data=json.loads(row['data'])) for row in rows]

    def frame(self, camera, version=None):
        if camera not in CAMERAS:
            raise CommandError('지정된 공개 카메라만 열 수 있습니다.')
        if version is None:
            episode = self.status()['episode']
            if episode is None or episode['frame_revision'] is None:
                raise FileNotFoundError(camera)
            episode_id, revision = episode['id'], str(episode['frame_revision'])
        else:
            episode_id, _, revision = version.partition(':')
            if not EPISODE_ID.fullmatch(episode_id) or not re.fullmatch(r'[1-9][0-9]{0,9}', revision):
                raise CommandError('잘못된 카메라 프레임입니다.')
        path = self.root / 'live' / episode_id / revision / f'{camera}.jpg'
        if path.resolve() != path or not path.is_file():
            raise FileNotFoundError(camera)
        return path


def movement_action(moves, steps):
    if not 1 <= len(moves) <= 2:
        raise CommandError('동작은 R0 또는 R1을 지정해야 합니다.')
    rows = {name: dict.fromkeys(CHANNELS, 0.) for name in ROBOTS}
    seen = set()
    for move in moves:
        if (not isinstance(move, dict) or set(move) != {'robot', 'motion', 'speed'}
                or move['robot'] not in ('R0', 'R1') or move['robot'] in seen
                or not isinstance(move['motion'], str) or move['motion'] not in MOVES
                or type(move['speed']) not in (int, float) or not .01 <= move['speed'] <= 1.):
            raise CommandError('한 명령에서 각 로봇에 하나의 명확한 동작을 지정하세요.')
        robot, motion, speed = (move[key] for key in ('robot', 'motion', 'speed'))
        seen.add(robot)
        channel, polarity = MOVES[motion]
        rows[ROBOTS[int(robot[-1])]][channel] = polarity if channel == 'gripper' else polarity * speed
    return validate_action(pack(rows), steps)


def validate_control(payload):
    if not isinstance(payload, dict) or set(payload) != {'request_id', 'kind', 'episode_id', 'moves', 'steps'}:
        raise CommandError('직접 조작 명령 형식이 올바르지 않습니다.')
    request_id, kind, episode_id, moves, steps = (payload[key] for key in (
        'request_id', 'kind', 'episode_id', 'moves', 'steps'))
    if not isinstance(request_id, str) or not REQUEST_ID.fullmatch(request_id):
        raise CommandError('잘못된 요청 ID입니다.')
    if kind not in DIRECT_COMMANDS or not isinstance(moves, list) or type(steps) is not int or not 1 <= steps <= 20:
        raise CommandError('직접 조작의 명령 또는 동작 범위를 확인하세요.')
    if kind == 'start':
        if episode_id is not None:
            raise CommandError('새 실험에는 기존 실험 ID를 지정할 수 없습니다.')
    elif not isinstance(episode_id, str) or not EPISODE_ID.fullmatch(episode_id):
        raise CommandError('직접 조작에 올바른 실험 ID가 필요합니다.')
    action = None
    if kind == 'move':
        action = movement_action(moves, steps)
        moves = [dict(robot=move['robot'], motion=move['motion'], speed=float(move['speed']))
                 for move in sorted(moves, key=lambda move: move['robot'])]
    else:
        if steps != 1 or moves:
            raise CommandError('실험 관리 명령은 동작 없이 1단계로 지정하세요.')
        moves = []
    return dict(request_id=request_id, kind=kind, episode_id=episode_id, moves=moves, steps=steps), action


def translate(parsed):
    """Validate the model's literal translation and pack only repo-native controls."""
    if not isinstance(parsed, dict) or set(parsed) != set(SCHEMA_PROPERTIES):
        raise CommandError('명령 형식이 올바르지 않습니다.')
    kind, moves, steps, speed = (parsed[key] for key in ('kind', 'moves', 'steps', 'speed'))
    if (kind not in SYSTEM_COMMANDS or not isinstance(moves, list) or type(steps) is not int or not 1 <= steps <= 20
            or type(speed) not in (int, float) or not .01 <= speed <= 1. or not isinstance(parsed['message'], str)):
        raise CommandError('지정된 명령 또는 동작 범위를 확인하세요.')
    if kind != 'move':
        if moves:
            raise CommandError('실험 관리 명령에는 로봇 이동을 함께 넣을 수 없습니다.')
        return kind, None, 1
    if any(not isinstance(move, dict) or set(move) != {'robot', 'motion'} for move in moves):
        raise CommandError('한 명령에서 각 로봇에 하나의 명확한 동작을 지정하세요.')
    return kind, movement_action([dict(move, speed=speed) for move in moves], steps), steps


class TextParser:
    def __init__(self, directory):
        self.directory = directory
        self.actor = None

    def __call__(self, text):
        from participant.collection.codex_app_actor import AppActor

        if self.actor is None:
            binary = (ROOT / '.runtime/codex-0.166.0/node_modules/@openai/codex-linux-x64'
                      / 'vendor/x86_64-unknown-linux-musl/bin/codex')
            self.actor = AppActor(self.directory / uuid.uuid4().hex, model=SOL_MODEL, effort='ultra',
                                  timeout_s=45, binary_path=binary, allow_text_only=True)
        prompt = ('Translate only the current human instruction into the exact JSON schema. Do not choose an action '
                  'on the human’s behalf. Do not infer direction or robot when unspecified. Interpret both robots as '
                  'one simultaneous movement per specified robot. Do not carry intent forward from earlier input. '
                  'Distinguish finish/save, discard/cancel, start/new episode, observe, stop, and revalidate physics. '
                  'For robot action use only the named native vocabulary. Use a short 4-transition pulse and .12 '
                  'normalized speed unless the operator specifies a duration or normalized speed. Duration may be '
                  'converted at 20 transitions/s within the allowed interval. A requested physical distance or angle '
                  'cannot be guaranteed by a native velocity pulse: ask for normalized speed and duration rather than '
                  'replacing a distance or angle by defaults. Open and close are explicit. Choose '
                  'clarify for an ambiguous, unsupported, sequential or unauthorized combined action, and give a '
                  'short Korean explanation in message. Keep moves empty and set steps to 1 for any non-movement command. Human input: '
                  + json_text(text))
        try:
            result = self.actor.invoke(prompt, [], PARSE_SCHEMA)
        except Exception:
            try:
                self.close()
            except Exception:
                pass
            raise
        if (result.get('model'), result.get('effort')) != (SOL_MODEL, 'ultra'):
            raise CommandError('지정된 명령 해석 모델을 확인하지 못했습니다.')
        return result['decision']

    def close(self):
        if self.actor is not None:
            actor, self.actor = self.actor, None
            actor.close()


def file_metadata(path):
    with path.open('rb') as stream:
        return dict(bytes=path.stat().st_size, sha256=hashlib.file_digest(stream, 'sha256').hexdigest())


def measured_robots(observation, joint_names):
    from math import atan2, degrees

    bases = np.asarray(observation['base_pose_world'], dtype=float).reshape(2, 7)
    grasp_poses = observation.get('grasp_pose_base')
    grasp_poses = np.asarray(grasp_poses, dtype=float) if grasp_poses is not None else None
    joints = np.asarray(observation['joint_position'], dtype=float)
    closed = np.asarray(observation['gripper_close_command'], dtype=bool).reshape(2)
    simulation_time_s = float(observation['simulation_time_s'])
    robots = []
    for index, (robot, pose, position, names, grip) in enumerate(
            zip(ROBOTS_STATUS, bases, joints, joint_names, closed, strict=True)):
        w, x, y, z = pose[3:] / np.linalg.norm(pose[3:])
        yaw = degrees(atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)))
        angles = dict(zip(names, position.tolist(), strict=True))
        robots.append(dict(robot, base_position=pose[:3].tolist(), base_yaw=yaw,
                           **{name: angles[joint] for name, joint in POSE_JOINTS.items()},
                           extension=sum(angles[joint] for joint in EXTENSION_JOINTS),
                           gripper_closed=bool(grip), gripper='closed' if grip else 'open',
                           gripper_joint_positions=[angles[joint] for joint in FINGER_JOINTS],
                           simulation_time_s=simulation_time_s))
        if grasp_poses is not None and grasp_poses.shape == (2, 7):
            try:
                robots[-1]['operator_frame'] = robot_coordinates(pose, grasp_poses[index])
            except ValueError:
                robots[-1]['operator_frame'] = None
    return robots


def observed_changes(before, after):
    changes = {}
    for origin, current in zip(before, after, strict=True):
        changes[origin['id']] = {
            'base_position_delta_m': [end - start for start, end in
                                      zip(origin['base_position'], current['base_position'], strict=True)],
            'base_yaw_delta_deg': (current['base_yaw'] - origin['base_yaw'] + 180.) % 360. - 180.,
            'lift_delta_m': current['lift'] - origin['lift'],
            'extension_delta_m': current['extension'] - origin['extension'],
            'wrist_delta_rad': {key: current[key] - origin[key] for key in ('wrist_yaw', 'wrist_pitch', 'wrist_roll')},
            'gripper_closed_before': origin['gripper_closed'],
            'gripper_closed_after': current['gripper_closed'],
            'gripper_joint_delta_rad': [end - start for start, end in
                                        zip(origin['gripper_joint_positions'], current['gripper_joint_positions'], strict=True)],
        }
    return changes


class NativeEpisode:
    """Host side of one independent human-controlled collector process."""

    def __init__(self, folder, episode_id, *, operator_source='human'):
        from participant.collection.codex_client import Simulator
        from participant.collection.physics_profile import CHECKPOINT_3
        from participant.ops import atlas_restore_practice as practice

        self.folder, self.id = folder, episode_id
        self.log_path = folder / 'simulator.log'
        self.sim = None
        self.log = None
        self.profile = None
        def override(name):
            return (name in ('PHYRC_STUDY_LANE', 'PHYRC_STUDY_GPU_UUID', 'GARMENT_X_OFFSETS')
                    or name.startswith(('STRETCH4_', 'HUMAN_', 'BOX_', 'ROBOT_', 'ROBOT1_', 'ROBOT2_')))

        try:
            room = practice.resources()
            if not practice.has_headroom(room):
                raise CommandError('새 시뮬레이터를 시작할 GPU 공간이 부족합니다.')
            lane = 'interactive-episodes' if operator_source == 'human' else 'interactive-episodes-qa'
            # The recorder runs as the container UID with our host GID. Both
            # must be able to remove an explicitly discarded temporary capture.
            launch = ('import os, runpy, sys; os.umask(0o002); sys.argv.pop(0); '
                      'runpy.run_path(sys.argv[0], run_name="__main__")')
            command = ['./run.sh', 'python', '-c', launch, '/scripts/collect_operator.py',
                       '--output', practice.out_path(folder / 'raw'),
                       '--source', operator_source, '--source-group', episode_id, '--model-id', f'{operator_source}-operator',
                       '--prompt', 'Independent human-operated dressing episode. The isolated model only translates text.',
                       '--max-steps', '18000', '--input-timeout', '900']
            for parent in folder.parents:
                if parent == ROOT / 'output':
                    break
                mode = S_IMODE(parent.stat().st_mode)
                if not mode & S_IXGRP:
                    parent.chmod(mode | S_IXGRP)
            self.log = self.log_path.open('w', encoding='utf-8')
            before = {name: value for name, value in os.environ.items() if override(name)}
            try:
                practice.prepare(room['uuid'], lane_name=lane, physics_profile=CHECKPOINT_3)
                self.sim = Simulator(command, ROOT, self.log, timeout_s=600)
            finally:
                for name in tuple(os.environ):
                    if override(name) and name not in before:
                        del os.environ[name]
                os.environ.update(before)
            ready = self.sim.receive()
            if ready.get('ready') is not True or self.sim.observation_step != 0:
                raise NativeEpisodeError('새 시뮬레이터가 첫 관측을 확인하지 못했습니다.')
            self.observation = ready['observation']
            self.joint_names = ready['public_interface']['joint_names']
            try:
                self.revalidate()
            except (OSError, ValueError, RuntimeError):
                raise NativeEpisodeError('체크포인트 3 마찰값을 확인하지 못해 실험을 시작하지 않았습니다.') from None
            self.sim.timeout_s = 75
        except BaseException:
            self.close()
            raise

    @property
    def step(self):
        return self.sim.observation_step

    def revalidate(self):
        from participant.collection.physics_profile import CHECKPOINT_3, verify_friction_log

        self.profile = None
        self.profile = verify_friction_log(self.log_path, CHECKPOINT_3)
        return self.profile

    def dispatch(self, tool, arguments=None):
        answer = self.sim.dispatch(tool, arguments)
        self.observation = answer if tool == 'observe' else answer.get('observation', self.observation)
        return answer

    def finish(self):
        step = self.step
        result = self.sim.dispatch('finish_episode')
        code = self.sim.close()
        self.sim = None
        if code or not result.get('complete') or step < 1:
            raise NativeEpisodeError('수집기가 기록 완료를 확인하지 못했습니다.')
        return step

    def close(self):
        try:
            if self.sim is not None:
                sim, self.sim = self.sim, None
                try:
                    if sim.pending_request is None and sim.process.poll() is None:
                        sim.dispatch('finish_episode')
                finally:
                    sim.close()
        finally:
            if self.log is not None and not self.log.closed:
                self.log.close()


class EpisodeWorker:
    def __init__(self, store, *, parser=None, runtime_factory=None, operator_source='human'):
        self.store = store
        self.parser = parser or TextParser(store.root / 'parser')
        self.operator_source = operator_source
        self.runtime_factory = runtime_factory or partial(NativeEpisode, operator_source=operator_source)
        self.episode_id = None
        self.runtime = None
        self.frame_revision = 0
        self.last_observe = 0.
        self.last_heartbeat = 0.
        for name in ('staging', 'live', 'saved'):
            path = store.root / name
            path.mkdir(mode=0o770 if name == 'staging' else 0o750, exist_ok=True)
            if name == 'staging':
                path.chmod(0o770)

    def _episode_update(self, phase, **fields):
        with self.store.connection(write=True) as db:
            current = db.execute('SELECT phase FROM episodes WHERE id=?', (self.episode_id,)).fetchone()
            stamp = now()
            db.execute('UPDATE episodes SET phase=?,updated_at=?,step=coalesce(?,step),'
                       'frame_revision=coalesce(?,frame_revision),robots=coalesce(?,robots),'
                       'profile=coalesce(?,profile),error=?,archive=coalesce(?,archive) WHERE id=?',
                       (phase, stamp, fields.get('step'), fields.get('frame_revision'), fields.get('robots'),
                        fields.get('profile'), fields.get('error'), fields.get('archive'), self.episode_id))
            active = self.episode_id if phase in ('starting', 'active', 'finishing') else None
            db.execute('UPDATE worker_state SET heartbeat=?,episode_id=? WHERE singleton=1', (stamp, active))
            if current and current['phase'] != phase:
                self.store.log(db, 'episode_phase', {'phase': phase, 'step': fields.get('step')},
                               episode_id=self.episode_id)

    def _publish_frame(self):
        from PIL import Image

        observation = self.runtime.observation
        images = np.asarray(observation['rgb'])
        if images.shape != (len(CAMERAS), 256, 256, 3) or images.dtype.kind not in 'iu' or images.min() < 0 or images.max() > 255:
            raise NativeEpisodeError('공개 카메라 5개의 영상을 확인하지 못했습니다.')
        robots = measured_robots(observation, self.runtime.joint_names)
        parent = self.store.root / 'live' / self.episode_id
        parent.mkdir(mode=0o750, exist_ok=True)
        self.frame_revision += 1
        with tempfile.TemporaryDirectory(dir=parent) as temp:
            folder = Path(temp) / 'frames'
            folder.mkdir(mode=0o750)
            for camera, image in zip(CAMERAS, images, strict=True):
                Image.fromarray(image.astype(np.uint8)).save(folder / f'{camera}.jpg', quality=85)
            folder.rename(parent / str(self.frame_revision))
        self._episode_update('active', step=self.runtime.step, frame_revision=self.frame_revision, robots=json_text(robots),
                             profile=json_text(self.runtime.profile))
        self.last_observe = time.monotonic()
        for old in parent.iterdir():
            if old.name.isdigit() and int(old.name) <= self.frame_revision - 3:
                shutil.rmtree(old)
        return robots

    def _start(self):
        if self.runtime is not None:
            raise CommandError('현재 실험을 저장하거나 폐기한 다음 새 실험을 시작하세요.')
        if hasattr(self.parser, 'close'):
            self.parser.close()
        self.episode_id = 'episode-' + uuid.uuid4().hex
        self.frame_revision = 0
        stamp = now()
        with self.store.connection(write=True) as db:
            db.execute('INSERT INTO episodes(id,phase,created_at,updated_at) VALUES(?,?,?,?)',
                       (self.episode_id, 'starting', stamp, stamp))
            db.execute('UPDATE worker_state SET heartbeat=?,episode_id=? WHERE singleton=1', (stamp, self.episode_id))
            self.store.log(db, 'episode_phase', {'phase': 'starting', 'step': 0}, episode_id=self.episode_id)
        staging = self.store.root / 'staging' / self.episode_id
        staging.mkdir(mode=0o770)
        staging.chmod(0o770)
        self.runtime = self.runtime_factory(staging, self.episode_id)
        self._publish_frame()
        return {'episode_id': self.episode_id, 'step': 0, 'profile': self.runtime.profile}

    def _finish(self, request_id):
        if self.runtime.step < 1:
            raise CommandError('저장할 동작 전이가 없습니다. 실험을 폐기하거나 동작을 기록하세요.')
        self._episode_update('finishing')
        runtime = self.runtime
        count = runtime.finish()
        staging = self.store.root / 'staging' / self.episode_id
        capture = json_file(staging / 'raw' / 'capture.json')
        if (capture.get('complete') is not True or capture.get('termination_reason') != 'operator_finished'
                or capture.get('steps') != count):
            raise NativeEpisodeError('수집 종료 정보에서 저장할 원본 기록을 확인하지 못했습니다.')
        files = {f'raw/{name}': file_metadata(staging / 'raw' / name) for name in RAW_FILES}
        for name in ('policy.hdf5', 'audit.hdf5'):
            if capture.get('files', {}).get(name) != files[f'raw/{name}']['sha256']:
                raise NativeEpisodeError('원본 HDF5와 수집기 검증값이 일치하지 않습니다.')
        with self.store.connection() as db:
            created_at = db.execute('SELECT created_at FROM episodes WHERE id=?', (self.episode_id,)).fetchone()[0]
            rows = db.execute('SELECT e.* FROM events e LEFT JOIN commands c ON e.request_id=c.request_id '
                              'WHERE e.episode_id=? OR c.episode_id=? ORDER BY e.seq',
                              (self.episode_id, self.episode_id)).fetchall()
        archive = 'saved/' + self.episode_id
        saved_at = now()
        receipt = {'archive': archive, 'step': count}
        events = [dict(event, data=json.loads(event['data'])) for event in rows]
        events.append(dict(seq=None, created_at=saved_at, episode_id=self.episode_id,
                           request_id=request_id, kind='command_ack', data=receipt))
        parsed = [event['data'] for event in events if event['kind'] == 'command_parsed']
        control_modes = sorted({command['parser'] for command in parsed if command.get('parser')})
        model_calls = sorted({(command['model'], command['effort']) for command in parsed if command.get('model')})
        manifest = dict(schema=IDENTITY, episode_id=self.episode_id, operator_source=self.operator_source,
                        parser_model=SOL_MODEL, parser_effort='ultra', control_modes=control_modes,
                        used_parser_models=[dict(model=model, effort=effort) for model, effort in model_calls],
                        profile=runtime.profile, transitions=count,
                        created_at=created_at, saved_at=saved_at, files=files, events=events)
        runtime.close()
        self.runtime = None
        package = staging / 'archive'
        package.mkdir(mode=0o750)
        (package / 'raw').mkdir(mode=0o750)
        for name in RAW_FILES:
            (staging / 'raw' / name).rename(package / 'raw' / name)
        (package / 'episode.json').write_text(json_text(manifest), encoding='utf-8')
        package.rename(self.store.root / 'saved' / self.episode_id)
        self._episode_update('saved', step=count, archive=archive)
        self.episode_id = None
        shutil.rmtree(staging, ignore_errors=True)
        return receipt

    def _discard(self, *, phase='discarded', error=None):
        episode_id = self.episode_id
        try:
            if self.runtime is not None:
                runtime, self.runtime = self.runtime, None
                runtime.close()
        finally:
            if episode_id:
                staging = self.store.root / 'staging' / episode_id
                if staging.exists():
                    shutil.rmtree(staging)
                self._episode_update(phase, error=json_text(error) if error else None)
                self.episode_id = None

    def _interpret(self, row):
        after = time.monotonic()
        direct = row['control'] is not None
        if direct:
            control, action = validate_control(json.loads(row['control']))
            if control['request_id'] != row['request_id'] or control['episode_id'] != row['episode_id']:
                raise CommandError('직접 조작 명령의 실험 연결을 확인하지 못했습니다.')
            kind, steps = control['kind'], control['steps']
            parsed_event = dict(kind=kind, moves=control['moves'], steps=steps, model=None, effort=None, parser='direct')
        else:
            text = row['text']
            exact = EXACT_COMMANDS.get(text)
            if exact is not None:
                parsed = dict(kind=exact, moves=[], steps=1, speed=1., message='')
            else:
                try:
                    parsed = self.parser(text)
                except Exception as exc:
                    if isinstance(exc, CommandError):
                        raise
                    raise CommandError('명령 해석을 기다리다 시간이 초과됐습니다.' if isinstance(exc, TimeoutError)
                                       else '명령 해석 모델에서 응답을 받지 못했습니다.') from None
            kind, action, steps = translate(parsed)
            if kind == 'move' and METRIC_QUANTITY.search(text):
                raise CommandError(METRIC_CLARIFICATION)
            parsed_event = dict(kind=kind, moves=parsed['moves'], steps=steps, speed=parsed['speed'],
                                model=None if exact else SOL_MODEL, effort=None if exact else 'ultra',
                                parser='exact' if exact else 'model')
        parsed_event['elapsed_ms'] = round((time.monotonic() - after) * 1000)
        with self.store.connection(write=True) as db:
            self.store.log(db, 'command_parsed', parsed_event,
                           episode_id=self.episode_id, request_id=row['request_id'])
        if kind == 'clarify':
            raise CommandError(parsed['message'][:350] or '로봇과 동작을 명확히 지정하세요.')
        if kind == 'start':
            return self._start()
        if self.runtime is None:
            raise CommandError('새 실험 시작을 먼저 요청하세요.')
        if row['episode_id'] != self.episode_id:
            raise CommandError('명령을 보낸 실험이 바뀌었습니다. 현재 실험에서 다시 입력하세요.')
        if kind == 'finish':
            return self._finish(row['request_id'])
        if kind == 'discard':
            self._discard()
            return {'discarded': True}
        if kind == 'revalidate':
            try:
                profile = self.runtime.revalidate()
            except (OSError, ValueError, RuntimeError):
                self.runtime.profile = None
                self._episode_update('active', profile=json_text({'verified': False}))
                raise CommandError('체크포인트 3의 마찰값을 확인하지 못했습니다. 동작이 보류됩니다.') from None
            self._episode_update('active', profile=json_text(profile))
            return {'profile': profile, 'step': self.runtime.step}
        if kind == 'observe':
            self.runtime.dispatch('observe')
            self._publish_frame()
            return {'step': self.runtime.step, 'transition_count': 0}

        before = self.runtime.step
        initial = measured_robots(self.runtime.observation, self.runtime.joint_names) if direct else None
        if kind == 'stop':
            action = np.zeros((len(ROBOTS), len(CHANNELS)), dtype=np.float32)
            answer = self.runtime.dispatch('stop')
        elif not self.runtime.profile:
            raise CommandError('마찰값을 다시 확인한 뒤 동작할 수 있습니다.')
        else:
            answer = self.runtime.dispatch('act', {'action': action.tolist(), 'steps': steps})
        acknowledged = self.runtime.step - before
        if not answer.get('active') or acknowledged != steps:
            raise NativeEpisodeError(f'수집기가 요청한 {steps}단계 중 {acknowledged}단계를 확인한 뒤 종료됐습니다.',
                                     transition_count=acknowledged)
        current = self._publish_frame()
        receipt = {'step': self.runtime.step, 'transition_count': acknowledged}
        if direct:
            receipt.update(applied_action=action.tolist(), observed_changes=observed_changes(initial, current))
        return receipt

    def next_command(self):
        with self.store.connection(write=True) as db:
            monotonic = time.monotonic()
            if monotonic - self.last_heartbeat >= 3.:
                db.execute('UPDATE worker_state SET heartbeat=? WHERE singleton=1', (now(),))
                self.last_heartbeat = monotonic
            row = db.execute("SELECT c.*,d.payload AS control FROM commands c LEFT JOIN direct_commands d ON d.command_seq=c.seq "
                             "WHERE c.status='queued' ORDER BY c.seq LIMIT 1").fetchone()
            if row:
                db.execute("UPDATE commands SET status='working' WHERE seq=?", (row['seq'],))
                self.store.log(db, 'command_started', {}, episode_id=row['episode_id'], request_id=row['request_id'])
        if row is None:
            return False
        episode_id = self.episode_id
        error = None
        try:
            result = self._interpret(row)
        except CommandError as exc:
            error = {'code': 'command_error', 'message': str(exc)}
            episode_id = self.episode_id or episode_id
            if self.runtime is None and self.episode_id is not None:
                self._discard(phase='failed', error=error)
        except Exception as exc:
            from participant.collection.codex_client import SimulatorRequestRejected

            episode_id = self.episode_id or episode_id
            message = '시뮬레이터 명령 또는 기록을 확인하지 못했습니다.'
            if isinstance(exc, NativeEpisodeError):
                message = str(exc)
            elif isinstance(exc, TimeoutError):
                message = '시뮬레이터 응답 시간 제한을 초과했습니다.'
            elif isinstance(exc, SimulatorRequestRejected):
                message = '시뮬레이터가 해당 명령을 거부했습니다.'
            error = {'code': 'worker_error', 'type': type(exc).__name__, 'message': message}
            if isinstance(exc, NativeEpisodeError) and exc.transition_count is not None:
                error['transition_count'] = exc.transition_count
            sim = getattr(self.runtime, 'sim', None)
            if self.episode_id is not None and (self.runtime is None or getattr(sim, 'pending_request', None) is not None
                                               or isinstance(exc, (OSError, RuntimeError))):
                try:
                    archive = self.store.root / 'saved' / self.episode_id / 'episode.json'
                    if archive.is_file():
                        count = json_file(archive)['transitions']
                        relative = 'saved/' + self.episode_id
                        self._episode_update('saved', step=count, archive=relative)
                        shutil.rmtree(self.store.root / 'staging' / self.episode_id, ignore_errors=True)
                        self.episode_id = None
                        result = {'archive': relative, 'step': count}
                        error = None
                    else:
                        self._discard(phase='failed', error=error)
                except Exception:
                    error['cleanup_deferred'] = True
        with self.store.connection(write=True) as db:
            status = 'failed' if error else 'done'
            target = self.episode_id or episode_id
            db.execute('UPDATE commands SET status=?,error=?,episode_id=coalesce(?,episode_id) WHERE seq=?',
                       (status, json_text(error) if error else None, target, row['seq']))
            self.store.log(db, 'command_error' if error else 'command_ack', error or result,
                           episode_id=target, request_id=row['request_id'])
        return True

    def recover_index(self):
        """Resolve only completed filesystem commits and mark interrupted work failed."""
        interrupted = []
        with self.store.connection(write=True) as db:
            for row in db.execute("SELECT * FROM episodes WHERE phase IN ('starting','active','finishing')").fetchall():
                eid = row['id']
                interrupted.append(eid)
                archive = self.store.root / 'saved' / eid / 'episode.json'
                if row['phase'] == 'finishing' and archive.is_file():
                    manifest = json_file(archive)
                    if manifest.get('schema') == IDENTITY and manifest.get('episode_id') == eid:
                        db.execute("UPDATE episodes SET phase='saved',archive=?,step=?,updated_at=? WHERE id=?",
                                   ('saved/' + eid, manifest['transitions'], now(), eid))
                        self.store.log(db, 'episode_phase', {'phase': 'saved', 'reconciled': True}, episode_id=eid)
                        continue
                error = {'code': 'worker_interrupted', 'message': '실험이 중단됐습니다. 새 실험을 시작할 수 있습니다.'}
                db.execute("UPDATE episodes SET phase='failed',error=?,updated_at=? WHERE id=?", (json_text(error), now(), eid))
                self.store.log(db, 'episode_phase', {'phase': 'failed', 'error': error}, episode_id=eid)
            for row in db.execute("SELECT * FROM commands WHERE status='working'").fetchall():
                error = {'code': 'worker_interrupted', 'message': '처리 중인 명령이 중단됐습니다. 다시 실행하지 않습니다.'}
                db.execute("UPDATE commands SET status='failed',error=? WHERE seq=?", (json_text(error), row['seq']))
                self.store.log(db, 'command_error', error, episode_id=row['episode_id'], request_id=row['request_id'])
            db.execute('UPDATE worker_state SET heartbeat=?,episode_id=NULL WHERE singleton=1', (now(),))
        for eid in interrupted:
            if EPISODE_ID.fullmatch(eid):
                staging = self.store.root / 'staging' / eid
                if staging.is_dir() and not staging.is_symlink():
                    shutil.rmtree(staging)

    def work(self, stopping):
        with (self.store.root / 'worker.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.recover_index()
            try:
                while not stopping():
                    if self.next_command():
                        continue
                    if self.runtime is not None and time.monotonic() - self.last_observe >= 20:
                        try:
                            self.runtime.dispatch('observe')
                            self.last_observe = time.monotonic()
                        except Exception:
                            self._discard(phase='failed', error={'code': 'simulator_disconnected'})
                    time.sleep(.2)
            finally:
                try:
                    if self.runtime is not None:
                        self._discard(phase='failed', error={'code': 'worker_stopped'})
                finally:
                    if hasattr(self.parser, 'close'):
                        self.parser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('work', 'status'))
    parser.add_argument('--root', type=Path, default=DEFAULT_ROOT, help='Independent directory under repository output')
    parser.add_argument('--source', choices=('human', 'integration_test'), default='human')
    options = parser.parse_args()
    directory = options.root.resolve()
    if not directory.is_relative_to(ROOT / 'output') or directory == ROOT / 'output':
        parser.error('--root must be inside the repository output mount')
    if options.source != 'human' and (directory.is_relative_to(DEFAULT_ROOT) or DEFAULT_ROOT.is_relative_to(directory)):
        parser.error('integration tests require an isolated --root')
    store = ManualEpisodes(directory)
    if options.command == 'status':
        print(json_text(store.status()))
        return
    stop = False

    def stop_handler(*_):
        nonlocal stop
        stop = True

    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, stop_handler)
    EpisodeWorker(store, operator_source=options.source).work(lambda: stop)


if __name__ == '__main__':
    main()
