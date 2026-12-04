"""Recreate the operator-selected #35 final boundary from its two archived physical action sequences."""
import argparse
import hashlib
import os
from pathlib import Path

import h5py
import numpy as np

from participant.collection.checkpoint import verify_checkpoint
from participant.ops.atlas_evidence_hash import sha256
from participant.collection.continuation import load_replay_prefix
from participant.collection.validate_capture import validate_capture
from participant.ops import atlas_branch_source as sources, atlas_restore_practice as practice

RUN = 'atlas-demo0035-a01'
DIRECTORY = Path('atlas-branches/reconstructed/35-terminal-000009')
KEY = 'reconstructed-35-end-000009'


def original_recipe():
    donor = practice.OUT/'atlas-continuations'/RUN
    report = practice.read(donor/'report.json')
    qc = practice.read(donor/'rollout/validation.json')
    parent = practice.OUT/'atlas-branches/sources/26-prefix-239.json'
    origin = practice.read(parent)
    terminal=donor/'terminal-slot.json'
    if ((report.get('terminal_slot') or {}).get('saved') or (terminal.exists() and practice.read(terminal).get('saved'))
            or not report.get('finished_utc') or not report['capture_qc'] or report['acknowledged_steps'] != 9
            or report['source_group'] != sources.ORIGIN or report['parent_source_sha256'] != sha256(parent)
            or report['parent_source'] != parent.relative_to(practice.OUT).as_posix()
            or not qc['quality_passed'] or qc['validated_transitions'] != 9
            or any(sha256(donor/'rollout'/name) != qc['sha256'][name] for name in ('policy.hdf5','audit.hdf5'))):
        raise ValueError('Original #35 suffix or parent lineage differs from the closed capture')
    prefix = load_replay_prefix(practice.ROOT,sources.ORIGIN,239)
    digest = lambda a: hashlib.sha256(a.tobytes()).hexdigest()
    if digest(prefix.actions) != origin['prefix_action_sha256'] or prefix.trusted_metadata['reset_seed'] != origin['reset_seed']:
        raise ValueError('Original seed or first 239 physical commands changed')
    with h5py.File(donor/'rollout/policy.hdf5','r') as h:
        episode = h['data/demo_0']
        suffix = episode['actions'][:].reshape(9,2,9)
        if not np.array_equal(suffix.reshape(9,18),episode['next_obs/previous_action'][:]):
            raise ValueError('Original #35 suffix acknowledgements differ')
        pose = practice.recorded_pose({k:episode['next_obs'][k][-1] for k in practice.POSE_FIELDS})
        clock = float(episode['next_obs/simulation_time_s'][-1,0])
    all_actions = np.concatenate((prefix.actions,suffix))
    frame=donor/'frames/000009.jpg'
    recipe = dict(schema='phyrc-atlas-terminal-reconstruction-recipe-v1',source_run=RUN,source_step=9,
        historical_source_run=sources.ORIGIN,historical_prefix_steps=239,suffix_steps=9,physical_recipe_steps=248,
        prefix_steps=248,reset_seed=origin['reset_seed'],prefix_action_sha256=digest(all_actions),
        original_prefix_action_sha256=digest(prefix.actions),suffix_action_sha256=digest(suffix),
        original_descriptor=parent.relative_to(practice.OUT).as_posix(),original_descriptor_sha256=sha256(parent),
        source_run_policy_sha256=qc['sha256']['policy.hdf5'],source_run_audit_sha256=qc['sha256']['audit.hdf5'],
        source_run_validation_sha256=sha256(donor/'rollout/validation.json'),source_report_sha256=sha256(donor/'report.json'),
        original_frame=frame.relative_to(practice.OUT).as_posix(),original_frame_sha256=sha256(frame),
        original_pose=pose,original_simulation_time_s=clock,original_terminal_slot_present=False)
    return recipe,all_actions


