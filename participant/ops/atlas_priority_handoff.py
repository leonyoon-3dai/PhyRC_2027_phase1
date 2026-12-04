"""Pack two settled Atlas checkpoints for private, staged handoff."""

import argparse
import ast
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[2]
SCHEMA = 'phyrc-atlas-priority-handoff-v1'
MODE = 'live_preparation'
MANIFEST_NAME = 'handoff-manifest.json'
CAMPAIGN_NAME = 'handoff/campaign.json'
SIDES = ('left', 'right')
RUN_ID = re.compile(r'atlas-demo[0-9]{4,}-a[0-9]{2,}')
SHA = re.compile(r'[0-9a-f]{64}')
REVISION = re.compile(r'[0-9a-f]{40}')
PART = re.compile(r'[A-Za-z0-9_.-]+')
DATA_ROOTS = ('output/atlas-continuations/', 'output/atlas-branches/',
              'output/atlas-practice/', 'output/atlas/visual-feedback/')
DATA_SUFFIXES = {'.json', '.jpg', '.npz', '.hdf5'}
MAX_MEMBER_BYTES = 12 * 1024 * 1024
MAX_BYTES = 96 * 1024 * 1024
MAX_MEMBERS = 700
RECENT_SOURCE_DEPTH = 8


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            _require(key not in result, f'Duplicate JSON key: {key}')
            result[key] = value
        return result

    def invalid(value):
        raise ValueError(f'Nonfinite JSON value: {value}')

    return json.loads(data, object_pairs_hook=unique, parse_constant=invalid)


def _encode(value):
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + '\n').encode()


def _name(name):
    _require(isinstance(name, str), 'Archive member name must be text')
    path = PurePosixPath(name)
    _require(name == path.as_posix() and not path.is_absolute() and bool(path.parts)
             and len(name) <= 512 and all(PART.fullmatch(part) and part not in ('.', '..') for part in path.parts),
             f'Unsafe archive name: {name}')
    return name


def _match(pattern, value, label):
    _require(isinstance(value, str) and pattern.fullmatch(value), f'Invalid {label}: {value}')
    return value


def _data_name(path):
    _require(isinstance(path, str), 'Expected a pinned Atlas artifact path')
    relative = path.removeprefix('/output/').removeprefix('output/')
    name = _name('output/' + relative)
    _require(name.startswith(DATA_ROOTS) and PurePosixPath(name).suffix in DATA_SUFFIXES,
             f'Unexpected Atlas artifact: {name}')
    return name


def _read(root, name):
    path = root / _name(name)
    _require(path.resolve(strict=True) == path, f'Linked Atlas artifact: {name}')
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        before = os.fstat(stream.fileno())
        _require(stat.S_ISREG(before.st_mode) and before.st_size <= MAX_MEMBER_BYTES,
                 f'Expected a bounded regular artifact: {name}')
        data = stream.read(MAX_MEMBER_BYTES + 1)
        after = os.fstat(stream.fileno())
    _require(len(data) == before.st_size == after.st_size
             and (before.st_mtime_ns, before.st_ctime_ns) == (after.st_mtime_ns, after.st_ctime_ns),
             f'Atlas artifact changed during the read: {name}')
    return data, stat.S_IMODE(before.st_mode) & 0o777


def _checkpoint_paths(run, step, kind='review'):
    prefix = f'output/atlas-continuations/{run}'
    key = f'{kind}-{step:06d}'
    directory = f'{prefix}/rollout/checkpoints/{key}'
    return f'{directory}/slot_{key}.npz', f'{directory}/receipt.json', f'{prefix}/frames/{step:06d}.jpg'


def _array(slot, name):
    with slot.open(name) as array:
        prefix = array.read(10)
        _require(prefix.startswith(b'\x93NUMPY\x01\x00') and len(prefix) == 10,
                 'Unexpected native checkpoint array header')
        length = int.from_bytes(prefix[8:], 'little')
        _require(0 < length <= 1024, 'Unbounded native array header')
        try:
            header = ast.literal_eval(array.read(length).decode('ascii'))
        except (SyntaxError, UnicodeError) as error:
            raise ValueError('Invalid native array header') from error
        shape = header.get('shape') if isinstance(header, dict) else None
        _require(isinstance(shape, tuple) and len(shape) == 1
                 and type(shape[0]) is int and 0 <= shape[0] <= 4096, 'Invalid native array shape')
        return header['descr'], shape[0], array.read(32769)


