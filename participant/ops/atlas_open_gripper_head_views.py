"""Release both grippers and position the two public head-camera views."""

from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from participant.collection import atlas_skills
from participant.collection.boundary import validate_action
from participant.collection.checkpoint import verify_checkpoint
from participant.collection.replay_checkpoints import held_checkpoint_boundary
from participant.ops import atlas_branch, atlas_gate_practice as gates, atlas_plan_hold, atlas_restore_practice as practice
from participant.ops.atlas_r0_clockwise_rear_held import _head_bearing_error
from participant.ops.atlas_r1_face_wearer import _gripper_envelopes, _observed_envelope_gap
from participant.ops.atlas_r1_left_arm_view import MotionClearanceError, STEP_SECONDS, _rotate
from participant.ops.atlas_r1_release_retract_face import _angle, _bases, _targets
from participant.ops.atlas_shared_forward_held import _clearance


PHASE = 'open_gripper_head_views'
DUAL_REVERSE_PHASE = 'open_dual_reverse'
STEPS = 2
RELEASE_SETTLE = 10
CADENCE = 40
SIDE_TOLERANCE_DEG = 5.
HEADING_TOLERANCE_DEG = 4.
CAMERA_TARGETS = ('back_of_head', 'front_face')
# Public geometry is sampled and rounded to 0.1 mm by the shared clearance check.
MEASUREMENT_TOLERANCE_M = .0002


def release_candidate():
    command = np.zeros((2, 9), dtype=np.float32)
    command[:, 8] = -1.
    return validate_action(command, STEPS)


def open_jaws(obs):
    fingers = np.asarray(obs['joint_position'], dtype=float).reshape(2, 13)[:, -2:]
    return (atlas_skills.closed_grips(obs) == [False, False] and np.isfinite(fingers).all()
            and np.all(fingers > .35) and np.all(_targets(obs)[:, 5] >= .49))


def released_grips(obs):
    """Confirm open intent and targets without requiring a fixed finger angle."""
    targets = _targets(obs)[:, 5]
    fingers = np.asarray(obs['joint_position'], dtype=float).reshape(2, 13)[:, -2:]
    return (atlas_skills.closed_grips(obs) == [False, False] and np.isfinite(np.r_[targets, fingers.ravel()]).all()
            and np.all(targets >= .49))


def verify_open_detached_slot(slot):
    with np.load(slot, allow_pickle=False) as saved:
        if any(saved[f'r{i}_ctl'][-1] != 0. or int(saved[f'r{i}_grab_ci']) != -1
               or saved.get(f'r{i}_grab_idx', np.empty(0)).size for i in (0, 1)):
            raise ValueError('The native checkpoint does not confirm two open, detached grippers')


def _fixed_arms(obs, original):
    return np.allclose(_targets(obs)[:, :5], original, rtol=0., atol=1.e-5)


def _held_bases(obs, reference, robots):
    current = _bases(obs)
    return all(np.linalg.norm(current[i, :3] - reference[i, :3]) < .008
               and _angle(current[i, 3:], reference[i, 3:]) < 2. for i in robots)


def _native_open_checkpoint(folder, sim, obs, source_group, *, review_slot=False):
    step = sim.observation_step
    key = f'review-{step:06d}' if review_slot else f'open-head-views-{step:06d}'
    slot = folder / 'rollout/checkpoints' / key / f'slot_{key}.npz'
    if review_slot:
        record = atlas_branch.capture_review_slot(folder, sim, step, obs, source_group)
    else:
        with held_checkpoint_boundary(sim, step, obs, key, 'verify both open detached grippers'):
            saved = sim.dispatch('save_checkpoint', {'key': key})['checkpoint']
            receipt = verify_checkpoint(slot, source_group=source_group)
            if (saved != receipt or receipt['run_id'] != 'rollout' or receipt['key'] != key
                    or receipt['hold_id'] != key or receipt['observation_step'] != step
                    or receipt['episode_tick'] != step * 12 or receipt['slot_path'] != practice.out_path(slot)
                    or receipt['simulation_time_s'] != float(obs['simulation_time_s'])):
                raise ValueError('The open gripper checkpoint does not match the acknowledged frame')
        record = None
    verify_open_detached_slot(slot)
    return record


