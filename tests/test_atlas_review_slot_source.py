import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import h5py
import numpy as np

from participant.collection import checkpoint, named_actions
from participant.ops import atlas_branch_source as sources, atlas_review_slot_source as periodic


class ReviewSlotSource(unittest.TestCase):
    def test_exact_supported_periodic_boundary_survives_a_later_loss(self):
        self.check_periodic_source(one_anchor=False)

    def test_exact_one_anchor_boundary_is_reserved_and_requires_clean_drain(self):
        self.check_periodic_source(one_anchor=True)

    def test_exact_150_boundary_selects_left_shoulder_profile_without_old_retreat(self):
        self.check_periodic_source(one_anchor=True, shoulder_view=True)

    def test_exact_150_shoulder_motion_can_source_the_new_rear_profile(self):
        self.check_periodic_source(one_anchor=True, rear_guide=True)

    def check_periodic_source(self, *, one_anchor, shoulder_view=False, rear_guide=False):
        with TemporaryDirectory() as directory:
            out = Path(directory)
            donor, target = ('atlas-demo0081-a01', 'atlas-demo0083-a01') if one_anchor else ('atlas-demo0069-a01', 'atlas-demo0075-a01')
            step, total, clock = 50, 64, 4.0
            if shoulder_view:
                donor, target = 'atlas-demo0083-a01', 'atlas-demo0085-a01'
                step, total, clock = 150, 150, 9.0
            elif rear_guide:
                donor, target = 'atlas-demo0085-a01', 'atlas-demo0087-a01'
                step, total, clock = 150, 150, 9.0
            folder = out / 'atlas-continuations' / donor
            rollout = folder / 'rollout'

            def put(path, value):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())
                return checkpoint.sha256(path)

            parent = Path('atlas-branches/continuity/atlas-demo0067-a02-for-0069-a01.json')
            levels = dict.fromkeys(periodic.forearm.SIDES, 0)
            parent_data = dict(source_run='atlas-demo0067-a02', source_step=145, slot_sha256='a'*64,
                               source_gate='carried_to_hands', target_run=donor, branch_lane='left', wrist_levels=levels)
            if one_anchor:
                parent = Path('atlas-branches/continuity/atlas-demo0079-a01-for-0081-a01.json')
                parent_data.update(source_run='atlas-demo0079-a01', source_step=4, r0_crown_continue=True, anchor_robot=0)
            if shoulder_view:
                parent = periodic.DIRECTORY/'atlas-demo0081-a01-step-000050-for-0083-a01.json'
                parent_data.update(source_run='atlas-demo0081-a01', source_step=50, r0_continue_with_retreat=True)
            elif rear_guide:
                parent = periodic.DIRECTORY/'atlas-demo0083-a01-step-000150-for-0085-a01.json'
                parent_data.update(source_run='atlas-demo0083-a01', source_step=150, r0_left_shoulder_view=True)
            parent_hash = put(out / parent, parent_data)
            key = f'review-{step:06d}'
            slot = rollout / 'checkpoints' / key / f'slot_{key}.npz'
            slot_hash = put(slot, b'checkpoint at transition 50')
            receipt_hash = put(slot.parent / 'receipt.json', dict(schema='phyrc-held-checkpoint-v1', run_id='rollout',
                key=key, hold_id=key, source_group=sources.ORIGIN, episode_tick=12*step, observation_step=step,
                simulation_time_s=clock, world_time_s=clock, slot_bytes=slot.stat().st_size, slot_sha256=slot_hash,
                slot_path='/output/'+slot.relative_to(out).as_posix(), source_files_sha256={
                    name:checkpoint.sha256(checkpoint.ROOT/name) for name in checkpoint.SOURCE_FILES}))
            frame = folder / 'frames' / f'{step:06d}.jpg'
            record = dict(step=step, simulation_time_s=clock, slot_sha256=slot_hash, receipt_sha256=receipt_hash,
                          frame_sha256=put(frame, b'settled view at transition 50'))
            native = np.zeros((total, 18))
            start, end = step-(3 if one_anchor else 4), step-2
            later = shoulder_view or rear_guide
            native[start:end, 3 if one_anchor and not later else 4] = .06 if later else .08
            if rear_guide:
                native[start:end, 9:11] = [.073, .068]
            policy = rollout / 'policy.hdf5'
            with h5py.File(policy, 'w') as capture:
                episode = capture.create_group('data/demo_0')
                episode['actions'] = native
                obs = episode.create_group('next_obs')
                obs['simulation_time_s'] = np.full((total, 1), clock)
                for field in periodic.practice.POSE_FIELDS:
                    obs[field] = np.ones((total, 2, 1 if field == 'gripper_close_command' else 7))
                if one_anchor:
                    obs['gripper_close_command'][:,1] = False
                    episode['obs/gripper_close_command'] = obs['gripper_close_command'][:]
            put(rollout / 'validation.json', dict(quality_passed=True, total_transitions=total,
                validated_transitions=total, sha256={'policy.hdf5':checkpoint.sha256(policy),
                    'audit.hdf5':put(rollout / 'audit.hdf5', b'validated audit')}))
            views = ['robot_0_head', 'robot_1_head']
            edge = dict(views=views, evidence='both supports observed', both_pads_support=True,
                        opposite_stable=True, neck_clear=True, tension_lost=False, retained_after_settle=True)
            review = dict(start_step=start, action_end_step=end, settled_step=step, source_anchor_lost=False,
                          verified_support=True, contact_issue='stable', verdict='uncertain', views=views,
                          evidence='both pads retained their support', wrist_levels=levels, garment_entry_levels=levels,
                          forearm_positions=dict(periodic.forearm.EMPTY), forearm_evidence=dict.fromkeys(levels,edge))
            action = dict(start_step=start, action_end_step=end, settled_step=step, neutral_steps=2,
                          applied_action=native[start].reshape(2, 9).tolist(), review_slot=record, independent_review=review)
            if one_anchor:
                review.update(review_kind='neck_dressing', anchor_retained=True, verified_support=False, route='clear',
                              views=views+['robot_0_wrist','robot_1_wrist'], evidence='R0 held the same fold while R1 stayed open')
                action['phase']='r0_crown_continue'
            if rear_guide:
                commands={robot:dict(zip(named_actions.CHANNELS,row))
                          for robot,row in zip(named_actions.ROBOTS,action['applied_action'],strict=True)}
                action.update(phase='r0_guide_r1_left_view',decision=dict(worker=0,steps=1,purpose='move',
                              route='clear',support='anchor_only',action=commands))
            report = dict(schema='phyrc-atlas-paired-branch-v1', run_id=donor, branch_lane='left', source_group=sources.ORIGIN,
                          activity='closed', finished_utc='2026-12-02T00:00:00+00:00', status='lost', physical_started=True,
                          capture_qc=True, acknowledged_steps=total, save_review_slots=True, review_every_transitions=50,
                          max_transitions=None, review_slots=[record], parent_source=parent.as_posix(),
                          parent_source_sha256=parent_hash, source_identity_sha256=parent_hash,
                          source_run=parent_data['source_run'], source_step=parent_data['source_step'],
                          source_slot_sha256=parent_data['slot_sha256'], source_gate=parent_data['source_gate'],
                          last_review=dict(contact_issue='slipped_wrist', settled_step=total))
            with patch.object(periodic.practice, 'OUT', out), patch.object(sources, 'read_source', return_value=parent_data):
                report['actions_sha256'] = put(folder / 'actions.json', [action])
                if one_anchor:
                    put(folder / 'report.json', report)
                    with self.assertRaisesRegex(ValueError, 'clean closed capture'):
                        periodic.freeze_periodic_source(out, donor, step, target)
                    report.update(status='stopped_by_window', reason='campaign_drain_requested',
                                  r0_crown_continue=True, neck_dressing=True, last_review=review)
                if shoulder_view:
                    report['r0_continue_with_retreat']=True
                elif rear_guide:
                    report['r0_left_shoulder_view']=True
                put(folder / 'report.json', dict(report, activity='model_request'))
                with self.assertRaisesRegex(ValueError, 'closed lane'):
                    periodic.freeze_periodic_source(out, donor, step, target)
                put(folder / 'report.json', report)
                with self.assertRaisesRegex(ValueError, 'same lane'):
                    periodic.freeze_periodic_source(out, donor, step, 'atlas-demo0074-a01')
                bad_review = dict(review, contact_issue='slipped_wrist')
                for bad in ({}, bad_review):
                    report['actions_sha256'] = put(folder / 'actions.json', [dict(action, independent_review=bad)])
                    put(folder / 'report.json', dict(report, last_review=review))
                    with self.assertRaises(ValueError):
                        periodic.freeze_periodic_source(out, donor, step, target)
                report['actions_sha256'] = put(folder / 'actions.json', [action])
                put(folder / 'report.json', report)
                if one_anchor:
                    with self.assertRaisesRegex(ValueError, 'retained supports'):
                        periodic.freeze_periodic_source(out, donor, step, 'atlas-demo0089-a01')
                if rear_guide:
                    bad_applied=np.array(action['applied_action'])
                    bad_applied[1, 2]=.04
                    actions_hash=put(folder/'actions.json',[dict(action,applied_action=bad_applied.tolist())])
                    put(folder/'report.json',dict(report,actions_sha256=actions_hash))
                    with self.assertRaisesRegex(ValueError, 'approved R0 motion'):
                        periodic.freeze_periodic_source(out, donor, step, target)
                    put(folder/'actions.json',[action])
                    put(folder/'report.json',report)
                path = periodic.freeze_periodic_source(out, donor, step, target)
                self.assertEqual(path, out / periodic.DIRECTORY / f'{donor}-step-{step:06d}-for-{target.removeprefix("atlas-demo")}.json')
                data = periodic.validate(path, json.loads(path.read_bytes()))
                self.assertEqual(data['reference_review'], review)
                self.assertEqual((data['source_step'], data['target_run'], data['slot_sha256']), (step, target, slot_hash))
                self.assertTrue(data['operator_selected'] and data['periodic_source'] and data['recheck_terminal_support'])
                self.assertFalse(data['physically_verified_end'])
                if one_anchor:
                    self.assertTrue(data['r0_crown_continue'])
                    self.assertEqual(data['anchor_robot'],0)
                    self.assertEqual(data['reference_pose']['gripper_close_command'], [[True],[False]])
                    self.assertFalse(data['post_action_review_pending'])
                    if shoulder_view:
                        self.assertTrue(data['r0_left_shoulder_view'])
                        self.assertNotIn('r0_continue_with_retreat',data)
                        self.assertEqual(data['source_r0_motion'],{'axis':'arm_extension','amount':.06})
                    elif rear_guide:
                        self.assertTrue(data['r0_rear_guide'])
                        for field in ('r0_left_shoulder_view','r0_continue_with_retreat','source_r0_motion'):
                            self.assertNotIn(field,data)
                    else:
                        self.assertTrue(data['r0_continue_with_retreat'])
                        self.assertNotIn('source_r0_motion',data)
                self.assertEqual(periodic.freeze_periodic_source(out, donor, step, target), path)
                put(frame, b'other settled view')
                with self.assertRaisesRegex(ValueError, 'acknowledged settled boundary'):
                    periodic.validate(path, data)


if __name__ == '__main__':
    unittest.main()
