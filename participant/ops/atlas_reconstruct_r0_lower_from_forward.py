"""Reconstruct Atlas 256's transition 20 and verify an independent restore."""

from pathlib import Path

import h5py
import numpy as np

from participant.collection.checkpoint import verify_checkpoint
from participant.collection.validate_capture import validate_capture
from participant.ops import atlas_branch_campaign as campaign, atlas_branch_source as sources
from participant.ops import atlas_restore_practice as practice
from participant.ops.atlas_evidence_hash import reuse_evidence_hashes, sha256
from participant.ops.atlas_r0_back_lift_held import SLOW_FORWARD_PHASE, STEPS, slow_forward_candidate
from participant.ops.atlas_r1_counterclockwise_operator_source import _verify_stop, _verify_terminal
from participant.ops.atlas_reconstruct_front_orbit import capture_evidence
from participant.ops.atlas_reconstruct_r1_grasp import native_obs, verify_initial
from participant.ops.atlas_reconstruct_r1_release import _pose_comparison, _prepare, _qualifies, _slot
from participant.ops.atlas_recorded_terminal import _verify_released_r1_slot, matches_native_settle


RUN, TARGET = 'atlas-demo0256-a01', 'atlas-demo0258-a01'
STEP = 20
DIRECTORY = Path('atlas-branches/reconstructed/256-step-000020')
KEY = 'reconstructed-256-step-000020'
COLD_KEY = 'verified-256-step-000020'
COUNTS = [256, 0]
EXPECTED_GRIPS = (True, False)
MAX_R0_TELESCOPE_TARGET_DRIFT_M = .0005
STOP = dict(
    operator_note_id='7a1641b45c9e03cf4f308226a13caa0f9e80f931ab5d8cfc05f65f5b9167b02a',
    operator_note_step=64,
    previous_terminal_step=68,
    previous_terminal_sha256='04887ea42572eae04970ab8413a903a7a243e8843744202f4fc2ffbb69430d6c',
)