def alignment(geometry, obs, worker):
    center = np.asarray(geometry['center_world_xy'], dtype=float)
    rear = np.asarray(geometry['rear_world_xy'], dtype=float) - center
    base = _bases(obs)[worker]
    offset = base[:2] - center
    radius, separation = np.linalg.norm(offset), np.linalg.norm(rear)
    if (not np.isfinite(np.r_[center, rear, base]).all() or radius < .12 or separation < .1
            or not np.isclose(np.linalg.norm(base[3:]), 1., atol=.01)):
        raise ValueError('Public wearer, chair and camera pose do not define the requested view')
    radial = offset / radius
    target = (rear if worker == 0 else -rear) / separation
    cross = radial[0] * target[1] - radial[1] * target[0]
    return (radial, float(np.arctan2(cross, radial @ target)), _head_bearing_error(geometry, base))


def _project(obs, worker, movement, yaw):
    bases = _bases(obs).copy()
    base = bases[worker]
    base[:2] += movement
    w, x, y, z = base[3:]
    c, s = np.cos(yaw / 2), np.sin(yaw / 2)
    base[3:] = (c*w-s*z, c*x-s*y, c*y+s*x, c*z+s*w)
    return dict(obs, base_pose_world=bases)


def _check_clearance(geometry, obs, original, worker, *, retreat):
    margins, below = _clearance(geometry, obs)
    for robot, keys in below.items():
        for key in keys:
            previous = original[robot].get(key)
            if (key.startswith('base_') or previous is None or robot == f'r{worker}' and not retreat
                    or margins[robot][key] < previous - MEASUREMENT_TOLERANCE_M):
                raise MotionClearanceError('The open-gripper sweep lacks wearer, chair or robot clearance')
    centers, radii = _gripper_envelopes(obs)
    if np.linalg.norm(centers[0] - centers[1]) <= radii.sum():
        raise MotionClearanceError('The open gripper envelopes overlap')
    return margins


def candidate(geometry, obs, worker, scales, *, clearance_reference=None):
    """Plan a bounded retreat, lateral step or yaw with every other channel neutral."""
    if not open_jaws(obs):
        raise ValueError('Both grippers must be open before either chassis can move')
    linear_rate, angular_rate = scales['BASE_LINEAR_RATE'], scales['BASE_ANGULAR_RATE']
    if not (0. < linear_rate <= 1. and 0. < angular_rate <= 5.):
        raise ValueError('Native base rates are unavailable')
    radial, side_error, heading_error = alignment(geometry, obs, worker)
    margins, below = _clearance(geometry, obs)
    reference = clearance_reference or margins
    original = {robot: {key: max(margins[robot][key], reference[robot][key]) for key in keys}
                for robot, keys in below.items()}
    for keys in below.values():
        if any(key.startswith('base_') for key in keys):
            raise MotionClearanceError('A chassis is already inside a clearance floor')
    retreat = bool(below[f'r{worker}'])
    if retreat:
        stage, direction = 'retreat', radial
    elif abs(np.degrees(side_error)) > SIDE_TOLERANCE_DEG:
        stage = 'orbit'
        tangent = np.sign(side_error) * np.array([-radial[1], radial[0]])
        direction = tangent + .04 * radial
    elif abs(np.degrees(heading_error)) > HEADING_TOLERANCE_DEG:
        stage, direction = 'aim', None
    else:
        return None
    if direction is not None:
        basis = np.column_stack([_rotate(_bases(obs)[worker, 3:], axis)[:2] for axis in np.eye(3)[:2]])
        if not np.isfinite(basis).all() or abs(np.linalg.det(basis)) < .5:
            raise ValueError('The public base orientation cannot resolve this planar move')
        local = np.linalg.solve(basis, direction)
        local /= np.linalg.norm(local)
    duration = STEP_SECONDS * STEPS
    for speed in (.14, .08, .04):
        command = np.zeros((2, 9), dtype=np.float32)
        movement, yaw = np.zeros(2), 0.
        if direction is None:
            yaw = float(np.clip(heading_error, -speed * angular_rate * duration, speed * angular_rate * duration))
            command[worker, 2] = yaw / (angular_rate * duration)
        else:
            command[worker, :2] = speed * local
            movement = duration * linear_rate * (basis @ command[worker, :2])
        try:
            for fraction in (0., .35, .7, 1.05, 1.4):
                scene = _project(obs, worker, fraction * movement, fraction * yaw)
                predicted = _check_clearance(geometry, scene, original, worker, retreat=retreat)
            if retreat and not any(predicted[f'r{worker}'][key] > value + .0004
                                   for key, value in original[f'r{worker}'].items()):
                raise MotionClearanceError('The retreat does not improve the open gripper clearance')
        except MotionClearanceError:
            continue
        return validate_action(command, STEPS), dict(
            purpose=PHASE, motion_stage=stage, worker=worker, expected_grips=[False, False], steps=STEPS,
            movement_world_xy=movement.tolist(), yaw_deg=float(np.degrees(yaw)),
            target_side_error_deg=float(np.degrees(side_error)), heading_error_deg=float(np.degrees(heading_error)),
            predicted_clearance=predicted), original
    raise MotionClearanceError('No bounded step preserves the open-gripper clearance')


