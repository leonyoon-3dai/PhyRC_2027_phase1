import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import h5py
import numpy as np

from participant.collection import checkpoint
from participant.ops import atlas_branch_source as sources, atlas_recorded_terminal as recorded


class RecordedTerminal(unittest.TestCase):
    def test_only_the_selected_original_slot_matches_its_final_validated_policy_and_review(self):
        for number in (37,45,46):
            with self.subTest(number=number):
                self.check_selected(number)

    def check_selected(self,number):
        extended=number in recorded.PAIRED_SELECTIONS
        run=f'atlas-demo{number:04d}-a01'
        step=recorded.PAIRED_SELECTIONS[number][0] if extended else 9
        with TemporaryDirectory() as tmp:
            out = Path(tmp)/'output'
            folder = out/'atlas-continuations'/run
            capture = folder/'rollout'
            key = f'terminal-{step:06d}'
            slot = capture/'checkpoints'/key/f'slot_{key}.npz'
            def put(path, data):
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(data if isinstance(data,bytes) else json.dumps(data).encode())
                return checkpoint.sha256(path)

            slot_hash = put(slot,b'physical terminal')
            clock = 13.925
            source_group = sources.ORIGIN
            receipt_sha = put(slot.parent/'receipt.json',dict(schema='phyrc-held-checkpoint-v1',key=key,
                run_id=run,source_group=source_group,observation_step=step,episode_tick=12*step,simulation_time_s=clock,
                world_time_s=clock,slot_path='/output/'+slot.relative_to(out).as_posix(),slot_sha256=slot_hash,
                slot_bytes=slot.stat().st_size,source_files_sha256={name:checkpoint.sha256(checkpoint.ROOT/name)
                                                               for name in checkpoint.SOURCE_FILES}))
            frame_sha = put(folder/'frames'/f'{step:06d}.jpg',b'final original camera')
            claim = dict(saved=True,step=step,sha256=slot_hash)
            put(folder/'terminal-slot.json',dict(**claim,schema='phyrc-atlas-terminal-slot-v1',run_id=run,
                source_group=source_group,simulation_time_s=clock,physically_verified_end=False,
                slot_path=slot.relative_to(out).as_posix(),frame_sha256=frame_sha,receipt_sha256=receipt_sha))
            parent = recorded.PAIRED_SELECTIONS[number][2] if extended else 'atlas-branches/sources/26-prefix-239.json'
            parent_hash = put(out/parent,{})
            report = dict(finished_utc='closed',capture_qc=True,status='budget_exhausted' if extended else 'uncertain',run_id=run,
                acknowledged_steps=step,acknowledged_simulation_time_s=clock,terminal_slot=claim,
                parent_source=parent,parent_source_sha256=parent_hash,start_gate='carried_to_hands',
                last_review=dict(settled_step=step,verified_support=True,wrist_levels=dict(left_wrist=0,right_wrist=0)))
            native=np.zeros((step,18))
            if extended:
                views=['robot_0_head','robot_1_head']
                edge=dict(views=views,evidence='opposite supported hem retained in both views',both_pads_support=True,
                          opposite_stable=True,neck_clear=True,tension_lost=False,retained_after_settle=True)
                report['last_review'].update(views=views,forearm_evidence={s:dict(edge) for s in recorded.forearm.SIDES},
                    start_step=step-4,action_end_step=step-2,source_anchor_lost=False,contact_issue='stable')
                native[step-4:step-2,4]=-.08
                action=dict(start_step=step-4,action_end_step=step-2,settled_step=step,
                    decision=dict(purpose='draw_elbowward'),applied_action=native[step-4].reshape(2,9).tolist(),
                    independent_review=report['last_review'])
                report.update(physical_started=True,closure_reason='draw_window_without_further_progress',
                    source_group=source_group,source_identity_sha256=parent_hash,actions_sha256=put(folder/'actions.json',[action]))
            put(folder/'report.json',report)
            policy = capture/'policy.hdf5'
            with h5py.File(policy,'w') as h:
                episode = h.create_group('data/demo_0')
                episode['actions'] = native
                obs = episode.create_group('next_obs')
                obs['simulation_time_s'] = np.full((step,1),clock)
                for name in recorded.practice.POSE_FIELDS:
                    obs[name] = np.ones((step,2,1 if name=='gripper_close_command' else 7))
            audit_sha = put(capture/'audit.hdf5',b'audit')
            put(capture/'validation.json',dict(quality_passed=True,validated_transitions=step,total_transitions=step,
                sha256={'policy.hdf5':checkpoint.sha256(policy),'audit.hdf5':audit_sha}))
            with (patch.object(recorded.practice,'OUT',out),patch.object(recorded,'SLOT_SHA256',slot_hash),
                  patch.dict(recorded.PAIRED_SELECTIONS, {number:(step,slot_hash,parent,parent_hash)} if extended else {})):
                path = recorded.create_source(number)
                self.assertEqual(path.stat().st_mode & 0o777,0o440)
                data = sources.read_source(path)
                self.assertEqual((data['kind'],data['source_step'],data['slot_observation_step']),
                                 ('recorded_terminal',step,step))
                self.assertFalse(data['physically_verified_end'])
                self.assertEqual(recorded.create_source(number).read_bytes(),path.read_bytes())
                with self.assertRaisesRegex(ValueError,'descriptor differs'):
                    recorded.validate(path,dict(data,source_gate='one_wrist'))
                if extended:
                    self.assertTrue(data['recheck_terminal_support'])
                    self.assertTrue(recorded.supported_boundary(report['last_review'],[True,True]))
                    self.assertFalse(recorded.supported_boundary(report['last_review'],[True,False]))
                    report['last_review']['forearm_evidence']['left_wrist']['neck_clear']=False
                    put(folder/'report.json',report)
                    with self.assertRaisesRegex(ValueError,'intact'):
                        sources.read_source(path)
                    report['last_review']['forearm_evidence']['left_wrist']['neck_clear']=True
                report['last_review']['wrist_levels']['left_wrist'] = 3
                put(folder/'report.json',report)
                with self.assertRaisesRegex(ValueError,'settled review'):
                    sources.read_source(path)
