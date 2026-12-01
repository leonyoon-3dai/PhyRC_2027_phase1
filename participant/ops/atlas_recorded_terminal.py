"""Freeze explicit operator-selected native endpoints for an independent start review."""
import argparse
from datetime import datetime
from pathlib import Path
import re

import h5py
import numpy as np

from participant.collection import atlas_forearm_draw as forearm

from participant.collection.checkpoint import sha256, verify_checkpoint
from participant.ops import atlas_branch_source as sources, atlas_restore_practice as practice


RUN = 'atlas-demo0037-a01'
STEP = 9
RELATIVE = Path('atlas-branches/selected/37-terminal-000009.json')
SLOT_SHA256 = '22aa8445d92ba6cd00a118c7ceac6aafc15fb360409e8ff71cc90f40f5a6125e'


# Only these explicitly selected historical endpoints may enter the campaign from a terminal receipt.
# Each tuple pins its local boundary, physical NPZ, and exact recorded parent descriptor.
PAIRED_SELECTIONS = {
    45: (43,'c84b24100e90993882d6ad4115971a72126b369fca36daff1deee8f932f7c53b',
         'atlas-branches/selected/37-terminal-000009.json','b42f4e33ebc54f33e984e4a7698825651512cbad789fa51b48a42a8d8bb5009b'),
    46: (42,'e46135475b7c936371d4cd685b07a0168fa12374e0f9e7afa1695813b9b8775f',
         'atlas-branches/reconstructed/35-terminal-000009/source.json','6ecab477ac2c188250ecb4a518eacb94c3bf801f603ea5bc05ff593e6c7961ec'),
}
SELECTION_PATHS = {37:RELATIVE,**{n:RELATIVE.parent/f'{n}-terminal-{row[0]:06d}.json' for n,row in PAIRED_SELECTIONS.items()}}
CONTINUITY_DIR=Path('atlas-branches/continuity')
CONTINUITY_RUN=re.compile(r'atlas-demo00(47|48)-a([0-9]{2,})')
OPERATOR_CLOSE='operator-close.json'


def operator_close_request(folder):
    """Validate the local operator's request or ACK. The physical endpoint is checked separately."""
    path=folder/OPERATOR_CLOSE
    if not CONTINUITY_RUN.fullmatch(folder.name) or path.resolve()!=path:
        raise ValueError('Unexpected operator close request location')
    row=practice.read(path)
    def timestamp(key):
        value=datetime.fromisoformat(row[key])
        if value.tzinfo is None:
            raise ValueError('Operator close timestamp lacks timezone')
        return value
    start=row.get('request_step')
    if (row.get('schema')!='phyrc-atlas-operator-close-v1' or row.get('run_id')!=folder.name
            or not re.fullmatch('[0-9a-f]{32}',row.get('request_id','')) or row.get('status') not in ('requested','acknowledged')
            or type(start) is not int or start<0 or type(row.get('max_additional_actions')) is not int
            or row['max_additional_actions']!=1):
        raise ValueError('Invalid operator close request identity or action allowance')
    requested=timestamp('requested_utc')
    if row['status']=='acknowledged':
        step=row.get('target_step')
        if (timestamp('acknowledged_utc')<requested or type(step) is not int or step<start
                or not re.fullmatch('[0-9a-f]{64}',row.get('frame_sha256',''))):
            raise ValueError('Invalid operator close acknowledgement')
        if row.get('no_safe_final_action') is True:
            if step!=start or any(row.get(k) not in (None,start) for k in ('action_start_step','action_end_step')):
                raise ValueError('Operator unchanged boundary moved')
        elif (type(row.get('action_start_step')) is not int or type(row.get('action_end_step')) is not int
                or row['action_start_step']!=start or not start<row['action_end_step']<=step):
            raise ValueError('Operator close names a different physical interval')
    return row