def _visual_review(folder, reviewer, obs, worker, plan):
    head, wrist = f'robot_{worker}_head', f'robot_{worker}_wrist'
    names = {'overview', head, wrist}
    properties = {
        'route': {'type': 'string', 'enum': ['clear', 'blocked', 'unclear']},
        'head_view': {'type': 'string', 'enum': [*CAMERA_TARGETS, 'off_axis', 'obscured', 'unclear']},
        'head_centered': {'type': 'boolean'},
        'evidence': {'type': 'string'},
    }
    schema = {'type': 'object', 'properties': properties, 'required': list(properties), 'additionalProperties': False}
    task = (f'Inspect the actual seated wearer, chair, robot bases, open jaws, entire reachable arm and fabric. '
            f'The expected view in {head} is {CAMERA_TARGETS[worker]}. Report it only if the anatomy is visible '
            'and directly viewed rather than side-on. If fabric obscures the anatomy, return obscured. '
            'Report whether the visible head is horizontally centered in that head image. ')
    if plan is not None:
        local = plan['local_base_command']
        task += (f'Assess the imminent R{worker} {plan["motion_stage"]}: local forward {local[0]:+.3f}, '
                 f'left {local[1]:+.3f}, and CCW yaw {local[2]:+.3f}; every other command is zero. '
                 'Only approve the path if the complete chassis and open arm sweep is visibly clear, or their '
                 'short retreat demonstrably increases existing clearance. Treat occlusion or uncertainty as unclear. ')
    with TemporaryDirectory(dir=folder) as temporary:
        _, public = gates.prepare_observation(obs, Path(temporary) / 'current')
        images = [image for image in public if image.stem in names]
        if {image.stem for image in images} != names:
            raise ValueError('The required public overview, head and wrist images are unavailable')
        result = reviewer.invoke(task + ' Image order: ' + ', '.join(image.stem for image in images), images, schema)
    decision = result['decision']
    if not decision.get('evidence', '').strip():
        raise ValueError('The public camera review supplied no scene evidence')
    return decision