def original(out):
    donor = out/'atlas-continuations'/RUN
    rollout = donor/'rollout'
    report_path, actions_path, frame = donor/'report.json', donor/'actions.json', donor/'frames/000020.jpg'
    report, actions = practice.read(report_path), practice.read(actions_path)
    parent_relative = campaign.R0_SLOW_FORWARD_RESTART_SOURCES[RUN]['path']
    parent_path = out/parent_relative
    parent = sources.read_source(parent_path)
    parent_hash, actions_hash = sha256(parent_path), sha256(actions_path)
    total = report.get('acknowledged_steps')
    restore = report.get('source_check') or {}
    retained_key = f'{SLOW_FORWARD_PHASE}_r0_retained_r1_released'
    if (report.get('run_id') != RUN or report.get('branch_lane') != 'right' or report.get('source_group') != sources.ORIGIN
            or report.get(f'source_{SLOW_FORWARD_PHASE}') is not True or report.get('activity') != 'closed'
            or report.get('capture_qc') is not True or report.get('physical_started') is not True
            or report.get('error') is not None or report.get('status') != 'operator_feedback'
            or report.get('closure_reason') != f'{SLOW_FORWARD_PHASE}_operator_feedback'
            or report.get(f'{SLOW_FORWARD_PHASE}_native_latch_counts') != COUNTS or report.get(retained_key) is not True
            or total != STOP['previous_terminal_step'] or any(item['step'] == STEP for item in report.get('review_slots', ()))
            or report.get('parent_source') != parent_relative or report.get('parent_source_sha256') != parent_hash
            or report.get('source_identity_sha256') != parent_hash or report.get('actions_sha256') != actions_hash
            or restore.get('review_kind') != 'r0_slow_forward_native_restore'
            or restore.get('native_restore_checked') is not True or restore.get('verdict') != 'native_pose_and_jaws_match'
            or parent['target_run'] != RUN or parent.get(f'source_{SLOW_FORWARD_PHASE}') is not True
            or (report.get('source_run'),report.get('source_step'),report.get('source_slot_sha256'))
                != (parent['source_run'],parent['source_step'],parent['slot_sha256'])
            or parent['source_r0_rear_geometry'] != report.get('r0_rear_geometry')
            or any(path.resolve() != path for path in (report_path, actions_path, frame))):
        raise ValueError('Atlas 256 replay requires the complete authorized slow-forward run and its exact stop')
    note_path = _verify_stop(out, donor, report, STOP, STEP, total)
    terminal, terminal_path = _verify_terminal(out, donor, report, STOP, total)
    anchor = out/Path(parent['slot_path']).relative_to('/output')
    _verify_released_r1_slot(terminal, anchor)
    verify_initial(rollout, parent['slot_path'], parent['slot_sha256'], parent['slot_receipt_sha256'])
    native_capture = capture_evidence(rollout, total)
    scales = practice.read(rollout/'run_metadata.json')['public_interface']['action_scales']
    tracking = report[f'{SLOW_FORWARD_PHASE}_tracking']
    command, decision = slow_forward_candidate(tracking, scales)
    with h5py.File(rollout/'policy.hdf5', 'r') as policy:
        episode = policy['data/demo_0']
        native = episode['actions'][:]
        before, after = episode['obs'], episode['next_obs']
        if (len(native) != total or not np.array_equal(native, after['previous_action'][:])
                or after['simulation_time_s'][-1,0] != report['acknowledged_simulation_time_s']
                or not np.array_equal(before['gripper_close_command'][0].ravel(), EXPECTED_GRIPS)):
            raise ValueError('Atlas 256 recorded controller actions differ from their acknowledged trajectory')
        settled = 0
        for index, item in enumerate(actions):
            start, end, boundary = (item.get(key) for key in ('start_step','action_end_step','settled_step'))
            if (start != settled or end != start+STEPS or boundary != end+STEPS or boundary > total
                    or item.get('index') != index or item.get('operator_authorized') is not True
                    or item.get('phase') != SLOW_FORWARD_PHASE or item.get('neutral_steps') != STEPS
                    or item.get('decision') != decision
                    or not np.array_equal(np.asarray(item['applied_action'], dtype=native.dtype), command)
                    or not matches_native_settle(episode, item, start, end, boundary, expected_grips=EXPECTED_GRIPS)):
                raise ValueError('Atlas 256 replay interval differs from the authorized slow-forward R0 commands')
            settled = boundary
        if settled != total:
            raise ValueError('Atlas 256 replay requires the full settled native action manifest')
        start_obs, finish_obs = native_obs(before,0), native_obs(after,STEP-1)
    return dict(schema='phyrc-atlas-selected-native-replay-v1', source_run=RUN, source_step=STEP, anchor_step=0,
                replay_steps=STEP, source_slot=parent['slot_path'], source_slot_sha256=parent['slot_sha256'],
                source_slot_receipt_sha256=parent['slot_receipt_sha256'], parent_source=parent_relative,
                parent_source_sha256=parent_hash, source_frame=frame.relative_to(out).as_posix(), source_frame_sha256=sha256(frame),
                source_report_sha256=sha256(report_path), source_actions_sha256=actions_hash,
                source_operator_stop_note=STOP['operator_note_id'], source_operator_stop_note_sha256=sha256(note_path),
                terminal_record=terminal_path.relative_to(out).as_posix(), terminal_record_sha256=sha256(terminal_path),
                native_capture=native_capture, anchor_observation=start_obs, original_observation=finish_obs,
                commands=native[:STEP].reshape(STEP,2,9).tolist()), parent


def _save(sim, key, step, obs):
    held = sim.dispatch('hold', {'hold_id':key, 'reason':'Verify selected Atlas 256 transition 20'})
    if (held.get('held') is not True or held.get('hold_id') != key or sim.observation_step != step
            or float(held['observation']['simulation_time_s']) != float(obs['simulation_time_s'])):
        raise RuntimeError('Atlas 256 checkpoint hold changed the selected native boundary')
    return sim.dispatch('save_checkpoint', {'key':key})['checkpoint']