def replay(folder):
    recipe,actions=original_recipe()
    folder.mkdir(parents=True,exist_ok=False)
    folder.chmod(0o770)
    path=sources.put_new(folder/'recipe.json',recipe)
    with (folder/'prefix-actions.npy').open('xb') as stream:
        os.fchmod(stream.fileno(),0o640)
        np.save(stream,actions)
    opts=['--nearest-table','--reset-seed',str(recipe['reset_seed']),'--branch-prefix-source',practice.out_path(path),
          '--branch-prefix-folder',practice.out_path(folder)]
    report=dict(status='replaying',recipe_sha256=sha256(path),recipe_file_sha256=sha256(folder/'prefix-actions.npy'))
    practice.write(folder/'report.json',report)
    with practice.simulation(folder,'replay',sources.ORIGIN,255,opts,guided=True,prefix=True) as (sim,obs):
        if sim.observation_step!=0 or abs(float(obs['simulation_time_s'])-recipe['original_simulation_time_s'])>1e-6:
            raise ValueError('Reconstruction full-sequence clock differs from original')
        practice.panel(folder,'replayed.jpg',obs,0)
        sim.dispatch('hold',{'hold_id':KEY,'reason':'operator-selected derived terminal reconstruction'})
        receipt=sim.dispatch('save_checkpoint',{'key':KEY})['checkpoint']
        slot=folder/'replay/checkpoints'/KEY/('slot_'+KEY+'.npz')
        if (receipt!=verify_checkpoint(slot,source_group=sources.ORIGIN) or receipt['observation_step']!=0
                or receipt['simulation_time_s']!=float(obs['simulation_time_s']) or receipt['slot_path']!=practice.out_path(slot)):
            raise ValueError('Reconstructed physical endpoint receipt differs')
        report.update(slot=receipt,slot_receipt_sha256=sha256(slot.parent/'receipt.json'),
            replayed_pose=practice.recorded_pose(obs),original_to_replay=practice.pose_change(recipe['original_pose'],obs),
            replayed_frame_sha256=sha256(folder/'replayed.jpg'))
    report['status']='replayed'
    practice.write(folder/'report.json',report)


def cold(folder):
    recipe=practice.read(folder/'recipe.json')
    report=practice.read(folder/'report.json')
    slot=folder/'replay/checkpoints'/KEY/('slot_'+KEY+'.npz')
    receipt=verify_checkpoint(slot,source_group=sources.ORIGIN)
    if receipt!=report['slot'] or sha256(folder/'replayed.jpg')!=report['replayed_frame_sha256']:
        raise ValueError('Derived slot or original captured comparison frame changed')
    with practice.simulation(folder,'cold',sources.ORIGIN,6,('--initial-slot',receipt['slot_path']),guided=True) as (sim,obs):
        practice.panel(folder,'restored.jpg',obs,0)
        report['restored_pose']=practice.recorded_pose(obs)
        result=sim.dispatch('act',{'action':np.zeros((2,9)).tolist(),'steps':2})
        if not result['active'] or sim.observation_step!=2 or abs(float(result['observation']['simulation_time_s'])
                -float(obs['simulation_time_s'])-.1)>1e-6:
            raise ValueError('Fresh cold-reset comparison did not execute 2 neutral physical steps')
        settled=result['observation']
        practice.panel(folder,'settled.jpg',settled,2)
        report['settled_pose']=practice.recorded_pose(settled)
    qc=validate_capture(folder/'cold')
    practice.write(folder/'cold/validation.json',qc)
    if not qc['quality_passed'] or qc['validated_transitions']!=2:
        raise ValueError('Cold two-neutral capture failed QC')
    report.update(original_to_restore=practice.pose_change(recipe['original_pose'],report['restored_pose']),
        replay_to_restore=practice.pose_change(report['replayed_pose'],report['restored_pose']),
        restore_to_settle=practice.pose_change(report['restored_pose'],report['settled_pose']),
        cold_qc_sha256=sha256(folder/'cold/validation.json'),status='independent_review')
    report['frames_sha256']={name:sha256(folder/name) for name in ('replayed.jpg','restored.jpg','settled.jpg')}
    practice.write(folder/'report.json',report)
    compare(folder)