def run(folder, source, sim, obs, report, actions, on_update, dispatch, *, reviewer):
    geometry = source['source_r0_rear_geometry']
    scales = practice.read(folder / 'rollout/run_metadata.json')['public_interface']['action_scales']
    source_slot = practice.OUT / Path(source['slot_path']).relative_to('/output')
    if atlas_skills.closed_grips(obs) != [True, True]:
        raise ValueError('The release requires the restored original closed grippers')
    fixed_arms = _targets(obs)[:, :5].copy()
    neutral = np.zeros((2, 9), dtype=np.float32)
    tracking = {'stage': 'release', 'native_open_verified': False, 'verified_views': {}}
    report.update(working_phase=PHASE, source_open_gripper_head_views=True,
                  open_gripper_head_views_tracking=tracking, next_review_step=CADENCE,
                  autonomous_active_transitions=0, autonomous_neutral_transitions=0)
    checked, notes_by_frame = set(), {}

    def publish():
        practice.write(folder / 'actions.json', actions)
        gates.write_report(folder, report, on_update)

    def finish(cause, evidence, status='uncertain'):
        r0, r1 = atlas_skills.closed_grips(obs)
        report.update(closure_reason=f'{PHASE}_{cause}', closure_evidence=evidence,
                      terminal_r0_gripper_closed=r0, terminal_r1_gripper_closed=r1)
        publish()
        return status

    def pulse(command, plan, settle):
        nonlocal obs
        practice.check_window()
        item = dict(index=len(actions), start_step=sim.observation_step, phase=PHASE, operator_authorized=True,
                    model=None, effort=None, decision=plan)
        actions.append(item)
        report.update(activity='executing_action', decision_count=len(actions))
        publish()
        moved, active = dispatch(sim, command, STEPS, report, item, settling=False)
        obs = moved
        if not active:
            raise RuntimeError('The open-gripper positioning action was not acknowledged')
        obs, active = dispatch(sim, neutral, settle, report, item, settling=True)
        if not active:
            raise RuntimeError('The open-gripper positioning settle was not acknowledged')
        report['autonomous_active_transitions'] += STEPS
        report['autonomous_neutral_transitions'] += settle
        return moved, item

    def review(worker, plan):
        report.update(activity='independent_review', working_robot=worker)
        publish()
        decision = _visual_review(folder, reviewer, obs, worker, plan)
        report['reviewer_calls'] = report.get('reviewer_calls', 0) + 1
        tracking['last_visual_review'] = dict(decision, worker=worker, step=sim.observation_step)
        return decision

    def operator_note():
        notes = atlas_plan_hold.live_frame_notes(folder, sim.observation_step, checked=checked, valid=notes_by_frame)
        if notes:
            report['operator_plan_feedback'] = notes[-1]
            return notes[-1]['observation']
        return None

    release_base = _bases(obs).copy()
    try:
        if note := operator_note():
            return finish('operator_feedback', note, 'operator_feedback')
        atlas_branch.check_native_attachments(folder, sim, obs, source['source_group'], source_slot, [256, 256])
        moved, release = pulse(release_candidate(), dict(purpose=PHASE, motion_stage='release', workers=[0, 1],
                                                         steps=STEPS, expected_grips=[False, False]), RELEASE_SETTLE)
        if any(not _fixed_arms(scene, fixed_arms) or not _held_bases(scene, release_base, (0, 1))
               for scene in (moved, obs)) or not open_jaws(obs):
            return finish('release_unconfirmed', '두 차체와 팔이 고정된 상태에서 양쪽 집게가 열린 것을 확인하지 못했습니다.')
        _native_open_checkpoint(folder, sim, obs, source['source_group'])
        tracking.update(native_open_verified=True, release_step=sim.observation_step)
        release['measured_motion'] = {'gripper_commands_closed': [False, False], 'native_latch_counts': [0, 0]}
        publish()
        last_native_check = sim.observation_step
        clearance_reference, _ = _clearance(geometry, obs)

        for worker in (0, 1):
            last_visual_step, last_stage = None, None
            stationary_bases = _bases(obs).copy()
            while True:
                practice.check_window()
                if note := operator_note():
                    return finish('operator_feedback', note, 'operator_feedback')
                step = sim.observation_step
                if not _fixed_arms(obs, fixed_arms) or not open_jaws(obs):
                    return finish('native_fixed_state_changed', '양쪽 열린 집게 또는 고정 팔 목표가 바뀌었습니다.')
                report['working_robot'] = worker
                _, side, heading = alignment(geometry, obs, worker)
                tracking.update(target=CAMERA_TARGETS[worker], side_error_deg=float(np.degrees(side)),
                                heading_error_deg=float(np.degrees(heading)))
                selected = candidate(geometry, obs, worker, scales, clearance_reference=clearance_reference)
                if selected is None:
                    tracking['stage'] = 'verifying_view'
                    verdict = review(worker, None)
                    if verdict['head_view'] != CAMERA_TARGETS[worker] or verdict['head_centered'] is not True:
                        return finish('view_unconfirmed', verdict['evidence'])
                    if last_native_check != step:
                        _native_open_checkpoint(folder, sim, obs, source['source_group'])
                        last_native_check = step
                    tracking['verified_views'][str(worker)] = dict(view=verdict['head_view'], step=step,
                                                                    evidence=verdict['evidence'])
                    publish()
                    break

                command, plan, original = selected
                stage = plan['motion_stage']
                tracking['stage'] = stage
                if stage != last_stage or last_visual_step is None or step - last_visual_step >= CADENCE:
                    verdict = review(worker, dict(plan, local_base_command=command[worker, :3].tolist()))
                    if verdict['route'] != 'clear':
                        return finish('visual_route_unconfirmed', verdict['evidence'])
                    last_visual_step, last_stage = step, stage

                before = obs
                moved, item = pulse(command, plan, gates.SETTLE)
                if any(not _fixed_arms(scene, fixed_arms) or not open_jaws(scene) or
                       not _held_bases(scene, stationary_bases, (1 - worker,)) for scene in (moved, obs)):
                    return finish('native_fixed_state_changed', '열린 집게, 고정 팔 또는 상대 차체 자세를 유지하지 못했습니다.')
                for scene in (moved, obs):
                    observed = _check_clearance(geometry, scene, original, worker, retreat=stage == 'retreat')
                if _observed_envelope_gap(before, moved, obs) <= 0.:
                    raise MotionClearanceError('Observed open gripper sweeps overlap')
                _, next_side, next_heading = alignment(geometry, obs, worker)
                displacement = _bases(obs)[worker, :2] - _bases(before)[worker, :2]
                if stage == 'aim':
                    progress = abs(heading) - abs(next_heading) > .0003 and np.linalg.norm(displacement) < .006
                elif stage == 'orbit':
                    progress = abs(side) - abs(next_side) > .00015
                else:
                    progress = any(observed[f'r{worker}'][key] > value + .0002 for key, value in original[f'r{worker}'].items())
                item['measured_motion'] = dict(verified_direction=bool(progress), measured_clearance=observed,
                                               side_error_deg=float(np.degrees(next_side)),
                                               heading_error_deg=float(np.degrees(next_heading)))
                if not progress:
                    return finish('native_motion_unconfirmed', '정착 관측에서 선택한 한쪽 차체의 진전을 확인하지 못했습니다.')
                clearance_reference = {robot: {key: max(value, clearance_reference[robot][key])
                                               for key, value in margins.items()}
                                       for robot, margins in observed.items()}
                if sim.observation_step == report['next_review_step']:
                    record = _native_open_checkpoint(folder, sim, obs, source['source_group'], review_slot=True)
                    item['review_slot'] = record
                    report.setdefault('review_slots', []).append(record)
                    last_native_check = sim.observation_step
                    report['next_review_step'] += CADENCE
                publish()
    except practice.WindowClosed:
        raise
    except (KeyError, OSError, RuntimeError, ValueError, np.linalg.LinAlgError) as exc:
        return finish('verification_stopped', str(exc))

    tracking['stage'] = 'complete'
    return finish('views_verified', '두 집게가 열린 상태에서 R0 뒤통수 정면과 R1 얼굴 정면을 영상으로 확인했습니다.', 'completed')