def replay():
    folder = practice.OUT/DIRECTORY
    with reuse_evidence_hashes():
        recipe, _ = original(practice.OUT)
    _prepare()
    folder.mkdir(parents=True, exist_ok=False)
    sources.put_new(folder/'recipe.json', recipe)
    with practice.simulation(folder, 'replay', sources.ORIGIN, STEP+4,
                             ('--initial-slot',recipe['source_slot']), guided=True,
                             prompt='Reproduce Atlas 256 from 20 archived controller actions in isolation.') as (sim, obs):
        for offset in range(0, STEP, STEPS):
            practice.check_window()
            result = sim.dispatch('act', {'action':recipe['commands'][offset], 'steps':STEPS})
            if not result.get('active') or sim.observation_step != offset+STEPS:
                raise RuntimeError('Atlas 256 replay missed its requested native boundary')
            obs = result['observation']
        practice.panel(folder, 'replayed.jpg', obs, STEP)
        receipt = _save(sim, KEY, STEP, obs)
    practice.write(folder/'replay/validation.json', validate_capture(folder/'replay'))
    return receipt


def _verify_result(folder, label, key, steps, commands, source, source_hash, source_receipt_hash):
    rollout = folder/label
    quality = capture_evidence(rollout, steps)
    verify_initial(rollout, source, source_hash, source_receipt_hash)
    slot = _slot(folder, label, key)
    receipt = verify_checkpoint(slot, source_group=sources.ORIGIN)
    with h5py.File(rollout/'policy.hdf5','r') as policy:
        episode = policy['data/demo_0']
        native = episode['actions'][:]
        first, last = native_obs(episode['obs'],0), native_obs(episode['next_obs'],-1)
        grips = episode['next_obs/gripper_close_command'][:].reshape(steps,2)
        if (native.shape != (steps,18) or not np.array_equal(native, episode['next_obs/previous_action'][:])
                or not np.array_equal(native.reshape(steps,2,9), commands) or not np.all(grips == EXPECTED_GRIPS)):
            raise ValueError('Atlas 256 reconstruction differs from the required actions and saved grasp commands')
    if (receipt['run_id'] != label or receipt['key'] != key or receipt['hold_id'] != key
            or receipt['observation_step'] != steps or receipt['episode_tick'] != steps*12
            or receipt['slot_path'] != practice.out_path(slot)
            or receipt['simulation_time_s'] != last['simulation_time_s'] or receipt['world_time_s'] != last['simulation_time_s']
            or abs(last['simulation_time_s'] - first['simulation_time_s'] - steps/20) > 1.e-6):
        raise ValueError('Atlas 256 reconstruction checkpoint differs from the acknowledged boundary')
    _verify_released_r1_slot(slot, practice.OUT/Path(source).relative_to('/output'))
    return dict(receipt=receipt, receipt_hash=sha256(slot.parent/'receipt.json'), first=first, last=last, quality=quality)


def _compare_reconstruction(before, after):
    drift = _pose_comparison(before, after)
    targets = (np.asarray(after['controller_target']).reshape(2,9)
               - np.asarray(before['controller_target']).reshape(2,9))[:,:6]
    # The R0 telescope controller adjusts its own target under garment load even
    # during the neutral restore. Admit only the measured sub-mm telescope drift.
    drift['r0_adaptive_telescope_target_delta_m'] = float(targets[0,1])
    targets[0,1] = 0.
    drift['fixed_controller_target_max_abs'] = np.abs(targets).max(axis=1).tolist()
    return drift


def _qualifies_reconstruction(drift):
    return (_qualifies(drift) and abs(drift['r0_adaptive_telescope_target_delta_m']) <= MAX_R0_TELESCOPE_TARGET_DRIFT_M)


