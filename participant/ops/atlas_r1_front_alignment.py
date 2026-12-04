"""Position an open R1 gripper on the wearer's frontal line."""

from pathlib import Path

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.ops import atlas_branch, atlas_gate_practice as gates, atlas_plan_hold, atlas_restore_practice as practice
from participant.ops import atlas_r1_face_wearer as face, atlas_r1_left_arm_view as view
from participant.ops.atlas_overview_orbit import project_base_motion
from participant.ops.atlas_r1_release_retract_face import _angle, _bases, _fixed, _targets, start


PHASE = 'r1_frontal_face'
POSITION_TOLERANCE_M = .012
YAW_TOLERANCE_DEG = 3.
STEPS = 2
CADENCE = 40


def alignment(geometry, obs, forward):
    center = np.asarray(geometry['center_world_xy'])
    side = np.array([-forward[1], forward[0]])
    position = _bases(obs)[1, :2]
    pad = view._world_pad(obs, 1)[:2]
    direction = np.asarray(view.gripper_forward_start(obs)['axis_world_xy'])
    wanted = -forward
    angle = float(np.arctan2(direction[0]*wanted[1]-direction[1]*wanted[0], direction @ wanted))
    c, s = np.cos(angle), np.sin(angle)
    aligned_pad = position + np.array([[c, -s], [s, c]]) @ (pad - position)
    return dict(pad_offset_m=float((pad - center) @ side), projected_offset_m=float((aligned_pad - center) @ side),
                frontal_range_m=float((pad - center) @ forward), yaw_error_rad=angle,
                wearer_error_deg=face._aim_error(geometry, obs))


def candidate(geometry, obs, forward, state, scales):
    side = np.array([-forward[1], forward[0]])
    output = np.zeros((2, 9), dtype=np.float32)
    observed = dict(obs, base_pose_world=_bases(obs))
    if abs(state['projected_offset_m']) > POSITION_TOLERANCE_M:
        stage = 'translate'
        scale = scales['BASE_LINEAR_RATE'] * view.STEP_SECONDS * STEPS
        world = -np.sign(state['projected_offset_m']) * side
        local_axes = np.column_stack([project_base_motion(geometry, observed, 1, command)['motion_world_xy']
                                      for command in ((1, 0), (0, 1))])
        local = np.linalg.solve(local_axes, world)
        local /= np.linalg.norm(local)
        for speed in (.16, .10, .05):
            distance = min(speed * scale, abs(state['projected_offset_m']))
            margins = view._clearance(geometry, obs, movement_xy=1.4 * distance * world)
            if view._clear(margins):
                output[1, :2] = local * distance / scale
                break
    else:
        stage = 'face'
        scale = scales['BASE_ANGULAR_RATE'] * view.STEP_SECONDS * STEPS
        still_off_line = abs(state['pad_offset_m']) > POSITION_TOLERANCE_M
        axis_error = abs(np.degrees(state['yaw_error_rad'])) > YAW_TOLERANCE_DEG
        angle = state['yaw_error_rad'] if still_off_line or axis_error else np.deg2rad(state['wearer_error_deg'])
        for speed in (.085, .05, .025):
            yaw = np.sign(angle) * min(speed * scale, abs(angle))
            margins = view._clearance(geometry, obs, yaw=1.4 * yaw)
            if view._clear(margins) and face._predicted_envelope_gap(obs, 1.4 * yaw) > 0.:
                output[1, 2] = yaw / scale
                break
    if not np.any(output):
        raise view.MotionClearanceError(f'The frontal {stage} path lacks wearer, chair or robot clearance')
    return validate_action(output, STEPS), stage, margins