def compare(folder):
    from participant.ops import atlas_branch
    recipe=practice.read(folder/'recipe.json')
    report=practice.read(folder/'report.json')
    proof=atlas_branch.check_views(folder/'independent-reviewer',
        [practice.OUT/recipe['original_frame'],folder/'replayed.jpg',folder/'restored.jpg',folder/'settled.jpg'],
        'carried_to_hands','carried_to_hands',
        'Verification comparison. First panel: recorded final #35 original. Next: genuinely replayed new physical '
        'endpoint. Third and last: independent cold restore of its saved physical NPZ, before and after two neutral '
        'steps. Compare BOTH robot supports, garment presentation and clothing relative to left/right hands, their '
        'approximate depth and accessible edges, across ALL FOUR. Set source_support only if the historical '
        'two-pad support, comparable hand-neighborhood and garment placement remain recognizable throughout. '
        'A modest shift or fold difference may be disclosed. Different working side, missed hands, materially '
        'different cloth placement, or lost support must fail; use specific named cameras and actual differences. '
        'This is an operator-selected approximate reconstruction; an anatomical cuff is NOT needed to retain the '
        'historical supported-hands configuration. Never award a cuff merely because the yellow panel covers it.')
    report['review']=proof
    report['qualified']=bool(proof['verified_support'] and proof['target_attained'] and
        all(report[k]['grip_intent_matches'] for k in ('original_to_replay','replay_to_restore','original_to_restore')))
    report['within_pose_limits']=all(practice.within_pose_limit(report[k]) for k in
                                     ('original_to_replay','replay_to_restore','original_to_restore','restore_to_settle'))
    report.update(status='compared',finished_utc=practice.now())
    practice.write(folder/'report.json',report)