def _native_grips(checkpoint):
    """Read the shapes of the checkpoint's native index arrays without loading the scene."""
    counts = []
    commands = []
    with zipfile.ZipFile(io.BytesIO(checkpoint)) as slot:
        entries = slot.namelist()
        _require(len(entries) == len(set(entries)), 'Duplicate native checkpoint array')
        for robot in range(2):
            name = f'r{robot}_grab_idx.npy'
            if name in entries:
                dtype, count, data = _array(slot, name)
                _require(dtype == '<i8' and len(data) == count * 8, 'Invalid native latch index array')
            else:
                count = 0
            counts.append(count)
            dtype, size, data = _array(slot, f'r{robot}_ctl.npy')
            _require(dtype == '<f8' and size > 0 and len(data) == size * 8, 'Invalid native controller array')
            command = struct.unpack('<d', data[-8:])[0]
            _require(command in (0.0, 1.0), 'Invalid native grip command')
            commands.append(bool(command))
    return counts, commands


class _Files:
    def __init__(self, root):
        self.root = root
        self.data = {}
        self.files = {}
        self.deferred = {}
        self.total = 0

    def put(self, name, data, mode):
        _name(name)
        _require(name not in self.files and len(self.files) < MAX_MEMBERS
                 and len(data) <= MAX_MEMBER_BYTES and self.total + len(data) <= MAX_BYTES,
                 f'Priority handoff size or membership limit exceeded: {name}')
        self.data[name] = data
        self.files[name] = {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data), 'mode': mode}
        self.total += len(data)
        if name in self.deferred:
            _require(self.deferred.pop(name) == self.files[name]['sha256'], f'Conflicting pinned hash: {name}')

    def copy(self, name, digest=None, *, source=None):
        if name not in self.files:
            self.put(name, *_read(self.root, source or name))
        if digest is not None:
            _require(self.files[name]['sha256'] == _match(SHA, digest, 'artifact SHA-256'),
                     f'Atlas evidence differs: {name}')
        return self.data[name]

    def document(self, name, data):
        self.put(name, _encode(data), 0o640)

    def pinned(self, path, digest, *, defer=False):
        name = _data_name(path)
        digest = _match(SHA, digest, 'pinned evidence SHA-256')
        if name in self.files:
            self.copy(name, digest)
        elif defer or name.endswith('.hdf5'):
            _require(self.deferred.setdefault(name, digest) == digest, f'Conflicting pinned hash: {name}')
        else:
            self.copy(name, digest)
        return name


def _source_checkpoint(files, record):
    slot = files.pinned(record['slot_path'], record['slot_sha256'])
    files.pinned(str(PurePosixPath(slot).with_name('receipt.json')), record['slot_receipt_sha256'])


def _source_terminal(files, source):
    path = files.pinned(source['terminal_record'], source['terminal_record_sha256'])
    terminal = _json(files.data[path])
    if terminal.get('saved') is True:
        _source_checkpoint(files, {'slot_path': terminal['slot_path'], 'slot_sha256': terminal['sha256'],
                                   'slot_receipt_sha256': terminal['receipt_sha256']})
        run = _match(RUN_ID, terminal['run_id'], 'terminal run')
        step = terminal['step']
        _require(type(step) is int and step >= 0, 'Invalid saved terminal step')
        files.pinned(f'output/atlas-continuations/{run}/frames/{step:06d}.jpg', terminal['frame_sha256'])


