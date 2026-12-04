"""Reconstruct Atlas 243's selected transition 60 and verify a fresh restore."""

import os
from pathlib import Path

import h5py
import numpy as np

from participant.collection.checkpoint import verify_checkpoint
from participant.collection.validate_capture import validate_capture
from participant.ops import (
    atlas_branch, atlas_branch_campaign as campaign, atlas_branch_source as sources,
    atlas_restore_practice as practice, atlas_review_slot_source as periodic,
)
from participant.ops.atlas_evidence_hash import reuse_evidence_hashes, sha256
from participant.ops.atlas_r1_counterclockwise_operator_source import _verify_stop, _verify_terminal
from participant.ops.atlas_reconstruct_front_orbit import capture_evidence
from participant.ops.atlas_reconstruct_r1_grasp import compare, native_obs, qualifies, verify_initial
from participant.ops.atlas_recorded_terminal import matches_native_settle
from participant.ops.atlas_shared_forward_held import SPEED


RUN, TARGET, LANE = 'atlas-demo0243-a01', 'atlas-demo0245-a01', 'atlas-replay-234'
STEP, ANCHOR_STEP = 60, 40
REPLAY_STEPS = STEP - ANCHOR_STEP
DIRECTORY = Path('atlas-branches/reconstructed/243-step-000060')
KEY = 'reconstructed-243-step-000060'
COLD_KEY = 'verified-243-step-000060'
COUNTS = [256, 256]
EXPECTED_GRIPS = (True, True)
STOP = dict(
    operator_note_id='dc62d826eec31647568fd48f69163f0e295e5da99b45f687abe77907366ab031',
    operator_note_step=96,
    previous_terminal_step=100,
    previous_terminal_sha256='28d35a41d4622814be4bf2b4eb9dc85880d404e02da429515fb7c1fb6d6e7cf8',
)
ANCHOR_HASH = '1214a5fa4cd2f5067c7a83041bd64e9ce6a7143431f64ebe4bbc64bc85809ded'