def _reverse_axes(geometry, obs):
    bases = _bases(obs)
    if not np.isfinite(bases).all() or not np.allclose(np.linalg.norm(bases[:, 3:], axis=1), 1., atol=.01):
        raise ValueError('The two public base poses do not resolve straight reverse axes')
    axes = np.asarray([-_rotate(base[3:], np.array([1., 0., 0.]))[:2] for base in bases])
    radial = bases[:, :2] - np.asarray(geometry['center_world_xy'])
    spacing = bases[0, :2] - bases[1, :2]
    if (not np.isfinite(radial).all() or np.any(np.linalg.norm(axes, axis=1) < .95)
            or np.any(np.sum(radial * axes, axis=1) <= 0.)
            or min(float(spacing @ axes[0]), float(-spacing @ axes[1])) <= 0.):
        raise MotionClearanceError('Both reverse axes must move away from the wearer and from the other chassis')
    return axes


def dual_reverse_candidate(geometry, obs, scales, *, clearance_reference=None):
    if not released_grips(obs):
        raise ValueError('Both grippers must stay released throughout the two-base reverse')
    speed_scale = scales['BASE_LINEAR_RATE'] * STEP_SECONDS * STEPS
    if not 0. < scales['BASE_LINEAR_RATE'] <= 1.:
        raise ValueError('The native planar base rate is invalid')
    axes = _reverse_axes(geometry, obs)
    margins, below = _clearance(geometry, obs)
    reference = clearance_reference or margins
    originals = {robot: {key: max(margins[robot][key], reference[robot][key]) for key in keys}
                 for robot, keys in below.items()}
    for speed in (.08, .04):
        movement = speed * speed_scale * axes
        predicted = None
        try:
            # Each base may accelerate faster than the other. Check both sweep fractions independently.
            for f0 in (0., .35, .7, 1.05, 1.4):
                for f1 in (0., .35, .7, 1.05, 1.4):
                    poses = _bases(obs).copy()
                    poses[:, :2] += movement * np.array([f0, f1])[:, None]
                    scene = dict(obs, base_pose_world=poses)
                    sample = _check_clearance(geometry, scene, originals, None, retreat=True)
                    if predicted is None:
                        predicted = sample
                    else:
                        predicted = {robot: {key: min(value, predicted[robot][key]) for key, value in row.items()}
                                     for robot, row in sample.items()}
            nominal = _bases(obs).copy()
            nominal[:, :2] += movement
            end = _check_clearance(geometry, dict(obs, base_pose_world=nominal), originals, None, retreat=True)
            if any(end[robot][key] <= value for robot, row in originals.items() for key, value in row.items()):
                raise MotionClearanceError('The planned reverse does not increase each initial below-floor clearance')
        except MotionClearanceError:
            continue
        command = np.zeros((2, 9), dtype=np.float32)
        command[:, 0] = -speed
        return validate_action(command, STEPS), dict(
            purpose=DUAL_REVERSE_PHASE, motion_stage='reverse', workers=[0, 1], steps=STEPS,
            expected_grips=[False, False], movement_world_xy=movement.tolist(), predicted_clearance=predicted), originals
    raise MotionClearanceError('No bounded simultaneous straight reverse preserves the swept clearance')


