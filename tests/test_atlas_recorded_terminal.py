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
        with TemporaryDirectory() as tmp:
            out = Path(tmp)/'output'
            folder = out/'atlas-continuations'/recorded.RUN
            capture = folder/'rollout'
            key = 'terminal-000009'
            slot = capture/'checkpoints'/key/f'slot_{key}.npz'
            def put(path, data):
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(data if isinstance(data,bytes) else json.dumps(data).encode())
                return checkpoint.sha256(path)

            slot_hash = put(slot,b'physical terminal')
            clock = 13.925
            source_group = sources.ORIGIN
            receipt_sha = put(slot.parent/'receipt.json',dict(schema='phyrc-held-checkpoint-v1',key=key,
                run_id=recorded.RUN,source_group=source_group,observation_step=9,episode_tick=108,simulation_time_s=clock,
                world_time_s=clock,slot_path='/output/'+slot.relative_to(out).as_posix(),slot_sha256=slot_hash,
                slot_bytes=slot.stat().st_size,source_files_sha256={name:checkpoint.sha256(checkpoint.ROOT/name)
                                                               for name in checkpoint.SOURCE_FILES}))
            frame_sha = put(folder/'frames/000009.jpg',b'final original camera')
            claim = dict(saved=True,step=9,sha256=slot_hash)
            put(folder/'terminal-slot.json',dict(**claim,schema='phyrc-atlas-terminal-slot-v1',run_id=recorded.RUN,
                source_group=source_group,simulation_time_s=clock,physically_verified_end=False,
                slot_path=slot.relative_to(out).as_posix(),frame_sha256=frame_sha,receipt_sha256=receipt_sha))
            parent = 'atlas-branches/sources/26-prefix-239.json'
            parent_hash = put(out/parent,{})
            report = dict(finished_utc='closed',capture_qc=True,status='uncertain',run_id=recorded.RUN,
                acknowledged_steps=9,acknowledged_simulation_time_s=clock,terminal_slot=claim,
                parent_source=parent,parent_source_sha256=parent_hash,start_gate='carried_to_hands',
                last_review=dict(settled_step=9,verified_support=True,wrist_levels=dict(left_wrist=0,right_wrist=0)))
            put(folder/'report.json',report)
            policy = capture/'policy.hdf5'
            with h5py.File(policy,'w') as h:
                episode = h.create_group('data/demo_0')
                episode['actions'] = np.zeros((9,18))
                obs = episode.create_group('next_obs')
                obs['simulation_time_s'] = np.full((9,1),clock)
                for name in recorded.practice.POSE_FIELDS:
                    obs[name] = np.ones((9,2,1 if name=='gripper_close_command' else 7))
            audit_sha = put(capture/'audit.hdf5',b'audit')
            put(capture/'validation.json',dict(quality_passed=True,validated_transitions=9,total_transitions=9,
                sha256={'policy.hdf5':checkpoint.sha256(policy),'audit.hdf5':audit_sha}))
            with patch.object(recorded.practice,'OUT',out),patch.object(recorded,'SLOT_SHA256',slot_hash):
                path = recorded.create_source()
                self.assertEqual(path.stat().st_mode & 0o777,0o440)
                data = sources.read_source(path)
                self.assertEqual((data['kind'],data['source_step'],data['slot_observation_step']),
                                 ('recorded_terminal',9,9))
                self.assertFalse(data['physically_verified_end'])
                self.assertEqual(recorded.create_source().read_bytes(),path.read_bytes())
                with self.assertRaisesRegex(ValueError,'descriptor differs'):
                    recorded.validate(path,dict(data,source_gate='one_wrist'))
                report['last_review']['wrist_levels']['left_wrist'] = 3
                put(folder/'report.json',report)
                with self.assertRaisesRegex(ValueError,'settled review'):
                    sources.read_source(path)