def descriptor(folder):
    recipe,commands=original_recipe()
    report=practice.read(folder/'report.json')
    recipe_path=folder/'recipe.json'
    evidence=report.get('review',{})
    slot=folder/'replay/checkpoints'/KEY/('slot_'+KEY+'.npz')
    receipt=verify_checkpoint(slot,source_group=sources.ORIGIN)
    proof_files=report['frames_sha256']
    qc_path=folder/'cold/validation.json'
    qc=practice.read(qc_path)
    measured = np.load(folder/'prefix-actions.npy',allow_pickle=False)
    drifts={k:practice.pose_change(a,b) for k,a,b in (
        ('original_to_replay',recipe['original_pose'],report['replayed_pose']),
        ('original_to_restore',recipe['original_pose'],report['restored_pose']),
        ('replay_to_restore',report['replayed_pose'],report['restored_pose']),
        ('restore_to_settle',report['restored_pose'],report['settled_pose']))}
    with h5py.File(folder/'cold/policy.hdf5','r') as h:
        episode=h['data/demo_0']
        if (np.any(episode['actions'][:]) or episode['actions'].shape!=(2,18)
                or practice.recorded_pose({k:episode['obs'][k][0] for k in practice.POSE_FIELDS})!=report['restored_pose']
                or practice.recorded_pose({k:episode['next_obs'][k][-1] for k in practice.POSE_FIELDS})!=report['settled_pose']):
            raise ValueError('Derived cold comparison differs from its physical observations')
    if (folder.resolve()!=folder or recipe!=practice.read(recipe_path) or sha256(recipe_path)!=report['recipe_sha256']
            or sha256(folder/'prefix-actions.npy')!=report['recipe_file_sha256'] or not np.array_equal(measured,commands)
            or not report.get('qualified') or not evidence.get('verified_support') or not evidence.get('target_attained')
            or len(set(evidence['views']))<2 or report['status']!='compared' or receipt!=report['slot']
            or receipt['observation_step']!=0 or receipt['simulation_time_s']!=recipe['original_simulation_time_s']
            or receipt['slot_path']!=practice.out_path(slot) or sha256(slot.parent/'receipt.json')!=report['slot_receipt_sha256']
            or any(not practice.matching_pose_change(d,report[k]) or not d['grip_intent_matches']
                   for k,d in drifts.items())
            or report['within_pose_limits']!=all(practice.within_pose_limit(d) for d in drifts.values())
            or sha256(qc_path)!=report['cold_qc_sha256'] or not qc['quality_passed'] or qc['validated_transitions']!=2
            or any(sha256(folder/'cold'/name)!=qc['sha256'][name] for name in ('policy.hdf5','audit.hdf5'))
            or any(sha256(folder/name)!=proof_files[name] for name in ('replayed.jpg','restored.jpg','settled.jpg'))):
        raise ValueError('Reconstructed terminal lacks its original action recipe or independent physical comparison')
    return dict(schema=sources.SCHEMA,kind='reconstructed_terminal',source_run=RUN,source_step=9,
        source_group=sources.ORIGIN,source_gate='carried_to_hands',historical_source_run=sources.ORIGIN,
        historical_prefix_steps=239,suffix_steps=9,physical_recipe_steps=248,slot_observation_step=0,
        original_terminal_slot_present=False,original_fresh_evaluation=False,
        reference_pose=report['restored_pose'],source_frame=(folder/'restored.jpg').relative_to(practice.OUT).as_posix(),
        source_frame_sha256=proof_files['restored.jpg'],slot_path=receipt['slot_path'],slot_sha256=receipt['slot_sha256'],
        slot_receipt_sha256=report['slot_receipt_sha256'],wrist_levels=dict(left_wrist=0,right_wrist=0),
        garment_entry_levels=evidence.get('garment_entry_levels',dict(left_wrist=0,right_wrist=0)),
        derivation_report=(folder/'report.json').relative_to(practice.OUT).as_posix(),derivation_report_sha256=sha256(folder/'report.json'),
        recipe_sha256=report['recipe_sha256'],cold_qc_sha256=report['cold_qc_sha256'],
        original_frame=recipe['original_frame'],original_frame_sha256=recipe['original_frame_sha256'],
        within_original_pose_limits=report['within_pose_limits'],exact_historical_physics=False)


def select(folder):
    candidates=[]
    compared=0
    for attempt in sorted(folder.parent.glob('attempt-0[12]')):
        report=practice.read(attempt/'report.json')
        if report.get('status')!='compared':
            continue
        compared+=1
        if report.get('qualified'):
            data=descriptor(attempt)
            drift=max(report[k][p][i] for k in ('original_to_restore','original_to_replay','replay_to_restore')
                      for p in ('base_pose_world_translation_m','grasp_pose_base_translation_m') for i in (0,1))
            candidates.append((not report['within_pose_limits'],drift,attempt.name,data))
    if not candidates:
        raise ValueError('No reconstructed pose preserved the original supported-hands presentation')
    winner=min(candidates,key=lambda entry:entry[:3])
    if winner[0] and compared<2:
        raise ValueError('Original or cold poses differed; compare the second physical reconstruction first')
    path=sources.put_new(folder.parent/'source.json',winner[-1])
    return sources.read_source(path)


def prepare_lane():
    os.environ['PHYRC_ATLAS_AUTOMATIC_PRACTICE']='1'
    practice.check_window()
    room=practice.resources()
    if not practice.has_headroom(room):
        raise RuntimeError('insufficient physical headroom')
    practice.prepare(room['uuid'],lane_name='atlas-right')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase',choices=('replay','cold','compare','select'))
    parser.add_argument('attempt',choices=('01','02'))
    args=parser.parse_args()
    if args.phase in ('replay','cold'):
        prepare_lane()
    dest=practice.OUT/DIRECTORY/('attempt-'+args.attempt)
    dict(replay=replay,cold=cold,compare=compare,select=select)[args.phase](dest)