def _reverse_visual_review(folder, reviewer, obs, plan):
    properties = {'route': {'type': 'string', 'enum': ['clear', 'blocked', 'unclear']}, 'evidence': {'type': 'string'}}
    schema = {'type': 'object', 'properties': properties, 'required': list(properties), 'additionalProperties': False}
    prompt = ('Use all five public cameras to corroborate a short simultaneous straight reverse, each chassis along '
              'its own backward axis. Both jaws are commanded open and native cloth attachments are absent. '
              'The numerical candidate increases each chassis distance from the wearer and their mutual separation. '
              'Look for a chair, leg, table, other robot, or cloth snag that could lie in either swept corridor. '
              'Release can be correct even when fabric still hangs over the wearer; this is a retreat, with no '
              'requirement to see the face or back of head. Combine the visible movement corridors and held open '
              'arm positions across the overview, both head views and both wrists. Do not claim that a clipped '
              'or occluded area is visible. Return clear only if the visible evidence corroborates the outward '
              'withdrawal and supports both short corridors. Return unclear if a plausible obstruction cannot '
              'be excluded. Give concise scene-specific evidence. Proposed world XY displacements in metres: '
              f'{plan["movement_world_xy"]}.')
    with TemporaryDirectory(dir=folder) as temporary:
        _, images = gates.prepare_observation(obs, Path(temporary) / 'current')
        if len(images) != 5:
            raise ValueError('All five public camera views are required for the reverse path review')
        result = reviewer.invoke(prompt + ' Image order: ' + ', '.join(image.stem for image in images), images, schema)
    decision = result['decision']
    if not decision.get('evidence', '').strip():
        raise ValueError('The public camera review supplied no reverse-route evidence')
    return decision


