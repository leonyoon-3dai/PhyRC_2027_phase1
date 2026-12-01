"""Preserve plausible yet unconfirmed cuff contacts for later diagnostic replay."""
import json
import os
import tempfile

import numpy as np

from participant.collection.atlas import CAMERAS
from participant.collection.checkpoint import sha256, verify_checkpoint
from participant.collection.replay_checkpoints import held_checkpoint_boundary

SCHEMA = 'phyrc-atlas-wrist-candidates-v1'
SIDES = ('left_wrist','right_wrist')
BASES = ('new_contact','limb_advanced','occluded_hand')
FIELDS = {
    'candidate_sides': {'type':'array','items':{'type':'string','enum':list(SIDES)}},
    'candidate_basis': {'type':'string','enum':['none',*BASES]},
}
GUIDE = (' Also identify any new but unconfirmed contact worth replaying at this settled boundary. '
         'For candidate_sides name only a localized anatomical hand where the true cuff newly contacted '
         'or advanced, or began to cover the entering hand so that the fingertips are now occluded. Compare '
         'before, immediate and settled in two views and explain the change. A stationary repeated occlusion, '
         'known outside fingertip, ambiguous body hem or loose drape does not qualify. Choose candidate_basis '
         'none and empty candidate_sides if no such change occurred. This records a diagnostic pose only.')


def candidate_sides(review, action):
    if (review.get('gate') not in ('one_wrist','both_wrists') or review.get('verdict') not in ('lost','uncertain')
            or review.get('candidate_basis') not in BASES or len(set(review.get('views',())) & set(CAMERAS)) < 2
            or not (review.get('evidence') or '').strip() or not np.any(action)):
        return []
    outside = ('fingertip_outside','first_wrist_lost','overhead_pass','loose_drape')
    status = review.get('wrist_side_status') or {}
    return [s for s in SIDES if s in review.get('candidate_sides',()) and status.get(s) not in outside]


def save(sim, obs, *, review, action, run_id, source_group, out, rollout, trace, frames, rejected,
         parent_report=None, parent_slot=None):
    sides = candidate_sides(review,action)
    if not sides:
        return None
    step = review['settled_step']
    if not (review['start_step'] < review['action_end_step'] < step == sim.observation_step):
        raise RuntimeError('wrist candidate requires the current settled boundary')
    name = f'{step:06d}'
    key = 'candidate-wrist-' + name
    index_path = trace/'wrist-candidates.json'
    record = dict(run_id=run_id,source_group=source_group,origin='continuation' if parent_report else 'fresh',
                  gate=review['gate'],step=step,start_step=review['start_step'],action_end_step=review['action_end_step'],
                  simulation_time_s=float(obs['simulation_time_s']),sides=sides,basis=review['candidate_basis'],
                  views=review['views'],evidence=review['evidence'],wrist_side_status=review.get('wrist_side_status',{}),
                  fresh_evaluation_credit=False,eligible_as_validated_parent=False)
    if parent_report:
        record.update(source_report=parent_report,source_slot_sha256=parent_slot)
    try:
        index = (json.loads(index_path.read_bytes()) if index_path.exists()
                 else dict(schema=SCHEMA,run_id=run_id,candidates={}))
        if index['schema'] != SCHEMA or index['run_id'] != run_id or not isinstance(index['candidates'],dict):
            raise ValueError('wrist candidate index identity mismatch')
    except (KeyError,ValueError,OSError,TypeError) as exc:
        return dict(record,status='failed',error=str(exc))
    if name in index['candidates']:
        return None
    slot = rollout/'checkpoints'/key/('slot_'+key+'.npz')
    receipt_path = slot.parent/'receipt.json'
    try:
        record['frames_sha256'] = {f'{n:06d}.jpg':sha256(frames/f'{n:06d}.jpg')
                                   for n in (review['start_step'],review['action_end_step'],step)}
        record['frame_sha256'] = record['frames_sha256'][name+'.jpg']
    except OSError as exc:
        record.update(status='failed',error=f'{type(exc).__name__}: missing candidate review frame')
    else:
        # A process may have saved the slot before it could publish its index.
        # Verify an existing immutable receipt without issuing a duplicate save request.
        captured = None
        if not receipt_path.exists() and not slot.parent.exists():
            with held_checkpoint_boundary(sim,step,obs,key,'diagnostic wrist candidate'):
                try:
                    captured = sim.dispatch('save_checkpoint',{'key':key})['checkpoint']
                except rejected as exc:
                    record.update(status='failed',error=str(exc))
        if 'status' not in record:
            try:
                receipt = verify_checkpoint(slot,source_group=source_group)
                logical_path = '/output/' + slot.relative_to(out).as_posix()
                if ((captured is not None and receipt != captured) or receipt['key'] != key
                        or receipt['run_id'] != rollout.name or receipt['slot_path'] != logical_path
                        or receipt['observation_step'] != step or receipt['simulation_time_s'] != record['simulation_time_s']):
                    raise ValueError('candidate slot or held boundary differs from its receipt')
                record.update(status='saved',receipt=receipt,slot_path=logical_path,slot_sha256=receipt['slot_sha256'],
                              slot_receipt_sha256=sha256(receipt_path))
            except (OSError,ValueError,KeyError,TypeError) as exc:
                record.update(status='failed',error=str(exc))
    index['candidates'][name] = record
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=trace,delete=False) as temp:
            json.dump(index,temp,ensure_ascii=False,allow_nan=False,indent=2)
            temp.write('\n')
        os.replace(temp.name,index_path)
    except OSError as exc:
        return dict(record,status='failed',error=f'wrist candidate index unavailable: {exc}')
    return record
