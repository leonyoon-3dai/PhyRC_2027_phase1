"""Continue slow R1 chassis yaw with both original cloth holds preserved."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

from participant.collection import atlas_skills
from participant.collection.boundary import CONTRACT
from participant.collection.wrist_depth import render_depth
from participant.ops import atlas_branch, atlas_gate_practice as gates, atlas_plan_hold, atlas_restore_practice as practice
from participant.ops import atlas_r1_left_arm_view as view
from participant.ops.atlas_r1_hem_regrasp import _enum, _world_pad


PHASE = 'r1_clockwise_yaw_while_holding'
CADENCE = 40
STEPS = 2


def review(folder, obs, previous, step):
    cameras = CONTRACT['competition_access']['allowed_cameras']
    fields = dict(support=_enum('both','lost_r0','lost_r1','unclear'),
                  cloth=_enum('slack','following','taut','snagged','unclear'),
                  hazard=_enum('none','obstruction','snag','unclear'),
                  views=dict(type='array',items=_enum(*cameras)),evidence=dict(type='string'))
    schema = dict(type='object',additionalProperties=False,properties=fields,required=list(fields))
    prompt = ('R0 and R1 retain their original cloth holds. R0 is parked; only the R1 chassis turns clockwise '
              'slowly, with its arm, wrist and both jaws unchanged. Compare the current public RGB-D with the '
              'earlier settled comparison. Use each wrist to check the corresponding fold and use overview '
              'and head views to assess whether cloth is genuinely snagged, dragged against the wearer, chair '
              'or robot, or previously held cloth is visibly slipping away. Ordinary fabric following the '
              'closed pads is expected. Do not infer loss from an obscured flap, projected overlap, missing '
              'depth or an incomplete camera view. Report a concrete obstruction or snag only with visible '
              'evidence, report uncertain visibility as unclear, and give concise Korean evidence.')
    with TemporaryDirectory(dir=folder) as temp:
        current = Path(temp)/'current'
        _,images = gates.prepare_observation(obs,current)
        prompt += ' Current RGB order: '+', '.join(path.stem for path in images)+'.'
        depth = np.asarray(obs['depth'],dtype=np.float32)
        valid = np.asarray(obs['depth_valid'],dtype=bool)
        for name in ('robot_0_wrist','robot_1_wrist','robot_1_head'):
            index = cameras.index(name)
            file = current/f'{name}_depth.png'
            Image.fromarray(render_depth(depth[index,:,:,0],valid[index,:,:,0])).save(file)
            images.append(file)
            prompt += f' Attachment {len(images)} is current {name} optical depth.'
        images.append(folder/'frames'/f'{previous:06d}.jpg')
        prompt += ' Depth is 0.03m white to 1.20m black; magenta invalid, orange beyond 1.20m. Last is the earlier frame.'
        actor = practice.make_actor(folder/f'holding-yaw-review-{step:06d}')
        try:
            result = actor.invoke(prompt,images,schema)
        finally:
            actor.close()
    proof = dict(result['decision'])
    seen = set(proof['views'])
    grounded = seen<=set(cameras) and bool(proof['evidence'].strip())
    geometry = bool(seen & {'overview','robot_0_head','robot_1_head'})
    lost = (grounded and geometry and ((proof['support']=='lost_r0' and 'robot_0_wrist' in seen)
                                       or (proof['support']=='lost_r1' and 'robot_1_wrist' in seen)))
    obstruction = (grounded and geometry and 'robot_1_wrist' in seen
                   and proof['hazard'] in ('obstruction','snag'))
    return dict(proof,review_kind=PHASE,review_span=[previous,step],settled_step=step,
                verified_grip_loss=bool(lost),verified_obstruction=bool(obstruction),
                model=result.get('model'),effort=result.get('effort'))


def run(folder, source, sim, obs, report, actions, on_update, dispatch):
    """Dispatch only short negative R1 yaw pulses, with nonblocking periodic review."""
    geometry = source['source_r0_rear_geometry']
    scales = practice.read(folder/'rollout/run_metadata.json')['public_interface']['action_scales']
    tracking = view.clockwise_yaw_start(obs,hold_current_arm=True)
    held = tracking['held_r1_joints']
    neutral = np.zeros((2,9),dtype=np.float32)
    previous, next_review = 0,CADENCE
    checked, notes_by_frame = set(),{}
    pending, deferred = {},None
    pool = ThreadPoolExecutor(max_workers=2,thread_name_prefix='r1-hold-yaw-review')
    report.update(source_r1_clockwise_yaw_while_holding=True,working_phase=PHASE,working_robot=1,
                  r0_rear_geometry=geometry,r1_clockwise_yaw_tracking=tracking,next_review_step=next_review,
                  autonomous_active_transitions=0,autonomous_neutral_transitions=0)

    def publish():
        practice.write(folder/'actions.json',actions)
        gates.write_report(folder,report,on_update)

    def finish(cause,evidence,*,status='uncertain'):
        r0_closed,r1_closed = atlas_skills.closed_grips(obs)
        report.update(closure_reason=f'{PHASE}_{cause}',closure_evidence=evidence,
                      terminal_r0_gripper_closed=r0_closed,terminal_r1_gripper_closed=r1_closed)
        publish()
        return status

    def schedule():
        nonlocal deferred
        if deferred is not None and len(pending)<2:
            snapshot,begin,step,item=deferred
            deferred=None
            pending[pool.submit(review,folder,snapshot,begin,step)] = item
            item['review_status']='running'

    def collect():
        hazard = None
        for job,item in tuple(pending.items()):
            if not job.done():
                continue
            del pending[job]
            try:
                proof=job.result()
            except Exception as exc:
                item.update(review_status='unavailable',review_error=f'{type(exc).__name__}: {exc}')
                continue
            item.update(review_status='completed',independent_review=proof)
            if proof['settled_step']>=(report.get('last_review') or {}).get('settled_step',-1):
                report['last_review']=proof
            if proof['verified_grip_loss'] or proof['verified_obstruction']:
                hazard=proof
        return hazard

    try:
        while True:
            practice.check_window()
            start=sim.observation_step
            notes=atlas_plan_hold.live_frame_notes(folder,start,checked=checked,valid=notes_by_frame)
            if notes:
                report['operator_plan_feedback']=notes[-1]
                return finish('operator_feedback',notes[-1]['observation'],status='operator_feedback')
            if hazard := collect():
                return finish('grip_lost' if hazard['verified_grip_loss'] else 'obstruction',hazard['evidence'])
            schedule()
            if atlas_skills.closed_grips(obs)!=[True,True]:
                return finish('grip_command_changed','두 집게의 닫힘 상태가 유지되지 않았습니다.')
            try:
                action,plan=view._clockwise_yaw_candidate(geometry,obs,STEPS,scales['BASE_ANGULAR_RATE'],
                                                          held_arm=held,holding_both=True)
            except ValueError as exc:
                return finish('native_clearance_stop',str(exc))
            item=dict(index=len(actions),start_step=start,phase=PHASE,operator_authorized=True,model=None,effort=None,
                      decision=dict(plan,worker=1,steps=STEPS))
            actions.append(item)
            report.update(activity='executing_action',decision_count=len(actions))
            publish()
            before=obs
            moved,active=dispatch(sim,action,STEPS,report,item,settling=False)
            if not active:
                raise RuntimeError('R1 holding yaw pulse was not acknowledged')
            obs,active=dispatch(sim,neutral,gates.SETTLE,report,item,settling=True)
            if not active:
                raise RuntimeError('R1 holding yaw settling was not acknowledged')
            report['autonomous_active_transitions'] += STEPS
            report['autonomous_neutral_transitions'] += gates.SETTLE
            motion=view.measure_clockwise_yaw(geometry,before,moved,obs,plan,tracking,continuous=True)
            anchor=1000*max(float(np.linalg.norm(_world_pad(value,0)-_world_pad(before,0))) for value in (moved,obs))
            motion['r0_pad_world_drift_mm']=round(anchor,3)
            motion['fingertip_spans_mm']=(1000*np.asarray(obs['fingertip_origin_distance'],dtype=float).reshape(2)).round(3).tolist()
            motion['verified_direction']=bool(motion['verified_direction'] and anchor<5.)
            item['measured_motion']=report['last_r1_holding_yaw_motion']=motion
            step=sim.observation_step
            if step==next_review:
                report['activity']='saving_review_slot'
                publish()
                slot=atlas_branch.capture_review_slot(folder,sim,step,obs,source['source_group'])
                item['review_slot']=slot
                report.setdefault('review_slots',[]).append(slot)
                key=f'review-{step:06d}'
                # Attachment counts are trusted supervisor evidence. Actor inputs remain public images.
                with np.load(folder/'rollout/checkpoints'/key/f'slot_{key}.npz',allow_pickle=False) as checkpoint:
                    latches=[len(checkpoint[name]) if name in checkpoint.files else 0
                             for name in ('r0_grab_idx','r1_grab_idx')]
                item['native_latch_counts']=report['r1_holding_yaw_native_latch_counts']=latches
                begin,previous=previous,step
                next_review += CADENCE
                report['next_review_step']=next_review
                if not all(latches):
                    return finish('native_grip_lost','저장된 네이티브 상태에서 기존 천 파지 연결 중 하나가 사라졌습니다.')
                if deferred is not None:
                    deferred[3]['review_status']='superseded'
                deferred=(obs,begin,step,item)
                item['review_status']='queued'
                schedule()
            if not motion['verified_direction']:
                return finish('native_motion_stop','정착 관측에서 회전 방향, 고정 자세 또는 양쪽 닫힌 집게를 확인하지 못했습니다.')
            publish()
    finally:
        collect()
        if deferred is not None:
            deferred[3]['review_status']='cancelled_after_stop'
        for job,item in pending.items():
            item['review_status']='cancelled_after_stop' if job.cancel() else 'in_progress_at_stop'
        pool.shutdown(wait=False,cancel_futures=True)
        publish()
