"""Check staged Atlas recovery data and prepare an isolated native reset."""

import argparse
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile

from participant.collection.checkpoint import SOURCE_FILES
from participant.ops.atlas_handoff_source import check_checkout, install, sha256, source_path


MANIFEST = 'handoff-manifest.json'
SCHEMA = 'phyrc-atlas-priority-handoff-v1'
DIGEST = re.compile(r'[0-9a-f]{64}')
COMMIT = re.compile(r'[0-9a-f]{40}')
SIMULATOR_SOURCE = frozenset('source/' + name for name in SOURCE_FILES if name.startswith('src/'))


def _manifest(directory, expected):
    directory = Path(directory).resolve(strict=True)
    manifest = directory / MANIFEST
    if not DIGEST.fullmatch(expected) or manifest.resolve() != manifest or sha256(manifest) != expected:
        raise ValueError('The extracted priority manifest differs from the verified download')
    value = json.loads(manifest.read_bytes())
    if value.get('schema') != SCHEMA or not isinstance(value.get('files'), dict):
        raise ValueError('Unexpected Atlas priority manifest')
    return directory, value


def _member(directory, name, row):
    parts = PurePosixPath(name)
    if (parts.is_absolute() or str(parts) != name or '..' in parts.parts or not parts.parts
            or parts.parts[0] not in ('output', 'source')):
        raise ValueError(f'Unexpected priority member path: {name}')
    path = directory / parts
    mode = row.get('mode')
    if (path.resolve() != path or not path.is_file()
            or type(row.get('bytes')) is not int or path.stat().st_size != row['bytes']
            or type(mode) is not int or not 0 <= mode <= 0o777
            or sha256(path) != row.get('sha256')):
        raise ValueError(f'Extracted priority member differs: {name}')
    return path


def install_source(directory, expected, checkout, *, check_only=False):
    directory, manifest = _manifest(directory, expected)
    checkout = Path(checkout).resolve(strict=True)
    commit = manifest.get('code_commit', '')
    if not COMMIT.fullmatch(commit):
        raise ValueError('The priority manifest does not pin its base checkout')
    if (checkout / 'output/atlas/campaign.json').exists():
        raise ValueError('Use a separate clean checkout for priority recovery')
    check_checkout(checkout, commit)
    safe = []
    for name, row in sorted(manifest['files'].items()):
        if not name.startswith('source/'):
            continue
        relative = PurePosixPath(name).relative_to('source') if name in SIMULATOR_SOURCE else source_path(name)
        src = _member(directory, name, row)
        target = checkout / relative
        if target.resolve() != target or target.exists() and not target.is_file():
            raise ValueError(f'Unsafe source destination: {relative}')
        if not target.exists() or sha256(target) != row['sha256'] or target.stat().st_mode & 0o777 != row['mode']:
            safe.append((src, target, relative, row['mode']))
    if not check_only:
        with tempfile.TemporaryDirectory(prefix='atlas-priority-source-') as directory:
            saved = Path(directory)
            previous = {}
            for _, target, relative, _ in safe:
                if target.exists():
                    old = saved / relative
                    old.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, old)
                    previous[target] = old
            check_checkout(checkout, commit)
            installed = []
            try:
                for src, target, _, mode in safe:
                    install(src, target)
                    installed.append(target)
                    target.chmod(mode)
            except BaseException:
                for target in reversed(installed):
                    if target in previous:
                        install(previous[target], target)
                    else:
                        target.unlink()
                raise
    return {'code_commit': commit, 'changed_files': len(safe), 'applied': not check_only}


def _lane_slot(directory, manifest, side):
    lanes = manifest['lanes']
    row = lanes[side] if isinstance(lanes, dict) else next(item for item in lanes if item['lane'] == side)
    slot_name = row['checkpoint']
    receipt_name = row['receipt']
    if receipt_name != str(PurePosixPath(slot_name).parent / 'receipt.json'):
        raise ValueError('The priority receipt does not accompany the named checkpoint')
    slot = _member(directory, slot_name, manifest['files'][slot_name])
    receipt = _member(directory, receipt_name, manifest['files'][receipt_name])
    return row, slot, receipt