def operator_boundary(request,report,terminal,actions,episode):
    """Match a single authorized action (or explicitly unchanged hold) to native suffix rows."""
    step=terminal['step']
    if (request['status']!='acknowledged' or request['target_step']!=step
            or request['frame_sha256']!=terminal['frame_sha256']
            or not np.all(episode['next_obs/gripper_close_command'][-1])):
        raise ValueError('Operator close does not match the captured terminal or closed grippers')
    if report.get('status')=='lost' or report.get('closure_reason') in ('draw_support_or_tension_lost','support_lost','unsafe_tension'):
        raise ValueError('Terminal has a recorded physical hazard')
    last=next((a for a in reversed(actions) if 'applied_action' in a and not a.get('held_without_motion')),{})
    final_review=last.get('independent_review') or {}
    if final_review.get('settled_step')!=step:
        final_review={}
    recent=final_review or report.get('last_review') or {}
    hold=report.get('plan_hold') or {}
    if (recent.get('contact_issue') in ('unsafe','slipped_wrist') or recent.get('source_anchor_lost') is True
            or any(s.get('tension_lost') is True for s in (recent.get('forearm_evidence') or {}).values())
            or (hold.get('outcome')=='blocked' and hold.get('step')==step)):
        raise ValueError('Terminal has a recorded physical hazard')
    start=request['request_step']
    after=[a for a in actions if 'applied_action' in a and a['action_end_step']>start]
    if request.get('no_safe_final_action') is True:
        if after:
            raise ValueError('Unexpected motion following explicit unchanged operator boundary')
    else:
        end=request['action_end_step']
        if (len(after)!=1 or after[0]!=last or last.get('start_step')!=start or last.get('action_end_step')!=end
                or last.get('settled_step',last.get('settle_ack_step',end))!=step
                or step-end>(10 if report.get('target')=='full_dressing_visual' else 2)):
            raise ValueError('No unique authorized final action and matching settle at the operator boundary')
        native=episode['actions'];command=np.asarray(last['applied_action'],dtype=native.dtype)
        if (command.shape!=(2,9) or not np.isfinite(command).all() or not np.any(command)
                or not np.all(native[start:end]==command.reshape(18)) or np.any(native[end:step])
                or not np.all(episode['next_obs/gripper_close_command'][start:step])):
            raise ValueError('Operator action or neutral settle differs from native HDF5')
    return final_review


def supported_boundary(review,grips):
    grips=np.asarray(grips)
    return (grips.size==2 and np.all(grips==True) and review.get('verified_support') is True
            and review.get('contact_issue') in ('stable','occluded_lip')
            and all(forearm.supported(edge,set(review.get('views',()))) and edge.get('retained_after_settle') is True
                    for edge in ((review.get('forearm_evidence') or {}).get(side,{}) for side in forearm.SIDES)))