def _verify_replay(folder, recipe):
    result = _verify_result(folder, 'replay', KEY, STEP, recipe['commands'], recipe['source_slot'],
                            recipe['source_slot_sha256'], recipe['source_slot_receipt_sha256'])
    result['drift'] = _compare_reconstruction(recipe['original_observation'], result['last'])
    if not _qualifies_reconstruction(result['drift']):
        raise ValueError(f"Atlas 256 replay differs from the archived pose: {result['drift']}")
    return result


def cold():
    folder = practice.OUT/DIRECTORY
    with reuse_evidence_hashes():
        recipe, _ = original(practice.OUT)
        result = _verify_replay(folder, recipe)
    print('Original to replay:', result['drift'], flush=True)
    _prepare()
    with practice.simulation(folder,'cold',sources.ORIGIN,6,('--initial-slot',result['receipt']['slot_path']),
                             guided=True,prompt='Independently verify the reconstructed Atlas 256 boundary.') as (sim, obs):
        practice.panel(folder, 'restored.jpg', obs, 0)
        neutral = sim.dispatch('act', {'action':np.zeros((2,9)).tolist(), 'steps':2})
        if not neutral.get('active') or sim.observation_step != 2:
            raise RuntimeError('Independent Atlas 256 restore missed its verification transitions')
        settled = neutral['observation']
        practice.panel(folder, 'settled.jpg', settled, 2)
        _save(sim, COLD_KEY, 2, settled)
    practice.write(folder/'cold/validation.json', validate_capture(folder/'cold'))


def descriptor(out):
    folder = out/DIRECTORY
    recipe_path = folder/'recipe.json'
    recipe, parent = original(out)
    if recipe != practice.read(recipe_path):
        raise ValueError('Frozen Atlas 256 replay recipe differs from the original evidence')
    replayed = _verify_replay(folder, recipe)
    saved = replayed['receipt']
    restored = _verify_result(folder,'cold',COLD_KEY,2,np.zeros((2,2,9)),saved['slot_path'],
                              saved['slot_sha256'],replayed['receipt_hash'])
    comparisons = dict(original_to_replay=replayed['drift'],
                       original_to_cold=_compare_reconstruction(recipe['original_observation'],restored['first']),
                       replay_to_cold=_compare_reconstruction(replayed['last'],restored['first']),
                       cold_to_settle=_compare_reconstruction(restored['first'],restored['last']))
    if not all(_qualifies_reconstruction(drift) for drift in comparisons.values()):
        raise ValueError(f'Atlas 256 independent restore exceeds the recorded pose tolerances: {comparisons}')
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
                target_run=TARGET, branch_lane='right', source_group=sources.ORIGIN, source_run=RUN,
                source_step=STEP, slot_observation_step=STEP, source_display_step=STEP, display_step_offset=0,
                r0_autonomous_review=True, r0_crown_continue=True, r0_approach_and_lower=True, anchor_robot=0,
                source_guidance_phase=campaign.R1_VERTICAL_YELLOW_GRASP_PHASE, source_r1_vertical_yellow_grasp=True,
                source_r0_lower_only=True, reference_pose=practice.recorded_pose(restored['first']),
                simulation_time_s=saved['simulation_time_s'],
                reference_review=dict(review_kind='reconstructed_native_boundary',native_pose_and_jaws_match=True),
                source_validation_sha256=native['validation_sha256'], source_policy_sha256=native['policy_sha256'],
                source_audit_sha256=native['audit_sha256'], slot_path=saved['slot_path'],
                slot_sha256=saved['slot_sha256'], slot_receipt_sha256=replayed['receipt_hash'],
                source_reconstruction=dict(recipe_sha256=sha256(recipe_path), native_latch_counts=COUNTS,
                                           anchor_step=0, replay_steps=STEP, pose_drift=replayed['drift'],
                                           comparisons=comparisons, replay_qc=replayed['quality'], cold_qc=restored['quality'],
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
