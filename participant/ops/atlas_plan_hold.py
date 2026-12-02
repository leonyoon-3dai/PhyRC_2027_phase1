"""Hold an acknowledged native boundary while read-only plan reviews disagree."""
from copy import deepcopy
import hashlib
import json
from queue import Empty, Queue
import sys
from threading import Thread
import time

from participant.collection.checkpoint import sha256
from participant.ops import atlas_restore_practice as practice, atlas_visual_feedback as feedback


POLL_SECONDS=2
FIRST_WAIT_SECONDS=120
MAX_WAIT_SECONDS=600
HISTORY_LIMIT=8
ARM_LOWER_FEEDBACK='R0 팔 높이 낮추기'


def _check_stop(folder):
    if (folder/'stop-prefix').exists() or (practice.OUT/'atlas/drain.json').exists():
        raise practice.WindowClosed('campaign_drain_requested')
    practice.check_window()


def _collect_observations(folder,step,digest,checked,valid):
    # Registrations are content-addressed directories published via atomic rename. Skip unrelated images.
    for path in (practice.OUT/feedback.BASE).glob('*'):
        if not feedback.SHA.fullmatch(path.name) or path.name in checked:
            continue
        try:
            head=json.loads((path/'record.json').read_bytes())
            same_run = isinstance(head,dict) and head.get('run_id')==folder.name and head.get('phase')=='suffix'
            note_step = head.get('step') if same_run else None
            if digest is None and type(note_step) is int and note_step>step:
                continue  # The next acknowledged boundary can still make this frame eligible.
            checked.add(path.name)
            if type(note_step) is not int or not 0<=note_step<=step:
                continue
            if digest is not None and (note_step!=step or head.get('frame_sha256')!=digest):
                continue
            row=feedback.validate_record(path)
            if not isinstance(row.get('created_at'),str) or not row['created_at']:
                continue
            if digest is None:
                frame=feedback.frame_path(practice.OUT,folder.name,note_step,'suffix')
                if sha256(frame)!=row['frame_sha256']:
                    continue
            valid[row['id']]=row
        except (OSError,ValueError,KeyError,TypeError):
            checked.add(path.name)
            continue


def _active_notes(rows):
    replaced={row.get('supersedes') for row in rows}
    active=sorted((row for row in rows if row['id'] not in replaced),key=lambda r:(r['created_at'],r['id']))
    return active[-4:]


def _observations(folder,step,digest,checked,valid):
    _collect_observations(folder,step,digest,checked,valid)
    signature=hashlib.sha256(''.join(sorted(valid)).encode()).hexdigest()
    notes=[dict(id=r['id'],side=r['side'],observation=r['observation'][:1200]) for r in _active_notes(valid.values())]
    return signature,notes


def frame_notes(folder, step):
    frame=feedback.frame_path(practice.OUT,folder.name,step,'suffix')
    return _observations(folder,step,sha256(frame),set(),{})[1]


def live_frame_notes(folder,step,*,checked=None,valid=None):
    """Read same-run suffix observations grounded at or before the acknowledged step."""
    checked = set() if checked is None else checked
    valid = {} if valid is None else valid
    _collect_observations(folder,step,None,checked,valid)
    eligible = [row for row in valid.values() if row['run_id']==folder.name and row['step']<=step]
    return [dict(id=r['id'],side=r['side'],observation=r['observation'][:1200],step=r['step'],
                 frame_sha256=r['frame_sha256']) for r in _active_notes(eligible)]


def _review(folder,evaluate):
    # The review can spend up to its configured inference timeout in a subprocess. It has no simulator
    # access. Let its bounded cleanup finish even if the single physics controller has already drained.
    results=Queue(maxsize=1)
    def read():
        try:
            results.put((True,evaluate()))
        except BaseException as exc:
            results.put((False,exc))
    worker=Thread(target=read,name='atlas-held-frame-review',daemon=False)
    worker.start()
    while True:
        _check_stop(folder)
        try:
            success,result=results.get(timeout=POLL_SECONDS)
            break
        except Empty:
            pass
    _check_stop(folder)
    if not success:
        raise result
    if (not isinstance(result,dict) or result.get('outcome') not in ('continue','plateau','blocked','unresolved')
            or not isinstance(result.get('evidence'),str) or not result['evidence'].strip()
            or not isinstance(result.get('cue'),dict)):
        raise ValueError('Invalid independent plan reassessment')
    return result


