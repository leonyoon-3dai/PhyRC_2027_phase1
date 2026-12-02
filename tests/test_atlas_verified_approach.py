from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from participant.collection.checkpoint import sha256
from participant.ops import atlas_verified_approach as approach


class VerifiedApproachTests(unittest.TestCase):
    def test_binds_exact_command_and_visual_evidence_to_current_restore(self):
        pose = np.tile([0.,0.,0.,1.,0.,0.,0.], (2,1))
        obs = dict(base_pose_world=pose.copy(), grasp_pose_base=pose.copy(),
                   gripper_close_command=np.array([[True],[False]]),
                   rgb=np.zeros((5,256,256,3),dtype=np.uint8))
        tested = np.zeros((2,9),dtype=np.float32)
        tested[0,0] = .045
        report = dict(acknowledged_steps=0,checkpoint_step=4,source_slot_sha256='a'*64)
        with TemporaryDirectory() as temporary, patch.object(approach.practice,'OUT',Path(temporary)):
            directory = Path(temporary)/approach.EVIDENCE
            directory.mkdir(parents=True)
            for name in approach.PANELS:
                (directory/name).write_bytes(name.encode())
            np.savez_compressed(directory/approach.RESET,**obs)
            approach.practice.write(directory/'manifest.json',dict(schema=approach.SCHEMA,
                run_id=approach.RUN,source_run=approach.SOURCE,
                source_slot_sha256=report['source_slot_sha256'],active_steps=2,settle_steps=2,
                tested_command=tested.tolist(),radial_change_mm=-2.864,review_evidence='Same fold retained.',
                files={name:sha256(directory/name) for name in (*approach.PANELS,approach.RESET)}))
            cmd,proof,images = approach.load(Path(approach.RUN),report,obs,tested,2)
            np.testing.assert_array_equal(cmd,tested)
            self.assertEqual(proof['trial_radial_change_mm'],-2.864)
            self.assertEqual([p.name for p in images],list(approach.PANELS))
            different = dict(obs, rgb=np.full_like(obs['rgb'], 9))
            with self.assertRaisesRegex(ValueError,'differ from the tested approach'):
                approach.load(Path(approach.RUN),report,different,tested,2)
            (directory/approach.PANELS[0]).write_bytes(b'other frame')
            with self.assertRaisesRegex(ValueError,'camera evidence differs'):
                approach.load(Path(approach.RUN),report,obs,tested,2)