def _source_reconstruction(files, name, proof):
    folder = str(PurePosixPath(name).parent)
    files.pinned(f'{folder}/recipe.json', proof['recipe_sha256'])
    for mode in ('replay', 'cold'):
        qc = proof[f'{mode}_qc']
        for filename, digest in (
            ('validation.json', qc['validation_sha256']),
            ('policy.hdf5', qc['policy_sha256']),
            ('audit.hdf5', qc['audit_sha256']),
            ('capture.json', proof['capture_sha256'][mode]),
            ('run_metadata.json', proof['metadata_sha256'][mode]),
        ):
            files.pinned(f'{folder}/{mode}/{filename}', digest)
    _source_checkpoint(files, proof['cold_checkpoint'])
    for frame, digest in proof['frames_sha256'].items():
        _require(frame in ('replayed.jpg', 'restored.jpg', 'settled.jpg'), f'Unexpected reconstruction frame: {frame}')
        files.pinned(f'{folder}/{frame}', digest)


def _source_chain(files, path, digest, depth=0):
    name = _data_name(path)
    exists = name in files.files
    name = files.pinned(name, digest, defer=depth >= RECENT_SOURCE_DEPTH)
    if name not in files.files or exists:
        return name
    source = _json(files.data[name])
    _require(source.get('schema') == 'phyrc-atlas-branch-source-v1', f'Unexpected Atlas source descriptor: {name}')
    _source_checkpoint(files, source)
    files.pinned(source['source_frame'], source['source_frame_sha256'])
    run = _match(RUN_ID, source['source_run'], 'source run')
    folder = f'output/atlas-continuations/{run}'
    for pin, filename in (
        ('source_report_sha256', 'report.json'), ('source_actions_sha256', 'actions.json'),
        ('source_validation_sha256', 'rollout/validation.json'),
        ('source_policy_sha256', 'rollout/policy.hdf5'), ('source_audit_sha256', 'rollout/audit.hdf5'),
    ):
        if source.get(pin):
            files.pinned(f'{folder}/{filename}', source[pin])
    if source.get('terminal_record_sha256'):
        _source_terminal(files, source)
    for field in ('source_operator_stop_note', 'source_operator_visual_selection'):
        if source.get(field):
            note = _match(SHA, source[field], 'visual-feedback identifier')
            prefix = f'output/atlas/visual-feedback/{note}'
            record = files.pinned(f'{prefix}/record.json', source[f'{field}_sha256'])
            for role, image in _json(files.data[record])['images'].items():
                _require(role in ('before', 'reference', 'after') and image['file'] == f'{role}.jpg',
                         f'Unexpected feedback image in {record}')
                files.pinned(f'{prefix}/{role}.jpg', image['sha256'])
    for field in ('source_prior_orbit_restart_stop', 'source_prior_lower_repeat_stop', 'source_prior_orbit_repeat_stop'):
        if proof := source.get(field):
            for member, pin in proof['evidence'].items():
                files.pinned(member, pin)
    if proof := source.get('source_reconstruction'):
        _source_reconstruction(files, name, proof)
    for field in ('parent_source', 'source_reused_start'):
        if source.get(field):
            _source_chain(files, source[field], source[f'{field}_sha256'], depth + 1)
    return name


def _settled_actions(actions, record, *, kind='review'):
    step = record['step']
    _require(isinstance(actions, list) and all(isinstance(item, dict) for item in actions), 'Invalid settled action log')
    finished = [item for item in actions if type(item.get('settled_step')) is int and item['settled_step'] <= step]
    boundary = [item for item in finished if item['settled_step'] == step
                and (kind == 'terminal' or item.get('review_slot') == record)]
    _require(len(boundary) == 1 and boundary[0] == finished[-1],
             f'Action log lacks the exact settled checkpoint at step {step}')
    return finished, boundary[0]


def _terminal_boundary(run, read):
    from participant.ops.atlas_priority_capture import _capture_boundary

    step, report, terminal, pins = _capture_boundary(run, read)
    checkpoint, _, _ = _checkpoint_paths(run, step, 'terminal')
    _require(terminal.get('slot_path') == checkpoint.removeprefix('output/')
             and terminal.get('physically_verified_end') is False
             and terminal.get('simulation_time_s') == report.get('acknowledged_simulation_time_s'),
             f'Closed terminal metadata differs: {run}')
    return report, {'step': step, 'simulation_time_s': terminal['simulation_time_s'],
                    'slot_sha256': terminal['sha256'], 'receipt_sha256': terminal['receipt_sha256'],
                    'frame_sha256': terminal['frame_sha256']}, pins