def run_dual_reverse(folder, source, sim, obs, report, actions, on_update, dispatch, *, reviewer):
    geometry = source['source_r0_rear_geometry']
    scales = practice.read(folder / 'rollout/run_metadata.json')['public_interface']['action_scales']
    source_slot = practice.OUT / Path(source['slot_path']).relative_to('/output')
    verify_open_detached_slot(source_slot)
    if not released_grips(obs):
        raise ValueError('The restored left and right jaws must already be released')
    fixed_arms = _targets(obs)[:, :5].copy()
    start_bases = _bases(obs).copy()
    reverse_axes = _reverse_axes(geometry, obs)
    cross_axes = np.column_stack((-reverse_axes[:, 1], reverse_axes[:, 0]))
    center = np.asarray(geometry['center_world_xy'])
    neutral = np.zeros((2, 9), dtype=np.float32)
    tracking = {'stage': 'verifying_release', 'native_open_verified': False, 'reverse_mm': [0., 0.]}
    report.update(working_phase=DUAL_REVERSE_PHASE, working_robots=[0, 1], source_open_dual_reverse=True,
                  r0_rear_geometry=geometry, open_dual_reverse_tracking=tracking, next_review_step=CADENCE,
                  autonomous_active_transitions=0, autonomous_neutral_transitions=0)
    checked, notes_by_frame = set(), {}
    reference, _ = _clearance(geometry, obs)

    def publish():
        practice.write(folder / 'actions.json', actions)
        gates.write_report(folder, report, on_update)

    def finish(cause, evidence, status='uncertain'):
        r0, r1 = atlas_skills.closed_grips(obs)
        report.update(closure_reason=f'{DUAL_REVERSE_PHASE}_{cause}', closure_evidence=evidence,
                      terminal_r0_gripper_closed=r0, terminal_r1_gripper_closed=r1)
        publish()
        return status

    try:
        practice.check_window()
        _native_open_checkpoint(folder, sim, obs, source['source_group'])
        tracking.update(stage='reverse', native_open_verified=True, native_latch_counts=[0, 0])
        last_review_step = None
        while True:
            practice.check_window()
            step = sim.observation_step
            notes = atlas_plan_hold.live_frame_notes(folder, step, checked=checked, valid=notes_by_frame)
            if notes:
                report['operator_plan_feedback'] = notes[-1]
                return finish('operator_feedback', notes[-1]['observation'], 'operator_feedback')
            if not _fixed_arms(obs, fixed_arms):
                return finish('native_fixed_state_changed', '고정된 팔 목표가 바뀌었습니다.')
            command, plan, original = dual_reverse_candidate(geometry, obs, scales, clearance_reference=reference)
            if last_review_step is None or step - last_review_step >= CADENCE:
                report['activity'] = 'independent_review'
                publish()
                decision = _reverse_visual_review(folder, reviewer, obs, plan)
                report['reviewer_calls'] = report.get('reviewer_calls', 0) + 1
                tracking['last_visual_review'] = dict(decision, step=step)
                if decision['route'] != 'clear':
                    return finish('visual_route_unconfirmed', decision['evidence'])
                last_review_step = step
            practice.check_window()
            item = dict(index=len(actions), start_step=step, phase=DUAL_REVERSE_PHASE, operator_authorized=True,
                        model=None, effort=None, decision=plan)
            actions.append(item)
            report.update(activity='executing_action', decision_count=len(actions))
            publish()
            before = obs
            obs, active = dispatch(sim, command, STEPS, report, item, settling=False)
            if not active:
                return finish('native_environment_stop', '동시 후진 동작이 끝까지 승인되지 않았습니다.')
            moved = obs
            obs, active = dispatch(sim, neutral, gates.SETTLE, report, item, settling=True)
            if not active:
                return finish('native_environment_stop', '중립 정착 동작이 끝까지 승인되지 않았습니다.')
            report['autonomous_active_transitions'] += STEPS
            report['autonomous_neutral_transitions'] += gates.SETTLE
            for scene, issued in ((moved, command), (obs, neutral)):
                if (not _fixed_arms(scene, fixed_arms) or not released_grips(scene)
                        or not np.allclose(np.asarray(scene['previous_action']).reshape(2, 9), issued, rtol=0., atol=1.e-7)):
                    return finish('native_fixed_state_changed', '집게, 팔 또는 명령 채널이 승인한 상태에서 벗어났습니다.')
                observed = _check_clearance(geometry, scene, original, None, retreat=True)
            if _observed_envelope_gap(before, moved, obs) <= 0.:
                raise MotionClearanceError('The observed two gripper sweeps overlap')
            bases = _bases(obs)
            previous = _bases(before)
            delta = bases[:, :2] - start_bases[:, :2]
            progress = np.sum((bases[:, :2] - previous[:, :2]) * reverse_axes, axis=1)
            total = np.sum(delta * reverse_axes, axis=1)
            cross_track = np.sum(delta * cross_axes, axis=1)
            yaw_drift = [_angle(initial[3:], current[3:]) for initial, current in zip(start_bases, bases, strict=True)]
            radial_gain = np.linalg.norm(bases[:, :2] - center, axis=1) - np.linalg.norm(previous[:, :2] - center, axis=1)
            separation_gain = np.linalg.norm(bases[0, :2] - bases[1, :2]) - np.linalg.norm(previous[0, :2] - previous[1, :2])
            clearance_gain = {robot: {key: observed[robot][key] - value for key, value in row.items()}
                              for robot, row in original.items()}
            verified = (np.all(progress > 0.) and np.all(radial_gain > 0.) and separation_gain > 0.
                        and np.max(np.abs(cross_track)) < .010 and max(yaw_drift) < 2.
                        and all(value > 0. for row in clearance_gain.values() for value in row.values()))
            tracking['reverse_mm'] = (1000. * total).round(3).tolist()
            item['measured_motion'] = dict(verified_direction=bool(verified), reverse_mm=tracking['reverse_mm'],
                                           pulse_reverse_mm=(1000. * progress).round(3).tolist(),
                                           wearer_separation_gain_mm=(1000. * radial_gain).round(3).tolist(),
                                           base_separation_gain_mm=round(1000. * separation_gain, 3),
                                           cross_track_mm=(1000. * cross_track).round(3).tolist(),
                                           yaw_drift_deg=yaw_drift, measured_clearance=observed,
                                           below_floor_gain_mm={robot: {key: round(1000. * value, 3) for key, value in row.items()}
                                                                for robot, row in clearance_gain.items()})
            if not verified:
                return finish('native_motion_unconfirmed', '두 차체의 직선 후진과 이격 증가를 함께 확인하지 못했습니다.')
            reference = {robot: {key: max(value, reference[robot][key]) for key, value in margins.items()}
                         for robot, margins in observed.items()}
            boundary = sim.observation_step
            if boundary == STEPS + gates.SETTLE:
                _native_open_checkpoint(folder, sim, obs, source['source_group'])
            if boundary == report['next_review_step']:
                record = _native_open_checkpoint(folder, sim, obs, source['source_group'], review_slot=True)
                item['review_slot'] = record
                report.setdefault('review_slots', []).append(record)
                report['next_review_step'] += CADENCE
            publish()
    except practice.WindowClosed:
        raise
    except (KeyError, OSError, RuntimeError, ValueError, np.linalg.LinAlgError) as exc:
        return finish('verification_stopped', str(exc))
