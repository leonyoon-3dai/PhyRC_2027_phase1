"""Run one unscored right-lane dressing segment from an independently validated slot."""
import argparse
import fcntl
import os
from pathlib import Path
import tempfile
import time

from PIL import Image

from participant.collection.atlas import CAMERAS, GATES
from participant.collection.checkpoint import sha256
from participant.ops import atlas_gate_practice as gates, atlas_restore_practice as practice

CONTINUATIONS = practice.OUT / 'atlas-continuations'
# Each change is checked against the current images by the actor and a separate reviewer.
WRIST_METHODS = {
    'unmask_second_lip': 'The near pad can hide the second sleeve lip even after lifting with the far grip anchored. '
        'Change its view of the aperture: use a small working wrist roll to turn the pad face away from the mouth '
        'while the far side supports the load. Trace both lips of the actual cuff and the same fingertips from two '
        'views before moving that opening beyond the fingertips. Stop if a new safe physical test is unavailable.',
    'opposite_visible_cuff': 'Begin with the opposite anatomical hand if both genuine cuff lips are visible there. '
        'Maintain the supporting side, approach the chosen fingertips from the visible side and check that the '
        'same cuff passes its wrist after settling. If no such aperture is visible, stop.',
}
OTHER_METHODS = {
    'supported_progress': 'Retain the last independently verified relation while testing only the adjacent goal. '
        'Use a short motion with the opposite support steady and verify the contact after relaxing.',
    'oblique_recovery': 'Keep the stronger contact steady, change the free side approach or sightline before the '
        'next physical test, and stop if the same occluded or slipped contact persists.',
}


def target_for(gate):
    return gates.DRESSED if gate == 'both_shoulders' else gates.next_gate(gate)


def method_options(target):
    return WRIST_METHODS if target == 'one_wrist' else OTHER_METHODS


def completed_by_slot():
    by_slot = {}
    for path in sorted(CONTINUATIONS.glob('atlas-demo*-a*/report.json')):
        row = practice.read(path)
        if row.get('finished_utc') and row.get('status') in ('retained', 'lost', 'uncertain', 'budget_exhausted'):
            by_slot.setdefault((row['source_slot_sha256'], row['target']), []).append((path, row))
    return by_slot


def awaiting_next_gate(path, row):
    if row.get('status') != 'retained' or not row.get('capture_qc'):
        return False
    if row.get('target') == gates.DRESSED:
        return True
    # If the earned slot failed restoration, try a different manipulation from the last usable parent.
    for name in ('stabilized-restore-result.json', 'restore-result.json'):
        receipt = path.parent / name
        if receipt.is_file():
            return practice.read(receipt)['status'] == 'validated'
    return True


def select_start():
    """Freeze a verified parent and an unused change. Historical failures consume no new demo IDs."""
    history = completed_by_slot()
    reports = [*practice.PRACTICE.glob('atlas-demo*-a*/*/report.json'),
               *practice.PRACTICE.glob('atlas-demo*-a*/*/stabilized/report.json')]
    ranked = []
    for path in reports:
        data = practice.read(path)
        gate = data.get('gate')
        target = target_for(gate)
        if not target or data.get('status') != 'validated' or not data.get('finished_utc'):
            continue
        prior = history.get((data['slot_sha256'], target), [])
        prior = list(prior)
        for legacy in path.parent.glob('next-*/report.json'):
            legacy_row = practice.read(legacy)
            if legacy_row.get('target') == target:
                prior.append((legacy, legacy_row))
        if any(r.get('status') == 'running' and not r.get('finished_utc') for _,r in prior):
            continue
        if any(awaiting_next_gate(p, r) for p, r in prior):
            continue
        used = {r.get('method', 'supported_progress') for _, r in prior}
        method = next((m for m in method_options(target) if m not in used), None)
        if method:
            ranked.append((-gates.GATE_ORDER.index(gate), len(prior), str(path), method))
    for _, _, name, method in sorted(ranked):
        path = Path(name)
        try:
            gates.source_report(path, terminal_source=True)
        except (KeyError, OSError, ValueError):
            continue
        return path, method
    return None


def prior_evidence(path, source, target):
    history = completed_by_slot().get((source['slot_sha256'], target), [])
    for previous in sorted(path.parent.glob('next-*/report.json')):
        row = practice.read(previous)
        if row.get('finished_utc') and row.get('source_slot_sha256') == source['slot_sha256']:
            history.append((previous, row))
    evidence = []
    for previous, row in history:
        review = row.get('last_review') or {}
        if review.get('evidence'):
            evidence.append(dict(report=previous.relative_to(practice.OUT).as_posix(), sha256=sha256(previous),
                                 verdict=review.get('verdict'), evidence=review['evidence'],
                                 settled_step=review.get('settled_step')))
    return evidence