def original(out):
    donor = out/'atlas-continuations'/RUN
    capture = donor/'rollout'
    report_path, actions_path, frame = donor/'report.json', donor/'actions.json', donor/'frames/000060.jpg'
    report, actions = practice.read(report_path), practice.read(actions_path)
    parent_relative = campaign.R0_BACK_R1_FORWARD_SOURCES[RUN]['path']
    parent_path = out/parent_relative
    parent = sources.read_source(parent_path)
    parent_hash, actions_hash = sha256(parent_path), sha256(actions_path)
    total = report.get('acknowledged_steps')
    source_check = report.get('source_check') or {}
    if (report.get('run_id') != RUN or report.get('branch_lane') != 'left' or report.get('source_group') != sources.ORIGIN
            or report.get('source_r0_back_r1_forward') is not True or report.get('activity') != 'closed'
            or report.get('capture_qc') is not True or report.get('error') or report.get('status') != 'operator_feedback'
            or report.get('closure_reason') != 'r0_back_r1_forward_operator_feedback'
            or total != STOP['previous_terminal_step'] or any(s['step'] == STEP for s in report.get('review_slots', []))
            or report.get('parent_source') != parent_relative or report.get('parent_source_sha256') != parent_hash
            or report.get('source_identity_sha256') != parent_hash or report.get('actions_sha256') != actions_hash
            or source_check.get('review_kind') != 'r0_back_r1_forward_native_restore'
            or source_check.get('verdict') != 'native_pose_and_jaws_match'
            or parent.get('target_run') != RUN or parent.get('source_r0_back_r1_forward') is not True
            or (report.get('source_run'), report.get('source_step'), report.get('source_slot_sha256'))
                != (parent['source_run'], parent['source_step'], parent['slot_sha256'])
            or parent.get('source_r0_rear_geometry') != report.get('r0_rear_geometry')
            or any(path.resolve() != path for path in (report_path, actions_path, frame))):
        raise ValueError('Atlas 243 reproduction requires the complete authorized original and its exact stop')
    note_path = _verify_stop(out, donor, report, STOP, STEP, total)
    end_slot, terminal_path = _verify_terminal(out, donor, report, STOP, total)
    records = [item for item in report.get('review_slots', ()) if item.get('step') == ANCHOR_STEP]
    if len(records) != 1 or records[0]['slot_sha256'] != ANCHOR_HASH:
        raise ValueError('Atlas 243 reproduction requires its pinned 40-transition checkpoint')
    record = records[0]
    members = atlas_branch.review_slot_members(out, RUN, sources.ORIGIN, record)
    anchor = next(path for path in members if path.suffix == '.npz')
    original_slot = out/Path(parent['slot_path']).relative_to('/output')
    for slot in (anchor, end_slot):
        periodic.verify_r1_holding_attachments(slot, original_slot, COUNTS)
    native_capture = capture_evidence(capture, total)

    with h5py.File(capture/'policy.hdf5', 'r') as policy:
        episode = policy['data/demo_0']
        native = episode['actions'][ANCHOR_STEP:STEP]
        if (len(episode['actions']) != total or len(native) != REPLAY_STEPS
                or not np.array_equal(native, episode['next_obs/previous_action'][ANCHOR_STEP:STEP])):
            raise ValueError('Atlas 243 controller actions differ from their native acknowledgements')
        command = np.zeros((2,9), dtype=native.dtype)
        command[:,0] = [-SPEED, SPEED]
        by_start = {action['start_step']: action for action in actions}
        for start in range(ANCHOR_STEP, STEP, 4):
            action = by_start[start]
            if (action.get('phase') != 'r0_back_r1_forward' or action.get('operator_authorized') is not True
                    or (action.get('action_end_step'), action.get('settled_step')) != (start+2, start+4)
                    or not np.array_equal(np.asarray(action['applied_action'], dtype=native.dtype), command)
                    or not matches_native_settle(episode, action, start, start+2, start+4, expected_grips=EXPECTED_GRIPS)):
                raise ValueError('Replay interval differs from the recorded opposing base commands')
        start_obs = native_obs(episode['next_obs'], ANCHOR_STEP-1)
        finish_obs = native_obs(episode['next_obs'], STEP-1)
        if start_obs['simulation_time_s'] != record['simulation_time_s']:
            raise ValueError('Atlas 243 checkpoint and trajectory identify different clocks')

    return dict(schema='phyrc-atlas-selected-native-replay-v1', source_run=RUN, source_step=STEP, anchor_step=ANCHOR_STEP,
                replay_steps=REPLAY_STEPS, source_slot=practice.out_path(anchor),
                source_slot_sha256=record['slot_sha256'], source_slot_receipt_sha256=record['receipt_sha256'],
                parent_source=parent_relative, parent_source_sha256=parent_hash,
                source_frame=frame.relative_to(out).as_posix(), source_frame_sha256=sha256(frame),
                source_report_sha256=sha256(report_path), source_actions_sha256=actions_hash,
                source_operator_stop_note=STOP['operator_note_id'], source_operator_stop_note_sha256=sha256(note_path),
                terminal_record=terminal_path.relative_to(out).as_posix(), terminal_record_sha256=sha256(terminal_path),
                native_capture=native_capture, anchor_observation=start_obs, original_observation=finish_obs,
                commands=native.reshape(REPLAY_STEPS,2,9).tolist()), parent


def _prepare():
    os.environ['PHYRC_ATLAS_AUTOMATIC_PRACTICE'] = '1'
    practice.check_window()
    room = practice.resources()
    if not practice.has_headroom(room):
        raise RuntimeError('Insufficient GPU or memory headroom for isolated Atlas 243 replay')
    practice.prepare(room['uuid'], lane_name=LANE)


def _save(sim, key, step, obs):
    held = sim.dispatch('hold', {'hold_id':key, 'reason':'Verify selected Atlas 243 transition 60'})
    if (held.get('held') is not True or held.get('hold_id') != key or sim.observation_step != step
            or float(held['observation']['simulation_time_s']) != float(obs['simulation_time_s'])):
        raise RuntimeError('Checkpoint hold changed the requested native boundary')
    return sim.dispatch('save_checkpoint', {'key':key})['checkpoint']


def _slot(folder, label, key):
    return folder/label/'checkpoints'/key/f'slot_{key}.npz'