def run(folder, source, sim, obs, report, actions, on_update, dispatch, *, source_anchor=None):
    geometry = source['source_r0_rear_geometry']
    scales = practice.read(folder/'rollout/run_metadata.json')['public_interface']['action_scales']
    tracking = start(geometry, obs)
    forward = np.asarray(tracking['wearer_forward_world_xy'])
    r1_targets = _targets(obs)[1, :6].copy()
    if source_anchor is None:
        source_slot = practice.OUT/Path(source['slot_path']).relative_to('/output')
        with np.load(source_slot, allow_pickle=False) as saved:
            if int(saved['r1_grab_ci']) != -1:
                raise ValueError('The frontal start requires the released R1 checkpoint')
            source_anchor = saved['r0_grab_idx']
    if not len(source_anchor) or atlas_skills.closed_grips(obs) != [True, False]:
        raise ValueError('Frontal positioning requires the original R0 hold and open R1')
    step = sim.observation_step
    next_review = step + CADENCE-step%CADENCE
    report.update(working_phase=PHASE, working_robot=1, next_review_step=next_review,
                  source_r1_frontal_face=True, r1_frontal_face_stage='positioning', r1_frontal_face_tracking=tracking)
    verified_step = None
    checked, notes_by_frame = set(), {}
    neutral = np.zeros((2, 9), dtype=np.float32)

    def publish():
        practice.write(folder/'actions.json', actions)
        gates.write_report(folder, report, on_update)

    def finish(reason, evidence, status='uncertain'):
        r0, r1 = atlas_skills.closed_grips(obs)
        report.update(closure_reason=f'{PHASE}_{reason}', closure_evidence=evidence,
                      terminal_r0_gripper_closed=r0, terminal_r1_gripper_closed=r1)
        publish()
        return status

    def retain_anchor(step):
        nonlocal verified_step
        if step == verified_step:
            return True
        report['activity'] = 'saving_review_slot'
        publish()
        slot = atlas_branch.capture_review_slot(folder, sim, step, obs, source['source_group'])
        if actions and actions[-1].get('settled_step') == step:
            actions[-1]['review_slot'] = slot
        report.setdefault('review_slots', []).append(slot)
        key = f'review-{step:06d}'
        with np.load(folder/'rollout/checkpoints'/key/f'slot_{key}.npz', allow_pickle=False) as saved:
            retained = ('r0_grab_idx' in saved.files and np.array_equal(saved['r0_grab_idx'], source_anchor)
                        and int(saved['r1_grab_ci']) == -1)
        report['r1_frontal_face_r0_retained_r1_open'] = bool(retained)
        verified_step = step
        return retained

    while True:
        practice.check_window()
        step = sim.observation_step
        notes = atlas_plan_hold.live_frame_notes(folder, step, checked=checked, valid=notes_by_frame)
        if notes:
            report['operator_plan_feedback'] = notes[-1]
            return finish('operator_feedback', notes[-1]['observation'], 'operator_feedback')
        state = alignment(geometry, obs, forward)
        tracking.update(state, frontal_offset_mm=round(1000 * state['pad_offset_m'], 3),
                        aim_error_deg=round(state['wearer_error_deg'], 3))
        if (abs(state['pad_offset_m']) <= POSITION_TOLERANCE_M and state['frontal_range_m'] > 0.
                and max(abs(state['wearer_error_deg']), abs(np.degrees(state['yaw_error_rad']))) <= YAW_TOLERANCE_DEG):
            if not retain_anchor(step):
                return finish('native_grip_changed','R0 기존 파지와 R1 열린 상태를 확인하지 못했습니다.')
            report['r1_frontal_face_stage'] = 'complete'
            return finish('alignment_reached','R0 파지를 유지한 채 열린 R1 집게를 착용자 정면선에 배치하고 수평 방향을 정렬했습니다.', 'completed')
        try:
            command, stage, margins = candidate(geometry, obs, forward, state, scales)
        except (ValueError, np.linalg.LinAlgError) as exc:
            return finish('native_clearance_stop', str(exc))
        plan = dict(purpose=PHASE, motion_stage=stage, expected_grips=[True, False], worker=1, steps=STEPS,
                    predicted_clearance={key:round(value, 4) for key, value in margins.items()})
        item = dict(index=len(actions), start_step=step, phase=PHASE, operator_authorized=True, model=None, effort=None,
                    decision=plan)
        actions.append(item)
        report.update(activity='executing_action', decision_count=len(actions), r1_frontal_face_stage=stage)
        publish()
        before = obs
        moved, active = dispatch(sim, command, STEPS, report, item, settling=False)
        if not active:
            raise RuntimeError('The frontal positioning pulse was not acknowledged')
        obs, active = dispatch(sim, neutral, gates.SETTLE, report, item, settling=True)
        if not active:
            raise RuntimeError('The frontal positioning settle was not acknowledged')
        report['autonomous_active_transitions'] = report.get('autonomous_active_transitions', 0) + STEPS
        report['autonomous_neutral_transitions'] = report.get('autonomous_neutral_transitions', 0) + gates.SETTLE
        updated = alignment(geometry, obs, forward)
        moved_base, final_base, old_base = (_bases(scene)[1] for scene in (moved, obs, before))
        if stage == 'translate':
            progress = abs(state['projected_offset_m'])-abs(updated['projected_offset_m']) > .00035
            motion_ok = progress and _angle(old_base[3:], final_base[3:]) < 2.
        else:
            progress = (abs(state['yaw_error_rad'])-abs(updated['yaw_error_rad']) > .0003
                        or abs(state['wearer_error_deg'])-abs(updated['wearer_error_deg']) > .03)
            motion_ok = (progress and max(np.linalg.norm(b[:2]-old_base[:2]) for b in (moved_base, final_base)) < .006
                         and face._observed_envelope_gap(before, moved, obs) > 0.)
        stable = all(_fixed(scene, tracking) and np.allclose(_targets(scene)[1, :6],r1_targets,rtol=0.,atol=1.e-5)
                     and view._clear(view._clearance(geometry,scene)) for scene in (moved, obs))
        verified = bool(motion_ok and stable)
        item['measured_motion'] = report['last_r1_frontal_face_motion'] = dict(updated, verified_direction=verified)
        tracking.update(updated, frontal_offset_mm=round(1000*updated['pad_offset_m'],3),
                        aim_error_deg=round(updated['wearer_error_deg'],3))
        if not verified:
            return finish('native_motion_stop','정착 관측에서 정면선 이동 또는 회전과 R0 파지 유지 조건을 함께 확인하지 못했습니다.')
        if sim.observation_step == next_review:
            if not retain_anchor(next_review):
                return finish('native_grip_changed','R0 기존 파지와 R1 열린 상태를 확인하지 못했습니다.')
            next_review += CADENCE
            report['next_review_step'] = next_review
        publish()