def _continuity_evidence(out,run):
    match=CONTINUITY_RUN.fullmatch(run) if isinstance(run,str) else None
    if not match or int(match[2])<1 or out!=practice.OUT:
        raise ValueError('Unsupported lane terminal continuity selection')
    number=int(match[1])
    lane='left' if number==47 else 'right'
    folder=out/'atlas-continuations'/run
    if folder.resolve()!=folder:
        raise ValueError('Lane terminal source must be canonical')
    report=practice.read(folder/'report.json')
    step=report.get('acknowledged_steps')
    closure=(report.get('status'),report.get('closure_reason'))
    request=operator_close_request(folder) if (folder/OPERATOR_CLOSE).exists() else None
    plateau=closure==('visual_plateau','independent_visual_plateau')
    complete=closure in (('retained','completed_target_saved_for_handoff'),('progressed','completed_target_saved_for_handoff'))
    if (not report.get('finished_utc') or report.get('schema')!='phyrc-atlas-paired-branch-v1'
            or report.get('branch_lane')!=lane or report.get('run_id')!=run or type(step) is not int or step<=0
            or not (plateau or complete or request)):
        raise ValueError('No eligible closed physical lane terminal')
    parent=SELECTION_PATHS[number-2]
    parent_path=out/parent
    parent_hash=sha256(parent_path)
    base=sources.read_source(parent_path)
    if (report.get('source_run')!=base['source_run'] or report.get('source_step')!=base['source_step']
            or report.get('source_slot_sha256')!=base['slot_sha256'] or report.get('source_gate')!=base['source_gate']):
        raise ValueError('Lane terminal originates from a different source')
    slot_hash=(report.get('terminal_slot') or {}).get('sha256')
    data=_terminal_evidence(out,number,run,step,slot_hash,parent.as_posix(),parent_hash,continuity=True,request=request)
    review=data['reference_review']
    if request:
        # Operator selection attests the saved physical geometry only. Re-establish support and garment
        # position at the child's actual cold reset, even if the parent completed a positive earlier gain.
        data.update(terminal_continuity=True,branch_lane=lane,closure_reason=report.get('closure_reason') or report['status'],
                    operator_request=(folder/OPERATOR_CLOSE).relative_to(out).as_posix(),
                    operator_request_sha256=sha256(folder/OPERATOR_CLOSE),post_action_review_pending=not bool(review),
                    garment_entry_levels=dict.fromkeys(forearm.SIDES,0),forearm_positions=dict(forearm.EMPTY),
                    covered_white_stripes={})
        return data
    if plateau:
        from participant.ops.atlas_branch import recorded_draw_window
        held=report.get('plan_hold') or {}
        qc=practice.read(folder/'rollout/validation.json').get('draw_window') or {}
        summary=report.get('draw_summary') or {}
        native_counts=recorded_draw_window(folder/'rollout/policy.hdf5',practice.read(folder/'actions.json'))
        if (held.get('outcome')!='plateau' or held.get('status')!='released' or held.get('step')!=step
                or held.get('frame_sha256')!=data['source_frame_sha256'] or not held.get('evidence')
                or held['evidence']!=str(report.get('closure_evidence',''))[:1200]
                or native_counts!=qc or qc.get('draw_window_transitions',0)<forearm.MIN_DRAW_WINDOW_TRANSITIONS
                or not all(qc.get(k)==summary.get(k) for k in ('draw_window_transitions','active_draw_transitions','draw_settle_transitions'))):
            raise ValueError('No independently assessed plateau at the final physical boundary')
    gain=report.get('verified_end_source')
    if gain:
        expected=folder/'end-source.json'
        if out/gain!=expected or sha256(expected)!=report.get('verified_end_source_sha256'):
            raise ValueError('Changed independently verified gain on this lane')
        base=sources.read_source(expected)
        if (base['kind']!='verified_end' or base['source_run']!=run or not 0<base['source_step']<=step
                or base['parent_source_sha256']!=parent_hash or base['parent_source']!=parent.as_posix()):
            raise ValueError('Independent gain belongs to a different lane or parent')
        data.update(verified_gain_source=gain,verified_gain_source_sha256=sha256(expected))
    elif complete:
        raise ValueError('The claimed completed target lacks a cold-verified gain')
    # Carry only the minimum relationship established by the previous donor (or by its cold-verified gain).
    for key,default in (('wrist_levels',dict.fromkeys(forearm.SIDES,0)),
                        ('garment_entry_levels',dict.fromkeys(forearm.SIDES,0)),('forearm_positions',forearm.EMPTY)):
        levels=base.get(key,default)
        if any(review.get(key,{}).get(s,-1)<v for s,v in levels.items()):
            raise ValueError('The final camera review lost a verified donor relationship')
        data[key]=dict(levels)
    landmarks=base.get('covered_white_stripes',{})
    same_gain=bool(gain and base['source_step']==step and base['source_frame_sha256']==data['source_frame_sha256'])
    if not same_gain and not forearm.stripe.retained(landmarks,review):
        raise ValueError('The final boundary lost a cold-verified covered stripe')
    if complete and (not same_gain or base['source_gate']!=review.get('earned_gate')):
        raise ValueError('The claimed final anatomical stage was not independently retained')
    data.update(terminal_continuity=True,operator_selected=False,branch_lane=lane,source_gate=base['source_gate'],
                covered_white_stripes=landmarks,last_draw_side=review.get('draw_side') or base.get('last_draw_side'),
                closure_reason=report['closure_reason'])
    return data


def freeze_lane_terminal(out,run_id):
    """Freeze the eligible same-lane #47 or #48 actual terminal after closure, without running physics."""
    out=Path(out).absolute()
    data=_continuity_evidence(out,run_id)
    path=out/CONTINUITY_DIR/(run_id+'.json')
    if path.resolve()!=path:
        raise ValueError('Continuity descriptor requires its canonical location')
    frozen=sources.put_new(path,data)
    if frozen.stat().st_mode & 0o222:
        frozen.chmod(0o440)
    return frozen