def replay():
    folder = practice.OUT/DIRECTORY
    with reuse_evidence_hashes():
        recipe, _ = original(practice.OUT)
    _prepare()
    folder.mkdir(parents=True, exist_ok=False)
    sources.put_new(folder/'recipe.json', recipe)
    with practice.simulation(folder, 'replay', sources.ORIGIN, REPLAY_STEPS+4,
                             ('--initial-slot',recipe['source_slot']), guided=True,
                             prompt='Isolated Atlas 243 restoration from 20 archived controller actions.') as (sim, obs):
        for offset in range(0, REPLAY_STEPS, 2):
            practice.check_window()
            result = sim.dispatch('act', {'action':recipe['commands'][offset], 'steps':2})
            if not result.get('active') or sim.observation_step != offset+2:
                raise RuntimeError('Native Atlas 243 replay missed its requested boundary')
            obs = result['observation']
        practice.panel(folder, 'replayed.jpg', obs, REPLAY_STEPS)
        receipt = _save(sim, KEY, REPLAY_STEPS, obs)
    practice.write(folder/'replay/validation.json', validate_capture(folder/'replay'))
    return receipt


def _verify_result(folder, label, key, steps, commands, source, source_hash, source_receipt_hash):
    capture = folder/label
    quality = capture_evidence(capture, steps)
    verify_initial(capture, source, source_hash, source_receipt_hash)
    slot = _slot(folder, label, key)
    receipt = verify_checkpoint(slot, source_group=sources.ORIGIN)
    with h5py.File(capture/'policy.hdf5','r') as policy:
        episode = policy['data/demo_0']
        native = episode['actions'][:]
        first = native_obs(episode['obs'],0)
        last = native_obs(episode['next_obs'],-1)
        if (native.shape != (steps,18) or not np.array_equal(native, episode['next_obs/previous_action'][:])
                or not np.array_equal(native.reshape(steps,2,9), commands)
                or not np.all(episode['next_obs/gripper_close_command'][:] == EXPECTED_GRIPS)):
            raise ValueError('Isolated acquisition differs from its required actions and two closed jaws')
    if (receipt['run_id'] != label or receipt['key'] != key or receipt['hold_id'] != key
            or receipt['observation_step'] != steps or receipt['episode_tick'] != steps*12
            or receipt['slot_path'] != practice.out_path(slot)
            or receipt['simulation_time_s'] != last['simulation_time_s'] or receipt['world_time_s'] != last['simulation_time_s']
            or abs(last['simulation_time_s']-first['simulation_time_s']-steps/20) > 1.e-6):
        raise ValueError('Saved Atlas 243 receipt differs from the independently acknowledged boundary')
    anchor = practice.OUT/Path(source).relative_to('/output')
    periodic.verify_r1_holding_attachments(slot, anchor, COUNTS)
    return dict(receipt=receipt, receipt_hash=sha256(slot.parent/'receipt.json'), first=first, last=last, quality=quality)


def _pose_comparison(before, after):
    drift = compare(before, after)
    joints = np.abs(np.asarray(after['joint_position']).reshape(2,13)
                    - np.asarray(before['joint_position']).reshape(2,13))
    # The final two coordinates are finger deflection under cloth load.
    drift['arm_joint_position_max_abs'] = joints[:,3:11].max(axis=1).tolist()
    drift['finger_joint_position_max_abs_rad'] = joints[:,11:].max(axis=1).tolist()
    return drift


def _qualifies(drift):
    # Match the native reset's measured-finger tolerance while retaining exact
    # commanded jaw targets and using checkpoint memberships to prove both holds.
    return qualifies(drift) and max(drift['finger_joint_position_max_abs_rad']) <= .03


def _verify_replay(folder, recipe):
    result = _verify_result(folder, 'replay', KEY, REPLAY_STEPS, recipe['commands'], recipe['source_slot'],
                            recipe['source_slot_sha256'], recipe['source_slot_receipt_sha256'])
    result['drift'] = _pose_comparison(recipe['original_observation'], result['last'])
    if not _qualifies(result['drift']):
        raise ValueError(f"Atlas 243 selected boundary replay differs from the native pose: {result['drift']}")
    return result


def cold():
    folder = practice.OUT/DIRECTORY
    with reuse_evidence_hashes():
        recipe, _ = original(practice.OUT)
        result = _verify_replay(folder, recipe)
    print('Original to replay:', result['drift'], flush=True)
    _prepare()
    with practice.simulation(folder, 'cold', sources.ORIGIN, 6,
                             ('--initial-slot',result['receipt']['slot_path']), guided=True,
                             prompt='Verify the reconstructed Atlas 243 boundary in an independent simulator.') as (sim, obs):
        practice.panel(folder, 'restored.jpg', obs, 0)
        neutral = sim.dispatch('act', {'action':np.zeros((2,9)).tolist(), 'steps':2})
        if not neutral.get('active') or sim.observation_step != 2:
            raise RuntimeError('Independent restore missed the two neutral transitions')
        settled = neutral['observation']
        practice.panel(folder, 'settled.jpg', settled, 2)
        _save(sim, COLD_KEY, 2, settled)
    practice.write(folder/'cold/validation.json', validate_capture(folder/'cold'))