def probe(directory, expected, side):
    from participant.collection.atlas_skills import closed_grips
    from participant.collection.checkpoint import verify_checkpoint
    from participant.ops import atlas_restore_practice as practice
    from participant.ops.atlas_clean_server import have_service

    import numpy as np

    directory, manifest = _manifest(directory, expected)
    if have_service() or (practice.OUT / 'atlas/campaign.json').exists():
        raise ValueError('Use a separate checkout on a clean host for the isolated native reset')
    row, slot, receipt = _lane_slot(directory, manifest, side)
    verified = verify_checkpoint(slot, source_group=row['source_group'])
    if verified['observation_step'] != row['step']:
        raise ValueError('The priority lane step differs from its native slot receipt')

    def native_state(path):
        with np.load(path, allow_pickle=False) as raw:
            grips = [bool(raw[f'r{i}_ctl'][-1]) for i in range(2)]
            memberships = [raw.get(f'r{i}_grab_idx', np.empty(0, dtype=np.int64)) for i in range(2)]
            ids = [raw[f'r{i}_grab_ci'].item() for i in range(2)]
        return grips, memberships, ids

    expected_grips, original, garment = native_state(slot)
    room = practice.resources()
    if not practice.has_headroom(room):
        raise RuntimeError('The clean host does not have room for an isolated Isaac reset')
    base = practice.OUT / 'atlas-priority-probes'
    base.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=f'{side}-', dir=base))
    input_dir = folder / 'input'
    input_dir.mkdir(mode=0o750)
    runtime_slot = input_dir / slot.name
    shutil.copy2(slot, runtime_slot)
    shutil.copy2(receipt, input_dir / 'receipt.json')
    verify_checkpoint(runtime_slot, source_group=row['source_group'])
    practice.prepare(room['uuid'], lane_name=f'atlas-priority-{side}')
    label = 'reset'
    with practice.simulation(
        folder, label, row['source_group'], 1,
        ('--initial-slot', practice.out_path(runtime_slot)), guided=True, terminal=True,
        prompt='Inspect the restored Atlas priority checkpoint at zero transitions.',
    ) as (sim, observation):
        if sim.observation_step != 0 or closed_grips(observation) != expected_grips:
            raise ValueError('The native reset did not preserve the saved jaw commands')
        practice.panel(folder, 'restored.jpg', observation, 0)
    terminal = folder / 'rollout/checkpoints/terminal-000000/slot_terminal-000000.npz'
    terminal_receipt = verify_checkpoint(terminal, source_group=row['source_group'])
    if terminal_receipt['observation_step'] != 0:
        raise ValueError('The isolated terminal receipt records a physics transition')
    actual_grips, restored, actual_garment = native_state(terminal)
    if (actual_grips != expected_grips or actual_garment != garment
            or not all(np.array_equal(before, after) for before, after in zip(original, restored, strict=True))):
        raise ValueError('The native reset changed the saved garment hold')
    result = {'lane': side, 'source_run': row['run_id'], 'source_step': row['step'],
              'probe_transitions': 0, 'gripper_commands_closed': actual_grips,
              'native_latch_counts': list(map(len, restored)), 'restored_frame': str(folder / 'restored.jpg')}
    practice.write(folder / 'probe.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    source = commands.add_parser('source')
    source.add_argument('--checkout', type=Path, required=True)
    source.add_argument('--check', action='store_true')
    reset = commands.add_parser('probe')
    reset.add_argument('--lane', choices=('left', 'right'), required=True)
    for command in (source, reset):
        command.add_argument('--bundle-dir', type=Path, required=True)
        command.add_argument('--manifest-sha256', required=True)
    args = parser.parse_args()
    if args.command == 'source':
        result = install_source(args.bundle_dir, args.manifest_sha256, args.checkout, check_only=args.check)
    else:
        result = probe(args.bundle_dir, args.manifest_sha256, args.lane)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == '__main__':
    main()