def _lane(files, side, run, requested_step=None):
    run = _match(RUN_ID, run, f'{side} run ID')
    folder = f'output/atlas-continuations/{run}'
    report = _json(_read(files.root, f'{folder}/report.json')[0])
    _require(report.get('schema') == 'phyrc-atlas-paired-branch-v1' and report.get('physical_started') is True
             and (report.get('branch_lane'), report.get('run_id')) == (side, run), f'Unexpected lane report: {run}')
    slots = report.get('review_slots', [])
    steps = [item['step'] for item in slots]
    _require(all(type(step) is int and step > 0 for step in steps)
             and steps == sorted(set(steps)), f'Invalid ordered settled review checkpoints: {run}')
    terminal = report.get('terminal_slot') or {}
    use_terminal = (report.get('activity') == 'closed' and report.get('capture_qc') is True
                    and terminal.get('saved') is True
                    and (requested_step is None or requested_step == terminal.get('step')))
    kind = 'terminal' if use_terminal else 'review'
    native = {}
    if use_terminal:
        closed, record, pins = _terminal_boundary(run, lambda name: _json(files.copy(name)))
        _require(report == closed, f'Closed campaign report changed during collection: {run}')
        for name, digest in pins.items():
            if name.endswith('.hdf5'):
                local = files.root/name
                info = local.lstat()
                _require(local.resolve(strict=True) == local and stat.S_ISREG(info.st_mode) and info.st_size > 0,
                         f'Closed capture is missing validated recording data: {name}')
            files.pinned(name, digest)
        native = {'terminal_record': f'{folder}/terminal-slot.json'}
        actions = _json(files.data[f'{folder}/actions.json'])
    else:
        step = steps[-1] if requested_step is None and steps else requested_step
        _require(step in steps and step <= report['acknowledged_steps'], f'Unacknowledged review checkpoint: {run}@{step}')
        record = slots[steps.index(step)]
        actions = _json(_read(files.root, f'{folder}/actions.json')[0])
    step = record['step']
    checkpoint, receipt, frame = _checkpoint_paths(run, step, kind)
    files.copy(checkpoint, _match(SHA, record['slot_sha256'], 'checkpoint SHA-256'))
    files.copy(receipt, _match(SHA, record['receipt_sha256'], 'receipt SHA-256'))
    files.copy(frame, _match(SHA, record['frame_sha256'], 'frame SHA-256'))
    receipt_data = _json(files.data[receipt])
    from participant.collection.checkpoint import SOURCE_FILES

    pins = receipt_data['source_files_sha256']
    _require(set(pins) == set(SOURCE_FILES), f'Unrecognized checkpoint source files: {run}@{step}')
    for name, pin in pins.items():
        files.copy('source/' + name, pin, source=name)
    finished, action = _settled_actions(actions, record, kind=kind)
    counts, commands = _native_grips(files.data[checkpoint])
    _require(action.get('native_latch_counts', counts) == counts, f'Native latch evidence differs: {run}@{step}')
    _require((action.get('measured_motion') or {}).get('gripper_commands_closed', commands) == commands,
             f'Native grip command evidence differs: {run}@{step}')
    source_hash = _match(SHA, report['parent_source_sha256'], 'native parent descriptor SHA-256')
    _require(report['source_identity_sha256'] == source_hash, f'Parent source identity differs: {run}')
    source = _source_chain(files, report['parent_source'], source_hash)
    source_data = _json(files.data[source])
    _require(source_data.get('target_run', run) == run
             and source_data.get('branch_lane', side) == side
             and (source_data.get('source_run'), source_data.get('source_step'), source_data.get('slot_sha256'))
             == (report['source_run'], report['source_step'], report['source_slot_sha256']),
             f'Parent source disagrees with lane report: {run}')
    prefix = f'handoff/lanes/{side}'
    report_path, actions_path, plan = f'{prefix}/report.json', f'{prefix}/actions.json', f'{prefix}/plan.json'
    report_fields = ('source_group', 'source_run', 'source_kind', 'source_step', 'source_slot_sha256',
                     'source_guidance_phase', 'method', 'model', 'effort', 'review_model', 'review_effort')
    files.document(report_path, {**{key: report[key] for key in report_fields if key in report},
                                 'schema': 'phyrc-atlas-priority-lane-v1', 'run_id': run, 'lane': side,
                                 'settled_step': step, f'{kind}_slot': record, 'parent_source': source,
                                 'parent_source_sha256': source_hash})
    files.document(actions_path, finished)
    files.document(plan, {'phase': action.get('phase'), 'decision': action.get('decision'),
                          'measured_motion': action.get('measured_motion'), 'launch_authorized': False})
    return {'lane': side, 'run_id': run, 'step': step, 'source_group': report['source_group'],
            'checkpoint': checkpoint, 'checkpoint_kind': kind, 'receipt': receipt, 'frame': frame,
            'native_latch_counts': counts, 'gripper_commands_closed': commands,
            'source': source, 'report': report_path, 'actions': actions_path, 'plan': plan, **native}