def evidence(number=37):
    if number not in SELECTION_PATHS:
        raise ValueError('Unrecognized recorded terminal selection')
    if number==37:
        run,step,slot_hash=RUN,STEP,SLOT_SHA256
        parent='atlas-branches/sources/26-prefix-239.json'
        parent_hash=None
    else:
        run=f'atlas-demo{number:04d}-a01'
        step,slot_hash,parent,parent_hash=PAIRED_SELECTIONS[number]
    return _terminal_evidence(practice.OUT,number,run,step,slot_hash,parent,parent_hash)


def _terminal_evidence(out,number,run,step,slot_hash,parent,parent_hash,*,continuity=False,request=None):
    folder = out/'atlas-continuations'/run
    capture = folder/'rollout'
    terminal_path = folder/'terminal-slot.json'
    report_path = folder/'report.json'
    validation = capture/'validation.json'
    policy, audit = capture/'policy.hdf5',capture/'audit.hdf5'
    frame = folder/'frames'/f'{step:06d}.jpg'
    key = f'terminal-{step:06d}'
    slot = capture/'checkpoints'/key/f'slot_{key}.npz'
    paths = (terminal_path,report_path,validation,policy,audit,frame,slot)
    if any(path.resolve() != path or not path.is_file() for path in paths):
        raise ValueError('Selected physical terminal source or canonical evidence is missing')
    terminal = practice.read(terminal_path)
    report = practice.read(report_path)
    qc = practice.read(validation)
    receipt = verify_checkpoint(slot,source_group=sources.ORIGIN)
    review = report.get('last_review') or {}
    levels = dict(left_wrist=0,right_wrist=0)
    clock = terminal['simulation_time_s']
    if (terminal.get('schema') != 'phyrc-atlas-terminal-slot-v1' or terminal.get('saved') is not True
            or terminal.get('physically_verified_end') is not False or terminal['source_group'] != sources.ORIGIN
            or terminal['run_id'] != run or terminal['step'] != step or terminal['sha256'] != slot_hash
            or terminal['slot_path'] != slot.relative_to(out).as_posix() or terminal['frame_sha256'] != sha256(frame)
            or terminal['receipt_sha256'] != sha256(slot.parent/'receipt.json') or receipt['run_id'] != run
            or receipt['slot_path'] != '/output/'+slot.relative_to(out).as_posix() or receipt['key'] != key
            or receipt['observation_step'] != step or receipt['episode_tick'] != 12*step
            or receipt['simulation_time_s'] != clock or receipt['world_time_s'] != clock or receipt['slot_sha256'] != slot_hash):
        raise ValueError('Selected physical terminal slot differs from its final receipt, clock or camera')
    if (not report.get('finished_utc') or report.get('capture_qc') is not True
            or not continuity and report.get('status') != ('uncertain' if number==37 else 'budget_exhausted')
            or report['run_id'] != run or report['acknowledged_steps'] != step or report['acknowledged_simulation_time_s'] != clock
            or report.get('parent_source') != parent
            or (parent_hash is not None and report['parent_source_sha256']!=parent_hash)
            or (out/parent).resolve()!=out/parent or sha256(out/report['parent_source']) != report['parent_source_sha256']
            or report.get('terminal_slot') != dict(saved=True,step=step,sha256=slot_hash)
            or not continuity and (report.get('start_gate') != 'carried_to_hands' or report.get('verified_end_source'))
            or not request and (review.get('settled_step') != step or review.get('verified_support') is not True)
            or not continuity and review.get('wrist_levels') != levels
            or qc.get('quality_passed') is not True or qc.get('validated_transitions') != step or qc.get('total_transitions') != step
            or any(qc['sha256'].get(p.name) != sha256(p) for p in (policy,audit))):
        raise ValueError('Selected physical terminal source differs from its closed capture or settled review')
    with h5py.File(policy,'r') as h:
        episode = h['data/demo_0']
        obs = episode['next_obs']
        if len(episode['actions']) != step or float(obs['simulation_time_s'][-1,0]) != clock:
            raise ValueError('Selected physical terminal HDF5 clock or action count differs')
        pose = practice.recorded_pose({key:obs[key][-1] for key in practice.POSE_FIELDS})
        if number in PAIRED_SELECTIONS or continuity:
            actions_path=folder/'actions.json'
            if (not report.get('physical_started') or not continuity and report.get('closure_reason')!='draw_window_without_further_progress'
                    or report.get('source_identity_sha256')!=parent_hash or report.get('source_group')!=sources.ORIGIN
                    or actions_path.resolve()!=actions_path or sha256(actions_path)!=report.get('actions_sha256')
                    or not request and (review.get('source_anchor_lost') is not False or not supported_boundary(review,pose['gripper_close_command']))):
                raise ValueError('Closed native endpoint lacks intact, independently reviewed supports')
            actions=practice.read(actions_path)
            if request:
                review=operator_boundary(request,report,terminal,actions,episode)
        if (number in PAIRED_SELECTIONS or continuity) and not request:
            last=next((a for a in reversed(actions) if 'applied_action' in a and not a.get('held_without_motion')), {})
            if not last:
                raise ValueError('Missing final physical action at the selected endpoint')
            start,end=last['start_step'],last['action_end_step']
            native=episode['actions']
            applied=np.asarray(last.get('applied_action'),dtype=native.dtype)
            settle=10 if continuity and review.get('gate')=='full_dressing_visual' else 2
            if (last.get('independent_review')!=review or last.get('settled_step')!=step or not 0<=start<end==step-settle
                    or review.get('start_step')!=start or review.get('action_end_step')!=end
                    or not continuity and ((last.get('decision') or {}).get('purpose')!=forearm.PURPOSE or not np.any(applied))
                    or applied.shape!=(2,9) or not np.isfinite(applied).all() or not np.all(native[start:end]==applied.reshape(18))
                    or np.any(native[end:step]) or not np.all(obs['gripper_close_command'][start:step])):
                raise ValueError('Native terminal action or closed-grip settle differs from the review')
    data=dict(schema=sources.SCHEMA,kind='recorded_terminal',operator_selected=True,
                source_run=run,source_group=sources.ORIGIN,source_step=step,slot_observation_step=step,
                source_gate='carried_to_hands',wrist_levels=levels,reference_review=review,reference_pose=pose,
                source_frame=frame.relative_to(out).as_posix(),source_frame_sha256=terminal['frame_sha256'],
                slot_path=receipt['slot_path'],slot_sha256=slot_hash,slot_receipt_sha256=terminal['receipt_sha256'],
                simulation_time_s=clock,terminal_record=terminal_path.relative_to(out).as_posix(),
                terminal_record_sha256=sha256(terminal_path),source_report_sha256=sha256(report_path),
                source_validation_sha256=sha256(validation),source_policy_sha256=qc['sha256'][policy.name],
                source_audit_sha256=qc['sha256'][audit.name],parent_source=report['parent_source'],
                parent_source_sha256=report['parent_source_sha256'],original_fresh_evaluation=False,
                physically_verified_end=False)
    if number in PAIRED_SELECTIONS or continuity:
        data.update(recheck_terminal_support=True,source_actions_sha256=report['actions_sha256'])
    return data


def validate(path,data):
    if path.parent==practice.OUT/CONTINUITY_DIR and path.suffix=='.json':
        if path.resolve()!=path or data!=_continuity_evidence(practice.OUT,path.stem):
            raise ValueError('Lane terminal descriptor differs from its physical source')
        return data
    number=next((n for n,relative in SELECTION_PATHS.items() if path==practice.OUT/relative),None)
    if number is None or path.resolve()!=path or data!=evidence(number):
        raise ValueError('Selected descriptor differs from the original recorded terminal evidence')
    return data


def create_source(number=37):
    data=evidence(number)
    path = sources.put_new(practice.OUT/SELECTION_PATHS[number],data)
    path.chmod(0o440)
    return path


if __name__ == '__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--demo',type=int,choices=sorted(SELECTION_PATHS),default=37)
    source = create_source(cli.parse_args().demo)
    print(source, sha256(source))
