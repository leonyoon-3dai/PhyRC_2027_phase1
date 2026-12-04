"""Package and restore one finalized Atlas native continuation capture."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import zipfile

from participant.ops import atlas_visual_feedback
from participant.ops.atlas_evidence_hash import sha256

SCHEMA = 'phyrc-atlas-priority-capture-v1'
MANIFEST = 'priority-capture-manifest.json'
RUN = re.compile(r'atlas-demo[0-9]{4,}-a[0-9]{2,}')
SHA = re.compile(r'[0-9a-f]{64}')
MODE = 0o600
CHUNK = 4 * 1024 * 1024
JSON_LIMIT = 32 * 1024 * 1024
REQUIRED = ('report.json', 'actions.json', 'state.json', 'terminal-slot.json',
            'rollout/capture.json', 'rollout/validation.json', 'rollout/run_metadata.json',
            'rollout/policy.hdf5', 'rollout/audit.hdf5')
HDF5 = ('policy.hdf5', 'audit.hdf5')


def _run_folder(run):
    if not isinstance(run, str) or not RUN.fullmatch(run):
        raise ValueError('Invalid Atlas run ID')
    return f'output/atlas-continuations/{run}'


def _digest(value):
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise ValueError('Invalid SHA-256 in capture evidence')
    return value


@contextmanager
def _open_regular(path):
    if path.resolve() != path or not path.is_file():
        raise ValueError(f'Expected a canonical regular file: {path}')
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ValueError(f'Expected a regular file: {path}')
        yield stream
        after = os.fstat(stream.fileno())
        if ((before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                != (after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
            raise ValueError(f'Capture file changed while being read: {path}')


def _object(data):
    if len(data) > JSON_LIMIT:
        raise ValueError('Capture metadata exceeds the supported size')
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError('Expected a JSON object in capture metadata')
    return value


def _read_json(path):
    with _open_regular(path) as stream:
        return _object(stream.read(JSON_LIMIT + 1))


def _capture_boundary(run, read):
    folder = _run_folder(run)
    report = read(f'{folder}/report.json')
    state = read(f'{folder}/state.json')
    terminal = read(f'{folder}/terminal-slot.json')
    capture = read(f'{folder}/rollout/capture.json')
    validation = read(f'{folder}/rollout/validation.json')
    metadata = read(f'{folder}/rollout/run_metadata.json')
    step = report.get('acknowledged_steps')
    terminal_summary = {key: terminal.get(key) for key in ('saved', 'sha256', 'step')}
    if (report.get('schema') != 'phyrc-atlas-paired-branch-v1'
            or report.get('run_id') != run or report.get('activity') != 'closed'
            or report.get('capture_qc') is not True or not report.get('finished_utc')
            or type(step) is not int or not 0 < step <= 999999
            or state.get('run_id') != run or state.get('activity') != 'closed'
            or state.get('qc') is not True or state.get('step') != step
            or state.get('ended_at') != report['finished_utc']
            or state.get('terminal_slot') != terminal_summary
            or report.get('terminal_slot') != terminal_summary
            or terminal.get('schema') != 'phyrc-atlas-terminal-slot-v1'
            or terminal.get('run_id') != run or terminal.get('saved') is not True
            or terminal.get('step') != step or not report.get('source_group')
            or terminal.get('source_group') != report['source_group']
            or metadata.get('schema') != 'participant-collection-run-v1'
            or metadata.get('source_group') != report['source_group']
            or capture.get('schema') != 'participant-live-capture-v2'
            or capture.get('complete') is not True or capture.get('steps') != step
            or validation.get('schema') != 'phyrc-capture-validation-v1'
            or validation.get('quality_passed') is not True
            or validation.get('total_transitions') != step
            or validation.get('validated_transitions') != step
            or not isinstance(capture.get('files'), dict)
            or not isinstance(validation.get('sha256'), dict)):
        raise ValueError(f'Expected a closed, QC-passed native capture with matching terminal evidence: {run}')
    expected = {f'{folder}/actions.json': _digest(report.get('actions_sha256'))}
    for name in HDF5:
        digest = _digest(capture['files'].get(name))
        if validation['sha256'].get(name) != digest:
            raise ValueError(f'Capture and validation hashes differ: {name}')
        expected[f'{folder}/rollout/{name}'] = digest
    return step, report, terminal, expected


def _checkpoint_files(folder, key, step, slot, receipt, frame):
    checkpoint = f'{folder}/rollout/checkpoints/{key}-{step:06d}'
    return {
        f'{checkpoint}/slot_{key}-{step:06d}.npz': _digest(slot),
        f'{checkpoint}/receipt.json': _digest(receipt),
        f'{folder}/frames/{step:06d}.jpg': _digest(frame),
    }


def _checkpoint_digests(folder, report, terminal):
    result = _checkpoint_files(folder, 'terminal', terminal['step'], terminal['sha256'],
                               terminal['receipt_sha256'], terminal['frame_sha256'])
    periodic = report.get('review_slots', [])
    if not isinstance(periodic, list):
        raise ValueError('Invalid periodic checkpoint inventory')
    reconstructed = report.get('reconstructed_lower_slot')
    for slot in ([reconstructed] if reconstructed else []) + periodic:
        step = slot['step']
        if type(step) is not int or not 0 < step <= terminal['step']:
            raise ValueError('Invalid periodic checkpoint step')
        for name, digest in _checkpoint_files(
                folder, 'review', step, slot['slot_sha256'], slot['receipt_sha256'], slot['frame_sha256']).items():
            if name in result and result[name] != digest:
                raise ValueError(f'Conflicting checkpoint evidence: {name}')
            result[name] = digest
    return result


def _stop_files(run, folder, report, read, available):
    feedback = report.get('operator_plan_feedback')
    if not feedback:
        return {}
    identifier = _digest(feedback['id'])
    directory = f'output/{atlas_visual_feedback.BASE.as_posix()}/{identifier}'
    record = f'{directory}/record.json'
    if not available(record):
        return {}
    row = read(record)
    if (row.get('schema') != atlas_visual_feedback.SCHEMA or row.get('id') != identifier
            or row.get('run_id') != run or row.get('source_run_id') != run
            or row.get('phase') not in ('prefix', 'suffix')
            or row.get('step') != feedback['step'] or row.get('frame_sha256') != feedback['frame_sha256']
            or row.get('observation') != feedback['observation'] or row.get('side') != feedback['side']):
        raise ValueError(f'Archived stop note differs from the finalized report: {run}')
    images = row['images']
    if 'reference' not in images or set(images) - {'before', 'reference', 'after'}:
        raise ValueError('Invalid archived stop note images')
    result = {record: None}
    frame_directory = 'prefix-frames' if row['phase'] == 'prefix' else 'frames'
    for role, image in images.items():
        step = image['step']
        if type(step) is not int or not 0 <= step <= report['acknowledged_steps']:
            raise ValueError('Invalid archived stop note frame step')
        name = f'{role}.jpg'
        frame = f'{folder}/{frame_directory}/{step:06d}.jpg'
        if (image['file'] != name or f"output/{image['source']}" != frame
                or role == 'reference' and (step != row['step'] or image['sha256'] != row['frame_sha256'])):
            raise ValueError('Archived stop note frame does not match recorded source')
        digest = _digest(image['sha256'])
        result[f'{directory}/{name}'] = digest
        if available(frame):
            result[frame] = digest
    return result


def capture_inventory(root, run):
    """Return canonical, finalized capture members and their claimed hashes."""
    from participant.collection.checkpoint import verify_checkpoint
    from scripts.atlas_backup import periodic_review_members, terminal_members

    root = Path(root).resolve()
    folder = _run_folder(run)

    def read(name):
        return _read_json(root / name)

    def exists(name):
        path = root / name
        return path.exists() or path.is_symlink()

    step, report, terminal, expected = _capture_boundary(run, read)
    native = terminal_members(root, run, terminal)
    verify_checkpoint(root / 'output' / terminal['slot_path'], source_group=report['source_group'])
    native.update(periodic_review_members(root, f'{folder}/report.json', report))
    if native != _checkpoint_digests(folder, report, terminal):
        raise ValueError(f'Native checkpoint inventory differs from the finalized report: {run}')
    note = _stop_files(run, folder, report, read, exists)
    for name, digest in note.items():
        if name.endswith('/record.json'):
            atlas_visual_feedback.validate_record((root / name).parent)
        if name in native and native[name] != digest:
            raise ValueError(f'Archived stop note differs from checkpoint evidence: {name}')
    members = {f'{folder}/{name}': None for name in REQUIRED}
    members.update(expected)
    members.update(native)
    members.update(note)
    for name in members:
        path = root / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f'Expected a canonical regular capture member: {name}')
    return step, members


def _copy(source, destination=None):
    checksum = hashlib.sha256()
    size = 0
    while data := source.read(CHUNK):
        checksum.update(data)
        size += len(data)
        if destination is not None:
            destination.write(data)
    return {'sha256': checksum.hexdigest(), 'bytes': size, 'mode': MODE}


def _zip_info(name):
    info = zipfile.ZipInfo(name)
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | MODE) << 16
    return info


def _result(archive, digest, manifest):
    return {'run': manifest['run_id'], 'step': manifest['step'], 'archive': str(archive),
            'archive_sha256': digest, 'archive_bytes': archive.stat().st_size, 'files': len(manifest['files'])}


def pack_archive(root, run, archive):
    root, archive = Path(root).resolve(), Path(archive).absolute()
    if archive.resolve() != archive or archive.exists():
        raise ValueError(f'Archive must be a new canonical path: {archive}')
    step, members = capture_inventory(root, run)
    manifest = {'schema': SCHEMA, 'run_id': run, 'step': step, 'files': {}}
    with tempfile.TemporaryDirectory(prefix='.priority-capture-', dir=archive.parent) as temporary:
        draft = Path(temporary) / 'archive.zip'
        with draft.open('xb') as stream:
            os.fchmod(stream.fileno(), MODE)
            with zipfile.ZipFile(stream, 'w') as package:
                for name, expected in sorted(members.items()):
                    with _open_regular(root / name) as source, package.open(
                            _zip_info(name), 'w', force_zip64=True) as target:
                        metadata = _copy(source, target)
                    if expected is not None and metadata['sha256'] != expected:
                        raise ValueError(f'Capture member differs from its recorded hash: {name}')
                    manifest['files'][name] = metadata
                package.writestr(_zip_info(MANIFEST), json.dumps(manifest, sort_keys=True) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        with zipfile.ZipFile(draft) as package:
            _read_manifest(package)
        digest = sha256(draft)
        os.link(draft, archive)
    return _result(archive, digest, manifest)


def _read_manifest(package):
    entries = package.infolist()
    names = {entry.filename for entry in entries}
    for entry in entries:
        parts = entry.orig_filename.split('/')
        if (entry.orig_filename != entry.filename or entry.flag_bits & 1
                or stat.S_IFMT(entry.external_attr >> 16) != stat.S_IFREG
                or not all(re.fullmatch(r'[a-zA-Z0-9_.-]+', part) and part not in ('.', '..') for part in parts)):
            raise ValueError(f'Unsafe archive member: {entry.orig_filename!r}')
    if len(names) != len(entries) or MANIFEST not in names:
        raise ValueError('Missing capture manifest or duplicate ZIP member')

    def read(name):
        if package.getinfo(name).file_size > JSON_LIMIT:
            raise ValueError(f'Capture metadata exceeds the supported size: {name}')
        return _object(package.read(name))

    manifest = read(MANIFEST)
    if manifest.get('schema') != SCHEMA or not isinstance(manifest.get('files'), dict):
        raise ValueError('Unsupported capture archive manifest')
    files = manifest['files']
    if names != {MANIFEST, *files}:
        raise ValueError('ZIP members differ from the capture manifest')
    run = manifest['run_id']
    folder = _run_folder(run)
    step, report, terminal, expected = _capture_boundary(run, read)
    if type(manifest.get('step')) is not int or manifest['step'] != step:
        raise ValueError('Capture manifest step differs from the finalized report')
    expected.update(_checkpoint_digests(folder, report, terminal))
    for name, digest in _stop_files(run, folder, report, read, files.__contains__).items():
        if name in expected and expected[name] != digest:
            raise ValueError(f'Archived stop note differs from checkpoint evidence: {name}')
        expected[name] = digest
    if set(files) != {f'{folder}/{name}' for name in REQUIRED} | set(expected):
        raise ValueError('Capture archive contains missing or unexpected evidence')
    for name, member in files.items():
        if (not isinstance(member, dict) or set(member) != {'sha256', 'bytes', 'mode'}
                or type(member['bytes']) is not int or member['bytes'] != package.getinfo(name).file_size
                or member['mode'] != MODE
                or expected.get(name) is not None and expected[name] != member['sha256']):
            raise ValueError(f'Invalid capture member inventory: {name}')
        _digest(member['sha256'])
    return manifest


def _verify_or_extract(archive, archive_sha256, directory=None):
    archive = Path(archive).absolute()
    with _open_regular(archive) as stream:
        digest = _copy(stream)['sha256']
        if archive_sha256 is not None and _digest(archive_sha256) != digest:
            raise ValueError('Capture ZIP differs from the expected SHA-256')
        stream.seek(0)
        with zipfile.ZipFile(stream) as package:
            manifest = _read_manifest(package)
            for name, expected in manifest['files'].items():
                with package.open(name) as source:
                    if directory is None:
                        actual = _copy(source)
                    else:
                        target = directory / name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with target.open('xb') as destination:
                            os.fchmod(destination.fileno(), MODE)
                            actual = _copy(source, destination)
                if actual != expected:
                    raise ValueError(f'Archive member differs from the capture manifest: {name}')
            if directory is not None:
                (directory / MANIFEST).write_bytes(package.read(MANIFEST))
                (directory / MANIFEST).chmod(MODE)
    return _result(archive, digest, manifest)


def verify_archive(archive, archive_sha256=None):
    return _verify_or_extract(archive, archive_sha256)


def _empty_destination(destination):
    if (destination.resolve() != destination or destination.is_symlink()
            or destination.exists() and (not destination.is_dir() or any(destination.iterdir()))):
        raise ValueError(f'Expected an empty or new canonical restore directory: {destination}')


def extract_archive(archive, destination, archive_sha256=None):
    destination = Path(destination).absolute()
    _empty_destination(destination)
    with tempfile.TemporaryDirectory(prefix='.priority-restore-', dir=destination.parent) as temporary:
        stage = Path(temporary) / 'capture'
        stage.mkdir(mode=0o700)
        result = _verify_or_extract(archive, archive_sha256, stage)
        _empty_destination(destination)
        os.replace(stage, destination)
    return dict(result, destination=str(destination))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    pack = commands.add_parser('pack')
    pack.add_argument('--root', type=Path, required=True)
    pack.add_argument('--run', required=True)
    verify = commands.add_parser('verify')
    extract = commands.add_parser('extract')
    extract.add_argument('--destination', type=Path, required=True)
    for command in (pack, verify, extract):
        command.add_argument('--archive', type=Path, required=True)
    for command in (verify, extract):
        command.add_argument('--archive-sha256')
    args = parser.parse_args()
    try:
        if args.command == 'pack':
            result = pack_archive(args.root, args.run, args.archive)
        elif args.command == 'verify':
            result = verify_archive(args.archive, args.archive_sha256)
        else:
            result = extract_archive(args.archive, args.destination, args.archive_sha256)
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as error:
        parser.exit(1, f'{error}\n')
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
