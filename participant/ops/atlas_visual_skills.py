"""Reusable visual examples from operator-marked images and physically reviewed Atlas trials."""
import hashlib
import json
import logging
import os
from pathlib import Path
import tempfile

from participant.ops import atlas_visual_feedback as feedback

SCHEMA = 'phyrc-atlas-visual-skill-v1'
BASE = Path('atlas/visual-skills')


def _read(path):
    return json.loads(path.read_bytes())


def _digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def _identity(card):
    raw = json.dumps({k:v for k,v in card.items() if k != 'id'},ensure_ascii=False,
                     sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def validated_card(out,path):
    path = Path(path)
    row = _read(path)
    if (path.resolve() != path or path.parent != out/BASE or row.get('schema') != SCHEMA
            or row.get('id') != path.stem or _identity(row) != row['id']):
        raise ValueError('Visual skill identity differs')
    frame = out/row['frame']
    if frame.resolve()!=frame or out not in frame.parents or _digest(frame)!=row['frame_sha256']:
        raise ValueError('Visual skill example camera differs')
    return row


def _publish(out,card):
    card['schema']=SCHEMA
    card['id']=_identity(card)
    folder=out/BASE
    folder.mkdir(exist_ok=True,parents=True)
    path=folder/(card['id']+'.json')
    if not path.is_file():
        with tempfile.NamedTemporaryFile(dir=folder,mode='w',delete=False) as handle:
            os.fchmod(handle.fileno(),0o640)
            json.dump(card,handle,ensure_ascii=False,indent=2,allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
        tmp=Path(handle.name)
        try:
            try:
                os.link(tmp,path)
            except FileExistsError:
                pass
        finally:
            tmp.unlink(missing_ok=True)
    return validated_card(out,path)


def _human(out):
    rows=[]
    for f in (out/feedback.BASE).glob('*/record.json'):
        if not feedback.SHA.fullmatch(f.parent.name):
            continue
        try:
            rows.append(feedback.validate_record(f.parent))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logging.warning('Skipping invalid visual feedback %s: %s', f.parent.name, exc)
    superseded={r.get('supersedes') for r in rows}
    for r in rows:
        if r['id'] in superseded:
            continue
        yield dict(kind='human_observation', run_id=r['run_id'], phase=r['phase'], step=r['step'], side=r['side'],
                   frame=(feedback.BASE/r['id']/'reference.jpg').as_posix(), frame_sha256=r['frame_sha256'],
                   date=r['created_at'], cue=r['observation'], target='visual_review', source_identity='',
                   evidence_id=r['id'])


def _physical(out):
    for path in (out/'atlas-continuations').glob('atlas-demo*-a*/report.json'):
        try:
            yield from _physical_run(out,path)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logging.warning('Skipping invalid visual skill source %s: %s',path.parent.name,exc)


def _physical_run(out,path):
    r=_read(path)
    if not (r.get('branch_source') and r.get('finished_utc') and r.get('capture_qc')):
        return
    folder=path.parent
    qc=_read(folder/'rollout/validation.json')
    actions=folder/'actions.json'
    if not (qc.get('quality_passed') and qc.get('validated_transitions')==r['acknowledged_steps']
            and _digest(actions)==r.get('actions_sha256')):
        return
    for test in _read(actions):
        review=test.get('independent_review') or {}
        step=review.get('settled_step')
        if (type(step) is not int or step!=test.get('settled_step') or not review.get('evidence')
                or 'applied_action' not in test or len(set(review.get('views') or ()))<2):
            continue
        end=r.get('end_validation') or {}
        donor=folder/'end-source.json'
        verified=(r.get('verified_end_source') == donor.relative_to(out).as_posix()
                  and end.get('qualified') is True and end.get('local_step')==step and donor.is_file()
                  and r.get('verified_end_source_sha256')==_digest(donor))
        if verified:
            source=_read(donor)
            verified=(source.get('source_run')==folder.name and source.get('source_step')==step
                      and source.get('source_frame_sha256')==_digest(folder/'frames'/f'{step:06d}.jpg')
                      and source.get('end_validation_sha256')==_digest(folder/'end-validation.json'))
        if not verified and (review.get('branch_advance') or review.get('verdict') not in ('uncertain','lost')):
            continue
        image=folder/'frames'/f'{step:06d}.jpg'
        if not image.is_file():
            continue
        d=test['decision']
        yield dict(kind='verified_gain' if verified else 'unresolved_test', run_id=folder.name,phase='suffix',step=step,
                   side=d.get('side','unspecified'),frame=image.relative_to(out).as_posix(),frame_sha256=_digest(image),
                   date=r['finished_utc'],cue=review['evidence'],target=r['target'],source_identity=r['source_identity_sha256'],
                   evidence_id=r['actions_sha256'],purpose=d.get('purpose'),contact_issue=review.get('contact_issue'),
                   applied_action=test['applied_action'],active_steps=test['action_end_step']-test['start_step'])


def refresh(out):
    """Materialize immutable cases; return only currently eligible examples (skip superseded notes)."""
    out=Path(out).absolute()
    valid=[]
    for source in (_human,_physical):
        for row in source(out):
            try:
                valid.append(_publish(out,row))
            except (OSError, ValueError, KeyError, TypeError) as exc:
                logging.warning('Skipping invalid visual skill card for %s: %s',row.get('run_id'),exc)
    return valid


def context(out,run_id,source_run,target,*,reviewer=False,limit=2,image_offset=0):
    # Read anew before each decision so an operator note can reach an ongoing demonstration.
    rows=refresh(out)
    priority=lambda r:(r['run_id']==run_id,r['run_id']==source_run,r['target']==target,r['date'],r['step'])
    chosen=[]
    for kind in ('human_observation','verified_gain','unresolved_test'):
        if reviewer and kind!='human_observation':
            continue
        group=sorted((r for r in rows if r['kind']==kind and
                      (kind=='human_observation' or (target==r['target'] and r['run_id']!=run_id))),
                     key=priority,reverse=True)
        for r in group:
            if len(chosen)>=limit:
                break
            if any(previous['cue']==r['cue'] for previous in chosen):
                continue
            chosen.append(r)
            break
    if not chosen:
        return '',[],[]
    lines=['Appended examples are historical or operator-marked reference images. '
           'Judge the present run exclusively on its current frames. Human observations are hypotheses. '
           'Compare the same garment edge before movement and after settling. Along the same forearm, track '
           'the gap from the yellow hem to one identifiable white stripe. Record retained narrowing or '
           'a previously visible stripe now covered by the hem, checking against the starting view and '
           'a second camera for gripper occlusion or arm rotation. For a bulge in blue fabric, '
           'test whether its apex stays with the anatomical wrist or the gripper and tensioned seam. '
           'Give garment entry and correct cuff passage separate judgments.']
    for idx,r in enumerate(chosen,1):
        lines.append(json.dumps(dict(image_ordinal=image_offset+idx,source=r['run_id'],phase=r['phase'],step=r['step'],side=r['side'],
                                     kind=r['kind'],observation=r['cue'],actual_action=r.get('applied_action')),
                                ensure_ascii=False))
    return '\n'.join(lines),[out/r['frame'] for r in chosen],[r['id'] for r in chosen]