def descriptor(out):
    folder = out/DIRECTORY
    recipe_path = folder/'recipe.json'
    recipe, parent = original(out)
    if recipe != practice.read(recipe_path):
        raise ValueError('Frozen Atlas 243 replay recipe differs from the original native evidence')
    replayed = _verify_replay(folder, recipe)
    saved = replayed['receipt']
    restored = _verify_result(folder, 'cold', COLD_KEY, 2, np.zeros((2,2,9)), saved['slot_path'],
                              saved['slot_sha256'], replayed['receipt_hash'])
    comparisons = dict(original_to_replay=replayed['drift'],
                       original_to_cold=_pose_comparison(recipe['original_observation'], restored['first']),
                       replay_to_cold=_pose_comparison(replayed['last'], restored['first']),
                       cold_to_settle=_pose_comparison(restored['first'], restored['last']))
    if not all(_qualifies(drift) for drift in comparisons.values()):
        raise ValueError(f"Atlas 243 independent restore exceeds the recorded pose tolerances: {comparisons}")
    native = recipe['native_capture']
    evidence = {key:recipe[key] for key in ('source_frame','source_frame_sha256','source_report_sha256',
                'source_actions_sha256','parent_source','parent_source_sha256','source_operator_stop_note',
                'source_operator_stop_note_sha256','terminal_record','terminal_record_sha256')}
    inherited = {key:parent[key] for key in ('source_gate','source_r0_rear_geometry','wrist_levels',
                 'garment_entry_levels','forearm_positions','covered_white_stripes','last_draw_side')}
    cold_saved = restored['receipt']
    return dict(schema=sources.SCHEMA, kind='recorded_terminal', reconstructed_source=True, operator_selected=True,
                terminal_continuity=False, physically_verified_end=False, original_fresh_evaluation=False,
                exact_historical_physics=False, post_action_review_pending=False, recheck_terminal_support=False,
                target_run=TARGET, branch_lane='left', source_group=sources.ORIGIN, source_run=RUN,
                source_step=STEP, slot_observation_step=REPLAY_STEPS, source_display_step=STEP, display_step_offset=0,
                r0_autonomous_review=True, r0_crown_continue=True, r0_approach_and_lower=True, anchor_robot=0,
                source_guidance_phase=campaign.R1_VERTICAL_YELLOW_GRASP_PHASE, source_r1_vertical_yellow_grasp=True,
                source_r1_release_r0_back=True, reference_pose=practice.recorded_pose(restored['first']),
                simulation_time_s=saved['simulation_time_s'],
                reference_review=dict(review_kind='reconstructed_native_boundary',native_pose_and_jaws_match=True),
                source_validation_sha256=native['validation_sha256'], source_policy_sha256=native['policy_sha256'],
                source_audit_sha256=native['audit_sha256'], slot_path=saved['slot_path'],
                slot_sha256=saved['slot_sha256'], slot_receipt_sha256=replayed['receipt_hash'],
                source_reconstruction=dict(recipe_sha256=sha256(recipe_path), native_latch_counts=COUNTS,
                                           anchor_step=ANCHOR_STEP, replay_steps=REPLAY_STEPS,
                                           pose_drift=replayed['drift'], comparisons=comparisons,
                                           replay_qc=replayed['quality'], cold_qc=restored['quality'],
                                           cold_checkpoint=dict(slot_path=cold_saved['slot_path'],
                                                                slot_sha256=cold_saved['slot_sha256'],
                                                                slot_receipt_sha256=restored['receipt_hash']),
                                           frames_sha256={name:sha256(folder/name) for name in
                                                          ('replayed.jpg','restored.jpg','settled.jpg')},
                                           metadata_sha256={label:sha256(folder/label/'run_metadata.json')
                                                            for label in ('replay','cold')},
                                           capture_sha256={label:sha256(folder/label/'capture.json')
                                                           for label in ('replay','cold')}),
                **inherited, **evidence)


def freeze():
    with reuse_evidence_hashes():
        return sources.put_new(practice.OUT/DIRECTORY/'source.json', descriptor(practice.OUT))
