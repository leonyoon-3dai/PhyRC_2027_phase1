"""Rebuild and physically check the historical Pilot 2 left-sleeve waypoint on the practice lane."""
import argparse
import fcntl
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

from huggingface_hub import hf_hub_download

from participant.collection.checkpoint import sha256
from participant.ops import artifacts, atlas_restore_practice as practice
from participant.ops.atlas_continuation import grounded_sides, qualified_parent, slot_wrist_review
from participant.ops.atlas_groups import PILOT2_RUN as RUN

STEP = 698
GATE = 'one_wrist'
RECEIPT = practice.ROOT / 'docs/active/20261125-demo1-18-private-backup.json'
SOURCE = practice.OUT / 'atlas-imports/pilot2-source'
FOLDER = practice.PRACTICE / RUN / f'{GATE}-{STEP:06d}'


def prepare_source(destination):
    receipt = practice.read(RECEIPT)
    item, = [r for r in receipt['runs'] if r['run_id'] == RUN]
    archives = {}
    for kind in ('archive', 'review_frames'):
        artifact = item[kind]
        cached = Path(hf_hub_download(repo_type='dataset', repo_id=receipt['repo_id'],
                                     revision=receipt['revision'], filename=artifact['path']))
        if cached.stat().st_size != artifact['bytes'] or sha256(cached) != artifact['sha256']:
            raise ValueError(f'Pilot 2 {kind} checksum mismatch')
        archives[kind] = cached
    already_extracted = SOURCE.exists()
    if not already_extracted:
        SOURCE.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SOURCE.parent) as tmp:
            extracted = Path(tmp) / 'source'
            subprocess.run([sys.executable, '-m', 'participant.ops.artifacts', 'restore', str(extracted),
                            '--archive', str(archives['archive'])], cwd=practice.ROOT, check=True)
            extracted.rename(SOURCE)
    if sha256(SOURCE / 'SHA256.json') != item['manifest_sha256']:
        raise ValueError('Pilot 2 source manifest differs from its immutable receipt')
    if already_extracted:
        artifacts.verify(SOURCE)
    with tarfile.open(archives['review_frames'], 'r|gz') as archive:
        for member in archive:
            if member.name == f'{STEP:06d}.jpg' and member.isfile():
                with archive.extractfile(member) as src, destination.open('wb') as dst:
                    shutil.copyfileobj(src, dst)
                break
        else:
            raise ValueError('Original Pilot 2 camera frame is missing')
    capture = SOURCE / 'output/collections' / RUN
    trace = SOURCE / 'output/operator-traces' / RUN
    validation = practice.read(capture / 'validation.json')
    if not validation.get('quality_passed') or validation['validated_transitions'] != item['qc']['transitions']:
        raise ValueError('Original capture lacks full transition validation')
    return dict(dataset='phyrc-dressing-pilot-45', demo=2, source_run=RUN, source_step=STEP,
                repo_id=receipt['repo_id'], revision=receipt['revision'], archive_sha256=item['archive']['sha256'],
                frames_sha256=item['review_frames']['sha256'], manifest_sha256=item['manifest_sha256'],
                source_commit=practice.read(trace/'attempt.json')['source_snapshot']['commit'],
                source_frame_sha256=sha256(destination), validated_transitions=validation['validated_transitions'],
                policy_sha256=validation['sha256']['policy.hdf5'])