def _overlay(files):
    from scripts import atlas_backup

    if files.root == atlas_backup.ROOT:
        names = atlas_backup.source_names()
    else:
        modified = subprocess.check_output(['git', 'diff', '--name-only', '-z', atlas_backup.BASE], cwd=files.root)
        added = subprocess.check_output(['git', 'ls-files', '--others', '--exclude-standard', '-z'], cwd=files.root)
        candidates = sorted(set((modified + added).decode().split('\0')) - {''})
        names = (name for name in candidates if atlas_backup.safe('source/' + name))
    for name in names:
        files.copy('source/' + name, source=name)


def _campaign_summary(lanes, files, starts):
    summary = {'schema': 'phyrc-atlas-priority-campaign-v1', 'mode': MODE, 'launch_authorized': False,
               'lanes': {side: {'run_id': lane['run_id'], 'settled_step': lane['step']}
                         for side, lane in lanes.items()}}
    selected = {}
    for side, lane in lanes.items():
        if lane.get('checkpoint_kind') == 'terminal':
            exact = {'source_run': lane['run_id'], 'source_step': lane['step'],
                     'slot_sha256': files[lane['checkpoint']]['sha256']}
            if starts.get(side) == exact:
                selected[side] = exact
    if selected:
        summary['selected_terminal_starts'] = selected
    return summary


def _collect(root, history_revision, selections):
    files = _Files(root)
    revision = history_revision or _read(root, 'output/atlas-backup/revision')[0].decode().strip()
    _match(REVISION, revision, 'private history revision')
    campaign = _json(_read(root, 'output/atlas/campaign.json')[0])
    selected = {row['lane']: row for row in campaign['lanes']}
    _require(set(selected) == set(SIDES), 'Campaign must identify both lanes')
    lanes = {}
    for side in SIDES:
        run, step = selections.get(side, (selected[side]['run_id'], None))
        lanes[side] = _lane(files, side, run, step)
    commits = {_match(REVISION, _json(files.data[lane['receipt']])['source_commit'], 'checkpoint code commit')
               for lane in lanes.values()}
    _require(len(commits) == 1, 'Lane checkpoint code commits differ')
    try:
        approval = _json(_read(root, 'output/atlas/defer-launch')[0])
    except FileNotFoundError:
        approval = {}
    starts = approval.get('selected_terminal_starts', {})
    _require(isinstance(starts, dict), 'Invalid selected terminal starts')
    files.document(CAMPAIGN_NAME, _campaign_summary(lanes, files.files, starts))
    _overlay(files)
    manifest = {'schema': SCHEMA, 'mode': MODE, 'captured_utc': datetime.now(timezone.utc).isoformat(),
                'history_revision': revision, 'code_commit': commits.pop(), 'lanes': lanes, 'files': files.files,
                'deferred_files': files.deferred}
    return manifest, files