def reassessment_hold(folder,report,sim,cause,evaluate,publish,*,defer_first=False,operator_only=False):
    """Return the resolved review; park on unresolved evidence until a new note, timed review or drain.

    evaluate() must only read the frozen images and may finish its bounded cleanup after a drain.
    publish() persists/projects the current report. Neither callback may issue simulator commands.
    """
    _check_stop(folder)
    step=sim.observation_step
    if step!=report['acknowledged_steps'] or folder.name!=report['run_id']:
        raise ValueError('Plan hold does not match the acknowledged run and step')
    frame=feedback.frame_path(practice.OUT,folder.name,step,'suffix')
    if frame.parent.parent!=folder:
        raise ValueError('Plan hold requires the canonical run camera')
    digest=sha256(frame)
    previous=report.get('plan_hold') or {}
    same=previous.get('step')==step and previous.get('frame_sha256')==digest
    attempt=previous.get('attempts',0) if same else 0
    sequence=previous.get('sequence',0)+1
    key=f'plan-{step:06d}-{sequence:04d}'
    state=dict(hold_id=key,sequence=sequence,step=step,frame_sha256=digest,cause=str(cause)[:500],
               attempts=attempt,outcome='unresolved')
    if operator_only:
        state['evidence']=str(cause)[:1200]
    checked=set()
    valid={}
    signature,notes=_observations(folder,step,digest,checked,valid)
    last_signature=previous.get('feedback_signature',signature) if same else signature
    wait=(not notes or same and signature==last_signature) if operator_only else defer_first and signature==last_signature
    wake='new_feedback' if (defer_first or operator_only) and not wait else 'initial'
    held=False

    def publish_state(status,activity,**updates):
        state.update(status=status,**updates)
        report.update(activity=activity,plan_hold=state)
        publish()

    try:
        reply=sim.dispatch('hold',dict(hold_id=key,reason=state['cause'] or 'independent plan reassessment'))
        held=reply.get('held') is True and reply.get('hold_id')==key and reply.get('active') is True
        if not held or sim.observation_step!=step:
            raise RuntimeError('Native plan hold failed to acknowledge its exact boundary')
        while True:
            _check_stop(folder)
            if wait:
                delay=min(MAX_WAIT_SECONDS,FIRST_WAIT_SECONDS*2**min(max(attempt-1,0),8))
                feedback_only=operator_only or report.get('fast_elbow_review') is True
                deadline=None if feedback_only else time.monotonic()+delay
                publish_state('waiting','waiting_plan_review',retry_after_s=None if feedback_only else delay)
                while True:
                    _check_stop(folder)
                    signature,notes=_observations(folder,step,digest,checked,valid)
                    if signature!=last_signature:
                        wake='new_feedback'
                        break
                    remaining=deadline-time.monotonic() if deadline is not None else POLL_SECONDS
                    if remaining<=0:
                        wake='scheduled'
                        break
                    time.sleep(min(remaining,POLL_SECONDS))
            if sha256(frame)!=digest or sim.observation_step!=step:
                raise RuntimeError('Held boundary or camera changed before the independent review')
            attempt+=1
            last_signature=signature
            publish_state('reviewing','plan_reassessment',attempts=attempt,wake_reason=wake,
                          retry_after_s=None,feedback_signature=signature,operator_feedback=notes)
            result=_review(folder,evaluate)
            if sha256(frame)!=digest or sim.observation_step!=step:
                raise RuntimeError('Held boundary or camera changed during the independent review')
            outcome=result['outcome']
            state.update(outcome=outcome,evidence=result['evidence'][:1200])
            history=report.setdefault('plan_hold_history',[])
            entry=dict(step=step,hold_id=key,attempt=attempt,outcome=outcome,wake_reason=wake,
                       evidence=state['evidence'],feedback_ids=[n['id'] for n in notes])
            for field in ('basis','views','tried_lines'):
                if field in result:
                    entry[field]=deepcopy(result[field])
            if 'frames' in result:
                entry['frames']=[{k:deepcopy(panel[k]) for k in ('panel','roles','sha256') if k in panel}
                                 for panel in result['frames']]
            history.append(entry)
            del history[:-HISTORY_LIMIT]
            if outcome!='unresolved':
                return result
            wait=True
    except practice.WindowClosed:
        state.update(outcome='drained')
        raise
    except BaseException:
        state.update(outcome='technical_error')
        raise
    finally:
        if held and getattr(sim,'pending_request',None) is None:
            # A transport failure must never resend the release or hide an existing drain. The simulator
            # context closes the original held episode on FINISH/transport shutdown without a motion command.
            original=sys.exc_info()[1]
            try:
                used_feedback=operator_only and state['outcome']=='continue'
                reply=sim.dispatch('resume',dict(hold_id=key,human_feedback=used_feedback))
                if (reply.get('held') is not False or reply.get('active') is not True or
                        reply.get('hold_id')!=key or sim.observation_step!=step):
                    raise RuntimeError('Native plan hold release differed from its boundary')
                publish_state('released','plan_review_finished',retry_after_s=None)
            except Exception as exc:
                state.update(status='release_unconfirmed',release_error=type(exc).__name__)
                if original is None:
                    raise