def conditioned_slot(folder, parent, report):
    proof = parent.get('wrist_restore_proof') or {}
    if (parent['source_kind'] != 'pilot2_historical_replay' or parent['status'] != 'uncertain'
            or not parent.get('finished_utc') or parent['pilot_source'] != report['pilot_source']
            or parent['review']['same_contact'] != 'retained' or parent['review']['after_motion'] != 'retained'
            or proof.get('verdict') != 'retained' or proof.get('left_retained_throughout') is not True
            or 'left_wrist' not in grounded_sides(proof) or proof.get('slot_sha256') != parent['slot_sha256']
            or proof.get('checkpoint_step') != STEP):
        raise ValueError('Historical parent lacks a physically reviewed left sleeve')
    for name in ('source.jpg', 'replayed.jpg', 'restored.jpg', 'moved.jpg', 'settled.jpg'):
        if sha256(FOLDER / name) != proof['frame_sha256'][name] or proof['frame_sha256'][name] != parent['public_frame_sha256'][name]:
            raise ValueError('Historical left sleeve review frame changed')
    report.update(parent_report_sha256=sha256(FOLDER/'report.json'),parent_report=(FOLDER/'report.json').relative_to(practice.OUT).as_posix(),
                  replay_lineage=parent['replay_lineage'])
    return practice.condition_physical_slot(folder,RUN,GATE,parent,report)


def reconstruct(*, derived=False):
    dest = FOLDER / 'stabilized' if derived else FOLDER
    path = dest / 'report.json'
    previous = practice.read(path) if path.is_file() else {}
    if previous.get('status') in practice.FINAL:
        return previous['status']
    room = practice.resources()
    while not practice.has_headroom(room):
        practice.check_window()
        time.sleep(20)
        room = practice.resources()
    dest.mkdir(parents=True, exist_ok=True)
    attempt = previous.get('attempt', 0) + 1
    work = dest if attempt == 1 else dest / f'retry-{attempt:03d}'
    work.mkdir(exist_ok=True)
    report = dict(schema='phyrc-atlas-restore-practice-v1',
                  source_kind='pilot2_stabilized_descendant' if derived else 'pilot2_historical_replay',
                  source_run=RUN, gate=GATE, settled_step=STEP, attempt=attempt, status='running',
                  exact_physics_checkpoint=False, fresh_evaluation=False, evaluation_enabled=False,
                  training_approval='unreviewed', model=practice.DEFAULT_MODEL, effort='ultra',
                  opened_utc=practice.now(), resources_before=room, work_directory=work.relative_to(practice.OUT).as_posix())
    practice.write(path, report)
    try:
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            frame = Path(tmp) / 'source.jpg'
            report['pilot_source'] = prepare_source(frame)
            practice.write(path, report)
            practice.prepare(room['uuid'])
            candidate = conditioned_slot(work, practice.read(FOLDER / 'report.json'), report) if derived else None
            practice.probe_slot(work, RUN, {}, {'gate': GATE, 'settled_step': STEP}, report,
                                source_root=SOURCE, source_frame=frame, candidate=candidate)
        if work != dest:
            for name in report['public_frame_sha256']:
                shutil.copyfile(work / name, dest / name)
        practice.write(path, report)
        report['status'] = practice.review_frames(dest, work, report)
        if 'wrist_restore_proof' not in report:
            report['wrist_restore_proof'] = slot_wrist_review(dest, work, report)
        report['finished_utc'] = practice.now()
        if report['status'] == 'validated' and not qualified_parent(report):
            verdict = report['wrist_restore_proof']['verdict']
            report['status'] = 'lost' if verdict == 'lost' else 'uncertain'
        if not derived and not practice.within_pose_limit(report['original_to_replayed']) and report['status'] == 'validated':
            report.update(status='uncertain', reason='replay_pose_exceeded_original_boundary_limits')
    except practice.Unsettled as exc:
        report.update(status='uncertain', reason=str(exc))
    except Exception as exc:
        report.update(status='error', error=f'{type(exc).__name__}: {exc}')
    report['finished_utc'] = practice.now()
    practice.write(path, report)
    return report['status']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--derive-stabilized', action='store_true', help='Register a separately conditioned descendant of the physical replay')
    args = parser.parse_args()
    practice.PRACTICE.mkdir(parents=True, exist_ok=True)
    with (practice.PRACTICE / 'verify.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        outcome = reconstruct(derived=args.derive_stabilized)
    print(json.dumps(dict(source=RUN, step=STEP, status=outcome)), flush=True)
    sys.exit(1 if outcome == 'error' else 0)