def pack(root, output, *, history_revision=None, selections=None):
    """Publish a complete local ZIP atomically after checking private staged evidence."""
    root = Path(root).resolve()
    output = Path(output).absolute()
    manifest, files = _collect(root, history_revision, selections or {})
    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f'.{output.name}.', dir=output.parent)
    staged = Path(temporary)
    try:
        with os.fdopen(descriptor, 'w+b') as stream:
            with zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
                payload = {**files.data, MANIFEST_NAME: _encode(manifest)}
                for name, data in sorted(payload.items()):
                    info = zipfile.ZipInfo(name)
                    info.create_system = 3
                    mode = manifest['files'].get(name, {}).get('mode', 0o640)
                    info.external_attr = (stat.S_IFREG | mode) << 16
                    archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=3)
            stream.flush()
            os.fsync(stream.fileno())
        verify(staged)
        os.replace(staged, output)
    finally:
        staged.unlink(missing_ok=True)
    return manifest


def _verify_lane(archive, files, side, lane, commit, deferred):
    run = _match(RUN_ID, lane['run_id'], f'{side} run ID')
    step = lane['step']
    _require(type(step) is int and step > 0, f'Invalid lane checkpoint step: {side}')
    kind = lane.get('checkpoint_kind', 'review')
    _require(kind in ('review', 'terminal'), f'Invalid lane checkpoint kind: {side}')
    checkpoint, receipt, frame = _checkpoint_paths(run, step, kind)
    _require((lane['checkpoint'], lane['receipt'], lane['frame']) == (checkpoint, receipt, frame),
             f'Unexpected checkpoint paths: {side}')
    prefix = f'handoff/lanes/{side}'
    _require((lane['report'], lane['actions'], lane['plan'])
             == (f'{prefix}/report.json', f'{prefix}/actions.json', f'{prefix}/plan.json'), f'Unexpected lane metadata: {side}')
    _require(all(lane[field] in files for field in ('checkpoint', 'receipt', 'frame', 'source', 'report', 'actions', 'plan')),
             f'Missing priority lane member: {side}')
    report = _json(archive.read(lane['report']))
    record = report[f'{kind}_slot']
    held = _json(archive.read(receipt))
    key = f'{kind}-{step:06d}'
    _require(report['schema'] == 'phyrc-atlas-priority-lane-v1'
             and lane['lane'] == side and lane['source_group'] == report['source_group']
             and (report['lane'], report['run_id'], report['settled_step'], record['step']) == (side, run, step, step)
             and report['parent_source'] == lane['source']
             and report['parent_source_sha256'] == files[lane['source']]['sha256'],
             f'Lane report identity differs: {side}')
    receipt_run = run if kind == 'terminal' else 'rollout'
    _require(held['schema'] == 'phyrc-held-checkpoint-v1' and held['run_id'] == receipt_run and held['source_commit'] == commit
             and (held['key'], held['hold_id'], held['slot_path']) == (key, key, '/' + checkpoint)
             and (held['source_group'], held['observation_step'], held['episode_tick'])
             == (report['source_group'], step, step * 12)
             and type(record['simulation_time_s']) in (int, float) and math.isfinite(record['simulation_time_s'])
             and held['simulation_time_s'] == held['world_time_s'] == record['simulation_time_s']
             and held['slot_sha256'] == files[checkpoint]['sha256'] == record['slot_sha256']
             and held['slot_bytes'] == files[checkpoint]['bytes']
             and files[receipt]['sha256'] == record['receipt_sha256']
             and files[frame]['sha256'] == record['frame_sha256'],
             f'Native checkpoint receipt differs: {side}')
    from participant.collection.checkpoint import SOURCE_FILES

    _require(set(held['source_files_sha256']) == set(SOURCE_FILES)
             and all(files.get('source/' + name, {}).get('sha256') == pin
                     for name, pin in held['source_files_sha256'].items()), f'Checkpoint source overlay differs: {side}')
    source = _json(archive.read(lane['source']))
    _require(source['schema'] == 'phyrc-atlas-branch-source-v1' and source.get('target_run', run) == run
             and source.get('branch_lane', side) == side and source['source_group'] == lane['source_group']
             and (source['source_run'], source['source_step'], source['slot_sha256'])
             == (report['source_run'], report['source_step'], report['source_slot_sha256']),
             f'Parent source differs: {side}')
    counts, commands = _native_grips(archive.read(checkpoint))
    actions = _json(archive.read(lane['actions']))
    finished, boundary = _settled_actions(actions, record, kind=kind)
    _require(actions == finished and lane['native_latch_counts'] == counts == boundary.get('native_latch_counts', counts)
             and lane['gripper_commands_closed'] == commands
             == (boundary.get('measured_motion') or {}).get('gripper_commands_closed', commands),
             f'Action history or native latches differ: {side}')
    if kind == 'terminal':
        folder = f'output/atlas-continuations/{run}'
        _require(lane.get('terminal_record') == f'{folder}/terminal-slot.json',
                 f'Terminal record path differs: {side}')
        closed, native_record, pins = _terminal_boundary(run, lambda name: _json(archive.read(name)))
        _require(native_record == record and closed['branch_lane'] == side
                 and _data_name(closed['parent_source']) == lane['source']
                 and closed['source_identity_sha256'] == closed['parent_source_sha256'] == files[lane['source']]['sha256']
                 and (closed['source_group'], closed['source_run'], closed['source_step'], closed['source_slot_sha256'])
                 == (report['source_group'], report['source_run'], report['source_step'], report['source_slot_sha256'])
                 and all(files.get(name, {}).get('sha256', deferred.get(name)) == pin for name, pin in pins.items())
                 and _settled_actions(_json(archive.read(f'{folder}/actions.json')), record, kind=kind)[0] == actions,
                 f'Terminal candidate differs from the closed capture proof: {side}')
    else:
        _require('terminal_record' not in lane, f'Review checkpoint carries unexpected terminal metadata: {side}')
    plan = _json(archive.read(lane['plan']))
    _require(plan['launch_authorized'] is False and plan['phase'] == boundary.get('phase')
             and plan['decision'] == boundary.get('decision') and plan['measured_motion'] == boundary.get('measured_motion'),
             f'Settled motion summary differs: {side}')
    return {'run_id': run, 'settled_step': step}


