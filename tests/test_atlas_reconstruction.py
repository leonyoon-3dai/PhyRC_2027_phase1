from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import h5py
import numpy as np

from participant.ops import atlas_reconstruct_terminal as recon, atlas_restore_practice as practice
from participant.ops.atlas_branch_source import matching_reconstruction_descriptor


class ReconstructionTests(unittest.TestCase):
    def test_native_reconstruction_allows_angle_roundoff_but_keeps_hashes_and_pose_exact(self):
        sealed = {
            'slot_sha256': 'sealed',
            'reference_pose': {'joint_position': [0., 1.]},
            'source_reconstruction': {
                'comparisons': {'original_to_replay': {'grasp_pose_base_rotation_deg': [0., 0.08500163586788002]}},
                'recipe_sha256': 'recipe',
            },
        }
        computed = deepcopy(sealed)
        angles = computed['source_reconstruction']['comparisons']['original_to_replay']['grasp_pose_base_rotation_deg']
        angles[1] = 0.08500163586788004
        self.assertTrue(matching_reconstruction_descriptor(computed, sealed))
        angles[1] = 0.086
        self.assertFalse(matching_reconstruction_descriptor(computed, sealed))
        angles[1] = 0.08500163586788004
        computed['source_reconstruction']['recipe_sha256'] = 'changed'
        self.assertFalse(matching_reconstruction_descriptor(computed, sealed))
        computed = deepcopy(sealed)
        computed['reference_pose']['joint_position'][0] = 1e-15
        self.assertFalse(matching_reconstruction_descriptor(computed, sealed))

    def test_recipe_binds_all_239_plus_nine_including_neutral_and_original_final_frame(self):
        with TemporaryDirectory() as tmp,patch.object(practice,'OUT',Path(tmp)):
            prefix=np.zeros((239,2,9),np.float32);prefix[48,1,1]=.07
            suffix=np.zeros((9,18),np.float32);suffix[3,12]=.04
            donor=practice.OUT/'atlas-continuations'/recon.RUN
            (donor/'rollout').mkdir(parents=True);(donor/'frames').mkdir()
            (donor/'frames/000009.jpg').write_bytes(b'original')
            parent=practice.OUT/'atlas-branches/sources/26-prefix-239.json'
            parent.parent.mkdir(parents=True)
            practice.write(parent,dict(prefix_action_sha256=sha256(prefix.tobytes()).hexdigest(),reset_seed=30481))
            practice.write(donor/'report.json',dict(finished_utc='done',capture_qc=True,acknowledged_steps=9,
                source_group=recon.sources.ORIGIN,parent_source_sha256=practice.sha256(parent),
                parent_source=parent.relative_to(practice.OUT).as_posix()))
            with h5py.File(donor/'rollout/policy.hdf5','w') as h:
                e=h.create_group('data/demo_0');e['actions']=suffix;obs=e.create_group('next_obs')
                obs['previous_action']=suffix;obs['simulation_time_s']=np.arange(9)[:,None]*.05
                for k in practice.POSE_FIELDS:
                    obs[k]=np.ones((9,2 if k=='gripper_close_command' else 14))
            (donor/'rollout/audit.hdf5').write_bytes(b'audit')
            practice.write(donor/'rollout/validation.json',dict(quality_passed=True,validated_transitions=9,
                sha256={n:practice.sha256(donor/'rollout'/n) for n in ('audit.hdf5','policy.hdf5')}))
            with patch.object(recon,'load_replay_prefix',return_value=SimpleNamespace(actions=prefix,trusted_metadata={'reset_seed':30481})):
                recipe,actual=recon.original_recipe()
                self.assertTrue(np.array_equal(actual[:239],prefix))
                self.assertTrue(np.array_equal(actual[239:].reshape(9,18),suffix))
                self.assertEqual(recipe['prefix_action_sha256'],sha256(actual.tobytes()).hexdigest())
                self.assertFalse(recipe['original_terminal_slot_present'])
                (donor/'rollout/audit.hdf5').write_bytes(b'corrupt')
                with self.assertRaisesRegex(ValueError,'closed capture'):
                    recon.original_recipe()

    def test_exploratory_source_requires_compared_supported_alternative_and_uses_best_drift(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);first=root/'attempt-01';second=root/'attempt-02'
            first.mkdir();second.mkdir()
            def result(folder,offset,qualified):
                drift={k:[offset,offset] for k in ('base_pose_world_translation_m','grasp_pose_base_translation_m')}
                practice.write(folder/'report.json',dict(status='compared',qualified=qualified,within_pose_limits=False,
                    original_to_restore=drift,original_to_replay=drift,replay_to_restore=drift))
            result(first,.04,True)
            practice.write(second/'report.json',dict(status='replaying'))
            with patch.object(recon,'descriptor',side_effect=lambda f:dict(selected=f.name)),patch.object(recon.sources,'read_source',side_effect=practice.read):
                with self.assertRaisesRegex(ValueError,'second physical reconstruction'):
                    recon.select(first)
                self.assertFalse((root/'source.json').exists())
                result(second,.03,True)
                self.assertEqual(recon.select(first),dict(selected='attempt-02'))
