"""Compact gallery evidence for the physical state at the last acknowledged transition."""
from functools import lru_cache
import hashlib
import json
import logging
import re
import time

if __package__:
    from .atlas_groups import PAIRED_GROUPS
else:
    from atlas_groups import PAIRED_GROUPS


RUN = re.compile(r'atlas-demo[0-9]{4,}-a[0-9]{2,}')
SHA = re.compile(r'[0-9a-f]{64}')


def compact(value, step):
    if (not isinstance(value, dict) or type(value.get('saved')) is not bool or type(step) is not int
            or type(value.get('step')) is not int or value['step'] != step or step < 0):
        return None
    result = dict(saved=value['saved'], step=step)
    if result['saved']:
        digest = value.get('sha256')
        if not isinstance(digest, str) or not SHA.fullmatch(digest):
            return None
        result['sha256'] = digest
    return result


def read(path):
    return json.loads(path.read_bytes())


def calculate_hash(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        while block := stream.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


@lru_cache(maxsize=512)
def cached_hash(path, identity):
    return calculate_hash(path)


def file_hash(path):
    stat = path.stat()
    identity = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    # Some filesystems coalesce stat timestamps across immediate, same-size writes.
    if time.time_ns() - max(stat.st_mtime_ns, stat.st_ctime_ns) < 2_000_000_000:
        return calculate_hash(path)
    return cached_hash(path, identity)


def held(out, folder, key, run, group, step):
    receipt_path = folder/'checkpoints'/key/'receipt.json'
    slot = receipt_path.with_name(f'slot_{key}.npz')
    receipt = read(receipt_path)
    if (receipt.get('schema') != 'phyrc-held-checkpoint-v1' or receipt.get('key') != key
            or receipt.get('run_id') != run or receipt.get('source_group') != group
            or receipt.get('observation_step') != step or receipt.get('slot_bytes') != slot.stat().st_size
            or receipt.get('slot_path') != '/output/' + slot.relative_to(out).as_posix()
            or receipt.get('slot_sha256') != file_hash(slot)):
        raise ValueError('Physical checkpoint receipt disagrees with the terminal slot')
    return receipt, slot


def archive_record(out, row):
    """Positive historical fresh records require the held file and an independent capture boundary."""
    run, step = row.get('run_id'), row.get('step')
    if (not isinstance(run, str) or not RUN.fullmatch(run) or type(step) is not int or step < 0
            or row.get('status') != 'closed'):
        return None
    declared = compact(row.get('terminal_slot'), step)
    if row.get('start_mode') == 'checkpoint' or row.get('branch_round'):
        folder = out/'atlas-continuations'/run
        manifest = folder/'terminal-slot.json'
        if not manifest.is_file():
            return declared  # Includes the supervisor's one-time audit of pre-capture branches.
        info = read(manifest)
        if (info.get('schema') != 'phyrc-atlas-terminal-slot-v1' or info.get('run_id') != run
                or info.get('physically_verified_end') is not False):
            raise ValueError('Invalid terminal manifest identity')
        record = compact(info, step)
        if record is None or (declared and record != declared):
            raise ValueError('Terminal manifest disagrees with closed run')
        if record['saved']:
            receipt, slot = held(out, folder/'rollout', f'terminal-{step:06d}', run, info['source_group'], step)
            if (record['sha256'] != receipt['slot_sha256'] or info.get('slot_path') != slot.relative_to(out).as_posix()
                    or info.get('receipt_sha256') != file_hash(slot.parent/'receipt.json')
                    or info.get('simulation_time_s') != receipt.get('simulation_time_s')
                    or info.get('frame_sha256') != file_hash(folder/'frames'/f'{step:06d}.jpg')):
                raise ValueError('Terminal manifest disagrees with the captured slot or final frame')
        return record
    folder = out/'collections'/run
    key = f'finish-{step:06d}'
    if not (folder/'checkpoints'/key/'receipt.json').is_file():
        return declared
    qc = read(folder/'validation.json')
    meta = read(folder/'run_metadata.json')
    if (qc.get('quality_passed') is not True or qc.get('total_transitions') != step
            or qc.get('validated_transitions') != step or meta.get('source_group') != run):
        return declared
    receipt, _ = held(out, folder, key, run, run, step)
    trace = out/'operator-traces'/run/'replay-checkpoints.json'
    if trace.is_file():
        second = (read(trace).get('requests', {}).get('finish') or {}).get('receipt')
        if second is not None and second != receipt:
            raise ValueError('Operator and capture finish receipts disagree')
    return dict(saved=True, step=step, sha256=receipt['slot_sha256'])


def audit_historical_finishes(out, campaign):
    updated = 0
    for row in campaign.get('completed', []):
        if (row.get('group_id') == 'G3' or row.get('start_mode') == 'checkpoint' or row.get('branch_round')
                or row.get('qc') is not True or row.get('status') != 'closed' or 'terminal_slot' in row):
            continue
        try:
            slot = archive_record(out, row)
        except (OSError, KeyError, TypeError, ValueError) as error:
            logging.getLogger(__name__).warning('Cannot verify historical terminal slot %s: %s', row.get('run_id'), error)
            continue
        if slot and slot['saved']:
            row['terminal_slot'] = slot
            updated += 1
    return updated


def promoted(row):
    if row.get('group_id') not in PAIRED_GROUPS or not row.get('branch_round') or row.get('status') != 'closed':
        return None
    return (row.get('end_source_promoted') is True or
            row.get('verified_end_source') == f"atlas-continuations/{row.get('run_id')}/end-source.json")


def merge_fields(record, entry):
    previous, current = record.get('terminal_slot'), entry.get('terminal_slot')
    if current is not None:
        if previous and previous.get('saved') and previous != current:
            raise ValueError('Conflicting immutable terminal slot')
        record['terminal_slot'] = current
    if 'end_source_promoted' in entry:
        record['end_source_promoted'] = bool(record.get('end_source_promoted') or entry['end_source_promoted'])