def _verify(archive):
    entries = {}
    total = 0
    for entry in archive.infolist():
        name = _name(entry.orig_filename)
        mode = entry.external_attr >> 16
        _require(name == entry.filename and name not in entries and len(entries) <= MAX_MEMBERS
                 and entry.create_system == 3 and stat.S_ISREG(mode) and not mode & 0o7000
                 and not entry.flag_bits & 1 and entry.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                 and 0 <= entry.file_size <= MAX_MEMBER_BYTES, f'Unexpected ZIP member: {name}')
        entries[name] = entry
        total += entry.file_size
    _require(total <= MAX_BYTES and MANIFEST_NAME in entries, 'Unbounded or missing priority handoff manifest')
    _require(all(str(parent) not in entries for name in entries for parent in PurePosixPath(name).parents),
             'ZIP member conflicts with an enclosing directory')
    manifest_data = archive.read(MANIFEST_NAME)
    manifest = _json(manifest_data)
    _require(manifest['schema'] == SCHEMA and manifest['mode'] == MODE, 'Unexpected priority handoff schema or mode')
    _match(REVISION, manifest['history_revision'], 'private history revision')
    commit = _match(REVISION, manifest['code_commit'], 'checkpoint code commit')
    files = manifest['files']
    _require(set(entries) == {*files, MANIFEST_NAME} and CAMPAIGN_NAME in files,
             'Archive contents differ from the priority handoff manifest')
    for name, row in files.items():
        entry = entries[name]
        _require(name.startswith(('source/', 'handoff/lanes/', *DATA_ROOTS)) or name == CAMPAIGN_NAME,
                 f'Unexpected priority handoff member: {name}')
        _require(type(row['bytes']) is int and row['bytes'] == entry.file_size
                 and type(row['mode']) is int and row['mode'] == (entry.external_attr >> 16) & 0o777,
                 f'ZIP member size or file mode differs: {name}')
        with archive.open(entry) as stream:
            actual = hashlib.file_digest(stream, 'sha256').hexdigest()
        _require(actual == _match(SHA, row['sha256'], 'manifest file SHA-256'), f'ZIP member hash differs: {name}')
    for name, digest in manifest['deferred_files'].items():
        _require(_data_name(name) == name and name not in files, f'Invalid deferred evidence: {name}')
        _match(SHA, digest, 'deferred evidence SHA-256')
    _require(set(manifest['lanes']) == set(SIDES), 'Priority handoff requires both lanes')
    lanes = {side: _verify_lane(archive, files, side, manifest['lanes'][side], commit, manifest['deferred_files'])
             for side in SIDES}
    _require(len({row['run_id'] for row in lanes.values()}) == len(SIDES), 'A run cannot represent both lanes')
    campaign = _json(archive.read(CAMPAIGN_NAME))
    starts = campaign.get('selected_terminal_starts', {})
    _require(isinstance(starts, dict) and campaign == _campaign_summary(manifest['lanes'], files, starts)
             and campaign['lanes'] == lanes, 'Sanitized campaign summary differs')
    return manifest, manifest_data