def review_start(parent, folder, source):
    schema = {'type': 'object', 'additionalProperties': False, 'required': ['verdict', 'views', 'evidence'],
              'properties': {'verdict': {'type': 'string', 'enum': list(practice.VERDICTS)},
                             'views': {'type': 'array', 'items': {'type': 'string', 'enum': list(CAMERAS)}},
                             'evidence': {'type': 'string'}}}
    reference, current = parent.parent / 'restored.jpg', folder / 'frames/000000.jpg'
    if sha256(reference) != source['public_frame_sha256']['restored.jpg']:
        raise ValueError('validated reference frame hash mismatch')
    prompt = ('Compare two five-view camera panels: a validated source and the current reset at local step zero. '
              'Does the current scene still show the same contact? ' + GATES[source['gate']] +
              ' Require two named current views for retained. Use uncertain for occlusion, lost for visible failure. '
              'Describe the actual contact and anatomical landmarks in Korean.')
    with tempfile.TemporaryDirectory(dir=folder) as directory:
        images = []
        for index, jpg in enumerate((reference, current)):
            png = Path(directory) / f'panel-{index}.png'
            with Image.open(jpg) as frame:
                frame.save(png)
            images.append(png)
        actor = practice.make_actor(folder / 'source-reviewer')
        try:
            review = actor.invoke(prompt, images, schema)['decision']
        finally:
            actor.close()
    views = set(review['views'])
    if (review['verdict'] not in practice.VERDICTS or not views <= set(CAMERAS) or
            not review['evidence'].strip()):
        raise ValueError('invalid continuation source review')
    if review['verdict'] == 'retained' and len(views) < 2:
        review['verdict'] = 'uncertain'
    return dict(review, reference_sha256=sha256(reference), current_sha256=sha256(current))


def publish(folder, report):
    outcome = report['status']
    closed = bool(report.get('finished_utc'))
    step = report.get('acknowledged_steps', 0)
    diagnostic = report.get('last_review') or report.get('source_check')
    stage = report['target'] if outcome == 'retained' else None
    if not stage and (report.get('source_check') or {}).get('verdict') == 'retained':
        stage = report['source_gate']
    status = ('error' if outcome == 'error' else 'closed') if closed else outcome
    state = dict(run_id=folder.name, status=status, activity=report.get('activity', 'initializing'),
                 started_at=report.get('opened_utc'), updated_at=practice.now(), step=step,
                 source_run=report['source_run'], source_gate=report['source_gate'],
                 source_checkpoint_step=report['checkpoint_step'], source_slot_sha256=report['source_slot_sha256'],
                 source_report=report['parent_report'], target_gate=report['target'], verified_stage=stage,
                 method=report['method'], diagnostic=diagnostic, latest_verdict=(diagnostic or {}).get('verdict'),
                 actor_calls=report.get('decision_count', 0), physical_started=report.get('physical_started', False),
                 source_transitions=[0, step], qc=bool(step and report.get('capture_qc') is True),
                 fresh_evaluation=False, evaluation_enabled=False,
                 reason=('technical_error' if outcome=='error' else outcome) if closed else None)
    practice.write(folder / 'state.json', state)


def run(folder, parent, method):
    source = gates.source_report(parent, terminal_source=True)
    target = target_for(source['gate'])
    options = method_options(target)
    if method not in options:
        raise ValueError('invalid frozen method for the source gate')
    basis = prior_evidence(parent, source, target)
    correction = options[method]
    if basis:
        correction += '\nPrevious independent public-camera observations; recheck in the present scene:\n' + '\n'.join(
            v['evidence'][:550] for v in basis[-3:])
    relative = parent.relative_to(practice.OUT).as_posix()
    meta = dict(run_id=folder.name, method=method, correction=correction, prior_trials=basis,
                source_report=relative, source_checkpoint_step=source['checkpoint_step'])
    waiting = dict(meta, parent_report=relative, parent_report_sha256=sha256(parent), source_run=source['source_run'],
                   source_gate=source['gate'], source_slot_sha256=source['slot_sha256'],
                   checkpoint_step=source['checkpoint_step'], target=target, status='waiting_resources',
                   activity='waiting_resources', acknowledged_steps=0, fresh_evaluation=False, evaluation_enabled=False)
    os.environ['PHYRC_ATLAS_AUTOMATIC_PRACTICE'] = '1'
    try:
        while True:
            practice.check_window()
            room = practice.resources()
            if practice.has_headroom(room):
                with gates.source_lock(source, target) as available:
                    if available:
                        return gates.execute_trial(parent, source, target, folder, room, metadata=meta,
                                                   on_update=lambda r: publish(folder, r), on_reset=review_start,
                                                   lane='atlas-right')
                    waiting['activity'] = 'waiting_source'
            else:
                waiting['activity'] = 'waiting_resources'
            publish(folder, waiting)
            time.sleep(15)
    except practice.WindowClosed as exc:
        waiting.update(status='stopped_by_window', finished_utc=practice.now(), reason=str(exc), activity='closed')
        gates.write_report(folder, waiting, lambda r: publish(folder, r))
        return 'stopped_by_window'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--parent', type=Path)
    parser.add_argument('--method')
    args = parser.parse_args()
    folder = args.output.resolve()
    if not practice.RUN.fullmatch(args.run_id) or folder != CONTINUATIONS / args.run_id:
        parser.error('output must be the canonical continuation run directory')
    if bool(args.parent) != bool(args.method):
        parser.error('--parent and --method specify one frozen trial together')
    selection = (args.parent.absolute(), args.method) if args.parent else select_start()
    if not selection:
        print('waiting_review', flush=True)
        return
    folder.mkdir(mode=0o770, parents=True, exist_ok=True)
    with (folder / 'worker.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (folder / 'report.json').exists():
            parser.error('this continuation run already has physical or terminal evidence')
        try:
            outcome = run(folder, *selection)
        except Exception:
            state_file = folder / 'state.json'
            state = practice.read(state_file) if state_file.is_file() else dict(run_id=args.run_id, step=0)
            state.update(status='error', activity='closed', reason='technical_error',
                         updated_at=practice.now(), fresh_evaluation=False, evaluation_enabled=False)
            practice.write(state_file, state)
            raise
        print(outcome, flush=True)
        if outcome == 'error':
            raise SystemExit(1)


if __name__ == '__main__':
    main()