def verify(archive):
    """Verify every ZIP member and both exact native review receipts."""
    with zipfile.ZipFile(archive) as bundle:
        manifest, _ = _verify(bundle)
        return manifest


def extract(archive, destination):
    """Verify and unpack into a separate, empty directory using one opened ZIP."""
    destination = Path(destination).absolute()
    _require(destination.parent.resolve(strict=True) == destination.parent and not destination.is_symlink(),
             'Extraction requires a canonical destination')
    _require(not destination.exists() or (destination.is_dir() and not any(destination.iterdir())),
             'Extraction destination must be empty')
    staged = Path(tempfile.mkdtemp(prefix='.atlas-priority-', dir=destination.parent))
    try:
        with zipfile.ZipFile(archive) as bundle:
            manifest, manifest_data = _verify(bundle)
            for name in sorted([*manifest['files'], MANIFEST_NAME]):
                path = staged / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(name) as source, path.open('xb') as output:
                    digest = hashlib.sha256()
                    for chunk in iter(lambda: source.read(1024 * 1024), b''):
                        digest.update(chunk)
                        output.write(chunk)
                row = manifest['files'].get(name)
                expected = row['sha256'] if row else hashlib.sha256(manifest_data).hexdigest()
                _require(digest.hexdigest() == expected, f'Archive changed while extracting: {name}')
                path.chmod(row['mode'] if row else 0o640)
        os.replace(staged, destination)
    finally:
        if staged.exists():
            shutil.rmtree(staged)
    return manifest


def _selection(value):
    run, _, step = value.partition('@')
    if not RUN_ID.fullmatch(run) or (step and (not step.isascii() or not step.isdigit() or int(step) <= 0)):
        raise argparse.ArgumentTypeError('Use atlas-demoNNNN-aNN or atlas-demoNNNN-aNN@STEP')
    return run, int(step) if step else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    packaging = commands.add_parser('pack')
    packaging.add_argument('--root', type=Path, default=ROOT)
    packaging.add_argument('--output', type=Path, required=True)
    packaging.add_argument('--history-revision')
    for side in SIDES:
        packaging.add_argument(f'--{side}', type=_selection, metavar='RUN[@STEP]')
    commands.add_parser('verify').add_argument('archive', type=Path)
    unpacking = commands.add_parser('extract')
    unpacking.add_argument('archive', type=Path)
    unpacking.add_argument('destination', type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'pack':
            selections = {side: getattr(args, side) for side in SIDES if getattr(args, side)}
            result = pack(args.root, args.output, history_revision=args.history_revision, selections=selections)
        elif args.command == 'verify':
            result = verify(args.archive)
        else:
            result = extract(args.archive, args.destination)
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as error:
        parser.exit(1, f'{error}\n')
    print(_encode({key: result[key] for key in ('schema', 'mode', 'history_revision', 'code_commit', 'lanes')}).decode(), end='')


if __name__ == '__main__':
    main()
